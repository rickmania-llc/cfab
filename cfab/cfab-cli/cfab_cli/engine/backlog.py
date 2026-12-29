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
from .transaction import Transaction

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
    if not isinstance(number, int) or number < 1:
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
    if not proj or not num_str.isdigit() or num_str.startswith("0"):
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


def load_backlog(cfab_dir: Path, project_id: str) -> LoadedBacklog:
    """Load one project's backlog without creating any directories or files."""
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
            data = _read_checked_json(entry)
            stem = entry.stem
            if not stem.isdigit() or stem.startswith("0"):
                raise PreconditionError(
                    f"Unreadable backlog file {entry}: invalid item filename",
                    details={"reason": "unreadable_backlog", "path": str(entry)},
                )
            num = int(stem)
            items[num] = data

    return LoadedBacklog(project_id=project_id, meta=meta, items=items, exists=True)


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
    """Ensure a relative path neither starts at root nor traverses upward."""
    if path is None:
        return None
    cleaned = path.strip()
    if not cleaned:
        return None
    if cleaned.startswith("/") or cleaned.startswith("\\") or ".." in Path(cleaned).parts:
        raise ValidationError(
            f"Invalid place path '{path}': must be a relative path without '..'",
            details={"reason": "bad_place", "path": path},
        )
    if re.match(r"^[A-Za-z]:[\\/]", cleaned):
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
        if not isinstance(parent, int) or parent not in items:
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


def _feature_missing(cfab_dir: Path, plan: Any) -> bool:
    if not isinstance(plan, dict):
        return False
    epic = plan.get("epic")
    feature = plan.get("feature")
    if not epic or not feature:
        return False
    return not (cfab_dir / "planning" / "epics" / str(epic) / "features" / str(feature) / "feature.json").is_file()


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
    if isinstance(merged_into, int):
        standing = standing_number(items, number)
        view["merged_into_item"] = item_name(project_id, standing)
        hidden = {standing, *joined_numbers(items, standing)}
        view["maybe_same_as"] = [m for m in view.get("maybe_same_as", []) if m not in hidden]
        view["merged_from"] = []
    else:
        children = joined_numbers(items, number)
        combined = list(view.get("sightings") or [])
        for child_num in children:
            combined.extend(copy.deepcopy(items[child_num].get("sightings") or []))
        view["sightings"] = combined
        view["merged_from"] = [item_name(project_id, c) for c in children]
        hidden = set(children) | {number}
        view["maybe_same_as"] = [m for m in view.get("maybe_same_as", []) if m not in hidden]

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


def close_item(
    item: dict[str, Any],
    *,
    commit: str | None,
    feature: dict[str, str] | None,
    by: str = "user",
    note: str | None = None,
    now: str | None = None,
) -> bool:
    """Transition an open or planned item to fixed, preserving any prior plan in resolution and history."""
    state = item.get("state")
    if state == "fixed":
        existing = item.get("resolution") or {}
        if existing.get("commit") == commit and existing.get("feature") == feature and (note is None or existing.get("note") == note):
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
    extra = {"plan": prior_plan} if prior_plan is not None else None
    _append_history(item, action="closed", by=by, from_state=state, to_state="fixed", note=note, now=stamp, extra=extra)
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
    if not isinstance(version, int) or isinstance(version, bool) or version > SCHEMA_VERSION:
        issues.append(f"{prefix}: unsupported schema_version {version!r}")
    if item.get("number") != file_num:
        issues.append(f"{prefix}: number {item.get('number')!r} does not match filename {file_num}.json")
    uid = item.get("uid")
    if not is_uid(uid):
        issues.append(f"{prefix}: invalid uid {uid!r}")
    if item.get("type") not in TYPES:
        issues.append(f"{prefix}: invalid type {item.get('type')!r}")
    if item.get("impact") not in IMPACTS:
        issues.append(f"{prefix}: invalid impact {item.get('impact')!r}")
    state = item.get("state")
    if state not in STATES:
        issues.append(f"{prefix}: invalid state {state!r}")
    plan = item.get("plan")
    resolution = item.get("resolution")
    if state == "planned":
        if not isinstance(plan, dict) or not plan.get("epic") or not plan.get("feature"):
            issues.append(f"{prefix}: state 'planned' requires non-null plan with epic and feature")
    elif plan is not None:
        issues.append(f"{prefix}: state {state!r} must have plan null")
    if state in ("fixed", "dismissed"):
        if not isinstance(resolution, dict) or resolution.get("kind") != state:
            issues.append(f"{prefix}: state {state!r} requires resolution with kind {state!r}")
    elif resolution is not None:
        issues.append(f"{prefix}: state {state!r} must have resolution null")


def validate_backlogs(cfab_dir: Path) -> list[str]:
    """Validate every backlog in the store and return human-readable drift lines."""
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
                    if not isinstance(ver, int) or isinstance(ver, bool) or ver > SCHEMA_VERSION:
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
            while isinstance(cur, int) and cur in parsed_items:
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
