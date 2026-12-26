"""Requirement 2 (read-views): list-tier tests.

Tests for:
- list epics — happy path, empty store, denormalized counters, read-only invariant
- list quests/features — epic scoping, not-found epic, empty epic
- list projects/systems/integrations/candidates — happy path, empty store
- Read-only invariant: no file is written by any list call
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from click.testing import CliRunner

from tests.conftest import make_epic, make_quest, make_feature, write_json


def _cli_with_dir(cfab_dir: Path):
    """Return a CliRunner and an imported cli object bound to cfab_dir."""
    from cfab_cli.cli import cli
    return cli, CliRunner()


def invoke(cfab_dir: Path, args: list[str], auto_migrate: bool = True) -> dict:
    """Invoke the CLI and return the parsed JSON envelope."""
    from cfab_cli.cli import cli
    runner = CliRunner()
    result = runner.invoke(cli, args, obj={"cfab_dir": cfab_dir, "auto_migrate": auto_migrate})
    assert result.exit_code in (0, 1), (
        f"Unexpected exit code {result.exit_code}: {result.output}"
    )
    return json.loads(result.output)


def store_fingerprint(root: Path) -> dict[str, float]:
    """Return a {path: mtime} dict for all files under root."""
    return {
        str(p): p.stat().st_mtime
        for p in root.rglob("*")
        if p.is_file()
    }


class TestListEpics:
    """list epics — happy path and edge cases."""

    def test_empty_store_returns_empty_list(self, cfab_dir: Path) -> None:
        # No epics.json → empty list, not an error
        data = invoke(cfab_dir, ["list", "epics"])
        assert data["ok"] is True
        assert data["data"] == []

    def test_list_epics_with_epics(self, cfab_dir: Path) -> None:
        make_epic(cfab_dir, "alpha")
        make_epic(cfab_dir, "beta")
        data = invoke(cfab_dir, ["list", "epics"])
        assert data["ok"] is True
        slugs = [e["slug"] for e in data["data"]]
        assert "alpha" in slugs
        assert "beta" in slugs

    def test_denormalized_counters_present(self, cfab_dir: Path) -> None:
        make_epic(
            cfab_dir,
            "alpha",
            quests=[{"slug": "q1", "name": "Q1", "status": "complete"}],
            features=[{"slug": "f1", "name": "F1", "status": "complete"}],
        )
        data = invoke(cfab_dir, ["list", "epics"])
        epic = next(e for e in data["data"] if e["slug"] == "alpha")
        assert "quest_count" in epic
        assert "quest_complete" in epic
        assert "feature_count" in epic
        assert epic["quest_count"] == 1
        assert epic["quest_complete"] == 1

    def test_read_only_invariant(self, cfab_dir: Path) -> None:
        make_epic(cfab_dir, "alpha")
        before = store_fingerprint(cfab_dir)
        invoke(cfab_dir, ["list", "epics"])
        after = store_fingerprint(cfab_dir)
        assert before == after, "list epics must not modify the store"


class TestListQuestsFeatures:
    """list quests / list features — epic scoping."""

    def test_list_quests_scoped_to_epic(self, cfab_dir: Path) -> None:
        make_epic(
            cfab_dir,
            "ep1",
            quests=[{"slug": "q1", "name": "Q1", "status": "pending"}],
        )
        make_epic(
            cfab_dir,
            "ep2",
            quests=[{"slug": "q2", "name": "Q2", "status": "pending"}],
        )
        data = invoke(cfab_dir, ["list", "quests", "--epic", "ep1"])
        assert data["ok"] is True
        slugs = [q["slug"] for q in data["data"]]
        assert "q1" in slugs
        assert "q2" not in slugs

    def test_list_quests_nonexistent_epic_structured_error(
        self, cfab_dir: Path
    ) -> None:
        from cfab_cli.cli import cli
        runner = CliRunner()
        result = runner.invoke(
            cli, ["list", "quests", "--epic", "no-such-epic"],
            obj={"cfab_dir": cfab_dir},
        )
        data = json.loads(result.output)
        assert data["ok"] is False
        assert "error" in data

    def test_list_features_scoped_to_epic(self, cfab_dir: Path) -> None:
        make_epic(
            cfab_dir,
            "ep1",
            features=[{"slug": "f1", "name": "F1", "status": "draft"}],
        )
        make_epic(
            cfab_dir,
            "ep2",
            features=[{"slug": "f2", "name": "F2", "status": "draft"}],
        )
        data = invoke(cfab_dir, ["list", "features", "--epic", "ep1"])
        assert data["ok"] is True
        slugs = [f["slug"] for f in data["data"]]
        assert "f1" in slugs
        assert "f2" not in slugs

    def test_list_features_empty_epic(self, cfab_dir: Path) -> None:
        make_epic(cfab_dir, "ep1")
        data = invoke(cfab_dir, ["list", "features", "--epic", "ep1"])
        assert data["ok"] is True
        assert data["data"] == []

    def test_list_quests_read_only_invariant(self, cfab_dir: Path) -> None:
        make_epic(
            cfab_dir,
            "ep1",
            quests=[{"slug": "q1", "name": "Q1", "status": "pending"}],
        )
        before = store_fingerprint(cfab_dir)
        invoke(cfab_dir, ["list", "quests", "--epic", "ep1"])
        after = store_fingerprint(cfab_dir)
        assert before == after, "list quests must not modify the store"


class TestListKnowledge:
    """list projects/systems/integrations/candidates."""

    def _make_projects_json(self, cfab_dir: Path) -> None:
        knowledge_dir = cfab_dir / "knowledge"
        knowledge_dir.mkdir(parents=True, exist_ok=True)
        write_json(knowledge_dir / "projects.json", {
            "projects": [
                {
                    "id": "proj-alpha",
                    "display_name": "Alpha Project",
                    "path": "/tmp/alpha",
                    "branch": "main",
                    "status": "indexed",
                    "git_commit": "abc123",
                    "indexed_at": "2025-01-01T00:00:00Z",
                }
            ]
        })

    def test_list_projects_empty(self, cfab_dir: Path) -> None:
        data = invoke(cfab_dir, ["list", "projects"])
        assert data["ok"] is True
        assert data["data"] == []

    def test_list_projects_with_data(self, cfab_dir: Path) -> None:
        self._make_projects_json(cfab_dir)
        data = invoke(cfab_dir, ["list", "projects"])
        assert data["ok"] is True
        assert len(data["data"]) == 1
        assert data["data"][0]["id"] == "proj-alpha"

    def test_list_systems_empty(self, cfab_dir: Path) -> None:
        data = invoke(cfab_dir, ["list", "systems"])
        assert data["ok"] is True
        assert data["data"] == []

    def test_list_systems_project_scoped(self, cfab_dir: Path) -> None:
        knowledge_dir = cfab_dir / "knowledge"
        systems_dir = knowledge_dir / "projects" / "proj-alpha" / "systems"
        systems_dir.mkdir(parents=True, exist_ok=True)
        (systems_dir / "auth.md").write_text(
            "# Auth System\nHandles authentication.", encoding="utf-8"
        )
        data = invoke(cfab_dir, ["list", "systems", "--project", "proj-alpha"])
        assert data["ok"] is True
        assert len(data["data"]) == 1
        assert data["data"][0]["slug"] == "auth"

    def test_list_integrations_empty(self, cfab_dir: Path) -> None:
        data = invoke(cfab_dir, ["list", "integrations"])
        assert data["ok"] is True
        assert data["data"] == []

    def test_list_integrations_with_data(self, cfab_dir: Path) -> None:
        knowledge_dir = cfab_dir / "knowledge"
        integrations_dir = knowledge_dir / "integrations"
        integrations_dir.mkdir(parents=True, exist_ok=True)
        write_json(integrations_dir / "index.json", {
            "integrations": [
                {
                    "id": "slack-notify",
                    "name": "Slack Notify",
                    "type": "webhook",
                    "status": "active",
                    "description": "Slack notifications",
                    "projects": ["proj-alpha"],
                    "documented_at": "2025-01-01T00:00:00Z",
                }
            ]
        })
        data = invoke(cfab_dir, ["list", "integrations"])
        assert data["ok"] is True
        assert len(data["data"]) == 1
        assert data["data"][0]["id"] == "slack-notify"

    def test_list_candidates_absent_json(self, cfab_dir: Path) -> None:
        """list candidates returns [] when CANDIDATES.json is absent (not an error)."""
        data = invoke(cfab_dir, ["list", "candidates", "--project", "proj-alpha"])
        assert data["ok"] is True
        assert data["data"] == []

    def test_list_candidates_with_data(self, cfab_dir: Path) -> None:
        knowledge_dir = cfab_dir / "knowledge"
        systems_dir = knowledge_dir / "projects" / "proj-alpha" / "systems"
        systems_dir.mkdir(parents=True, exist_ok=True)
        write_json(systems_dir / "CANDIDATES.json", {
            "candidates": [
                {"slug": "payment", "name": "Payment System", "status": "candidate"}
            ]
        })
        data = invoke(cfab_dir, ["list", "candidates", "--project", "proj-alpha"])
        assert data["ok"] is True
        assert len(data["data"]) == 1
        assert data["data"][0]["slug"] == "payment"

    def test_list_projects_read_only_invariant(self, cfab_dir: Path) -> None:
        self._make_projects_json(cfab_dir)
        before = store_fingerprint(cfab_dir)
        invoke(cfab_dir, ["list", "projects"], auto_migrate=False)
        after = store_fingerprint(cfab_dir)
        assert before == after, "list projects must not modify the store"

    def test_list_does_not_return_full_body(self, cfab_dir: Path) -> None:
        """List views return summary fields only, not full artifact bodies."""
        make_epic(
            cfab_dir,
            "ep1",
            quests=[{"slug": "q1", "name": "Q1", "status": "pending"}],
        )
        data = invoke(cfab_dir, ["list", "epics"])
        epic = data["data"][0]
        # Should NOT contain full description body
        assert "description" not in epic
        assert "frd_content" not in epic
