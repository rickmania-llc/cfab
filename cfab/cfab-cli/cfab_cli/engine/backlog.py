"""Storage, state transitions, joining, and validation for project backlogs."""

from __future__ import annotations

import copy
import json
import re
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..io.json_ops import read_json_optional
from ..validation.errors import PreconditionError, ValidationError
from .bundle import is_safe_id
from .hooks import now_utc
from .transaction import Transaction, shared_advisory_lock

SCHEMA_VERSION = 1
NEWER_SCHEMA_MESSAGE = "Update cfab on this machine"

TYPES: tuple[str, ...] = ("bug", "fix", "vulnerability")
IMPACTS: tuple[str, ...] = ("critical", "high", "medium", "low")
IMPACT_RANK: dict[str, int] = {name: idx for idx, name in enumerate(IMPACTS)}
STATES: tuple[str, ...] = ("open", "planned", "fixed", "dismissed")
HISTORY_ACTIONS: tuple[str, ...] = (
    "filed",
    "seen",
    "changed",
    "planned",
    "closed",
    "dismissed",
    "reopened",
    "checked",
    "merged",
    "unmerged",
)
SOURCE_KINDS: tuple[str, ...] = ("run", "review", "roadmap", "person")
HOW_VALUES: tuple[str, ...] = ("filed", "known", "like")
CHECKS: tuple[str, ...] = ("lint", "type_check", "unit_tests")
CHECK_RESULTS: tuple[str, ...] = ("still_there", "moved", "gone", "impact_changed", "unclear")

UID_RE = re.compile(r"^[0-9a-f]{32}$")
HEX_SHA_RE = re.compile(r"^[0-9a-fA-F]{4,40}$")
_ITEM_FILE_RE = re.compile(r"^[1-9][0-9]*\.json$")
_ASCII_POS_INT_RE = re.compile(r"^[1-9][0-9]*$")
_DRIVE_PREFIX_RE = re.compile(r"^[A-Za-z]:")


@dataclass
class LoadedBacklog:
    project_id: str
    meta: dict[str, Any] | None
    items: dict[int, dict[str, Any]]
    exists: bool


def empty_backlog_summary() -> dict[str, Any]:
    """Return the uniform post_cascade.backlog shape shared by every filing verb."""
    return {
        "filed": [],
        "seen_again": [],
        "reopened": [],
        "already_there": 0,
        "left_in_report": 0,
        "unchecked": 0,
        "maybe": [],
        "seen_higher": [],
        "still_dismissed": [],
        "skipped": [],
        "problem": None,
    }


def backlogs_root(cfab_dir: Path) -> Path:
    return cfab_dir / "backlogs"


def require_safe_project_id(project_id: str) -> str:
    """Reject project IDs that could escape the backlogs directory."""
    if not is_safe_id(project_id):
        raise PreconditionError(
            f"Unknown project '{project_id}'",
            details={"reason": "unknown_project", "project_id": project_id},
        )
    return project_id


def project_backlog_dir(cfab_dir: Path, project_id: str) -> Path:
    return backlogs_root(cfab_dir) / require_safe_project_id(project_id)


def backlog_meta_path(cfab_dir: Path, project_id: str) -> Path:
    return project_backlog_dir(cfab_dir, project_id) / "backlog.json"


def items_dir(cfab_dir: Path, project_id: str) -> Path:
    return project_backlog_dir(cfab_dir, project_id) / "items"


def item_path(cfab_dir: Path, project_id: str, number: int) -> Path:
    if isinstance(number, bool) or not isinstance(number, int) or number < 1:
        raise ValidationError(f"Invalid item number: {number!r}", details={"reason": "unknown_item"})
    return items_dir(cfab_dir, project_id) / f"{number}.json"


def item_name(project_id: str, number: int) -> str:
    return f"{project_id}-{number}"


def is_uid(value: str) -> bool:
    return isinstance(value, str) and bool(UID_RE.match(value))


def parse_item_ref(ref: str) -> tuple[str, int] | None:
    """Split '<project_id>-<number>' at the final hyphen, allowing hyphens and digits in project IDs."""
    if not isinstance(ref, str) or "-" not in ref:
        return None
    proj, num_str = ref.rsplit("-", 1)
    if not proj or not _ASCII_POS_INT_RE.fullmatch(num_str):
        return None
    if not is_safe_id(proj):
        return None
    return proj, int(num_str)


def new_uid() -> str:
    return uuid.uuid4().hex


def registered_project_ids(cfab_dir: Path) -> set[str]:
    """Return every project ID in knowledge/projects.json, archived included."""
    registry = read_json_optional(cfab_dir / "knowledge" / "projects.json")
    if not isinstance(registry, dict):
        return set()
    projects = registry.get("projects")
    if not isinstance(projects, list):
        return set()
    return {
        str(entry["id"])
        for entry in projects
        if isinstance(entry, dict) and isinstance(entry.get("id"), str) and entry["id"]
    }


def backlog_project_ids(cfab_dir: Path) -> list[str]:
    """Return project IDs that have a folder under backlogs/."""
    root = backlogs_root(cfab_dir)
    if not root.is_dir():
        return []
    return sorted(p.name for p in root.iterdir() if p.is_dir() and is_safe_id(p.name))


def project_exists_for_read(cfab_dir: Path, project_id: str) -> bool:
    if not is_safe_id(project_id):
        return False
    return project_id in registered_project_ids(cfab_dir) or project_backlog_dir(cfab_dir, project_id).is_dir()


def project_exists_for_add(cfab_dir: Path, project_id: str) -> bool:
    if not is_safe_id(project_id):
        return False
    return project_id in registered_project_ids(cfab_dir)


def _read_checked_json(path: Path) -> dict[str, Any]:
    """Read a backlog JSON file and fail on parse errors or newer schema versions."""
    try:
        raw = path.read_text(encoding="utf-8")
        data = json.loads(raw)
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        raise PreconditionError(
            f"Unreadable backlog file {path}: {exc}",
            details={"reason": "unreadable_backlog", "path": str(path)},
        ) from exc
    if not isinstance(data, dict):
        raise PreconditionError(
            f"Unreadable backlog file {path}: expected JSON object",
            details={"reason": "unreadable_backlog", "path": str(path)},
        )
    version = data.get("schema_version")
    if isinstance(version, int) and not isinstance(version, bool) and version > SCHEMA_VERSION:
        raise PreconditionError(
            f"{NEWER_SCHEMA_MESSAGE}: {path} uses schema_version {version}",
            details={"reason": "newer_backlog", "path": str(path), "schema_version": version},
        )
    return data


def read_backlog_unlocked(cfab_dir: Path, project_id: str) -> LoadedBacklog:
    """Read a backlog without its lock, for a scan whose findings are checked again under the lock."""
    bdir = project_backlog_dir(cfab_dir, project_id)
    if not bdir.is_dir():
        return LoadedBacklog(project_id=project_id, meta=None, items={}, exists=False)
    meta_file = bdir / "backlog.json"
    meta = _read_checked_json(meta_file) if meta_file.exists() else None
    items: dict[int, dict[str, Any]] = {}
    idir = bdir / "items"
    if idir.is_dir():
        for entry in sorted(idir.iterdir(), key=lambda p: p.name):
            if not entry.is_file() or not entry.name.endswith(".json"):
                continue
            if not _ITEM_FILE_RE.fullmatch(entry.name):
                raise PreconditionError(
                    f"Unreadable backlog file {entry}: invalid item filename",
                    details={"reason": "unreadable_backlog", "path": str(entry)},
                )
            items[int(entry.stem)] = _read_checked_json(entry)
    return LoadedBacklog(project_id=project_id, meta=meta, items=items, exists=True)


