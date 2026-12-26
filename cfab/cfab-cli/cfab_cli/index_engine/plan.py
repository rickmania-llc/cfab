"""The plan: the indexable directories of one commit's tree under one exclusion list."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Iterable, Optional

from ..validation.errors import ValidationError
from .exclusions import GIT_DIR_REASON, ExcludeMatcher

SUBMODULE_MODE = "160000"
ROOT = "."
NODE_FILE = "index.md"
SKIP_REASONS = ("named_index_md", "backslash_in_name")


@dataclass(frozen=True)
class PlanDir:
    path: str
    files: tuple[str, ...]
    children: tuple[str, ...]


@dataclass(frozen=True)
class ExcludedEntry:
    pattern: str
    directories: int
    files: int
    matched: tuple[str, ...]


@dataclass(frozen=True)
class SkippedEntry:
    reason: str
    directories: int
    files: int
    top: tuple[str, ...]


@dataclass(frozen=True)
class Plan:
    commit: Optional[str]
    exclude: tuple[str, ...]
    directories: dict[str, PlanDir]
    excluded: tuple[ExcludedEntry, ...]
    tracked_dirs: frozenset[str] = field(default_factory=frozenset)
    reasons: dict[str, str] = field(default_factory=dict)
    skipped: tuple[SkippedEntry, ...] = ()
    skips: dict[str, tuple[str, str]] = field(default_factory=dict)

    def __contains__(self, path: object) -> bool:
        return path in self.directories

    def __len__(self) -> int:
        return len(self.directories)

    @property
    def files_total(self) -> int:
        return sum(len(d.files) for d in self.directories.values())


def parent_of(path: str) -> str:
    return path.rsplit("/", 1)[0] if "/" in path else ROOT


def depth_of(path: str) -> int:
    return 0 if path == ROOT else path.count("/") + 1


def _ancestors_and_self(directory: str) -> list[str]:
    if directory == ROOT:
        return [ROOT]
    segments = directory.split("/")
    return [ROOT] + ["/".join(segments[:i]) for i in range(1, len(segments) + 1)]


def unwritable_reason(name: str) -> Optional[str]:
    """Why a directory of this name can never get a node, or None when it can."""
    if name == NODE_FILE:
        # Its node folder would sit where its parent's node file goes.
        return "named_index_md"
    if "\\" in name:
        return "backslash_in_name"
    return None


def build_plan(entries: Iterable[tuple[str, str]], commit: Optional[str], exclude: Iterable[str]) -> Plan:
    """Pure: the plan of *entries* (``(mode, path)`` from ls-tree) under *exclude*."""
    patterns = tuple(exclude)
    matcher = ExcludeMatcher(patterns)
    files_by_dir: dict[str, list[str]] = {}
    for mode, path in entries:
        if mode == SUBMODULE_MODE or not path:
            continue
        directory, _, name = path.rpartition("/")
        files_by_dir.setdefault(directory or ROOT, []).append(name)

    tracked: set[str] = set()
    for directory in files_by_dir:
        tracked.update(_ancestors_and_self(directory))

    # Each directory takes the verdict of its top-most matched ancestor; `.git` beats every pattern.
    # A skipped directory decides for its subtree as an excluded one does, whatever the list says below it.
    verdict: dict[str, Optional[str]] = {}
    top_of: dict[str, str] = {}
    skips: dict[str, tuple[str, str]] = {}
    for directory in sorted(tracked, key=lambda d: (depth_of(d), d)):
        if directory == ROOT:
            verdict[directory] = None
            continue
        name = directory.rsplit("/", 1)[-1]
        parent = parent_of(directory)
        if parent in skips:
            verdict[directory] = None
            skips[directory] = skips[parent]
        elif name == ".git" or verdict.get(parent) == GIT_DIR_REASON:
            verdict[directory] = GIT_DIR_REASON
        elif verdict.get(parent) is not None:
            verdict[directory] = verdict[parent]
            top_of[directory] = top_of[parent]
        else:
            index = matcher.match_index(directory)
            if index is not None:
                verdict[directory] = matcher.rule_for(index)
                top_of[directory] = directory
            else:
                verdict[directory] = None
                reason = unwritable_reason(name)
                if reason is not None:
                    skips[directory] = (reason, directory)

    pattern_of_rule: dict[str, int] = {}
    for i in range(len(patterns)):
        pattern_of_rule.setdefault(matcher.rule_for(i), i)
    stats: dict[int, list] = {}
    for directory, rule in verdict.items():
        if rule is None or rule == GIT_DIR_REASON:
            continue
        index = pattern_of_rule[rule]
        entry = stats.setdefault(index, [0, 0, []])
        entry[0] += 1
        entry[1] += len(files_by_dir.get(directory, ()))
        if top_of[directory] == directory:
            entry[2].append(directory)

    skip_stats: dict[str, list] = {}
    for directory, (reason, top) in skips.items():
        entry = skip_stats.setdefault(reason, [0, 0, []])
        entry[0] += 1
        entry[1] += len(files_by_dir.get(directory, ()))
        if top == directory:
            entry[2].append(directory)

    planned: set[str] = set()
    for directory, names in files_by_dir.items():
        if names and verdict.get(directory) is None and directory not in skips:
            planned.update(_ancestors_and_self(directory))

    children: dict[str, list[str]] = {d: [] for d in planned}
    for directory in planned:
        if directory != ROOT:
            children[parent_of(directory)].append(directory)
    directories = {
        d: PlanDir(
            path=d,
            files=tuple(sorted(files_by_dir.get(d, ()))),
            children=tuple(sorted(children[d])),
        )
        for d in sorted(planned)
    }
    excluded = tuple(
        ExcludedEntry(
            pattern=patterns[i],
            directories=stats[i][0],
            files=stats[i][1],
            matched=tuple(sorted(stats[i][2])),
        )
        for i in sorted(stats)
    )
    reasons = {d: r for d, r in verdict.items() if r is not None}
    return Plan(
        commit=commit,
        exclude=patterns,
        directories=directories,
        excluded=excluded,
        tracked_dirs=frozenset(tracked),
        reasons=reasons,
        skipped=tuple(
            SkippedEntry(
                reason=reason,
                directories=skip_stats[reason][0],
                files=skip_stats[reason][1],
                top=tuple(sorted(skip_stats[reason][2])),
            )
            for reason in SKIP_REASONS
            if reason in skip_stats
        ),
        skips=skips,
    )


def normalize_source_path(raw: str) -> str:
    """Canonical spelling of a directory: ``.`` for the root, no leading or trailing slash."""
    if raw is None:
        raw = ""
    if "\\" in raw:
        raise ValidationError(
            f"Invalid source path {raw!r}: a backslash is not allowed",
            details={"reason": "invalid_path", "source_path": raw},
        )
    segments = [s for s in raw.split("/") if s not in ("", ".")]
    if ".." in segments:
        raise ValidationError(
            f"Invalid source path {raw!r}: '..' is not allowed",
            details={"reason": "invalid_path", "source_path": raw},
        )
    return "/".join(segments) if segments else ROOT


def node_path(directory: str) -> str:
    """Store-relative node file of *directory*, under the project's knowledge directory."""
    return "code-map/index.md" if directory == ROOT else f"code-map/{directory}/index.md"


