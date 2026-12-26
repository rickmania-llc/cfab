"""Requirement 4 (RD Req #4): archive matrix + guarded status-set.

Covers unarchive-epic, archive-quest/unarchive-quest, archive-feature/
unarchive-feature, and status-set, per the RD's Unit Test Plan §Requirement 4.
"""

from __future__ import annotations

import json
from pathlib import Path

from tests.conftest import make_epic, make_quest, make_feature


def invoke(cfab_dir: Path, args: list[str]) -> dict:
    from cfab_cli.cli import cli
    from click.testing import CliRunner

    runner = CliRunner()
    result = runner.invoke(
        cli, args, catch_exceptions=False, obj={"human": False, "cfab_dir": cfab_dir}
    )
    return json.loads(result.output)


def _epic_file(cfab_dir: Path, epic: str) -> Path:
    return cfab_dir / "planning" / "epics" / epic / "epic.json"


def _quest_file(cfab_dir: Path, epic: str, quest: str) -> Path:
    return cfab_dir / "planning" / "epics" / epic / "quests" / quest / "quest.json"


def _feature_file(cfab_dir: Path, epic: str, feature: str) -> Path:
    return cfab_dir / "planning" / "epics" / epic / "features" / feature / "feature.json"


class TestUnarchiveEpic:
    def test_unarchive_restores_active_and_syncs_registry(self, cfab_dir: Path) -> None:
        """Legacy fallback: an epic archived before `previous_status` existed
        (the field is absent) unarchives to the 'active' fallback and syncs
        the registry with an identical updated_at."""
        make_epic(cfab_dir, "checkout-v2", status="archived")
        data = invoke(cfab_dir, ["unarchive-epic", "checkout-v2"])
        assert data["ok"] is True
        assert data["post_cascade"]["statuses"]["checkout-v2"] == "active"

        epic_data = json.loads(_epic_file(cfab_dir, "checkout-v2").read_text())
        assert epic_data["status"] == "active"
        registry = json.loads((cfab_dir / "planning" / "epics.json").read_text())
        entry = next(e for e in registry["epics"] if e["slug"] == "checkout-v2")
        assert entry["status"] == "active"
        assert entry["updated_at"] == epic_data["updated_at"]

    def test_unarchive_non_archived_is_precondition_error(self, cfab_dir: Path) -> None:
        make_epic(cfab_dir, "checkout-v2", status="active")
        data = invoke(cfab_dir, ["unarchive-epic", "checkout-v2"])
        assert data["ok"] is False
        assert data["error"]["code"] == "PRECONDITION_ERROR"

    def test_unarchive_missing_epic_is_precondition_error(self, cfab_dir: Path) -> None:
        data = invoke(cfab_dir, ["unarchive-epic", "ghost"])
        assert data["ok"] is False

    def test_archive_already_archived_epic_is_precondition_error(self, cfab_dir: Path) -> None:
        """Regression: archive-epic re-archiving an archived epic no longer
        returns silent ok:true (R4)."""
        make_epic(cfab_dir, "checkout-v2", status="archived")
        data = invoke(cfab_dir, ["archive-epic", "checkout-v2"])
        assert data["ok"] is False
        assert data["error"]["code"] == "PRECONDITION_ERROR"

    def test_archive_unarchive_round_trip_restores_prior_status(self, cfab_dir: Path) -> None:
        """RD R4 edge case: round-trip archive->unarchive restores the PRIOR
        status, not a canonical start state. Seeds a non-default status
        ('planning') so a reset-to-'active' regression would be caught."""
        make_epic(cfab_dir, "checkout-v2", status="planning")
        archived = invoke(cfab_dir, ["archive-epic", "checkout-v2"])
        assert archived["ok"] is True
        data = invoke(cfab_dir, ["unarchive-epic", "checkout-v2"])
        assert data["ok"] is True
        assert data["post_cascade"]["statuses"]["checkout-v2"] == "planning"

        epic_data = json.loads(_epic_file(cfab_dir, "checkout-v2").read_text())
        assert epic_data["status"] == "planning"  # restored, not reset to 'active'
        # previous_status is transient — consumed on unarchive, not left behind.
        assert "previous_status" not in epic_data
        registry = json.loads((cfab_dir / "planning" / "epics.json").read_text())
        entry = next(e for e in registry["epics"] if e["slug"] == "checkout-v2")
        assert entry["status"] == "planning"
        assert entry["updated_at"] == epic_data["updated_at"]


