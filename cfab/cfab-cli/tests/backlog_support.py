"""Shared helpers for project-backlog tests."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

from click.testing import CliRunner


def invoke(cfab_dir: Path, args: list[str], stdin: str | None = None, env_extra: dict[str, str] | None = None) -> tuple[int, Any]:
    """Run one CLI command in-process against *cfab_dir* and parse its JSON envelope."""
    from cfab_cli.cli import cli

    env = {"CFAB_DIR": str(cfab_dir), "CFAB_SESSIONS_RECORD": "off"}
    if env_extra:
        env.update(env_extra)
    result = CliRunner().invoke(
        cli,
        args,
        input=stdin,
        env=env,
        catch_exceptions=False,
        obj={"human": False, "cfab_dir": cfab_dir},
    )
    try:
        return result.exit_code, json.loads(result.output)
    except ValueError:
        return result.exit_code, result.output


def seed_store(cfab_dir: Path, projects: list[dict[str, Any]] | None = None) -> None:
    """Create minimal knowledge and planning registries under *cfab_dir*."""
    (cfab_dir / "knowledge" / "projects").mkdir(parents=True, exist_ok=True)
    (cfab_dir / "knowledge" / "integrations").mkdir(parents=True, exist_ok=True)
    (cfab_dir / "planning" / "epics").mkdir(parents=True, exist_ok=True)
    (cfab_dir / "knowledge" / "projects.json").write_text(
        json.dumps({"projects": projects if projects is not None else []}, indent=2) + "\n",
        encoding="utf-8",
    )
    (cfab_dir / "knowledge" / "integrations" / "index.json").write_text(
        json.dumps({"integrations": []}, indent=2) + "\n",
        encoding="utf-8",
    )
    (cfab_dir / "planning" / "epics.json").write_text(
        json.dumps({"version": "1.0", "epics": []}, indent=2) + "\n",
        encoding="utf-8",
    )


def init_git_repo(repo_dir: Path, files: dict[str, str] | None = None, branch: str = "main") -> str:
    """Initialize a local Git repo with an initial commit and return its full SHA."""
    repo_dir.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-q", "-b", branch, str(repo_dir)], check=True)
    for rel, content in (files or {"src/import_rows.py": "def read_rows(lines):\n    return list(lines)\n"}).items():
        path = repo_dir / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    subprocess.run(["git", "-C", str(repo_dir), "add", "-A"], check=True)
    subprocess.run(
        ["git", "-C", str(repo_dir), "-c", "user.name=Test User", "-c", "user.email=test@example.com", "commit", "-q", "-m", "init"],
        check=True,
    )
    return subprocess.run(
        ["git", "-C", str(repo_dir), "rev-parse", "HEAD"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


def commit_changes(repo_dir: Path, message: str = "update") -> str:
    """Stage everything in *repo_dir* and create a commit, returning its full SHA."""
    subprocess.run(["git", "-C", str(repo_dir), "add", "-A"], check=True)
    subprocess.run(
        ["git", "-C", str(repo_dir), "-c", "user.name=Test User", "-c", "user.email=test@example.com", "commit", "-q", "-m", message],
        check=True,
    )
    return subprocess.run(
        ["git", "-C", str(repo_dir), "rev-parse", "HEAD"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


def register_project_entry(cfab_dir: Path, project_id: str, repo_dir: Path | None = None, *, name: str | None = None, archived: bool = False) -> dict[str, Any]:
    """Add a project entry directly to knowledge/projects.json for fast test setup."""
    projects_file = cfab_dir / "knowledge" / "projects.json"
    if not projects_file.exists():
        seed_store(cfab_dir)
    data = json.loads(projects_file.read_text(encoding="utf-8"))
    entry: dict[str, Any] = {
        "id": project_id,
        "name": name or project_id.replace("-", " ").title(),
        "path": str(repo_dir) if repo_dir is not None else project_id,
        "branch": "main",
        "updated_at": "2026-01-01T00:00:00Z",
    }
    if archived:
        entry["archived"] = True
        entry["archived_at"] = "2026-01-01T00:00:00Z"
    data["projects"].append(entry)
    projects_file.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    return entry


def snapshot_tree(root: Path) -> dict[str, bytes]:
    """Map relative file paths under *root* (excluding .lock files) to their raw bytes."""
    if not root.exists():
        return {}
    out: dict[str, bytes] = {}
    for p in sorted(root.rglob("*")):
        if p.is_file() and not p.name.endswith(".lock"):
            out[str(p.relative_to(root))] = p.read_bytes()
    return out
