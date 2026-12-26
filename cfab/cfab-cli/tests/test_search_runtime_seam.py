"""vector.get_model is the one seam to the embedder, and search degrades along the same ladder."""

from __future__ import annotations

import builtins
import json
import os
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from tests.embed_support import ConnectionRecorder, StubModel, invoke, purge_cli_modules, seed_knowledge

CLI_ROOT = Path(__file__).resolve().parents[1]
RESULT_KEYS = {"path", "project_id", "project_path", "doc_type", "title", "source_path", "snippet", "score"}


@pytest.fixture(autouse=True)
def fresh_modules(cfab_dir):
    purge_cli_modules()
    yield


@pytest.fixture
def seeded(cfab_dir):
    seed_knowledge(cfab_dir)
    purge_cli_modules()
    return cfab_dir


def _db_reader(cfab_dir):
    from cfab_cli.search.database import Database
    from cfab_cli.search.reader import KnowledgeReader

    return Database(cfab_dir / "knowledge.db"), KnowledgeReader(cfab_dir / "knowledge")


def _build(cfab_dir, model) -> int:
    from cfab_cli.search.vector import VectorIndex

    with patch("cfab_cli.search.vector.get_model", return_value=model):
        return VectorIndex(*_db_reader(cfab_dir)).build_index(show_progress=False)


def _fail_runtime_import(monkeypatch, exc: ImportError | None = None) -> None:
    exc = exc or ImportError("No module named 'onnxruntime'", name="onnxruntime")
    real_import = builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name == "onnxruntime":
            raise exc
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)


def _search(cfab_dir, query, mode):
    result = invoke(cfab_dir, ["search", query, "--mode", mode])
    assert result.exit_code == 0, result.output
    return json.loads(result.output)


def _run(cfab_dir, query, mode):
    from cfab_cli.verbs.search import _run_search

    return _run_search(cfab_dir=cfab_dir, query=query, mode=mode, project_id=None, doc_type=None, limit=10)


def _count(cfab_dir, table):
    db, _ = _db_reader(cfab_dir)
    with db.connection() as conn:
        return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


def test_R6_T1_get_model_loads_once_across_two_calls(monkeypatch):
    from cfab_cli.search import embedder, vector

    sentinel = object()
    calls = []
    monkeypatch.setattr(embedder, "load_embedder", lambda: calls.append(1) or sentinel)
    monkeypatch.setattr(vector, "_model", None)
    assert vector.get_model() is sentinel
    assert vector.get_model() is sentinel
    assert calls == [1]


def test_R6_T2_failed_load_is_not_cached(monkeypatch):
    from cfab_cli.search import embedder, vector
    from cfab_cli.search.model_store import ModelNotFoundError

    sentinel = object()
    calls = []

    def load():
        calls.append(1)
        if len(calls) == 1:
            raise ModelNotFoundError("no model")
        return sentinel

    monkeypatch.setattr(embedder, "load_embedder", load)
    monkeypatch.setattr(vector, "_model", None)
    with pytest.raises(ModelNotFoundError):
        vector.get_model()
    assert vector.get_model() is sentinel
    assert len(calls) == 2


def test_R6_T3_build_index_passes_texts_and_show_progress_bar_only(seeded):
    from cfab_cli.search.vector import VectorIndex

    model = StubModel()
    with patch("cfab_cli.search.vector.get_model", return_value=model):
        VectorIndex(*_db_reader(seeded)).build_index(show_progress=True)
    assert len(model.calls) == 1
    args, kwargs = model.calls[0]
    assert len(args) == 1 and isinstance(args[0], list) and all(isinstance(t, str) for t in args[0])
    assert kwargs == {"show_progress_bar": True}


def test_R6_T4_search_passes_a_one_item_list_and_no_keyword(seeded):
    from cfab_cli.search.vector import VectorIndex

    model = StubModel()
    with patch("cfab_cli.search.vector.get_model", return_value=model):
        index = VectorIndex(*_db_reader(seeded))
        index.build_index(show_progress=False)
        model.calls.clear()
        index.search("auth tokens")
    assert model.calls == [((["auth tokens"],), {})]


def test_R6_T5_flush_dirty_passes_chunks_and_show_progress_false(seeded):
    from cfab_cli.search.vector import VectorIndex

    model = StubModel()
    db, reader = _db_reader(seeded)
    with patch("cfab_cli.search.vector.get_model", return_value=model):
        index = VectorIndex(db, reader)
        index.build_index(show_progress=False)
        with db.connection() as conn:
            path = conn.execute("SELECT path FROM documents LIMIT 1").fetchone()[0]
            db.mark_dirty(conn, path)
            dirty = db.drain_dirty(conn)
            conn.commit()
        model.calls.clear()
        index.flush_dirty(dirty)
    assert model.calls
    for args, kwargs in model.calls:
        assert len(args) == 1 and all(isinstance(t, str) for t in args[0])
        assert kwargs == {"show_progress_bar": False}