class TestArchiveQuest:
    def test_archive_quest_syncs_epic_quests(self, cfab_dir: Path) -> None:
        make_epic(
            cfab_dir, "checkout-v2",
            quests=[{"slug": "payment-research", "name": "Payment Research", "status": "pending"}],
        )
        make_quest(cfab_dir, "checkout-v2", "payment-research", status="pending")

        data = invoke(cfab_dir, ["archive-quest", "checkout-v2", "payment-research"])
        assert data["ok"] is True

        quest_data = json.loads(_quest_file(cfab_dir, "checkout-v2", "payment-research").read_text())
        assert quest_data["status"] == "archived"
        epic_data = json.loads(_epic_file(cfab_dir, "checkout-v2").read_text())
        entry = next(q for q in epic_data["quests"] if q["slug"] == "payment-research")
        assert entry["status"] == "archived"

    def test_archive_already_archived_quest_is_precondition_error(self, cfab_dir: Path) -> None:
        make_epic(
            cfab_dir, "checkout-v2",
            quests=[{"slug": "payment-research", "name": "Payment Research", "status": "archived"}],
        )
        make_quest(cfab_dir, "checkout-v2", "payment-research", status="archived")
        data = invoke(cfab_dir, ["archive-quest", "checkout-v2", "payment-research"])
        assert data["ok"] is False
        assert data["error"]["code"] == "PRECONDITION_ERROR"

    def test_archive_missing_quest_is_precondition_error(self, cfab_dir: Path) -> None:
        make_epic(cfab_dir, "checkout-v2")
        data = invoke(cfab_dir, ["archive-quest", "checkout-v2", "ghost-quest"])
        assert data["ok"] is False

    def test_unarchive_quest_restores_pending(self, cfab_dir: Path) -> None:
        """Legacy fallback: a quest archived before `previous_status` existed
        (the field is absent) unarchives to the 'pending' fallback."""
        make_epic(
            cfab_dir, "checkout-v2",
            quests=[{"slug": "payment-research", "name": "Payment Research", "status": "archived"}],
        )
        make_quest(cfab_dir, "checkout-v2", "payment-research", status="archived")
        data = invoke(cfab_dir, ["unarchive-quest", "checkout-v2", "payment-research"])
        assert data["ok"] is True
        quest_data = json.loads(_quest_file(cfab_dir, "checkout-v2", "payment-research").read_text())
        assert quest_data["status"] == "pending"

    def test_archive_unarchive_quest_round_trip_restores_status(self, cfab_dir: Path) -> None:
        """RD R4 edge case: round-trip archive->unarchive restores the PRIOR
        quest status, not a reset to 'pending'. Seeds a non-default status
        ('researching') and asserts both the quest entity and the denormalized
        epic.json quests[] entry come back to it."""
        make_epic(
            cfab_dir, "checkout-v2",
            quests=[{"slug": "payment-research", "name": "Payment Research", "status": "researching"}],
        )
        make_quest(cfab_dir, "checkout-v2", "payment-research", status="researching")

        archived = invoke(cfab_dir, ["archive-quest", "checkout-v2", "payment-research"])
        assert archived["ok"] is True
        data = invoke(cfab_dir, ["unarchive-quest", "checkout-v2", "payment-research"])
        assert data["ok"] is True
        assert data["post_cascade"]["statuses"]["payment-research"] == "researching"

        quest_data = json.loads(_quest_file(cfab_dir, "checkout-v2", "payment-research").read_text())
        assert quest_data["status"] == "researching"  # restored, not reset to 'pending'
        assert "previous_status" not in quest_data  # transient, consumed on unarchive
        epic_data = json.loads(_epic_file(cfab_dir, "checkout-v2").read_text())
        entry = next(q for q in epic_data["quests"] if q["slug"] == "payment-research")
        assert entry["status"] == "researching"

    def test_unarchive_non_archived_quest_is_precondition_error(self, cfab_dir: Path) -> None:
        make_epic(
            cfab_dir, "checkout-v2",
            quests=[{"slug": "payment-research", "name": "Payment Research", "status": "pending"}],
        )
        make_quest(cfab_dir, "checkout-v2", "payment-research", status="pending")
        data = invoke(cfab_dir, ["unarchive-quest", "checkout-v2", "payment-research"])
        assert data["ok"] is False


