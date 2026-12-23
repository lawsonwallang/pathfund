"""Vercel build step for the API: download the embedding model into model_cache/.

Vercel runs this after installing the pyproject.toml dependencies and before bundling the
function (pyproject.toml [tool.vercel.scripts] build). vercel.json includes model_cache/** in
the bundle, and the deployed API reads it through FASTEMBED_CACHE_PATH=model_cache with
HF_HUB_OFFLINE=1, so a cold start never downloads the model.

Vercel also applies the project's environment variables to the build, so HF_HUB_OFFLINE=1
would block this download too. The build turns the offline flags off for its own process
only; the deployed function still runs with HF_HUB_OFFLINE=1.

Locally: `python vercel_build.py` fills model_cache/ (git-ignored, about 64 MB).
"""

import os
import sys
from pathlib import Path

from matching import MODEL_NAME

MODEL_CACHE = Path(__file__).resolve().parent / "model_cache"

# huggingface_hub reads both when it is imported (TRANSFORMERS_OFFLINE is the old name);
# fastembed reads HF_HUB_OFFLINE on every download.
OFFLINE_FLAGS = ("HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE")


def allow_downloads(environ=os.environ):
    """Set every offline flag to "0" in environ (this process only) and return environ."""
    for flag in OFFLINE_FLAGS:
        environ[flag] = "0"
    return environ


def download_model(cache_dir=MODEL_CACHE, load=None):
    """Download MODEL_NAME into cache_dir (loading the model once) and return cache_dir.

    With no load given it uses fastembed, imported only after allow_downloads(), because
    huggingface_hub fixes its offline setting at import time.
    """
    if load is None:
        allow_downloads()
        from fastembed import TextEmbedding

        load = TextEmbedding
    load(MODEL_NAME, cache_dir=str(cache_dir))
    return cache_dir


def main():
    """Run the build step; exit with a clear message if the model can't be downloaded."""
    try:
        print(f"{MODEL_NAME} -> {download_model()}")
    except Exception as err:  # fastembed raises ValueError; anything else should read as clearly
        sys.exit(
            f"vercel_build: could not download {MODEL_NAME} into {MODEL_CACHE} ({err}).\n"
            "The build needs network access to Hugging Face; offline flags were turned off "
            f"for this step ({', '.join(f'{f}=0' for f in OFFLINE_FLAGS)})."
        )


if __name__ == "__main__":
    main()
