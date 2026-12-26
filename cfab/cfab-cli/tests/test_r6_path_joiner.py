"""Requirement 6 (RD Req #6): C5 one-call path joiner (`project path --source`).

Per the RD's Unit Test Plan §Requirement 6.
"""

from __future__ import annotations

import json
from pathlib import Path

from click.testing import CliRunner

from tests.conftest import write_json


def invoke(cfab_dir: Path, args: list[str], auto_migrate: bool = True) -> dict:
    from cfab_cli.cli import cli

    runner = CliRunner()
    result = runner.invoke(
        cli, args, catch_exceptions=False,
        obj={"human": False, "cfab_dir": cfab_dir, "auto_migrate": auto_migrate},
    )
    return json.loads(result.output)


def store_fingerprint(root: Path) -> dict[str, float]:
    return {str(p): p.stat().st_mtime for p in root.rglob("*") if p.is_file()}


def _seed_project(cfab_dir: Path, tmp_path: Path) -> Path:
    repo_path = tmp_path / "atlas-repo"
    (repo_path / "src" / "api").mkdir(parents=True)
    write_json(cfab_dir / "knowledge" / "projects.json", {
        "projects": [
            {"id": "atlas-portal", "display_name": "Atlas Portal", "path": str(repo_path), "branch": "main"},
        ]
    })
    return repo_path


class TestPathJoiner:
    def test_source_returns_joined_absolute_path(self, cfab_dir: Path, tmp_path: Path) -> None:
        repo_path = _seed_project(cfab_dir, tmp_path)
        data = invoke(cfab_dir, ["project", "path", "atlas-portal", "--source", "src/api"])
        assert data["ok"] is True
        assert data["data"]["path"] == str(repo_path / "src" / "api")
        assert data["data"]["exists"] is True

    def test_leading_slash_normalization(self, cfab_dir: Path, tmp_path: Path) -> None:
        repo_path = _seed_project(cfab_dir, tmp_path)
        with_slash = invoke(cfab_dir, ["project", "path", "atlas-portal", "--source", "/src/api"])
        without_slash = invoke(cfab_dir, ["project", "path", "atlas-portal", "--source", "src/api"])
        assert with_slash["data"]["path"] == without_slash["data"]["path"]
        assert with_slash["data"]["source_path"] == "src/api"

    def test_exists_false_for_absent_source_dir(self, cfab_dir: Path, tmp_path: Path) -> None:
        _seed_project(cfab_dir, tmp_path)
        data = invoke(cfab_dir, ["project", "path", "atlas-portal", "--source", "does/not/exist"])
        assert data["data"]["exists"] is False

    def test_bare_path_unchanged_without_source(self, cfab_dir: Path, tmp_path: Path) -> None:
        repo_path = _seed_project(cfab_dir, tmp_path)
        data = invoke(cfab_dir, ["project", "path", "atlas-portal"])
        original_keys = {k: data["data"][k] for k in ("project_id", "path", "branch", "exists")}
        assert original_keys == {
            "project_id": "atlas-portal",
            "path": str(repo_path),
            "branch": "main",
            "exists": True,
        }
        # Portable paths only add the resolver's folder/source fields.
        assert set(data["data"]) == {"project_id", "path", "branch", "exists", "folder", "source"}
        assert data["data"]["folder"] == "atlas-repo"
        assert "source_path" not in data["data"]

    def test_unknown_project_with_source_still_structured_error(self, cfab_dir: Path, tmp_path: Path) -> None:
        _seed_project(cfab_dir, tmp_path)
        result_data = invoke(cfab_dir, ["project", "path", "ghost", "--source", "src/api"])
        assert result_data["ok"] is False
        assert "available_projects" in result_data["error"]["details"]

    def test_read_only_invariant_with_source(self, cfab_dir: Path, tmp_path: Path) -> None:
        _seed_project(cfab_dir, tmp_path)
        before = store_fingerprint(cfab_dir)
        invoke(cfab_dir, ["project", "path", "atlas-portal", "--source", "src/api"], auto_migrate=False)
        after = store_fingerprint(cfab_dir)
        assert before == after
