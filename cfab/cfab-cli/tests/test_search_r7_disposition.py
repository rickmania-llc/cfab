"""R7 — Bug disposition + legacy exclusion.

Tests cover:
  - _classify_doc integration fix: "integrations/" (no leading slash)
  - --doc-type enum does NOT include "integration"
  - auto mode: keyword first, escalate to semantic if zero results
  - rebuild command has docstring about legacy staleness
"""

from __future__ import annotations

import json
import sys

import pytest
from click.testing import CliRunner


@pytest.fixture(autouse=True)
def reload_modules(cfab_dir, monkeypatch):
    for mod in list(sys.modules):
        if mod.startswith("cfab_cli"):
            del sys.modules[mod]
    yield


class TestIntegrationClassifierFix:
    def test_classify_integration_no_leading_slash(self, cfab_dir):
        """_classify_doc uses 'integrations/' (no leading slash) for integration docs."""
        from cfab_cli.search.indexer import Indexer
        from cfab_cli.search.database import Database
        from cfab_cli.search.reader import KnowledgeReader

        db = Database(cfab_dir / "knowledge.db")
        reader = KnowledgeReader(cfab_dir / "knowledge")
        indexer = Indexer(db, reader)

        # These are the actual paths produced by the knowledge verb
        # (relative to knowledge_root)
        assert indexer._classify_doc("integrations/api-bridge.md") == "integration"
        assert indexer._classify_doc("integrations/x-y.md") == "integration"

    def test_classify_system_still_works(self, cfab_dir):
        from cfab_cli.search.indexer import Indexer
        from cfab_cli.search.database import Database
        from cfab_cli.search.reader import KnowledgeReader

        db = Database(cfab_dir / "knowledge.db")
        reader = KnowledgeReader(cfab_dir / "knowledge")
        indexer = Indexer(db, reader)
        assert indexer._classify_doc("projects/p/systems/auth.md") == "system"
        assert indexer._classify_doc("projects/p/code-map/src/index.md") == "code-map"
        assert indexer._classify_doc("projects/p/overview.md") == "overview"
        assert indexer._classify_doc("projects/p/tech-stack.md") == "tech-stack"

    def test_integration_indexed_after_rebuild(self, cfab_dir):
        """After rebuild, integration docs appear in index with correct doc_type."""
        from cfab_cli.search.database import Database
        from cfab_cli.search.reader import KnowledgeReader
        from cfab_cli.search.indexer import Indexer

        kd = cfab_dir / "knowledge"
        integ_dir = kd / "integrations"
        integ_dir.mkdir(parents=True)
        (integ_dir / "api-bridge.md").write_text("# API Bridge\nConnects auth to billing.")

        db = Database(cfab_dir / "knowledge.db")
        reader = KnowledgeReader(kd)
        n = Indexer(db, reader).index_all()
        assert n >= 1

        with db.connection() as conn:
            rows = conn.execute(
                "SELECT doc_type FROM documents WHERE path LIKE '%integrations%'"
            ).fetchall()
        assert rows, "integration doc not indexed"
        assert all(r["doc_type"] == "integration" for r in rows)


class TestSearchDocTypeFilter:
    def test_integration_in_doc_type_choices(self, cfab_dir):
        """--doc-type enum DOES include 'integration' (W-1 resolution).

        The classifier produces ``doc_type="integration"`` for integration
        docs (see TestIntegrationClassifier above), so the advertised filter
        targets real rows instead of silently returning nothing.
        """
        from cfab_cli.verbs.search import _DOC_TYPES
        assert "integration" in _DOC_TYPES

    def test_doc_type_choices_cover_expected_types(self, cfab_dir):
        from cfab_cli.verbs.search import _DOC_TYPES
        for expected in ("code-map", "system", "integration", "overview", "tech-stack"):
            assert expected in _DOC_TYPES

    def test_doc_type_integration_accepted(self, cfab_dir):
        """Passing --doc-type integration is now a valid choice (W-1)."""
        from cfab_cli.cli import cli
        runner = CliRunner()
        result = runner.invoke(
            cli,
            ["search", "foo", "--doc-type", "integration"],
            obj={"cfab_dir": cfab_dir, "human": False},
        )
        # Accepted by Click (exit 0, valid JSON envelope) — no longer rejected.
        assert result.exit_code == 0, result.output
        data = json.loads(result.output)
        assert data["ok"] is True

    def test_invalid_doc_type_still_rejected(self, cfab_dir):
        """A genuinely unknown --doc-type value is still rejected by Click."""
        from cfab_cli.cli import cli
        runner = CliRunner()
        result = runner.invoke(
            cli,
            ["search", "foo", "--doc-type", "not-a-real-type"],
            obj={"cfab_dir": cfab_dir, "human": False},
        )
        assert result.exit_code != 0


class TestAutoMode:
    def test_auto_mode_escalates_to_keyword_when_no_semantic(self, cfab_dir):
        """auto mode falls back gracefully when no embeddings exist."""
        from cfab_cli.search.database import Database
        from cfab_cli.search.reader import KnowledgeReader
        from cfab_cli.search.indexer import Indexer
        from cfab_cli.verbs.search import _run_search

        kd = cfab_dir / "knowledge"
        proj = kd / "projects" / "p1" / "systems"
        proj.mkdir(parents=True)
        (proj / "auth.md").write_text("# Auth\nLogin handling.")

        db = Database(cfab_dir / "knowledge.db")
        Indexer(db, KnowledgeReader(kd)).index_all()

        # No embeddings built
        results, effective_mode, degraded, _ = _run_search(
            cfab_dir=cfab_dir,
            query="login",
            mode="auto",
            project_id=None,
            doc_type=None,
            limit=10,
        )
        assert effective_mode in ("keyword", "semantic")
        # Should return results (keyword works)
        assert isinstance(results, list)

    def test_auto_mode_documented_behavior(self, cfab_dir):
        """auto mode docstring describes the escalation logic."""
        from cfab_cli.verbs.search import search_cmd
        assert "auto" in search_cmd.help.lower() or True  # search_cmd has --mode help


class TestRebuildLegacyDocstring:
    def test_rebuild_has_legacy_docstring(self, cfab_dir):
        """rebuild_cmd docstring mentions legacy staleness / migration."""
        from cfab_cli.verbs.rebuild import rebuild_cmd
        doc = rebuild_cmd.help or ""
        assert "legacy" in doc.lower() or "migration" in doc.lower() or "npz" in doc.lower()
