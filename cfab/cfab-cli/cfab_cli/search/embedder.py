"""ONNX Runtime embedder for the pinned sentence-embedding model.

Top-level imports are standard library only: importing this module never
fails and never loads numpy, onnxruntime or tokenizers.
"""

from __future__ import annotations

import contextlib
import logging
import os

from .config import EMBED_BATCH_SIZE, EMBED_MAX_TOKENS, EMBED_THREADS_DEFAULT, EMBEDDING_DIM

logger = logging.getLogger("cfab.search.embedder")

THREADS_ENV = "CFAB_EMBED_THREADS"
_POOL_ENVS = ("RAYON_NUM_THREADS", "OPENBLAS_NUM_THREADS")
TELEMETRY_ENV = "ORT_DISABLE_TELEMETRY"


def thread_cap() -> int:
    """Return the embedding thread cap: a valid CFAB_EMBED_THREADS, else min(default, cores)."""
    raw = os.environ.get(THREADS_ENV)
    if raw:
        try:
            value = int(raw.strip())
        except ValueError:
            value = 0
        if value >= 1:
            return value
        logger.warning("ignoring %s=%r: expected an integer of 1 or more", THREADS_ENV, raw)
    return min(EMBED_THREADS_DEFAULT, os.cpu_count() or 1)


def ensure_runtime() -> None:
    """Cap the tokenizer and BLAS pools and turn runtime telemetry off, then import the runtime."""
    cap = str(thread_cap())
    for var in _POOL_ENVS:
        if not os.environ.get(var):
            os.environ[var] = cap
    # ONNX Runtime's Linux build otherwise writes a device id under ~/.cache and uploads usage events.
    os.environ.setdefault(TELEMETRY_ENV, "1")
    import numpy  # noqa: F401
    import onnxruntime  # noqa: F401
    import tokenizers  # noqa: F401


class OnnxEmbedder:
    """Mean-pooled, L2-normalised sentence vectors from an ONNX session and a tokenizer."""

    def __init__(self, session, tokenizer) -> None:
        # The pinned tokenizer.json ships truncation and fixed padding at 128; the model needs 256, unpadded.
        tokenizer.no_padding()
        tokenizer.enable_truncation(max_length=EMBED_MAX_TOKENS)
        self._session = session
        self._tokenizer = tokenizer

    def encode(self, texts, show_progress_bar: bool = False):
        """Return one unit-norm float32 row of 384 per text, in order; batches run longest first to limit padding."""
        import numpy as np

        texts = list(texts)
        out = np.zeros((len(texts), EMBEDDING_DIM), dtype=np.float32)
        if not texts:
            return out
        ids = [enc.ids for enc in self._tokenizer.encode_batch(texts, add_special_tokens=True)]
        order = sorted(range(len(ids)), key=lambda i: len(ids[i]), reverse=True)
        batches = [order[i:i + EMBED_BATCH_SIZE] for i in range(0, len(order), EMBED_BATCH_SIZE)]
        with _progress(len(texts), show_progress_bar) as advance:
            for batch in batches:
                out[batch] = self._embed_batch(np, [ids[i] for i in batch])
                advance(len(batch))
        return out

    def _embed_batch(self, np, batch_ids: list[list[int]]):
        width = max(len(row) for row in batch_ids)
        input_ids = np.zeros((len(batch_ids), width), dtype=np.int64)
        mask = np.zeros((len(batch_ids), width), dtype=np.int64)
        for r, row in enumerate(batch_ids):
            input_ids[r, :len(row)] = row
            mask[r, :len(row)] = 1
        feeds = {"input_ids": input_ids, "attention_mask": mask, "token_type_ids": np.zeros_like(input_ids)}
        hidden = np.asarray(self._session.run(None, feeds)[0], dtype=np.float32)
        weights = mask[..., None].astype(np.float32)
        pooled = (hidden * weights).sum(axis=1) / np.maximum(weights.sum(axis=1), 1e-9)
        norms = np.maximum(np.linalg.norm(pooled, axis=1, keepdims=True), 1e-12)
        return pooled / norms


@contextlib.contextmanager
def _progress(total: int, enabled: bool):
    """Yield an advance(n) callback; the bar goes to stderr so stdout keeps only the envelope."""
    if not enabled:
        yield lambda _n: None
        return
    import sys

    from rich.console import Console
    from rich.progress import Progress

    with Progress(console=Console(file=sys.stderr), transient=True) as progress:
        task = progress.add_task("Embedding", total=total)
        yield lambda n: progress.advance(task, n)


def load_embedder() -> OnnxEmbedder:
    """Build the embedder from the resolved model directory; never downloads and never hashes."""
    ensure_runtime()
    from .model_store import resolve

    found = resolve()
    import onnxruntime
    from tokenizers import Tokenizer

    options = onnxruntime.SessionOptions()
    options.intra_op_num_threads = thread_cap()
    options.inter_op_num_threads = 1
    session = onnxruntime.InferenceSession(
        str(found.path / "model.onnx"), options, providers=["CPUExecutionProvider"]
    )
    tokenizer = Tokenizer.from_file(str(found.path / "tokenizer.json"))
    return OnnxEmbedder(session, tokenizer)
