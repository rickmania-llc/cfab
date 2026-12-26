"""R5 — SQLite BLOB embeddings storage.

Tests cover:
  - embeddings table exists in schema (via database.py)
  - embeddings_dirty table exists in schema
  - VectorIndex.build_index() writes BLOB rows to knowledge.db (mocked model)
  - VectorIndex._load_embeddings() reads BLOB rows into numpy arrays
  - VectorIndex.embeddings_exist() returns True/False correctly
  - VectorIndex.flush_dirty() updates BLOB rows incrementally
  - No EMBEDDINGS_PATH file is created (all BLOB-based)
"""

from __future__ import annotations

import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest


@pytest.fixture(autouse=True)
def reload_modules(cfab_dir, monkeypatch):
    for mod in list(sys.modules):
        if mod.startswith("cfab_cli"):
            del sys.modules[mod]
    yield


def _seed_documents(cfab_dir):
    """Insert some test documents into the DB."""
    from cfab_cli.search.database import Database
    from cfab_cli.search.reader import KnowledgeReader
    from cfab_cli.search.indexer import Indexer

    kd = cfab_dir / "knowledge"
    proj = kd / "projects" / "p1" / "systems"
    proj.mkdir(parents=True)
    (proj / "auth.md").write_text("# Auth\nLogin handling.")
    (proj / "billing.md").write_text("# Billing\nPayment processing.")

    db = Database(cfab_dir / "knowledge.db")
    reader = KnowledgeReader(kd)
    Indexer(db, reader).index_all()
    return db, reader


def _make_mock_model(dim=4):
    """Create a mock SentenceTransformer that returns small float32 embeddings."""
    import numpy as np
    mock = MagicMock()
    def mock_encode(texts, show_progress_bar=False):
        n = len(texts)
        vecs = np.random.rand(n, dim).astype("float32")
        # Normalise to unit norm
        norms = np.linalg.norm(vecs, axis=1, keepdims=True)
        return vecs / (norms + 1e-12)
    mock.encode.side_effect = mock_encode
    return mock


class TestSchemaHasEmbeddingsTables:
    def test_embeddings_table_exists(self, cfab_dir):
        from cfab_cli.search.database import Database
        db = Database(cfab_dir / "knowledge.db")
        with db.connection() as conn:
            tables = {r[0] for r in
                      conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        assert "embeddings" in tables
        assert "embeddings_dirty" in tables

    def test_embeddings_table_schema(self, cfab_dir):
        from cfab_cli.search.database import Database
        db = Database(cfab_dir / "knowledge.db")
        with db.connection() as conn:
            cols = {r[1] for r in conn.execute("PRAGMA table_info(embeddings)").fetchall()}
        assert {"path", "chunk_ord", "vec", "chunk_text"} <= cols

    def test_no_embeddings_path_config(self, cfab_dir):
        """EMBEDDINGS_PATH must not be present in search config."""
        import cfab_cli.search.config as cfg
        assert not hasattr(cfg, "EMBEDDINGS_PATH")


class TestVectorBlobStorage:
    def test_build_index_writes_blob_rows(self, cfab_dir):
        db, reader = _seed_documents(cfab_dir)
        mock_model = _make_mock_model()

        with patch("cfab_cli.search.vector.get_model", return_value=mock_model):
            from cfab_cli.search.vector import VectorIndex
            vi = VectorIndex(db, reader)
            chunk_count = vi.build_index(show_progress=False)

        assert chunk_count >= 2
        with db.connection() as conn:
            n = conn.execute("SELECT COUNT(*) FROM embeddings").fetchone()[0]
        assert n == chunk_count

    def test_build_index_no_file_created(self, cfab_dir):
        """build_index must NOT create an embeddings.npz file."""
        db, reader = _seed_documents(cfab_dir)
        mock_model = _make_mock_model()

        with patch("cfab_cli.search.vector.get_model", return_value=mock_model):
            from cfab_cli.search.vector import VectorIndex
            vi = VectorIndex(db, reader)
            vi.build_index(show_progress=False)

        assert not (cfab_dir / "embeddings.npz").exists()

    def test_embeddings_exist_true_after_build(self, cfab_dir):
        db, reader = _seed_documents(cfab_dir)
        mock_model = _make_mock_model()

        with patch("cfab_cli.search.vector.get_model", return_value=mock_model):
            from cfab_cli.search.vector import VectorIndex
            vi = VectorIndex(db, reader)
            vi.build_index(show_progress=False)
            assert vi.embeddings_exist() is True

    def test_embeddings_exist_false_when_empty(self, cfab_dir):
        from cfab_cli.search.database import Database
        from cfab_cli.search.reader import KnowledgeReader
        from cfab_cli.search.vector import VectorIndex

        db = Database(cfab_dir / "knowledge.db")
        reader = KnowledgeReader(cfab_dir / "knowledge")
        vi = VectorIndex(db, reader)
        assert vi.embeddings_exist() is False

    def test_load_embeddings_returns_false_when_empty(self, cfab_dir):
        from cfab_cli.search.database import Database
        from cfab_cli.search.reader import KnowledgeReader
        from cfab_cli.search.vector import VectorIndex

        db = Database(cfab_dir / "knowledge.db")
        reader = KnowledgeReader(cfab_dir / "knowledge")
        vi = VectorIndex(db, reader)
        with db.connection() as conn:
            result = vi._load_embeddings(conn)
        assert result is False

    def test_load_embeddings_returns_true_after_build(self, cfab_dir):
        db, reader = _seed_documents(cfab_dir)
        mock_model = _make_mock_model()

        with patch("cfab_cli.search.vector.get_model", return_value=mock_model):
            from cfab_cli.search.vector import VectorIndex
            vi = VectorIndex(db, reader)
            vi.build_index(show_progress=False)
            vi._embeddings = None  # reset cache
            with db.connection() as conn:
                result = vi._load_embeddings(conn)
        assert result is True

    def test_search_raises_no_embeddings_error_when_empty(self, cfab_dir):
        from cfab_cli.search.database import Database
        from cfab_cli.search.reader import KnowledgeReader
        from cfab_cli.search.vector import VectorIndex, NoEmbeddingsError

        db = Database(cfab_dir / "knowledge.db")
        reader = KnowledgeReader(cfab_dir / "knowledge")
        vi = VectorIndex(db, reader)

        with pytest.raises(NoEmbeddingsError):
            vi.search("anything")

    def test_flush_dirty_updates_blobs(self, cfab_dir):
        db, reader = _seed_documents(cfab_dir)
        mock_model = _make_mock_model()

        with patch("cfab_cli.search.vector.get_model", return_value=mock_model):
            from cfab_cli.search.vector import VectorIndex
            vi = VectorIndex(db, reader)
            vi.build_index(show_progress=False)

            with db.connection() as conn:
                count_before = conn.execute("SELECT COUNT(*) FROM embeddings").fetchone()[0]

            # Mark auth.md dirty
            dirty = [{"path": "projects/p1/systems/auth.md", "op": "upsert"}]
            updated = vi.flush_dirty(dirty)

            assert updated == 1
            with db.connection() as conn:
                count_after = conn.execute("SELECT COUNT(*) FROM embeddings").fetchone()[0]
            # Count may change slightly due to re-chunking but should be > 0
            assert count_after > 0
