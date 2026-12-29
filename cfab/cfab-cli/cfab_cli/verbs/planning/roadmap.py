"""Roadmap write verbs: an epic's roadmaps under ``planning/epics/{epic}/roadmaps/{slug}/``.

Every write takes the epic's ``epic.json`` lock (a log entry also that of each feature whose
follow-up it absorbs) and reads, checks and stages inside it, so a refusal writes nothing. Only an unknown epic is refused before
the lock, because the lock is that epic's ``epic.json``. No roadmap verb writes ``epic.json``
or ``epics.json``.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any, Optional

import click

from ...config import CFAB_DIR
from ...engine.executed import latest_sign_off
from ...engine.hooks import now_utc
from ...engine.transaction import Transaction
from ...io.json_ops import read_json
from ...validation.errors import IntegrityError, PreconditionError, ValidationError
from ...views import roadmap_model as rm
from ...views.test_config import token_for_bytes
from ... import envelope as env
from ... import error_mapping
from .hand_off import mark

EMPTY_LOG = {"schema_version": rm.SCHEMA_VERSION, "entries": []}


def available_epics(cfab_dir: Path) -> list[str]:
    """Registry slugs whose ``epic.json`` exists, in registry order."""
    planning_dir = cfab_dir / "planning"
    try:
        registry = json.loads((planning_dir / "epics.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    entries = registry.get("epics") if isinstance(registry, dict) else None
    slugs = []
    for entry in entries if isinstance(entries, list) else []:
        slug = entry.get("slug") if isinstance(entry, dict) else None
        if rm.safe_epic(slug) and (planning_dir / "epics" / slug / "epic.json").is_file():
            slugs.append(slug)
    return slugs


def epic_dir_for(cfab_dir: Path, epic: str, verb: str) -> Path:
    """The epic folder; an unsafe or unknown epic is refused before any path is built from it."""
    if rm.safe_epic(epic):
        epic_dir = cfab_dir / "planning" / "epics" / epic
        if (epic_dir / "epic.json").is_file():
            return epic_dir
    raise PreconditionError(
        f"{verb}: epic '{epic}' not found",
        details={"epic": epic, "available_epics": available_epics(cfab_dir)},
    )


def roadmap_slugs(epic_dir: Path) -> list[str]:
    """Folders under ``roadmaps/`` that hold a ``roadmap.json``, by slug."""
    root = epic_dir / "roadmaps"
    if not root.is_dir():
        return []
    return sorted(
        child.name for child in root.iterdir()
        if rm.is_roadmap_slug(child.name) and (child / "roadmap.json").is_file()
    )


def feature_slugs(epic_dir: Path) -> set[str]:
    """The epic's live features: delete-feature drops the epic.json entry first, so a folder alone may be a leftover."""
    epic = read_json(epic_dir / "epic.json")
    entries = epic.get("features") if isinstance(epic, dict) else None
    listed = [e.get("slug") for e in entries if isinstance(e, dict)] if isinstance(entries, list) else []
    return {slug for slug in listed if rm.safe_epic(slug) and (epic_dir / "features" / slug / "feature.json").is_file()}


def check_name(value: str, kind: str, verb: str) -> None:
    valid = rm.is_roadmap_slug(value) if kind == "roadmap" else rm.is_doc_name(value)
    if not valid:
        raise ValidationError(
            f"{verb}: {kind} name '{value}' fails ^[a-z0-9][a-z0-9-]{{0,63}}$",
            details={"reason": "bad_name", kind: value},
        )


def roadmap_dir_for(epic_dir: Path, epic: str, slug: str, verb: str) -> Path:
    check_name(slug, "roadmap", verb)
    roadmap_dir = epic_dir / "roadmaps" / slug
    if not (roadmap_dir / "roadmap.json").is_file():
        raise PreconditionError(
            f"{verb}: roadmap '{slug}' not found in epic '{epic}'",
            details={"epic": epic, "roadmap": slug, "available_roadmaps": roadmap_slugs(epic_dir)},
        )
    return roadmap_dir


