"""R1 — Search engine core: transport-neutral shared modules.

Tests cover:
  - config.py: CFAB_DIR resolution (env var / deprecated fallback / default)
  - reader.py: KnowledgeReader.get_project_path()
  - database.py: schema creation, upsert/delete/mark_dirty/drain_dirty
  - indexer.py: index_all(), _classify_doc() (integration fix)
  - fts.py: FTSSearch.search()
"""

from __future__ import annotations

import json
import importlib
import sys
from pathlib import Path

import pytest


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def reload_search_modules(cfab_dir, monkeypatch):
    """Reload all cfab_cli.search.* modules after CFAB_DIR is set."""
    for mod_name in list(sys.modules):
        if mod_name.startswith("cfab_cli"):
            del sys.modules[mod_name]
    yield


# ---------------------------------------------------------------------------
# config.py
# ---------------------------------------------------------------------------


class TestSearchConfig:
    def test_reads_cfab_dir_env(self, cfab_dir, monkeypatch):
        for mod in list(sys.modules):
            if "cfab_cli.search.config" in mod:
                del sys.modules[mod]
        import cfab_cli.search.config as cfg
        assert cfg.CFAB_DIR == cfab_dir

    def test_cfab_root_fallback(self, tmp_path, monkeypatch):
        """CFAB_ROOT is accepted as a deprecated fallback when CFAB_DIR is absent."""
        fallback = tmp_path / "root_fallback"
        fallback.mkdir()
        monkeypatch.delenv("CFAB_DIR", raising=False)
        monkeypatch.setenv("CFAB_ROOT", str(fallback))
        for mod in list(sys.modules):
            if "cfab_cli.search" in mod:
                del sys.modules[mod]
        import cfab_cli.search.config as cfg
        assert cfg.CFAB_DIR == fallback

    def test_defaults(self, cfab_dir):
        import cfab_cli.search.config as cfg
        assert cfg.DEFAULT_SEARCH_LIMIT == 20
        assert cfg.EMBEDDING_MODEL == "all-MiniLM-L6-v2"
        assert cfg.RRF_K == 60
        assert cfg.CHUNK_MAX_CHARS == 1000
        assert cfg.SNIPPET_LEN == 300

    def test_no_embeddings_path(self, cfab_dir):
        import cfab_cli.search.config as cfg
        assert not hasattr(cfg, "EMBEDDINGS_PATH")

    def test_db_path_under_cfab_dir(self, cfab_dir):
        import cfab_cli.search.config as cfg
        assert cfg.DB_PATH == cfab_dir / "knowledge.db"


# ---------------------------------------------------------------------------
# reader.py
# ---------------------------------------------------------------------------


class TestKnowledgeReader:
    def test_get_project_path_found(self, cfab_dir):
        from cfab_cli.search.reader import KnowledgeReader

        knowledge_dir = cfab_dir / "knowledge"
        knowledge_dir.mkdir(parents=True)
        projects_file = knowledge_dir / "projects.json"
        projects_file.write_text(json.dumps({
            "projects": [
                {"id": "proj-a", "path": "/some/path", "branch": "main"},
            ]
        }))

        reader = KnowledgeReader(knowledge_dir)
        result = reader.get_project_path("proj-a")
        assert (result["path"], result["branch"]) == ("/some/path", "main")
        assert result["source"] == "legacy_absolute"

    def test_get_project_path_missing(self, cfab_dir):
        from cfab_cli.search.reader import KnowledgeReader

        knowledge_dir = cfab_dir / "knowledge"
        knowledge_dir.mkdir(parents=True)
        (knowledge_dir / "projects.json").write_text(json.dumps({"projects": []}))

        reader = KnowledgeReader(knowledge_dir)
        assert reader.get_project_path("nonexistent") is None

    def test_get_project_path_no_file(self, cfab_dir):
        from cfab_cli.search.reader import KnowledgeReader

        reader = KnowledgeReader(cfab_dir / "knowledge")
        assert reader.get_project_path("anything") is None


# ---------------------------------------------------------------------------
# database.py
# ---------------------------------------------------------------------------


class TestDatabase:
    def _make_db(self, cfab_dir):
        from cfab_cli.search.database import Database
        return Database(cfab_dir / "knowledge.db")

    def test_schema_creation(self, cfab_dir):
        db = self._make_db(cfab_dir)
        with db.connection() as conn:
            tables = {
                row[0] for row in
                conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
            }
        assert "documents" in tables
        assert "index_meta" in tables
        assert "embeddings" in tables
        assert "embeddings_dirty" in tables

    def test_upsert_document_insert(self, cfab_dir):
        db = self._make_db(cfab_dir)
        with db.connection() as conn:
            db.upsert_document(conn, "projects/p1/systems/s.md", "p1", "system", "S", "# S", None, "2024-01-01")
            conn.commit()
        assert db.get_document_count() == 1

    def test_upsert_document_update(self, cfab_dir):
        db = self._make_db(cfab_dir)
        with db.connection() as conn:
            db.upsert_document(conn, "a.md", "p", "system", "Old", "old", None, "t")
            conn.commit()
        with db.connection() as conn:
            db.upsert_document(conn, "a.md", "p", "system", "New", "new", None, "t2")
            conn.commit()
        assert db.get_document_count() == 1
        with db.connection() as conn:
            row = conn.execute("SELECT title FROM documents WHERE path='a.md'").fetchone()
        assert row["title"] == "New"

    def test_delete_document(self, cfab_dir):
        db = self._make_db(cfab_dir)
        with db.connection() as conn:
            db.upsert_document(conn, "del.md", None, "other", "T", "c", None, "t")
            conn.commit()
        with db.connection() as conn:
            db.delete_document(conn, "del.md")
            conn.commit()
        assert db.get_document_count() == 0

    def test_mark_dirty_and_drain(self, cfab_dir):
        db = self._make_db(cfab_dir)
        with db.connection() as conn:
            db.mark_dirty(conn, "a.md", "upsert")
            db.mark_dirty(conn, "b.md", "delete")
            conn.commit()
        with db.connection() as conn:
            dirty = db.drain_dirty(conn)
            conn.commit()
        paths = {d["path"] for d in dirty}
        ops = {d["op"] for d in dirty}
        assert paths == {"a.md", "b.md"}
        assert ops == {"upsert", "delete"}

    def test_drain_clears_ledger(self, cfab_dir):
        db = self._make_db(cfab_dir)
        with db.connection() as conn:
            db.mark_dirty(conn, "x.md")
            conn.commit()
        with db.connection() as conn:
            db.drain_dirty(conn)
            conn.commit()
        with db.connection() as conn:
            count = conn.execute("SELECT COUNT(*) FROM embeddings_dirty").fetchone()[0]
        assert count == 0


