"""Structured eligibility extraction from scraped scholarship text, using an LLM.

Which model runs is a config change, not a code change: extract_config.json names
a provider from PROVIDERS plus its settings. To add Ollama later, write an
OllamaExtractor with the same `name` + `extract(text)` shape (see base.Extractor),
add it to PROVIDERS, and set "provider": "ollama" in the config.
"""

import json
from pathlib import Path

from extraction.gemini import GeminiExtractor

PROVIDERS = {"gemini": GeminiExtractor}

CONFIG_PATH = Path(__file__).resolve().parent.parent / "extract_config.json"


def load_extractor(config_path=CONFIG_PATH):
    config = json.loads(Path(config_path).read_text(encoding="utf-8"))
    provider = config.pop("provider")
    if provider not in PROVIDERS:
        raise SystemExit(f"Unknown provider {provider!r}; known: {', '.join(PROVIDERS)}")
    return PROVIDERS[provider](**config)
