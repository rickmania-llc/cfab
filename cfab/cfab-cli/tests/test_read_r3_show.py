"""Requirement 3 (read-views): show-tier tests.

Tests for:
- show quest/feature/grail/rd/plan/system/integration/code-map/index-status
- Curated projection (not verbatim raw bytes)
- exists:false for absent grail
- Not-found with available_*/sample_paths helpers
- Read-only invariant
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from click.testing import CliRunner

from tests.conftest import make_epic, make_quest, make_feature, write_json


def invoke(cfab_dir: Path, args: list[str]) -> dict:
    from cfab_cli.cli import cli
    runner = CliRunner()
    result = runner.invoke(cli, args, obj={"cfab_dir": cfab_dir})
    assert result.exit_code in (0, 1), (
        f"exit {result.exit_code}: {result.output}"
    )
    return json.loads(result.output)


def store_fingerprint(root: Path) -> dict[str, float]:
    return {str(p): p.stat().st_mtime for p in root.rglob("*") if p.is_file()}


class TestShowQuest:
    def test_happy_path(self, cfab_dir: Path) -> None:
        make_epic(cfab_dir, "ep1")
        make_quest(
            cfab_dir, "ep1", "q1",
            shard_map=[{"slug": "s1", "question": "What?", "status": "complete"}],
            referenced_by_features=["feat-a"],
        )
        data = invoke(cfab_dir, ["show", "quest", "ep1", "q1"])
        assert data["ok"] is True
        assert data["data"]["slug"] == "q1"
        assert "shard_map" in data["data"]
        assert "referenced_by_features" in data["data"]

    def test_not_found_structured_error(self, cfab_dir: Path) -> None:
        make_epic(cfab_dir, "ep1")
        make_quest(cfab_dir, "ep1", "q1")
        from cfab_cli.cli import cli
        result = CliRunner().invoke(
            cli, ["show", "quest", "ep1", "nonexistent"],
            obj={"cfab_dir": cfab_dir},
        )
        data = json.loads(result.output)
        assert data["ok"] is False
        assert "available_quests" in data["error"]["details"]

    def test_read_only_invariant(self, cfab_dir: Path) -> None:
        make_epic(cfab_dir, "ep1")
        make_quest(cfab_dir, "ep1", "q1")
        before = store_fingerprint(cfab_dir)
        invoke(cfab_dir, ["show", "quest", "ep1", "q1"])
        after = store_fingerprint(cfab_dir)
        assert before == after


class TestShowFeature:
    def test_happy_path(self, cfab_dir: Path) -> None:
        make_epic(cfab_dir, "ep1")
        make_feature(
            cfab_dir, "ep1", "feat1",
            quest_refs=[{"slug": "q1", "status": "complete", "provides": "Research"}],
            rds=[{"slug": "1-rd", "name": "RD 1", "status": "complete", "path": "rds/1-rd.md"}],
        )
        data = invoke(cfab_dir, ["show", "feature", "ep1", "feat1"])
        assert data["ok"] is True
        assert data["data"]["slug"] == "feat1"
        assert "quest_refs" in data["data"]
        assert "rds" in data["data"]
        assert "plans" in data["data"]

    def test_not_found_structured_error(self, cfab_dir: Path) -> None:
        make_epic(cfab_dir, "ep1")
        make_feature(cfab_dir, "ep1", "feat1")
        from cfab_cli.cli import cli
        result = CliRunner().invoke(
            cli, ["show", "feature", "ep1", "no-such-feat"],
            obj={"cfab_dir": cfab_dir},
        )
        data = json.loads(result.output)
        assert data["ok"] is False
        assert "available_features" in data["error"]["details"]

    def test_curated_not_verbatim(self, cfab_dir: Path) -> None:
        """show feature returns a structured object, not raw file bytes."""
        make_epic(cfab_dir, "ep1")
        make_feature(cfab_dir, "ep1", "feat1")
        data = invoke(cfab_dir, ["show", "feature", "ep1", "feat1"])
        # Result is a structured dict with typed fields
        assert isinstance(data["data"]["slug"], str)
        assert isinstance(data["data"]["quest_refs"], list)


class TestShowGrail:
    def test_absent_grail_returns_exists_false(self, cfab_dir: Path) -> None:
        """show grail on a quest with no grail → exists:false (not an error)."""
        make_epic(cfab_dir, "ep1")
        make_quest(cfab_dir, "ep1", "q1")
        data = invoke(cfab_dir, ["show", "grail", "ep1", "q1"])
        assert data["ok"] is True
        assert data["data"]["exists"] is False

    def test_grail_present(self, cfab_dir: Path) -> None:
        make_epic(cfab_dir, "ep1")
        make_quest(cfab_dir, "ep1", "q1")
        grail_path = cfab_dir / "planning" / "epics" / "ep1" / "quests" / "q1" / "grail.md"
        grail_path.write_text("# Grail\nSynthesis here.", encoding="utf-8")
        data = invoke(cfab_dir, ["show", "grail", "ep1", "q1"])
        assert data["ok"] is True
        assert data["data"]["exists"] is True
        assert "Synthesis here" in data["data"]["content"]

    def test_read_only_invariant(self, cfab_dir: Path) -> None:
        make_epic(cfab_dir, "ep1")
        make_quest(cfab_dir, "ep1", "q1")
        before = store_fingerprint(cfab_dir)
        invoke(cfab_dir, ["show", "grail", "ep1", "q1"])
        after = store_fingerprint(cfab_dir)
        assert before == after


class TestShowRdPlan:
    def test_show_rd_absent_returns_exists_false(self, cfab_dir: Path) -> None:
        make_epic(cfab_dir, "ep1")
        make_feature(cfab_dir, "ep1", "feat1")
        data = invoke(cfab_dir, ["show", "rd", "ep1", "feat1", "1-rd"])
        assert data["ok"] is True
        assert data["data"]["exists"] is False

    def test_show_rd_present(self, cfab_dir: Path) -> None:
        make_epic(cfab_dir, "ep1")
        make_feature(cfab_dir, "ep1", "feat1")
        rd_path = (
            cfab_dir / "planning" / "epics" / "ep1"
            / "features" / "feat1" / "rds" / "1-rd.md"
        )
        rd_path.parent.mkdir(parents=True, exist_ok=True)
        rd_path.write_text("# RD 1\nRequirements here.", encoding="utf-8")
        data = invoke(cfab_dir, ["show", "rd", "ep1", "feat1", "1-rd"])
        assert data["ok"] is True
        assert data["data"]["exists"] is True
        assert "Requirements here" in data["data"]["content"]


class TestShowSystemIntegration:
    def _setup_knowledge(self, cfab_dir: Path) -> None:
        knowledge_dir = cfab_dir / "knowledge"
        systems_dir = knowledge_dir / "projects" / "proj1" / "systems"
        systems_dir.mkdir(parents=True, exist_ok=True)
        (systems_dir / "auth.md").write_text(
            "# Auth System\nHandles authentication.\n", encoding="utf-8"
        )
        integrations_dir = knowledge_dir / "integrations"
        integrations_dir.mkdir(parents=True, exist_ok=True)
        write_json(integrations_dir / "index.json", {
            "integrations": [{"id": "slack", "name": "Slack", "type": "webhook",
                               "status": "active", "description": "Slack", "projects": []}]
        })
        (integrations_dir / "slack.md").write_text("# Slack\nWebhook.", encoding="utf-8")

    def test_show_system_happy(self, cfab_dir: Path) -> None:
        self._setup_knowledge(cfab_dir)
        data = invoke(cfab_dir, ["show", "system", "proj1", "auth"])
        assert data["ok"] is True
        assert data["data"]["slug"] == "auth"
        assert "content" in data["data"]

    def test_show_system_not_found(self, cfab_dir: Path) -> None:
        self._setup_knowledge(cfab_dir)
        from cfab_cli.cli import cli
        result = CliRunner().invoke(
            cli, ["show", "system", "proj1", "no-such"],
            obj={"cfab_dir": cfab_dir},
        )
        data = json.loads(result.output)
        assert data["ok"] is False
        assert "available_systems" in data["error"]["details"]

    def test_show_integration_happy(self, cfab_dir: Path) -> None:
        self._setup_knowledge(cfab_dir)
        data = invoke(cfab_dir, ["show", "integration", "slack"])
        assert data["ok"] is True
        assert data["data"]["id"] == "slack"

    def test_show_integration_not_found(self, cfab_dir: Path) -> None:
        self._setup_knowledge(cfab_dir)
        from cfab_cli.cli import cli
        result = CliRunner().invoke(
            cli, ["show", "integration", "no-such"],
            obj={"cfab_dir": cfab_dir},
        )
        data = json.loads(result.output)
        assert data["ok"] is False
        assert "available_integrations" in data["error"]["details"]

    def test_show_read_only_invariant(self, cfab_dir: Path) -> None:
        self._setup_knowledge(cfab_dir)
        before = store_fingerprint(cfab_dir)
        invoke(cfab_dir, ["show", "system", "proj1", "auth"])
        after = store_fingerprint(cfab_dir)
        assert before == after


class TestShowCodeMap:
    def test_happy_path_with_children(self, cfab_dir: Path) -> None:
        knowledge_dir = cfab_dir / "knowledge"
        code_map_dir = knowledge_dir / "projects" / "proj1" / "code-map"
        sub_dir = code_map_dir / "src"
        sub_dir.mkdir(parents=True, exist_ok=True)
        (code_map_dir / "index.md").write_text("# Root\nRoot map.", encoding="utf-8")
        (sub_dir / "index.md").write_text("# src\nSource dir.", encoding="utf-8")

        data = invoke(cfab_dir, ["show", "code-map", "proj1", ""])
        assert data["ok"] is True
        assert "children" in data["data"]
        assert "src" in data["data"]["children"]

    def test_not_found_with_sample_paths(self, cfab_dir: Path) -> None:
        knowledge_dir = cfab_dir / "knowledge"
        code_map_dir = knowledge_dir / "projects" / "proj1" / "code-map"
        code_map_dir.mkdir(parents=True, exist_ok=True)
        (code_map_dir / "index.md").write_text("# Root", encoding="utf-8")

        from cfab_cli.cli import cli
        result = CliRunner().invoke(
            cli, ["show", "code-map", "proj1", "nonexistent/path"],
            obj={"cfab_dir": cfab_dir},
        )
        data = json.loads(result.output)
        assert data["ok"] is False
        assert "sample_paths" in data["error"]["details"]


class TestShowIndexStatus:
    def test_happy_path(self, cfab_dir: Path) -> None:
        knowledge_dir = cfab_dir / "knowledge"
        project_dir = knowledge_dir / "projects" / "proj1"
        project_dir.mkdir(parents=True, exist_ok=True)
        write_json(project_dir / "index.json", {
            "id": "proj1", "name": "Project 1", "description": "A project",
            "path": "/tmp/proj1", "branch": "main",
            "systems": [], "components": [], "files": [],
        })
        write_json(knowledge_dir / "projects.json", {
            "projects": [
                {"id": "proj1", "display_name": "Project 1", "path": "/tmp/proj1",
                 "branch": "main", "status": "indexed",
                 "git_commit": "abc123", "indexed_at": "2025-01-01T00:00:00Z"}
            ]
        })

        data = invoke(cfab_dir, ["show", "index-status", "proj1"])
        assert data["ok"] is True
        assert data["data"]["project_id"] == "proj1"
        assert "status" in data["data"]
        assert "indexed_at" in data["data"]
        assert "partition_summary" in data["data"]
