"""Server-side git-freshness helper for the knowledge status bundle (R3c/R3d).

Computes SHA-staleness for an indexed project by:
1. Resolving the project's source-repo path through the shared resolver
   (``cfab_cli.project_resolver``).  An unresolved project reports
   ``exists: false`` (the missing-repo result) and git is never run for it.
2. Running ``git rev-list {indexed_commit}..HEAD --count`` in that repo.

This touches the source repo's .git metadata read-only — never source file
bytes (R5).  All I/O is confined to subprocess + git; nothing in ~/.cfab/
is mutated.

The ``compute_freshness`` function accepts a ``git_runner`` callable for
testing (default: the real subprocess call), so the suite can inject a mock
without spawning real git processes.
"""

from __future__ import annotations

import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

from .. import local_config, project_resolver
from ..io.json_ops import JsonReadError, read_json_optional
from ..local_config import LocalConfig


@dataclass
class FreshnessResult:
    """Freshness status for one project."""
    project_id: str
    path: Optional[str]
    branch: str
    exists: bool
    indexed_commit: Optional[str]
    current_commit: Optional[str]
    commits_behind: Optional[int]
    status: str  # "up-to-date" | "behind" | "missing-repo" | "no-commit" | "not-indexed" | "error"


NOT_INDEXED_STATUSES = frozenset({"pending", "in_progress", "failed"})


def _default_git_runner(repo_path: str, indexed_commit: str) -> dict:
    """Run git commands to assess freshness.  Returns a dict with keys:
    current_commit (str|None), commits_behind (int|None), error (str|None).
    """
    try:
        # Get current HEAD SHA
        head_result = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=repo_path,
            capture_output=True,
            text=True,
            timeout=10,
        )
        if head_result.returncode != 0:
            return {"current_commit": None, "commits_behind": None, "error": "git rev-parse failed"}

        current_commit = head_result.stdout.strip()

        if current_commit == indexed_commit:
            return {"current_commit": current_commit, "commits_behind": 0, "error": None}

        # Count commits between indexed and HEAD
        count_result = subprocess.run(
            ["git", "rev-list", f"{indexed_commit}..HEAD", "--count"],
            cwd=repo_path,
            capture_output=True,
            text=True,
            timeout=10,
        )
        if count_result.returncode != 0:
            # indexed_commit may not exist (force push / rebase) — report unknown
            return {
                "current_commit": current_commit,
                "commits_behind": None,
                "error": "could not count commits (commit may have been rebased away)",
            }

        commits_behind = int(count_result.stdout.strip())
        return {"current_commit": current_commit, "commits_behind": commits_behind, "error": None}

    except subprocess.TimeoutExpired:
        return {"current_commit": None, "commits_behind": None, "error": "git timeout"}
    except (OSError, ValueError) as exc:
        return {"current_commit": None, "commits_behind": None, "error": str(exc)}


def compute_freshness(
    project_id: str,
    path: Optional[str],
    branch: str,
    exists: bool,
    indexed_commit: Optional[str],
    git_runner: Callable[[str, str], dict] = _default_git_runner,
    *,
    status: Optional[str] = None,
) -> FreshnessResult:
    """Compute git freshness for a project.

    Args:
        project_id: The project id.
        path: The resolved source-repo path (may be outside ~/.cfab/).
        branch: The registered branch.
        exists: Whether the path exists on disk.
        indexed_commit: The git SHA at last index time (from projects.json).
        git_runner: Callable(repo_path, indexed_commit) → dict.  Injectable for tests.
        status: The registry status; a project that is not fully indexed is never fresh.

    Returns:
        FreshnessResult with status and commit details.
    """
    if status in NOT_INDEXED_STATUSES:
        return FreshnessResult(
            project_id=project_id,
            path=path,
            branch=branch,
            exists=bool(exists and path),
            indexed_commit=None,
            current_commit=None,
            commits_behind=None,
            status="not-indexed",
        )

    if not exists or not path:
        return FreshnessResult(
            project_id=project_id,
            path=path,
            branch=branch,
            exists=False,
            indexed_commit=indexed_commit,
            current_commit=None,
            commits_behind=None,
            status="missing-repo",
        )

    if not indexed_commit:
        return FreshnessResult(
            project_id=project_id,
            path=path,
            branch=branch,
            exists=True,
            indexed_commit=None,
            current_commit=None,
            commits_behind=None,
            status="no-commit",
        )

    git_result = git_runner(path, indexed_commit)

    if git_result.get("error"):
        return FreshnessResult(
            project_id=project_id,
            path=path,
            branch=branch,
            exists=True,
            indexed_commit=indexed_commit,
            current_commit=git_result.get("current_commit"),
            commits_behind=None,
            status="error",
        )

    commits_behind = git_result["commits_behind"]
    status = "up-to-date" if commits_behind == 0 else "behind"

    return FreshnessResult(
        project_id=project_id,
        path=path,
        branch=branch,
        exists=True,
        indexed_commit=indexed_commit,
        current_commit=git_result["current_commit"],
        commits_behind=commits_behind,
        status=status,
    )


