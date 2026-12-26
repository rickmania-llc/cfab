"""Find and rewrite legacy absolute project paths in store prose.

A mappable token sits under a legacy project root (absolute or ``~/``
spelling) and rewrites to the portable ``project-id:rel`` citation form.
Every other absolute-path token is residue and is left byte-identical.
The scan/rewrite functions are pure over ``str``; ``iter_scope`` is the
only place that decides which store files are in scope.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any, Iterable, Iterator, Optional

_BODY = r"[^\s`'\")\]>|]"
_TRAILING_PUNCTUATION = ".,;:"

FILE_TYPES = (
    "shard", "grail", "frd", "goal", "description", "rd", "plan",
    "feature_json", "quest_json", "knowledge_md",
)

# Registries the structured path migration owns, plus non-prose files; never scanned, never rewritten.
_EXCLUDED_NAMES = frozenset({
    "knowledge.db", "embeddings.npz", "manifest.json", "projects.json", "index.json",
    ".path-migration.json",
})
_EXCLUDED_TOP_DIRS = frozenset({"factory", "trees", "reindex-journal"})


@dataclass(frozen=True)
class Token:
    """One absolute-path token; ``project_id`` is None for residue."""

    text: str
    start: int
    end: int
    project_id: Optional[str] = None
    replacement: Optional[str] = None


class PathMap:
    """Maps legacy project roots to ``project-id:rel`` citations; the longest root wins."""

    def __init__(self, legacy_roots: dict[str, str], home: Path) -> None:
        self._setup(legacy_roots.items(), home)

    @classmethod
    def from_pairs(cls, pairs: Iterable[tuple[str, str]], home: Path) -> "PathMap":
        """Build a map from ``(project_id, root)`` pairs, so one project can have several roots."""
        path_map = cls.__new__(cls)
        path_map._setup(pairs, home)
        return path_map

    def _setup(self, pairs: Iterable[tuple[str, str]], home: Path) -> None:
        self.home = os.path.normpath(str(home))
        self.roots = sorted(
            dict.fromkeys((os.path.normpath(root), project_id) for project_id, root in pairs),
            key=lambda pair: len(pair[0]),
            reverse=True,
        )
        prefixes = [re.escape("/home/") + _BODY + "+", re.escape("~/") + _BODY + "+"]
        # Roots (and a home) outside /home/ would otherwise never be tokenized.
        for extra in [self.home] + [root for root, _ in self.roots]:
            if not extra.startswith("/home/"):
                prefixes.append(re.escape(extra) + _BODY + "*")
        self._pattern = re.compile(r"(?<![\w:/.-])(?:" + "|".join(prefixes) + ")")

    def _expand(self, token: str) -> str:
        return self.home + token[1:] if token.startswith("~/") else token

    def map_token(self, token: str) -> Optional[tuple[str, str]]:
        """Return ``(project_id, replacement)`` for a mappable token, else None."""
        expanded = self._expand(token)
        for root, project_id in self.roots:
            if expanded == root:
                return project_id, f"{project_id}:."
            if expanded.startswith(root) and expanded[len(root)] in "/:":
                rel = expanded[len(root):]
                rel = rel[1:] if rel.startswith("/") else "." + rel
                return project_id, f"{project_id}:{rel or '.'}"
        return None

    def scan(self, text: str) -> list[Token]:
        """Return every absolute-path token in *text*, trailing punctuation trimmed."""
        tokens = []
        for match in self._pattern.finditer(text):
            raw = match.group(0).rstrip(_TRAILING_PUNCTUATION)
            if raw in ("", "~", "~/", "/home", "/home/"):
                continue
            mapped = self.map_token(raw)
            tokens.append(Token(
                text=raw,
                start=match.start(),
                end=match.start() + len(raw),
                project_id=mapped[0] if mapped else None,
                replacement=mapped[1] if mapped else None,
            ))
        return tokens

    def rewrite(self, text: str) -> tuple[str, list[Token]]:
        """Return *text* with every mappable token replaced, plus the tokens found."""
        tokens = self.scan(text)
        out, cursor = [], 0
        for token in tokens:
            if token.replacement is None:
                continue
            out.append(text[cursor:token.start])
            out.append(token.replacement)
            cursor = token.end
        out.append(text[cursor:])
        return "".join(out), tokens


@dataclass
class TokenHit:
    """A token found in a store file, with its 1-based line."""

    token: Token
    line: int


def scan_markdown(path_map: PathMap, text: str) -> list[TokenHit]:
    hits = []
    for number, line in enumerate(text.splitlines(), start=1):
        hits.extend(TokenHit(token, number) for token in path_map.scan(line))
    return hits


def _json_strings(value: Any) -> Iterator[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, list):
        for item in value:
            yield from _json_strings(item)
    elif isinstance(value, dict):
        for item in value.values():
            yield from _json_strings(item)


def _line_of(raw: str, needle: str) -> int:
    index = raw.find(json.dumps(needle)[1:-1])
    return raw.count("\n", 0, index) + 1 if index >= 0 else 1


def scan_json(path_map: PathMap, raw: str) -> list[TokenHit]:
    """Scan string values only (never keys) of a JSON document."""
    hits = []
    for value in _json_strings(json.loads(raw)):
        for token in path_map.scan(value):
            hits.append(TokenHit(token, _line_of(raw, token.text)))
    return hits


def rewrite_json_value(path_map: PathMap, value: Any) -> Any:
    """Return *value* with mappable tokens rewritten in string values; keys and order kept."""
    if isinstance(value, str):
        return path_map.rewrite(value)[0]
    if isinstance(value, list):
        return [rewrite_json_value(path_map, item) for item in value]
    if isinstance(value, dict):
        return {key: rewrite_json_value(path_map, item) for key, item in value.items()}
    return value


@dataclass(frozen=True)
class ScopedFile:
    """An in-scope store file and the entity batch it belongs to."""

    path: Path
    rel: str
    file_type: str
    entity: tuple[str, ...]
    lock_files: tuple[Path, ...] = ()

    @property
    def is_json(self) -> bool:
        return self.path.suffix == ".json"


def is_hard_excluded(rel: str) -> bool:
    """True for store paths the prose cleanup must never read or write."""
    parts = PurePosixPath(rel).parts
    if not parts:
        return True
    if "factory-runs" in parts or "reindex-journal" in parts:
        return True
    if parts[0] in _EXCLUDED_TOP_DIRS:
        return True
    name = parts[-1]
    return name in _EXCLUDED_NAMES or name.startswith("CANDIDATES")


def _files(directory: Path, pattern: str) -> list[Path]:
    return sorted(p for p in directory.glob(pattern) if p.is_file()) if directory.is_dir() else []


def _subdirs(directory: Path) -> list[Path]:
    return sorted(p for p in directory.iterdir() if p.is_dir()) if directory.is_dir() else []


_Candidate = tuple[Path, str, tuple[str, ...], tuple[Path, ...]]


def _knowledge_scope(cfab_dir: Path) -> Iterator[_Candidate]:
    knowledge = cfab_dir / "knowledge"
    for path in _files(knowledge, "**/*.md"):
        parts = path.relative_to(knowledge).parts
        if parts[0] == "projects" and len(parts) > 2:
            yield path, "knowledge_md", ("knowledge", "projects", parts[1]), (
                knowledge / "projects" / parts[1] / "index.json",
            )
        elif parts[0] == "integrations":
            yield path, "knowledge_md", ("knowledge", "integrations"), (
                knowledge / "integrations" / "index.json",
            )
        else:
            yield path, "knowledge_md", ("knowledge",), ()


def _planning_scope(cfab_dir: Path) -> Iterator[_Candidate]:
    for epic in _subdirs(cfab_dir / "planning" / "epics"):
        epic_lock = epic / "epic.json"
        for path in _files(epic, "description.md"):
            yield path, "description", ("epic", epic.name), (epic_lock,)
        for quest in _subdirs(epic / "quests"):
            entity, locks = ("quest", epic.name, quest.name), (epic_lock, quest / "quest.json")
            for name, file_type in (("goal.md", "goal"), ("grail.md", "grail"), ("quest.json", "quest_json")):
                for path in _files(quest, name):
                    yield path, file_type, entity, locks
            for path in _files(quest / "shards", "*.md"):
                yield path, "shard", entity, locks
        for feature in _subdirs(epic / "features"):
            entity, locks = ("feature", epic.name, feature.name), (epic_lock, feature / "feature.json")
            for name, file_type in (
                ("frd.md", "frd"), ("description.md", "description"), ("feature.json", "feature_json"),
            ):
                for path in _files(feature, name):
                    yield path, file_type, entity, locks
            for sub, file_type in (("rds", "rd"), ("plans", "plan")):
                for path in _files(feature / sub, "*.md"):
                    yield path, file_type, entity, locks


def iter_scope(cfab_dir: Path) -> Iterator[ScopedFile]:
    """Yield every in-scope file under *cfab_dir*, hard exclusions enforced."""
    for path, file_type, entity, locks in (*_knowledge_scope(cfab_dir), *_planning_scope(cfab_dir)):
        rel = path.relative_to(cfab_dir).as_posix()
        if not is_hard_excluded(rel):
            yield ScopedFile(path, rel, file_type, entity, locks)


def scan_file(path_map: PathMap, scoped: ScopedFile, text: str) -> list[TokenHit]:
    return scan_json(path_map, text) if scoped.is_json else scan_markdown(path_map, text)