class TestArchiveFeature:
    def test_archive_feature_syncs_epic_features(self, cfab_dir: Path) -> None:
        make_epic(
            cfab_dir, "checkout-v2",
            features=[{"slug": "cart-sync", "name": "Cart Sync", "status": "defined"}],
        )
        make_feature(cfab_dir, "checkout-v2", "cart-sync", status="defined")

        data = invoke(cfab_dir, ["archive-feature", "checkout-v2", "cart-sync"])
        assert data["ok"] is True

        feature_data = json.loads(_feature_file(cfab_dir, "checkout-v2", "cart-sync").read_text())
        assert feature_data["status"] == "archived"
        epic_data = json.loads(_epic_file(cfab_dir, "checkout-v2").read_text())
        entry = next(f for f in epic_data["features"] if f["slug"] == "cart-sync")
        assert entry["status"] == "archived"

    def test_archive_already_archived_feature_is_precondition_error(self, cfab_dir: Path) -> None:
        make_epic(
            cfab_dir, "checkout-v2",
            features=[{"slug": "cart-sync", "name": "Cart Sync", "status": "archived"}],
        )
        make_feature(cfab_dir, "checkout-v2", "cart-sync", status="archived")
        data = invoke(cfab_dir, ["archive-feature", "checkout-v2", "cart-sync"])
        assert data["ok"] is False
        assert data["error"]["code"] == "PRECONDITION_ERROR"

    def test_archive_unarchive_feature_round_trip_restores_status(self, cfab_dir: Path) -> None:
        make_epic(
            cfab_dir, "checkout-v2",
            features=[{"slug": "cart-sync", "name": "Cart Sync", "status": "ready"}],
        )
        make_feature(cfab_dir, "checkout-v2", "cart-sync", status="ready")

        invoke(cfab_dir, ["archive-feature", "checkout-v2", "cart-sync"])
        data = invoke(cfab_dir, ["unarchive-feature", "checkout-v2", "cart-sync"])
        assert data["ok"] is True

        feature_data = json.loads(_feature_file(cfab_dir, "checkout-v2", "cart-sync").read_text())
        assert feature_data["status"] == "ready"  # restored, not reset to 'defined'

    def test_unarchive_non_archived_feature_is_precondition_error(self, cfab_dir: Path) -> None:
        make_epic(
            cfab_dir, "checkout-v2",
            features=[{"slug": "cart-sync", "name": "Cart Sync", "status": "defined"}],
        )
        make_feature(cfab_dir, "checkout-v2", "cart-sync", status="defined")
        data = invoke(cfab_dir, ["unarchive-feature", "checkout-v2", "cart-sync"])
        assert data["ok"] is False


class TestStatusSet:
    def test_legal_transition_accepted(self, cfab_dir: Path) -> None:
        make_epic(
            cfab_dir, "checkout-v2",
            quests=[{"slug": "payment-research", "name": "Payment Research", "status": "pending"}],
        )
        make_quest(cfab_dir, "checkout-v2", "payment-research", status="pending")

        data = invoke(cfab_dir, ["status-set", "checkout-v2", "payment-research", "researching"])
        assert data["ok"] is True
        assert data["post_cascade"]["statuses"]["payment-research"] == "researching"

        quest_data = json.loads(_quest_file(cfab_dir, "checkout-v2", "payment-research").read_text())
        assert quest_data["status"] == "researching"

    def test_illegal_transition_rejected_via_advance_quest_status(self, cfab_dir: Path) -> None:
        make_epic(
            cfab_dir, "checkout-v2",
            quests=[{"slug": "payment-research", "name": "Payment Research", "status": "pending"}],
        )
        make_quest(cfab_dir, "checkout-v2", "payment-research", status="pending")

        data = invoke(cfab_dir, ["status-set", "checkout-v2", "payment-research", "complete"])
        assert data["ok"] is False
        assert data["error"]["code"] == "PRECONDITION_ERROR"
        assert "Invalid quest status transition" in data["error"]["message"]

    def test_status_set_syncs_epic_json(self, cfab_dir: Path) -> None:
        make_epic(
            cfab_dir, "checkout-v2",
            quests=[{"slug": "payment-research", "name": "Payment Research", "status": "pending"}],
        )
        make_quest(cfab_dir, "checkout-v2", "payment-research", status="pending")
        invoke(cfab_dir, ["status-set", "checkout-v2", "payment-research", "researching"])
        epic_data = json.loads(_epic_file(cfab_dir, "checkout-v2").read_text())
        entry = next(q for q in epic_data["quests"] if q["slug"] == "payment-research")
        assert entry["status"] == "researching"

    def test_status_set_missing_quest_is_precondition_error(self, cfab_dir: Path) -> None:
        make_epic(cfab_dir, "checkout-v2")
        data = invoke(cfab_dir, ["status-set", "checkout-v2", "ghost-quest", "researching"])
        assert data["ok"] is False
