"""Links from sessions to work: finding the work in the store, and when a link moves to other work."""

from __future__ import annotations

import glob
import json
import os
import re
from typing import Iterable, Mapping, Optional

from . import records
from .commands import Command

_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*\Z")
_PLAN = re.compile(r"(?:^|/)epics/([^/]+)/features/([^/]+)/plans/([^/]+?)(?:\.md)?\Z")
_EDGES = "\"'`()[]<>,;:!?."
RUN_PREFIX = 8
WORK_OPTIONS = ("epic", "feature", "roadmap", "project", "run")
TITLE_LIMIT = 200
# The names that tell one link of a kind from another.
_KEYS = {"epic": ("epic",), "feature": ("epic", "feature"), "roadmap": ("epic", "roadmap"), "project": ("project",),
         "run": ("run_id",)}


def _is_name(value: object) -> bool:
    return isinstance(value, str) and ".." not in value and _NAME.match(value) is not None


def read_json(path: str) -> dict:
    try:
        with open(path, encoding="utf-8") as handle:
            found = json.load(handle)
    except (OSError, ValueError, RecursionError):
        return {}
    return found if isinstance(found, dict) else {}


def _title(value: object) -> Optional[str]:
    if not isinstance(value, str):
        return None
    return "".join(char for char in value if char.isprintable()).strip()[:TITLE_LIMIT] or None


class Work:
    """The work in one store. Only names of the allowed form ever become part of a path."""

    def __init__(self, store: str) -> None:
        self.store = store
        self.epics = os.path.join(store, "planning", "epics")
        self.runs = os.path.join(store, "factory", "runs")

    def _make(self, kind: str, title: object, **names: Optional[str]) -> dict:
        try:
            branch = os.path.basename(os.readlink(self.store).rstrip("/"))
        except OSError:
            branch = None
        return {"kind": kind, **names, "title": _title(title), "store": self.store, "branch": branch}

    def epic(self, epic: str, trusted: bool = False) -> Optional[dict]:
        path = os.path.join(self.epics, epic, "epic.json") if _is_name(epic) else ""
        if not (path and os.path.isfile(path)) and not trusted:
            return None
        return self._make("epic", read_json(path).get("name"), epic=epic)

    def feature(self, epic: str, feature: str, trusted: bool = False) -> Optional[dict]:
        path = self._feature_file(epic, feature)
        if not (path and os.path.isfile(path)) and not trusted:
            return None
        return self._make("feature", read_json(path).get("name"), epic=epic, feature=feature)

    def _feature_file(self, epic: object, feature: object) -> str:
        if not (_is_name(epic) and _is_name(feature)):
            return ""
        return os.path.join(self.epics, str(epic), "features", str(feature), "feature.json")

    def roadmap(self, epic: str, roadmap: str, trusted: bool = False) -> Optional[dict]:
        named = _is_name(epic) and _is_name(roadmap)
        path = os.path.join(self.epics, epic, "roadmaps", roadmap, "roadmap.json") if named else ""
        if not (path and os.path.isfile(path)) and not trusted:
            return None
        return self._make("roadmap", read_json(path).get("name"), epic=epic, roadmap=roadmap)

    def project(self, project: str, trusted: bool = False) -> Optional[dict]:
        if not _is_name(project):
            return None
        listed = read_json(os.path.join(self.store, "knowledge", "projects.json")).get("projects")
        for each in listed if isinstance(listed, list) else []:
            if isinstance(each, dict) and each.get("id") == project:
                return self._make("project", each.get("display_name"), project=project)
        return self._make("project", None, project=project) if trusted else None

    def run(self, run_id: str, epic: Optional[str] = None, feature: Optional[str] = None,
            trusted: bool = False) -> Optional[dict]:
        """A run by its whole ID, with the feature it works on when that is known."""
        if not _is_name(run_id):
            return None
        state_file = os.path.join(self.runs, run_id, "run-state.json")
        if os.path.isfile(state_file):
            state = read_json(state_file)
            planned = _PLAN.search(str(state.get("plan_path") or ""))
            epic = epic or state.get("epic_slug") or (planned and planned[1])
            feature = feature or state.get("feature_slug") or (planned and planned[2])
        elif not (epic and feature):
            found = next((pair for known, pair in self._recorded_runs() if known == run_id), None)
            if found is None and not trusted:
                return None
            epic, feature = found or (None, None)
        path = self._feature_file(epic, feature)
        known = {"epic": epic, "feature": feature} if path else {}
        return self._make("run", read_json(path).get("name") if path else None, run_id=run_id, **known)

    def _recorded_runs(self) -> Iterable[tuple[str, tuple[str, str]]]:
        """Runs that features remember, whose own folder may have been cleaned up."""
        for path in glob.iglob(os.path.join(glob.escape(self.epics), "*", "features", "*", "feature.json")):
            parts = path.split(os.sep)
            for each in read_json(path).get("factory_runs") or []:
                if isinstance(each, dict) and isinstance(each.get("run_id"), str):
                    yield each["run_id"], (parts[-4], parts[-2])

    def run_like(self, text: str) -> Optional[dict]:
        """A run by its ID or by a beginning that fits no other run."""
        if not _is_name(text):
            return None
        whole = self.run(text)
        if whole is not None or len(text) < RUN_PREFIX:
            return whole
        try:
            named = set(os.listdir(self.runs))
        except OSError:
            named = set()
        fitting = {each for each in named | {known for known, _pair in self._recorded_runs()} if each.startswith(text)}
        return self.run(fitting.pop()) if len(fitting) == 1 else None

    def named(self, option: str, value: str) -> Optional[dict]:
        """The work a link option names. Two of them take an epic and a name; a ValueError says when that is missing."""
        names = value.split("/") if option in ("feature", "roadmap") else [value]
        if len(names) != (2 if option in ("feature", "roadmap") else 1) or not all(names):
            raise ValueError(f"--{option} takes an epic and a name, as in store-ops/stock-alerts")
        return self.run_like(value) if option == "run" else getattr(self, option)(*names)

    def planned(self, text: str) -> Optional[dict]:
        """The feature of a plan: a path to it, or its names with or without the epic."""
        path = _PLAN.search(text)
        parts = list(path.groups()) if path else text.split("/")
        if len(parts) == 2 and all(map(_is_name, parts)):
            try:
                epics = [each for each in os.listdir(self.epics) if self.feature(each, parts[0])]
            except OSError:
                return None
            if len(epics) != 1:
                return None
            parts = [epics[0], *parts]
        if len(parts) != 3 or not all(map(_is_name, parts)):
            return None
        # A plan is called by its own name or by that of its requirements.
        plan = os.path.join(self.epics, parts[0], "features", parts[1], "plans", parts[2])
        exists = os.path.isfile(plan + ".md") or os.path.isfile(plan + "-plan.md")
        return self.feature(parts[0], parts[1]) if exists else None

    def of_command(self, command: Command) -> Optional[dict]:
        """What a typed command names, when that exists. A guess is left alone."""
        words = [word.strip(_EDGES) if "/" not in word else word.rstrip(_EDGES).lstrip("\"'`(<[")
                 for word in command.words]
        first = words[0].lower() if words else ""
        if command.name == "planner":
            if first == "roadmap":
                return self._of_roadmap(words[2:3] if words[1:2] == ["new"] else words[1:2])
            pairs = (word.split("/") for word in words)
            return next((found for pair in pairs if len(pair) == 2 and (found := self.feature(*pair))), None)
        if command.name in ("knowledge", "index"):
            return next((found for word in words if (found := self.project(word))), None)
        if command.name == "factory" and len(words) > 1:
            return self.planned(words[1]) if first == "run" else self.run_like(words[1]) if first == "resume" else None
        if command.name == "review" and words:
            return self.run_like(words[0])
        return None

    def _of_roadmap(self, words: list[str]) -> Optional[dict]:
        parts = words[0].split("/") if words else []
        if len(parts) == 2:
            return self.roadmap(*parts)
        return self.epic(parts[0]) if len(parts) == 1 else None

    def of_call(self, kind: str, names: Mapping[str, object], current: Optional[dict]) -> Optional[dict]:
        """What a verb of the CLI wrote to. It succeeded, so its names are taken as they are."""
        epic = str(names.get("epic_slug") or names.get("epic") or names.get("slug") or "")
        feature = str(names.get("feature_slug") or "")
        if kind == "epic":
            return self.epic(epic, trusted=True)
        if kind == "feature":
            return self.feature(epic, feature, trusted=True)
        if kind == "roadmap":
            return self.roadmap(epic, str(names.get("roadmap") or names.get("slug") or ""), trusted=True)
        if kind == "project":
            return self.project(str(names.get("project_id") or ""), trusted=True)
        if kind == "run":
            return self.run(str(names.get("run_id") or ""), epic if feature else None, feature or None, trusted=True)
        if kind == "integration":
            projects = [each.strip() for each in str(names.get("projects_csv") or "").split(",") if each.strip()]
            if current and current.get("kind") == "project" and current.get("project") in projects:
                return self.project(current["project"], trusted=True)
            return self.project(projects[0], trusted=True) if projects else None
        return None