def load_backlog(cfab_dir: Path, project_id: str) -> LoadedBacklog:
    """Load one project's backlog without creating any directories or files."""
    bdir = project_backlog_dir(cfab_dir, project_id)
    if not bdir.is_dir():
        return LoadedBacklog(project_id=project_id, meta=None, items={}, exists=False)

    meta_file = bdir / "backlog.json"
    lock_file = meta_file.with_name(meta_file.name + ".lock")

    for attempt in range(3):
        with shared_advisory_lock(meta_file) as locked:
            try:
                loaded = read_backlog_unlocked(cfab_dir, project_id)
            except PreconditionError as exc:
                # A writer may have started between checking lock_file and reading during _atomic_flush.
                if not locked and attempt < 2 and isinstance(exc.__cause__, FileNotFoundError):
                    continue
                raise
            # If a writer created the lock file while we read unlocked, re-read under LOCK_SH.
            if not locked and lock_file.exists():
                continue
            return loaded

    raise PreconditionError(
        f"Backlog for project '{project_id}' kept changing while reading; run the command again",
        details={"reason": "unreadable_backlog", "project_id": project_id},
    )


def allocate_next_number(meta: dict[str, Any] | None, items: dict[int, dict[str, Any]]) -> int:
    """Choose the next safe item number above both meta.next_number and existing files."""
    meta_next = 1
    if isinstance(meta, dict):
        raw_next = meta.get("next_number")
        if isinstance(raw_next, int) and not isinstance(raw_next, bool) and raw_next >= 1:
            meta_next = raw_next
    highest = max(items.keys(), default=0)
    return max(meta_next, highest + 1)


def default_meta(project_id: str, next_number: int, now: str) -> dict[str, Any]:
    return {
        "schema_version": SCHEMA_VERSION,
        "project_id": project_id,
        "next_number": next_number,
        "updated_at": now,
    }


def normalize_place(place: dict[str, Any] | None) -> dict[str, Any]:
    """Normalize a place dict while keeping any unknown keys present on it."""
    if place is None:
        return {"path": None, "line": None, "symbol": None, "commit": None}
    out = dict(place)
    path = out.get("path")
    if path is None or path == "":
        out["path"] = None
        out["line"] = None
        out["symbol"] = None
    else:
        out["path"] = str(path)
        out.setdefault("line", None)
        out.setdefault("symbol", None)
    out.setdefault("commit", None)
    return out


def validate_place_path(path: str | None) -> str | None:
    """Ensure a relative path neither starts at root/home/scheme/drive nor traverses upward."""
    if path is None:
        return None
    if not isinstance(path, str):
        raise ValidationError(
            f"Invalid place path '{path}': must be a string",
            details={"reason": "bad_place", "path": path},
        )
    cleaned = path.strip()
    if not cleaned:
        return None
    if (
        cleaned.startswith(("/", "\\", "~"))
        or "://" in cleaned
        or ".." in cleaned.replace("\\", "/").split("/")
    ):
        raise ValidationError(
            f"Invalid place path '{path}': must be a relative path without '..'",
            details={"reason": "bad_place", "path": path},
        )
    if _DRIVE_PREFIX_RE.match(cleaned):
        raise ValidationError(
            f"Invalid place path '{path}': must be a relative path without drive letter",
            details={"reason": "bad_place", "path": path},
        )
    return cleaned


def make_item(
    *,
    number: int,
    title: str,
    item_type: str,
    impact: str,
    type_sure: bool = True,
    description: str = "",
    consequence: str = "",
    place: dict[str, Any] | None = None,
    state: str = "open",
    resolution: dict[str, Any] | None = None,
    plan: dict[str, Any] | None = None,
    maybe_same_as: list[int] | None = None,
    merged_into: int | None = None,
    last_check: dict[str, Any] | None = None,
    sightings: list[dict[str, Any]] | None = None,
    by: str = "user",
    now: str | None = None,
    note: str | None = None,
    uid: str | None = None,
) -> dict[str, Any]:
    """Build a fresh schema-version-1 backlog item with initial history."""
    stamp = now or now_utc()
    return {
        "schema_version": SCHEMA_VERSION,
        "number": number,
        "uid": uid or new_uid(),
        "type": item_type,
        "type_sure": bool(type_sure),
        "impact": impact,
        "title": title,
        "description": description or "",
        "consequence": consequence or "",
        "place": normalize_place(place),
        "state": state,
        "resolution": resolution,
        "plan": plan,
        "maybe_same_as": list(maybe_same_as) if maybe_same_as else [],
        "merged_into": merged_into,
        "last_check": last_check,
        "sightings": list(sightings) if sightings is not None else [],
        "history": [
            {
                "at": stamp,
                "by": by,
                "action": "filed",
                "from": None,
                "to": state,
                "note": note,
            }
        ],
        "created_at": stamp,
        "updated_at": stamp,
    }


def _append_history(
    item: dict[str, Any],
    *,
    action: str,
    by: str,
    from_state: str | None,
    to_state: str | None,
    note: str | None,
    now: str,
    extra: dict[str, Any] | None = None,
) -> None:
    entry: dict[str, Any] = {
        "at": now,
        "by": by,
        "action": action,
        "from": from_state,
        "to": to_state,
        "note": note,
    }
    if extra:
        entry.update(extra)
    item.setdefault("history", []).append(entry)
    item["updated_at"] = now


def is_reopened(item: dict[str, Any]) -> bool:
    """True when an open item was reopened by being found again and not yet checked or changed."""
    if item.get("state") != "open":
        return False
    history = item.get("history")
    if not isinstance(history, list):
        return False
    for entry in reversed(history):
        if not isinstance(entry, dict):
            continue
        action = entry.get("action")
        if action in ("seen", "merged", "unmerged"):
            continue
        if action == "reopened":
            note = entry.get("note") or ""
            return isinstance(note, str) and note.lower().startswith("found again")
        return False
    return False


def standing_number(items: dict[int, dict[str, Any]], number: int) -> int:
    """Follow merged_into links to the standing item number, guarding against cycles."""
    current = number
    visited: set[int] = set()
    while current not in visited:
        visited.add(current)
        item = items.get(current)
        if not isinstance(item, dict):
            return current
        parent = item.get("merged_into")
        if isinstance(parent, bool) or not isinstance(parent, int) or parent not in items:
            return current
        current = parent
    return number


def joined_numbers(items: dict[int, dict[str, Any]], number: int) -> list[int]:
    """Return all item numbers whose standing item is *number*, sorted ascending."""
    out = [
        num
        for num in sorted(items)
        if num != number and standing_number(items, num) == number
    ]
    return out


def is_plan_for(plan: Any, epic: str, feature: str) -> bool:
    return isinstance(plan, dict) and plan.get("epic") == epic and plan.get("feature") == feature


def _feature_missing(cfab_dir: Path, plan: Any) -> bool:
    if not isinstance(plan, dict):
        return False
    epic = plan.get("epic")
    feature = plan.get("feature")
    if not epic or not feature:
        return False
    if not isinstance(epic, str) or not isinstance(feature, str) or not is_safe_id(epic) or not is_safe_id(feature):
        return True
    return not (cfab_dir / "planning" / "epics" / epic / "features" / feature / "feature.json").is_file()


