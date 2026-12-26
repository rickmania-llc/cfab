"""Exclusion patterns: the starter list, normalisation, and how one directory is judged."""

from __future__ import annotations

from typing import Any, Iterable, Optional

from ..validation.errors import ValidationError

STARTER_EXCLUDED_NAMES: tuple[str, ...] = (
    "node_modules",
    ".git",
    "__pycache__",
    ".venv",
    "venv",
    ".pytest_cache",
    ".nyc_output",
    "coverage",
    ".next",
    ".nuxt",
    ".svelte-kit",
    ".cache",
    ".idea",
    ".vscode",
    "dist",
    "build",
    "target",
    "vendor",
    "tmp",
    "temp",
    "logs",
    ".env",
)

GIT_DIR_REASON = "git_dir"


def _invalid(pattern: Any, why: str) -> ValidationError:
    return ValidationError(
        f"Invalid exclusion pattern {pattern!r}: {why}",
        details={"reason": "invalid_pattern", "pattern": pattern},
    )


def normalize_pattern(pattern: Any) -> str:
    if not isinstance(pattern, str):
        raise _invalid(pattern, "a pattern must be a string")
    if "\\" in pattern:
        raise _invalid(pattern, "a backslash is not allowed")
    cleaned = pattern.strip().strip("/")
    if not cleaned:
        raise _invalid(pattern, "the pattern is empty")
    segments = cleaned.split("/")
    for segment in segments:
        if segment in ("", ".", ".."):
            raise _invalid(pattern, "empty, '.' and '..' segments are not allowed")
    return cleaned


def normalize_patterns(patterns: Iterable[Any]) -> list[str]:
    """Normalise every pattern and drop duplicates in first-seen order."""
    seen: set[str] = set()
    result: list[str] = []
    for pattern in patterns:
        cleaned = normalize_pattern(pattern)
        if cleaned not in seen:
            seen.add(cleaned)
            result.append(cleaned)
    return result


def _rule(pattern: str) -> str:
    return f"path:{pattern}" if "/" in pattern else f"name:{pattern}"


class ExcludeMatcher:
    """Answers, for one exact directory, the first pattern in list order that matches it."""

    def __init__(self, exclude: Iterable[str]) -> None:
        self.patterns: list[str] = list(exclude)
        self._names: dict[str, int] = {}
        self._paths: dict[str, int] = {}
        for index, pattern in enumerate(self.patterns):
            table = self._paths if "/" in pattern else self._names
            table.setdefault(pattern, index)

    def match_index(self, directory: str) -> Optional[int]:
        if directory == ".":
            return None
        name = directory.rsplit("/", 1)[-1]
        hits = [i for i in (self._names.get(name), self._paths.get(directory)) if i is not None]
        return min(hits) if hits else None

    def rule_for(self, index: int) -> str:
        return _rule(self.patterns[index])


def has_git_segment(path: str) -> bool:
    return ".git" in path.split("/")


def exclusion_reason(directory: str, exclude: Iterable[str] | ExcludeMatcher) -> Optional[str]:
    """``git_dir``, ``name:<p>``, ``path:<p>``, or None when the directory is not excluded."""
    if directory in (".", ""):
        return None
    if has_git_segment(directory):
        return GIT_DIR_REASON
    matcher = exclude if isinstance(exclude, ExcludeMatcher) else ExcludeMatcher(exclude)
    segments = directory.split("/")
    for depth in range(1, len(segments) + 1):
        index = matcher.match_index("/".join(segments[:depth]))
        if index is not None:
            return matcher.rule_for(index)
    return None


def choose_exclude_list(
    entry: dict, machine_list: Optional[list[str]]
) -> tuple[list[str], str]:
    """The list a project is planned with, and whose it is: project, machine or starter."""
    config = entry.get("index_config") if isinstance(entry, dict) else None
    if isinstance(config, dict) and isinstance(config.get("exclude"), list):
        return list(config["exclude"]), "project"
    if machine_list is not None:
        return list(machine_list), "machine"
    return list(STARTER_EXCLUDED_NAMES), "starter"