# ---------------------------------------------------------------------------
# indexer.py
# ---------------------------------------------------------------------------


class TestIndexer:
    def _setup_knowledge(self, cfab_dir):
        kd = cfab_dir / "knowledge"
        proj = kd / "projects" / "myproj"
        (proj / "systems").mkdir(parents=True)
        (proj / "systems" / "auth.md").write_text("# Auth System\nContent here.")
        (proj / "code-map").mkdir(parents=True)
        (proj / "code-map" / "index.md").write_text("# Code Map\nroot.")
        (kd / "integrations").mkdir(parents=True)
        (kd / "integrations" / "api-bridge.md").write_text("# API Bridge\nIntegration doc.")
        # CANDIDATES file should be skipped
        (proj / "systems" / "CANDIDATES.md").write_text("# Candidates")
        return kd

    def test_index_all_returns_count(self, cfab_dir):
        from cfab_cli.search.database import Database
        from cfab_cli.search.reader import KnowledgeReader
        from cfab_cli.search.indexer import Indexer

        kd = self._setup_knowledge(cfab_dir)
        db = Database(cfab_dir / "knowledge.db")
        reader = KnowledgeReader(kd)
        indexer = Indexer(db, reader)
        n = indexer.index_all()
        assert n >= 3  # auth.md, code-map/index.md, integrations/api-bridge.md

    def test_classify_integration_no_leading_slash(self, cfab_dir):
        """_classify_doc must classify 'integrations/foo.md' as 'integration'."""
        from cfab_cli.search.database import Database
        from cfab_cli.search.reader import KnowledgeReader
        from cfab_cli.search.indexer import Indexer

        db = Database(cfab_dir / "knowledge.db")
        reader = KnowledgeReader(cfab_dir / "knowledge")
        indexer = Indexer(db, reader)
        assert indexer._classify_doc("integrations/my-integration.md") == "integration"
        assert indexer._classify_doc("projects/p/systems/s.md") == "system"
        assert indexer._classify_doc("projects/p/code-map/index.md") == "code-map"

    def test_candidates_skipped(self, cfab_dir):
        from cfab_cli.search.database import Database
        from cfab_cli.search.reader import KnowledgeReader
        from cfab_cli.search.indexer import Indexer

        kd = self._setup_knowledge(cfab_dir)
        db = Database(cfab_dir / "knowledge.db")
        reader = KnowledgeReader(kd)
        indexer = Indexer(db, reader)
        indexer.index_all()
        with db.connection() as conn:
            paths = [r["path"] for r in conn.execute("SELECT path FROM documents").fetchall()]
        assert not any("CANDIDATES" in p for p in paths)


# ---------------------------------------------------------------------------
# fts.py
# ---------------------------------------------------------------------------


class TestFTSSearch:
    def _build_index(self, cfab_dir):
        from cfab_cli.search.database import Database
        from cfab_cli.search.reader import KnowledgeReader
        from cfab_cli.search.indexer import Indexer

        kd = cfab_dir / "knowledge"
        proj = kd / "projects" / "p1"
        (proj / "systems").mkdir(parents=True)
        (proj / "systems" / "auth.md").write_text("# Authentication\nHandles user login.")
        db = Database(cfab_dir / "knowledge.db")
        reader = KnowledgeReader(kd)
        Indexer(db, reader).index_all()
        return db, reader

    def test_search_returns_results(self, cfab_dir):
        from cfab_cli.search.fts import FTSSearch

        db, reader = self._build_index(cfab_dir)
        fts = FTSSearch(db, reader)
        results = fts.search("authentication")
        assert len(results) >= 1
        assert results[0]["doc_type"] == "system"

    def test_empty_query_returns_empty(self, cfab_dir):
        from cfab_cli.search.fts import FTSSearch

        db, reader = self._build_index(cfab_dir)
        fts = FTSSearch(db, reader)
        assert fts.search("") == []

    def test_escape_strips_fts5_specials(self, cfab_dir):
        from cfab_cli.search.fts import FTSSearch
        from cfab_cli.search.database import Database
        from cfab_cli.search.reader import KnowledgeReader

        db = Database(cfab_dir / "knowledge.db")
        reader = KnowledgeReader(cfab_dir / "knowledge")
        fts = FTSSearch(db, reader)
        escaped = fts._escape_query('hello "world" + foo')
        assert '"' not in escaped
        assert '+' not in escaped