def read_source_bytes(source: str, option: str, verb: str) -> bytes:
    if source == "-":
        return click.get_binary_stream("stdin").read()
    path = Path(source)
    if not path.is_file():
        raise PreconditionError(f"{verb}: {option} not found: {source}", details={option.lstrip("-").replace("-", "_"): source})
    return path.read_bytes()


class SourceInput:
    """The caller's input, read before the epic lock so a slow stdin never holds it; its refusal waits for the lock."""

    def __init__(self, source: str, option: str, verb: str) -> None:
        self.option, self.verb = option, verb
        self._error: Optional[Exception] = None
        self._data = b""
        try:
            self._data = read_source_bytes(source, option, verb)
        except Exception as exc:  # noqa: BLE001 -- raised again inside the lock
            self._error = exc

    def bytes(self) -> bytes:
        if self._error is not None:
            raise self._error
        return self._data

    def json(self) -> dict[str, Any]:
        return parse_json_source(self.bytes(), self.option, self.verb)


def parse_json_source(data: bytes, option: str, verb: str) -> dict[str, Any]:
    try:
        parsed = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise ValidationError(f"{verb}: {option} is not valid JSON: {exc}", details={"reason": "bad_json"})
    if not isinstance(parsed, dict):
        raise ValidationError(f"{verb}: {option} must hold a JSON object", details={"reason": "bad_json"})
    return parsed


def stage_roadmap(txn: Transaction, path: Path, doc: dict[str, Any]) -> str:
    """The token is taken from the staged bytes, so it always matches the file the write leaves."""
    data = rm.encode(doc)
    txn.write_bytes(path, data)
    return token_for_bytes(data)


def refuse_newer(doc: Any, verb: str, slug: str, what: str = "roadmap.json") -> None:
    if rm.is_newer_schema(doc):
        raise PreconditionError(
            f"{verb}: {what} of roadmap '{slug}' was {rm.NEWER_SCHEMA_MESSAGE}",
            details={"reason": "newer_schema", "roadmap": slug},
        )


def refuse_problems(problems: list[dict[str, Any]], slug: str, verb: str) -> None:
    if problems:
        raise ValidationError(
            f"{verb}: roadmap '{slug}' has {len(problems)} problem(s)",
            details={"roadmap": slug, "problems": problems},
        )


class RemovalError(Exception):
    """A removal inside the lock failed; answered as IO_ERROR naming the path."""

    def __init__(self, path: Path, exc: OSError) -> None:
        super().__init__(f"could not remove {path}: {exc}")
        self.path = path


def emit_error(verb: str, exc: Exception) -> None:
    if isinstance(exc, RemovalError):
        env.error(verb, env.EC_IO, f"{verb}: {exc}", details={"path": str(exc.path)}, exit_code=env.EXIT_IO)
    error_mapping.emit_mapped_error(verb, exc)