def _standing_maybes(items: dict[int, dict[str, Any]], item: dict[str, Any], hidden: set[int]) -> list[int]:
    """The items that this one may be the same as; a joined one is named by the item that now stands for it."""
    found = dict.fromkeys(standing_number(items, m) for m in item.get("maybe_same_as") or [])
    return [number for number in found if number not in hidden]


def resolved_item_view(
    cfab_dir: Path,
    project_id: str,
    items: dict[int, dict[str, Any]],
    number: int,
) -> dict[str, Any]:
    """Build a read view of one item with joined sightings, hidden joined maybes, and computed flags."""
    item = items[number]
    view = copy.deepcopy(item)
    view["item"] = item_name(project_id, number)
    view["project_id"] = project_id
    view["reopened"] = is_reopened(item)
    view["feature_missing"] = _feature_missing(cfab_dir, item.get("plan"))

    merged_into = item.get("merged_into")
    if isinstance(merged_into, int) and not isinstance(merged_into, bool):
        standing = standing_number(items, number)
        view["merged_into_item"] = item_name(project_id, standing)
        hidden = {standing, *joined_numbers(items, standing)}
        view["maybe_same_as"] = _standing_maybes(items, item, hidden)
        view["merged_from"] = []
    else:
        children = joined_numbers(items, number)
        combined = list(view.get("sightings") or [])
        for child_num in children:
            combined.extend(copy.deepcopy(items[child_num].get("sightings") or []))
        view["sightings"] = combined
        view["merged_from"] = [item_name(project_id, c) for c in children]
        hidden = set(children) | {number}
        view["maybe_same_as"] = _standing_maybes(items, item, hidden)

    return view


def _require_not_merged(project_id: str, items: dict[int, dict[str, Any]], item: dict[str, Any]) -> None:
    if item.get("merged_into") is not None:
        standing = standing_number(items, int(item["number"]))
        raise PreconditionError(
            f"Item {item_name(project_id, item['number'])} is merged into {item_name(project_id, standing)}",
            details={
                "reason": "item_is_merged",
                "item": item_name(project_id, item["number"]),
                "merged_into": item_name(project_id, standing),
            },
        )


def plan_item(item: dict[str, Any], epic: str, feature: str, *, by: str = "user", now: str | None = None) -> bool:
    """Transition an open item to planned, or return False if already planned for the same feature."""
    state = item.get("state")
    target_plan = {"epic": epic, "feature": feature}
    if state == "planned":
        if item.get("plan") == target_plan:
            return False
        raise PreconditionError(
            f"Item {item.get('number')} is already planned",
            details={"reason": "wrong_state", "state": state},
        )
    if state != "open":
        raise PreconditionError(
            f"Cannot plan item in state '{state}'",
            details={"reason": "wrong_state", "state": state},
        )
    stamp = now or now_utc()
    item["state"] = "planned"
    item["plan"] = target_plan
    item["resolution"] = None
    _append_history(item, action="planned", by=by, from_state=state, to_state="planned", note=f"{epic}/{feature}", now=stamp)
    return True


def link_items_to_feature(
    txn: Transaction,
    cfab_dir: Path,
    refs: list[tuple[str, int]],
    epic: str,
    feature: str,
    *,
    by: str,
    now: str,
) -> list[str]:
    """Stage open items as planned for a new feature; the caller's transaction holds their locks."""
    touched: list[str] = []
    for project_id in sorted({pid for pid, _ in refs}):
        loaded = load_backlog(cfab_dir, project_id)
        dirty: dict[int, dict[str, Any]] = {}
        for number in sorted(num for pid, num in refs if pid == project_id):
            require_open_item(project_id, loaded.items, number)
            item = loaded.items[number]
            plan_item(item, epic, feature, by=by, now=now)
            dirty[number] = item
        touched.extend(
            stage_backlog_writes(txn, cfab_dir, project_id, loaded.meta, dirty, all_numbers=set(loaded.items), now=now)
        )
    return touched


def require_open_item(project_id: str, items: dict[int, dict[str, Any]], number: int) -> None:
    """Refuse an item that is gone, joined into another or not open."""
    name = item_name(project_id, number)
    item = items.get(number)
    if item is None:
        raise PreconditionError(f"Unknown backlog item(s): {name}", details={"reason": "unknown_item", "items": [name]})
    _require_not_merged(project_id, items, item)
    if item.get("state") != "open":
        raise PreconditionError(
            f"Item {name} is not open but {item.get('state')}",
            details={"reason": "wrong_state", "item": name, "state": item.get("state")},
        )


def put_back_items_of_feature(
    txn: Transaction,
    cfab_dir: Path,
    project_id: str,
    epic: str,
    feature: str,
    *,
    note: str,
    by: str,
    now: str,
) -> tuple[list[str], list[str]]:
    """Stage every item planned for a feature as open again; joined ones too, but only standing ones are named."""
    loaded = load_backlog(cfab_dir, project_id)
    dirty = {num: item for num, item in loaded.items.items() if is_plan_for(item.get("plan"), epic, feature)}
    for item in dirty.values():
        reopen_item(item, by=by, note=note, now=now)
    touched = stage_backlog_writes(txn, cfab_dir, project_id, loaded.meta, dirty, all_numbers=set(loaded.items), now=now)
    return [item_name(project_id, num) for num in sorted(dirty) if dirty[num].get("merged_into") is None], touched


def close_item(
    item: dict[str, Any],
    *,
    commit: str | None,
    feature: dict[str, str] | None,
    by: str = "user",
    note: str | None = None,
    now: str | None = None,
    run_id: str | None = None,
) -> bool:
    """Transition an open or planned item to fixed, preserving any prior plan in resolution and history."""
    state = item.get("state")
    if state == "fixed":
        existing = item.get("resolution") or {}
        existing_feature = existing.get("feature")
        feature_matches = existing_feature == feature
        if not feature_matches and feature is None and existing_feature is not None:
            # Closing a planned item without --feature preserves its prior plan in resolution.feature.
            for entry in reversed(item.get("history") or []):
                if isinstance(entry, dict) and entry.get("action") == "closed":
                    feature_matches = entry.get("plan") == existing_feature
                    break
        if existing.get("commit") == commit and feature_matches and (note is None or existing.get("note") == note):
            return False
        raise PreconditionError(
            f"Cannot close item already in state '{state}'",
            details={"reason": "wrong_state", "state": state},
        )
    if state not in ("open", "planned"):
        raise PreconditionError(
            f"Cannot close item in state '{state}'",
            details={"reason": "wrong_state", "state": state},
        )
    stamp = now or now_utc()
    prior_plan = copy.deepcopy(item.get("plan")) if isinstance(item.get("plan"), dict) else None
    resolved_feature = feature if feature is not None else prior_plan
    item["state"] = "fixed"
    item["plan"] = None
    item["resolution"] = {
        "kind": "fixed",
        "commit": commit,
        "feature": resolved_feature,
        "by": by,
        "at": stamp,
        "note": note,
    }
    extra = {"plan": prior_plan} if prior_plan is not None else {}
    if run_id is not None:
        item["resolution"]["run_id"] = run_id
        extra["run_id"] = run_id
    _append_history(
        item, action="closed", by=by, from_state=state, to_state="fixed", note=note, now=stamp, extra=extra or None
    )
    return True