def test_R6_T6_build_index_records_embed_seconds_and_returns_count(seeded):
    from cfab_cli.search.vector import VectorIndex

    with patch("cfab_cli.search.vector.get_model", return_value=StubModel()):
        index = VectorIndex(*_db_reader(seeded))
        n = index.build_index(show_progress=False)
    assert n == _count(seeded, "embeddings") and n >= 2
    assert isinstance(index.last_embed_seconds, float) and index.last_embed_seconds >= 0


def test_R6_T7_embed_seconds_uses_the_monotonic_clock(seeded):
    from cfab_cli.search import vector

    with patch.object(vector, "get_model", return_value=StubModel()), \
            patch.object(vector, "monotonic", side_effect=[100.0, 102.5]):
        index = vector.VectorIndex(*_db_reader(seeded))
        index.build_index(show_progress=False)
    assert index.last_embed_seconds == 2.5


def test_R6_T8_importing_vector_leaves_hf_hub_offline_unset(monkeypatch):
    monkeypatch.delenv("HF_HUB_OFFLINE", raising=False)
    purge_cli_modules()
    import cfab_cli.search.vector  # noqa: F401

    assert "HF_HUB_OFFLINE" not in os.environ


def test_R6_T9_vector_and_search_no_longer_name_the_old_stack():
    for rel in ("cfab_cli/search/vector.py", "cfab_cli/verbs/search.py"):
        text = (CLI_ROOT / rel).read_text(encoding="utf-8")
        for banned in ("sentence_transformers", "SentenceTransformer", "sentence-transformers", "HF_HUB_OFFLINE"):
            assert banned not in text, (rel, banned)


def test_R6_T10_keyword_mode_without_runtime_never_imports_embedder(seeded, monkeypatch):
    _fail_runtime_import(monkeypatch)
    data = _search(seeded, "auth", "keyword")
    assert data["mode"] == "keyword" and data["result_count"] >= 1
    assert data.get("degraded") is not True
    assert "cfab_cli.search.embedder" not in sys.modules


def test_R6_T11_semantic_without_onnxruntime_degrades_with_runtime_reason(seeded, monkeypatch):
    _fail_runtime_import(monkeypatch)
    data = _search(seeded, "auth", "semantic")
    assert data["mode"] == "keyword" and data["degraded"] is True
    assert data["degraded_reason"] == "search runtime not installed (onnxruntime); semantic search unavailable"
    assert data["available_modes"] == ["keyword"]


def test_R6_T12_nameless_import_error_puts_its_text_in_the_reason(seeded):
    with patch("cfab_cli.search.embedder.ensure_runtime",
               side_effect=ImportError("libonnxruntime.so: cannot open shared object")):
        data = _search(seeded, "auth", "semantic")
    assert data["degraded"] is True
    assert data["degraded_reason"].startswith("search runtime not installed (")
    assert "libonnxruntime.so: cannot open shared object" in data["degraded_reason"]


def _assert_model_reason(data):
    assert data["mode"] == "keyword" and data["degraded"] is True
    assert data["degraded_reason"].startswith("embedding model not available:")
    assert "all-MiniLM-L6-v2" in data["degraded_reason"]
    assert "cfab model fetch" in data["degraded_reason"]


def test_R6_T13_semantic_with_no_model_degrades_with_model_reason(seeded):
    data = _search(seeded, "auth", "semantic")
    _assert_model_reason(data)
    assert data["available_modes"] == ["keyword"]


def test_R6_T14_hybrid_with_no_model_degrades_the_same_way(seeded):
    _assert_model_reason(_search(seeded, "auth", "hybrid"))


def test_R6_T15_auto_with_no_model_returns_degraded_keyword_hits(seeded):
    data = _search(seeded, "auth", "auto")
    assert data["mode"] == "keyword" and data["result_count"] >= 1
    assert data["degraded"] is True


def test_R6_T16_model_without_embeddings_degrades_with_rebuild_reason(seeded):
    model = MagicMock()
    with patch("cfab_cli.search.vector.get_model", return_value=model):
        data = _search(seeded, "auth", "semantic")
    assert data["mode"] == "keyword" and data["degraded"] is True
    assert "rebuild" in data["degraded_reason"].lower()
    model.encode.assert_not_called()


