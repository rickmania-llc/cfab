"""Roadmap store model: names, the stored form, the validator and the derived item view.

Pure functions only, no I/O. The roadmap write verbs and the roadmap read
views both import this module, as ``testconfig set`` imports ``test_config``.
"""

from __future__ import annotations

import copy
import json
import re
from datetime import datetime, timezone
from typing import Any, Optional

from ..engine.executed import latest_sign_off

ROADMAP_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
DOC_NAME_RE = ROADMAP_SLUG_RE
LANE_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,31}$")
ITEM_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,31}$")
_SAFE_SLUG_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")

SCHEMA_VERSION = 1

ROADMAP_STATUSES = ("active", "archived")
HORIZONS = ("now", "next", "after", "later")
COLUMNS = ("landed", "now", "next", "after", "later")
SIZES = ("S", "M", "L", "XL")
STUB_STATUSES = ("idea", "startable", "waiting", "parked", "done")
ASK_STATUSES = ("open", "answered", "withdrawn")
ITEM_STATUSES = ("landed", "ready_to_run", "in_planning", "startable", "waiting", "idea", "parked")

TOP_KEYS = ("schema_version", "slug", "name", "summary", "status", "created_at", "updated_at", "lanes", "items", "asks")
ENGINE_TOP_KEYS = ("schema_version", "slug", "created_at", "updated_at")
LANE_KEYS = ("id", "name", "subtitle")
ITEM_KEYS = (
    "id", "title", "lane", "horizon", "order", "size", "note", "brief",
    "depends_on", "soft_depends_on", "feature", "stub_status",
)
ITEM_OPTIONAL_TEXT = ("size", "note", "brief")
ASK_KEYS = ("id", "title", "detail", "recommendation", "items", "status", "answer", "opened_at", "closed_at")

LIMITS = {
    "name": 80, "summary": 200,
    "lane.name": 60, "lane.subtitle": 120,
    "item.title": 100, "item.note": 120, "item.brief": 4000,
    "ask.title": 200, "ask.detail": 2000, "ask.recommendation": 1000, "ask.answer": 2000,
}
ORDER_MIN, ORDER_MAX = 0, 9999

IGNORED_INPUT_TOP_KEYS = (
    "epic", "slug", "schema_version", "created_at", "updated_at", "last_activity_at", "token",
    "horizons", "columns", "counts", "latest_log", "log_count", "documents", "issues",
)
DROPPED_LANE_KEYS = ("index",)
DROPPED_ITEM_KEYS = (
    "status", "column", "cell_index", "blocked_by", "open_asks",
    "feature_name", "feature_status", "feature_size", "latest_run", "factory_run",
)
IGNORED_ASK_KEYS = ("opened_at", "closed_at")
INPUT_TOP_KEYS = ("name", "summary", "status", "lanes", "items", "asks")

NEWER_SCHEMA_MESSAGE = "written by a newer cfab; update cfab on this machine"


def is_roadmap_slug(value: Any) -> bool:
    """fullmatch, not match: `$` also matches before a final newline."""
    return isinstance(value, str) and bool(ROADMAP_SLUG_RE.fullmatch(value))


def is_doc_name(value: Any) -> bool:
    return isinstance(value, str) and bool(DOC_NAME_RE.fullmatch(value))


def is_lane_id(value: Any) -> bool:
    return isinstance(value, str) and bool(LANE_ID_RE.fullmatch(value))


def is_item_id(value: Any) -> bool:
    return isinstance(value, str) and bool(ITEM_ID_RE.fullmatch(value)) and ".." not in value


def safe_epic(value: Any) -> bool:
    """An epic argument that may be joined into a path; anything else is an unknown epic."""
    return isinstance(value, str) and bool(_SAFE_SLUG_RE.fullmatch(value)) and ".." not in value


def problem(path: str, reason: str, message: str, cycle: Optional[list[str]] = None) -> dict[str, Any]:
    entry: dict[str, Any] = {"path": path, "reason": reason, "message": message}
    if cycle is not None:
        entry["cycle"] = cycle
    return entry


def encode(doc: Any) -> bytes:
    return (json.dumps(doc, indent=2, default=str) + "\n").encode("utf-8")


def parse_stored(data: bytes) -> tuple[Optional[dict[str, Any]], list[dict[str, Any]]]:
    """The stored document parsed from its bytes, or an ``unreadable`` problem."""
    try:
        doc = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        return None, [problem("", "unreadable", f"not UTF-8 JSON: {exc}")]
    if not isinstance(doc, dict):
        return None, [problem("", "unreadable", f"not a JSON object but {type(doc).__name__}")]
    return doc, []


def is_newer_schema(doc: Any) -> bool:
    version = doc.get("schema_version") if isinstance(doc, dict) else None
    return isinstance(version, int) and not isinstance(version, bool) and version > SCHEMA_VERSION