def dismiss_item(
    item: dict[str, Any],
    *,
    reason: str,
    by: str = "user",
    now: str | None = None,
) -> bool:
    """Transition an open or planned item to dismissed, recording current impact for reopen checks."""
    cleaned = reason.strip() if isinstance(reason, str) else ""
    if not cleaned:
        raise ValidationError("Dismiss reason cannot be empty", details={"reason": "reason_missing"})
    state = item.get("state")
    if state == "dismissed":
        existing = item.get("resolution") or {}
        if existing.get("reason") == cleaned:
            return False
        raise PreconditionError(
            f"Cannot dismiss item already in state '{state}'",
            details={"reason": "wrong_state", "state": state},
        )
    if state not in ("open", "planned"):
        raise PreconditionError(
            f"Cannot dismiss item in state '{state}'",
            details={"reason": "wrong_state", "state": state},
        )
    stamp = now or now_utc()
    item["state"] = "dismissed"
    item["plan"] = None
    item["resolution"] = {
        "kind": "dismissed",
        "reason": cleaned,
        "impact": item.get("impact"),
        "by": by,
        "at": stamp,
    }
    _append_history(item, action="dismissed", by=by, from_state=state, to_state="dismissed", note=cleaned, now=stamp)
    return True


def reopen_item(
    item: dict[str, Any],
    *,
    by: str = "user",
    note: str | None = None,
    now: str | None = None,
    found_again: bool = False,
    run_id: str | None = None,
) -> bool:
    """Transition fixed, dismissed, or planned back to open, keeping prior resolution in history."""
    state = item.get("state")
    if state == "open":
        raise PreconditionError(
            "Cannot reopen an item that is already open",
            details={"reason": "wrong_state", "state": state},
        )
    if state not in ("fixed", "dismissed", "planned"):
        raise PreconditionError(
            f"Cannot reopen item in state '{state}'",
            details={"reason": "wrong_state", "state": state},
        )
    stamp = now or now_utc()
    prior_resolution = copy.deepcopy(item.get("resolution"))
    prior_plan = copy.deepcopy(item.get("plan"))
    item["state"] = "open"
    item["plan"] = None
    item["resolution"] = None
    effective_note = note
    if found_again and not (effective_note or "").lower().startswith("found again"):
        effective_note = f"found again: {effective_note}" if effective_note else "found again"
    extra: dict[str, Any] = {}
    if prior_resolution is not None:
        extra["prior_resolution"] = prior_resolution
    if prior_plan is not None:
        extra["prior_plan"] = prior_plan
    if run_id is not None:
        extra["run_id"] = run_id
    _append_history(
        item,
        action="reopened",
        by=by,
        from_state=state,
        to_state="open",
        note=effective_note,
        now=stamp,
        extra=extra or None,
    )
    return True


def change_item(
    item: dict[str, Any],
    *,
    title: str | None = None,
    item_type: str | None = None,
    impact: str | None = None,
    description: str | None = None,
    consequence: str | None = None,
    place_updates: dict[str, Any] | None = None,
    not_same_as: list[int] | None = None,
    by: str = "user",
    now: str | None = None,
) -> bool:
    """Mutate an item's editable fields in place while preserving all unknown keys."""
    changed = False
    notes: list[str] = []

    if title is not None:
        cleaned = title.strip()
        if not cleaned:
            raise ValidationError("Title cannot be empty", details={"reason": "empty_title"})
        if item.get("title") != cleaned:
            item["title"] = cleaned
            changed = True
            notes.append("title")

    if item_type is not None:
        if item_type not in TYPES:
            raise ValidationError(f"Invalid type '{item_type}'", details={"field": "type", "value": item_type})
        if item.get("type") != item_type or not item.get("type_sure", False):
            item["type"] = item_type
            item["type_sure"] = True
            changed = True
            notes.append(f"type={item_type}")

    if impact is not None:
        if impact not in IMPACTS:
            raise ValidationError(f"Invalid impact '{impact}'", details={"field": "impact", "value": impact})
        if item.get("impact") != impact:
            item["impact"] = impact
            changed = True
            notes.append(f"impact={impact}")

    if description is not None and item.get("description") != description:
        item["description"] = description
        changed = True
        notes.append("description")

    if consequence is not None and item.get("consequence") != consequence:
        item["consequence"] = consequence
        changed = True
        notes.append("consequence")

    if place_updates:
        place = item.get("place")
        if not isinstance(place, dict):
            place = {"path": None, "line": None, "symbol": None, "commit": None}
            item["place"] = place
        for key, val in place_updates.items():
            if key == "path" and val is not None:
                val = validate_place_path(val)
            elif key == "line" and val is not None:
                if isinstance(val, bool) or not isinstance(val, int) or val < 1:
                    raise ValidationError(
                        f"Invalid place.line {val!r}: must be a positive integer",
                        details={"field": "place.line", "value": val},
                    )
            elif key == "symbol" and val is not None:
                if not isinstance(val, str):
                    raise ValidationError(
                        f"Invalid place.symbol {val!r}: must be a string",
                        details={"field": "place.symbol", "value": val},
                    )
            elif key == "commit" and val is not None:
                if not isinstance(val, str):
                    raise ValidationError(
                        f"Invalid place.commit {val!r}: must be a string",
                        details={"field": "place.commit", "value": val},
                    )
            if place.get(key) != val:
                place[key] = val
                changed = True
                notes.append(f"place.{key}")
        if place.get("path") is None:
            place["line"] = None
            place["symbol"] = None

    if not_same_as:
        existing = list(item.get("maybe_same_as") or [])
        filtered = [m for m in existing if m not in set(not_same_as)]
        if filtered != existing:
            item["maybe_same_as"] = filtered
            changed = True
            notes.append("maybe_same_as")

    if not changed:
        return False

    stamp = now or now_utc()
    _append_history(
        item,
        action="changed",
        by=by,
        from_state=item.get("state"),
        to_state=item.get("state"),
        note=", ".join(notes) if notes else None,
        now=stamp,
    )
    return True


def join_items(
    source_item: dict[str, Any],
    target_item: dict[str, Any],
    *,
    by: str = "user",
    now: str | None = None,
) -> bool:
    """Point *source_item* at *target_item* without moving files or deleting maybe_same_as."""
    src_num = int(source_item["number"])
    dst_num = int(target_item["number"])
    if src_num == dst_num:
        raise PreconditionError("Cannot merge an item into itself", details={"reason": "invalid_merge"})
    if target_item.get("merged_into") == src_num:
        raise PreconditionError("Cannot create a merge cycle", details={"reason": "invalid_merge"})
    if target_item.get("merged_into") is not None:
        raise PreconditionError(
            f"Target item {dst_num} is already merged into {target_item['merged_into']}",
            details={"reason": "item_is_merged", "merged_into": target_item["merged_into"]},
        )
    if source_item.get("merged_into") == dst_num:
        return False
    if source_item.get("merged_into") is not None:
        raise PreconditionError(
            f"Source item {src_num} is already merged into {source_item['merged_into']}",
            details={"reason": "item_is_merged", "merged_into": source_item["merged_into"]},
        )
    if source_item.get("state") in ("open", "planned") and target_item.get("state") in ("fixed", "dismissed"):
        raise PreconditionError(
            f"Cannot merge open item {src_num} into closed item {dst_num}",
            details={"reason": "merge_into_closed", "source": src_num, "target": dst_num},
        )

    if source_item.get("state") == "planned" and source_item.get("plan") != target_item.get("plan"):
        plan = source_item.get("plan") or {}
        raise PreconditionError(
            f"Item {src_num} is planned for {plan.get('epic')}/{plan.get('feature')}, and item {dst_num} is not; "
            f"take it out of the feature first or join {dst_num} into {src_num}",
            details={"reason": "merge_loses_plan", "source": src_num, "target": dst_num, "plan": plan},
        )

    stamp = now or now_utc()
    source_item["merged_into"] = dst_num
    _append_history(
        source_item,
        action="merged",
        by=by,
        from_state=source_item.get("state"),
        to_state=source_item.get("state"),
        note=f"into {dst_num}",
        now=stamp,
    )
    _append_history(
        target_item,
        action="merged",
        by=by,
        from_state=target_item.get("state"),
        to_state=target_item.get("state"),
        note=f"from {src_num}",
        now=stamp,
    )
    return True


