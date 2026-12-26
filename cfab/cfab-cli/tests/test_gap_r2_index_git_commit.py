"""Tests for R2 (G9): index update-codemap must advance git_commit/branch.

Previously, update-codemap only wrote indexed_at/status to projects.json.
The --git-commit and --branch options now thread through to
update_project_freshness so the agent-computed SHA/branch is persisted.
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


def _seed_projects_json(cfab_dir: Path, project_id: str) -> None:
    """Write a minimal projects.json with one project entry."""
    from cfab_cli.engine.hooks import now_utc

    projects_file = cfab_dir / "knowledge" / "projects.json"
    projects_file.parent.mkdir(parents=True, exist_ok=True)
    now = now_utc()
    projects_data = {
        "projects": [
            {
                "id": project_id,
                "name": f"Project {project_id}",
                "git_commit": "AAAA1111deadbeef",
                "branch": "main",
                "indexed_at": now,
                "status": "stale",
                "updated_at": now,
            }
        ]
    }
    projects_file.write_text(json.dumps(projects_data, indent=2), encoding="utf-8")


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

class TestIndexUpdateCodemapGitR2:
    """R2: --git-commit and --branch must reach projects.json."""

    def test_git_commit_advanced_in_projects_json(self, cfab_dir: Path) -> None:
        """--git-commit must update projects.json git_commit field."""
        _seed_projects_json(cfab_dir, "my-proj")

        invoke(
            cfab_dir,
            [
                "index", "update-codemap",
                "my-proj", ".",
                "--files-json", "[]",
                "--components-json", "[]",
                "--git-commit", "deadbeef12345678",
            ],
            input="# Code Map\n",
        )

        projects_file = cfab_dir / "knowledge" / "projects.json"
        data = json.loads(projects_file.read_text())
        proj = next(p for p in data["projects"] if p["id"] == "my-proj")
        assert proj["git_commit"] == "deadbeef12345678", (
            f"Expected git_commit to be updated, got: {proj.get('git_commit')}"
        )

    def test_branch_advanced_in_projects_json(self, cfab_dir: Path) -> None:
        """--branch must update projects.json branch field."""
        _seed_projects_json(cfab_dir, "my-proj")

        invoke(
            cfab_dir,
            [
                "index", "update-codemap",
                "my-proj", ".",
                "--files-json", "[]",
                "--components-json", "[]",
                "--branch", "feature/my-branch",
            ],
            input="# Code Map\n",
        )

        projects_file = cfab_dir / "knowledge" / "projects.json"
        data = json.loads(projects_file.read_text())
        proj = next(p for p in data["projects"] if p["id"] == "my-proj")
        assert proj["branch"] == "feature/my-branch"

    def test_both_git_commit_and_branch(self, cfab_dir: Path) -> None:
        """Both --git-commit and --branch can be supplied together."""
        _seed_projects_json(cfab_dir, "my-proj")

        invoke(
            cfab_dir,
            [
                "index", "update-codemap",
                "my-proj", ".",
                "--files-json", "[]",
                "--components-json", "[]",
                "--git-commit", "cafe1234cafe5678",
                "--branch", "dev",
            ],
            input="# Code Map\n",
        )

        projects_file = cfab_dir / "knowledge" / "projects.json"
        data = json.loads(projects_file.read_text())
        proj = next(p for p in data["projects"] if p["id"] == "my-proj")
        assert proj["git_commit"] == "cafe1234cafe5678"
        assert proj["branch"] == "dev"

    def test_without_options_old_git_commit_preserved(self, cfab_dir: Path) -> None:
        """Omitting --git-commit must not overwrite the existing git_commit."""
        _seed_projects_json(cfab_dir, "my-proj")

        invoke(
            cfab_dir,
            [
                "index", "update-codemap",
                "my-proj", ".",
                "--files-json", "[]",
                "--components-json", "[]",
            ],
            input="# Code Map\n",
        )

        projects_file = cfab_dir / "knowledge" / "projects.json"
        data = json.loads(projects_file.read_text())
        proj = next(p for p in data["projects"] if p["id"] == "my-proj")
        # indexed_at/status must be updated
        assert proj["status"] == "complete"
        # git_commit must retain its seeded value (we did NOT pass --git-commit)
        assert proj["git_commit"] == "AAAA1111deadbeef"

    def test_indexed_at_always_updated(self, cfab_dir: Path) -> None:
        """indexed_at/status must still be updated even when git options are omitted."""
        _seed_projects_json(cfab_dir, "my-proj")

        invoke(
            cfab_dir,
            [
                "index", "update-codemap",
                "my-proj", ".",
                "--files-json", "[]",
                "--components-json", "[]",
            ],
            input="# Code Map\n",
        )

        projects_file = cfab_dir / "knowledge" / "projects.json"
        data = json.loads(projects_file.read_text())
        proj = next(p for p in data["projects"] if p["id"] == "my-proj")
        assert proj["status"] == "complete"
        assert "indexed_at" in proj
