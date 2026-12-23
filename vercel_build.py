"""Vercel build step for the API: download the embedding model into model_cache/.

Vercel runs this after installing the pyproject.toml dependencies and before bundling the
function (pyproject.toml [tool.vercel.scripts] build). It downloads embedder.MODEL_FILES from
embedder.MODEL_REPO at the pinned MODEL_REVISION as plain files (no Hugging Face cache layout,
whose symlinks can make the bundle count the 66 MB model more than once). vercel.json includes
model_cache/** in the bundle, and the API's embedder reads it from there, never the network.

Vercel also applies the project's environment variables to the build, so an HF_HUB_OFFLINE=1
left in the dashboard would block this download. The build turns the offline flags off for its
own process only.

On Vercel only (VERCEL=1), it then deletes the installed folders the API never loads
(prune_unused), the same list vercel.json's excludeFiles leaves out, in case those globs don't
reach installed packages; the function must stay under 225 MB. Locally nothing is deleted.

Locally: `python vercel_build.py` fills model_cache/ (git-ignored, about 67 MB); the API needs
it (`uvicorn api.main:app`).
"""

import importlib.util
import os
import shutil
import sys
from pathlib import Path

from embedder import MODEL_DIR, MODEL_FILES, MODEL_REPO, MODEL_REVISION

# huggingface_hub reads both when it is imported (TRANSFORMERS_OFFLINE is the old name).
OFFLINE_FLAGS = ("HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE")


# Installed folders the API never loads (a runtime-only install with them deleted serves /match).
# Keep in step with vercel.json excludeFiles (a test checks it). huggingface_hub is used only by
# download_model, which is done by the time these are deleted.
UNUSED_PACKAGES = ("huggingface_hub", "hf_xet", "yaml", "_yaml", "fsspec", "tqdm")
UNUSED_SUBFOLDERS = (
    ("onnxruntime", "tools"),
    ("onnxruntime", "transformers"),
    ("onnxruntime", "quantization"),
    ("onnxruntime", "datasets"),
)
TESTS_OF = "numpy"  # every `tests` folder inside it


def allow_downloads(environ=os.environ):
    """Set every offline flag to "0" in environ (this process only) and return environ."""
    for flag in OFFLINE_FLAGS:
        environ[flag] = "0"
    return environ


def download_model(model_dir=MODEL_DIR, download=None):
    """Download MODEL_FILES into model_dir as plain files and return model_dir.

    With no download given it uses huggingface_hub's snapshot_download, imported only after
    allow_downloads(), because huggingface_hub fixes its offline setting at import time.
    """
    if download is None:
        allow_downloads()
        from huggingface_hub import snapshot_download

        download = snapshot_download
    download(
        repo_id=MODEL_REPO,
        revision=MODEL_REVISION,
        allow_patterns=list(MODEL_FILES),
        local_dir=str(model_dir),
    )
    return model_dir


def _package_dir(name, find_spec):
    """Where an installed package lives (found without importing it), or None."""
    spec = find_spec(name)
    if spec is None or not spec.submodule_search_locations:
        return None
    return Path(spec.submodule_search_locations[0])


def unused_folders(find_spec=importlib.util.find_spec):
    """The installed folders to delete on Vercel (UNUSED_PACKAGES, UNUSED_SUBFOLDERS and the
    tests folders of TESTS_OF) that exist in this interpreter's install, as a list of Paths."""
    folders = [_package_dir(name, find_spec) for name in UNUSED_PACKAGES]
    for package, sub in UNUSED_SUBFOLDERS:
        root = _package_dir(package, find_spec)
        folders.append(root / sub if root else None)
    tests_root = _package_dir(TESTS_OF, find_spec)
    if tests_root:
        folders.extend(sorted(tests_root.rglob("tests")))
    return [folder for folder in folders if folder and folder.is_dir()]


def _size(folder):
    return sum(f.stat().st_size for f in folder.rglob("*") if f.is_file() and not f.is_symlink())


def prune_unused(environ=os.environ, folders=unused_folders):
    """On Vercel (VERCEL=1) delete folders() and return the MB removed. Anywhere else return
    None without even looking for them, so a local .venv is never touched."""
    if environ.get("VERCEL") != "1":
        return None
    removed = 0
    for folder in folders():
        if folder.is_dir():  # a tests folder inside one already deleted is gone
            removed += _size(folder)
            shutil.rmtree(folder)
    return removed / 1e6


def main():
    """Run the build step: download the model (exit with a clear message if that fails), then
    prune the unused installed folders when on Vercel, printing what happened."""
    try:
        print(f"{MODEL_REPO}@{MODEL_REVISION[:8]} -> {download_model()}")
    except Exception as err:  # any failure should read as clearly, and still fail the build
        sys.exit(
            f"vercel_build: could not download {MODEL_REPO} into {MODEL_DIR} ({err}).\n"
            "The build needs network access to Hugging Face; offline flags were turned off "
            f"for this step ({', '.join(f'{f}=0' for f in OFFLINE_FLAGS)})."
        )
    removed = prune_unused()
    if removed is None:
        print("vercel_build: not on Vercel (VERCEL != 1), installed packages left alone")
    else:
        print(f"vercel_build: removed {removed:.1f} MB of installed files the API never loads")


if __name__ == "__main__":
    main()
