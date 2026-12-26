"""Requirement 4a (RD refine): knowledge-project archive (`archive-project`/
`unarchive-project`), per the RD's Unit Test Plan §Requirement 4a.
"""

from __future__ import annotations

import json
from pathlib import Path

from tests.conftest import write_json


def invoke(cfab_dir: Path, args: list[str], auto_migrate: bool = True) -> dict:
    from cfab_cli.cli import cli
    from click.testing import CliRunner

    runner = CliRunner()
    result = runner.invoke(
        cli, args, catch_exceptions=False,
        obj={"human": False, "cfab_dir": cfab_dir, "auto_migrate": auto_migrate},
    )
    return json.loads(result.output)


def _seed_project(cfab_dir: Path, project_id: str = "atlas-portal", **overrides) -> Path:
    projects_file = cfab_dir / "knowledge" / "projects.json"
    entry = {
        "id": project_id,
        "display_name": "Atlas Portal",
        "path": "/tmp/atlas-portal",
        "branch": "main",
        "indexed_at": "2025-01-01T00:00:00Z",
        "status": "complete",
        "git_commit": "abc123",
    }
    entry.update(overrides)
    write_json(projects_file, {"projects": [entry]})
    return projects_file


class TestArchiveProject:
    def test_happy_path_sets_archived_and_archived_at(self, cfab_dir: Path) -> None:
        projects_file = _seed_project(cfab_dir)
        data = invoke(cfab_dir, ["archive-project", "atlas-portal"])
        assert data["ok"] is True
        assert data["post_cascade"]["statuses"]["atlas-portal"] == "archived"

        registry = json.loads(projects_file.read_text())
        entry = registry["projects"][0]
        assert entry["archived"] is True
        assert entry["archived_at"] is not None

    def test_freshness_partition_byte_identical(self, cfab_dir: Path) -> None:
        """archive-project must NOT touch indexed_at/status/git_commit/branch."""
        projects_file = _seed_project(cfab_dir)
        before = json.loads(projects_file.read_text())["projects"][0]

        invoke(cfab_dir, ["archive-project", "atlas-portal"])

        after = json.loads(projects_file.read_text())["projects"][0]
        assert after["indexed_at"] == before["indexed_at"]
        assert after["status"] == before["status"] == "complete"
        assert after["git_commit"] == before["git_commit"]
        assert after["branch"] == before["branch"]

    def test_only_projects_json_is_written(self, cfab_dir: Path) -> None:
        """No second registry/file mutation — single-file atomic write."""
        _seed_project(cfab_dir)
        index_json = cfab_dir / "knowledge" / "projects" / "atlas-portal" / "index.json"
        index_json.parent.mkdir(parents=True, exist_ok=True)
        index_json.write_text('{"id": "atlas-portal"}', encoding="utf-8")
        before_mtime = index_json.stat().st_mtime_ns

        invoke(cfab_dir, ["archive-project", "atlas-portal"])

        assert index_json.stat().st_mtime_ns == before_mtime

    def test_already_archived_is_precondition_error(self, cfab_dir: Path) -> None:
        _seed_project(cfab_dir)
        invoke(cfab_dir, ["archive-project", "atlas-portal"])
        data = invoke(cfab_dir, ["archive-project", "atlas-portal"])
        assert data["ok"] is False
        assert data["error"]["code"] == "PRECONDITION_ERROR"

    def test_unknown_project_returns_available_projects(self, cfab_dir: Path) -> None:
        _seed_project(cfab_dir)
        data = invoke(cfab_dir, ["archive-project", "ghost-project"])
        assert data["ok"] is False
        assert data["error"]["details"]["available_projects"] == ["atlas-portal"]

    def test_no_projects_registry_at_all(self, cfab_dir: Path) -> None:
        data = invoke(cfab_dir, ["archive-project", "atlas-portal"])
        assert data["ok"] is False
        assert data["error"]["details"]["available_projects"] == []


class TestUnarchiveProject:
    def test_happy_path_clears_archived(self, cfab_dir: Path) -> None:
        projects_file = _seed_project(cfab_dir, archived=True, archived_at="2025-06-01T00:00:00Z")
        data = invoke(cfab_dir, ["unarchive-project", "atlas-portal"])
        assert data["ok"] is True

        entry = json.loads(projects_file.read_text())["projects"][0]
        assert entry["archived"] is False
        assert entry["archived_at"] is None

    def test_unarchiving_non_archived_project_is_precondition_error(self, cfab_dir: Path) -> None:
        _seed_project(cfab_dir)  # no archived key at all — a pre-refine store
        data = invoke(cfab_dir, ["unarchive-project", "atlas-portal"])
        assert data["ok"] is False
        assert data["error"]["code"] == "PRECONDITION_ERROR"

    def test_archive_unarchive_round_trip_restores_entry(self, cfab_dir: Path) -> None:
        projects_file = _seed_project(cfab_dir)
        before = json.loads(projects_file.read_text())["projects"][0]

        # The path migration rewrites `path`; this test isolates the archive verbs' partition.
        invoke(cfab_dir, ["archive-project", "atlas-portal"], auto_migrate=False)
        invoke(cfab_dir, ["unarchive-project", "atlas-portal"], auto_migrate=False)

        after = json.loads(projects_file.read_text())["projects"][0]
        # Only archived/archived_at/updated_at may differ; everything else
        # restored exactly.
        assert after["archived"] is False
        assert after["archived_at"] is None
        for key in ("id", "display_name", "path", "branch", "indexed_at", "status", "git_commit"):
            assert after[key] == before[key]


class TestKnowledgeReaderArchivedFlag:
    def test_list_projects_defaults_archived_false_when_missing(self, cfab_dir: Path) -> None:
        _seed_project(cfab_dir)  # no archived key
        from cfab_cli.views.knowledge_reader import KnowledgeReader

        kr = KnowledgeReader(knowledge_root=cfab_dir / "knowledge")
        rows = kr.list_projects()
        assert rows[0]["archived"] is False

    def test_list_projects_surfaces_archived_true(self, cfab_dir: Path) -> None:
        _seed_project(cfab_dir, archived=True, archived_at="2025-06-01T00:00:00Z")
        from cfab_cli.views.knowledge_reader import KnowledgeReader

        kr = KnowledgeReader(knowledge_root=cfab_dir / "knowledge")
        rows = kr.list_projects()
        assert rows[0]["archived"] is True

    def test_get_project_surfaces_archived(self, cfab_dir: Path) -> None:
        _seed_project(cfab_dir, archived=True)
        project_dir = cfab_dir / "knowledge" / "projects" / "atlas-portal"
        write_json(project_dir / "index.json", {"id": "atlas-portal", "name": "Atlas Portal"})

        from cfab_cli.views.knowledge_reader import KnowledgeReader

        kr = KnowledgeReader(knowledge_root=cfab_dir / "knowledge")
        project = kr.get_project("atlas-portal")
        assert project is not None
        assert project.archived is True
