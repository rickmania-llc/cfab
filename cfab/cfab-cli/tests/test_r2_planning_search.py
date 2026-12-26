"""Requirement 2 (RD Req #2): planning-entity search discoverability (closes C4).

Covers:
- `search <name> --entity-type epic|quest|feature` resolves planning entities
  by name/slug on the keyword FTS path.
- Existing knowledge-only --doc-type search behavior is unchanged.
- --entity-type never escalates to semantic/hybrid (effective mode stays
  "keyword").
- `cfab rebuild --fts-only` backfills `entity_type` into a pre-R2 store
  (schema migration) and ingests planning entities.
- Unknown --entity-type value is rejected by the Click Choice.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest
from click.testing import CliRunner

from tests.conftest import make_epic, make_quest, make_feature


def invoke(cfab_dir: Path, args: list[str]) -> dict:
    from cfab_cli.cli import cli

    runner = CliRunner()
    result = runner.invoke(
        cli, args, catch_exceptions=False, obj={"human": False, "cfab_dir": cfab_dir}
    )
    return json.loads(result.output)


def invoke_raw(cfab_dir: Path, args: list[str]):
    from cfab_cli.cli import cli

    runner = CliRunner()
    return runner.invoke(cli, args, obj={"human": False, "cfab_dir": cfab_dir})


def _seed_planning_fixture(cfab_dir: Path) -> None:
    """Sanctioned fictional entities: epic checkout-v2, quest payment-research,
    feature cart-sync (per the RD's fixture-data policy)."""
    make_epic(cfab_dir, "checkout-v2", name="Checkout V2")
    make_quest(cfab_dir, "checkout-v2", "payment-research")
    make_feature(cfab_dir, "checkout-v2", "cart-sync")
    # make_epic/make_quest/make_feature write independent JSON files but do
    # not cross-link epic.json's quests[]/features[] arrays — the indexer
    # reads those arrays directly, so wire them up like a real cascade would.
    epic_file = cfab_dir / "planning" / "epics" / "checkout-v2" / "epic.json"
    epic_data = json.loads(epic_file.read_text())
    epic_data["quests"] = [{"slug": "payment-research", "name": "Payment Research", "status": "pending"}]
    epic_data["features"] = [{"slug": "cart-sync", "name": "Cart Sync", "status": "defined"}]
    epic_file.write_text(json.dumps(epic_data, indent=2), encoding="utf-8")


class TestEntityTypeSearch:
    def test_search_feature_by_name(self, cfab_dir: Path) -> None:
        _seed_planning_fixture(cfab_dir)
        invoke(cfab_dir, ["rebuild", "--fts-only"])
        data = invoke(cfab_dir, ["search", "cart-sync", "--entity-type", "feature"])
        assert data["ok"] is True
        assert data["result_count"] >= 1
        assert any(r["entity_type"] == "feature" and r["slug"] == "cart-sync" for r in data["results"])

    def test_search_quest_by_name(self, cfab_dir: Path) -> None:
        _seed_planning_fixture(cfab_dir)
        invoke(cfab_dir, ["rebuild", "--fts-only"])
        data = invoke(cfab_dir, ["search", "payment-research", "--entity-type", "quest"])
        assert data["ok"] is True
        assert any(
            r["entity_type"] == "quest" and r["slug"] == "payment-research"
            for r in data["results"]
        )

    def test_search_epic_by_name(self, cfab_dir: Path) -> None:
        _seed_planning_fixture(cfab_dir)
        invoke(cfab_dir, ["rebuild", "--fts-only"])
        data = invoke(cfab_dir, ["search", "checkout-v2", "--entity-type", "epic"])
        assert data["ok"] is True
        assert any(
            r["entity_type"] == "epic" and r["slug"] == "checkout-v2" and r["epic"] == "checkout-v2"
            for r in data["results"]
        )

    def test_entity_type_result_carries_epic_identity(self, cfab_dir: Path) -> None:
        """Result rows carry (entity_type, epic, slug) so the palette can open the entity."""
        _seed_planning_fixture(cfab_dir)
        invoke(cfab_dir, ["rebuild", "--fts-only"])
        data = invoke(cfab_dir, ["search", "cart-sync", "--entity-type", "feature"])
        row = next(r for r in data["results"] if r["slug"] == "cart-sync")
        assert row["epic"] == "checkout-v2"

    def test_entity_type_stays_on_keyword_path(self, cfab_dir: Path) -> None:
        """--entity-type must never escalate the palette query to semantic/hybrid."""
        _seed_planning_fixture(cfab_dir)
        invoke(cfab_dir, ["rebuild", "--fts-only"])
        data = invoke(cfab_dir, ["search", "cart-sync", "--entity-type", "feature"])
        assert data["mode"] == "keyword"

    def test_knowledge_doc_type_search_unchanged(self, cfab_dir: Path) -> None:
        """Existing knowledge-only --doc-type search keeps its result shape."""
        systems_dir = cfab_dir / "knowledge" / "projects" / "atlas-portal" / "systems"
        systems_dir.mkdir(parents=True, exist_ok=True)
        (systems_dir / "auth.md").write_text("# Auth System\n\nHandles login.\n", encoding="utf-8")
        invoke(cfab_dir, ["rebuild", "--fts-only"])
        data = invoke(cfab_dir, ["search", "Auth", "--doc-type", "system"])
        assert data["ok"] is True
        assert any(r["doc_type"] == "system" for r in data["results"])
        # entity_type must be null for a knowledge-doc row
        assert all(r.get("entity_type") is None for r in data["results"] if r["doc_type"] == "system")

    def test_unknown_entity_type_rejected_by_choice(self, cfab_dir: Path) -> None:
        result = invoke_raw(cfab_dir, ["search", "x", "--entity-type", "bogus"])
        assert result.exit_code != 0

    def test_no_results_for_unmatched_query(self, cfab_dir: Path) -> None:
        _seed_planning_fixture(cfab_dir)
        invoke(cfab_dir, ["rebuild", "--fts-only"])
        data = invoke(cfab_dir, ["search", "nonexistent-zzz", "--entity-type", "feature"])
        assert data["ok"] is True
        assert data["result_count"] == 0


class TestEntityTypeMigration:
    def test_entity_type_column_backfilled_on_pre_r2_store(self, cfab_dir: Path) -> None:
        """A pre-R2 database (no entity_type column) gets migrated cleanly."""
        db_path = cfab_dir / "knowledge.db"
        db_path.parent.mkdir(parents=True, exist_ok=True)

        # Simulate a pre-R2 schema: documents table without entity_type.
        conn = sqlite3.connect(db_path)
        conn.executescript("""
            CREATE TABLE documents (
                id INTEGER PRIMARY KEY,
                path TEXT UNIQUE NOT NULL,
                project_id TEXT,
                doc_type TEXT NOT NULL,
                title TEXT,
                content TEXT NOT NULL,
                source_path TEXT,
                updated_at TEXT NOT NULL
            );
        """)
        conn.execute(
            "INSERT INTO documents (path, project_id, doc_type, title, content, source_path, updated_at) "
            "VALUES ('legacy.md', NULL, 'overview', 'Legacy', 'old content', NULL, '2025-01-01T00:00:00Z')"
        )
        conn.commit()
        conn.close()

        from cfab_cli.search.database import Database

        db = Database(db_path)
        with db.connection() as c:
            cols = [row[1] for row in c.execute("PRAGMA table_info(documents)").fetchall()]
            assert "entity_type" in cols
            row = c.execute("SELECT entity_type FROM documents WHERE path='legacy.md'").fetchone()
            assert row[0] is None  # pre-existing row backfilled as NULL, not crashed

    def test_rebuild_backfills_planning_entities_into_pre_r2_store(self, cfab_dir: Path) -> None:
        """`cfab rebuild` (the migration path) ingests planning entities
        into a store that predates R2."""
        _seed_planning_fixture(cfab_dir)
        data = invoke(cfab_dir, ["rebuild", "--fts-only"])
        assert data["ok"] is True
        assert data["documents_indexed"] >= 3  # epic + quest + feature rows at minimum

        search_data = invoke(cfab_dir, ["search", "checkout-v2", "--entity-type", "epic"])
        assert search_data["result_count"] >= 1
