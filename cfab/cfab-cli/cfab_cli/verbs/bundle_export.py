"""``cfab export`` — write selected knowledge (and optionally planning) to a bundle zip.

Export only reads the store: it holds the shared store gate, writes the zip to
a temp file beside ``--out`` and renames it into place.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import shutil
import stat
import tempfile
import zipfile
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Optional, Union

import click

from .. import envelope as env
from .. import error_mapping
from ..config import CFAB_DIR
from ..engine import bundle, bundle_crypto
from ..engine import store_gate
from .. import local_config
from ..engine.prose_paths import PathMap, rewrite_json_value, scan_markdown
from ..project_resolver import folder_name, read_project_entries, resolve
from .migrate_paths import RESIDUE_CAP, legacy_roots
from ..validation.errors import PreconditionError, ValidationError

logger = logging.getLogger("cfab.verbs.export")

VERB = "export"


@dataclass
class ExportOptions:
    projects: Optional[str]
    all_projects: bool
    include_planning: bool
    out: str
    allow_residue: bool
    force: bool
    encrypt: bool = False
    epic: Optional[str] = None
    features: Optional[str] = None
    quests: Optional[str] = None
    full: bool = False


@dataclass
class _Bundle:
    """What has been written into the temp zip so far."""

    rewriter: Optional["Rewriter"] = None
    files: dict[str, dict[str, Any]] = field(default_factory=dict)
    skipped: list[dict[str, str]] = field(default_factory=list)
    bytes_uncompressed: int = 0


def _write_entry(zf: zipfile.ZipFile, name: str, data: bytes) -> None:
    zf.writestr(zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0)), data, compress_type=zipfile.ZIP_DEFLATED)


def _add(zf: zipfile.ZipFile, state: _Bundle, name: str, data: bytes) -> None:
    _write_entry(zf, name, data)
    state.files[name] = {"sha256": hashlib.sha256(data).hexdigest(), "size": len(data)}
    state.bytes_uncompressed += len(data)


def _add_file(zf: zipfile.ZipFile, state: _Bundle, name: str, path: Path) -> int:
    """Copy one file into the zip in chunks, hashing it as it is written."""
    info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
    info.compress_type = zipfile.ZIP_DEFLATED
    info.file_size = path.stat().st_size
    digest, size = hashlib.sha256(), 0
    with open(path, "rb") as src, zf.open(info, "w") as dst:
        while chunk := src.read(bundle.READ_CHUNK):
            digest.update(chunk)
            size += len(chunk)
            dst.write(chunk)
    state.files[name] = {"sha256": digest.hexdigest(), "size": size}
    state.bytes_uncompressed += size
    return size


def _selected_ids(raw: Optional[str]) -> list[str]:
    ids: list[str] = []
    for part in (raw or "").split(","):
        part = part.strip()
        if part and part not in ids:
            ids.append(part)
    return ids


def _select_projects(store: Path, opts: ExportOptions) -> list[dict[str, Any]]:
    entries = read_project_entries(store / "knowledge") or []
    if opts.all_projects or opts.full:
        for entry in entries:
            if not isinstance(entry.get("id"), str) or not bundle.is_safe_id(entry["id"]):
                raise ValidationError(
                    f"Registry project id {entry.get('id')!r} is not a safe bundle id",
                    details={"project_id": entry.get("id")},
                )
        return entries
    wanted = _selected_ids(opts.projects)
    by_id = {e.get("id"): e for e in entries}
    available = sorted(i for i in by_id if isinstance(i, str))
    for project_id in wanted:
        if not bundle.is_safe_id(project_id):
            raise ValidationError(f"Project id {project_id!r} is not a safe bundle id",
                                  details={"project_id": project_id, "available_projects": available})
        if project_id not in by_id:
            raise ValidationError(f"Unknown project {project_id!r}",
                                  details={"project_id": project_id, "available_projects": available})
    return [by_id[i] for i in wanted]


def _check_out(store: Path, opts: ExportOptions) -> Path:
    out = Path(os.path.abspath(opts.out))
    if not out.parent.is_dir():
        raise ValidationError(f"The --out directory does not exist: {out.parent}", details={"out": str(out)})
    if out.parent.resolve().is_relative_to(store) or out.resolve().is_relative_to(store):
        raise ValidationError("--out must not be inside the store", details={"out": str(out)})
    if out.exists() and not opts.force:
        raise ValidationError(f"{out} already exists; pass --force to replace it", details={"out": str(out)})
    return out


@dataclass
class EpicSelection:
    """One epic's chosen features and quests, with what the closure added and noticed."""

    slug: str
    epic_dir: Path
    epic_json: dict[str, Any]
    features: list[str]
    quests: list[str]
    items: dict[tuple[str, str], dict[str, Any]]
    quests_added: list[str]
    required_by: dict[str, list[str]]
    depends_on_not_selected: list[dict[str, Any]]


def _read_object(path: Path) -> Optional[dict[str, Any]]:
    """A regular, non-symlinked JSON file holding an object, else None."""
    if path.is_symlink() or not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _readable_epic(epics_dir: Path, slug: str) -> Optional[dict[str, Any]]:
    epic_dir = epics_dir / slug
    if epic_dir.is_symlink() or not epic_dir.is_dir():
        return None
    data = _read_object(epic_dir / "epic.json")
    return data if data is not None and data.get("slug") == slug else None


