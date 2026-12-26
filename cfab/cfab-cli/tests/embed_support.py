"""Stand-ins for the embedder: a fake ONNX session and a tiny real tokenizer.

The fake session maps every token id to a one-hot row at ``id % dim``, so a
text's expected vector is the normalised histogram of its token ids. The
tokenizer keeps id 0 for [PAD] alone, so padding that leaks into pooling
shows up in bin 0.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import numpy as np

DIM = 384
WORDS = ["alpha", "beta", "gamma", "delta", "epsilon", "zeta", "eta", "theta"]
VOCAB = {"[PAD]": 0, "[UNK]": 1, "[CLS]": 2, "[SEP]": 3, **{w: i + 4 for i, w in enumerate(WORDS)}}
CLS_ID, SEP_ID = VOCAB["[CLS]"], VOCAB["[SEP]"]


def text_of(tokens: int, offset: int = 0) -> str:
    """Return a text that tokenises to exactly *tokens* ids, special tokens included."""
    return " ".join(WORDS[(offset + i) % len(WORDS)] for i in range(tokens - 2))


def write_tokenizer(path: Path) -> Path:
    """Save the stand-in tokenizer with the pinned file's defaults: truncation 128, fixed padding 128."""
    from tokenizers import Tokenizer, models, pre_tokenizers, processors

    tok = Tokenizer(models.WordLevel(VOCAB, unk_token="[UNK]"))
    tok.pre_tokenizer = pre_tokenizers.Whitespace()
    tok.post_processor = processors.TemplateProcessing(
        single="[CLS] $A [SEP]", special_tokens=[("[CLS]", CLS_ID), ("[SEP]", SEP_ID)]
    )
    tok.enable_truncation(max_length=128)
    tok.enable_padding(length=128, pad_id=0, pad_token="[PAD]")
    path.parent.mkdir(parents=True, exist_ok=True)
    tok.save(str(path))
    return path


def load_tokenizer(path: Path):
    from tokenizers import Tokenizer

    return Tokenizer.from_file(str(path))


class FakeSession:
    """Records every run() call and answers one-hot token embeddings as output 0."""

    def __init__(self, zeros: bool = False) -> None:
        self.calls: list[tuple] = []
        self.zeros = zeros

    def run(self, output_names, feeds):
        self.calls.append((output_names, {k: v.copy() for k, v in feeds.items()}))
        ids = feeds["input_ids"]
        hidden = np.zeros((*ids.shape, DIM), dtype=np.float32)
        if not self.zeros:
            b, t = np.indices(ids.shape)
            hidden[b, t, ids % DIM] = 1.0
        return [hidden]

    @property
    def widths(self) -> list[int]:
        return [feeds["input_ids"].shape[1] for _, feeds in self.calls]

    @property
    def rows(self) -> list[int]:
        return [feeds["input_ids"].shape[0] for _, feeds in self.calls]


def histogram(ids: list[int]) -> np.ndarray:
    vec = np.zeros(DIM, dtype=np.float64)
    for i in ids:
        vec[i % DIM] += 1.0
    return vec / np.linalg.norm(vec)


def stand_in_model_dir(directory: Path, model_bytes: bytes = b"fake-onnx-model") -> tuple[Path, tuple]:
    """Write model.onnx and the stand-in tokenizer.json; return the dir and a matching pin table."""
    from cfab_cli.search import model_store

    directory.mkdir(parents=True, exist_ok=True)
    (directory / "model.onnx").write_bytes(model_bytes)
    write_tokenizer(directory / "tokenizer.json")
    files = []
    for pinned in model_store.MODEL_FILES:
        data = (directory / pinned.name).read_bytes()
        files.append(model_store.ModelFile(pinned.name, pinned.upstream, len(data),
                                           hashlib.sha256(data).hexdigest()))
    return directory, tuple(files)


class SessionRecorder:
    """Stands in for onnxruntime.InferenceSession, recording its arguments."""

    def __init__(self, session=None) -> None:
        self.calls: list[dict] = []
        self.session = session or FakeSession()

    def __call__(self, path, sess_options=None, providers=None, **kwargs):
        self.calls.append({
            "path": path,
            "intra": getattr(sess_options, "intra_op_num_threads", None),
            "inter": getattr(sess_options, "inter_op_num_threads", None),
            "providers": providers,
        })
        return self.session


STUB_TERMS = ["auth", "login", "billing", "payment"]


class StubModel:
    """Patched in for get_model(): unit-norm rows on a few keyword axes, recording every call."""

    def __init__(self) -> None:
        self.calls: list[tuple[tuple, dict]] = []

    def encode(self, *args, **kwargs):
        self.calls.append((args, kwargs))
        rows = []
        for text in args[0]:
            low = text.lower()
            vec = np.array([1.0 if t in low else 0.0 for t in STUB_TERMS] + [0.0], dtype=np.float32)
            if not vec.any():
                vec[-1] = 1.0
            rows.append(vec / np.linalg.norm(vec))
        return np.array(rows, dtype=np.float32).reshape(len(rows), len(STUB_TERMS) + 1)


def seed_knowledge(cfab_dir: Path) -> None:
    """Write two knowledge documents and index them into the FTS store."""
    from cfab_cli.search.database import Database
    from cfab_cli.search.indexer import Indexer
    from cfab_cli.search.reader import KnowledgeReader

    systems = cfab_dir / "knowledge" / "projects" / "p1" / "systems"
    systems.mkdir(parents=True, exist_ok=True)
    (systems / "auth.md").write_text("# Auth\nAuthentication and login tokens.")
    (systems / "billing.md").write_text("# Billing\nPayment processing and invoices.")
    Indexer(Database(cfab_dir / "knowledge.db"), KnowledgeReader(cfab_dir / "knowledge")).index_all()


def purge_cli_modules() -> None:
    import sys

    for mod in list(sys.modules):
        if mod.startswith("cfab_cli"):
            del sys.modules[mod]


def invoke(cfab_dir: Path, args: list[str]):
    from click.testing import CliRunner

    from cfab_cli.cli import cli

    return CliRunner().invoke(cli, args, obj={"cfab_dir": cfab_dir, "human": False})


class ConnectionRecorder:
    """Replaces socket connects so any attempt is recorded and refused."""

    def __init__(self) -> None:
        self.attempts: list = []

    def __call__(self, *args, **_kwargs):
        self.attempts.append(args)
        raise OSError("network disabled in test")

    def install(self, monkeypatch) -> "ConnectionRecorder":
        import socket

        monkeypatch.setattr(socket.socket, "connect", self)
        monkeypatch.setattr(socket.socket, "connect_ex", self)
        monkeypatch.setattr(socket, "create_connection", self)
        return self
