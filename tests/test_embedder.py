"""The API's embedder (embedder.py) must give exactly fastembed's vectors.

Offline: fake tokenizer and session check the inputs, the [CLS] pooling and the normalizing.
The real-model test compares bit for bit with fastembed on the same files, and is skipped
unless model_cache/ has the model (`python vercel_build.py`; CI never has it).
"""

from types import SimpleNamespace

import numpy as np
import pytest

import embedder
import matching


class FakeTokenizer:
    def encode_batch(self, texts):
        return [SimpleNamespace(ids=[101, 7, 102, 0], attention_mask=[1, 1, 1, 0]) for _ in texts]


class FakeSession:
    """Token outputs (texts, tokens, 2): the [CLS] row is [3, 4], every other row is noise."""

    def __init__(self):
        self.inputs = None

    def run(self, output_names, inputs):
        self.inputs = inputs
        out = np.full((len(inputs["input_ids"]), 4, 2), 9.0, dtype=np.float32)
        out[:, 0] = [3.0, 4.0]
        return [out]


def test_embed_feeds_int64_inputs_and_returns_the_normalized_cls_vector():
    session = FakeSession()
    model = embedder.OnnxEmbedder(tokenizer=FakeTokenizer(), session=session)
    vectors = list(model.embed(["a", "b"]))
    assert np.array_equal(vectors, np.float32([[0.6, 0.8]] * 2))  # [3, 4] / 5
    assert {k: v.dtype for k, v in session.inputs.items()} == {
        "input_ids": np.int64,
        "attention_mask": np.int64,
        "token_type_ids": np.int64,
    }
    assert session.inputs["attention_mask"].tolist() == [[1, 1, 1, 0]] * 2
    assert not session.inputs["token_type_ids"].any()


def test_a_missing_model_says_how_to_download_it(tmp_path):
    with pytest.raises(FileNotFoundError, match="python vercel_build.py"):
        embedder.OnnxEmbedder(tmp_path)


def test_the_files_are_the_ones_fastembed_uses_for_the_search_model():
    from fastembed import TextEmbedding

    (described,) = [d for d in TextEmbedding._list_supported_models() if d.model == matching.MODEL_NAME]
    assert described.sources.hf == embedder.MODEL_REPO
    assert described.model_file == embedder.MODEL_FILE


# Made-up profile texts like the website sends, plus one past the 512-token limit.
TEXTS = [
    "First gen computer science sophomore who works retail part time",
    "Graduate nursing student in Dallas who volunteers at a free clinic",
    "undergraduate accounting student at Prairie View A&M University in Houston, TX",
    "student at Texas Southern University",
    "a " * 1000,
]


@pytest.mark.skipif(not (embedder.MODEL_DIR / embedder.MODEL_FILE).exists(), reason="no model_cache/")
def test_vectors_are_bit_identical_to_fastembed_on_the_real_model():
    from fastembed import TextEmbedding

    ours = embedder.OnnxEmbedder()
    theirs = TextEmbedding(matching.MODEL_NAME, specific_model_path=str(embedder.MODEL_DIR))
    for text in TEXTS:
        assert np.array_equal(matching.embed(ours, [text]), matching.embed(theirs, [text])), text
    assert np.array_equal(matching.embed(ours, TEXTS), matching.embed(theirs, TEXTS))  # batch, padded