def _readable_epics(epics_dir: Path) -> list[str]:
    if epics_dir.is_symlink() or not epics_dir.is_dir():
        return []
    return sorted(p.name for p in epics_dir.iterdir()
                  if bundle.is_safe_id(p.name) and _readable_epic(epics_dir, p.name) is not None)


_ITEM_KINDS = {"feature": ("features", "feature.json"), "quest": ("quests", "quest.json")}


def _entry_slugs(epic_json: dict[str, Any], key: str) -> list[str]:
    entries = epic_json.get(key)
    slugs: list[str] = []
    for entry in entries if isinstance(entries, list) else []:
        slug = entry.get("slug") if isinstance(entry, dict) else None
        if isinstance(slug, str) and bundle.is_safe_id(slug) and slug not in slugs:
            slugs.append(slug)
    return slugs


def _item_data(epic_dir: Path, kind: str, slug: str) -> Optional[dict[str, Any]]:
    dir_name, json_name = _ITEM_KINDS[kind]
    folder = epic_dir / dir_name / slug
    if folder.is_symlink() or not folder.is_dir():
        return None
    data = _read_object(folder / json_name)
    return data if data is not None and data.get("slug") == slug else None


def _string_list(value: Any) -> list[str]:
    if isinstance(value, list) and all(isinstance(v, str) for v in value):
        return list(value)
    return []


def _ref_slugs(feature: dict[str, Any]) -> list[str]:
    refs = feature.get("quest_refs")
    slugs: list[str] = []
    for ref in refs if isinstance(refs, list) else []:
        slug = ref.get("slug") if isinstance(ref, dict) else None
        if isinstance(slug, str) and slug not in slugs:
            slugs.append(slug)
    return slugs


def _unusable_rule(folder: Path, json_name: str) -> str:
    """The import rule an unusable epic or item breaks: a missing (or symlinked) file is layout, a wrong one epic_entry."""
    path = folder / json_name
    missing = folder.is_symlink() or path.is_symlink() or not path.is_file()
    return "layout" if missing else "epic_entry"


def _unselectable_rule(epic_dir: Path, kind: str, listed: list[str], item: str) -> str:
    dir_name, json_name = _ITEM_KINDS[kind]
    return _unusable_rule(epic_dir / dir_name / item, json_name) if item in listed else "epic_entry"


def _check_bundleable(epic_json: dict[str, Any], items: dict[tuple[str, str], dict[str, Any]],
                      features: list[str], quests: list[str]) -> None:
    """Refuse the JSON values the import's validation would reject, so export never writes a bundle import refuses."""
    if not isinstance(epic_json.get("name"), str):
        raise ValidationError("The epic's epic.json has no string name", details={"rule": "epic_entry"})
    chosen = [("feature", f) for f in features] + [("quest", q) for q in quests]
    for kind, slug in chosen:
        bad = bundle.unmanifestable_fields(items[(kind, slug)])
        if bad:
            raise ValidationError(f"The {kind} {slug!r} has a {', '.join(bad)} that is not a string",
                                  details={kind: slug, "fields": bad, "rule": "manifest_entry"})
    bundled = [("epic.json", _filtered_epic_json(epic_json, features, quests))]
    bundled += [("/".join((_ITEM_KINDS[kind][0], slug, _ITEM_KINDS[kind][1])), items[(kind, slug)])
                for kind, slug in chosen]
    for rel, data in bundled:
        _refuse_unsafe_slug(rel, data)


def _refuse_unsafe_slug(rel: str, data: Any) -> None:
    bad_slug = bundle.unsafe_slug(data)
    if bad_slug is not None:
        raise ValidationError(f"{rel} holds the unsafe slug {bad_slug!r}",
                              details={"path": rel, "slug": bad_slug, "rule": "unsafe_slug"})