def read_features(epic_dir: Path, slugs: list[str]) -> dict[str, Optional[dict[str, Any]]]:
    """Each linked feature's parsed ``feature.json``, or None when it is missing or unreadable."""
    features: dict[str, Optional[dict[str, Any]]] = {}
    for slug in slugs:
        try:
            data = json.loads((epic_dir / "features" / slug / "feature.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = None
        features[slug] = data if isinstance(data, dict) else None
    return features


def snapshot_of(epic_dir: Path, doc: dict[str, Any]) -> dict[str, Any]:
    items, _issues = rm.derive_items(doc, read_features(epic_dir, rm.linked_slugs(doc)), None)
    return rm.status_snapshot(items)


def read_stored(roadmap_path: Path, verb: str, slug: str) -> tuple[bytes, Optional[dict[str, Any]]]:
    """The stored bytes and their document (None when they do not parse); a newer file is refused."""
    data = roadmap_path.read_bytes()
    doc, _problems = rm.parse_stored(data)
    refuse_newer(doc, verb, slug)
    return data, doc


def read_log(log_path: Path, verb: str, slug: str) -> dict[str, Any]:
    """The stored log; a missing one starts empty and an unparseable or newer one is refused."""
    if not log_path.exists():
        return dict(EMPTY_LOG, entries=[])
    log = rm.parse_log(log_path.read_bytes())
    if log is None:
        raise IntegrityError(
            f"{verb}: log.json of roadmap '{slug}' cannot be read",
            details={"reason": "log_unreadable", "roadmap": slug},
        )
    refuse_newer(log, verb, slug, "log.json")
    return log


def doc_names(roadmap_dir: Path) -> list[str]:
    docs = roadmap_dir / "docs"
    if not docs.is_dir():
        return []
    return sorted(p.stem for p in docs.glob("*.md") if p.is_file() and rm.is_doc_name(p.stem))


def stamp_new_asks(doc: dict[str, Any], now: str) -> None:
    for entry in doc.get("asks") or []:
        entry["opened_at"] = now
        entry["closed_at"] = None if entry.get("status") == "open" else now


@click.command("create-roadmap")
@click.argument("epic")
@click.argument("slug")
@click.argument("name")
@click.option("--summary", default=None, help="One-line summary; wins over the file's summary.")
@click.option("--roadmap-file", "roadmap_file", default=None, help="Seed lanes, items and asks: a JSON path, or '-' for stdin.")
@click.pass_context
def create_roadmap(ctx: click.Context, epic: str, slug: str, name: str, summary: Optional[str],
                   roadmap_file: Optional[str]) -> None:
    """Create a roadmap with its empty log, optionally seeded from a JSON file."""
    verb = "create-roadmap"
    cfab_dir: Path = ctx.obj.get("cfab_dir", CFAB_DIR)
    try:
        source = SourceInput(roadmap_file, "--roadmap-file", verb) if roadmap_file is not None else None
        epic_dir = epic_dir_for(cfab_dir, epic, verb)
        with Transaction(cfab_dir, lock_files=[epic_dir / "epic.json"]) as txn:
            epic_dir_for(cfab_dir, epic, verb)
            check_name(slug, "roadmap", verb)
            raw = source.json() if source is not None else {}
            roadmap_dir = epic_dir / "roadmaps" / slug
            roadmap_path = roadmap_dir / "roadmap.json"
            log_path = roadmap_dir / "log.json"
            if roadmap_dir.exists():
                details: dict[str, Any] = {"reason": "roadmap_exists", "epic": epic, "roadmap": slug}
                if not roadmap_path.is_file():
                    details["leftover"] = True
                raise PreconditionError(f"{verb}: roadmap '{slug}' already exists in epic '{epic}'", details=details)
            doc, problems = rm.normalize_input(raw, slug=slug)
            doc["name"] = name
            if summary is not None:
                doc["summary"] = summary
            doc["status"] = "active"
            for key in ("lanes", "items", "asks"):
                doc.setdefault(key, [])
            problems += rm.validate_roadmap(doc, slug=slug, stored=False, features=feature_slugs(epic_dir))
            refuse_problems(problems, slug, verb)
            now = now_utc()
            stamp_new_asks(doc, now)
            stored = rm.canonical({"schema_version": rm.SCHEMA_VERSION, "slug": slug, "created_at": now,
                                   "updated_at": now, **doc})
            token = stage_roadmap(txn, roadmap_path, stored)
            txn.write_bytes(log_path, rm.encode(EMPTY_LOG))
    except Exception as exc:
        emit_error(verb, exc)

    env.success(
        verb,
        statuses={slug: "active"},
        files_touched=[str(roadmap_path), str(log_path)],
        extra={"extra": {"token": token}},
    )


def parse_roadmap_item(value: str, verb: str) -> tuple[str, str]:
    parts = value.split("/")
    if len(parts) != 2 or not rm.is_roadmap_slug(parts[0]) or not rm.is_item_id(parts[1]):
        raise ValidationError(
            f"{verb}: --roadmap-item '{value}' is not <roadmap>/<item>",
            details={"reason": "bad_roadmap_item", "roadmap_item": value},
        )
    return parts[0], parts[1]


def find_item(doc: dict[str, Any], item_id: str) -> Optional[dict[str, Any]]:
    for entry in doc.get("items") or []:
        if isinstance(entry, dict) and isinstance(entry.get("id"), str) and entry["id"].lower() == item_id.lower():
            return entry
    return None


def check_roadmap_item(epic_dir: Path, epic: str, value: str, verb: str) -> tuple[str, str]:
    """The format, roadmap and item checks a promotion makes before its lock; an unparseable file is left to link_item."""
    slug, item_id = parse_roadmap_item(value, verb)
    roadmap_path = roadmap_dir_for(epic_dir, epic, slug, verb) / "roadmap.json"
    doc, _problems = rm.parse_stored(roadmap_path.read_bytes())
    if doc is not None and isinstance(doc.get("items"), list) and find_item(doc, item_id) is None:
        raise PreconditionError(
            f"{verb}: item '{item_id}' not found in roadmap '{slug}'",
            details={"roadmap": slug, "item": item_id, "available_items": [
                e.get("id") for e in doc["items"] if isinstance(e, dict)]},
        )
    return slug, item_id


def link_item(txn: Transaction, epic_dir: Path, slug: str, item_id: str, feature: str, now: str,
              verb: str) -> tuple[Path, dict[str, Any]]:
    """Link one roadmap item to the feature the caller's Transaction creates; stages the roadmap only."""
    roadmap_path = epic_dir / "roadmaps" / slug / "roadmap.json"
    if not roadmap_path.is_file():
        raise PreconditionError(f"{verb}: roadmap '{slug}' not found",
                                details={"roadmap": slug, "available_roadmaps": roadmap_slugs(epic_dir)})
    doc, problems = rm.parse_stored(roadmap_path.read_bytes())
    refuse_newer(doc, verb, slug)
    if doc is not None:
        problems = rm.validate_roadmap(doc, slug=slug, stored=True)
    if problems:
        raise IntegrityError(f"{verb}: roadmap '{slug}' fails validation",
                             details={"reason": "roadmap_invalid", "roadmap": slug, "problems": problems})
    entry = find_item(doc, item_id)
    if entry is None:
        raise PreconditionError(
            f"{verb}: item '{item_id}' not found in roadmap '{slug}'",
            details={"roadmap": slug, "item": item_id, "available_items": [e.get("id") for e in doc["items"]]},
        )
    if entry.get("feature") is not None:
        raise PreconditionError(
            f"{verb}: item '{entry['id']}' of roadmap '{slug}' is already linked to feature '{entry['feature']}'",
            details={"reason": "item_already_linked", "roadmap": slug, "item": entry["id"],
                     "feature": entry["feature"]},
        )
    previous = entry.pop("stub_status", None)
    entry["feature"] = feature
    doc["updated_at"] = now
    problems = rm.validate_roadmap(doc, slug=slug, stored=True)
    if problems:
        raise PreconditionError(f"{verb}: linking '{entry['id']}' would break roadmap '{slug}'",
                                details={"roadmap": slug, "problems": problems})
    stage_roadmap(txn, roadmap_path, rm.canonical(doc))
    return roadmap_path, {"roadmap": slug, "item": entry["id"], "previous_stub_status": previous}


def delete_summary(feature: str, ids: list[str]) -> str:
    summary = f"Feature {feature} deleted; unlinked {', '.join(ids)}"
    limit = rm.LOG_LIMITS["summary"]
    return summary if len(summary) <= limit else summary[:limit - 1] + "\u2026"


def unlink_feature(txn: Transaction, epic_dir: Path, feature: str,
                   now: str) -> tuple[list[Path], list[dict[str, str]], list[dict[str, str]]]:
    """Turn every item linking *feature* into an idea stub and log it; returns (staged paths, unlinked, skipped)."""
    staged: list[Path] = []
    unlinked: list[dict[str, str]] = []
    skipped: list[dict[str, str]] = []
    for slug in roadmap_slugs(epic_dir):
        # A roadmap never blocks deleting a feature: one that cannot be rewritten safely is skipped and named.
        try:
            reason = _unlink_one(txn, epic_dir, slug, feature, now, staged, unlinked)
        except Exception:  # noqa: BLE001
            reason = "unreadable"
        if reason is not None:
            skipped.append({"roadmap": slug, "reason": reason})
    return staged, unlinked, skipped


def _unlink_one(txn: Transaction, epic_dir: Path, slug: str, feature: str, now: str,
                staged: list[Path], unlinked: list[dict[str, str]]) -> Optional[str]:
    roadmap_dir = epic_dir / "roadmaps" / slug
    doc, problems = rm.parse_stored((roadmap_dir / "roadmap.json").read_bytes())
    if doc is None:
        return "unreadable"
    if rm.is_newer_schema(doc):
        return "newer_schema"
    items = doc.get("items") if isinstance(doc.get("items"), list) else []
    matches = [e for e in items if isinstance(e, dict) and e.get("feature") == feature]
    if not matches:
        return None
    log_path = roadmap_dir / "log.json"
    log = rm.parse_log(log_path.read_bytes()) if log_path.exists() else dict(EMPTY_LOG, entries=[])
    if log is None:
        return "log_unreadable"
    if rm.is_newer_schema(log):
        return "newer_schema"
    for entry in matches:
        entry.pop("feature")
        entry["stub_status"] = "idea"
    doc["updated_at"] = now
    if rm.validate_roadmap(doc, slug=slug, stored=True):
        return "invalid"
    ids = [entry["id"] for entry in matches]
    log["entries"].append(rm.log_entry(
        rm.next_seq(log["entries"]), now, summary=delete_summary(feature, ids), by="delete-feature", items=ids,
        snapshot=snapshot_of(epic_dir, doc),
    ))
    stage_roadmap(txn, roadmap_dir / "roadmap.json", rm.canonical(doc))
    txn.write_bytes(log_path, rm.encode(log))
    staged.extend([roadmap_dir / "roadmap.json", log_path])
    unlinked.extend({"roadmap": slug, "item": item_id} for item_id in ids)
    return None


def stamp_refined_asks(doc: dict[str, Any], stored_asks: dict[str, dict[str, Any]], now: str) -> tuple[list[str], list[str]]:
    """Set each ask's timestamps against the stored ask of the same exact id; returns (opened, closed) ids."""
    opened: list[str] = []
    closed: list[str] = []
    for entry in doc.get("asks") or []:
        before = stored_asks.get(entry.get("id"))
        status = entry.get("status")
        if before is None:
            entry["opened_at"] = now
            entry["closed_at"] = None if status == "open" else now
            (opened if status == "open" else closed).append(entry["id"])
            continue
        entry["opened_at"] = _stored_time(before.get("opened_at"), now)
        was_open = before.get("status") == "open"
        if status == "open":
            entry["closed_at"] = None
            if not was_open:
                opened.append(entry["id"])
        elif was_open:
            entry["closed_at"] = now
            closed.append(entry["id"])
        else:
            entry["closed_at"] = _stored_time(before.get("closed_at"), now)
    return opened, closed


def _stored_time(value: Any, now: str) -> str:
    # A hand-broken stored timestamp is restamped, so the repair path never writes a file the readers refuse.
    return value if isinstance(value, str) else now


def _stored_canonical(item: dict[str, Any]) -> Optional[dict[str, Any]]:
    # A hand-broken stored item (a depends_on that is not a list) reads as changed rather than failing the repair.
    try:
        return rm.canonical_item(item)
    except (TypeError, ValueError):
        return None


def item_diff(before: list[Any], after: list[dict[str, Any]]) -> dict[str, list[str]]:
    old = {e["id"]: _stored_canonical(e) for e in before if isinstance(e, dict) and isinstance(e.get("id"), str)}
    new = {e["id"]: e for e in after}
    return {
        "items_added": [i for i in new if i not in old],
        "items_removed": [i for i in old if i not in new],
        "items_changed": [i for i in new if i in old and old[i] != new[i]],
    }


@click.command("refine-roadmap")
@click.argument("epic")
@click.argument("slug")
@click.option("--roadmap-file", "roadmap_file", required=True,
              help="The whole roadmap (show roadmap's data works as is): a JSON path, or '-' for stdin.")
@click.option("--base-token", "base_token", default=None,
              help="The token from show roadmap; the write is refused when roadmap.json changed since.")
@click.pass_context
def refine_roadmap(ctx: click.Context, epic: str, slug: str, roadmap_file: str, base_token: Optional[str]) -> None:
    """Replace a roadmap's name, summary, status, lanes, items and asks; also the repair path for a broken file."""
    verb = "refine-roadmap"
    cfab_dir: Path = ctx.obj.get("cfab_dir", CFAB_DIR)
    try:
        source = SourceInput(roadmap_file, "--roadmap-file", verb)
        epic_dir = epic_dir_for(cfab_dir, epic, verb)
        with Transaction(cfab_dir, lock_files=[epic_dir / "epic.json"]) as txn:
            epic_dir_for(cfab_dir, epic, verb)
            roadmap_path = roadmap_dir_for(epic_dir, epic, slug, verb) / "roadmap.json"
            raw = source.json()
            data, stored = read_stored(roadmap_path, verb, slug)
            current = token_for_bytes(data)
            if base_token is not None and base_token != current:
                raise PreconditionError(
                    f"{verb}: stale base token — roadmap '{slug}' changed since it was read",
                    details={"reason": "stale_base_token", "current_token": current},
                )
            doc, problems = rm.normalize_input(raw, slug=slug)
            problems += rm.validate_roadmap(doc, slug=slug, stored=False, features=feature_slugs(epic_dir))
            refuse_problems(problems, slug, verb)
            now = now_utc()
            stored = stored or {}
            asks = stored.get("asks")
            stored_asks = {a["id"]: a for a in asks if isinstance(a, dict) and isinstance(a.get("id"), str)} \
                if isinstance(asks, list) else {}
            opened, closed = stamp_refined_asks(doc, stored_asks, now)
            created_at = stored.get("created_at") if isinstance(stored.get("created_at"), str) else now
            new_doc = rm.canonical({"schema_version": rm.SCHEMA_VERSION, "slug": slug, "created_at": created_at,
                                    "updated_at": now, **doc})
            stored_items = stored.get("items") if isinstance(stored.get("items"), list) else []
            diff = {**item_diff(stored_items, new_doc["items"]), "asks_opened": opened, "asks_closed": closed}
            staged_problems = rm.validate_roadmap(new_doc, slug=slug, stored=True)
            if staged_problems:
                raise IntegrityError(f"{verb}: the refined roadmap '{slug}' would not read back",
                                     details={"roadmap": slug, "problems": staged_problems})
            token = stage_roadmap(txn, roadmap_path, new_doc)
    except Exception as exc:
        emit_error(verb, exc)

    env.success(verb, statuses={slug: new_doc["status"]}, files_touched=[str(roadmap_path)],
                extra={"extra": {"token": token, "diff": diff}})


@click.command("write-roadmap-doc")
@click.argument("epic")
@click.argument("roadmap")
@click.argument("doc")
@click.option("--body-file", "body_file", required=True, help="The document body: a path, or '-' for stdin.")
@click.pass_context
def write_roadmap_doc(ctx: click.Context, epic: str, roadmap: str, doc: str, body_file: str) -> None:
    """Create or replace a roadmap document with exactly the given bytes."""
    verb = "write-roadmap-doc"
    cfab_dir: Path = ctx.obj.get("cfab_dir", CFAB_DIR)
    try:
        source = SourceInput(body_file, "--body-file", verb)
        epic_dir = epic_dir_for(cfab_dir, epic, verb)
        with Transaction(cfab_dir, lock_files=[epic_dir / "epic.json"]) as txn:
            epic_dir_for(cfab_dir, epic, verb)
            roadmap_dir = roadmap_dir_for(epic_dir, epic, roadmap, verb)
            check_name(doc, "doc", verb)
            body = source.bytes()
            if not body.strip():
                raise ValidationError(f"{verb}: the body is empty", details={"reason": "empty_body", "doc": doc})
            try:
                body.decode("utf-8")
            except UnicodeDecodeError:
                raise ValidationError(f"{verb}: the body is not UTF-8", details={"reason": "not_utf8", "doc": doc})
            read_stored(roadmap_dir / "roadmap.json", verb, roadmap)
            doc_path = roadmap_dir / "docs" / f"{doc}.md"
            created = not doc_path.exists()
            txn.write_bytes(doc_path, body)
    except Exception as exc:
        emit_error(verb, exc)

    env.success(
        verb,
        statuses={doc: "created" if created else "replaced"},
        files_touched=[str(doc_path)],
        extra={"extra": {"created": created, "bytes": len(body)}},
    )


@click.command("delete-roadmap-doc")
@click.argument("epic")
@click.argument("roadmap")
@click.argument("doc")
@click.pass_context
def delete_roadmap_doc(ctx: click.Context, epic: str, roadmap: str, doc: str) -> None:
    """Remove one roadmap document."""
    verb = "delete-roadmap-doc"
    cfab_dir: Path = ctx.obj.get("cfab_dir", CFAB_DIR)
    try:
        epic_dir = epic_dir_for(cfab_dir, epic, verb)
        with Transaction(cfab_dir, lock_files=[epic_dir / "epic.json"]):
            epic_dir_for(cfab_dir, epic, verb)
            roadmap_dir = roadmap_dir_for(epic_dir, epic, roadmap, verb)
            check_name(doc, "doc", verb)
            read_stored(roadmap_dir / "roadmap.json", verb, roadmap)
            doc_path = roadmap_dir / "docs" / f"{doc}.md"
            if not doc_path.is_file():
                raise PreconditionError(
                    f"{verb}: document '{doc}' not found in roadmap '{roadmap}'",
                    details={"roadmap": roadmap, "doc": doc, "available_docs": doc_names(roadmap_dir)},
                )
            try:
                doc_path.unlink()
            except OSError as exc:
                raise RemovalError(doc_path, exc)
    except Exception as exc:
        emit_error(verb, exc)

    env.success(verb, statuses={doc: "deleted"}, files_touched=[str(doc_path)])


def _absorbed_pairs(raw: Any) -> set[tuple[str, str]]:
    pairs = raw.get("absorbed") if isinstance(raw, dict) else None
    return {
        (pair["run_id"], pair["signed_at"]) for pair in (pairs if isinstance(pairs, list) else [])
        if isinstance(pair, dict) and isinstance(pair.get("run_id"), str) and isinstance(pair.get("signed_at"), str)
    }


def _absorbed_entries(feature: Optional[dict[str, Any]], pairs: set[tuple[str, str]]) -> list[dict[str, Any]]:
    """The feature's runs whose latest sign-off is one of the absorbed pairs."""
    runs = (feature or {}).get("factory_runs")
    return [
        run for run in (runs if isinstance(runs, list) else [])
        if isinstance(run, dict) and (run.get("run_id"), (latest_sign_off(run) or {}).get("signed_at")) in pairs
    ]


def _absorbing_features(epic_dir: Path, source: SourceInput) -> list[str]:
    """The features whose lock the log entry needs; a bad entry names none here and is refused inside the lock."""
    try:
        pairs = _absorbed_pairs(source.json())
        features = read_features(epic_dir, sorted(feature_slugs(epic_dir))) if pairs else {}
    except (OSError, ValueError, ValidationError):
        return []
    return [slug for slug, feature in features.items() if _absorbed_entries(feature, pairs)]


def _mark_absorbed(txn: Transaction, epic_dir: Path, slugs: list[str], raw: dict[str, Any], roadmap: str,
                   at: str) -> tuple[list[dict[str, str]], list[str]]:
    """Stage ``handled`` on each absorbed follow-up, read again because a newer sign-off may have arrived meanwhile."""
    handled: list[dict[str, str]] = []
    touched: list[str] = []
    pairs = _absorbed_pairs(raw)
    for slug, feature in read_features(epic_dir, slugs).items():
        entries = _absorbed_entries(feature, pairs)
        for entry in entries:
            mark(entry, "handled", latest_sign_off(entry)["signed_at"], at, f"roadmap:{roadmap}")
            handled.append({"feature": slug, "run_id": entry["run_id"]})
        if entries:
            path = epic_dir / "features" / slug / "feature.json"
            feature["updated_at"] = at
            txn.write_json(path, feature)
            touched.append(str(path))
    return handled, touched


@click.command("append-roadmap-log")
@click.argument("epic")
@click.argument("roadmap")
@click.option("--entry-file", "entry_file", required=True, help="The log entry as JSON: a path, or '-' for stdin.")
@click.pass_context
def append_roadmap_log(ctx: click.Context, epic: str, roadmap: str, entry_file: str) -> None:
    """Append one entry, with a status snapshot of the roadmap, to its log, and mark the follow-ups it absorbs."""
    verb = "append-roadmap-log"
    cfab_dir: Path = ctx.obj.get("cfab_dir", CFAB_DIR)
    try:
        source = SourceInput(entry_file, "--entry-file", verb)
        epic_dir = epic_dir_for(cfab_dir, epic, verb)
        absorbing = _absorbing_features(epic_dir, source)
        locks = [epic_dir / "epic.json", *(epic_dir / "features" / slug / "feature.json" for slug in absorbing)]
        with Transaction(cfab_dir, lock_files=locks) as txn:
            epic_dir_for(cfab_dir, epic, verb)
            roadmap_dir = roadmap_dir_for(epic_dir, epic, roadmap, verb)
            raw = source.json()
            problems = rm.validate_log_input(raw)
            if problems:
                raise ValidationError(f"{verb}: the entry has {len(problems)} problem(s)",
                                      details={"roadmap": roadmap, "problems": problems})
            data, doc = read_stored(roadmap_dir / "roadmap.json", verb, roadmap)
            stored_problems = rm.validate_bytes(data, slug=roadmap)[1]
            if stored_problems:
                raise IntegrityError(
                    f"{verb}: roadmap '{roadmap}' fails validation, so its snapshot cannot be trusted",
                    details={"roadmap": roadmap, "problems": stored_problems},
                )
            log_path = roadmap_dir / "log.json"
            log = read_log(log_path, verb, roadmap)
            seq = rm.next_seq(log["entries"])
            at = now_utc()
            log["entries"].append(rm.log_entry(
                seq, at, summary=raw["summary"], by=raw.get("by") or rm.DEFAULT_LOG_BY,
                changes=raw.get("changes"), items=raw.get("items"), docs=raw.get("docs"),
                absorbed=raw.get("absorbed"), snapshot=snapshot_of(epic_dir, doc),
            ))
            handled, touched = _mark_absorbed(txn, epic_dir, absorbing, raw, roadmap, at)
            txn.write_bytes(log_path, rm.encode(log))
    except Exception as exc:
        emit_error(verb, exc)

    env.success(verb, statuses={roadmap: "logged"}, files_touched=[*touched, str(log_path)],
                extra={"extra": {"seq": seq, "at": at, "hand_offs_handled": handled}})


@click.command("delete-roadmap")
@click.argument("epic")
@click.argument("slug")
@click.pass_context
def delete_roadmap(ctx: click.Context, epic: str, slug: str) -> None:
    """Remove a roadmap folder, or a leftover folder without roadmap.json; linked features stay."""
    verb = "delete-roadmap"
    cfab_dir: Path = ctx.obj.get("cfab_dir", CFAB_DIR)
    try:
        epic_dir = epic_dir_for(cfab_dir, epic, verb)
        with Transaction(cfab_dir, lock_files=[epic_dir / "epic.json"]):
            epic_dir_for(cfab_dir, epic, verb)
            check_name(slug, "roadmap", verb)
            roadmap_dir = epic_dir / "roadmaps" / slug
            if not roadmap_dir.is_dir():
                raise PreconditionError(
                    f"{verb}: roadmap '{slug}' not found in epic '{epic}'",
                    details={"epic": epic, "roadmap": slug, "available_roadmaps": roadmap_slugs(epic_dir)},
                )
            try:
                (roadmap_dir / "roadmap.json").unlink(missing_ok=True)
                shutil.rmtree(roadmap_dir)
            except OSError as exc:
                raise RemovalError(roadmap_dir, exc)
    except Exception as exc:
        emit_error(verb, exc)

    env.success(verb, statuses={slug: "deleted"}, files_touched=[str(roadmap_dir)])
