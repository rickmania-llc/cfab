"""What Git says about a project's repository, asked once for each question."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ..index_engine import repo as git_repo
from ..validation.errors import PreconditionError
from . import backlog as bl
from . import problem_place as pp


class RepoFacts:
    """Facts at one tip: a branch when it exists, else HEAD. All are gathered before a lock is taken."""

    def __init__(self, root: Path | None, branch: str | None = None) -> None:
        self.top = pp.git_toplevel(root) if root is not None and root.is_dir() else None
        self.prefix = pp.subproject_prefix(root, self.top)
        self.tip: str | None = None
        if self.top is not None:
            self.tip = (pp.branch_tip(self.top, f"refs/heads/{branch}") if branch else None) or pp.branch_tip(self.top, "HEAD")
        self._lines: dict[tuple[str, str], int | None] = {}
        self._commits: dict[str, bool] = {}
        self._history: dict[tuple[str, str], bool] = {}
        self._changed: dict[str, set[str] | None] = {}

    def full_sha(self, commit: str) -> str:
        return (pp.branch_tip(self.top, commit) if self.top is not None else None) or commit

    def contains(self, older: Any, newer: str | None = None) -> bool:
        """True when *older* is contained in *newer*, or in the tip."""
        target = newer or self.tip
        if self.top is None or target is None or not isinstance(older, str):
            return False
        try:
            return git_repo.is_ancestor(self.top, older, target)
        except PreconditionError:
            return False

    def changed_since(self, commit: str) -> set[str] | None:
        """Project paths that differ between *commit* and the tip, or None when Git cannot tell."""
        if commit not in self._changed:
            entries = pp.diff_name_status(self.top, commit, self.tip) if self.top is not None and self.tip else None
            if entries is None:
                self._changed[commit] = None
            else:
                paths = {path for old, (_letter, new) in entries.items() for path in (old, new) if path}
                own = {pp.from_git_path(path, self.prefix) for path in paths}
                self._changed[commit] = {path for path in own if path is not None}
        return self._changed[commit]

    def check_faults(self, record: Any, label: str, item: dict[str, Any] | None = None) -> list[dict[str, str]]:
        """Test one check record as record-check does."""
        place = (item or {}).get("place")
        return bl.validate_check_record_standalone(
            record,
            item_label=label,
            current_impact=(item or {}).get("impact"),
            current_place_path=place.get("path") if isinstance(place, dict) else None,
            repo_toplevel=self.top,
            sub_prefix=self.prefix,
            line_cache=self._lines,
            commit_cache=self._commits,
            history_cache=self._history,
        )
