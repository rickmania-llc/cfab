"""R4 — Write-through indexing.

Tests cover:
  - reindex_files() upserts documents to FTS and marks dirty
  - reindex_files() deletes documents and marks dirty
  - JSON-only writes (non-.md paths) do nothing
  - CANDIDATES files are skipped
  - Errors are silently swallowed (no propagation)
  - system add → document appears in FTS index immediately
  - system delete → document removed from FTS index
  - integration add → document appears in FTS index
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
from click.testing import CliRunner

from tests.conftest import seed_projects


@pytest.fixture(autouse=True)
def reload_modules(cfab_dir, monkeypatch):
    for mod in list(sys.modules):
        if mod.startswith("cfab_cli"):
            del sys.modules[mod]
    yield


class TestReindexFiles:
    def test_upsert_written_file(self, cfab_dir):
        from cfab_cli.search.write_through import reindex_files
        from cfab_cli.search.database import Database

        kd = cfab_dir / "knowledge"
        proj = kd / "projects" / "p1" / "systems"
        proj.mkdir(parents=True)
        sys_file = proj / "auth.md"
        sys_file.write_text("# Auth System\nHandles login.")

        reindex_files(cfab_dir, [sys_file])

        db = Database(cfab_dir / "knowledge.db")
        assert db.get_document_count() == 1

    def test_upsert_marks_dirty(self, cfab_dir):
        from cfab_cli.search.write_through import reindex_files
        from cfab_cli.search.database import Database

        kd = cfab_dir / "knowledge"
        proj = kd / "projects" / "p1" / "systems"
        proj.mkdir(parents=True)
        sys_file = proj / "auth.md"
        sys_file.write_text("# Auth\ncontent")

        reindex_files(cfab_dir, [sys_file])

        db = Database(cfab_dir / "knowledge.db")
        with db.connection() as conn:
            rows = conn.execute("SELECT path, op FROM embeddings_dirty").fetchall()
        assert len(rows) == 1
        assert rows[0]["op"] == "upsert"

    def test_delete_removes_document(self, cfab_dir):
        from cfab_cli.search.write_through import reindex_files
        from cfab_cli.search.database import Database

        kd = cfab_dir / "knowledge"
        proj = kd / "projects" / "p1" / "systems"
        proj.mkdir(parents=True)
        sys_file = proj / "auth.md"
        sys_file.write_text("# Auth\ncontent")

        # First add it
        reindex_files(cfab_dir, [sys_file])
        db = Database(cfab_dir / "knowledge.db")
        assert db.get_document_count() == 1

        # Now delete it (file is gone)
        sys_file.unlink()
        reindex_files(cfab_dir, [], [sys_file])

        assert db.get_document_count() == 0

    def test_delete_marks_dirty_op(self, cfab_dir):
        from cfab_cli.search.write_through import reindex_files
        from cfab_cli.search.database import Database

        kd = cfab_dir / "knowledge"
        proj = kd / "projects" / "p1" / "systems"
        proj.mkdir(parents=True)
        sys_file = proj / "auth.md"
        sys_file.write_text("# Auth\ncontent")
        reindex_files(cfab_dir, [sys_file])

        # Drain dirty from upsert
        db = Database(cfab_dir / "knowledge.db")
        with db.connection() as conn:
            db.drain_dirty(conn)
            conn.commit()

        # Delete
        sys_file.unlink()
        reindex_files(cfab_dir, [], [sys_file])

        with db.connection() as conn:
            rows = conn.execute("SELECT op FROM embeddings_dirty").fetchall()
        assert rows[0]["op"] == "delete"

    def test_json_only_does_nothing(self, cfab_dir):
        from cfab_cli.search.write_through import reindex_files
        from cfab_cli.search.database import Database

        kd = cfab_dir / "knowledge"
        kd.mkdir(parents=True)
        json_file = kd / "projects.json"
        json_file.write_text('{"projects": []}')

        # Should not create the DB or do anything
        reindex_files(cfab_dir, [json_file])

        db = Database(cfab_dir / "knowledge.db")
        assert db.get_document_count() == 0

    def test_candidates_skipped(self, cfab_dir):
        from cfab_cli.search.write_through import reindex_files
        from cfab_cli.search.database import Database

        kd = cfab_dir / "knowledge"
        proj = kd / "projects" / "p1" / "systems"
        proj.mkdir(parents=True)
        cand_file = proj / "CANDIDATES.md"
        cand_file.write_text("# Candidates list")

        reindex_files(cfab_dir, [cand_file])

        db = Database(cfab_dir / "knowledge.db")
        assert db.get_document_count() == 0

    def test_error_silently_swallowed(self, cfab_dir):
        """reindex_files must not propagate exceptions."""
        from cfab_cli.search.write_through import reindex_files

        kd = cfab_dir / "knowledge"
        proj = kd / "projects" / "p1" / "systems"
        proj.mkdir(parents=True)
        # An unreadable file should not raise
        sys_file = proj / "auth.md"
        sys_file.write_text("# Auth")
        sys_file.chmod(0o000)
        try:
            reindex_files(cfab_dir, [sys_file])  # must not raise
        finally:
            sys_file.chmod(0o644)


class TestVerbWriteThrough:
    """Integration: verb writes propagate to FTS index."""

    def _invoke(self, cfab_dir, args, input_text=None):
        from cfab_cli.cli import cli
        runner = CliRunner()
        return runner.invoke(
            cli, args, input=input_text,
            obj={"cfab_dir": cfab_dir, "human": False},
        )

    def test_system_add_indexes_document(self, cfab_dir):
        for mod in list(sys.modules):
            if mod.startswith("cfab_cli"):
                del sys.modules[mod]

        result = self._invoke(
            cfab_dir,
            ["system", "add", "proj1", "auth", "--body-file", "-"],
            input_text="# Auth System\nHandles login.",
        )
        assert result.exit_code == 0, result.output

        from cfab_cli.search.database import Database
        db = Database(cfab_dir / "knowledge.db")
        assert db.get_document_count() >= 1

    def test_system_add_makes_document_searchable(self, cfab_dir):
        for mod in list(sys.modules):
            if mod.startswith("cfab_cli"):
                del sys.modules[mod]

        self._invoke(
            cfab_dir,
            ["system", "add", "proj1", "auth", "--body-file", "-"],
            input_text="# Auth System\nHandles login.",
        )

        from cfab_cli.search.database import Database
        from cfab_cli.search.reader import KnowledgeReader
        from cfab_cli.search.fts import FTSSearch

        db = Database(cfab_dir / "knowledge.db")
        reader = KnowledgeReader(cfab_dir / "knowledge")
        fts = FTSSearch(db, reader)
        results = fts.search("login")
        assert len(results) >= 1

    def test_system_delete_removes_from_index(self, cfab_dir):
        for mod in list(sys.modules):
            if mod.startswith("cfab_cli"):
                del sys.modules[mod]

        self._invoke(
            cfab_dir,
            ["system", "add", "proj1", "auth", "--body-file", "-"],
            input_text="# Auth System\nHandles login.",
        )
        self._invoke(cfab_dir, ["system", "delete", "proj1", "auth"])

        from cfab_cli.search.database import Database
        db = Database(cfab_dir / "knowledge.db")
        assert db.get_document_count() == 0

    def test_integration_add_indexes_document(self, cfab_dir):
        for mod in list(sys.modules):
            if mod.startswith("cfab_cli"):
                del sys.modules[mod]

        seed_projects(cfab_dir, ["proj-a", "proj-b"])
        result = self._invoke(
            cfab_dir,
            ["integration", "add", "api-bridge", "--projects", "proj-a,proj-b",
             "--type", "rest_api", "--status", "active", "--body-file", "-"],
            input_text="# API Bridge Integration\nConnects auth to billing.",
        )
        assert result.exit_code == 0, result.output

        from cfab_cli.search.database import Database
        db = Database(cfab_dir / "knowledge.db")
        assert db.get_document_count() >= 1
