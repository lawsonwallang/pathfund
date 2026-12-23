"""The Vercel build step puts the model where vercel.json bundles it. Offline: a fake loader."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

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


def test_allow_downloads_turns_every_offline_flag_off():
    environ = {"HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1", "OTHER": "x"}
    assert vercel_build.allow_downloads(environ) == {
        "HF_HUB_OFFLINE": "0",
        "TRANSFORMERS_OFFLINE": "0",
        "OTHER": "x",
    }


# Vercel applies HF_HUB_OFFLINE=1 to the build too. huggingface_hub fixes its offline setting
# when imported, so the flag must be off before fastembed (which imports it) is. A fresh
# process with the flags set, and a stand-in fastembed module so nothing is downloaded.
BUILD_WITH_OFFLINE_FLAGS = """
import sys, types
import vercel_build
assert "huggingface_hub" not in sys.modules, "imported before the flags are cleared"

def loader(name, cache_dir):
    import os
    import huggingface_hub.constants as hub
    print(os.environ["HF_HUB_OFFLINE"], os.environ["TRANSFORMERS_OFFLINE"], hub.HF_HUB_OFFLINE)

sys.modules["fastembed"] = types.SimpleNamespace(TextEmbedding=loader)
vercel_build.download_model("unused")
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
    assert f"could not download {MODEL_NAME}" in str(exit_.value)
    assert "Could not load model" in str(exit_.value)
