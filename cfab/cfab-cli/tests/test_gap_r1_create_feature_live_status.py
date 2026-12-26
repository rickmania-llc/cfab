"""Tests for R1 (G8): create-feature must honor live quest status.

When create-feature references an already-complete quest it must:
- Set quest_ref.status = "complete"
- Set quest_ref.grail_path = "../quests/{slug}/grail.md"
- Auto-promote the feature to "ready" via compute_feature_auto_status
- Put the quest in the FRD Complete table, not the Pending table

A feature with all-pending quests must remain "defined" as before.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from click.testing import CliRunner

from cfab_cli.cli import cli


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def invoke(cfab_dir: Path, args: list[str], input: str | None = None) -> dict:
    runner = CliRunner()
    result = runner.invoke(
        cli,
        args,
        input=input,
        catch_exceptions=False,
        obj={"human": False, "cfab_dir": cfab_dir},
    )
    return json.loads(result.output)


def _seed_complete_quest(cfab_dir: Path, epic_slug: str, quest_slug: str) -> None:
    """Write a quest.json with status=complete and a grail.md."""
    from cfab_cli.engine.hooks import now_utc

    quest_dir = (
        cfab_dir / "planning" / "epics" / epic_slug / "quests" / quest_slug
    )
    quest_dir.mkdir(parents=True, exist_ok=True)
    now = now_utc()
    quest_data = {
        "slug": quest_slug,
        "name": f"Quest {quest_slug}",
        "status": "complete",
        "created_at": now,
        "updated_at": now,
        "goal_summary": "Already researched",
        "shard_map": [],
        "referenced_by_features": [],
        "created_by_feature": None,
    }
    (quest_dir / "quest.json").write_text(
        json.dumps(quest_data, indent=2), encoding="utf-8"
    )
    (quest_dir / "goal.md").write_text(f"# {quest_slug}\n", encoding="utf-8")
    (quest_dir / "grail.md").write_text(f"# Grail for {quest_slug}\n", encoding="utf-8")


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

class TestCreateFeatureLiveQuestStatusR1:
    """R1: create-feature reads live quest status at creation time."""

    def test_complete_quest_ref_status_is_complete(self, cfab_dir: Path) -> None:
        """Quest refs must carry status=complete when the quest is already complete."""
        invoke(cfab_dir, ["create-epic", "my-epic", "My Epic"])
        _seed_complete_quest(cfab_dir, "my-epic", "my-quest")

        # Also add the quest to epic.json quests[] to satisfy back-ref
        epic_file = cfab_dir / "planning" / "epics" / "my-epic" / "epic.json"
        epic_data = json.loads(epic_file.read_text())
        epic_data.setdefault("quests", []).append(
            {"slug": "my-quest", "name": "My Quest", "status": "complete"}
        )
        epic_file.write_text(json.dumps(epic_data, indent=2), encoding="utf-8")

        data = invoke(
            cfab_dir,
            [
                "create-feature",
                "my-epic",
                "my-feature",
                "My Feature",
                "--quest-refs",
                '[{"slug":"my-quest","provides":"research findings"}]',
            ],
        )
        assert data["ok"] is True

        feature_file = (
            cfab_dir / "planning" / "epics" / "my-epic"
            / "features" / "my-feature" / "feature.json"
        )
        feature_data = json.loads(feature_file.read_text())
        quest_refs = feature_data["quest_refs"]
        assert len(quest_refs) == 1
        assert quest_refs[0]["slug"] == "my-quest"
        assert quest_refs[0]["status"] == "complete"
        assert quest_refs[0]["grail_path"] == "../quests/my-quest/grail.md"

    def test_complete_quest_auto_promotes_feature_to_ready(self, cfab_dir: Path) -> None:
        """Feature must land as ready when all refs are complete."""
        invoke(cfab_dir, ["create-epic", "my-epic", "My Epic"])
        _seed_complete_quest(cfab_dir, "my-epic", "my-quest")

        data = invoke(
            cfab_dir,
            [
                "create-feature",
                "my-epic",
                "my-feature",
                "My Feature",
                "--quest-refs",
                '[{"slug":"my-quest","provides":"findings"}]',
            ],
        )
        assert data["ok"] is True
        assert data["post_cascade"]["statuses"]["my-feature"] == "ready"

        feature_file = (
            cfab_dir / "planning" / "epics" / "my-epic"
            / "features" / "my-feature" / "feature.json"
        )
        feature_data = json.loads(feature_file.read_text())
        assert feature_data["status"] == "ready"

    def test_pending_quest_ref_stays_defined(self, cfab_dir: Path) -> None:
        """Feature with pending quest refs must remain defined (existing behavior)."""
        invoke(cfab_dir, ["create-epic", "my-epic", "My Epic"])
        # create-quest creates a pending quest
        invoke(
            cfab_dir,
            [
                "create-quest",
                "my-epic",
                "pending-quest",
                "Pending Quest",
                "Do research",
            ],
        )

        data = invoke(
            cfab_dir,
            [
                "create-feature",
                "my-epic",
                "my-feature",
                "My Feature",
                "--quest-refs",
                '[{"slug":"pending-quest","provides":"research"}]',
            ],
        )
        assert data["ok"] is True
        assert data["post_cascade"]["statuses"]["my-feature"] == "defined"

        feature_file = (
            cfab_dir / "planning" / "epics" / "my-epic"
            / "features" / "my-feature" / "feature.json"
        )
        feature_data = json.loads(feature_file.read_text())
        assert feature_data["status"] == "defined"
        assert feature_data["quest_refs"][0]["status"] == "pending"
        assert "grail_path" not in feature_data["quest_refs"][0]

    def test_complete_quest_appears_in_frd_complete_table(self, cfab_dir: Path) -> None:
        """Complete quest rows must appear in the FRD Complete table, not Pending."""
        invoke(cfab_dir, ["create-epic", "my-epic", "My Epic"])
        _seed_complete_quest(cfab_dir, "my-epic", "done-quest")

        invoke(
            cfab_dir,
            [
                "create-feature",
                "my-epic",
                "my-feature",
                "My Feature",
                "--quest-refs",
                '[{"slug":"done-quest","provides":"findings"}]',
            ],
        )

        frd_content = (
            cfab_dir / "planning" / "epics" / "my-epic"
            / "features" / "my-feature" / "frd.md"
        ).read_text()

        # The quest must appear in the Complete table
        assert "done-quest" in frd_content
        # The Pending table must not have it as a real data row
        pending_section_start = frd_content.find("### Pending (Research Needed)")
        complete_section_end = frd_content.find("### Pending")
        assert "done-quest" not in frd_content[pending_section_start:], (
            "Complete quest must not appear in the Pending table"
        )
        complete_section = frd_content[:complete_section_end]
        assert "done-quest" in complete_section, (
            "Complete quest must appear in the Complete table"
        )

    def test_mixed_refs_only_pending_in_pending_table(self, cfab_dir: Path) -> None:
        """Mixed complete+pending quest refs: each goes to the right FRD table."""
        invoke(cfab_dir, ["create-epic", "my-epic", "My Epic"])
        _seed_complete_quest(cfab_dir, "my-epic", "done-quest")
        # pending quest — just write quest.json stub
        pending_quest_dir = (
            cfab_dir / "planning" / "epics" / "my-epic" / "quests" / "todo-quest"
        )
        pending_quest_dir.mkdir(parents=True, exist_ok=True)
        from cfab_cli.engine.hooks import now_utc
        now = now_utc()
        (pending_quest_dir / "quest.json").write_text(
            json.dumps({
                "slug": "todo-quest",
                "name": "Todo Quest",
                "status": "researching",
                "created_at": now,
                "updated_at": now,
                "goal_summary": "",
                "shard_map": [],
                "referenced_by_features": [],
                "created_by_feature": None,
            }, indent=2),
            encoding="utf-8",
        )
        (pending_quest_dir / "goal.md").write_text("# Goal\n", encoding="utf-8")

        invoke(
            cfab_dir,
            [
                "create-feature",
                "my-epic",
                "my-feature",
                "My Feature",
                "--quest-refs",
                '[{"slug":"done-quest","provides":"research"},{"slug":"todo-quest","provides":"more"}]',
            ],
        )

        frd_content = (
            cfab_dir / "planning" / "epics" / "my-epic"
            / "features" / "my-feature" / "frd.md"
        ).read_text()

        pending_idx = frd_content.find("### Pending (Research Needed)")
        complete_idx = frd_content.find("### Complete (Grails Available)")

        # Complete section (before Pending section header)
        complete_section = frd_content[complete_idx:pending_idx]
        assert "done-quest" in complete_section
        assert "todo-quest" not in complete_section

        # Pending section (after Pending section header)
        pending_section = frd_content[pending_idx:]
        assert "todo-quest" in pending_section
        assert "done-quest" not in pending_section

    def test_mixed_refs_feature_stays_defined(self, cfab_dir: Path) -> None:
        """Feature with mixed refs (not all complete) must stay defined."""
        invoke(cfab_dir, ["create-epic", "my-epic", "My Epic"])
        _seed_complete_quest(cfab_dir, "my-epic", "done-quest")
        invoke(
            cfab_dir,
            [
                "create-quest",
                "my-epic",
                "pending-quest",
                "Pending Quest",
                "Research something",
            ],
        )

        data = invoke(
            cfab_dir,
            [
                "create-feature",
                "my-epic",
                "my-feature",
                "My Feature",
                "--quest-refs",
                '[{"slug":"done-quest","provides":"a"},{"slug":"pending-quest","provides":"b"}]',
            ],
        )
        assert data["ok"] is True
        assert data["post_cascade"]["statuses"]["my-feature"] == "defined"

    def test_frd_status_header_is_ready_when_all_complete(self, cfab_dir: Path) -> None:
        """FRD **Status:** header must reflect ready when all quests are complete."""
        invoke(cfab_dir, ["create-epic", "my-epic", "My Epic"])
        _seed_complete_quest(cfab_dir, "my-epic", "done-quest")

        invoke(
            cfab_dir,
            [
                "create-feature",
                "my-epic",
                "my-feature",
                "My Feature",
                "--quest-refs",
                '[{"slug":"done-quest","provides":"findings"}]',
            ],
        )

        frd_content = (
            cfab_dir / "planning" / "epics" / "my-epic"
            / "features" / "my-feature" / "frd.md"
        ).read_text()
        assert "**Status:** ready" in frd_content

    def test_epic_feature_entry_status_is_ready(self, cfab_dir: Path) -> None:
        """epic.json features[] entry must reflect ready status."""
        invoke(cfab_dir, ["create-epic", "my-epic", "My Epic"])
        _seed_complete_quest(cfab_dir, "my-epic", "done-quest")

        invoke(
            cfab_dir,
            [
                "create-feature",
                "my-epic",
                "my-feature",
                "My Feature",
                "--quest-refs",
                '[{"slug":"done-quest","provides":"findings"}]',
            ],
        )

        epic_data = json.loads(
            (cfab_dir / "planning" / "epics" / "my-epic" / "epic.json").read_text()
        )
        feat_entries = [f for f in epic_data.get("features", []) if f["slug"] == "my-feature"]
        assert feat_entries, "Feature entry not found in epic.json"
        assert feat_entries[0]["status"] == "ready"
        assert feat_entries[0]["quest_progress"] == "1/1"

    def test_quest_ref_with_no_existing_quest_defaults_to_pending(self, cfab_dir: Path) -> None:
        """When the referenced quest does not exist yet, status defaults to pending."""
        invoke(cfab_dir, ["create-epic", "my-epic", "My Epic"])

        data = invoke(
            cfab_dir,
            [
                "create-feature",
                "my-epic",
                "my-feature",
                "My Feature",
                "--quest-refs",
                '[{"slug":"new-quest","provides":"tbd"}]',
            ],
        )
        assert data["ok"] is True

        feature_file = (
            cfab_dir / "planning" / "epics" / "my-epic"
            / "features" / "my-feature" / "feature.json"
        )
        feature_data = json.loads(feature_file.read_text())
        assert feature_data["quest_refs"][0]["status"] == "pending"
        assert feature_data["status"] == "defined"
