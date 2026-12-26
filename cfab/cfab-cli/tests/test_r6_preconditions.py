"""Tests for R6: Referential-integrity preconditions + validate/doctor."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from click.testing import CliRunner

from cfab_cli.cli import cli
from cfab_cli.engine.preconditions import (
    check_one_rd_one_plan_fk,
    check_back_ref_triangle,
    require_feature_status,
    require_quest_status,
)
from cfab_cli.validation.errors import PreconditionError, IntegrityError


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


# ---------------------------------------------------------------------------
# Precondition unit tests
# ---------------------------------------------------------------------------

class TestStatusPreconditions:
    def test_require_feature_status_raises_when_wrong(self) -> None:
        feature_data = {"status": "defined"}
        with pytest.raises(PreconditionError):
            require_feature_status(feature_data, "ready", "test-verb")

    def test_require_feature_status_passes_when_correct(self) -> None:
        feature_data = {"status": "ready"}
        require_feature_status(feature_data, "ready", "test-verb")  # no raise

    def test_require_quest_status_raises_when_wrong(self) -> None:
        quest_data = {"status": "researching"}
        with pytest.raises(PreconditionError):
            require_quest_status(quest_data, "evaluating", "test-verb")

    def test_require_quest_status_passes_when_correct(self) -> None:
        quest_data = {"status": "evaluating"}
        require_quest_status(quest_data, "evaluating", "test-verb")  # no raise


class TestReferentialIntegrity:
    def test_one_rd_one_plan_fk_missing_rd(self) -> None:
        feature_data = {"rds": [{"slug": "1-backend"}], "plans": []}
        with pytest.raises(PreconditionError):
            check_one_rd_one_plan_fk(feature_data, "2-unknown")

    def test_one_rd_one_plan_fk_duplicate_plan(self) -> None:
        feature_data = {
            "rds": [{"slug": "1-backend"}],
            "plans": [{"rd_slug": "1-backend"}],
        }
        with pytest.raises(PreconditionError):
            check_one_rd_one_plan_fk(feature_data, "1-backend")

    def test_one_rd_one_plan_fk_valid(self) -> None:
        feature_data = {"rds": [{"slug": "1-backend"}], "plans": []}
        check_one_rd_one_plan_fk(feature_data, "1-backend")  # no raise

    def test_back_ref_triangle_missing_provides(self, tmp_path: Path) -> None:
        feature_data = {
            "quest_refs": [{"slug": "q1", "provides": ""}],
        }
        with pytest.raises(IntegrityError):
            check_back_ref_triangle(feature_data, tmp_path, tmp_path)

    def test_back_ref_triangle_missing_slug(self, tmp_path: Path) -> None:
        feature_data = {
            "quest_refs": [{"slug": "", "provides": "stuff"}],
        }
        with pytest.raises(IntegrityError):
            check_back_ref_triangle(feature_data, tmp_path, tmp_path)


# ---------------------------------------------------------------------------
# validate / doctor commands
# ---------------------------------------------------------------------------

class TestValidateCommand:
    def test_validate_clean_store(self, cfab_dir: Path) -> None:
        """validate reports 'clean' on a consistent store."""
        invoke(cfab_dir, ["create-epic", "my-epic", "My Epic"])
        runner = CliRunner()
        result = runner.invoke(
            cli,
            ["validate"],
            catch_exceptions=False,
            obj={"human": False, "cfab_dir": cfab_dir},
        )
        data = json.loads(result.output)
        assert data["result"]["clean"] is True
        assert data["result"]["issues"] == []

    def test_validate_detects_drift(self, cfab_dir: Path) -> None:
        """validate reports drift when quest.json status mismatches epic.json."""
        from tests.conftest import make_epic, make_quest

        make_epic(
            cfab_dir, "my-epic",
            quests=[{"slug": "q1", "name": "Q1", "status": "complete"}],  # synced as complete
        )
        make_quest(cfab_dir, "my-epic", "q1", status="pending")  # but quest.json says pending

        runner = CliRunner()
        result = runner.invoke(
            cli,
            ["validate"],
            catch_exceptions=False,
            obj={"human": False, "cfab_dir": cfab_dir},
        )
        data = json.loads(result.output)
        assert data["result"]["clean"] is False
        assert len(data["result"]["issues"]) > 0

    def test_validate_does_not_mutate_store(self, cfab_dir: Path) -> None:
        """validate is read-only — store is byte-unchanged after call."""
        from tests.conftest import make_epic, make_quest

        make_epic(
            cfab_dir, "my-epic",
            quests=[{"slug": "q1", "name": "Q1", "status": "complete"}],
        )
        make_quest(cfab_dir, "my-epic", "q1", status="pending")

        # Capture file states before
        epic_file = cfab_dir / "planning" / "epics" / "my-epic" / "epic.json"
        quest_file = cfab_dir / "planning" / "epics" / "my-epic" / "quests" / "q1" / "quest.json"
        epic_before = epic_file.read_text()
        quest_before = quest_file.read_text()

        runner = CliRunner()
        runner.invoke(
            cli,
            ["validate"],
            catch_exceptions=False,
            obj={"human": False, "cfab_dir": cfab_dir},
        )

        # Assert unchanged
        assert epic_file.read_text() == epic_before
        assert quest_file.read_text() == quest_before

    def test_no_reconcile_verb_registered(self, cfab_dir: Path) -> None:
        """There must be no 'reconcile' verb on the surface."""
        runner = CliRunner()
        result = runner.invoke(
            cli,
            ["reconcile"],
            obj={"human": False, "cfab_dir": cfab_dir},
        )
        # Click will return non-zero for unknown commands
        assert result.exit_code != 0