def unmerge_item(
    source_item: dict[str, Any],
    target_item: dict[str, Any] | None,
    *,
    by: str = "user",
    now: str | None = None,
) -> bool:
    """Clear merged_into on *source_item* and record history on both items."""
    prev_target = source_item.get("merged_into")
    if prev_target is None:
        return False
    stamp = now or now_utc()
    source_item["merged_into"] = None
    _append_history(
        source_item,
        action="unmerged",
        by=by,
        from_state=source_item.get("state"),
        to_state=source_item.get("state"),
        note=f"from {prev_target}",
        now=stamp,
    )
    if target_item is not None:
        _append_history(
            target_item,
            action="unmerged",
            by=by,
            from_state=target_item.get("state"),
            to_state=target_item.get("state"),
            note=f"item {source_item['number']}",
            now=stamp,
        )
    return True


def record_sighting_on_item(
    project_id: str,
    item: dict[str, Any],
    problem: dict[str, Any],
    *,
    how: str,
    source: dict[str, Any],
    by: str = "factory",
    now: str | None = None,
    summary: dict[str, Any] | None = None,
    fix_contained: bool | None = None,
    update_last_check: dict[str, Any] | None = None,
    allow_reopen: bool = True,
) -> dict[str, Any]:
    """Append a sighting to *item*, keeping stored impact unchanged and applying reopen rules."""
    stamp = now or now_utc()
    prob_impact = str(problem.get("impact") or item.get("impact") or "medium")
    sighting = {
        "at": stamp,
        "source": copy.deepcopy(source),
        "how": how,
        "check": problem.get("check"),
        "title": str(problem.get("title") or ""),
        "description": str(problem.get("description") or ""),
        "impact": prob_impact,
        "place": normalize_place(problem.get("place")),
        "evidence": copy.deepcopy(problem.get("evidence") or []),
    }
    item.setdefault("sightings", []).append(sighting)
    if update_last_check is not None:
        item["last_check"] = copy.deepcopy(update_last_check)

    name = item_name(project_id, int(item["number"]))
    _append_history(
        item,
        action="seen",
        by=by,
        from_state=item.get("state"),
        to_state=item.get("state"),
        note=how,
        now=stamp,
    )

    if summary is not None and name not in summary["seen_again"]:
        summary["seen_again"].append(name)

    stored_impact = str(item.get("impact") or "low")
    if IMPACT_RANK.get(prob_impact, 99) < IMPACT_RANK.get(stored_impact, 99):
        if summary is not None:
            entry = {"item": name, "impact": prob_impact}
            if entry not in summary["seen_higher"]:
                summary["seen_higher"].append(entry)

    state = item.get("state")
    if allow_reopen:
        if state == "fixed":
            if fix_contained is not False:
                reopen_item(item, by=by, note="found again", now=stamp, found_again=True)
                if summary is not None and name not in summary["reopened"]:
                    summary["reopened"].append(name)
        elif state == "dismissed":
            dismissed_impact = (item.get("resolution") or {}).get("impact") or stored_impact
            if IMPACT_RANK.get(prob_impact, 99) < IMPACT_RANK.get(str(dismissed_impact), 99):
                reopen_item(item, by=by, note="found again at higher impact", now=stamp, found_again=True)
                if summary is not None and name not in summary["reopened"]:
                    summary["reopened"].append(name)
            else:
                if summary is not None and name not in summary["still_dismissed"]:
                    summary["still_dismissed"].append(name)

    return sighting


def stage_backlog_writes(
    txn: Transaction,
    cfab_dir: Path,
    project_id: str,
    meta: dict[str, Any] | None,
    dirty_items: dict[int, dict[str, Any]],
    *,
    all_numbers: set[int] | None = None,
    now: str | None = None,
) -> list[str]:
    """Stage backlog.json first so numbers are never reused, then each modified item."""
    if not dirty_items:
        return []
    stamp = now or now_utc()
    numbers = set(all_numbers or set()) | set(dirty_items.keys())
    next_num = allocate_next_number(meta, {n: {} for n in numbers})
    meta_obj = dict(meta) if isinstance(meta, dict) else default_meta(project_id, next_num, stamp)
    meta_obj["schema_version"] = meta_obj.get("schema_version", SCHEMA_VERSION)
    meta_obj["project_id"] = project_id
    meta_obj["next_number"] = next_num
    meta_obj["updated_at"] = stamp

    meta_file = backlog_meta_path(cfab_dir, project_id)
    txn.write_json(meta_file, meta_obj)
    touched = [str(meta_file)]
    for num in sorted(dirty_items):
        path = item_path(cfab_dir, project_id, num)
        txn.write_json(path, dirty_items[num])
        touched.append(str(path))
    return touched


def write_new_items(
    cfab_dir: Path,
    project_id: str,
    new_specs: list[dict[str, Any]],
    *,
    by: str = "user",
    now: str | None = None,
) -> tuple[list[dict[str, Any]], list[str]]:
    """Allocate numbers under the backlog lock and write new items atomically."""
    require_safe_project_id(project_id)
    # Refuse unknown project and no-op before locking so no empty folder or lock is created.
    if not project_exists_for_add(cfab_dir, project_id):
        raise PreconditionError(
            f"Unknown project '{project_id}'",
            details={"reason": "unknown_project", "project_id": project_id},
        )
    if not new_specs:
        return [], []

    # Fail fast on schema version / unreadable backlog before acquiring the lock.
    load_backlog(cfab_dir, project_id)

    stamp = now or now_utc()
    meta_file = backlog_meta_path(cfab_dir, project_id)
    created: list[dict[str, Any]] = []
    touched: list[str] = []

    with Transaction(cfab_dir, lock_files=[meta_file]) as txn:
        loaded = load_backlog(cfab_dir, project_id)
        next_num = allocate_next_number(loaded.meta, loaded.items)
        dirty: dict[int, dict[str, Any]] = {}
        for spec in new_specs:
            item = make_item(
                number=next_num,
                title=spec["title"],
                item_type=spec["type"],
                impact=spec["impact"],
                type_sure=spec.get("type_sure", True),
                description=spec.get("description", ""),
                consequence=spec.get("consequence", ""),
                place=spec.get("place"),
                state=spec.get("state", "open"),
                resolution=spec.get("resolution"),
                plan=spec.get("plan"),
                maybe_same_as=spec.get("maybe_same_as"),
                merged_into=spec.get("merged_into"),
                last_check=spec.get("last_check"),
                sightings=spec.get("sightings"),
                by=by,
                now=stamp,
                note=spec.get("note"),
                uid=spec.get("uid"),
            )
            dirty[next_num] = item
            created.append(item)
            next_num += 1

        meta_obj = dict(loaded.meta) if isinstance(loaded.meta, dict) else default_meta(project_id, next_num, stamp)
        meta_obj["next_number"] = next_num
        touched = stage_backlog_writes(
            txn,
            cfab_dir,
            project_id,
            meta_obj,
            dirty,
            all_numbers=set(loaded.items.keys()) | set(dirty.keys()),
            now=stamp,
        )

    return created, touched