# ---------------------------------------------------------------------------
# Per-system staleness (entry-points-scoped)
# ---------------------------------------------------------------------------
#
# A system is stale when its entry-point files changed between the commit it
# was documented at (``systems[].indexed``) and the repo's HEAD.  This is the
# same signal ``systems diff`` uses, computed server-side so the orchestrator's
# status dashboard never runs git itself.


@dataclass
class SystemStaleness:
    """Entry-points-scoped staleness for one documented system."""
    project_id: str
    slug: str
    name: str
    indexed: Optional[str]
    entry_points: list
    stale: Optional[bool]  # None when staleness cannot be determined
    changed_files: Optional[int]
    status: str  # "fresh" | "stale" | "unknown"
    reason: Optional[str] = None  # populated when status == "unknown"


def _default_diff_runner(repo_path: str, indexed_commit: str, entry_points: list) -> dict:
    """Run ``git diff --name-only {indexed}..HEAD -- <entry_points>``.

    Returns ``{"changed": [paths], "error": str|None}``.
    """
    try:
        result = subprocess.run(
            ["git", "diff", "--name-only", f"{indexed_commit}..HEAD", "--", *entry_points],
            cwd=repo_path,
            capture_output=True,
            text=True,
            timeout=10,
        )
        if result.returncode != 0:
            return {
                "changed": [],
                "error": "git diff failed (commit may have been rebased away)",
            }
        changed = [ln for ln in result.stdout.strip().split("\n") if ln]
        return {"changed": changed, "error": None}
    except subprocess.TimeoutExpired:
        return {"changed": [], "error": "git timeout"}
    except OSError as exc:
        return {"changed": [], "error": str(exc)}


def compute_system_staleness(
    project_id: str,
    repo_path: Optional[str],
    repo_exists: bool,
    sys_entry: dict,
    diff_runner: Callable[[str, str, list], dict] = _default_diff_runner,
) -> SystemStaleness:
    """Compute entry-points-scoped staleness for one ``systems[]`` entry."""
    slug = sys_entry.get("slug", "")
    name = sys_entry.get("name", slug)
    indexed = sys_entry.get("indexed") or None
    entry_points = sys_entry.get("entry_points") or []

    def _unknown(reason: str) -> SystemStaleness:
        return SystemStaleness(
            project_id=project_id,
            slug=slug,
            name=name,
            indexed=indexed,
            entry_points=entry_points,
            stale=None,
            changed_files=None,
            status="unknown",
            reason=reason,
        )

    if not repo_exists or not repo_path:
        return _unknown("missing-repo")
    if not indexed:
        return _unknown("no-indexed-commit")
    if not entry_points:
        return _unknown("no-entry-points")

    diff = diff_runner(repo_path, indexed, entry_points)
    if diff.get("error"):
        return _unknown(f"git-error: {diff['error']}")

    changed = diff.get("changed", [])
    return SystemStaleness(
        project_id=project_id,
        slug=slug,
        name=name,
        indexed=indexed,
        entry_points=entry_points,
        stale=bool(changed),
        changed_files=len(changed),
        status="stale" if changed else "fresh",
    )


def _resolved_registry(
    knowledge_root: Path, cfg: Optional[LocalConfig]
) -> list[tuple[dict, dict]]:
    """Pair each projects.json entry with its resolution, loading the machine config once."""
    entries = project_resolver.read_project_entries(knowledge_root)
    if not entries:
        return []
    cfg = cfg if cfg is not None else local_config.load()
    return [(p, project_resolver.resolve(p.get("id", ""), p, cfg)) for p in entries]


def compute_all_system_staleness(
    knowledge_root: Path,
    diff_runner: Callable[[str, str, list], dict] = _default_diff_runner,
    cfg: Optional[LocalConfig] = None,
) -> list[SystemStaleness]:
    """Compute staleness for every ``systems[]`` entry across all projects."""
    results: list[SystemStaleness] = []
    for p, resolved in _resolved_registry(knowledge_root, cfg):
        project_id = p.get("id", "")
        try:
            index_data = read_json_optional(knowledge_root / "projects" / project_id / "index.json")
        except JsonReadError:
            continue
        if index_data is None:
            continue

        for sys_entry in index_data.get("systems", []):
            results.append(compute_system_staleness(
                project_id=project_id,
                repo_path=resolved["path"],
                repo_exists=resolved["exists"],
                sys_entry=sys_entry,
                diff_runner=diff_runner,
            ))

    return results


def compute_all_freshness(
    knowledge_root: Path,
    git_runner: Callable[[str, str], dict] = _default_git_runner,
    cfg: Optional[LocalConfig] = None,
) -> list[FreshnessResult]:
    """Compute freshness for all projects in the knowledge registry."""
    return [
        compute_freshness(
            project_id=p.get("id", ""),
            path=resolved["path"],
            branch=resolved["branch"],
            exists=resolved["exists"],
            indexed_commit=p.get("git_commit"),
            git_runner=git_runner,
            status=p.get("status"),
        )
        for p, resolved in _resolved_registry(knowledge_root, cfg)
    ]
