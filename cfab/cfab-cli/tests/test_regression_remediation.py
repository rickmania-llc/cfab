"""Tests for the skill-agent-migration regression remediation.

Covers the verbs/options that restore capability the CLI migration lost:

FRD authoring (RA):
  - create-feature --frd-file (standard: managed-region splice; dev: verbatim)
  - refine-frd (status-preserving narrative rewrite, re-derived managed regions)
  - --size / --size-details persistence (+ show feature read-back)

Revision verbs (RB):
  - refine-grail / refine-quest / refine-epic / refine-feature

Delete verbs (RC):
  - delete-quest / delete-feature / delete-epic

complete-shard G7 gate (RD).

Knowledge metadata (RE):
  - integration sync, system sync --name, index prune-codemap

Per-system staleness (RF):
  - context overview --with-staleness
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest
from click.testing import CliRunner

from cfab_cli.cli import cli

from tests.conftest import make_epic, make_feature, make_quest, read_json, seed_projects, write_json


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


AUTHORED_FRD = """\
# Feature Requirements Document: Cart Sync

## Summary

Cart updates must sync across stores within 2 seconds.

## Prerequisites

- Message broker reachable from both stores.

## Research Dependencies

(placeholder — engine owns this section)

## Requirements

1. Sync latency under 2s.
2. At-least-once delivery.

## Acceptance Criteria

- A cart change in store A appears in store B within 2s.

## Related Knowledge