def is_same(one: Optional[dict], other: dict) -> bool:
    if not one or one.get("kind") != other["kind"]:
        return False
    return all(one.get(key) == other.get(key) for key in _KEYS[other["kind"]])


def _is_within(current: dict, target: dict) -> bool:
    """Whether *current* already says more exactly what *target* says."""
    if target["kind"] == "epic":
        return current.get("epic") == target["epic"] and current.get("kind") in ("feature", "roadmap", "run")
    return target["kind"] == "feature" and current.get("kind") == "run" and _same_feature(current, target)


def _same_feature(one: dict, other: dict) -> bool:
    return bool(one.get("feature")) and all(one.get(key) == other.get(key) for key in ("epic", "feature"))


def _corrected_from(record: dict) -> list[dict]:
    """The work a person took this session away from: the links before the one made by hand."""
    found = []
    link = record.get("link")
    earlier = list(record.get("earlier_links") or [])
    while earlier and (link is None or link.get("source") == "user"):
        link = earlier.pop()
        found.append(link)
    return found


def add_did(record: dict, did: Optional[str]) -> bool:
    link = record.get("link")
    if not link or not did or did in (link.get("did") or []):
        return False
    link["did"] = [*(link.get("did") or []), did]
    return True


def place(record: dict, target: dict, source: str, did: Optional[str] = None) -> bool:
    """Link a session to *target*, unless its link says so already. True when the record has changed."""
    current = record.get("link")
    if current and (is_same(current, target) or source != "user" and _is_within(current, target)):
        known = {key: value for key, value in target.items() if value and is_same(current, target)}
        if source == "user":
            known["source"] = "user"
        changed = any(current.get(key) != value for key, value in known.items())
        current.update(known)
        return add_did(record, did) or changed
    if current and source != "user" and target["kind"] == "run" and current.get("kind") == "feature" \
            and _same_feature(current, target):
        current.update({**target, "source": source})
        add_did(record, did)
        record["name"] = records.build_name(record)
        return True
    if source == "cli" and any(is_same(each, target) or _same_feature(each, target)
                               for each in _corrected_from(record)):
        return False
    now = records.timestamp()
    records.set_link(record, {**target, "source": source, "since": now, "did": [did] if did else []}, now)
    return True
