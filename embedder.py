"""The API's query embedder: fastembed's model and steps, without fastembed.

fastembed (plus Pillow, which it imports) made the Vercel function too big, so the API runs
the same ONNX file directly with onnxruntime + tokenizers. Every step copies fastembed's for
this model, so the vectors are bit-identical (tests/test_embedder.py checks it against
fastembed on the real model): tokenize with truncation at model_max_length and padding to the
longest text, run the model, take the [CLS] token's vector, L2-normalize it.

The loaders (load_clean.py, load_scholarships.py) and search.py still use fastembed, so the
stored embeddings don't change. vercel_build.py downloads MODEL_FILES into MODEL_DIR as plain
files (no Hugging Face cache, no symlinks); at runtime nothing touches the network.
"""

import json
from pathlib import Path

import numpy as np

MODEL_DIR = Path(__file__).resolve().parent / "model_cache"

# Where fastembed gets matching.MODEL_NAME from (a test checks this against fastembed's own
# model list). The revision pins the exact snapshot the stored embeddings were made with.
MODEL_REPO = "Qdrant/bge-small-en-v1.5-onnx-Q"
MODEL_REVISION = "aa8f8b060edb00e03bfdd08813a2949946c8ba55"
MODEL_FILE = "model_optimized.onnx"
MODEL_FILES = (
    MODEL_FILE,
    "tokenizer.json",
    "tokenizer_config.json",
    "special_tokens_map.json",
    "config.json",
)

EPS = 1e-12  # fastembed's normalize(): never divide by a zero norm


def _read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def load_tokenizer(model_dir):
    """The model's tokenizer, set up as fastembed's load_tokenizer does for this model."""
    from tokenizers import AddedToken, Tokenizer

    config = _read_json(model_dir / "tokenizer_config.json")
    tokenizer = Tokenizer.from_file(str(model_dir / "tokenizer.json"))
    tokenizer.enable_truncation(
        max_length=config["model_max_length"], direction=config.get("truncation_side") or "right"
    )
    for token in _read_json(model_dir / "special_tokens_map.json").values():
        tokenizer.add_special_tokens([AddedToken(**token) if isinstance(token, dict) else token])
    pad_token = config["pad_token"]
    pad_id = _read_json(model_dir / "config.json").get("pad_token_id")
    tokenizer.enable_padding(
        direction=config.get("padding_side") or "right",
        pad_id=tokenizer.token_to_id(pad_token) if pad_id is None else pad_id,
        pad_token=pad_token,
    )
    return tokenizer


def load_session(model_dir):
    """An onnxruntime CPU session for the model, with fastembed's optimization level."""
    import onnxruntime as ort

    options = ort.SessionOptions()
    options.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
    return ort.InferenceSession(
        str(model_dir / MODEL_FILE), sess_options=options, providers=["CPUExecutionProvider"]
    )


class OnnxEmbedder:
    """Has fastembed TextEmbedding's embed(), so matching.embed(model, texts) works unchanged.

    model_dir: a folder with MODEL_FILES (default MODEL_DIR, filled by vercel_build.py)
    tokenizer, session: tests pass fakes; by default they are loaded from model_dir
    """

    def __init__(self, model_dir=MODEL_DIR, tokenizer=None, session=None):
        model_dir = Path(model_dir)
        if session is None and not (model_dir / MODEL_FILE).exists():
            raise FileNotFoundError(
                f"{model_dir} has no {MODEL_FILE}: run `python vercel_build.py` to download the model"
            )
        self.tokenizer = tokenizer or load_tokenizer(model_dir)
        self.session = session or load_session(model_dir)

    def embed(self, texts):
        """Yield one L2-normalized vector per text: the model's [CLS] output, as fastembed."""
        encoded = self.tokenizer.encode_batch(list(texts))
        input_ids = np.array([e.ids for e in encoded], dtype=np.int64)
        inputs = {
            "input_ids": input_ids,
            "attention_mask": np.array([e.attention_mask for e in encoded], dtype=np.int64),
            "token_type_ids": np.zeros_like(input_ids),
        }
        cls = self.session.run(None, inputs)[0][:, 0]  # (texts, tokens, dims) -> the first token
        yield from cls / np.maximum(np.linalg.norm(cls, axis=1, keepdims=True), EPS)
