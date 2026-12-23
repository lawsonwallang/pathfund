"""Vercel build step for the API: download the embedding model into model_cache/.

Vercel runs this after installing the pyproject.toml dependencies and before bundling the function
(pyproject.toml [tool.vercel.scripts] build). vercel.json includes model_cache/** in the
bundle, and the deployed API reads it through FASTEMBED_CACHE_PATH=model_cache with
HF_HUB_OFFLINE=1, so a cold start never downloads the model.

Locally: `python vercel_build.py` fills model_cache/ (git-ignored, about 64 MB).
"""

from pathlib import Path

from fastembed import TextEmbedding

from matching import MODEL_NAME

MODEL_CACHE = Path(__file__).resolve().parent / "model_cache"


def download_model(cache_dir=MODEL_CACHE, load=TextEmbedding):
    """Download MODEL_NAME into cache_dir (loading the model once) and return cache_dir."""
    load(MODEL_NAME, cache_dir=str(cache_dir))
    return cache_dir


if __name__ == "__main__":
    print(f"{MODEL_NAME} -> {download_model()}")
