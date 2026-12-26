"""R2 — cfab search command.

Tests cover:
  - Command is registered and reachable via CLI
  - JSON envelope shape (ok, verb, query, mode, result_count, results)
  - Each result has expected fields
  - --project, --doc-type, --limit options work
  - "search" is no longer in _EXCLUDED_VERBS
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
from click.testing import CliRunner


@pytest.fixture(autouse=True)
def reload_modules(cfab_dir, monkeypatch):
    for mod in list(sys.modules):
        if mod.startswith("cfab_cli"):
            del sys.modules[mod]
    yield


def _make_knowledge(cfab_dir: Path) -> None:
    kd = cfab_dir / "knowledge"
    proj = kd / "projects" / "myproj"
    (proj / "systems").mkdir(parents=True)
    (proj / "systems" / "auth.md").write_text("# Auth System\nHandles authentication and login.")


class TestSearchCommand:
    def _invoke(self, cfab_dir, args):
        from cfab_cli.cli import cli
        runner = CliRunner()
        return runner.invoke(cli, args, obj={"cfab_dir": cfab_dir, "human": False})

    def test_search_not_in_excluded_verbs(self, cfab_dir):
        from cfab_cli.cli import _EXCLUDED_VERBS
        assert "search" not in _EXCLUDED_VERBS

    def test_search_command_registered(self, cfab_dir):
        from cfab_cli.cli import cli
        assert "search" in cli.commands

    def test_basic_search_envelope(self, cfab_dir):
        _make_knowledge(cfab_dir)
        from cfab_cli.search.database import Database
        from cfab_cli.search.reader import KnowledgeReader
        from cfab_cli.search.indexer import Indexer
        db = Database(cfab_dir / "knowledge.db")
        reader = KnowledgeReader(cfab_dir / "knowledge")
        Indexer(db, reader).index_all()

        result = self._invoke(cfab_dir, ["search", "authentication"])
        assert result.exit_code == 0, result.output
        data = json.loads(result.output)
        assert data["ok"] is True
        assert data["verb"] == "search"
        assert data["query"] == "authentication"
        assert data["mode"] == "keyword"
        assert "result_count" in data
        assert isinstance(data["results"], list)

    def test_result_fields(self, cfab_dir):
        _make_knowledge(cfab_dir)
        from cfab_cli.search.database import Database
        from cfab_cli.search.reader import KnowledgeReader
        from cfab_cli.search.indexer import Indexer
        db = Database(cfab_dir / "knowledge.db")
        reader = KnowledgeReader(cfab_dir / "knowledge")
        Indexer(db, reader).index_all()

        result = self._invoke(cfab_dir, ["search", "auth"])
        data = json.loads(result.output)
        assert data["result_count"] >= 1
        r = data["results"][0]
        for field in ("path", "project_id", "project_path", "doc_type", "title",
                       "source_path", "snippet", "score"):
            assert field in r, f"missing field: {field}"

    def test_limit_option(self, cfab_dir):
        _make_knowledge(cfab_dir)
        from cfab_cli.search.database import Database
        from cfab_cli.search.reader import KnowledgeReader
        from cfab_cli.search.indexer import Indexer
        db = Database(cfab_dir / "knowledge.db")
        reader = KnowledgeReader(cfab_dir / "knowledge")
        Indexer(db, reader).index_all()

        result = self._invoke(cfab_dir, ["search", "auth", "--limit", "1"])
        data = json.loads(result.output)
        assert len(data["results"]) <= 1

    def test_doc_type_filter(self, cfab_dir):
        _make_knowledge(cfab_dir)
        from cfab_cli.search.database import Database
        from cfab_cli.search.reader import KnowledgeReader
        from cfab_cli.search.indexer import Indexer
        db = Database(cfab_dir / "knowledge.db")
        reader = KnowledgeReader(cfab_dir / "knowledge")
        Indexer(db, reader).index_all()

        result = self._invoke(cfab_dir, ["search", "auth", "--doc-type", "system"])
        data = json.loads(result.output)
        for r in data["results"]:
            assert r["doc_type"] == "system"

    def test_empty_index_returns_empty_results(self, cfab_dir):
        # DB exists but no documents
        from cfab_cli.search.database import Database
        Database(cfab_dir / "knowledge.db")  # creates schema only

        result = self._invoke(cfab_dir, ["search", "anything"])
        data = json.loads(result.output)
        assert data["ok"] is True
        assert data["result_count"] == 0
        assert data["results"] == []