def _select_epic(store: Path, opts: ExportOptions) -> EpicSelection:
    """Resolve the named epic, features and quests, adding every quest a selected feature needs."""
    epics_dir = store / "planning" / "epics"
    slug = opts.epic or ""
    if not bundle.is_safe_id(slug):
        raise ValidationError(f"Epic {slug!r} is not a safe bundle id", details={"epic": slug, "rule": "unsafe_id"})
    epic_json = _readable_epic(epics_dir, slug)
    if epic_json is None:
        raise ValidationError(f"Unknown epic {slug!r}", details={
            "epic": slug, "available_epics": _readable_epics(epics_dir),
            "rule": _unusable_rule(epics_dir / slug, "epic.json")})
    epic_dir = epics_dir / slug
    order = {"feature": _entry_slugs(epic_json, "features"), "quest": _entry_slugs(epic_json, "quests")}
    items: dict[tuple[str, str], dict[str, Any]] = {}

    def selectable(kind: str, item: str) -> bool:
        if (kind, item) not in items and item in order[kind]:
            data = _item_data(epic_dir, kind, item)
            if data is not None:
                items[(kind, item)] = data
        return (kind, item) in items

    def available(kind: str) -> list[str]:
        return [item for item in order[kind] if selectable(kind, item)]

    named = {"feature": _selected_ids(opts.features), "quest": _selected_ids(opts.quests)}
    for kind in ("feature", "quest"):
        for item in named[kind]:
            if not selectable(kind, item):
                raise ValidationError(f"Unknown {kind} {item!r} in epic {slug!r}", details={
                    kind: item, f"available_{kind}s": available(kind), "rule": _unselectable_rule(epic_dir, kind, order[kind], item)})
    features = [f for f in order["feature"] if f in named["feature"]]
    required: dict[str, list[str]] = {}
    missing = []
    for feature in features:
        refs = _ref_slugs(items[("feature", feature)])
        absent = [q for q in refs if not selectable("quest", q)]
        if absent:
            missing.append({"feature": feature, "quests": absent})
        for quest in refs:
            required.setdefault(quest, []).append(feature)
    if missing:
        names = "; ".join(f"{m['feature']} needs {', '.join(m['quests'])}" for m in missing)
        raise ValidationError(f"A selected feature needs a quest this epic cannot export ({names})",
                              details={"missing_quests": missing, "rule": "quest_closure"})
    quests = [q for q in order["quest"] if q in named["quest"] or q in required]
    _check_bundleable(epic_json, items, features, quests)
    chosen = set(features)
    depends = []
    for feature in features:
        unselected = [d for d in dict.fromkeys(_string_list(items[("feature", feature)].get("depends_on")))
                      if d not in chosen]
        if unselected:
            depends.append({"feature": feature, "depends_on": unselected})
    return EpicSelection(
        slug=slug, epic_dir=epic_dir, epic_json=epic_json, features=features, quests=quests,
        items=items,
        quests_added=[q for q in quests if q in required and q not in named["quest"]],
        required_by={q: required.get(q, []) for q in quests},
        depends_on_not_selected=depends,
    )


def _validate_epic(store: Path, opts: ExportOptions) -> EpicSelection:
    for flag, given in (("--projects", opts.projects is not None), ("--all-projects", opts.all_projects),
                        ("--include-planning", opts.include_planning), ("--allow-residue", opts.allow_residue)):
        if given:
            raise ValidationError(f"--epic cannot be combined with {flag}", details={"option": flag})
    if not _selected_ids(opts.features) and not _selected_ids(opts.quests):
        raise ValidationError("Nothing to export: name features with --features or quests with --quests")
    return _select_epic(store, opts)


def _validate_full(store: Path, opts: ExportOptions) -> tuple[list[dict[str, Any]], Path]:
    for flag, given in (
        ("--projects", opts.projects is not None),
        ("--all-projects", opts.all_projects),
        ("--include-planning", opts.include_planning),
        ("--epic", opts.epic is not None),
        ("--features", opts.features is not None),
        ("--quests", opts.quests is not None),
    ):
        if given:
            raise ValidationError(f"--full cannot be combined with {flag}", details={"option": flag})
    selected = _select_projects(store, opts)
    if not (store / "planning" / "epics.json").is_file():
        raise ValidationError("--full needs planning/epics.json, which this store does not have")
    return selected, _check_out(store, opts)


def _validate(store: Path, opts: ExportOptions) -> tuple[Union[list[dict[str, Any]], EpicSelection], Path]:
    if opts.full:
        return _validate_full(store, opts)
    if opts.epic is not None:
        selection = _validate_epic(store, opts)
        return selection, _check_out(store, opts)
    if opts.features is not None or opts.quests is not None:
        flag = "--features" if opts.features is not None else "--quests"
        raise ValidationError(f"{flag} needs --epic", details={"option": flag})
    if opts.projects is not None and opts.all_projects:
        raise ValidationError("Pass --projects or --all-projects, not both")
    if not opts.all_projects and not _selected_ids(opts.projects) and not opts.include_planning:
        raise ValidationError("Nothing to export: select projects or pass --include-planning")
    selected = _select_projects(store, opts)
    if not selected and not opts.include_planning:
        raise ValidationError("Nothing to export: the registry holds no projects")
    if opts.include_planning and not (store / "planning" / "epics.json").is_file():
        raise ValidationError("--include-planning needs planning/epics.json, which this store does not have")
    return selected, _check_out(store, opts)


def _json_bytes(value: Any) -> bytes:
    return (json.dumps(value, indent=2) + "\n").encode("utf-8")


def portable_entry(entry: dict[str, Any]) -> dict[str, Any]:
    """The registry entry with its stored path reduced to the repo folder name."""
    if not isinstance(entry.get("path"), str):
        return dict(entry)
    return {**entry, "path": folder_name(entry["path"])}


def _json_strings(value: Any):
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


