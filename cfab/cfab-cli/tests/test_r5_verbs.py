"""Tests for R5: Write-verb surface (planning + knowledge verbs).

Spotlight tests for complete-quest (P1 frd.md rewrite) and create-feature (standard + --dev-frd).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from click.testing import CliRunner

from cfab_cli.cli import cli

from tests.conftest import seed_projects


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
# create-epic / archive-epic
# ---------------------------------------------------------------------------

class TestEpicVerbs:
    def test_create_epic_happy_path(self, cfab_dir: Path) -> None:
        data = invoke(cfab_dir, ["create-epic", "my-epic", "My Epic"])
        assert data["ok"] is True
        assert data["post_cascade"]["statuses"]["my-epic"] == "active"

        epic_file = cfab_dir / "planning" / "epics" / "my-epic" / "epic.json"
        assert epic_file.exists()

    def test_create_epic_updates_registry(self, cfab_dir: Path) -> None:
        invoke(cfab_dir, ["create-epic", "my-epic", "My Epic"])
        epics_file = cfab_dir / "planning" / "epics.json"
        registry = json.loads(epics_file.read_text())
        slugs = [e["slug"] for e in registry["epics"]]
        assert "my-epic" in slugs

    def test_archive_epic_sets_status(self, cfab_dir: Path) -> None:
        invoke(cfab_dir, ["create-epic", "my-epic", "My Epic"])
        data = invoke(cfab_dir, ["archive-epic", "my-epic"])
        assert data["ok"] is True
        assert data["post_cascade"]["statuses"]["my-epic"] == "archived"


# ---------------------------------------------------------------------------
# create-quest
# ---------------------------------------------------------------------------

class TestQuestVerbs:
    def test_create_quest_happy_path(self, cfab_dir: Path) -> None:
        invoke(cfab_dir, ["create-epic", "my-epic", "My Epic"])
        data = invoke(cfab_dir, [
            "create-quest", "my-epic", "my-quest", "My Quest", "Understand things"
        ])
        assert data["ok"] is True
        assert data["post_cascade"]["statuses"]["my-quest"] == "pending"

        quest_file = cfab_dir / "planning" / "epics" / "my-epic" / "quests" / "my-quest" / "quest.json"
        assert quest_file.exists()
        quest_data = json.loads(quest_file.read_text())
        assert quest_data["goal_summary"] == "Understand things"

    def test_create_quest_writes_goal_md(self, cfab_dir: Path) -> None:
        invoke(cfab_dir, ["create-epic", "my-epic", "My Epic"])
        invoke(cfab_dir, [
            "create-quest", "my-epic", "my-quest", "My Quest", "Understand things"
        ])
        goal_file = cfab_dir / "planning" / "epics" / "my-epic" / "quests" / "my-quest" / "goal.md"
        assert goal_file.exists()


# ---------------------------------------------------------------------------
# complete-shard
# ---------------------------------------------------------------------------

class TestShardVerbs:
    def test_complete_shard_happy_path(self, cfab_dir: Path) -> None:
        from tests.conftest import make_epic, make_quest
        make_epic(cfab_dir, "e")
        make_quest(
            cfab_dir, "e", "q",
            status="researching",
            shard_map=[{"slug": "s1", "question": "Q?", "status": "pending"}],
        )
        data = invoke(
            cfab_dir,
            ["complete-shard", "e", "q", "s1", "--body-file", "-"],
            input="# Research\n",
        )
        assert data["ok"] is True
        assert data["post_cascade"]["statuses"]["s1"] == "complete"

    def test_complete_shard_advances_quest_status(self, cfab_dir: Path) -> None:
        from tests.conftest import make_epic, make_quest
        make_epic(cfab_dir, "e")
        make_quest(
            cfab_dir, "e", "q",
            status="pending",
            shard_map=[{"slug": "s1", "question": "Q?", "status": "pending"}],
        )
        data = invoke(
            cfab_dir,
            ["complete-shard", "e", "q", "s1", "--body-file", "-"],
            input="# Research\n",
        )
        # After first shard: pending → researching (and all done → evaluating)
        assert data["post_cascade"]["statuses"]["q"] in ("researching", "evaluating")


# ---------------------------------------------------------------------------
# complete-quest (keystone — P1 frd.md rewrite)
# ---------------------------------------------------------------------------

class TestCompleteQuest:
    def _setup_fixture(self, cfab_dir: Path) -> tuple[Path, Path, Path]:
        """Build a fixture epic with one quest and one dependent feature."""
        from tests.conftest import make_epic, make_quest, make_feature

        make_epic(
            cfab_dir, "my-epic",
            quests=[{"slug": "my-quest", "name": "My Quest", "status": "evaluating"}],
            features=[{"slug": "my-feature", "name": "My Feature", "status": "defined", "type": "standard", "quest_progress": "0/1"}],
        )

        quest_dir = make_quest(
            cfab_dir, "my-epic", "my-quest",
            status="evaluating",
            referenced_by_features=["my-feature"],
        )

        frd_content = (
            "# Feature FRD\n\n"
            "**Status:** defined\n\n"
            "## Research Dependencies\n\n"
            "### Complete (Grails Available)\n\n"
            "| Quest | Grail | Provides |\n"
            "|-------|-------|----------|\n"
            "|--|--|--|\n\n"
            "### Pending (Research Needed)\n\n"
            "| Quest | Goal | Provides |\n"
            "|-------|------|----------|\n"
            "| my-quest | Understand things | Key insights |\n"
        )
        feature_dir = make_feature(
            cfab_dir, "my-epic", "my-feature",
            status="defined",
            quest_refs=[{"slug": "my-quest", "status": "pending", "provides": "Key insights"}],
            frd_content=frd_content,
        )
        return quest_dir, feature_dir, cfab_dir / "planning" / "epics" / "my-epic" / "epic.json"

    def test_complete_quest_writes_grail(self, cfab_dir: Path) -> None:
        quest_dir, _, _ = self._setup_fixture(cfab_dir)
        data = invoke(
            cfab_dir,
            ["complete-quest", "my-epic", "my-quest", "--body-file", "-"],
            input="# Grail\n\nResearch findings.\n",
        )
        assert data["ok"] is True
        grail_file = quest_dir / "grail.md"
        assert grail_file.exists()
        assert "Research findings." in grail_file.read_text()

    def test_complete_quest_flips_quest_status(self, cfab_dir: Path) -> None:
        quest_dir, _, _ = self._setup_fixture(cfab_dir)
        invoke(
            cfab_dir,
            ["complete-quest", "my-epic", "my-quest", "--body-file", "-"],
            input="# Grail\n",
        )
        quest_data = json.loads((quest_dir / "quest.json").read_text())
        assert quest_data["status"] == "complete"

    def test_complete_quest_promotes_feature_to_ready(self, cfab_dir: Path) -> None:
        _, feature_dir, _ = self._setup_fixture(cfab_dir)
        invoke(
            cfab_dir,
            ["complete-quest", "my-epic", "my-quest", "--body-file", "-"],
            input="# Grail\n",
        )
        feature_data = json.loads((feature_dir / "feature.json").read_text())
        assert feature_data["status"] == "ready"

    def test_complete_quest_moves_frd_pending_to_complete(self, cfab_dir: Path) -> None:
        """P1 — make-or-break: quest row moves Pending→Complete in frd.md."""
        _, feature_dir, _ = self._setup_fixture(cfab_dir)
        invoke(
            cfab_dir,
            ["complete-quest", "my-epic", "my-quest", "--body-file", "-"],
            input="# Grail\n",
        )
        frd_content = (feature_dir / "frd.md").read_text()
        # Quest must appear in Complete table
        assert "my-quest" in frd_content
        # Quest must NOT remain in Pending table
        pending_section = frd_content.split("### Pending")[1] if "### Pending" in frd_content else ""
        assert "my-quest" not in pending_section

    def test_complete_quest_flips_frd_header_when_all_done(self, cfab_dir: Path) -> None:
        """P1: FRD header flips defined→ready when all quests complete."""
        _, feature_dir, _ = self._setup_fixture(cfab_dir)
        invoke(
            cfab_dir,
            ["complete-quest", "my-epic", "my-quest", "--body-file", "-"],
            input="# Grail\n",
        )
        frd_content = (feature_dir / "frd.md").read_text()
        assert "**Status:** ready" in frd_content

    def test_complete_quest_syncs_epic_json(self, cfab_dir: Path) -> None:
        _, _, epic_file = self._setup_fixture(cfab_dir)
        invoke(
            cfab_dir,
            ["complete-quest", "my-epic", "my-quest", "--body-file", "-"],
            input="# Grail\n",
        )
        epic_data = json.loads(epic_file.read_text())
        quest_entry = next(q for q in epic_data["quests"] if q["slug"] == "my-quest")
        assert quest_entry["status"] == "complete"
        feature_entry = next(f for f in epic_data["features"] if f["slug"] == "my-feature")
        assert feature_entry["status"] == "ready"

    def test_complete_quest_requires_evaluating_status(self, cfab_dir: Path) -> None:
        from tests.conftest import make_epic, make_quest
        make_epic(cfab_dir, "e")
        make_quest(cfab_dir, "e", "q", status="researching")  # not evaluating!
        data = invoke(
            cfab_dir,
            ["complete-quest", "e", "q", "--body-file", "-"],
            input="# Grail\n",
        )
        assert data["ok"] is False
        assert "evaluating" in data["error"]["message"]


# ---------------------------------------------------------------------------
# create-feature (standard + --dev-frd)
# ---------------------------------------------------------------------------

class TestCreateFeature:
    def test_standard_no_quests_creates_ready_status(self, cfab_dir: Path) -> None:
        """Zero quest_refs — no research to wait for, so the feature is
        vacuously ready (create-rd gates on 'ready' and nothing else would
        ever promote a quest-less standard feature)."""
        invoke(cfab_dir, ["create-epic", "e", "Epic"])
        data = invoke(cfab_dir, ["create-feature", "e", "my-feature", "My Feature"])
        assert data["ok"] is True
        assert data["post_cascade"]["statuses"]["my-feature"] == "ready"

    def test_standard_writes_frd(self, cfab_dir: Path) -> None:
        invoke(cfab_dir, ["create-epic", "e", "Epic"])
        invoke(cfab_dir, ["create-feature", "e", "my-feature", "My Feature"])
        frd_file = cfab_dir / "planning" / "epics" / "e" / "features" / "my-feature" / "frd.md"
        assert frd_file.exists()

    def test_dev_frd_creates_terminal_status(self, cfab_dir: Path) -> None:
        invoke(cfab_dir, ["create-epic", "e", "Epic"])
        data = invoke(cfab_dir, ["create-feature", "e", "dev-feature", "Dev Feature", "--dev-frd"])
        assert data["ok"] is True
        assert data["post_cascade"]["statuses"]["dev-feature"] == "dev_frd"

    def test_dev_frd_creates_zero_quests(self, cfab_dir: Path) -> None:
        invoke(cfab_dir, ["create-epic", "e", "Epic"])
        invoke(cfab_dir, ["create-feature", "e", "dev-feature", "Dev Feature", "--dev-frd"])
        epic_data = json.loads(
            (cfab_dir / "planning" / "epics" / "e" / "epic.json").read_text()
        )
        assert epic_data["quests"] == []

    def test_dev_frd_has_empty_pipeline_arrays(self, cfab_dir: Path) -> None:
        invoke(cfab_dir, ["create-epic", "e", "Epic"])
        invoke(cfab_dir, ["create-feature", "e", "dev-feature", "Dev Feature", "--dev-frd"])
        feature_data = json.loads(
            (cfab_dir / "planning" / "epics" / "e" / "features" / "dev-feature" / "feature.json").read_text()
        )
        assert feature_data["quest_refs"] == []
        assert feature_data["rds"] == []
        assert feature_data["plans"] == []

    def test_dev_frd_no_quest_progress_in_epic(self, cfab_dir: Path) -> None:
        invoke(cfab_dir, ["create-epic", "e", "Epic"])
        invoke(cfab_dir, ["create-feature", "e", "dev-feature", "Dev Feature", "--dev-frd"])
        epic_data = json.loads(
            (cfab_dir / "planning" / "epics" / "e" / "epic.json").read_text()
        )
        feat = next(f for f in epic_data["features"] if f["slug"] == "dev-feature")
        assert "quest_progress" not in feat


# ---------------------------------------------------------------------------
# create-rd / refine-rd
# ---------------------------------------------------------------------------

class TestRdVerbs:
    def test_create_rd_requires_ready_status(self, cfab_dir: Path) -> None:
        from tests.conftest import make_epic, make_feature
        make_epic(cfab_dir, "e")
        make_feature(cfab_dir, "e", "f", status="defined")  # not ready!
        data = invoke(
            cfab_dir,
            ["create-rd", "e", "f", "1-backend", "Backend RD", "--body-file", "-"],
            input="# RD\n",
        )
        assert data["ok"] is False
        assert "ready" in data["error"]["message"]

    def test_refine_rd_is_status_preserving(self, cfab_dir: Path) -> None:
        """refine-rd must not change feature status or touch epic.json."""
        from tests.conftest import make_epic, make_feature
        make_epic(cfab_dir, "e")

        # Get feature to rds_complete state
        make_feature(
            cfab_dir, "e", "f", status="rds_complete",
            rds=[{"slug": "1-backend", "name": "N", "scope": "s", "status": "complete",
                  "path": "rds/1-backend.md", "created_at": "2026-01-01T00:00:00Z", "updated_at": "2026-01-01T00:00:00Z"}],
        )
        rd_path = cfab_dir / "planning" / "epics" / "e" / "features" / "f" / "rds" / "1-backend.md"
        rd_path.parent.mkdir(parents=True, exist_ok=True)
        rd_path.write_text("# Original RD\n", encoding="utf-8")

        epic_file = cfab_dir / "planning" / "epics" / "e" / "epic.json"
        epic_before = epic_file.read_text(encoding="utf-8")

        data = invoke(
            cfab_dir,
            ["refine-rd", "e", "f", "1-backend", "--body-file", "-"],
            input="# Updated RD\n",
        )
        assert data["ok"] is True

        # epic.json must be unchanged (status-preserving D2)
        assert epic_file.read_text(encoding="utf-8") == epic_before


# ---------------------------------------------------------------------------
# create-plan / refine-plan
# ---------------------------------------------------------------------------

class TestPlanVerbs:
    def test_create_plan_writes_requirements(self, cfab_dir: Path) -> None:
        """Plans use 'requirements' not 'stories' (GAP-V2)."""
        from tests.conftest import make_epic, make_feature
        make_epic(cfab_dir, "e")
        make_feature(
            cfab_dir, "e", "f", status="rds_complete",
            rds=[{"slug": "1-backend", "name": "N", "scope": "s", "status": "complete",
                  "path": "rds/1-backend.md", "created_at": "2026-01-01T00:00:00Z", "updated_at": "2026-01-01T00:00:00Z"}],
        )
        data = invoke(
            cfab_dir,
            ["create-plan", "e", "f", "1-backend", "Plan Name", "--requirements", "5", "--body-file", "-"],
            input="# Plan\n",
        )
        assert data["ok"] is True
        feature_data = json.loads(
            (cfab_dir / "planning" / "epics" / "e" / "features" / "f" / "feature.json").read_text()
        )
        plan = feature_data["plans"][0]
        assert "requirements" in plan
        assert "stories" not in plan

    def test_refine_plan_is_status_preserving(self, cfab_dir: Path) -> None:
        from tests.conftest import make_epic, make_feature
        make_epic(cfab_dir, "e")
        make_feature(
            cfab_dir, "e", "f", status="complete",
            rds=[{"slug": "1-backend", "name": "N", "scope": "s", "status": "complete",
                  "path": "rds/1-backend.md", "created_at": "2026-01-01T00:00:00Z", "updated_at": "2026-01-01T00:00:00Z"}],
            plans=[{"slug": "1-backend-plan", "name": "N", "rd_slug": "1-backend", "status": "complete",
                    "path": "plans/1-backend-plan.md", "created_at": "2026-01-01T00:00:00Z", "updated_at": "2026-01-01T00:00:00Z"}],
        )
        plan_path = cfab_dir / "planning" / "epics" / "e" / "features" / "f" / "plans" / "1-backend-plan.md"
        plan_path.parent.mkdir(parents=True, exist_ok=True)
        plan_path.write_text("# Original Plan\n", encoding="utf-8")

        epic_file = cfab_dir / "planning" / "epics" / "e" / "epic.json"
        epic_before = epic_file.read_text(encoding="utf-8")

        data = invoke(
            cfab_dir,
            ["refine-plan", "e", "f", "1-backend", "--body-file", "-"],
            input="# Updated Plan\n",
        )
        assert data["ok"] is True
        assert epic_file.read_text(encoding="utf-8") == epic_before


# ---------------------------------------------------------------------------
# mark-executed
# ---------------------------------------------------------------------------

class TestMarkExecuted:
    def test_mark_executed_requires_complete_status(self, cfab_dir: Path) -> None:
        from tests.conftest import make_epic, make_feature
        make_epic(cfab_dir, "e")
        make_feature(cfab_dir, "e", "f", status="planning")  # not complete!
        data = invoke(cfab_dir, ["mark-executed", "e", "f"])
        assert data["ok"] is False
        assert "complete" in data["error"]["message"]

    def test_mark_executed_sets_status(self, cfab_dir: Path) -> None:
        from tests.conftest import make_epic, make_feature
        make_epic(cfab_dir, "e")
        make_feature(cfab_dir, "e", "f", status="complete")
        data = invoke(cfab_dir, ["mark-executed", "e", "f"])
        assert data["ok"] is True
        feature_data = json.loads(
            (cfab_dir / "planning" / "epics" / "e" / "features" / "f" / "feature.json").read_text()
        )
        assert feature_data["status"] == "executed"
        assert "executed_at" in feature_data


OLD_STAMP = "2020-01-01T00:00:00Z"


def _seed_mark_executed(
    cfab_dir: Path,
    status: str,
    feature_type: str = "dev_frd",
    in_epic: bool = True,
    executed_at: str | None = None,
) -> dict[str, Path]:
    """Seed epic "e" with feature "f"; the epic's and its registry entry's updated_at are OLD_STAMP."""
    from tests.conftest import make_epic, make_feature

    make_epic(cfab_dir, "e", features=[{"slug": "f", "status": status}] if in_epic else [])
    feature_dir = make_feature(cfab_dir, "e", "f", status=status, feature_type=feature_type)
    paths = {
        "feature": feature_dir / "feature.json",
        "epic": cfab_dir / "planning" / "epics" / "e" / "epic.json",
        "epics": cfab_dir / "planning" / "epics.json",
    }
    epic = json.loads(paths["epic"].read_text())
    epic["updated_at"] = OLD_STAMP
    paths["epic"].write_text(json.dumps(epic, indent=2))
    registry = json.loads(paths["epics"].read_text())
    for entry in registry["epics"]:
        entry["updated_at"] = OLD_STAMP
    paths["epics"].write_text(json.dumps(registry, indent=2))
    if executed_at is not None:
        feature = json.loads(paths["feature"].read_text())
        feature["executed_at"] = executed_at
        paths["feature"].write_text(json.dumps(feature, indent=2))
    return paths


def _mark_executed(cfab_dir: Path, feature_slug: str = "f") -> tuple[int, dict]:
    result = CliRunner().invoke(
        cli,
        ["mark-executed", "e", feature_slug],
        catch_exceptions=False,
        obj={"human": False, "cfab_dir": cfab_dir},
    )
    return result.exit_code, json.loads(result.output)


def _bytes(paths: dict[str, Path]) -> dict[str, bytes]:
    return {name: path.read_bytes() for name, path in paths.items()}


def _store_files(cfab_dir: Path) -> set[str]:
    return {str(p.relative_to(cfab_dir)) for p in cfab_dir.rglob("*")}


class TestMarkExecutedDevFrd:
    def test_R7_T1_fr3_ac7_dev_frd_in_status_dev_frd_is_marked_executed(
        self, cfab_dir: Path
    ) -> None:
        from datetime import datetime

        paths = _seed_mark_executed(cfab_dir, "dev_frd")

        code, data = _mark_executed(cfab_dir)

        assert code == 0
        assert data["ok"] is True
        assert data["post_cascade"]["statuses"] == {"f": "executed"}
        feature = json.loads(paths["feature"].read_text())
        assert feature["status"] == "executed"
        datetime.fromisoformat(feature["executed_at"])

    def test_R7_T2_fr3_ac7_dev_frd_mark_mirrors_executed_into_epic(
        self, cfab_dir: Path
    ) -> None:
        paths = _seed_mark_executed(cfab_dir, "dev_frd")

        _mark_executed(cfab_dir)

        epic = json.loads(paths["epic"].read_text())
        assert [f["status"] for f in epic["features"] if f["slug"] == "f"] == ["executed"]

    def test_R7_T3_fr3_ac7_dev_frd_mark_advances_epic_and_registry_updated_at(
        self, cfab_dir: Path
    ) -> None:
        paths = _seed_mark_executed(cfab_dir, "dev_frd")

        _mark_executed(cfab_dir)

        assert json.loads(paths["epic"].read_text())["updated_at"] != OLD_STAMP
        registry = json.loads(paths["epics"].read_text())
        entry = next(e for e in registry["epics"] if e["slug"] == "e")
        assert entry["updated_at"] != OLD_STAMP

    def test_R7_T4_fr3_ac7_dev_frd_in_draft_is_marked_executed(self, cfab_dir: Path) -> None:
        paths = _seed_mark_executed(cfab_dir, "draft")

        _, data = _mark_executed(cfab_dir)

        assert data["ok"] is True
        assert json.loads(paths["feature"].read_text())["status"] == "executed"
        epic = json.loads(paths["epic"].read_text())
        assert [f["status"] for f in epic["features"] if f["slug"] == "f"] == ["executed"]

    def test_R7_T5_fr3_ac7_dev_frd_in_any_other_status_is_marked_executed(
        self, cfab_dir: Path
    ) -> None:
        paths = _seed_mark_executed(cfab_dir, "ready")

        _, data = _mark_executed(cfab_dir)

        assert data["ok"] is True
        assert json.loads(paths["feature"].read_text())["status"] == "executed"

    def test_R7_T6_fr3_ac7_already_executed_dev_frd_is_a_no_op_success(
        self, cfab_dir: Path
    ) -> None:
        _seed_mark_executed(cfab_dir, "executed", executed_at="2021-05-05T00:00:00Z")

        code, data = _mark_executed(cfab_dir)

        assert code == 0
        assert data["ok"] is True
        assert data["post_cascade"]["statuses"] == {"f": "executed"}
        assert data["post_cascade"]["files_touched"] == []
        assert data["post_cascade"]["already_executed"] is True

    def test_R7_T7_fr3_ac7_already_executed_no_op_writes_nothing(self, cfab_dir: Path) -> None:
        paths = _seed_mark_executed(cfab_dir, "executed", executed_at="2021-05-05T00:00:00Z")
        before, files_before = _bytes(paths), _store_files(cfab_dir)

        _mark_executed(cfab_dir)

        assert _bytes(paths) == before
        assert json.loads(paths["feature"].read_text())["executed_at"] == "2021-05-05T00:00:00Z"
        assert _store_files(cfab_dir) - files_before <= {"planning/epics.json.lock"}
        assert files_before <= _store_files(cfab_dir)

    def test_R7_T8_fr3_ac7_marking_dev_frd_twice_is_idempotent(self, cfab_dir: Path) -> None:
        paths = _seed_mark_executed(cfab_dir, "draft")

        _, first = _mark_executed(cfab_dir)
        executed_at = json.loads(paths["feature"].read_text())["executed_at"]
        _, second = _mark_executed(cfab_dir)

        assert first["ok"] is True
        assert second["ok"] is True
        assert second["post_cascade"]["already_executed"] is True
        assert json.loads(paths["feature"].read_text())["executed_at"] == executed_at

    def test_R7_T9_fr3_dev_frd_missing_from_epic_features_is_still_marked(
        self, cfab_dir: Path
    ) -> None:
        paths = _seed_mark_executed(cfab_dir, "dev_frd", in_epic=False)

        _, data = _mark_executed(cfab_dir)

        assert data["ok"] is True
        assert json.loads(paths["feature"].read_text())["status"] == "executed"
        assert json.loads(paths["epic"].read_text())["features"] == []

    def test_R7_T10_fr3_ac7_standard_feature_in_planning_is_refused(
        self, cfab_dir: Path
    ) -> None:
        paths = _seed_mark_executed(cfab_dir, "planning", feature_type="standard")
        before = _bytes(paths)

        code, data = _mark_executed(cfab_dir)

        assert code == 1
        assert data["ok"] is False
        assert data["error"]["code"] == "PRECONDITION_ERROR"
        assert "complete" in data["error"]["message"]
        assert _bytes(paths) == before

    def test_R7_T11_fr3_ac7_standard_feature_already_executed_is_refused(
        self, cfab_dir: Path
    ) -> None:
        paths = _seed_mark_executed(
            cfab_dir, "executed", feature_type="standard", executed_at="2021-05-05T00:00:00Z"
        )
        before = _bytes(paths)

        code, data = _mark_executed(cfab_dir)

        assert code == 1
        assert data["error"]["code"] == "PRECONDITION_ERROR"
        assert "complete" in data["error"]["message"]
        assert _bytes(paths) == before

    def test_R7_T12_fr3_ac7_standard_feature_in_complete_is_marked_with_mirroring(
        self, cfab_dir: Path
    ) -> None:
        paths = _seed_mark_executed(cfab_dir, "complete", feature_type="standard")

        _, data = _mark_executed(cfab_dir)

        assert data["ok"] is True
        feature = json.loads(paths["feature"].read_text())
        assert feature["status"] == "executed"
        assert feature["executed_at"]
        epic = json.loads(paths["epic"].read_text())
        assert [f["status"] for f in epic["features"] if f["slug"] == "f"] == ["executed"]
        assert str(paths["feature"]) in data["post_cascade"]["files_touched"]

    def test_R7_T13_fr3_unknown_feature_is_refused(self, cfab_dir: Path) -> None:
        from tests.conftest import make_epic

        make_epic(cfab_dir, "e")

        code, data = _mark_executed(cfab_dir, "nope")

        assert code == 1
        assert data["ok"] is False
        assert data["error"]["code"] == "PRECONDITION_ERROR"
        assert "nope" in data["error"]["message"]

    def test_R7_T14_fr3_feature_type_decides_not_the_status_string(
        self, cfab_dir: Path
    ) -> None:
        paths = _seed_mark_executed(cfab_dir, "dev_frd", feature_type="standard")
        feature_bytes = paths["feature"].read_bytes()

        code, data = _mark_executed(cfab_dir)

        assert code == 1
        assert data["error"]["code"] == "PRECONDITION_ERROR"
        assert "complete" in data["error"]["message"]
        assert paths["feature"].read_bytes() == feature_bytes

    def test_R7_T15_fr3_feature_without_type_is_treated_as_standard(
        self, cfab_dir: Path
    ) -> None:
        paths = _seed_mark_executed(cfab_dir, "planning", feature_type="standard")
        feature = json.loads(paths["feature"].read_text())
        del feature["type"]
        paths["feature"].write_text(json.dumps(feature, indent=2))
        feature_bytes = paths["feature"].read_bytes()

        code, data = _mark_executed(cfab_dir)

        assert code == 1
        assert data["error"]["code"] == "PRECONDITION_ERROR"
        assert paths["feature"].read_bytes() == feature_bytes

    def test_R7_T16_fr3_command_help_says_dev_frd_is_accepted(self, cfab_dir: Path) -> None:
        result = CliRunner().invoke(
            cli, ["mark-executed", "--help"], obj={"human": False, "cfab_dir": cfab_dir}
        )

        assert result.exit_code == 0
        assert "dev_frd" in result.output


# ---------------------------------------------------------------------------
# Knowledge verbs
# ---------------------------------------------------------------------------

class TestKnowledgeVerbs:
    def test_index_update_codemap_only_touches_files_components(self, cfab_dir: Path) -> None:
        """D10/P6: update-codemap must NOT touch systems[] in index.json."""
        proj_dir = cfab_dir / "knowledge" / "projects" / "my-project"
        proj_dir.mkdir(parents=True, exist_ok=True)
        index_file = proj_dir / "index.json"
        index_file.write_text(
            json.dumps({"systems": [{"slug": "my-system"}], "files": [], "components": []}) + "\n",
            encoding="utf-8",
        )

        data = invoke(
            cfab_dir,
            ["index", "update-codemap", "my-project", "/src",
             "--files-json", '[{"name": "app.py"}]',
             "--components-json", "[]",
             "--index-md-file", "-"],
            input="# Index\n",
        )
        assert data["ok"] is True

        index_data = json.loads(index_file.read_text())
        # systems[] must be preserved
        assert index_data["systems"] == [{"slug": "my-system"}]
        # files[] updated
        assert index_data["files"] == [{"name": "app.py"}]

    def test_system_add_only_touches_systems_partition(self, cfab_dir: Path) -> None:
        """D10/P6: system add must NOT touch files[]+components[] in index.json."""
        proj_dir = cfab_dir / "knowledge" / "projects" / "my-project"
        proj_dir.mkdir(parents=True, exist_ok=True)
        index_file = proj_dir / "index.json"
        index_file.write_text(
            json.dumps({"systems": [], "files": [{"name": "app.py"}], "components": []}) + "\n",
            encoding="utf-8",
        )

        data = invoke(
            cfab_dir,
            ["system", "add", "my-project", "my-system",
             "--name", "My System", "--body-file", "-"],
            input="# System\n",
        )
        assert data["ok"] is True

        index_data = json.loads(index_file.read_text())
        # files[] must be preserved
        assert index_data["files"] == [{"name": "app.py"}]
        # systems[] updated
        assert any(s["slug"] == "my-system" for s in index_data["systems"])

    def test_candidate_explore_is_destructive_overwrite(self, cfab_dir: Path) -> None:
        """candidate explore: full-file overwrite of systems/CANDIDATES.json [+P8, R6/G16]."""
        # R6 fix: path is now …/systems/CANDIDATES.json (not the old …/CANDIDATES.json)
        systems_dir = cfab_dir / "knowledge" / "projects" / "my-project" / "systems"
        systems_dir.mkdir(parents=True, exist_ok=True)
        candidates_file = systems_dir / "CANDIDATES.json"
        candidates_file.write_text(
            json.dumps({"candidates": [{"slug": "old-candidate"}]}) + "\n",
            encoding="utf-8",
        )

        new_candidates = {"candidates": [{"slug": "new-candidate"}]}
        data = invoke(
            cfab_dir,
            ["candidate", "explore", "my-project", "--candidates-file", "-"],
            input=json.dumps(new_candidates),
        )
        assert data["ok"] is True

        result = json.loads(candidates_file.read_text())
        assert result == new_candidates

    def test_integration_writes_global_index_only(self, cfab_dir: Path) -> None:
        """integration add writes only the global integrations/index.json [+P10].

        R4/G14: entry is now id-keyed (not slug-keyed).
        """
        seed_projects(cfab_dir, ["proj-a", "proj-b"])
        data = invoke(
            cfab_dir,
            ["integration", "add", "my-integration", "--name", "My Integration",
             "--projects", "proj-a,proj-b", "--type", "rest_api", "--status", "active",
             "--body-file", "-"],
            input="# Integration\n",
        )
        assert data["ok"] is True
        global_index = cfab_dir / "knowledge" / "integrations" / "index.json"
        assert global_index.exists()
        index_data = json.loads(global_index.read_text())
        # R4: entries now keyed by 'id', not 'slug'
        ids = [i["id"] for i in index_data["integrations"]]
        assert "my-integration" in ids
