"""The Vercel build step puts the model where vercel.json bundles it. Offline: a fake download."""

import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

import embedder
import vercel_build

ROOT = Path(__file__).resolve().parent.parent


def test_download_model_fetches_the_pinned_files_into_the_model_dir(tmp_path):
    calls = []
    out = vercel_build.download_model(tmp_path, download=lambda **kw: calls.append(kw))
    assert out == tmp_path
    assert calls == [
        {
            "repo_id": embedder.MODEL_REPO,
            "revision": embedder.MODEL_REVISION,
            "allow_patterns": list(embedder.MODEL_FILES),
            "local_dir": str(tmp_path),
        }
    ]


def test_vercel_json_bundles_the_folder_the_build_step_fills():
    functions = json.loads((ROOT / "vercel.json").read_text(encoding="utf-8"))["functions"]
    assert functions["api/main.py"]["includeFiles"] == f"{embedder.MODEL_DIR.name}/**"


def test_allow_downloads_turns_every_offline_flag_off():
    environ = {"HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1", "OTHER": "x"}
    assert vercel_build.allow_downloads(environ) == {
        "HF_HUB_OFFLINE": "0",
        "TRANSFORMERS_OFFLINE": "0",
        "OTHER": "x",
    }


# Vercel applies HF_HUB_OFFLINE=1 to the build too. huggingface_hub fixes its offline setting
# when imported, so the flag must be off before it is imported. A fresh process with the flags
# set, and a stand-in snapshot_download so nothing is downloaded.
BUILD_WITH_OFFLINE_FLAGS = """
import os, sys, types
import vercel_build
assert "huggingface_hub" not in sys.modules, "imported before the flags are cleared"

def fake_download(**kwargs):
    print(os.environ["HF_HUB_OFFLINE"], os.environ["TRANSFORMERS_OFFLINE"])

sys.modules["huggingface_hub"] = types.SimpleNamespace(snapshot_download=fake_download)
vercel_build.download_model("unused")
del sys.modules["huggingface_hub"]
import huggingface_hub.constants  # the real one, imported after the build step as on Vercel
print(huggingface_hub.constants.HF_HUB_OFFLINE)
"""


def test_build_step_downloads_even_with_offline_flags_set():
    env = {**os.environ, "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1"}
    run = subprocess.run(
        [sys.executable, "-c", BUILD_WITH_OFFLINE_FLAGS], cwd=ROOT, env=env, capture_output=True, text=True
    )
    assert run.returncode == 0, run.stderr
    assert run.stdout.split() == ["0", "0", "False"]


def test_main_exits_with_a_clear_message_when_the_download_fails(monkeypatch):
    def fail():
        raise ValueError("Could not load model from any source.")

    monkeypatch.setattr(vercel_build, "download_model", fail)
    with pytest.raises(SystemExit) as exit_:
        vercel_build.main()
    assert f"could not download {embedder.MODEL_REPO}" in str(exit_.value)
    assert "Could not load model" in str(exit_.value)


def _tree(root, *folders):
    """Make each folder under root with one 1,000-byte file in it; return root."""
    for folder in folders:
        (root / folder).mkdir(parents=True, exist_ok=True)
        (root / folder / "f.py").write_bytes(b"x" * 1000)
    return root


@pytest.mark.parametrize("environ", [{}, {"VERCEL": "0"}, {"VERCEL": ""}])
def test_prune_does_nothing_without_vercel_1(tmp_path, environ):
    site = _tree(tmp_path, "huggingface_hub", "numpy/tests")

    def must_not_look():
        raise AssertionError("looked for folders outside Vercel")

    assert vercel_build.prune_unused(environ, folders=must_not_look) is None
    assert (site / "huggingface_hub" / "f.py").exists()
    assert (site / "numpy" / "tests" / "f.py").exists()


def test_prune_on_vercel_deletes_the_folders_and_counts_mb(tmp_path):
    site = _tree(tmp_path, "hf_xet", "numpy/tests", "numpy/tests/data/tests", "numpy/linalg")
    folders = [site / "hf_xet", site / "numpy/tests", site / "numpy/tests/data/tests"]  # last is inside one
    assert vercel_build.prune_unused({"VERCEL": "1"}, folders=lambda: folders) == 0.003
    assert not (site / "hf_xet").exists()
    assert not (site / "numpy" / "tests").exists()
    assert (site / "numpy" / "linalg" / "f.py").exists()


def test_unused_folders_finds_installed_packages_without_importing_them(tmp_path):
    site = _tree(
        tmp_path,
        "huggingface_hub",
        "yaml",
        "onnxruntime/capi",
        "onnxruntime/tools",
        "numpy/_core/tests",
        "numpy/linalg",
    )

    def find_spec(name):
        path = site / name
        return SimpleNamespace(submodule_search_locations=[str(path)]) if path.is_dir() else None

    assert set(vercel_build.unused_folders(find_spec)) == {
        site / "huggingface_hub",
        site / "yaml",
        site / "onnxruntime" / "tools",
        site / "numpy" / "_core" / "tests",
    }


def test_pruned_folders_are_also_in_vercel_json_exclude_files():
    spec = json.loads((ROOT / "vercel.json").read_text(encoding="utf-8"))["functions"]["api/main.py"]
    patterns = set(spec["excludeFiles"].strip("{}").split(","))
    expected = {f"**/{name}/**" for name in vercel_build.UNUSED_PACKAGES}
    expected |= {f"**/{package}/{sub}/**" for package, sub in vercel_build.UNUSED_SUBFOLDERS}
    expected.add(f"**/{vercel_build.TESTS_OF}/**/tests/**")
    assert expected <= patterns