class Rewriter:
    """Rewrites mappable absolute paths in bundle copies and collects the unmappable residue."""

    def __init__(self, path_map: PathMap) -> None:
        self.path_map = path_map
        self.residue: list[dict[str, Any]] = []
        self.total = 0

    def markdown(self, store_rel: str, data: bytes) -> tuple[bytes, int]:
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            return data, 0
        rewrites = 0
        for hit in scan_markdown(self.path_map, text):
            if hit.token.project_id is None:
                self.residue.append({"file": store_rel, "line": hit.line, "path": hit.token.text})
            else:
                rewrites += 1
        self.total += rewrites
        rewritten, _tokens = self.path_map.rewrite(text)
        return (data if rewritten == text else rewritten.encode("utf-8")), rewrites

    def json_value(self, store_rel: str, raw: str, value: Any) -> tuple[Any, int]:
        rewrites = 0
        for string in _json_strings(value):
            for token in self.path_map.scan(string):
                if token.project_id is None:
                    self.residue.append({"file": store_rel, "line": _line_of(raw, token.text), "path": token.text})
                else:
                    rewrites += 1
        self.total += rewrites
        return rewrite_json_value(self.path_map, value), rewrites

    def knowledge_file(self, store_rel: str, rel: str, data: bytes) -> tuple[bytes, int]:
        """The bundle copy of one knowledge file; an unchanged file keeps its exact bytes."""
        if not rel.endswith(".json"):
            return self.markdown(store_rel, data)
        try:
            raw = data.decode("utf-8")
            obj = json.loads(raw)
        except (UnicodeDecodeError, ValueError):
            return data, 0
        dropped = rel == "index.json" and isinstance(obj, dict) and "path" in obj
        if dropped:
            obj = {key: value for key, value in obj.items() if key != "path"}
        rewritten, rewrites = self.json_value(store_rel, raw, obj)
        if not dropped and rewritten == obj:
            return data, rewrites
        return _json_bytes(rewritten), rewrites


def build_path_map(store: Path) -> PathMap:
    """Every registered project's resolved root and legacy root, so any of them maps to its id."""
    cfg = local_config.load()
    pairs = []
    for entry in read_project_entries(store / "knowledge") or []:
        project_id = entry.get("id")
        if not isinstance(project_id, str):
            continue
        resolved = resolve(project_id, entry, cfg)["path"]
        if resolved:
            pairs.append((project_id, resolved))
    pairs.extend(legacy_roots(store, auto_migrate=False).items())
    return PathMap.from_pairs(pairs, Path.home())


def _export_project(zf: zipfile.ZipFile, state: _Bundle, store: Path, entry: dict[str, Any]) -> dict[str, Any]:
    project_id = entry["id"]
    project_dir = store / "knowledge" / "projects" / project_id
    _add(zf, state, bundle.project_entry_name(project_id), _json_bytes(portable_entry(entry)))
    files, skipped = bundle.walk_project(project_dir)
    state.skipped.extend({"path": f"knowledge/projects/{project_id}/{s['path']}", "reason": s["reason"]}
                         for s in skipped)
    pairs, rewrites = [], 0
    for rel in files:
        data, count = state.rewriter.knowledge_file(
            f"knowledge/projects/{project_id}/{rel}", rel, (project_dir / rel).read_bytes()
        )
        rewrites += count
        _add(zf, state, bundle.knowledge_entry_name(project_id, rel), data)
        pairs.append((rel, data))
    return {"entry": entry, "files": len(files), "content_hash": bundle.content_hash(pairs), "rewrites": rewrites}


