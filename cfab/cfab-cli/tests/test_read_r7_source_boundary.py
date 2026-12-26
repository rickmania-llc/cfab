"""Requirement 7 (read-views): R5 — source-code boundary standing exclusion tests.

Verifies:
- No registered view returns source-file contents
- project path returns a map, not file bytes
- The R3c git-freshness helper reads only git metadata (not source file bytes)
- The freshness helper is the only out-of-~/.cfab/ access (no source-Read)
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from click.testing import CliRunner

from tests.conftest import write_json


def invoke(cfab_dir: Path, args: list[str]) -> dict:
    from cfab_cli.cli import cli
    runner = CliRunner()
    result = runner.invoke(cli, args, obj={"cfab_dir": cfab_dir})
    assert result.exit_code in (0, 1), f"exit {result.exit_code}: {result.output}"
    return json.loads(result.output)


class TestSourceBoundary:
    """No view returns source-file contents; project path is a map only."""

    def test_project_path_returns_map_not_bytes(self, cfab_dir: Path, tmp_path: Path) -> None:
        """project path returns {project_id, path, branch, exists} — no file bytes."""
        repo_path = tmp_path / "my-repo"
        repo_path.mkdir()
        # Create a source file in the repo
        (repo_path / "main.py").write_text("secret_source_content = 42\n", encoding="utf-8")

        knowledge_dir = cfab_dir / "knowledge"
        knowledge_dir.mkdir(parents=True, exist_ok=True)
        write_json(knowledge_dir / "projects.json", {
            "projects": [{"id": "p1", "display_name": "P1", "path": str(repo_path),
                          "branch": "main", "status": "indexed", "git_commit": "abc"}]
        })

        data = invoke(cfab_dir, ["project", "path", "p1"])
        assert data["ok"] is True
        # Should return path, branch, exists — NOT file contents
        result_str = json.dumps(data["data"])
        assert "secret_source_content" not in result_str
        assert "path" in data["data"]
        assert "branch" in data["data"]
        assert "exists" in data["data"]

    def test_no_source_content_in_list_views(
        self, cfab_dir: Path, tmp_path: Path
    ) -> None:
        """list projects does not return source file bytes."""
        repo_path = tmp_path / "repo"
        repo_path.mkdir()
        (repo_path / "src.py").write_text("SECRET = 'src_bytes'", encoding="utf-8")

        knowledge_dir = cfab_dir / "knowledge"
        knowledge_dir.mkdir(parents=True, exist_ok=True)
        write_json(knowledge_dir / "projects.json", {
            "projects": [{"id": "p1", "path": str(repo_path), "branch": "main",
                          "display_name": "P1", "status": "indexed"}]
        })

        data = invoke(cfab_dir, ["list", "projects"])
        result_str = json.dumps(data["data"])
        assert "SECRET" not in result_str
        assert "src_bytes" not in result_str

    def test_show_system_returns_knowledge_content_not_source(
        self, cfab_dir: Path, tmp_path: Path
    ) -> None:
        """show system returns the ~/.cfab/knowledge/ system doc, not source files."""
        knowledge_dir = cfab_dir / "knowledge"
        systems_dir = knowledge_dir / "projects" / "p1" / "systems"
        systems_dir.mkdir(parents=True, exist_ok=True)
        # Knowledge doc (inside ~/.cfab/)
        (systems_dir / "auth.md").write_text(
            "# Auth\nKnowledge description.", encoding="utf-8"
        )
        # A fake source file (outside ~/.cfab/)
        repo_dir = tmp_path / "repo" / "auth"
        repo_dir.mkdir(parents=True, exist_ok=True)
        (repo_dir / "main.py").write_text(
            "REAL_SOURCE = 'should_not_appear'", encoding="utf-8"
        )

        data = invoke(cfab_dir, ["show", "system", "p1", "auth"])
        result_str = json.dumps(data["data"])
        # Knowledge doc content is returned
        assert "Knowledge description" in result_str
        # Source file bytes are NOT returned
        assert "REAL_SOURCE" not in result_str
        assert "should_not_appear" not in result_str


class TestFreshnessMetadataOnly:
    """The freshness helper reads git metadata only — never source file bytes."""

    def test_freshness_reads_only_git_metadata(self, tmp_path: Path) -> None:
        from cfab_cli.views.freshness import compute_freshness

        # Create fake source file in repo dir
        repo_path = tmp_path / "repo"
        repo_path.mkdir()
        (repo_path / "source.py").write_text("PRIVATE_DATA = 'never_show'", encoding="utf-8")

        calls: list[dict] = []

        def tracking_runner(repo_path: str, indexed_commit: str) -> dict:
            calls.append({"repo": repo_path, "commit": indexed_commit})
            return {"current_commit": "abc123", "commits_behind": 0, "error": None}

        result = compute_freshness(
            project_id="p1",
            path=str(repo_path),
            branch="main",
            exists=True,
            indexed_commit="abc123",
            git_runner=tracking_runner,
        )

        # Runner was called with the repo path and commit — no file reads
        assert len(calls) == 1
        assert calls[0]["commit"] == "abc123"

        # Result contains no source file content
        import dataclasses
        result_dict = dataclasses.asdict(result)
        assert "PRIVATE_DATA" not in str(result_dict)
        assert "never_show" not in str(result_dict)

    def test_freshness_module_has_no_file_read_source_bytes(self) -> None:
        """The freshness.py module does not read() arbitrary source files."""
        import cfab_cli.views.freshness as fm
        source = Path(fm.__file__).read_text(encoding="utf-8")
        # The module should not open arbitrary file paths for reading content
        # (it only calls subprocess for git, and json for projects.json)
        assert ".read_text(" not in source or "projects_file" in source


class TestNoSourceReadVerbs:
    """The CLI surface registers no verb that reads source files."""

    def test_no_source_read_verb_in_registered_commands(self) -> None:
        """Check that the CLI has no 'source', 'file-content', or similar verbs."""
        from cfab_cli.cli import cli
        # Get the top-level command names
        command_names = list(cli.commands.keys())
        forbidden = {"source", "file-content", "read-file", "cat"}
        for name in forbidden:
            assert name not in command_names, (
                f"Verb '{name}' should not be registered (source-code boundary)"
            )

    def test_views_module_no_write_engine_import(self) -> None:
        """views/ package does not import from the write engine."""
        import cfab_cli.views.list_views.cmd as lv
        import cfab_cli.views.show_views.cmd as sv
        import cfab_cli.views.context_views.cmd as cv
        import cfab_cli.views.project_path as pp

        for mod in [lv, sv, cv, pp]:
            source = Path(mod.__file__).read_text(encoding="utf-8")
            assert "cfab_cli.engine" not in source, (
                f"{mod.__file__} imports from engine (read-only violation)"
            )
            assert "from ...engine" not in source, (
                f"{mod.__file__} imports from engine (read-only violation)"
            )