def _skip_answer(skip: tuple[str, str]) -> dict:
    return {"cause": "skipped", "skip_reason": skip[0], "skipped_at": skip[1]}


def why_not_in_plan(plan: Plan, directory: str) -> Optional[dict]:
    """None when *directory* is planned, else ``{"cause": ...}`` with the excluding rule or the skip."""
    if directory in plan.directories:
        return None
    if directory in plan.skips:
        return _skip_answer(plan.skips[directory])
    if directory in plan.tracked_dirs:
        rule = plan.reasons.get(directory)
        if rule is not None:
            return {"cause": "excluded", "rule": rule}
        # Tracked but unplanned: everything below it is out, so the shallowest such descendant names why.
        prefix = "" if directory == ROOT else directory + "/"
        below = sorted(
            (d for d in (*plan.reasons, *plan.skips) if d.startswith(prefix)),
            key=lambda d: (depth_of(d), d),
        )
        if below:
            first = below[0]
            if first in plan.skips:
                return _skip_answer(plan.skips[first])
            return {"cause": "excluded", "rule": plan.reasons[first]}
    return {"cause": "not_in_repository"}


def choose_plan_commit(
    status: Optional[str],
    run_state: Optional[dict],
    git_commit: Optional[str],
    head: Callable[[], Optional[str]],
) -> tuple[Optional[str], str]:
    """The commit a project is planned at, and ``baseline``, ``indexed`` or ``head``."""
    if status == "complete":
        return git_commit, "indexed"
    if run_state is not None:
        return run_state.get("baseline_commit"), "baseline"
    return head(), "head"