def _validate_item_fields(project_id: str, file_num: int, item: dict[str, Any], issues: list[str]) -> None:
    prefix = f"backlog/{project_id}/item/{file_num}"
    version = item.get("schema_version")
    if not isinstance(version, int) or isinstance(version, bool) or version < 1 or version > SCHEMA_VERSION:
        issues.append(f"{prefix}: unsupported schema_version {version!r}")
    raw_num = item.get("number")
    if isinstance(raw_num, bool) or not isinstance(raw_num, int) or raw_num != file_num:
        issues.append(f"{prefix}: number {raw_num!r} does not match filename {file_num}.json")
    uid = item.get("uid")
    if not is_uid(uid):
        issues.append(f"{prefix}: invalid uid {uid!r}")
    if item.get("type") not in TYPES:
        issues.append(f"{prefix}: invalid type {item.get('type')!r}")
    if "type_sure" in item and not isinstance(item.get("type_sure"), bool):
        issues.append(f"{prefix}: invalid type_sure {item.get('type_sure')!r}")
    if item.get("impact") not in IMPACTS:
        issues.append(f"{prefix}: invalid impact {item.get('impact')!r}")
    state = item.get("state")
    if state not in STATES:
        issues.append(f"{prefix}: invalid state {state!r}")
    plan = item.get("plan")
    resolution = item.get("resolution")
    if state == "planned":
        if (
            not isinstance(plan, dict)
            or not isinstance(plan.get("epic"), str)
            or not is_safe_id(plan["epic"])
            or not isinstance(plan.get("feature"), str)
            or not is_safe_id(plan["feature"])
        ):
            issues.append(f"{prefix}: state 'planned' requires non-null plan with safe epic and feature")
    elif plan is not None:
        issues.append(f"{prefix}: state {state!r} must have plan null")
    if state in ("fixed", "dismissed"):
        if not isinstance(resolution, dict) or resolution.get("kind") != state:
            issues.append(f"{prefix}: state {state!r} requires resolution with kind {state!r}")
        elif resolution.get("impact") is not None and resolution.get("impact") not in IMPACTS:
            issues.append(f"{prefix}: invalid resolution.impact {resolution.get('impact')!r}")
    elif resolution is not None:
        issues.append(f"{prefix}: state {state!r} must have resolution null")

    last_check = item.get("last_check")
    if last_check is not None:
        if not isinstance(last_check, dict):
            issues.append(f"{prefix}: last_check must be an object or null")
        elif last_check.get("result") not in CHECK_RESULTS:
            issues.append(f"{prefix}: invalid last_check.result {last_check.get('result')!r}")

    history = item.get("history")
    if history is not None:
        if not isinstance(history, list):
            issues.append(f"{prefix}: history must be a list")
        else:
            for idx, entry in enumerate(history):
                if not isinstance(entry, dict) or entry.get("action") not in HISTORY_ACTIONS:
                    act = entry.get("action") if isinstance(entry, dict) else entry
                    issues.append(f"{prefix}: invalid history[{idx}].action {act!r}")

    sightings = item.get("sightings")
    if sightings is not None:
        if not isinstance(sightings, list):
            issues.append(f"{prefix}: sightings must be a list")
        else:
            for idx, sighting in enumerate(sightings):
                if not isinstance(sighting, dict):
                    issues.append(f"{prefix}: sightings[{idx}] must be an object")
                    continue
                if sighting.get("how") not in HOW_VALUES:
                    issues.append(f"{prefix}: invalid sightings[{idx}].how {sighting.get('how')!r}")
                chk = sighting.get("check")
                if chk is not None and chk not in CHECKS:
                    issues.append(f"{prefix}: invalid sightings[{idx}].check {chk!r}")
                src = sighting.get("source")
                if not isinstance(src, dict) or src.get("kind") not in SOURCE_KINDS:
                    sk = src.get("kind") if isinstance(src, dict) else src
                    issues.append(f"{prefix}: invalid sightings[{idx}].source.kind {sk!r}")
                simp = sighting.get("impact")
                if simp is not None and simp not in IMPACTS:
                    issues.append(f"{prefix}: invalid sightings[{idx}].impact {simp!r}")


def validate_backlogs(cfab_dir: Path) -> list[str]:
    """Validate every backlog in the store and return human-readable drift lines."""
    from .backlog_proposal import validate_proposals

    root = backlogs_root(cfab_dir)
    if not root.is_dir():
        return []

    issues: list[str] = []
    seen_uids: dict[str, tuple[str, int]] = {}

    for proj_dir in sorted(p for p in root.iterdir() if p.is_dir()):
        project_id = proj_dir.name
        meta_path = proj_dir / "backlog.json"
        meta: dict[str, Any] | None = None
        if meta_path.exists():
            try:
                loaded_meta = json.loads(meta_path.read_text(encoding="utf-8"))
                if not isinstance(loaded_meta, dict):
                    issues.append(f"backlog/{project_id}: backlog.json unreadable (not an object)")
                else:
                    meta = loaded_meta
                    ver = meta.get("schema_version")
                    if not isinstance(ver, int) or isinstance(ver, bool) or ver < 1 or ver > SCHEMA_VERSION:
                        issues.append(f"backlog/{project_id}: backlog.json unsupported schema_version {ver!r}")
            except (OSError, UnicodeDecodeError, ValueError) as exc:
                issues.append(f"backlog/{project_id}: backlog.json unreadable ({exc})")

        idir = proj_dir / "items"
        parsed_items: dict[int, dict[str, Any]] = {}
        seen_sightings: dict[tuple[str, str], int] = {}

        if idir.is_dir():
            for entry in sorted(idir.iterdir(), key=lambda p: p.name):
                if not entry.is_file() or not entry.name.endswith(".json"):
                    continue
                stem = entry.stem
                if not _ITEM_FILE_RE.match(entry.name):
                    issues.append(f"backlog/{project_id}/item/{stem}: invalid item filename {entry.name}")
                    continue
                num = int(stem)
                try:
                    data = json.loads(entry.read_text(encoding="utf-8"))
                except (OSError, UnicodeDecodeError, ValueError) as exc:
                    issues.append(f"backlog/{project_id}/item/{num}: unreadable JSON ({exc})")
                    continue
                if not isinstance(data, dict):
                    issues.append(f"backlog/{project_id}/item/{num}: unreadable JSON (not an object)")
                    continue
                parsed_items[num] = data
                _validate_item_fields(project_id, num, data, issues)

                uid = data.get("uid")
                if is_uid(uid):
                    if uid in seen_uids:
                        other_proj, other_num = seen_uids[uid]
                        issues.append(
                            f"backlog/{project_id}/item/{num}: duplicate uid {uid} (already in {other_proj}-{other_num})"
                        )
                    else:
                        seen_uids[uid] = (project_id, num)

                for sighting in data.get("sightings") or []:
                    if not isinstance(sighting, dict):
                        continue
                    src = sighting.get("source")
                    if not isinstance(src, dict):
                        continue
                    run_id = src.get("run_id")
                    finding = src.get("finding")
                    if run_id and finding:
                        pair = (str(run_id), str(finding))
                        if pair in seen_sightings:
                            issues.append(
                                f"backlog/{project_id}/item/{num}: duplicate sighting ({run_id}, {finding}) "
                                f"(already in item {seen_sightings[pair]})"
                            )
                        else:
                            seen_sightings[pair] = num

        issues.extend(validate_proposals(cfab_dir, project_id))

        # Check merged_into targets and cycles
        for num, data in sorted(parsed_items.items()):
            target = data.get("merged_into")
            if target is None:
                continue
            if not isinstance(target, int) or isinstance(target, bool) or target not in parsed_items:
                issues.append(f"backlog/{project_id}/item/{num}: merged_into {target!r} points to missing item")
                continue
            visited = {num}
            cur = target
            while isinstance(cur, int) and not isinstance(cur, bool) and cur in parsed_items:
                if cur in visited:
                    issues.append(f"backlog/{project_id}/item/{num}: merged_into forms a cycle")
                    break
                visited.add(cur)
                nxt = parsed_items[cur].get("merged_into")
                if nxt is None:
                    break
                cur = nxt

        # Check next_number against highest item number
        if meta is not None and parsed_items:
            highest = max(parsed_items)
            nxt = meta.get("next_number")
            if not isinstance(nxt, int) or isinstance(nxt, bool) or nxt <= highest:
                issues.append(
                    f"backlog/{project_id}: backlog.json next_number {nxt!r} is not greater than highest item {highest}"
                )

    return issues


