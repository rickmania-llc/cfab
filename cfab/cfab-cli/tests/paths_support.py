"""Shared helpers for the portable-project-paths test files (not collected by pytest)."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any, Optional

from click.testing import CliRunner, Result

from tests.conftest import write_json


def invoke(cfab_dir: Path, args: list[str], auto_migrate: Optional[bool] = None) -> Result:
    from cfab_cli.cli import cli

    obj: dict[str, Any] = {"cfab_dir": cfab_dir}
    if auto_migrate is not None:
        obj["auto_migrate"] = auto_migrate
    return CliRunner().invoke(cli, args, obj=obj)


def envelope(result: Result) -> dict:
    return json.loads(result.stdout)


def local_config_file(tmp_path: Path) -> Path:
    return tmp_path / "xdg" / "cfab" / "local.json"


def write_local_config(
    tmp_path: Path, roots: list[str], overrides: Optional[dict[str, str]] = None
) -> Path:
    path = local_config_file(tmp_path)
    write_json(path, {"version": 1, "project_roots": roots, "overrides": overrides or {}})
    return path


def write_projects(cfab_dir: Path, entries: list[dict]) -> Path:
    path = cfab_dir / "knowledge" / "projects.json"
    write_json(path, {"projects": entries})
    return path


def git(repo: Path, *args: str) -> str:
    completed = subprocess.run(
        ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.com",
         "-c", "commit.gpgsign=false", *args],
        check=True, capture_output=True, text=True,
    )
    return completed.stdout.strip()


def init_git_repo(repo: Path, origin: Optional[str] = None, commit: bool = False) -> Optional[str]:
    """Create a throwaway repo; return the HEAD sha when *commit* is set."""
    repo.mkdir(parents=True, exist_ok=True)
    git(repo, "init", "-q")
    if origin is not None:
        git(repo, "remote", "add", "origin", origin)
    if commit:
        (repo / "README.md").write_text("x\n")
        git(repo, "add", "README.md")
        git(repo, "commit", "-q", "-m", "init")
        return git(repo, "rev-parse", "HEAD")
    return None


def build_keyword_index(cfab_dir: Path) -> None:
    from cfab_cli.search.database import Database
    from cfab_cli.search.indexer import Indexer
    from cfab_cli.search.reader import KnowledgeReader

    db = Database(cfab_dir / "knowledge.db")
    Indexer(db, KnowledgeReader(cfab_dir / "knowledge")).index_all()


def tree_bytes(root: Path) -> dict[str, bytes]:
    if not root.exists():
        return {}
    return {str(p.relative_to(root)): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


def make_feature_with_project(cfab_dir: Path, project_id: str) -> None:
    from tests.conftest import make_epic, make_feature, read_json

    make_epic(cfab_dir, "e1")
    feature_dir = make_feature(cfab_dir, "e1", "f1")
    feature_json = feature_dir / "feature.json"
    data = read_json(feature_json)
    data["related_projects"] = [project_id]
    write_json(feature_json, data)


PROSE_HOME = "/home/jdoe"
MERIDIAN_ROOT = "/home/jdoe/Work/meridian-sync"
ATLAS_ROOT = "/home/jdoe/Work/atlas-portal"
MERIDIAN_TOKEN = f"{MERIDIAN_ROOT}/src/a.py"
ATLAS_TOKEN = f"{ATLAS_ROOT}/lib/b.ts"


def marker_file(cfab_dir: Path) -> Path:
    return cfab_dir / "knowledge" / ".path-migration.json"


def seed_prose_base(cfab_dir: Path, extra_roots: Optional[dict[str, str]] = None) -> None:
    """A migrated store whose marker maps meridian-sync and atlas-portal under /home/jdoe/Work.

    Callers set HOME to PROSE_HOME so the ~/ spelling of each root expands onto it.
    """
    roots = {"meridian-sync": MERIDIAN_ROOT, "atlas-portal": ATLAS_ROOT, **(extra_roots or {})}
    write_projects(cfab_dir, [{"id": pid, "path": pid} for pid in roots])
    write_json(marker_file(cfab_dir), {
        "version": 1,
        "migrated_at": "2026-01-01T00:00:00Z",
        "legacy_roots": roots,
        "git_remotes_captured": [],
        "overrides_written": [],
        "missing_locally": [],
    })


def epic_dir(cfab_dir: Path) -> Path:
    return cfab_dir / "planning" / "epics" / "e1"


def quest_dir(cfab_dir: Path) -> Path:
    return epic_dir(cfab_dir) / "quests" / "q1"


def feature_dir(cfab_dir: Path) -> Path:
    return epic_dir(cfab_dir) / "features" / "f1"


def knowledge_project_dir(cfab_dir: Path) -> Path:
    return cfab_dir / "knowledge" / "projects" / "meridian-sync"


def put(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def seed_prose_fixture(cfab_dir: Path) -> list[Path]:
    """Twelve in-scope files: eleven holding exactly one mappable token, one holding none."""
    e, q, f, k = epic_dir(cfab_dir), quest_dir(cfab_dir), feature_dir(cfab_dir), knowledge_project_dir(cfab_dir)
    with_token = [
        put(e / "description.md", f"# Epic\n\nSee {MERIDIAN_TOKEN}\n"),
        put(q / "goal.md", f"# Goal\n\n{MERIDIAN_TOKEN}\n"),
        put(q / "grail.md", f"# Grail\n\n{MERIDIAN_TOKEN}\n"),
        put(q / "shards" / "s1.md", f"# Shard\n\n{MERIDIAN_TOKEN}\n"),
        put(f / "rds" / "1-x.md", f"# RD\n\n{MERIDIAN_TOKEN}\n"),
        put(f / "plans" / "1-x-plan.md", f"# Plan\n\n{MERIDIAN_TOKEN}\n"),
        put(f / "feature.json", json.dumps({"slug": "f1", "notes": f"see {MERIDIAN_TOKEN}"}, indent=2) + "\n"),
        put(q / "quest.json", json.dumps({"slug": "q1", "notes": f"see {ATLAS_TOKEN}"}, indent=2) + "\n"),
        put(f / "frd.md", f"# FRD\n\n{ATLAS_TOKEN}\n"),
        put(f / "description.md", f"# Feature\n\n{ATLAS_TOKEN}\n"),
        put(k / "systems" / "auth.md", f"# Auth\n\n{ATLAS_TOKEN}\n"),
    ]
    put(k / "overview.md", "# Overview\n\nNo paths here.\n")
    return with_token
