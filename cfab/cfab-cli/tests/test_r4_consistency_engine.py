"""Tests for R4: Consistency engine — status machines + hooks."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from cfab_cli.engine.state_machines import (
    auto_advance_quest_from_shards,
    compute_feature_auto_status,
    advance_quest_status,
    advance_feature_status,
    FEATURE_STATUS_ORDER,
    FEATURE_VALID_TRANSITIONS,
    QUEST_STATUS_ORDER,
)
from cfab_cli.engine.hooks import now_utc, apply_updated_at, build_epics_registry_sync
from cfab_cli.validation.errors import PreconditionError


class TestQuestStatusMachine:
    """Quest status auto-advance (D8) and transition validation."""

    def test_first_shard_complete_advances_to_researching(self) -> None:
        shard_map = [
            {"slug": "s1", "status": "complete"},
            {"slug": "s2", "status": "pending"},
        ]
        result = auto_advance_quest_from_shards(shard_map, "pending")
        assert result == "researching"

    def test_all_shards_complete_advances_to_evaluating(self) -> None:
        shard_map = [
            {"slug": "s1", "status": "complete"},
            {"slug": "s2", "status": "complete"},
        ]
        result = auto_advance_quest_from_shards(shard_map, "researching")
        assert result == "evaluating"

    def test_no_shards_complete_stays_pending(self) -> None:
        shard_map = [{"slug": "s1", "status": "pending"}]
        result = auto_advance_quest_from_shards(shard_map, "pending")
        assert result == "pending"

    def test_invalid_transition_raises(self) -> None:
        with pytest.raises(PreconditionError):
            advance_quest_status("complete", "pending")  # can't go backward

    def test_valid_transition_allowed(self) -> None:
        assert advance_quest_status("researching", "evaluating") == "evaluating"


class TestFeatureStatusMachine:
    """Feature auto-promotion logic."""

    def test_auto_promotes_to_ready_when_all_quest_refs_complete(self) -> None:
        feature_data = {
            "status": "defined",
            "quest_refs": [
                {"slug": "q1", "status": "complete"},
                {"slug": "q2", "status": "complete"},
            ],
            "rds": [],
            "plans": [],
        }
        result = compute_feature_auto_status(feature_data)
        assert result == "ready"

    def test_auto_promotes_to_ready_with_zero_quest_refs(self) -> None:
        """A standard feature with no quest_refs is vacuously ready — nothing
        else would ever promote it, and create-rd gates on 'ready'."""
        feature_data = {
            "status": "defined",
            "quest_refs": [],
            "rds": [],
            "plans": [],
        }
        result = compute_feature_auto_status(feature_data)
        assert result == "ready"

    def test_stays_defined_when_quest_refs_pending(self) -> None:
        feature_data = {
            "status": "defined",
            "quest_refs": [
                {"slug": "q1", "status": "complete"},
                {"slug": "q2", "status": "pending"},
            ],
            "rds": [],
            "plans": [],
        }
        result = compute_feature_auto_status(feature_data)
        assert result == "defined"

    def test_auto_promotes_to_complete_when_all_rds_have_plans(self) -> None:
        feature_data = {
            "status": "planning",
            "quest_refs": [],
            "rds": [{"slug": "1-backend"}],
            "plans": [{"rd_slug": "1-backend"}],
        }
        result = compute_feature_auto_status(feature_data)
        assert result == "complete"

    def test_terminal_dev_frd_never_transitions(self) -> None:
        feature_data = {
            "status": "dev_frd",
            "quest_refs": [{"slug": "q1", "status": "complete"}],
            "rds": [],
            "plans": [],
        }
        result = compute_feature_auto_status(feature_data)
        assert result == "dev_frd"

    def test_created_status_never_emitted(self) -> None:
        """D1: 'created' is documented-but-dead; compute_feature_auto_status never emits it."""
        feature_data = {
            "status": "defined",
            "quest_refs": [],
            "rds": [],
            "plans": [],
        }
        result = compute_feature_auto_status(feature_data)
        assert result != "created"

    def test_dev_frd_invalid_transition_raises(self) -> None:
        with pytest.raises(PreconditionError):
            advance_feature_status("dev_frd", "defined")

    def test_R7_T17_fr3_dev_frd_may_move_to_executed(self) -> None:
        assert advance_feature_status("dev_frd", "executed") == "executed"

    @pytest.mark.parametrize("target", ["defined", "ready", "complete", "dev_frd"])
    def test_R7_T18_fr3_every_other_move_from_dev_frd_raises(self, target: str) -> None:
        with pytest.raises(PreconditionError):
            advance_feature_status("dev_frd", target)

    def test_R7_T19_fr3_executed_cannot_move_back_to_complete(self) -> None:
        with pytest.raises(PreconditionError):
            advance_feature_status("executed", "complete")

    def test_R7_T20_fr3_auto_status_never_moves_dev_frd_or_executed(self) -> None:
        dev_frd = {
            "status": "dev_frd",
            "quest_refs": [{"slug": "q1", "status": "complete"}],
            "rds": [],
            "plans": [],
        }
        executed = {
            "status": "executed",
            "quest_refs": [{"slug": "q1", "status": "complete"}],
            "rds": [{"slug": "1-x"}],
            "plans": [{"rd_slug": "1-x"}],
        }

        assert compute_feature_auto_status(dev_frd) == "dev_frd"
        assert compute_feature_auto_status(executed) == "executed"

    def test_R7_T21_fr3_rest_of_feature_state_table_is_unchanged(self) -> None:
        assert FEATURE_STATUS_ORDER["dev_frd"] == -1
        assert FEATURE_VALID_TRANSITIONS["complete"] == {"executed"}
        assert FEATURE_VALID_TRANSITIONS["executed"] == frozenset()


class TestGatewayHooks:
    """Uniform updated_at and epics.json sync hooks."""

    def test_apply_updated_at_does_not_mutate_original(self) -> None:
        original = {"slug": "x", "updated_at": "2020-01-01T00:00:00Z"}
        result = apply_updated_at(original)
        assert result is not original
        assert original["updated_at"] == "2020-01-01T00:00:00Z"
        assert result["updated_at"] != "2020-01-01T00:00:00Z"

    def test_apply_updated_at_sets_current_time(self) -> None:
        import re
        result = apply_updated_at({"slug": "x"})
        ts_pattern = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
        assert ts_pattern.match(result["updated_at"])

    def test_epics_registry_sync_updates_existing(self, cfab_dir: Path) -> None:
        """build_epics_registry_sync updates the existing epic entry."""
        from tests.conftest import make_epic
        make_epic(cfab_dir, "my-epic")

        epic_data = {"status": "archived", "name": "My Epic"}
        updated_registry = build_epics_registry_sync("my-epic", epic_data, cfab_dir)
        epic_entry = next(
            (e for e in updated_registry["epics"] if e["slug"] == "my-epic"), None
        )
        assert epic_entry is not None
        assert epic_entry["status"] == "archived"

    def test_epics_registry_sync_creates_new_entry(self, tmp_path: Path) -> None:
        """build_epics_registry_sync creates a new entry when slug is absent."""
        cfab_dir = tmp_path / "cfab"
        epic_data = {"name": "New Epic", "status": "active"}
        result = build_epics_registry_sync("new-epic", epic_data, cfab_dir)
        slugs = [e["slug"] for e in result["epics"]]
        assert "new-epic" in slugs

    def test_update_project_freshness_primitive(self, tmp_path: Path) -> None:
        """update_project_freshness is the single freshness writer (D6)."""
        from cfab_cli.engine.hooks import update_project_freshness

        projects_file = tmp_path / "projects.json"
        projects_file.write_text(
            json.dumps({"projects": [{"id": "my-project", "status": "in_progress"}]}) + "\n",
            encoding="utf-8",
        )
        result = update_project_freshness(
            projects_file,
            "my-project",
            {"status": "complete", "indexed_at": "2026-01-01T00:00:00Z"},
        )
        proj = next(p for p in result["projects"] if p["id"] == "my-project")
        assert proj["status"] == "complete"
        assert proj["indexed_at"] == "2026-01-01T00:00:00Z"