_EVIDENCE_REF_LINE_RE = re.compile(r"^(.+?):(\d+)(?:-\d+)?$")
_OTHER_PROJ_REF_RE = re.compile(r"^([A-Za-z0-9][A-Za-z0-9._-]*):(.+)$")


def _parse_evidence_ref(ref: Any) -> tuple[str | None, int | None, str | None]:
    """Parse an evidence ref into (rel_path, line_or_None, error_msg_or_None)."""
    if not isinstance(ref, str) or not ref.strip():
        return None, None, "evidence ref must be a non-empty string"
    raw = ref.strip()
    if raw.startswith(("/", "~", "\\")) or "://" in raw or _DRIVE_PREFIX_RE.match(raw):
        return None, None, f"evidence ref {raw!r} must be a relative project path"
    m_other = _OTHER_PROJ_REF_RE.match(raw)
    if m_other:
        # Distinguish '<project>:<path>' from '<file>:<line>'.
        tail = m_other.group(2)
        if not re.fullmatch(r"\d+(?:-\d+)?", tail):
            return None, None, f"evidence ref {raw!r} points to another project"
    m = _EVIDENCE_REF_LINE_RE.match(raw)
    if m:
        path_part = m.group(1)
        line_num = int(m.group(2))
        if line_num < 1:
            return None, None, f"evidence ref {raw!r} has non-positive line number"
    else:
        path_part = raw
        line_num = None
    if ".." in path_part.replace("\\", "/").split("/") or path_part.startswith(("/", "\\", "~")):
        return None, None, f"evidence ref {raw!r} contains path traversal"
    return path_part, line_num, None


def validate_check_record_standalone(
    record: Any,
    *,
    item_label: str,
    current_impact: str | None,
    current_place_path: str | None,
    repo_toplevel: Path | None,
    sub_prefix: str,
    line_cache: dict[tuple[str, str], int | None] | None = None,
    commit_cache: dict[str, bool] | None = None,
    history_cache: dict[tuple[str, str], bool] | None = None,
) -> list[dict[str, str]]:
    """Validate one check record against the commit snapshot; returns fault dicts."""
    from . import problem_place as pp

    faults: list[dict[str, str]] = []
    if not isinstance(record, dict):
        return [{"item": item_label, "field": "", "message": "check record must be a JSON object"}]

    result = record.get("result")
    if result not in CHECK_RESULTS:
        faults.append({"item": item_label, "field": "result", "message": f"invalid result {result!r}"})
        return faults

    commit = record.get("commit")
    if not isinstance(commit, str) or not HEX_SHA_RE.fullmatch(commit):
        faults.append({"item": item_label, "field": "commit", "message": f"invalid commit SHA {commit!r}"})
        return faults

    c_cache = commit_cache if commit_cache is not None else {}
    l_cache = line_cache if line_cache is not None else {}
    h_cache = history_cache if history_cache is not None else {}

    def check_commit(sha: str) -> bool:
        if repo_toplevel is None:
            return False
        if sha not in c_cache:
            c_cache[sha] = pp.commit_exists(repo_toplevel, sha)
        return c_cache[sha]

    def file_lines_at(sha: str, rel: str) -> int | None:
        if repo_toplevel is None:
            return None
        gpath = pp.to_git_path(rel, sub_prefix)
        key = (sha, gpath)
        if key not in l_cache:
            l_cache[key] = pp.commit_file_lines(repo_toplevel, sha, gpath)
        return l_cache[key]

    def file_existed(sha: str, rel: str) -> bool:
        if repo_toplevel is None:
            return False
        gpath = pp.to_git_path(rel, sub_prefix)
        key = (sha, gpath)
        if key not in h_cache:
            h_cache[key] = pp.file_existed_before_commit(repo_toplevel, sha, gpath)
        return h_cache[key]

    if repo_toplevel is None or not check_commit(commit):
        faults.append({"item": item_label, "field": "commit", "message": f"commit {commit!r} not found in repository"})
        return faults

    fixed_in = record.get("fixed_in")
    if fixed_in is not None:
        if not isinstance(fixed_in, str) or not HEX_SHA_RE.fullmatch(fixed_in) or not check_commit(fixed_in):
            faults.append({"item": item_label, "field": "fixed_in", "message": f"fixed_in {fixed_in!r} not found in repository"})

    rec_type = record.get("type")
    if rec_type is not None and rec_type not in TYPES:
        faults.append({"item": item_label, "field": "type", "message": f"invalid type {rec_type!r}"})

    rec_place = record.get("place")
    if rec_place is not None and not isinstance(rec_place, dict):
        faults.append({"item": item_label, "field": "place", "message": "place must be an object or null"})
        rec_place = None

    def _validate_rec_place(require_path: bool) -> None:
        if rec_place is None:
            if require_path:
                faults.append({"item": item_label, "field": "place.path", "message": "moved result requires place.path"})
            return
        sym = rec_place.get("symbol")
        if sym is not None and not isinstance(sym, str):
            faults.append({"item": item_label, "field": "place.symbol", "message": "place.symbol must be a string or null"})
        has_path_key = "path" in rec_place
        raw_p = rec_place.get("path")
        if require_path and (not isinstance(raw_p, str) or not raw_p.strip()):
            faults.append({"item": item_label, "field": "place.path", "message": "moved result requires place.path"})
            return
        target_path: str | None = None
        if raw_p is not None:
            if not isinstance(raw_p, str) or not raw_p.strip():
                faults.append({"item": item_label, "field": "place.path", "message": "place.path must be a non-empty string or null"})
                return
            try:
                target_path = validate_place_path(raw_p)
            except ValidationError:
                faults.append({"item": item_label, "field": "place.path", "message": f"bad place path {raw_p!r}"})
                return
        elif not has_path_key:
            target_path = current_place_path

        ln = rec_place.get("line")
        if target_path is not None:
            if raw_p is not None or ln is not None:
                nlines = file_lines_at(commit, target_path)
                if nlines is None:
                    faults.append({"item": item_label, "field": "place.path", "message": f"{target_path!r} does not exist at commit {commit}"})
                    return
            else:
                nlines = None
            if ln is not None:
                if isinstance(ln, bool) or not isinstance(ln, int) or ln < 1:
                    faults.append({"item": item_label, "field": "place.line", "message": f"invalid line {ln!r}"})
                elif nlines is not None and ln > nlines:
                    faults.append({"item": item_label, "field": "place.line", "message": f"line {ln!r} outside {target_path!r} ({nlines} lines)"})
        elif ln is not None:
            if isinstance(ln, bool) or not isinstance(ln, int) or ln < 1:
                faults.append({"item": item_label, "field": "place.line", "message": f"invalid line {ln!r}"})

    if result == "moved":
        _validate_rec_place(require_path=True)
    elif result == "still_there":
        _validate_rec_place(require_path=False)

    elif result == "gone":
        evidence = record.get("evidence")
        if not isinstance(evidence, list) or not evidence:
            faults.append({"item": item_label, "field": "evidence", "message": "gone result requires at least one evidence entry"})
        else:
            has_valid_ref = False
            ref_errors: list[str] = []
            for ev in evidence:
                if not isinstance(ev, dict):
                    continue
                rel, line_num, err = _parse_evidence_ref(ev.get("ref"))
                if err is not None or rel is None:
                    ref_errors.append(err or "invalid ref")
                    continue
                nlines = file_lines_at(commit, rel)
                if nlines is not None:
                    if line_num is not None and 1 <= line_num <= nlines:
                        has_valid_ref = True
                    else:
                        ref_errors.append(f"{rel}:{line_num} is outside file ({nlines} lines) at {commit}")
                else:
                    # Deleted file: valid evidence only when cited without a line number and previously existed.
                    if line_num is None and (rel == current_place_path or file_existed(commit, rel)):
                        has_valid_ref = True
                    else:
                        ref_errors.append(f"{rel!r} does not exist at {commit}")
            if not has_valid_ref:
                detail = "; ".join(ref_errors) if ref_errors else "no valid project file ref at commit"
                faults.append({"item": item_label, "field": "evidence", "message": f"gone evidence invalid: {detail}"})

    elif result == "impact_changed":
        new_impact = record.get("impact")
        if new_impact not in IMPACTS:
            faults.append({"item": item_label, "field": "impact", "message": "impact_changed requires a valid impact"})
        elif current_impact is not None and new_impact == current_impact:
            faults.append({"item": item_label, "field": "impact", "message": f"impact is already {new_impact!r}"})
        _validate_rec_place(require_path=False)

    elif result == "unclear":
        note = record.get("note")
        if not isinstance(note, str) or not note.strip():
            faults.append({"item": item_label, "field": "note", "message": "unclear result requires a non-empty note"})

    return faults