def _export_integrations(
    zf: zipfile.ZipFile, state: _Bundle, store: Path, selected_ids: set[str]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Write every integration whose participants are all selected; return (manifest items, excluded)."""
    integrations_dir = store / "knowledge" / "integrations"
    try:
        raw_index = (integrations_dir / "index.json").read_text(encoding="utf-8")
        index = json.loads(raw_index)
    except (OSError, ValueError):
        return [], []
    entries = [e for e in (index.get("integrations") or []) if isinstance(e, dict)] if isinstance(index, dict) else []
    included, excluded, bundled_entries = [], [], []
    for entry in entries:
        participants = [p for p in entry.get("projects") or [] if isinstance(p, str)]
        missing = [p for p in participants if p not in selected_ids]
        if missing or not participants:
            excluded.append({"id": entry.get("id"), "missing_projects": missing})
            continue
        integration_id = entry.get("id")
        if not isinstance(integration_id, str) or not bundle.is_safe_id(integration_id):
            raise ValidationError(f"Integration id {integration_id!r} is not a safe bundle id",
                                  details={"integration_id": integration_id})
        entry, _count = state.rewriter.json_value("knowledge/integrations/index.json", raw_index, entry)
        doc_path = integrations_dir / f"{integration_id}.md"
        doc = doc_path.read_bytes() if doc_path.is_file() and not doc_path.is_symlink() else None
        if doc is not None:
            doc, _count = state.rewriter.markdown(f"knowledge/integrations/{integration_id}.md", doc)
            _add(zf, state, bundle.integration_doc_entry_name(integration_id), doc)
        bundled_entries.append(entry)
        included.append({
            "id": integration_id,
            "projects": participants,
            "updated_at": entry.get("updated_at"),
            "documented_at": entry.get("documented_at"),
            "content_hash": bundle.integration_hash(integration_id, entry, doc),
        })
    if bundled_entries:
        _add(zf, state, bundle.integrations_index_entry_name(), _json_bytes({"integrations": bundled_entries}))
    return included, excluded


def _parsed_time(value: Any) -> Optional[datetime]:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def latest_timestamp(values: list[Any]) -> Optional[str]:
    """The latest parseable timestamp among *values*, as originally spelled."""
    dated = [(parsed, value) for value in values if (parsed := _parsed_time(value)) is not None]
    return max(dated)[1] if dated else None


def _check_registry_file(path: Path, rel: str) -> None:
    """Import checks the slugs of these files at any depth, so a bad one is refused here and not on the other machine."""
    if bundle.is_planning_registry(rel):
        _refuse_unsafe_slug(rel, bundle.parsed_json(path.read_bytes()))


def _export_planning(zf: zipfile.ZipFile, state: _Bundle, store: Path) -> dict[str, Any]:
    planning_dir = store / "planning"
    files, skipped = bundle.walk_planning(planning_dir)
    state.skipped.extend({"path": f"planning/{s['path']}", "reason": s["reason"]} for s in skipped)
    total = 0
    for rel in files:
        _check_registry_file(planning_dir / rel, f"planning/{rel}")
        total += _add_file(zf, state, bundle.planning_entry_name(rel), planning_dir / rel)
    try:
        epics = json.loads((planning_dir / "epics.json").read_text(encoding="utf-8")).get("epics") or []
    except (OSError, ValueError, AttributeError):
        epics = []
    epics = [e for e in epics if isinstance(e, dict)]
    return {
        "epic_count": len(epics),
        "file_count": len(files),
        "bytes": total,
        "latest_updated_at": latest_timestamp([e.get("updated_at") for e in epics]),
    }


def _size_warnings(state: _Bundle) -> list[str]:
    warnings = []
    entries = len(state.files) + 1
    if entries > bundle.DEFAULT_MAX_BUNDLE_ENTRIES:
        warnings.append(f"The bundle holds {entries} entries, more than the default entry cap of "
                        f"{bundle.DEFAULT_MAX_BUNDLE_ENTRIES}; a recipient needs {bundle.MAX_ENTRIES_ENV} raised")
    if state.bytes_uncompressed > bundle.DEFAULT_MAX_BUNDLE_BYTES:
        warnings.append(f"The bundle holds {state.bytes_uncompressed} uncompressed bytes, more than the default "
                        f"byte cap of {bundle.DEFAULT_MAX_BUNDLE_BYTES}; a recipient needs {bundle.MAX_BYTES_ENV} raised")
    return warnings


def _snapshot_project_backlog(backlogs_dir: Path, project_id: str) -> tuple[list[tuple[str, bytes, dict[str, Any]]], list[dict[str, str]]]:
    """Read and validate one project's backlog files under a shared advisory lock."""
    from ..engine.transaction import shared_advisory_lock

    proj_dir = backlogs_dir / project_id
    meta_file = proj_dir / "backlog.json"
    lock_file = meta_file.with_name(meta_file.name + ".lock")
    for attempt in range(EPIC_EXPORT_ATTEMPTS):
        with shared_advisory_lock(meta_file) as locked:
            try:
                proj_files, proj_skipped = bundle.walk_project_backlog(backlogs_dir, project_id)
                records: list[tuple[str, bytes, dict[str, Any]]] = []
                for rel in proj_files:
                    raw = (backlogs_dir / rel).read_bytes()
                    entry_name = bundle.backlog_entry_name(rel)
                    try:
                        _ref, parsed = bundle.validate_backlog_entry(entry_name, raw)
                    except ValidationError as exc:
                        raise PreconditionError(
                            f"Cannot export backlog file backlogs/{rel}: {exc.message}",
                            details={"reason": "invalid_backlog", "path": f"backlogs/{rel}", **(exc.details or {})},
                        ) from exc
                    records.append((rel, raw, parsed))
            except FileNotFoundError:
                if attempt < EPIC_EXPORT_ATTEMPTS - 1:
                    continue
                raise PreconditionError(
                    f"Backlog for project {project_id!r} changed while exporting; run the export again",
                    details={"project_id": project_id, "rule": "store_changed"},
                )
            if not locked and lock_file.exists():
                continue
            return records, proj_skipped
    raise PreconditionError(
        f"Backlog for project {project_id!r} kept changing while exporting; run the export again",
        details={"project_id": project_id, "rule": "store_changed"},
    )


def _export_backlogs(zf: zipfile.ZipFile, state: _Bundle, store: Path) -> tuple[dict[str, Any], int]:
    """Copy every valid backlog file byte-for-byte into the bundle and count open vulnerabilities."""
    backlogs_dir = store / "backlogs"
    if not backlogs_dir.is_dir() or backlogs_dir.is_symlink():
        return {
            "project_count": 0,
            "item_count": 0,
            "file_count": 0,
            "bytes": 0,
            "latest_updated_at": None,
            "proposals_left_out": 0,
        }, 0

    # Discover project folders from top-level entries only so unlocked walks never touch active project subtrees.
    project_ids: list[str] = []
    for entry in sorted(backlogs_dir.iterdir(), key=lambda p: p.name):
        try:
            mode = os.lstat(entry).st_mode
        except FileNotFoundError:
            continue
        if stat.S_ISLNK(mode):
            state.skipped.append({"path": f"backlogs/{entry.name}", "reason": bundle.SKIP_SYMLINK})
        elif stat.S_ISDIR(mode):
            if bundle.is_safe_id(entry.name):
                project_ids.append(entry.name)
            else:
                _files, sub_skipped = bundle.walk_backlogs(entry)
                if sub_skipped:
                    state.skipped.extend({"path": f"backlogs/{entry.name}/{s['path']}", "reason": s["reason"]} for s in sub_skipped)
                else:
                    state.skipped.append({"path": f"backlogs/{entry.name}", "reason": bundle.SKIP_NOT_ALLOW_LISTED})
        elif bundle.is_runtime_artifact(entry.name):
            state.skipped.append({"path": f"backlogs/{entry.name}", "reason": bundle.SKIP_RUNTIME_ARTIFACT})
        else:
            state.skipped.append({"path": f"backlogs/{entry.name}", "reason": bundle.SKIP_NOT_ALLOW_LISTED})

    total_bytes = 0
    projects_seen: set[str] = set()
    file_count = 0
    item_count = 0
    open_vulns = 0
    timestamps: list[Any] = []

    for pid in project_ids:
        records, proj_skipped = _snapshot_project_backlog(backlogs_dir, pid)
        state.skipped.extend({"path": f"backlogs/{s['path']}", "reason": s["reason"]} for s in proj_skipped)
        for rel, raw, data in records:
            _add(zf, state, bundle.backlog_entry_name(rel), raw)
            total_bytes += len(raw)
            file_count += 1
            parts = rel.split("/")
            projects_seen.add(parts[0])
            timestamps.append(data.get("updated_at"))
            if len(parts) == 3 and parts[1] == "items":
                item_count += 1
                if (
                    data.get("type") == "vulnerability"
                    and data.get("state") in ("open", "planned")
                    and data.get("merged_into") is None
                ):
                    open_vulns += 1
    meta = {
        "project_count": len(projects_seen),
        "item_count": item_count,
        "file_count": file_count,
        "bytes": total_bytes,
        "latest_updated_at": latest_timestamp(timestamps),
        "proposals_left_out": sum(bundle.count_proposals(backlogs_dir, pid) for pid in project_ids),
    }
    return meta, open_vulns


def _write_bundle(store: Path, selected: list[dict[str, Any]], opts: ExportOptions, tmp: Path) -> dict[str, Any]:
    state = _Bundle(Rewriter(build_path_map(store)))
    with zipfile.ZipFile(tmp, "w") as zf:
        projects = [_export_project(zf, state, store, entry) for entry in selected]
        integrations, excluded = _export_integrations(zf, state, store, {p["entry"]["id"] for p in projects})
        planning = _export_planning(zf, state, store) if (opts.include_planning or opts.full) else None
        backlogs_meta: Optional[dict[str, Any]] = None
        open_vulns = 0
        if opts.full:
            backlogs_meta, open_vulns = _export_backlogs(zf, state, store)
            proposals_left_out = backlogs_meta.pop("proposals_left_out")
        manifest = bundle.build_manifest(
            projects=[bundle.project_item(p["entry"], p["content_hash"], p["files"]) for p in projects],
            integrations=integrations,
            planning=planning,
            files=state.files,
            backlogs=backlogs_meta,
        )
        manifest_bytes = (json.dumps(manifest.to_dict(), indent=2) + "\n").encode("utf-8")
        _write_entry(zf, bundle.MANIFEST_NAME, manifest_bytes)
        state.bytes_uncompressed += len(manifest_bytes)
    with open(tmp, "rb") as fh:
        os.fsync(fh.fileno())
    residue = state.rewriter.residue
    residue_report = {
        "residue": residue[:RESIDUE_CAP],
        "residue_count": len(residue),
        "residue_truncated": len(residue) > RESIDUE_CAP,
    }
    if residue and not opts.allow_residue:
        raise ValidationError(
            f"{len(residue)} absolute path(s) in the exported knowledge map to no registered project; "
            "fix them, or pass --allow-residue to export them as they are",
            details=residue_report,
        )
    out_data: dict[str, Any] = {
        "content": manifest.content,
        "projects": [{"id": p["entry"]["id"], "files": p["files"], "content_hash": p["content_hash"],
                      "rewrites": p["rewrites"]} for p in projects],
        "integrations_included": [i["id"] for i in integrations],
        "integrations_excluded": excluded,
        "planning": None if planning is None else {
            key: planning[key] for key in ("epic_count", "file_count", "bytes")
        },
        "skipped_files": state.skipped,
        "rewrites_total": state.rewriter.total,
        **residue_report,
        "bytes_uncompressed": state.bytes_uncompressed,
        "warnings": _size_warnings(state),
    }
    if opts.full:
        out_data["backlogs"] = {
            key: backlogs_meta[key] for key in ("project_count", "item_count", "file_count", "bytes")
        }
        out_data["holds"] = ["knowledge", "integrations", "planning", "backlogs"]
        out_data["leaves_out"] = ["factory run folders", "settings of this computer"]
        out_data["proposals_left_out"] = proposals_left_out
        out_data["open_vulnerabilities"] = open_vulns
        if open_vulns > 0 and not opts.encrypt:
            out_data["hint"] = (
                f"This full backup holds {open_vulns} open vulnerability item(s) without encryption; "
                "pass --encrypt to protect it."
            )
    return out_data


def _export_epic_item(zf: zipfile.ZipFile, state: _Bundle, folder: Path,
                      entry_name: Callable[[str], str]) -> tuple[int, int]:
    """Copy one planning/epics/{epic}/{features|quests}/{slug} folder verbatim; returns (files, bytes)."""
    store_rel = "/".join(folder.parts[-5:])
    files, skipped = bundle.walk_planning(folder)
    state.skipped.extend({"path": f"{store_rel}/{s['path']}", "reason": s["reason"]} for s in skipped)
    total = 0
    for rel in files:
        _check_registry_file(folder / rel, "/".join((*folder.parts[-2:], rel)))
        total += _add_file(zf, state, entry_name(rel), folder / rel)
    return len(files), total


def _filtered_epic_json(epic_json: dict[str, Any], features: list[str], quests: list[str]) -> dict[str, Any]:
    def keep(key: str, slugs: list[str]) -> list[Any]:
        kept, seen = [], set()
        entries = epic_json.get(key)
        for entry in entries if isinstance(entries, list) else []:
            slug = entry.get("slug") if isinstance(entry, dict) else None
            if slug in slugs and slug not in seen:
                kept.append(entry)
                seen.add(slug)
        return kept

    return {**epic_json, "features": keep("features", features), "quests": keep("quests", quests)}


EPIC_EXPORT_ATTEMPTS = 3


class _EpicChanged(Exception):
    """The epic's files changed while its bundle was being written."""


def _stat_key(path: Path) -> Optional[tuple[int, int, int, int]]:
    try:
        st = path.lstat()
    except OSError:
        return None
    return (st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns)


def _epic_fingerprint(selection: EpicSelection) -> dict[str, Any]:
    """Identity of every file an epic bundle reads; store writes replace files, so any write changes it."""
    keys: dict[str, Any] = {name: _stat_key(selection.epic_dir / name) for name in ("epic.json", "description.md")}
    for kind, slugs in (("feature", selection.features), ("quest", selection.quests)):
        dir_name = _ITEM_KINDS[kind][0]
        for slug in slugs:
            folder = selection.epic_dir / dir_name / slug
            files, _skipped = bundle.walk_planning(folder)
            for rel in files:
                keys[f"{dir_name}/{slug}/{rel}"] = _stat_key(folder / rel)
    return keys


def _selection_current(selection: EpicSelection) -> bool:
    """Whether the epic.json and item JSON on disk still match what the manifest and closure were built from."""
    epic_json = _readable_epic(selection.epic_dir.parent, selection.slug)
    if epic_json is None or (_filtered_epic_json(epic_json, selection.features, selection.quests)
                             != _filtered_epic_json(selection.epic_json, selection.features, selection.quests)):
        return False
    chosen = [("feature", f) for f in selection.features] + [("quest", q) for q in selection.quests]
    return all(_item_data(selection.epic_dir, kind, slug) == selection.items[(kind, slug)] for kind, slug in chosen)


def _under(filename: Any, folder: Path) -> bool:
    return isinstance(filename, (str, os.PathLike)) and Path(filename).is_relative_to(folder)


def _write_consistent_epic_bundle(store: Path, opts: ExportOptions, selection: EpicSelection,
                                  tmp: Path) -> dict[str, Any]:
    """Write the bundle from one unchanging store state, selecting again after a concurrent write."""
    for attempt in range(EPIC_EXPORT_ATTEMPTS):
        if attempt:
            selection = _select_epic(store, opts)
        try:
            return _write_epic_bundle(store, selection, tmp)
        except FileNotFoundError as exc:
            # A writer's temp file renamed, or its target moved aside, between a listing and its read.
            if not _under(exc.filename, selection.epic_dir):
                raise
            logger.info("epic %s lost %s during export (attempt %d)", selection.slug, exc.filename, attempt + 1)
        except _EpicChanged:
            logger.info("epic %s changed during export (attempt %d)", selection.slug, attempt + 1)
    raise PreconditionError(
        f"The epic {selection.slug!r} kept changing while it was being exported; run the export again",
        details={"epic": selection.slug, "attempts": EPIC_EXPORT_ATTEMPTS, "rule": "store_changed"},
    )


def _write_epic_bundle(store: Path, selection: EpicSelection, tmp: Path) -> dict[str, Any]:
    # Export holds only the shared gate, so writers can interleave: the files must not change between the
    # fingerprint before the copy and the one after, and the JSON read at selection must still be on disk.
    before = _epic_fingerprint(selection)
    state = _Bundle()
    rows: dict[str, list[dict[str, Any]]] = {"feature": [], "quest": []}
    with zipfile.ZipFile(tmp, "w") as zf:
        for kind, slugs, name_of in (("feature", selection.features, bundle.epic_feature_entry_name),
                                     ("quest", selection.quests, bundle.epic_quest_entry_name)):
            dir_name = _ITEM_KINDS[kind][0]
            for slug in slugs:
                files, size = _export_epic_item(
                    zf, state, selection.epic_dir / dir_name / slug,
                    lambda rel, slug=slug, name_of=name_of: name_of(slug, rel))
                rows[kind].append({**bundle.epic_item_fields(selection.items[(kind, slug)]),
                                   "slug": slug, "file_count": files, "bytes": size})
        description = selection.epic_dir / "description.md"
        if description.is_file() and not description.is_symlink():
            _add_file(zf, state, bundle.EPIC_DESCRIPTION_NAME, description)
        _add(zf, state, bundle.EPIC_JSON_NAME,
             _json_bytes(_filtered_epic_json(selection.epic_json, selection.features, selection.quests)))
        epic_name = selection.epic_json["name"]
        manifest = bundle.build_manifest(
            projects=[], integrations=[], planning=None, files=state.files,
            epic={"slug": selection.slug, "name": epic_name, "features": rows["feature"],
                  "quests": [{**row, "required_by": selection.required_by[row["slug"]]} for row in rows["quest"]]},
        )
        manifest_bytes = (json.dumps(manifest.to_dict(), indent=2) + "\n").encode("utf-8")
        _write_entry(zf, bundle.MANIFEST_NAME, manifest_bytes)
        state.bytes_uncompressed += len(manifest_bytes)
    if not _selection_current(selection) or _epic_fingerprint(selection) != before:
        raise _EpicChanged(selection.slug)
    with open(tmp, "rb") as fh:
        os.fsync(fh.fileno())
    return {
        "content": manifest.content,
        "epic": {"slug": selection.slug, "name": epic_name},
        "features": [{"slug": r["slug"], "files": r["file_count"], "bytes": r["bytes"]} for r in rows["feature"]],
        "quests": [{"slug": r["slug"], "files": r["file_count"], "bytes": r["bytes"],
                    "required_by": selection.required_by[r["slug"]]} for r in rows["quest"]],
        "quests_added": selection.quests_added,
        "depends_on_not_selected": selection.depends_on_not_selected,
        "skipped_files": state.skipped,
        "bytes_uncompressed": state.bytes_uncompressed,
        "warnings": _size_warnings(state),
    }


def _temp_beside(out: Path) -> Path:
    fd, name = tempfile.mkstemp(dir=str(out.parent), prefix=f".{out.name}.", suffix=".tmp")
    os.close(fd)
    return Path(name)


def ensure_migrated(store: Path) -> None:
    """Both bundle verbs need folder-name project paths, so they migrate even when auto-migration is off."""
    from ..engine import path_migration

    try:
        path_migration.ensure_store_migrated(store)
    except Exception as exc:
        raise PreconditionError(
            f"This store's project paths could not be migrated ({exc}); run `cfab store migrate` and retry",
            details={"remedy": "cfab store migrate"},
        ) from exc


def run_export(cfab_dir: Path, opts: ExportOptions) -> dict[str, Any]:
    store = Path(cfab_dir).resolve()
    ensure_migrated(store)
    if opts.encrypt:
        bundle_crypto.ensure_available()
    gate = _acquire_gate(store)
    try:
        selected, out = _validate(store, opts)
        # The plaintext of an encrypted export never sits in the chosen folder, where a sync client could take it.
        private = Path(tempfile.mkdtemp(prefix="cfab-export-")) if opts.encrypt else None
        tmp = private / "bundle.zip" if private is not None else _temp_beside(out)
        wrapped = None
        password = None
        try:
            if isinstance(selected, EpicSelection):
                data = _write_consistent_epic_bundle(store, opts, selected, tmp)
            else:
                data = _write_bundle(store, selected, opts, tmp)
            if opts.encrypt:
                password = bundle_crypto.new_password()
                wrapped = _temp_beside(out)
                bundle_crypto.write_encrypted(tmp, wrapped, password)
                os.replace(wrapped, out)
            else:
                os.replace(tmp, out)
        finally:
            tmp.unlink(missing_ok=True)
            if wrapped is not None:
                wrapped.unlink(missing_ok=True)
            if private is not None:
                shutil.rmtree(private, ignore_errors=True)
    finally:
        if gate is not None:
            gate.release()
    return {"out": str(out), **data, "encrypted": opts.encrypt, "password": password}


def _acquire_gate(store: Path) -> Optional[store_gate.GateHandle]:
    from ..engine import tree_swap

    if not store.is_dir():
        return None
    try:
        return tree_swap.acquire_shared_settled(store)
    except store_gate.GateUnsupportedError as exc:
        logger.warning("store gate unavailable, exporting ungated: %s", exc)
        return None


@click.command("export")
@click.option("--projects", "projects", default=None, help="Comma-separated project ids to export.")
@click.option("--all-projects", is_flag=True, help="Export every registered project, archived included.")
@click.option("--include-planning", is_flag=True, help="Also export the whole planning tree.")
@click.option("--full", is_flag=True, help="Full backup: all projects, integrations, planning, and backlogs.")
@click.option("--out", "out", required=True, help="Path of the bundle zip to write.")
@click.option("--allow-residue", is_flag=True, help="Export even when knowledge holds unmappable absolute paths.")
@click.option("--force", is_flag=True, help="Replace an existing --out file.")
@click.option("--encrypt", is_flag=True, help="Wrap the bundle in an AES-256 zip; the password is returned once.")
@click.option("--epic", "epic", default=None, help="Export part of one epic instead of knowledge.")
@click.option("--features", "features", default=None, help="With --epic: comma-separated feature slugs.")
@click.option("--quests", "quests", default=None, help="With --epic: comma-separated extra quest slugs.")
@click.pass_context
def export_cmd(ctx: click.Context, projects: Optional[str], all_projects: bool, include_planning: bool,
               full: bool, out: str, allow_residue: bool, force: bool, encrypt: bool, epic: Optional[str],
               features: Optional[str], quests: Optional[str]) -> None:
    """Write a bundle of knowledge (optionally with planning), a full backup, or part of one epic. Never changes the store."""
    opts = ExportOptions(projects, all_projects, include_planning, out, allow_residue, force, encrypt,
                         epic, features, quests, full=full)
    try:
        data = run_export(Path(ctx.obj.get("cfab_dir", CFAB_DIR)), opts)
    except Exception as exc:
        error_mapping.emit_mapped_error(VERB, exc)
    env.data(VERB, data)