def test_R6_T17_semantic_with_model_and_embeddings_is_undegraded(seeded):
    _build(seeded, StubModel())
    with patch("cfab_cli.search.vector.get_model", return_value=StubModel()):
        data = _search(seeded, "auth", "semantic")
    assert data["mode"] == "semantic" and "degraded" not in data
    assert data["results"] and all(set(r) == RESULT_KEYS for r in data["results"])


def _assert_tuple(value, mode, degraded):
    assert isinstance(value, tuple) and len(value) == 4
    results, effective, flag, reason = value
    assert isinstance(results, list) and isinstance(effective, str) and isinstance(flag, bool)
    assert reason is None or isinstance(reason, str)
    assert (effective, flag) == (mode, degraded)


def test_R6_T18_run_search_returns_a_4_tuple_on_every_outcome(seeded, monkeypatch):
    with monkeypatch.context() as mp:
        _fail_runtime_import(mp)
        _assert_tuple(_run(seeded, "auth", "keyword"), "keyword", False)
        _assert_tuple(_run(seeded, "auth", "semantic"), "keyword", True)
    _assert_tuple(_run(seeded, "auth", "semantic"), "keyword", True)
    _assert_tuple(_run(seeded, "auth", "hybrid"), "keyword", True)
    _assert_tuple(_run(seeded, "auth", "auto"), "keyword", True)
    with patch("cfab_cli.search.vector.get_model", return_value=MagicMock()):
        _assert_tuple(_run(seeded, "auth", "semantic"), "keyword", True)
    _build(seeded, StubModel())
    with patch("cfab_cli.search.vector.get_model", return_value=StubModel()):
        _assert_tuple(_run(seeded, "auth", "semantic"), "semantic", False)


def test_R6_T19_no_model_semantic_search_attempts_no_connection(seeded, monkeypatch):
    sockets = ConnectionRecorder().install(monkeypatch)
    _assert_model_reason(_search(seeded, "auth", "semantic"))
    assert sockets.attempts == []


def test_R6_T20_search_never_calls_the_download_code(seeded, monkeypatch):
    from cfab_cli.search import model_store

    opened = []

    def opener(*args, **kwargs):
        opened.append(args)
        raise AssertionError("search must never download")

    monkeypatch.setattr(model_store, "open_url", opener)
    for mode in ("semantic", "hybrid", "auto"):
        _search(seeded, "auth", mode)
    assert opened == []


def test_R6_T21_availability_goes_through_vector_get_model(seeded, monkeypatch):
    from cfab_cli.search import model_store

    _build(seeded, StubModel())

    def refuse():
        raise AssertionError("resolve() must not be called when get_model is patched")

    monkeypatch.setattr(model_store, "resolve", refuse)
    with patch("cfab_cli.search.vector.get_model", return_value=StubModel()):
        data = _search(seeded, "auth", "semantic")
    assert data["mode"] == "semantic" and "degraded" not in data


def _raw_rows(cfab_dir):
    db, _ = _db_reader(cfab_dir)
    with db.connection() as conn:
        return [tuple(bytes(v) if isinstance(v, (bytes, memoryview)) else v for v in row)
                for row in conn.execute(
                    "SELECT path, chunk_ord, vec, chunk_text FROM embeddings ORDER BY path, chunk_ord")]


def test_R6_T22_searching_rewrites_no_embeddings(seeded):
    _build(seeded, StubModel())
    before = _raw_rows(seeded)
    with patch("cfab_cli.search.vector.get_model", return_value=StubModel()):
        first = _search(seeded, "auth", "semantic")
    with patch("cfab_cli.search.vector.get_model", return_value=StubModel()):
        second = _search(seeded, "auth", "semantic")
    assert [(r["path"], r["score"]) for r in first["results"]] == \
        [(r["path"], r["score"]) for r in second["results"]]
    assert _raw_rows(seeded) == before


def test_R6_T23_a_search_writes_nothing_to_the_embedding_tables(seeded):
    n = _build(seeded, StubModel())
    with patch("cfab_cli.search.vector.get_model", return_value=StubModel()):
        for mode in ("keyword", "semantic", "hybrid"):
            _search(seeded, "auth", mode)
    assert _count(seeded, "embeddings") == n
    assert _count(seeded, "embeddings_dirty") == 0


def test_R6_T24_embedding_table_columns_are_unchanged(tmp_path):
    from cfab_cli.search.database import Database

    db = Database(tmp_path / "fresh.db")
    with db.connection() as conn:
        emb = [r[1] for r in conn.execute("PRAGMA table_info(embeddings)")]
        dirty = [r[1] for r in conn.execute("PRAGMA table_info(embeddings_dirty)")]
    assert emb == ["path", "chunk_ord", "vec", "chunk_text"]
    assert dirty == ["path", "op", "marked_at"]