def canonical_lane(lane: dict[str, Any]) -> dict[str, Any]:
    return {"id": lane.get("id"), "name": lane.get("name"), "subtitle": lane.get("subtitle")}


def canonical_item(item: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {key: item.get(key) for key in ("id", "title", "lane", "horizon", "order")}
    for key in ITEM_OPTIONAL_TEXT:
        if item.get(key) is not None:
            out[key] = item[key]
    out["depends_on"] = list(item.get("depends_on") or [])
    out["soft_depends_on"] = list(item.get("soft_depends_on") or [])
    if item.get("feature") is not None:
        out["feature"] = item["feature"]
    if item.get("stub_status") is not None:
        out["stub_status"] = item["stub_status"]
    return out


def canonical_ask(ask: dict[str, Any]) -> dict[str, Any]:
    out = {key: ask.get(key) for key in ASK_KEYS}
    out["items"] = list(ask.get("items") or [])
    return out


def canonical(doc: dict[str, Any]) -> dict[str, Any]:
    out = {key: doc.get(key) for key in TOP_KEYS[:7]}
    out["lanes"] = [canonical_lane(lane) for lane in doc.get("lanes") or []]
    out["items"] = [canonical_item(item) for item in doc.get("items") or []]
    out["asks"] = [canonical_ask(ask) for ask in doc.get("asks") or []]
    return out


def _resolver(items: Any) -> dict[str, str]:
    """Lower-cased item id to its stored spelling; ask ids never resolve."""
    resolved: dict[str, str] = {}
    if not isinstance(items, list):
        return resolved
    for item in items:
        if isinstance(item, dict) and isinstance(item.get("id"), str):
            resolved.setdefault(item["id"].lower(), item["id"])
    return resolved


def resolve_reference(resolver: dict[str, str], value: Any) -> Optional[str]:
    return resolver.get(value.lower()) if isinstance(value, str) else None


def normalize_input(raw: dict[str, Any], *, slug: Optional[str] = None) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """An input document in stored shape, minus engine fields, with references in stored spelling."""
    problems: list[dict[str, Any]] = []
    out: dict[str, Any] = {}
    input_slug = raw.get("slug")
    if slug is not None and input_slug is not None and input_slug != slug:
        problems.append(problem("slug", "slug_mismatch", f"slug {input_slug!r} is not the roadmap {slug!r}"))
    for key, value in raw.items():
        if key in IGNORED_INPUT_TOP_KEYS:
            continue
        if key not in INPUT_TOP_KEYS:
            problems.append(problem(key, "unknown_field", f"unknown key {key!r}"))
            continue
        if value is None and key == "summary":
            continue
        out[key] = value
    if isinstance(out.get("lanes"), list):
        out["lanes"] = [_normalize_entry(lane, f"lanes[{i}]", LANE_KEYS, DROPPED_LANE_KEYS, problems)
                        for i, lane in enumerate(out["lanes"])]
    if isinstance(out.get("items"), list):
        out["items"] = [_normalize_entry(item, f"items[{i}]", ITEM_KEYS, DROPPED_ITEM_KEYS, problems)
                        for i, item in enumerate(out["items"])]
    if isinstance(out.get("asks"), list):
        out["asks"] = [_normalize_entry(ask, f"asks[{i}]", ASK_KEYS, IGNORED_ASK_KEYS, problems)
                       for i, ask in enumerate(out["asks"])]
    _respell_references(out)
    return out, problems


def _normalize_entry(entry: Any, path: str, keys: tuple[str, ...], dropped: tuple[str, ...],
                     problems: list[dict[str, Any]]) -> Any:
    if not isinstance(entry, dict):
        return entry
    out: dict[str, Any] = {}
    for key, value in entry.items():
        if key in dropped:
            continue
        if key not in keys:
            problems.append(problem(f"{path}.{key}", "unknown_field", f"unknown key {key!r}"))
            continue
        if value is None:
            continue
        out[key] = value
    return out


def _respell_references(doc: dict[str, Any]) -> None:
    resolver = _resolver(doc.get("items"))
    for item in doc.get("items") or []:
        if not isinstance(item, dict):
            continue
        for key in ("depends_on", "soft_depends_on"):
            if isinstance(item.get(key), list):
                item[key] = [resolve_reference(resolver, ref) or ref for ref in item[key]]
    for ask in doc.get("asks") or []:
        if isinstance(ask, dict) and isinstance(ask.get("items"), list):
            ask["items"] = [resolve_reference(resolver, ref) or ref for ref in ask["items"]]


class _Checker:
    def __init__(self, doc: dict[str, Any], slug: Optional[str], stored: bool, features: Optional[set[str]]):
        self.doc = doc
        self.slug = slug
        self.stored = stored
        self.features = features
        self.problems: list[dict[str, Any]] = []

    def add(self, path: str, reason: str, message: str, cycle: Optional[list[str]] = None) -> None:
        self.problems.append(problem(path, reason, message, cycle))

    def unknown_keys(self, entry: dict[str, Any], keys: tuple[str, ...], prefix: str) -> None:
        for key in entry:
            if key not in keys:
                self.add(f"{prefix}{key}", "unknown_field", f"unknown key {key!r}")

    def text(self, entry: dict[str, Any], key: str, path: str, limit: int, *, required: bool,
             one_line: bool = False) -> None:
        value = entry.get(key)
        if value is None:
            if required:
                self.add(path, "missing_field", f"{key} is required")
            return
        if not isinstance(value, str):
            self.add(path, "bad_type", f"{key} must be a string")
            return
        if required and not value.strip():
            self.add(path, "missing_field", f"{key} must not be empty")
            return
        if len(value) > limit:
            self.add(path, "too_long", f"{key} is {len(value)} characters; the limit is {limit}")
        if one_line and ("\n" in value or "\r" in value):
            self.add(path, "multiline", f"{key} must be one line")

    def engine_text(self, entry: dict[str, Any], key: str, path: str, *, nullable: bool = False) -> None:
        value = entry.get(key)
        if value is None:
            if self.stored and not (nullable and key in entry):
                self.add(path, "missing_field", f"{key} is required")
            return
        if not isinstance(value, str):
            self.add(path, "bad_type", f"{key} must be a string")

    def run(self) -> list[dict[str, Any]]:
        doc = self.doc
        self.top()
        lanes = doc.get("lanes") if isinstance(doc.get("lanes"), list) else []
        items = doc.get("items") if isinstance(doc.get("items"), list) else []
        asks = doc.get("asks") if isinstance(doc.get("asks"), list) else []
        lane_ids = self.lanes(lanes)
        for index, item in enumerate(items):
            self.item(index, item, lane_ids)
        for index, ask in enumerate(asks):
            self.ask(index, ask)
        self.duplicate_ids(items, asks)
        resolver = _resolver(items)
        self.references(items, asks, resolver)
        self.cycles(items, resolver)
        self.feature_links(items)
        return self.problems

    def top(self) -> None:
        doc = self.doc
        self.unknown_keys(doc, TOP_KEYS, "")
        if self.stored:
            version = doc.get("schema_version")
            if version is None:
                self.add("schema_version", "missing_field", "schema_version is required")
            elif not isinstance(version, int) or isinstance(version, bool):
                self.add("schema_version", "bad_type", "schema_version must be an integer")
            elif version > SCHEMA_VERSION:
                self.add("schema_version", "newer_schema", NEWER_SCHEMA_MESSAGE)
            stored_slug = doc.get("slug")
            if stored_slug is None:
                self.add("slug", "missing_field", "slug is required")
            elif not isinstance(stored_slug, str):
                self.add("slug", "bad_type", "slug must be a string")
            elif self.slug is not None and stored_slug != self.slug:
                self.add("slug", "slug_mismatch", f"slug {stored_slug!r} is not the folder {self.slug!r}")
        self.text(doc, "name", "name", LIMITS["name"], required=True)
        self.text(doc, "summary", "summary", LIMITS["summary"], required=False)
        status = doc.get("status")
        if status is None:
            self.add("status", "missing_field", "status is required")
        elif not isinstance(status, str):
            self.add("status", "bad_type", "status must be a string")
        elif status not in ROADMAP_STATUSES:
            self.add("status", "bad_status", f"status {status!r} is not one of {', '.join(ROADMAP_STATUSES)}")
        if self.stored:
            for key in ("created_at", "updated_at"):
                self.engine_text(doc, key, key)
        for key in ("lanes", "items", "asks"):
            value = doc.get(key)
            if value is None:
                self.add(key, "missing_field", f"{key} is required")
            elif not isinstance(value, list):
                self.add(key, "bad_type", f"{key} must be a list")

    def lanes(self, lanes: list[Any]) -> set[str]:
        seen: set[str] = set()
        for index, lane in enumerate(lanes):
            path = f"lanes[{index}]"
            if not isinstance(lane, dict):
                self.add(path, "bad_type", "a lane must be an object")
                continue
            self.unknown_keys(lane, LANE_KEYS, f"{path}.")
            lane_id = lane.get("id")
            if lane_id is None or lane_id == "":
                self.add(f"{path}.id", "missing_field", "id is required")
            elif not isinstance(lane_id, str):
                self.add(f"{path}.id", "bad_type", "id must be a string")
            else:
                if not is_lane_id(lane_id):
                    self.add(f"{path}.id", "bad_id", f"lane id {lane_id!r} fails ^[a-z0-9][a-z0-9-]{{0,31}}$")
                if lane_id in seen:
                    self.add(f"{path}.id", "duplicate_lane", f"lane {lane_id!r} appears twice")
                seen.add(lane_id)
            self.text(lane, "name", f"{path}.name", LIMITS["lane.name"], required=True)
            self.text(lane, "subtitle", f"{path}.subtitle", LIMITS["lane.subtitle"], required=False)
        return seen

    def item(self, index: int, item: Any, lane_ids: set[str]) -> None:
        path = f"items[{index}]"
        if not isinstance(item, dict):
            self.add(path, "bad_type", "an item must be an object")
            return
        self.unknown_keys(item, ITEM_KEYS, f"{path}.")
        self.entry_id(item, path, "item")
        self.text(item, "title", f"{path}.title", LIMITS["item.title"], required=True)
        lane = item.get("lane")
        if lane is None or lane == "":
            self.add(f"{path}.lane", "missing_field", "lane is required")
        elif not isinstance(lane, str):
            self.add(f"{path}.lane", "bad_type", "lane must be a string")
        elif lane not in lane_ids:
            self.add(f"{path}.lane", "unknown_lane", f"lane {lane!r} is not a lane of this roadmap")
        horizon = item.get("horizon")
        if horizon is None or horizon == "":
            self.add(f"{path}.horizon", "missing_field", "horizon is required")
        elif not isinstance(horizon, str):
            self.add(f"{path}.horizon", "bad_type", "horizon must be a string")
        elif horizon not in HORIZONS:
            self.add(f"{path}.horizon", "bad_horizon", f"horizon {horizon!r} is not one of {', '.join(HORIZONS)}")
        order = item.get("order")
        if order is None:
            self.add(f"{path}.order", "missing_field", "order is required")
        elif not isinstance(order, int) or isinstance(order, bool):
            self.add(f"{path}.order", "bad_type", "order must be an integer")
        elif not ORDER_MIN <= order <= ORDER_MAX:
            self.add(f"{path}.order", "out_of_range", f"order {order} is outside {ORDER_MIN} to {ORDER_MAX}")
        size = item.get("size")
        if size is not None:
            if not isinstance(size, str):
                self.add(f"{path}.size", "bad_type", "size must be a string")
            elif size not in SIZES:
                self.add(f"{path}.size", "bad_size", f"size {size!r} is not one of {', '.join(SIZES)}")
        self.text(item, "note", f"{path}.note", LIMITS["item.note"], required=False, one_line=True)
        self.text(item, "brief", f"{path}.brief", LIMITS["item.brief"], required=False)
        for key in ("depends_on", "soft_depends_on"):
            value = item.get(key)
            if value is None:
                if self.stored:
                    self.add(f"{path}.{key}", "missing_field", f"{key} is required")
            elif not isinstance(value, list):
                self.add(f"{path}.{key}", "bad_type", f"{key} must be a list")
            else:
                for ref_index, ref in enumerate(value):
                    if not isinstance(ref, str):
                        self.add(f"{path}.{key}[{ref_index}]", "bad_type", "a reference must be a string")
        feature = item.get("feature")
        if feature is not None:
            if not isinstance(feature, str):
                self.add(f"{path}.feature", "bad_type", "feature must be a string")
            elif not safe_epic(feature):
                self.add(f"{path}.feature", "bad_id", f"feature {feature!r} is not a feature slug")
        stub_status = item.get("stub_status")
        if stub_status is not None:
            if not isinstance(stub_status, str):
                self.add(f"{path}.stub_status", "bad_type", "stub_status must be a string")
            elif stub_status not in STUB_STATUSES:
                self.add(f"{path}.stub_status", "bad_stub_status",
                         f"stub_status {stub_status!r} is not one of {', '.join(STUB_STATUSES)}")
        if feature is None and stub_status is None:
            self.add(path, "stub_status_required", "an item needs a feature or a stub_status")
        elif feature is not None and stub_status is not None:
            self.add(f"{path}.stub_status", "stub_status_on_linked_item", "a linked item has no stub_status")
        elif stub_status == "done" and not (isinstance(item.get("note"), str) and item["note"].strip()):
            self.add(f"{path}.note", "done_note_required", "a done stub needs a note saying what landed")

    def entry_id(self, entry: dict[str, Any], path: str, kind: str) -> None:
        entry_id = entry.get("id")
        if entry_id is None or entry_id == "":
            self.add(f"{path}.id", "missing_field", "id is required")
        elif not isinstance(entry_id, str):
            self.add(f"{path}.id", "bad_type", "id must be a string")
        elif not is_item_id(entry_id):
            self.add(f"{path}.id", "bad_id", f"{kind} id {entry_id!r} fails ^[A-Za-z0-9][A-Za-z0-9._-]{{0,31}}$")

    def ask(self, index: int, ask: Any) -> None:
        path = f"asks[{index}]"
        if not isinstance(ask, dict):
            self.add(path, "bad_type", "an ask must be an object")
            return
        self.unknown_keys(ask, ASK_KEYS, f"{path}.")
        self.entry_id(ask, path, "ask")
        self.text(ask, "title", f"{path}.title", LIMITS["ask.title"], required=True)
        self.text(ask, "detail", f"{path}.detail", LIMITS["ask.detail"], required=False)
        self.text(ask, "recommendation", f"{path}.recommendation", LIMITS["ask.recommendation"], required=False)
        items = ask.get("items")
        if items is None:
            if self.stored:
                self.add(f"{path}.items", "missing_field", "items is required")
        elif not isinstance(items, list):
            self.add(f"{path}.items", "bad_type", "items must be a list")
        else:
            for ref_index, ref in enumerate(items):
                if not isinstance(ref, str):
                    self.add(f"{path}.items[{ref_index}]", "bad_type", "a reference must be a string")
        status = ask.get("status")
        if status is None:
            self.add(f"{path}.status", "missing_field", "status is required")
        elif not isinstance(status, str):
            self.add(f"{path}.status", "bad_type", "status must be a string")
        elif status not in ASK_STATUSES:
            self.add(f"{path}.status", "bad_status", f"ask status {status!r} is not one of {', '.join(ASK_STATUSES)}")
        self.text(ask, "answer", f"{path}.answer", LIMITS["ask.answer"], required=False)
        if self.stored:
            self.engine_text(ask, "opened_at", f"{path}.opened_at")
            self.engine_text(ask, "closed_at", f"{path}.closed_at", nullable=True)

    def duplicate_ids(self, items: list[Any], asks: list[Any]) -> None:
        seen: set[str] = set()
        for kind, entries in (("items", items), ("asks", asks)):
            for index, entry in enumerate(entries):
                entry_id = entry.get("id") if isinstance(entry, dict) else None
                if not isinstance(entry_id, str) or not entry_id:
                    continue
                if entry_id.lower() in seen:
                    self.add(f"{kind}[{index}].id", "duplicate_id",
                             f"id {entry_id!r} is used twice (ids compare ignoring case)")
                seen.add(entry_id.lower())

    def references(self, items: list[Any], asks: list[Any], resolver: dict[str, str]) -> None:
        for index, item in enumerate(items):
            if not isinstance(item, dict):
                continue
            own = item.get("id").lower() if isinstance(item.get("id"), str) else None
            hard: set[str] = set()
            for key in ("depends_on", "soft_depends_on"):
                refs = item.get(key)
                if not isinstance(refs, list):
                    continue
                seen: set[str] = set()
                for ref_index, ref in enumerate(refs):
                    if not isinstance(ref, str):
                        continue
                    ref_path = f"items[{index}].{key}[{ref_index}]"
                    lowered = ref.lower()
                    if lowered in seen:
                        self.add(ref_path, "duplicate_reference", f"{ref!r} appears twice in {key}")
                        continue
                    seen.add(lowered)
                    if own is not None and lowered == own:
                        self.add(ref_path, "self_dependency", f"item {item['id']!r} names itself")
                    elif lowered not in resolver:
                        self.add(ref_path, "unknown_item", f"{ref!r} names no item")
                    elif key == "soft_depends_on" and lowered in hard:
                        self.add(ref_path, "hard_and_soft", f"{ref!r} is both a hard and a soft dependency")
                if key == "depends_on":
                    hard = seen
        for index, ask in enumerate(asks):
            if not isinstance(ask, dict) or not isinstance(ask.get("items"), list):
                continue
            seen = set()
            for ref_index, ref in enumerate(ask["items"]):
                if not isinstance(ref, str):
                    continue
                ref_path = f"asks[{index}].items[{ref_index}]"
                if ref.lower() in seen:
                    self.add(ref_path, "duplicate_reference", f"{ref!r} appears twice in items")
                    continue
                seen.add(ref.lower())
                if ref.lower() not in resolver:
                    self.add(ref_path, "unknown_item", f"{ref!r} names no item")

    def cycles(self, items: list[Any], resolver: dict[str, str]) -> None:
        position: dict[str, int] = {}
        edges: dict[str, list[str]] = {}
        for index, item in enumerate(items):
            if isinstance(item, dict) and isinstance(item.get("id"), str):
                position.setdefault(item["id"], index)
        for index, item in enumerate(items):
            if not isinstance(item, dict) or not isinstance(item.get("id"), str) or position.get(item["id"]) != index:
                continue
            refs = item.get("depends_on")
            targets: list[str] = []
            if isinstance(refs, list):
                for ref in refs:
                    target = resolve_reference(resolver, ref)
                    if target is not None and target != item["id"] and target not in targets:
                        targets.append(target)
            edges[item["id"]] = targets
        for cycle in find_cycles(list(edges), edges):
            first = min(cycle, key=lambda node: position[node])
            start = cycle.index(first)
            ordered = cycle[start:] + cycle[:start]
            self.add(f"items[{position[first]}].depends_on", "dependency_cycle",
                     f"hard dependency cycle: {' -> '.join(ordered + [first])}", cycle=ordered)

    def feature_links(self, items: list[Any]) -> None:
        linked: set[str] = set()
        for index, item in enumerate(items):
            feature = item.get("feature") if isinstance(item, dict) else None
            if not isinstance(feature, str) or not feature:
                continue
            if self.features is not None and feature not in self.features:
                self.add(f"items[{index}].feature", "unknown_feature", f"feature {feature!r} does not exist in this epic")
            if feature in linked:
                self.add(f"items[{index}].feature", "feature_linked_twice", f"feature {feature!r} is linked by two items")
            linked.add(feature)


def find_cycles(nodes: list[str], edges: dict[str, list[str]]) -> list[list[str]]:
    """Each cycle found by a depth-first search in node order, once per node set."""
    state: dict[str, int] = {}
    found: list[list[str]] = []
    seen_sets: set[frozenset[str]] = set()

    def visit(node: str, stack: list[str]) -> None:
        state[node] = 1
        stack.append(node)
        for target in edges.get(node, []):
            if state.get(target) == 1:
                cycle = stack[stack.index(target):]
                key = frozenset(cycle)
                if key not in seen_sets:
                    seen_sets.add(key)
                    found.append(list(cycle))
            elif state.get(target) is None:
                visit(target, stack)
        stack.pop()
        state[node] = 2

    for node in nodes:
        if state.get(node) is None:
            visit(node, [])
    return found


def validate_roadmap(doc: Any, *, slug: Optional[str] = None, stored: bool = True,
                     features: Optional[set[str]] = None) -> list[dict[str, Any]]:
    """Every problem of a roadmap document, in check order; the document is not changed."""
    if not isinstance(doc, dict):
        return [problem("", "unreadable", f"not a JSON object but {type(doc).__name__}")]
    return _Checker(copy.deepcopy(doc), slug, stored, features).run()


def validate_bytes(data: bytes, *, slug: Optional[str] = None,
                   features: Optional[set[str]] = None) -> tuple[Optional[dict[str, Any]], list[dict[str, Any]]]:
    doc, problems = parse_stored(data)
    if doc is None:
        return None, problems
    return doc, validate_roadmap(doc, slug=slug, stored=True, features=features)


def parsed_time(value: Any) -> Optional[datetime]:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def says_none(hand_off: str) -> bool:
    """Whether a review's hand-off text says that it asks for nothing."""
    return hand_off.strip() == "(none)"


def doc_title(name: str, body: str) -> str:
    for line in body.splitlines():
        if line.startswith("# "):
            return line[2:].strip()
    return name


def item_status(item: dict[str, Any], feature: Optional[dict[str, Any]]) -> str:
    """The derived status of one item; the first matching row wins."""
    if item.get("feature") is None:
        stub_status = item.get("stub_status")
        return "landed" if stub_status == "done" else str(stub_status)
    if not isinstance(feature, dict):
        return "idea"
    status = feature.get("status")
    if status == "executed":
        return "landed"
    if status == "archived":
        return "parked"
    if status == "complete" or (feature.get("type") == "dev_frd" and _dev_frd_fully_planned(feature)):
        return "ready_to_run"
    return "in_planning"


def _dev_frd_fully_planned(feature: dict[str, Any]) -> bool:
    plans = [p for p in feature.get("plans") or [] if isinstance(p, dict)]
    if not plans:
        return False
    planned = {p.get("rd_slug") for p in plans}
    return all(isinstance(rd, dict) and rd.get("slug") in planned for rd in feature.get("rds") or [])


def latest_run(feature: Optional[dict[str, Any]]) -> Optional[dict[str, Any]]:
    """The run with the greatest parsed start, else completion; missing times sort first, ties go to the later entry."""
    if not isinstance(feature, dict):
        return None
    floor = datetime.min.replace(tzinfo=timezone.utc)
    chosen: Optional[dict[str, Any]] = None
    chosen_key = floor
    for entry in feature.get("factory_runs") or []:
        if not isinstance(entry, dict):
            continue
        key = parsed_time(entry.get("started_at")) or parsed_time(entry.get("completed_at")) or floor
        if chosen is None or key >= chosen_key:
            chosen, chosen_key = entry, key
    if chosen is None:
        return None
    sign_off = latest_sign_off(chosen)
    return {
        "run_id": chosen.get("run_id"),
        "plan_slug": chosen.get("plan_slug"),
        "status": chosen.get("status"),
        "qc_status": chosen.get("qc_status"),
        "triage_status": chosen.get("triage_status"),
        "test_status": chosen.get("test_status"),
        "completed_at": chosen.get("completed_at"),
        "sign_off": {"outcome": sign_off.get("outcome"), "signed_at": sign_off.get("signed_at")} if sign_off else None,
    }


def factory_run(run: Optional[dict[str, Any]]) -> Optional[dict[str, Any]]:
    if not isinstance(run, dict):
        return None
    return {key: run.get(key) for key in ("run_id", "status", "phase", "started_at")}


def derive_items(doc: dict[str, Any], features: dict[str, Optional[dict[str, Any]]],
                 active_runs: Optional[dict[str, dict[str, Any]]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Each stored item with its derived fields, plus the missing-feature issues."""
    items = [entry for entry in doc.get("items") or [] if isinstance(entry, dict)]
    issues: list[dict[str, Any]] = []
    statuses: dict[str, str] = {}
    for entry in items:
        slug = entry.get("feature")
        feature = features.get(slug) if slug is not None else None
        if slug is not None and not isinstance(feature, dict):
            issues.append({"item": entry.get("id"), "reason": "missing_feature"})
        statuses[str(entry.get("id"))] = item_status(entry, feature)
    columns = {str(e.get("id")): "landed" if statuses[str(e.get("id"))] == "landed" else e.get("horizon") for e in items}
    cells: dict[tuple[Any, Any], list[dict[str, Any]]] = {}
    for entry in items:
        cells.setdefault((entry.get("lane"), columns[str(entry.get("id"))]), []).append(entry)
    cell_index: dict[str, int] = {}
    for members in cells.values():
        ranked = sorted(members, key=lambda e: (e.get("order") if isinstance(e.get("order"), int) else 0, str(e.get("id"))))
        for position, entry in enumerate(ranked):
            cell_index[str(entry.get("id"))] = position
    resolver = _resolver(items)
    status_by_lower = {key.lower(): value for key, value in statuses.items()}
    asks = [a for a in doc.get("asks") or [] if isinstance(a, dict)]
    out: list[dict[str, Any]] = []
    for entry in items:
        item_id = str(entry.get("id"))
        slug = entry.get("feature")
        feature = features.get(slug) if slug is not None else None
        feature = feature if isinstance(feature, dict) else None
        blocked_by = []
        for ref in entry.get("depends_on") or []:
            target = resolve_reference(resolver, ref)
            if target is not None and status_by_lower.get(target.lower()) != "landed":
                blocked_by.append(target)
        open_asks = [
            a.get("id") for a in asks
            if a.get("status") == "open" and any(isinstance(r, str) and r.lower() == item_id.lower() for r in a.get("items") or [])
        ]
        run = (active_runs or {}).get(slug) if slug is not None else None
        out.append({
            "id": entry.get("id"),
            "title": entry.get("title"),
            "lane": entry.get("lane"),
            "horizon": entry.get("horizon"),
            "order": entry.get("order"),
            "size": entry.get("size"),
            "note": entry.get("note"),
            "brief": entry.get("brief"),
            "depends_on": list(entry.get("depends_on") or []),
            "soft_depends_on": list(entry.get("soft_depends_on") or []),
            "feature": slug,
            "stub_status": None if slug is not None else entry.get("stub_status"),
            "status": statuses[item_id],
            "column": columns[item_id],
            "cell_index": cell_index[item_id],
            "blocked_by": blocked_by,
            "open_asks": open_asks,
            "feature_name": feature.get("name") if feature else None,
            "feature_status": feature.get("status") if feature else None,
            "feature_size": feature.get("size") if feature else None,
            "latest_run": latest_run(feature),
            "factory_run": factory_run(run),
        })
    return out, issues


def counts(items: list[dict[str, Any]], doc: dict[str, Any], documents: int) -> dict[str, Any]:
    by_status = {status: 0 for status in ITEM_STATUSES}
    by_column = {column: 0 for column in COLUMNS}
    for entry in items:
        if entry.get("status") in by_status:
            by_status[entry["status"]] += 1
        if entry.get("column") in by_column:
            by_column[entry["column"]] += 1
    open_asks = sum(1 for a in doc.get("asks") or [] if isinstance(a, dict) and a.get("status") == "open")
    return {"items": len(items), "by_status": by_status, "by_column": by_column, "open_asks": open_asks,
            "documents": documents}


def status_snapshot(items: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {entry["id"]: {"status": entry.get("status"), "feature_status": entry.get("feature_status")} for entry in items}


LOG_ENTRY_KEYS = ("seq", "at", "by", "summary", "changes", "items", "docs", "absorbed", "status_snapshot")
LOG_INPUT_KEYS = ("summary", "changes", "items", "docs", "absorbed", "by")
LOG_LIMITS = {"summary": 200, "change": 300, "changes": 100, "item": 32, "by": 60}
DEFAULT_LOG_BY = "cfab-planner"


def _one_line(problems: list[dict[str, Any]], value: Any, path: str, limit: int, *, required: bool) -> None:
    if value is None or (isinstance(value, str) and not value.strip() and required):
        if required:
            problems.append(problem(path, "missing_field", f"{path} is required"))
        return
    if not isinstance(value, str):
        problems.append(problem(path, "bad_type", f"{path} must be a string"))
        return
    if len(value) > limit:
        problems.append(problem(path, "too_long", f"{path} is {len(value)} characters; the limit is {limit}"))
    if "\n" in value or "\r" in value:
        problems.append(problem(path, "multiline", f"{path} must be one line"))


def _string_list(problems: list[dict[str, Any]], value: Any, path: str) -> list[Any]:
    if value is None:
        return []
    if not isinstance(value, list):
        problems.append(problem(path, "bad_type", f"{path} must be a list"))
        return []
    return value


def validate_log_input(raw: dict[str, Any]) -> list[dict[str, Any]]:
    """Every problem of a log entry given as input."""
    from .run_reader import _RUN_ID_RE

    problems: list[dict[str, Any]] = []
    for key in raw:
        if key not in LOG_INPUT_KEYS:
            problems.append(problem(key, "unknown_field", f"unknown key {key!r}"))
    _one_line(problems, raw.get("summary"), "summary", LOG_LIMITS["summary"], required=True)
    changes = _string_list(problems, raw.get("changes"), "changes")
    if len(changes) > LOG_LIMITS["changes"]:
        problems.append(problem("changes", "too_long", f"{len(changes)} changes; the limit is {LOG_LIMITS['changes']}"))
    for index, change in enumerate(changes):
        if not isinstance(change, str):
            problems.append(problem(f"changes[{index}]", "bad_type", f"changes[{index}] must be a string"))
        else:
            _one_line(problems, change, f"changes[{index}]", LOG_LIMITS["change"], required=False)
    for index, entry in enumerate(_string_list(problems, raw.get("items"), "items")):
        path = f"items[{index}]"
        if not isinstance(entry, str):
            problems.append(problem(path, "bad_type", f"{path} must be a string"))
        elif len(entry) > LOG_LIMITS["item"]:
            problems.append(problem(path, "too_long", f"{path} is {len(entry)} characters; the limit is {LOG_LIMITS['item']}"))
    for index, name in enumerate(_string_list(problems, raw.get("docs"), "docs")):
        if not is_doc_name(name):
            problems.append(problem(f"docs[{index}]", "bad_name", f"document name {name!r} fails ^[a-z0-9][a-z0-9-]{{0,63}}$"))
    for index, entry in enumerate(_string_list(problems, raw.get("absorbed"), "absorbed")):
        path = f"absorbed[{index}]"
        if not isinstance(entry, dict):
            problems.append(problem(path, "bad_type", f"{path} must be an object"))
            continue
        for key in entry:
            if key not in ("run_id", "signed_at"):
                problems.append(problem(f"{path}.{key}", "unknown_field", f"unknown key {key!r}"))
        run_id = entry.get("run_id")
        if run_id is None:
            problems.append(problem(f"{path}.run_id", "missing_field", "run_id is required"))
        elif not isinstance(run_id, str) or not _RUN_ID_RE.fullmatch(run_id):
            problems.append(problem(f"{path}.run_id", "bad_id", f"run_id {run_id!r} is not a run id"))
        signed_at = entry.get("signed_at")
        if not isinstance(signed_at, str) or not signed_at:
            reason = "missing_field" if signed_at is None or signed_at == "" else "bad_type"
            problems.append(problem(f"{path}.signed_at", reason, "signed_at must be a non-empty string"))
    if "by" in raw:
        _one_line(problems, raw.get("by"), "by", LOG_LIMITS["by"], required=True)
    return problems


def log_entry(seq: int, at: str, *, summary: str, by: str = DEFAULT_LOG_BY, changes: Optional[list[str]] = None,
              items: Optional[list[str]] = None, docs: Optional[list[str]] = None,
              absorbed: Optional[list[dict[str, Any]]] = None,
              snapshot: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    return {
        "seq": seq,
        "at": at,
        "by": by,
        "summary": summary,
        "changes": list(changes or []),
        "items": list(items or []),
        "docs": list(docs or []),
        "absorbed": [{"run_id": a.get("run_id"), "signed_at": a.get("signed_at")} for a in absorbed or []],
        "status_snapshot": dict(snapshot or {}),
    }


def parse_log(data: bytes) -> Optional[dict[str, Any]]:
    """The parsed log, or None when it is not an object holding an ``entries`` list."""
    try:
        log = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return None
    if not isinstance(log, dict) or not isinstance(log.get("entries"), list):
        return None
    return log


def next_seq(entries: list[Any]) -> int:
    seqs = [e.get("seq") for e in entries if isinstance(e, dict)]
    numbers = [s for s in seqs if isinstance(s, int) and not isinstance(s, bool)]
    return max(numbers, default=0) + 1


def linked_slugs(doc: dict[str, Any]) -> list[str]:
    """The linked feature slugs that are safe to join into a path, in item order."""
    slugs: list[str] = []
    for entry in doc.get("items") or []:
        slug = entry.get("feature") if isinstance(entry, dict) else None
        if safe_epic(slug) and slug not in slugs:
            slugs.append(slug)
    return slugs
