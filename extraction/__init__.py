"""Structured eligibility extraction from scraped scholarship text, using an LLM.

Which model runs is a config change, not a code change: extract_config.json names
a provider from PROVIDERS, a default model, and a limits table with one entry per
model (requests per minute, requests per day, retries). To add Ollama later, write
an OllamaExtractor with the same `name` + `extract(text)` shape (see base.Extractor),
add it to PROVIDERS, and set "provider": "ollama" in the config.
"""

import json
from pathlib import Path

from extraction.gemini import GeminiExtractor

PROVIDERS = {"gemini": GeminiExtractor}

CONFIG_PATH = Path(__file__).resolve().parent.parent / "extract_config.json"


def extractor_settings(config, model=None):
    """Settings for one model: `model` if given (the --model flag), else the
    config default. Throttle is rpm_safety (80%) of the model's real RPM, and
    max_retries means attempts = 1 + max_retries."""
    model = model or config["model"]
    limits = config["models"].get(model)
    if limits is None:
        raise SystemExit(
            f"No limits for model {model!r} in extract_config.json. "
            f"Add its rpm/rpd/max_retries first (known: {', '.join(config['models'])})."
        )
    return {
        "model": model,
        "requests_per_minute": limits["rpm"] * config["rpm_safety"],
        "max_attempts": limits["max_retries"] + 1,
    }


def load_extractor(model=None, config_path=CONFIG_PATH, **overrides):
    """The configured extractor. `overrides` (e.g. prompt=, schema=) go to its
    constructor; without them it is the eligibility extractor."""
    config = json.loads(Path(config_path).read_text(encoding="utf-8"))
    provider = config["provider"]
    if provider not in PROVIDERS:
        raise SystemExit(f"Unknown provider {provider!r}; known: {', '.join(PROVIDERS)}")
    return PROVIDERS[provider](**extractor_settings(config, model), **overrides)