- cart-sync-service system doc.
"""


def _git(repo: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", "-c", "user.email=t@t", "-c", "user.name=T", *args],
        cwd=repo,
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stdout.strip()


# ---------------------------------------------------------------------------
# RA — create-feature --frd-file
# ---------------------------------------------------------------------------


class TestCreateFeatureFrdFile:
    def test_authored_frd_keeps_narrative_and_splices_tables(self, cfab_dir: Path) -> None:
        invoke(cfab_dir, ["create-epic", "e", "Epic"])
        data = invoke(
            cfab_dir,
            [
                "create-feature", "e", "cart-sync", "Cart Sync",
                "--quest-refs", '[{"slug":"sync-research","provides":"latency data"}]',
                "--frd-file", "-",
            ],
            input=AUTHORED_FRD,
        )
        assert data["ok"] is True

        frd = (cfab_dir / "planning" / "epics" / "e" / "features" / "cart-sync" / "frd.md").read_text()
        # Authored narrative survives
        assert "Cart updates must sync across stores" in frd
        assert "## Acceptance Criteria" in frd
        assert "## Related Knowledge" in frd
        # Engine-managed section replaced the placeholder
        assert "(placeholder — engine owns this section)" not in frd
        assert "### Pending (Research Needed)" in frd
        assert "### Complete (Grails Available)" in frd
        assert "| sync-research | | latency data |" in frd
        # Status header normalized within the flip window
        head = "\n".join(frd.split("\n")[:15])
        assert "**Status:** defined" in head

    def test_authored_frd_without_rd_heading_rejected_when_quest_refs(self, cfab_dir: Path) -> None:
        invoke(cfab_dir, ["create-epic", "e", "Epic"])
        data = invoke(
            cfab_dir,
            [
                "create-feature", "e", "f", "F",
                "--quest-refs", '[{"slug":"q1","provides":"x"}]',
                "--frd-file", "-",
            ],
            input="# FRD\n\n## Summary\n\nNo placeholder here.\n",
        )
        assert data["ok"] is False
        assert data["error"]["code"] == "VALIDATION_ERROR"
        assert "Research Dependencies" in data["error"]["message"]

    def test_authored_frd_without_heading_ok_when_no_quest_refs(self, cfab_dir: Path) -> None:
        invoke(cfab_dir, ["create-epic", "e", "Epic"])
        data = invoke(
            cfab_dir,
            ["create-feature", "e", "f", "F", "--frd-file", "-"],
            input="# FRD\n\n## Summary\n\nStandalone.\n",
        )
        assert data["ok"] is True
        frd = (cfab_dir / "planning" / "epics" / "e" / "features" / "f" / "frd.md").read_text()
        assert "Standalone." in frd
        # Zero quest_refs -> vacuously ready at creation (no research to wait for).
        assert "**Status:** ready" in "\n".join(frd.split("\n")[:15])

    def test_frd_file_exclusive_with_objective_scope(self, cfab_dir: Path) -> None:
        invoke(cfab_dir, ["create-epic", "e", "Epic"])
        data = invoke(
            cfab_dir,
            ["create-feature", "e", "f", "F", "--frd-file", "-", "--objective", "obj"],
            input=AUTHORED_FRD,
        )
        assert data["ok"] is False
        assert data["error"]["code"] == "VALIDATION_ERROR"

    def test_dev_frd_authored_body_written_verbatim(self, cfab_dir: Path) -> None:
        invoke(cfab_dir, ["create-epic", "e", "Epic"])
        body = (
            "# Developer FRD: Tooling\n\n## Summary\n\nHand-authored dev FRD.\n\n"
            "## Prerequisites\n\n- none\n\n## Requirements\n\n1. Do the thing.\n"
        )
        data = invoke(
            cfab_dir,
            ["create-feature", "e", "tooling", "Tooling", "--dev-frd", "--frd-file", "-"],
            input=body,
        )
        assert data["ok"] is True
        frd = (cfab_dir / "planning" / "epics" / "e" / "features" / "tooling" / "frd.md").read_text()
        assert frd == body

    def test_authored_frd_survives_complete_quest_cascade(self, cfab_dir: Path) -> None:
        """The keystone check: the spliced FRD stays rewritable by complete-quest."""
        invoke(cfab_dir, ["create-epic", "e", "Epic"])
        invoke(cfab_dir, [
            "create-quest", "e", "sync-research", "Sync Research", "latency",
            "--shards", '[{"slug":"s1","question":"How fast?","status":"pending"}]',
        ])
        invoke(
            cfab_dir,
            [
                "create-feature", "e", "cart-sync", "Cart Sync",
                "--quest-refs", '[{"slug":"sync-research","provides":"latency data"}]',
                "--frd-file", "-",
            ],
            input=AUTHORED_FRD,
        )
        invoke(cfab_dir, ["complete-shard", "e", "sync-research", "s1", "--body-file", "-"],
               input="# Findings\n")
        data = invoke(cfab_dir, ["complete-quest", "e", "sync-research", "--body-file", "-"],
                      input="# Grail\n")
        assert data["ok"] is True

        frd = (cfab_dir / "planning" / "epics" / "e" / "features" / "cart-sync" / "frd.md").read_text()
        # Quest row moved Pending → Complete with the grail link
        assert "| sync-research | [grail.md](../quests/sync-research/grail.md) | latency data |" in frd
        # Header flipped defined → ready
        assert "**Status:** ready" in "\n".join(frd.split("\n")[:15])
        # Authored narrative still intact
        assert "## Acceptance Criteria" in frd
        assert "Cart updates must sync across stores" in frd

    def test_size_and_size_details_persisted(self, cfab_dir: Path) -> None:
        invoke(cfab_dir, ["create-epic", "e", "Epic"])
        data = invoke(cfab_dir, [
            "create-feature", "e", "f", "F",
            "--size", "L",
            "--size-details", '{"sprint_estimate": "2-3 sprints", "duration": "4-6 weeks"}',
        ])
        assert data["ok"] is True
        feature = read_json(cfab_dir / "planning" / "epics" / "e" / "features" / "f" / "feature.json")
        assert feature["size"] == "L"
        assert feature["size_details"]["sprint_estimate"] == "2-3 sprints"

        shown = invoke(cfab_dir, ["show", "feature", "e", "f"])
        assert shown["data"]["size"] == "L"
        assert shown["data"]["size_details"]["duration"] == "4-6 weeks"

    def test_invalid_size_details_json_rejected(self, cfab_dir: Path) -> None:
        invoke(cfab_dir, ["create-epic", "e", "Epic"])
        data = invoke(cfab_dir, [
            "create-feature", "e", "f", "F", "--size-details", "not json",
        ])
        assert data["ok"] is False
        assert data["error"]["code"] == "VALIDATION_ERROR"


# ---------------------------------------------------------------------------
# RA — refine-frd
# ---------------------------------------------------------------------------


class TestRefineFrd:
    def test_refine_frd_rewrites_narrative_and_rederives_tables(self, cfab_dir: Path) -> None:
        invoke(cfab_dir, ["create-epic", "e", "Epic"])
        invoke(cfab_dir, [
            "create-feature", "e", "f", "F",
            "--quest-refs", '[{"slug":"q1","provides":"answers"}]',
        ])
        new_body = (
            "# FRD: F (revised)\n\n## Summary\n\nRevised narrative.\n\n"
            "## Research Dependencies\n\nstale placeholder\n\n## Scope\n\nEverything.\n"
        )
        data = invoke(cfab_dir, ["refine-frd", "e", "f", "--body-file", "-"], input=new_body)
        assert data["ok"] is True
        assert data["post_cascade"]["statuses"]["f"] == "refined"

        frd = (cfab_dir / "planning" / "epics" / "e" / "features" / "f" / "frd.md").read_text()
        assert "Revised narrative." in frd
        assert "stale placeholder" not in frd
        assert "| q1 | | answers |" in frd
        # Status preserved (feature is still defined)
        assert "**Status:** defined" in "\n".join(frd.split("\n")[:15])
        feature = read_json(cfab_dir / "planning" / "epics" / "e" / "features" / "f" / "feature.json")
        assert feature["status"] == "defined"

    def test_refine_frd_resyncs_stale_status_header(self, cfab_dir: Path) -> None:
        """O10: the FRD header goes stale after 'ready' — refine-frd re-syncs it."""
        make_epic(cfab_dir, "e")
        make_feature(cfab_dir, "e", "f", status="complete")
        data = invoke(
            cfab_dir,
            ["refine-frd", "e", "f", "--body-file", "-"],
            input="# FRD\n\n**Status:** ready\n\n## Summary\n\nRevised.\n",
        )
        assert data["ok"] is True
        frd = (cfab_dir / "planning" / "epics" / "e" / "features" / "f" / "frd.md").read_text()
        assert "**Status:** complete" in frd

    def test_refine_frd_dev_feature_verbatim(self, cfab_dir: Path) -> None:
        invoke(cfab_dir, ["create-epic", "e", "Epic"])
        invoke(cfab_dir, ["create-feature", "e", "d", "D", "--dev-frd"])
        body = "# Developer FRD: D\n\nFully authored now.\n"
        data = invoke(cfab_dir, ["refine-frd", "e", "d", "--body-file", "-"], input=body)
        assert data["ok"] is True
        frd = (cfab_dir / "planning" / "epics" / "e" / "features" / "d" / "frd.md").read_text()
        assert frd == body

    def test_refine_frd_missing_feature(self, cfab_dir: Path) -> None:
        make_epic(cfab_dir, "e")
        data = invoke(cfab_dir, ["refine-frd", "e", "nope", "--body-file", "-"], input="# x\n")
        assert data["ok"] is False
        assert data["error"]["code"] == "PRECONDITION_ERROR"


# ---------------------------------------------------------------------------
# RB — refine-grail
# ---------------------------------------------------------------------------


class TestRefineGrail:
    def _synthesized_quest(self, cfab_dir: Path) -> None:
        make_epic(cfab_dir, "e")
        make_quest(
            cfab_dir, "e", "q", status="evaluating",
            shard_map=[{"slug": "s1", "question": "Q?", "status": "complete"}],
        )
        invoke(cfab_dir, ["complete-quest", "e", "q", "--body-file", "-"], input="# Grail v1\n")

    def test_refine_grail_rewrites_content(self, cfab_dir: Path) -> None:
        self._synthesized_quest(cfab_dir)
        data = invoke(cfab_dir, ["refine-grail", "e", "q", "--body-file", "-"],
                      input="# Grail v2 (corrected)\n")
        assert data["ok"] is True
        grail = (cfab_dir / "planning" / "epics" / "e" / "quests" / "q" / "grail.md").read_text()
        assert "Grail v2 (corrected)" in grail
        quest = read_json(cfab_dir / "planning" / "epics" / "e" / "quests" / "q" / "quest.json")
        assert quest["status"] == "complete"

    def test_refine_grail_requires_complete_quest(self, cfab_dir: Path) -> None:
        make_epic(cfab_dir, "e")
        make_quest(cfab_dir, "e", "q", status="researching")
        data = invoke(cfab_dir, ["refine-grail", "e", "q", "--body-file", "-"], input="# G\n")
        assert data["ok"] is False
        assert data["error"]["code"] == "PRECONDITION_ERROR"
        assert "complete" in data["error"]["message"]


# ---------------------------------------------------------------------------
# RB — refine-quest
# ---------------------------------------------------------------------------


class TestRefineQuest:
    def test_rename_syncs_epic_json(self, cfab_dir: Path) -> None:
        invoke(cfab_dir, ["create-epic", "e", "Epic"])
        invoke(cfab_dir, ["create-quest", "e", "q", "Old Name", "goal"])
        data = invoke(cfab_dir, ["refine-quest", "e", "q", "--name", "New Name"])
        assert data["ok"] is True
        quest = read_json(cfab_dir / "planning" / "epics" / "e" / "quests" / "q" / "quest.json")
        assert quest["name"] == "New Name"
        epic = read_json(cfab_dir / "planning" / "epics" / "e" / "epic.json")
        assert epic["quests"][0]["name"] == "New Name"

    def test_goal_body_and_summary(self, cfab_dir: Path) -> None:
        invoke(cfab_dir, ["create-epic", "e", "Epic"])
        invoke(cfab_dir, ["create-quest", "e", "q", "Q", "thin goal"])
        data = invoke(
            cfab_dir,
            ["refine-quest", "e", "q", "--goal-summary", "richer goal", "--body-file", "-"],
            input="# Q\n\nRich goal document with context and success criteria.\n",
        )
        assert data["ok"] is True
        quest = read_json(cfab_dir / "planning" / "epics" / "e" / "quests" / "q" / "quest.json")
        assert quest["goal_summary"] == "richer goal"
        goal = (cfab_dir / "planning" / "epics" / "e" / "quests" / "q" / "goal.md").read_text()
        assert "success criteria" in goal

    def test_related_lists_replaced(self, cfab_dir: Path) -> None:
        invoke(cfab_dir, ["create-epic", "e", "Epic"])
        invoke(cfab_dir, ["create-quest", "e", "q", "Q", "goal"])
        data = invoke(cfab_dir, [
            "refine-quest", "e", "q",
            "--related-projects", "meridian-sync, atlas-portal",
            "--related-systems", "cart-sync",
        ])
        assert data["ok"] is True
        quest = read_json(cfab_dir / "planning" / "epics" / "e" / "quests" / "q" / "quest.json")
        assert quest["related_projects"] == ["meridian-sync", "atlas-portal"]
        assert quest["related_systems"] == ["cart-sync"]

    def test_add_and_remove_shards(self, cfab_dir: Path) -> None:
        make_epic(cfab_dir, "e")
        make_quest(
            cfab_dir, "e", "q", status="researching",
            shard_map=[
                {"slug": "s1", "question": "A?", "status": "complete"},
                {"slug": "s2", "question": "B?", "status": "pending"},
            ],
        )
        shard_md = cfab_dir / "planning" / "epics" / "e" / "quests" / "q" / "shards" / "s2.md"
        shard_md.parent.mkdir(parents=True, exist_ok=True)
        shard_md.write_text("# s2 partial\n", encoding="utf-8")

        data = invoke(cfab_dir, [
            "refine-quest", "e", "q",
            "--add-shards", '[{"slug":"s3","question":"C?"}]',
            "--remove-shards", "s2",
        ])
        assert data["ok"] is True
        quest = read_json(cfab_dir / "planning" / "epics" / "e" / "quests" / "q" / "quest.json")
        slugs = [s["slug"] for s in quest["shard_map"]]
        assert slugs == ["s1", "s3"]
        assert quest["shard_map"][1]["status"] == "pending"
        assert not shard_md.exists()

    def test_shard_edit_blocked_on_complete_quest(self, cfab_dir: Path) -> None:
        make_epic(cfab_dir, "e")
        make_quest(cfab_dir, "e", "q", status="complete",
                   shard_map=[{"slug": "s1", "question": "A?", "status": "complete"}])
        data = invoke(cfab_dir, [
            "refine-quest", "e", "q", "--add-shards", '[{"slug":"s2","question":"B?"}]',
        ])
        assert data["ok"] is False
        assert data["error"]["code"] == "PRECONDITION_ERROR"
        assert "refine-grail" in data["error"]["message"]

    def test_metadata_edit_allowed_on_complete_quest(self, cfab_dir: Path) -> None:
        make_epic(cfab_dir, "e")
        make_quest(cfab_dir, "e", "q", status="complete")
        data = invoke(cfab_dir, ["refine-quest", "e", "q", "--related-projects", "meridian-sync"])
        assert data["ok"] is True

    def test_nothing_to_refine(self, cfab_dir: Path) -> None:
        make_epic(cfab_dir, "e")
        make_quest(cfab_dir, "e", "q")
        data = invoke(cfab_dir, ["refine-quest", "e", "q"])
        assert data["ok"] is False
        assert data["error"]["code"] == "VALIDATION_ERROR"


# ---------------------------------------------------------------------------
# RB — refine-epic / refine-feature
# ---------------------------------------------------------------------------


class TestRefineEpic:
    def test_rename_and_description(self, cfab_dir: Path) -> None:
        invoke(cfab_dir, ["create-epic", "e", "Old Epic"])
        data = invoke(cfab_dir, [
            "refine-epic", "e", "--name", "New Epic", "--description", "The real vision.",
        ])
        assert data["ok"] is True
        epic = read_json(cfab_dir / "planning" / "epics" / "e" / "epic.json")
        assert epic["name"] == "New Epic"
        registry = read_json(cfab_dir / "planning" / "epics.json")
        assert registry["epics"][0]["name"] == "New Epic"
        desc = (cfab_dir / "planning" / "epics" / "e" / "description.md").read_text()
        assert "The real vision." in desc
        assert "# New Epic" in desc

    def test_body_file_full_replacement(self, cfab_dir: Path) -> None:
        invoke(cfab_dir, ["create-epic", "e", "Epic"])
        data = invoke(cfab_dir, ["refine-epic", "e", "--body-file", "-"],
                      input="# Epic\n\nLong-form vision doc.\n")
        assert data["ok"] is True
        desc = (cfab_dir / "planning" / "epics" / "e" / "description.md").read_text()
        assert "Long-form vision doc." in desc

    def test_nothing_to_refine(self, cfab_dir: Path) -> None:
        invoke(cfab_dir, ["create-epic", "e", "Epic"])
        data = invoke(cfab_dir, ["refine-epic", "e"])
        assert data["ok"] is False
        assert data["error"]["code"] == "VALIDATION_ERROR"


class TestRefineFeature:
    def test_rename_size_and_related(self, cfab_dir: Path) -> None:
        invoke(cfab_dir, ["create-epic", "e", "Epic"])
        invoke(cfab_dir, ["create-feature", "e", "f", "Old F"])
        data = invoke(cfab_dir, [
            "refine-feature", "e", "f",
            "--name", "New F",
            "--size", "XL",
            "--size-details", '{"sprint_estimate": "4+ sprints"}',
            "--related-projects", "meridian-sync",
        ])
        assert data["ok"] is True
        feature = read_json(cfab_dir / "planning" / "epics" / "e" / "features" / "f" / "feature.json")
        assert feature["name"] == "New F"
        assert feature["size"] == "XL"
        assert feature["related_projects"] == ["meridian-sync"]
        # Status untouched by refine -- a zero-quest feature is created 'ready'
        # (vacuously: no research to wait for) and refine preserves that.
        assert feature["status"] == "ready"
        epic = read_json(cfab_dir / "planning" / "epics" / "e" / "epic.json")
        assert epic["features"][0]["name"] == "New F"

    def test_description_rewrite(self, cfab_dir: Path) -> None:
        invoke(cfab_dir, ["create-epic", "e", "Epic"])
        invoke(cfab_dir, ["create-feature", "e", "f", "F"])
        data = invoke(cfab_dir, ["refine-feature", "e", "f", "--description", "Now with prose."])
        assert data["ok"] is True
        desc = (cfab_dir / "planning" / "epics" / "e" / "features" / "f" / "description.md").read_text()
        assert "Now with prose." in desc

    def test_nothing_to_refine(self, cfab_dir: Path) -> None:
        invoke(cfab_dir, ["create-epic", "e", "Epic"])
        invoke(cfab_dir, ["create-feature", "e", "f", "F"])
        data = invoke(cfab_dir, ["refine-feature", "e", "f"])
        assert data["ok"] is False
        assert data["error"]["code"] == "VALIDATION_ERROR"


# ---------------------------------------------------------------------------
# RC — delete verbs
# ---------------------------------------------------------------------------


class TestDeleteQuest:
    def test_delete_unreferenced_quest(self, cfab_dir: Path) -> None:
        invoke(cfab_dir, ["create-epic", "e", "Epic"])
        invoke(cfab_dir, ["create-quest", "e", "q", "Q", "goal"])
        data = invoke(cfab_dir, ["delete-quest", "e", "q"])
        assert data["ok"] is True
        assert not (cfab_dir / "planning" / "epics" / "e" / "quests" / "q").exists()
        epic = read_json(cfab_dir / "planning" / "epics" / "e" / "epic.json")
        assert epic["quests"] == []

    def test_delete_referenced_quest_refused(self, cfab_dir: Path) -> None:
        invoke(cfab_dir, ["create-epic", "e", "Epic"])
        invoke(cfab_dir, [
            "create-feature", "e", "f", "F",
            "--quest-refs", '[{"slug":"q","provides":"x"}]',
        ])
        data = invoke(cfab_dir, ["delete-quest", "e", "q"])
        assert data["ok"] is False
        assert data["error"]["code"] == "PRECONDITION_ERROR"
        assert "f" in data["error"]["details"]["referenced_by_features"]

    def test_delete_missing_quest(self, cfab_dir: Path) -> None:
        invoke(cfab_dir, ["create-epic", "e", "Epic"])
        data = invoke(cfab_dir, ["delete-quest", "e", "nope"])
        assert data["ok"] is False
        assert data["error"]["code"] == "PRECONDITION_ERROR"


class TestDeleteFeature:
    def test_delete_clears_quest_back_refs(self, cfab_dir: Path) -> None:
        invoke(cfab_dir, ["create-epic", "e", "Epic"])
        invoke(cfab_dir, [
            "create-feature", "e", "f", "F",
            "--quest-refs", '[{"slug":"q","provides":"x"}]',
        ])
        quest_file = cfab_dir / "planning" / "epics" / "e" / "quests" / "q" / "quest.json"
        assert read_json(quest_file)["referenced_by_features"] == ["f"]

        data = invoke(cfab_dir, ["delete-feature", "e", "f"])
        assert data["ok"] is True
        assert not (cfab_dir / "planning" / "epics" / "e" / "features" / "f").exists()
        quest = read_json(quest_file)
        assert quest["referenced_by_features"] == []
        assert quest["created_by_feature"] is None
        epic = read_json(cfab_dir / "planning" / "epics" / "e" / "epic.json")
        assert epic["features"] == []
        # The quest itself survives (research stays valuable)
        assert quest_file.exists()

    def test_delete_missing_feature(self, cfab_dir: Path) -> None:
        invoke(cfab_dir, ["create-epic", "e", "Epic"])
        data = invoke(cfab_dir, ["delete-feature", "e", "nope"])
        assert data["ok"] is False
        assert data["error"]["code"] == "PRECONDITION_ERROR"


class TestDeleteEpic:
    def test_delete_non_empty_epic_refused(self, cfab_dir: Path) -> None:
        invoke(cfab_dir, ["create-epic", "e", "Epic"])
        invoke(cfab_dir, ["create-quest", "e", "q", "Q", "goal"])
        data = invoke(cfab_dir, ["delete-epic", "e"])
        assert data["ok"] is False
        assert data["error"]["code"] == "PRECONDITION_ERROR"
        assert "archive-epic" in data["error"]["message"]

    def test_delete_empty_epic(self, cfab_dir: Path) -> None:
        invoke(cfab_dir, ["create-epic", "e", "Epic"])
        data = invoke(cfab_dir, ["delete-epic", "e"])
        assert data["ok"] is True
        assert not (cfab_dir / "planning" / "epics" / "e").exists()
        registry = read_json(cfab_dir / "planning" / "epics.json")
        assert registry["epics"] == []


# ---------------------------------------------------------------------------
# RD — complete-shard G7 gate
# ---------------------------------------------------------------------------


class TestCompleteShardGate:
    def test_recompletion_blocked_after_synthesis(self, cfab_dir: Path) -> None:
        make_epic(cfab_dir, "e")
        make_quest(cfab_dir, "e", "q", status="complete",
                   shard_map=[{"slug": "s1", "question": "Q?", "status": "complete"}])
        data = invoke(cfab_dir, ["complete-shard", "e", "q", "s1", "--body-file", "-"],
                      input="# Edited after synthesis\n")
        assert data["ok"] is False
        assert data["error"]["code"] == "PRECONDITION_ERROR"
        assert "refine-grail" in data["error"]["message"]

    def test_recompletion_still_allowed_pre_synthesis(self, cfab_dir: Path) -> None:
        make_epic(cfab_dir, "e")
        make_quest(cfab_dir, "e", "q", status="evaluating",
                   shard_map=[{"slug": "s1", "question": "Q?", "status": "complete"}])
        data = invoke(cfab_dir, ["complete-shard", "e", "q", "s1", "--body-file", "-"],
                      input="# Revised research\n")
        assert data["ok"] is True


# ---------------------------------------------------------------------------
# RE — integration sync
# ---------------------------------------------------------------------------


class TestIntegrationSync:
    def _seeded_integration(self, cfab_dir: Path) -> None:
        seed_projects(cfab_dir, ["proj-a", "proj-b", "proj-c"])
        invoke(
            cfab_dir,
            [
                "integration", "add", "a-to-b",
                "--name", "A to B",
                "--projects", "proj-a,proj-b",
                "--type", "rest_api",
                "--status", "active",
                "--description", "original",
                "--body-file", "-",
            ],
            input="# A to B\n\nDoc body.\n",
        )

    def _entry(self, cfab_dir: Path) -> dict:
        index = read_json(cfab_dir / "knowledge" / "integrations" / "index.json")
        return next(i for i in index["integrations"] if i.get("id") == "a-to-b")

    def test_metadata_only_sync(self, cfab_dir: Path) -> None:
        self._seeded_integration(cfab_dir)
        before = self._entry(cfab_dir)
        data = invoke(cfab_dir, [
            "integration", "sync", "a-to-b",
            "--name", "A ⇄ B",
            "--type", "message_queue",
            "--status", "deprecated",
            "--description", "revised",
            "--projects", "proj-a,proj-c",
        ])
        assert data["ok"] is True
        entry = self._entry(cfab_dir)
        assert entry["name"] == "A ⇄ B"
        assert entry["type"] == "message_queue"
        assert entry["status"] == "deprecated"
        assert entry["description"] == "revised"
        assert entry["projects"] == ["proj-a", "proj-c"]
        assert entry["documented_at"] == before["documented_at"]
        assert "updated_at" in entry
        # .md untouched on a metadata-only sync
        md = (cfab_dir / "knowledge" / "integrations" / "a-to-b.md").read_text()
        assert "Doc body." in md

    def test_sync_with_body(self, cfab_dir: Path) -> None:
        self._seeded_integration(cfab_dir)
        data = invoke(
            cfab_dir,
            ["integration", "sync", "a-to-b", "--body-file", "-"],
            input="# A to B\n\nRewritten body.\n",
        )
        assert data["ok"] is True
        md = (cfab_dir / "knowledge" / "integrations" / "a-to-b.md").read_text()
        assert "Rewritten body." in md

    def test_invalid_enum_rejected(self, cfab_dir: Path) -> None:
        self._seeded_integration(cfab_dir)
        data = invoke(cfab_dir, ["integration", "sync", "a-to-b", "--type", "carrier-pigeon"])
        assert data["ok"] is False
        assert data["error"]["code"] == "VALIDATION_ERROR"

    def test_unknown_integration(self, cfab_dir: Path) -> None:
        self._seeded_integration(cfab_dir)
        data = invoke(cfab_dir, ["integration", "sync", "nope", "--name", "X"])
        assert data["ok"] is False
        assert data["error"]["code"] == "PRECONDITION_ERROR"
        assert "a-to-b" in data["error"]["details"]["available_integrations"]

    def test_nothing_to_sync(self, cfab_dir: Path) -> None:
        self._seeded_integration(cfab_dir)
        data = invoke(cfab_dir, ["integration", "sync", "a-to-b"])
        assert data["ok"] is False
        assert data["error"]["code"] == "VALIDATION_ERROR"

    def test_projects_min_two(self, cfab_dir: Path) -> None:
        self._seeded_integration(cfab_dir)
        data = invoke(cfab_dir, ["integration", "sync", "a-to-b", "--projects", "proj-a"])
        assert data["ok"] is False
        assert data["error"]["code"] == "VALIDATION_ERROR"


# ---------------------------------------------------------------------------
# RE — system sync --name (rename)
# ---------------------------------------------------------------------------


class TestSystemRename:
    def test_sync_renames_entry(self, cfab_dir: Path) -> None:
        seed_projects(cfab_dir, ["proj-a"])
        invoke(
            cfab_dir,
            ["system", "add", "proj-a", "auth", "--name", "Old Auth", "--body-file", "-"],
            input="# Old Auth\n\nDoc.\n",
        )
        data = invoke(
            cfab_dir,
            ["system", "sync", "proj-a", "auth", "--name", "Token Auth", "--body-file", "-"],
            input="# Token Auth\n\nDoc.\n",
        )
        assert data["ok"] is True
        index = read_json(cfab_dir / "knowledge" / "projects" / "proj-a" / "index.json")
        entry = next(s for s in index["systems"] if s["slug"] == "auth")
        assert entry["name"] == "Token Auth"


# ---------------------------------------------------------------------------
# RE — index prune-codemap
# ---------------------------------------------------------------------------


class TestPruneCodemap:
    def _seed_code_map(self, cfab_dir: Path) -> Path:
        proj_dir = cfab_dir / "knowledge" / "projects" / "proj-a"
        root_index = proj_dir / "code-map" / "index.md"
        root_index.parent.mkdir(parents=True, exist_ok=True)
        root_index.write_text(
            "# proj-a\n\n## Contents\n\n"
            "| Directory | Purpose |\n|-----------|---------|\n"
            "| [src/](src/index.md) | Source |\n"
            "| [legacy/](legacy/index.md) | Old code |\n",
            encoding="utf-8",
        )
        for d in ("src", "legacy"):
            child = proj_dir / "code-map" / d / "index.md"
            child.parent.mkdir(parents=True, exist_ok=True)
            child.write_text(f"# {d}\n\nFiles.\n", encoding="utf-8")
        write_json(proj_dir / "index.json", {
            "files": [
                "code-map/index.md",
                "code-map/src/index.md",
                "code-map/legacy/index.md",
            ],
            "components": [{"name": "backend"}],
            "systems": [{"slug": "auth", "name": "Auth"}],
        })
        return proj_dir

    def test_prune_removes_node_row_and_files_entry(self, cfab_dir: Path) -> None:
        proj_dir = self._seed_code_map(cfab_dir)
        data = invoke(cfab_dir, ["index", "prune-codemap", "proj-a", "legacy"])
        assert data["ok"] is True
        assert data["post_cascade"]["statuses"]["legacy"] == "pruned"

        assert not (proj_dir / "code-map" / "legacy").exists()
        root = (proj_dir / "code-map" / "index.md").read_text()
        assert "legacy" not in root
        assert "[src/](src/index.md)" in root
        index = read_json(proj_dir / "index.json")
        assert "code-map/legacy/index.md" not in index["files"]
        assert "code-map/src/index.md" in index["files"]
        # Other partitions untouched
        assert index["components"] == [{"name": "backend"}]
        assert index["systems"] == [{"slug": "auth", "name": "Auth"}]

    def test_prune_refuses_node_with_children(self, cfab_dir: Path) -> None:
        proj_dir = self._seed_code_map(cfab_dir)
        nested = proj_dir / "code-map" / "src" / "network" / "index.md"
        nested.parent.mkdir(parents=True, exist_ok=True)
        nested.write_text("# network\n", encoding="utf-8")
        data = invoke(cfab_dir, ["index", "prune-codemap", "proj-a", "src"])
        assert data["ok"] is False
        assert data["error"]["code"] == "PRECONDITION_ERROR"
        assert "network" in str(data["error"]["details"]["children"])

    def test_prune_refuses_root(self, cfab_dir: Path) -> None:
        self._seed_code_map(cfab_dir)
        data = invoke(cfab_dir, ["index", "prune-codemap", "proj-a", "/"])
        assert data["ok"] is False
        assert data["error"]["code"] == "VALIDATION_ERROR"

    def test_prune_missing_node(self, cfab_dir: Path) -> None:
        self._seed_code_map(cfab_dir)
        data = invoke(cfab_dir, ["index", "prune-codemap", "proj-a", "nope"])
        assert data["ok"] is False
        assert data["error"]["code"] == "PRECONDITION_ERROR"


# ---------------------------------------------------------------------------
# RF — context overview --with-staleness
# ---------------------------------------------------------------------------


class TestOverviewStaleness:
    def _seed_repo_and_systems(self, cfab_dir: Path, tmp_path: Path) -> None:
        repo = tmp_path / "repo"
        repo.mkdir()
        _git(repo, "init", "-q")
        (repo / "auth.ts").write_text("v1\n", encoding="utf-8")
        (repo / "billing.ts").write_text("v1\n", encoding="utf-8")
        _git(repo, "add", ".")
        _git(repo, "commit", "-qm", "initial")
        indexed_sha = _git(repo, "rev-parse", "HEAD")

        # A second commit that touches ONLY auth.ts
        (repo / "auth.ts").write_text("v2\n", encoding="utf-8")
        _git(repo, "add", ".")
        _git(repo, "commit", "-qm", "change auth")

        proj_dir = cfab_dir / "knowledge" / "projects" / "proj-a"
        systems_dir = proj_dir / "systems"
        systems_dir.mkdir(parents=True, exist_ok=True)
        for slug in ("auth", "billing", "mystery"):
            (systems_dir / f"{slug}.md").write_text(f"# {slug}\n\nDoc.\n", encoding="utf-8")

        write_json(proj_dir / "index.json", {
            "files": [],
            "components": [],
            "systems": [
                {"slug": "auth", "name": "Auth", "entry_points": ["auth.ts"], "indexed": indexed_sha},
                {"slug": "billing", "name": "Billing", "entry_points": ["billing.ts"], "indexed": indexed_sha},
                {"slug": "mystery", "name": "Mystery"},  # no indexed/entry_points
            ],
        })
        write_json(cfab_dir / "knowledge" / "projects.json", {
            "projects": [{"id": "proj-a", "path": str(repo), "branch": "main"}],
        })

    def test_staleness_annotations(self, cfab_dir: Path, tmp_path: Path) -> None:
        self._seed_repo_and_systems(cfab_dir, tmp_path)
        data = invoke(cfab_dir, ["context", "overview", "--with-staleness"])
        assert data["ok"] is True

        by_slug = {s["slug"]: s for s in data["data"]["systems"]}
        assert by_slug["auth"]["staleness"]["status"] == "stale"
        assert by_slug["auth"]["staleness"]["changed_files"] == 1
        assert by_slug["billing"]["staleness"]["status"] == "fresh"
        assert by_slug["mystery"]["staleness"]["status"] == "unknown"

        totals = data["data"]["totals"]
        assert totals["systems_stale"] == 1
        assert totals["systems_staleness_unknown"] == 1

    def test_overview_without_flag_has_no_staleness(self, cfab_dir: Path, tmp_path: Path) -> None:
        self._seed_repo_and_systems(cfab_dir, tmp_path)
        data = invoke(cfab_dir, ["context", "overview"])
        assert data["ok"] is True
        assert all("staleness" not in s for s in data["data"]["systems"])
        assert "systems_stale" not in data["data"]["totals"]


# ---------------------------------------------------------------------------
# Parity-test findings — preserve-if-absent semantics (the "omission must
# never be destructive" fixes)
# ---------------------------------------------------------------------------


class TestUpdateCodemapPreserveIfAbsent:
    def _seed_index(self, cfab_dir: Path) -> Path:
        proj_dir = cfab_dir / "knowledge" / "projects" / "proj-a"
        proj_dir.mkdir(parents=True, exist_ok=True)
        index_file = proj_dir / "index.json"
        write_json(index_file, {
            "systems": [{"slug": "auth", "name": "Auth"}],
            "files": ["overview.md", "code-map/index.md", "systems/auth.md"],
            "components": [{"name": "backend"}],
        })
        return index_file

    def _update(self, cfab_dir: Path, extra: list[str]) -> dict:
        return invoke(
            cfab_dir,
            ["index", "update-codemap", "proj-a", "src", "--index-md-file", "-", *extra],
            input="# src\n",
        )

    def test_omitted_flags_preserve_both_arrays(self, cfab_dir: Path) -> None:
        """The parity-test wipe: omitting --files-json/--components-json must
        leave the existing arrays byte-identical, not clobber them to []."""
        index_file = self._seed_index(cfab_dir)
        data = self._update(cfab_dir, [])
        assert data["ok"] is True
        after = read_json(index_file)
        assert after["files"] == ["overview.md", "code-map/index.md", "systems/auth.md"]
        assert after["components"] == [{"name": "backend"}]
        assert after["systems"] == [{"slug": "auth", "name": "Auth"}]

    def test_explicit_empty_array_still_clears(self, cfab_dir: Path) -> None:
        index_file = self._seed_index(cfab_dir)
        data = self._update(cfab_dir, ["--files-json", "[]", "--components-json", "[]"])
        assert data["ok"] is True
        after = read_json(index_file)
        assert after["files"] == []
        assert after["components"] == []

    def test_one_sided_update_preserves_the_other(self, cfab_dir: Path) -> None:
        index_file = self._seed_index(cfab_dir)
        data = self._update(cfab_dir, ["--files-json", '["code-map/src/index.md"]'])
        assert data["ok"] is True
        after = read_json(index_file)
        assert after["files"] == ["code-map/src/index.md"]
        assert after["components"] == [{"name": "backend"}]

    def test_invalid_json_still_rejected(self, cfab_dir: Path) -> None:
        self._seed_index(cfab_dir)
        data = self._update(cfab_dir, ["--files-json", "not json"])
        assert data["ok"] is False
        assert data["error"]["code"] == "PRECONDITION_ERROR"


class TestSystemSyncFilesPreserveIfAbsent:
    def _seed_system(self, cfab_dir: Path) -> Path:
        seed_projects(cfab_dir, ["proj-a"])
        invoke(
            cfab_dir,
            ["system", "add", "proj-a", "auth", "--name", "Auth", "--body-file", "-"],
            input="# Auth\n\nDoc.\n",
        )
        return cfab_dir / "knowledge" / "projects" / "proj-a" / "index.json"

    def _entry(self, index_file: Path) -> dict:
        return next(s for s in read_json(index_file)["systems"] if s["slug"] == "auth")

    def test_omitted_files_json_injects_no_phantom_key(self, cfab_dir: Path) -> None:
        """The parity-test phantom key: a plain sync must not add "files": []."""
        index_file = self._seed_system(cfab_dir)
        data = invoke(
            cfab_dir,
            ["system", "sync", "proj-a", "auth", "--description", "revised", "--body-file", "-"],
            input="# Auth\n\nRevised.\n",
        )
        assert data["ok"] is True
        entry = self._entry(index_file)
        assert "files" not in entry
        assert entry["description"] == "revised"

    def test_omitted_files_json_preserves_existing_list(self, cfab_dir: Path) -> None:
        index_file = self._seed_system(cfab_dir)
        invoke(
            cfab_dir,
            ["system", "sync", "proj-a", "auth", "--files-json", '["systems/auth.md"]', "--body-file", "-"],
            input="# Auth\n\nWith files.\n",
        )
        data = invoke(
            cfab_dir,
            ["system", "sync", "proj-a", "auth", "--indexed", "abc123", "--body-file", "-"],
            input="# Auth\n\nRe-synced.\n",
        )
        assert data["ok"] is True
        entry = self._entry(index_file)
        assert entry["files"] == ["systems/auth.md"]
        assert entry["indexed"] == "abc123"

    def test_explicit_empty_files_json_clears(self, cfab_dir: Path) -> None:
        index_file = self._seed_system(cfab_dir)
        invoke(
            cfab_dir,
            ["system", "sync", "proj-a", "auth", "--files-json", '["systems/auth.md"]', "--body-file", "-"],
            input="# Auth\n",
        )
        data = invoke(
            cfab_dir,
            ["system", "sync", "proj-a", "auth", "--files-json", "[]", "--body-file", "-"],
            input="# Auth\n",
        )
        assert data["ok"] is True
        assert self._entry(index_file)["files"] == []
