"""Requirement 4 (read-views): project path resolution tests.

Tests for:
- project path <id> → {project_id, path, branch, exists}
- exists:true for a present path
- exists:false for an absent path
- branch defaults to registry value
- returned path points outside ~/.cfab/ (out-of-gate assertion)
- not-found → structured error with available_projects
- read-only invariant
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from click.testing import CliRunner

from tests.conftest import write_json


def invoke_raw(cfab_dir: Path, args: list[str], auto_migrate: bool = True):
    from cfab_cli.cli import cli
    runner = CliRunner()
    return runner.invoke(cli, args, obj={"cfab_dir": cfab_dir, "auto_migrate": auto_migrate})


def invoke(cfab_dir: Path, args: list[str], auto_migrate: bool = True) -> dict:
    result = invoke_raw(cfab_dir, args, auto_migrate=auto_migrate)
    assert result.exit_code in (0, 1), f"exit {result.exit_code}: {result.output}"
    return json.loads(result.output)


def store_fingerprint(root: Path) -> dict[str, float]:
    return {str(p): p.stat().st_mtime for p in root.rglob("*") if p.is_file()}


def _make_projects(cfab_dir: Path, tmp_path: Path) -> Path:
    """Create a projects.json with one project pointing to a real temp dir."""
    repo_path = tmp_path / "my-repo"
    repo_path.mkdir()
    knowledge_dir = cfab_dir / "knowledge"
    knowledge_dir.mkdir(parents=True, exist_ok=True)
    write_json(knowledge_dir / "projects.json", {
        "projects": [
            {
                "id": "my-project",
                "display_name": "My Project",
                "path": str(repo_path),
                "branch": "main",
                "status": "indexed",
                "git_commit": "abc123",
                "indexed_at": "2025-01-01T00:00:00Z",
            }
        ]
    })
    return repo_path


class TestProjectPath:
    def test_happy_path(self, cfab_dir: Path, tmp_path: Path) -> None:
        repo_path = _make_projects(cfab_dir, tmp_path)
        data = invoke(cfab_dir, ["project", "path", "my-project"])
        assert data["ok"] is True
        result = data["data"]
        assert result["project_id"] == "my-project"
        assert result["path"] == str(repo_path)
        assert result["branch"] == "main"
        assert result["exists"] is True

    def test_exists_false_for_absent_path(self, cfab_dir: Path) -> None:
        knowledge_dir = cfab_dir / "knowledge"
        knowledge_dir.mkdir(parents=True, exist_ok=True)
        write_json(knowledge_dir / "projects.json", {
            "projects": [
                {
                    "id": "phantom",
                    "display_name": "Phantom",
                    "path": "/tmp/this-does-not-exist-hopefully-12345",
                    "branch": "dev",
                    "status": "indexed",
                    "git_commit": "def456",
                }
            ]
        })
        data = invoke(cfab_dir, ["project", "path", "phantom"])
        assert data["ok"] is True
        assert data["data"]["exists"] is False

    def test_branch_default(self, cfab_dir: Path, tmp_path: Path) -> None:
        repo_path = _make_projects(cfab_dir, tmp_path)
        data = invoke(cfab_dir, ["project", "path", "my-project"])
        # main is the default in our fixture
        assert data["data"]["branch"] == "main"

    def test_returned_path_outside_cfab(self, cfab_dir: Path, tmp_path: Path) -> None:
        """The returned path points outside ~/.cfab/ — it is a map not bytes."""
        repo_path = _make_projects(cfab_dir, tmp_path)
        data = invoke(cfab_dir, ["project", "path", "my-project"])
        returned_path = Path(data["data"]["path"])
        # The path should not be under cfab_dir
        assert not str(returned_path).startswith(str(cfab_dir))

    def test_not_found_structured_error(self, cfab_dir: Path, tmp_path: Path) -> None:
        _make_projects(cfab_dir, tmp_path)
        result = invoke_raw(cfab_dir, ["project", "path", "no-such-project"])
        data = json.loads(result.output)
        assert data["ok"] is False
        assert "available_projects" in data["error"]["details"]

    def test_not_found_empty_registry(self, cfab_dir: Path) -> None:
        knowledge_dir = cfab_dir / "knowledge"
        knowledge_dir.mkdir(parents=True, exist_ok=True)
        # No projects.json
        result = invoke_raw(cfab_dir, ["project", "path", "anything"])
        data = json.loads(result.output)
        assert data["ok"] is False

    def test_read_only_invariant(self, cfab_dir: Path, tmp_path: Path) -> None:
        _make_projects(cfab_dir, tmp_path)
        before = store_fingerprint(cfab_dir)
        invoke(cfab_dir, ["project", "path", "my-project"], auto_migrate=False)
        after = store_fingerprint(cfab_dir)
        assert before == after, "project path must not modify the store"