def apply_check_record(
    item: dict[str, Any],
    record: dict[str, Any],
    *,
    by: str = "backlog-checker",
    now: str | None = None,
) -> bool:
    """Apply a pre-validated check record to *item* in place; returns True when state/fields changed."""
    stamp = now or now_utc()
    result = record["result"]
    commit = record["commit"]
    note = record.get("note")
    note_str = str(note).strip() if isinstance(note, str) and note.strip() else None
    evidence = [e for e in (record.get("evidence") or []) if isinstance(e, dict)]

    item["last_check"] = {
        "at": stamp,
        "commit": commit,
        "by": by,
        "result": result,
        "note": note_str,
        "evidence": copy.deepcopy(evidence),
    }

    rec_type = record.get("type")
    if rec_type in TYPES:
        item["type"] = rec_type
        item["type_sure"] = True

    rec_place = record.get("place") if isinstance(record.get("place"), dict) else None

    def _update_place_from_record() -> None:
        if rec_place is None:
            return
        cur_place = item.get("place") if isinstance(item.get("place"), dict) else {"path": None, "line": None, "symbol": None, "commit": None}
        raw_new_path = rec_place["path"] if "path" in rec_place else cur_place.get("path")
        new_path = raw_new_path.strip() if isinstance(raw_new_path, str) and raw_new_path.strip() else None
        # Do not inherit stale line/symbol from an old path after a move or path change.
        path_changed = result == "moved" or new_path != cur_place.get("path")
        if path_changed:
            new_line = rec_place.get("line")
            new_symbol = rec_place.get("symbol")
        else:
            new_line = rec_place["line"] if "line" in rec_place else cur_place.get("line")
            new_symbol = rec_place["symbol"] if "symbol" in rec_place else cur_place.get("symbol")
        item["place"] = {
            **cur_place,
            "path": new_path,
            "line": new_line if new_path is not None else None,
            "symbol": new_symbol if new_path is not None else None,
            "commit": commit,
        }

    old_state = item["state"]
    item.setdefault("history", []).append({
        "at": stamp,
        "by": by,
        "action": "checked",
        "from": old_state,
        "to": old_state,
        "note": note_str or result,
    })

    if result == "still_there":
        _update_place_from_record()
        if item["state"] == "fixed":
            reopen_item(item, by=by, note=note_str or "still present on check", now=stamp, found_again=True)
    elif result == "moved":
        _update_place_from_record()
        if item["state"] == "fixed":
            reopen_item(item, by=by, note=note_str or "moved on check", now=stamp, found_again=True)
    elif result == "gone":
        prior_state = item["state"]
        prior_plan = copy.deepcopy(item.get("plan")) if isinstance(item.get("plan"), dict) else None
        item["state"] = "fixed"
        item["plan"] = None
        item["resolution"] = {
            "kind": "fixed",
            "commit": record.get("fixed_in") or commit,
            "feature": prior_plan,
            "by": by,
            "at": stamp,
            "note": note_str,
        }
        closed_entry: dict[str, Any] = {
            "at": stamp,
            "by": by,
            "action": "closed",
            "from": prior_state,
            "to": "fixed",
            "note": note_str,
        }
        if prior_plan is not None:
            closed_entry["plan"] = prior_plan
        item["history"].append(closed_entry)
    elif result == "impact_changed":
        new_impact = record["impact"]
        item["impact"] = new_impact
        _update_place_from_record()
        if item["state"] == "fixed":
            reopen_item(item, by=by, note=note_str or f"impact changed to {new_impact}", now=stamp, found_again=True)
        elif item["state"] == "dismissed":
            res = item.get("resolution") if isinstance(item.get("resolution"), dict) else {}
            dismissed_impact = res.get("impact")
            if dismissed_impact in IMPACT_RANK and IMPACT_RANK[new_impact] < IMPACT_RANK[dismissed_impact]:
                reopen_item(
                    item,
                    by=by,
                    note=f"impact raised from {dismissed_impact} to {new_impact}",
                    now=stamp,
                    found_again=True,
                )
    # result == "unclear": only last_check (and optional type) updated.

    item["updated_at"] = stamp
    return True
