"""The Vercel build step puts the model where vercel.json bundles it. Offline: a fake loader."""

import json
from pathlib import Path

import vercel_build
from matching import MODEL_NAME

ROOT = Path(__file__).resolve().parent.parent


def test_download_model_loads_the_search_model_into_the_cache_dir(tmp_path):
    calls = []
    out = vercel_build.download_model(tmp_path, load=lambda *a, **kw: calls.append((a, kw)))
    assert out == tmp_path
    assert calls == [((MODEL_NAME,), {"cache_dir": str(tmp_path)})]


def test_vercel_json_bundles_the_folder_the_build_step_fills():
    functions = json.loads((ROOT / "vercel.json").read_text(encoding="utf-8"))["functions"]
    assert functions["api/main.py"]["includeFiles"] == f"{vercel_build.MODEL_CACHE.name}/**"
