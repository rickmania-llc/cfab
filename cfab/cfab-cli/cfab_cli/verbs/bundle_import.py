"""``cfab import`` — validate a bundle, preview it against the store, and apply decisions."""

from __future__ import annotations

import contextlib
import dataclasses
import json
import logging
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterator, Optional

import click

from .. import envelope as env
from .. import error_mapping
from .. import local_config
from ..config import CFAB_DIR
from ..engine import backlog_proposal as bp
from ..engine import bundle, bundle_crypto, store_gate
from ..project_resolver import read_project_entries, resolve
from ..validation.errors import PreconditionError, ValidationError
from ..views.run_reader import RunReader
from . import epic_import
from .bundle_export import _parsed_time, ensure_migrated, latest_timestamp, portable_entry
from .session_guard import session_id

logger = logging.getLogger("cfab.verbs.import")

VERB = "import"
REPLACE, SKIP = "replace", "skip"


@dataclass
class ImportOptions:
    file: str
    preview: bool = False
    dry_run: bool = False
    decisions: Optional[str] = None
    replace_newer: bool = False
    replace_all: bool = False

    @property
    def is_preview(self) -> bool:
        return self.preview or self.dry_run


def _classify(incoming_hash: str, local_hash: Optional[str], incoming_time: Any, local_time: Any,
              present: bool) -> str:
    if not present:
        return "new"
    if incoming_hash == local_hash:
        return "identical"
    theirs, ours = _parsed_time(incoming_time), _parsed_time(local_time)
    if theirs is None or ours is None or theirs == ours:
        return "diverged"
    return "newer" if theirs > ours else "older"


def _default_for(cls: str) -> str:
    return REPLACE if cls in ("new", "newer") else SKIP


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _epics(data: Any) -> list[dict[str, Any]]:
    epics = data.get("epics") if isinstance(data, dict) else None
    return [e for e in epics if isinstance(e, dict)] if isinstance(epics, list) else []


def _local_integrations(store: Path) -> dict[str, dict[str, Any]]:
    data = _read_json(store / "knowledge" / "integrations" / "index.json")
    entries = data.get("integrations") if isinstance(data, dict) else None
    return {e["id"]: e for e in entries or [] if isinstance(e, dict) and isinstance(e.get("id"), str)}


def _local_integration_hash(store: Path, integration_id: str, entry: dict[str, Any]) -> str:
    doc_path = store / "knowledge" / "integrations" / f"{integration_id}.md"
    doc = doc_path.read_bytes() if doc_path.is_file() and not doc_path.is_symlink() else None
    return bundle.integration_hash(integration_id, entry, doc)


def incoming_entries(vb: bundle.ValidatedBundle) -> dict[str, dict[str, Any]]:
    """Each bundled registry entry with its path reduced to a folder name, as export would have written it."""
    raw = vb.read_many(bundle.project_entry_name(p.id) for p in vb.manifest.projects)
    return {p.id: portable_entry(json.loads(raw[bundle.project_entry_name(p.id)].decode("utf-8")))
            for p in vb.manifest.projects}


def classify_bundle(store: Path, vb: bundle.ValidatedBundle) -> dict[str, Any]:
    """Compare every item in the bundle with the store: classes, defaults, warnings and blockers."""
    registry = {e.get("id"): e for e in read_project_entries(store / "knowledge") or []}
    cfg = local_config.load()
    entries = incoming_entries(vb)
    projects = []
    for item in vb.manifest.projects:
        incoming_entry = entries[item.id]
        local_entry = registry.get(item.id)
        local = None
        if local_entry is not None:
            local = {key: local_entry.get(key) for key in ("indexed_at", "git_commit", "branch", "git_remote")}
            local["content_hash"] = bundle.project_hash(store / "knowledge" / "projects" / item.id)
        cls = _classify(item.content_hash, local and local["content_hash"], item.indexed_at,
                        local and local["indexed_at"], local_entry is not None)
        warnings = []
        default = _default_for(cls)
        if local and item.git_remote and local["git_remote"] and item.git_remote != local["git_remote"]:
            warnings.append("remote_mismatch")
            default = SKIP
        resolution = resolve(item.id, incoming_entry, cfg)
        projects.append({
            "id": item.id,
            "name": item.name,
            "class": cls,
            "incoming": {"indexed_at": item.indexed_at, "git_commit": item.git_commit, "branch": item.branch,
                         "git_remote": item.git_remote, "content_hash": item.content_hash},
            "local": local,
            "warnings": warnings,
            "default_action": default,
            "local_resolution": {"exists": resolution["exists"], "path": resolution["path"]},
        })
    imported_by_default = {p["id"] for p in projects if p["default_action"] == REPLACE}
    local_integrations = _local_integrations(store)
    integrations = []
    for item in vb.manifest.integrations:
        local_entry = local_integrations.get(item.id)
        local = None
        if local_entry is not None:
            local = {"updated_at": local_entry.get("updated_at"), "documented_at": local_entry.get("documented_at"),
                     "content_hash": _local_integration_hash(store, item.id, local_entry)}
        cls = _classify(item.content_hash, local and local["content_hash"],
                        item.updated_at or item.documented_at,
                        local and (local["updated_at"] or local["documented_at"]), local is not None)
        integrations.append({
            "id": item.id,
            "class": cls,
            "projects": list(item.projects),
            "incoming": {"updated_at": item.updated_at, "documented_at": item.documented_at},
            "local": local,
            "default_action": _default_for(cls),
            "blocked_by": [p for p in item.projects if p not in registry and p not in imported_by_default],
        })
    out: dict[str, Any] = {"projects": projects, "integrations": integrations, "planning": _classify_planning(store, vb)}
    backlogs = _classify_backlogs(store, vb)
    if backlogs is not None:
        out["backlogs"] = backlogs
    return out


def _local_backlogs_counts(store: Path) -> dict[str, int]:
    files, _skipped = bundle.walk_backlogs(store / "backlogs")
    projects_seen: set[str] = set()
    items = 0
    for rel in files:
        parts = rel.split("/")
        projects_seen.add(parts[0])
        if len(parts) == 3 and parts[1] == "items":
            items += 1
    return {"projects": len(projects_seen), "items": items}


def _local_proposals(store: Path) -> int:
    folder = store / "backlogs"
    return sum(bundle.count_proposals(folder, p.name) for p in folder.iterdir()) if folder.is_dir() else 0


def _classify_backlogs(store: Path, vb: bundle.ValidatedBundle) -> Optional[dict[str, Any]]:
    if vb.manifest.backlogs is None:
        return None
    return {
        "incoming": {
            "projects": vb.manifest.backlogs.project_count,
            "items": vb.manifest.backlogs.item_count,
        },
        "local": _local_backlogs_counts(store),
        **({"proposals_dropped": dropped} if (dropped := _local_proposals(store)) else {}),
    }


def running_run_ids(store: Path) -> list[str]:
    return [run.run_id for run in RunReader(store / "factory" / "runs").list_runs(status="running")]


def _classify_planning(store: Path, vb: bundle.ValidatedBundle) -> Optional[dict[str, Any]]:
    if vb.manifest.planning is None:
        return None
    incoming_name = bundle.planning_entry_name("epics.json")
    incoming = _epics(vb.json_entry(incoming_name)) if incoming_name in vb.names else []
    local = _epics(_read_json(store / "planning" / "epics.json"))
    incoming_slugs = {e.get("slug") for e in incoming}
    return {
        "incoming_epics": len(incoming),
        "local_epics": len(local),
        "local_only_epics": [{"slug": e.get("slug"), "name": e.get("name"), "status": e.get("status")}
                             for e in local if e.get("slug") not in incoming_slugs],
        "incoming_latest_updated_at": latest_timestamp([e.get("updated_at") for e in incoming]),
        "local_latest_updated_at": latest_timestamp([e.get("updated_at") for e in local]),
        "default_action": SKIP,
        "blocked_by_runs": running_run_ids(store),
    }


def _shared_gate(store: Path) -> Optional[store_gate.GateHandle]:
    from ..engine import tree_swap

    if not store.is_dir():
        return None
    try:
        return tree_swap.acquire_shared_settled(store)
    except store_gate.GateUnsupportedError as exc:
        logger.warning("store gate unavailable, previewing ungated: %s", exc)
        return None


@contextlib.contextmanager
def opened_bundle(store: Path, path: Path) -> Iterator[tuple[bundle.ValidatedBundle, bool, Optional[Path]]]:
    """Validate *path*, decrypting an AES wrapper into a temp file first; yields (bundle, encrypted, temp)."""
    if not bundle_crypto.is_encrypted(path):
        yield bundle.open_bundle(path), False, None
        return
    caps = bundle.limits()
    with bundle_crypto.decrypted(path, store, bundle_crypto.read_bundle_password(), caps.max_bytes) as inner:
        yield bundle.open_bundle(inner, caps), True, inner


def run_preview(cfab_dir: Path, opts: ImportOptions) -> dict[str, Any]:
    store = Path(cfab_dir).resolve()
    ensure_migrated(store)
    gate = _shared_gate(store)
    try:
        with opened_bundle(store, Path(opts.file)) as (vb, encrypted, _temp):
            content = vb.manifest.content
            classified = epic_import.classify_epic(store, vb) if content == ["epic"] else classify_bundle(store, vb)
            return {"mode": "preview", "encrypted": encrypted, "content": content, **classified}
    finally:
        if gate is not None:
            gate.release()


MODE_FLAGS = "--preview (or --dry-run), --decisions, --replace-newer or --replace-all"


def _check_mode(opts: ImportOptions) -> None:
    chosen = [opts.preview, opts.dry_run, opts.decisions is not None, opts.replace_newer, opts.replace_all]
    if sum(bool(flag) for flag in chosen) != 1:
        raise ValidationError(f"Pass exactly one of {MODE_FLAGS}")


class PartialImportError(Exception):
    """An apply failed after committing some items; carries what was and was not applied."""

    def __init__(self, cause: Exception, details: dict[str, Any]) -> None:
        super().__init__(str(cause))
        self.cause = cause
        self.details = details


def _read_decisions(raw: str) -> dict[str, Any]:
    text = click.get_text_stream("stdin").read() if raw == "-" else raw
    try:
        decisions = json.loads(text)
    except ValueError as exc:
        raise ValidationError(f"--decisions is not valid JSON: {exc}") from exc
    if not isinstance(decisions, dict):
        raise ValidationError("--decisions must be a JSON object with projects, integrations, planning and backlogs")
    unknown = sorted(set(decisions) - {"projects", "integrations", "planning", "backlogs"})
    if unknown:
        raise ValidationError(f"--decisions has unknown keys: {', '.join(unknown)}")
    return decisions


def _check_decisions(decisions: dict[str, Any], vb: bundle.ValidatedBundle) -> None:
    for kind, items in (("projects", vb.manifest.projects), ("integrations", vb.manifest.integrations)):
        chosen = decisions.get(kind, {})
        if not isinstance(chosen, dict):
            raise ValidationError(f"--decisions {kind} must be an object of id to replace or skip")
        known = {item.id for item in items}
        for item_id, value in chosen.items():
            if item_id not in known:
                raise ValidationError(f"--decisions names {kind[:-1]} {item_id!r}, which is not in the bundle",
                                      details={"id": item_id, "available": sorted(known)})
            if value not in (REPLACE, SKIP):
                raise ValidationError(f"--decisions value for {item_id!r} must be replace or skip, got {value!r}")
    planning = decisions.get("planning", SKIP)
    if planning not in (REPLACE, SKIP):
        raise ValidationError(f"--decisions planning must be replace or skip, got {planning!r}")
    if planning == REPLACE and vb.manifest.planning is None:
        raise ValidationError("--decisions asks to replace planning, but the bundle holds no planning")
    backlogs = decisions.get("backlogs", SKIP)
    if backlogs not in (REPLACE, SKIP):
        raise ValidationError(f"--decisions backlogs must be replace or skip, got {backlogs!r}")
    if backlogs == REPLACE and vb.manifest.backlogs is None:
        raise ValidationError("--decisions asks to replace backlogs, but the bundle holds no backlogs")


def _effective(opts: ImportOptions, decisions: dict[str, Any], plan: dict[str, Any],
               vb: bundle.ValidatedBundle) -> tuple[dict[str, str], dict[str, str], str, str]:
    if opts.replace_all:
        projects = {row["id"]: REPLACE for row in plan["projects"]}
        integrations = {row["id"]: REPLACE for row in plan["integrations"]}
        return (
            projects,
            integrations,
            REPLACE if vb.manifest.planning is not None else SKIP,
            REPLACE if vb.manifest.backlogs is not None else SKIP,
        )
    chosen_projects = decisions.get("projects", {})
    chosen_integrations = decisions.get("integrations", {})
    projects = {row["id"]: chosen_projects.get(row["id"], row["default_action"]) for row in plan["projects"]}
    integrations = {row["id"]: chosen_integrations.get(row["id"], row["default_action"])
                    for row in plan["integrations"]}
    return projects, integrations, decisions.get("planning", SKIP), decisions.get("backlogs", SKIP)


def _status(cls: str, action: str) -> str:
    if cls == "identical":
        return "unchanged"
    if action == SKIP:
        return "skipped"
    return "added" if cls == "new" else "replaced"


def check_no_running_runs(store: Path) -> None:
    run_ids = running_run_ids(store)
    if run_ids:
        commands = ", ".join(f"cfab run cancel {run_id}" for run_id in run_ids)
        raise PreconditionError(
            f"Planning cannot be replaced while a factory run is running ({', '.join(run_ids)}). "
            f"A stale record left by a crashed run is cleared with {commands}.",
            details={"run_ids": run_ids},
        )


def _check_no_running_runs_for_backlogs(store: Path) -> None:
    run_ids = running_run_ids(store)
    if run_ids:
        commands = ", ".join(f"cfab run cancel {run_id}" for run_id in run_ids)
        raise PreconditionError(
            f"Backlogs cannot be replaced while a factory run is running ({', '.join(run_ids)}). "
            f"A stale record left by a crashed run is cleared with {commands}.",
            details={"run_ids": run_ids},
        )


def remove_leftovers(store: Path, keep: Optional[Path] = None) -> None:
    """Remove whatever an interrupted import left in the staging directory; records are settled first."""
    from ..engine import tree_swap

    staging = tree_swap.staging_root(store)
    if not staging.is_dir():
        return
    pending = set(tree_swap.pending_records(store))
    records = tree_swap.records_dir(store)
    for child in [*staging.iterdir(), *(records.iterdir() if records.is_dir() and not records.is_symlink() else [])]:
        if child == records or child in pending or (keep is not None and child == keep):
            continue
        tree_swap._rmtree(child)
    tree_swap._remove_if_empty(records, staging)


def _exclusive_gate(store: Path) -> store_gate.GateHandle:
    try:
        return store_gate.acquire_exclusive(store)
    except store_gate.GateUnsupportedError as exc:
        raise PreconditionError(
            f"This filesystem rejects directory locks, so an import cannot be applied safely: {exc}"
        ) from exc


@dataclass
class _Applied:
    projects: list[str]
    integrations: list[str]
    planning: bool = False
    backlogs: bool = False


def _commit_integrations(given: Path, store: Path, vb: bundle.ValidatedBundle, ids: list[str]) -> list[Path]:
    """Upsert the chosen integrations' index entries and docs in one transaction, then re-derive the docs."""
    from ..engine import tree_swap
    from ..engine.transaction import Transaction
    from ..search import journal
    from ..search.write_through import derive_from_disk

    index_file = store / "knowledge" / "integrations" / "index.json"
    incoming = {e["id"]: e for e in vb.json_entry(bundle.integrations_index_entry_name())["integrations"]}
    docs = vb.read_many(n for n in (bundle.integration_doc_entry_name(i) for i in ids) if n in vb.names)
    written: list[str] = []
    with Transaction(store, lock_files=[index_file]) as txn:
        data = _read_json(index_file)
        if not isinstance(data, dict) or not isinstance(data.get("integrations"), list):
            data = {"integrations": []}
        entries = data["integrations"]
        for integration_id in ids:
            position = next((n for n, e in enumerate(entries)
                             if isinstance(e, dict) and e.get("id") == integration_id), None)
            if position is None:
                entries.append(incoming[integration_id])
            else:
                entries[position] = incoming[integration_id]
            doc = docs.get(bundle.integration_doc_entry_name(integration_id))
            if doc is not None:
                txn.write_bytes(index_file.parent / f"{integration_id}.md", doc)
                written.append(f"knowledge/integrations/{integration_id}.md")
        txn.write_json(index_file, data)
    try:
        marker = journal.write_marker(store, written_paths=[(given / rel, "upsert") for rel in written])
        derive_from_disk(store, written_paths=[store / rel for rel in written])
        if marker is not None:
            journal.clear(marker)
    except Exception as exc:
        raise tree_swap.CommittedError(exc) from exc
    return [given / rel for rel in written]


def _integration_phase(given: Path, store: Path, vb: bundle.ValidatedBundle, plan: dict[str, Any],
                       actions: dict[str, str]) -> tuple[dict[str, str], dict[str, list[str]], list[str]]:
    """Decide each integration's outcome now that the projects are in; return statuses, blockers and ids to write."""
    registry = {e.get("id") for e in read_project_entries(store / "knowledge") or []}
    statuses: dict[str, str] = {}
    blocked_by: dict[str, list[str]] = {}
    to_write = []
    for row in plan["integrations"]:
        missing = [p for p in row["projects"] if p not in registry]
        if row["class"] == "identical":
            statuses[row["id"]] = "unchanged"
        elif actions[row["id"]] == SKIP:
            statuses[row["id"]] = "skipped"
        elif missing:
            statuses[row["id"]] = "blocked"
            blocked_by[row["id"]] = missing
        else:
            statuses[row["id"]] = "added" if row["class"] == "new" else "replaced"
            to_write.append(row["id"])
    return statuses, blocked_by, to_write


def _hint(embeddings_dirty: int, planning_replaced: bool) -> Optional[str]:
    parts = []
    if embeddings_dirty:
        parts.append(f"Run `cfab rebuild` to refresh semantic search for the {embeddings_dirty} changed documents.")
    if planning_replaced:
        parts.append("Run `cfab rebuild --fts-only` to re-index the replaced planning documents.")
    return " ".join(parts) or None


def run_apply(cfab_dir: Path, opts: ImportOptions) -> dict[str, Any]:
    given = Path(cfab_dir)
    store = given.resolve()
    ensure_migrated(store)
    with opened_bundle(store, Path(opts.file)) as (vb, _encrypted, temp):
        if vb.manifest.content == ["epic"]:
            if not opts.replace_all:
                raise ValidationError(
                    "An epic bundle is applied with --replace-all; --decisions and --replace-newer do not apply to it",
                    details={"required_mode": "--replace-all"},
                )
            return epic_import.apply_epic_bundle(given, store, vb, temp)
        return _apply_bundle(given, store, opts, vb, temp)


def _pin_resolved_path(project_id: str, path: str) -> None:
    """Keep a project resolving where it did before its registry entry was replaced."""
    def mutate(cfg: local_config.LocalConfig) -> local_config.LocalConfig:
        if project_id in cfg.overrides:
            return cfg
        return dataclasses.replace(cfg, overrides={**cfg.overrides, project_id: path})

    try:
        local_config.update(mutate)
    except Exception as exc:
        logger.warning("could not keep %s resolving at %s: %s", project_id, path, exc)


def _keep_resolving(project_id: str, resolved_before: Optional[dict[str, Any]], entry: dict[str, Any],
                    cfg: local_config.LocalConfig) -> bool:
    """Pin the old directory when the replaced entry no longer resolves; True when a pin was written."""
    if resolved_before is None or not resolved_before["exists"] or resolve(project_id, entry, cfg)["exists"]:
        return False
    _pin_resolved_path(project_id, resolved_before["path"])
    return True


def _apply_bundle(given: Path, store: Path, opts: ImportOptions, vb: bundle.ValidatedBundle,
                  keep: Optional[Path]) -> dict[str, Any]:
    from ..engine import tree_swap
    from .. import manifest as store_manifest

    decisions = _read_decisions(opts.decisions) if opts.decisions is not None else {}
    _check_decisions(decisions, vb)
    gate = _exclusive_gate(store)
    try:
        tree_swap.settle_pending(store)
        remove_leftovers(store, keep=keep)
        if vb.manifest.projects:
            tree_swap.read_registry(store)
        plan = classify_bundle(store, vb)
        project_actions, integration_actions, planning_action, backlogs_action = _effective(opts, decisions, plan, vb)
        if backlogs_action == REPLACE:
            # The swap also drops the proposal that binds a reading session.
            bp.require_no_open_list(store, session_id())
        if planning_action == REPLACE:
            check_no_running_runs(store)
        elif backlogs_action == REPLACE:
            _check_no_running_runs_for_backlogs(store)
        statuses = {row["id"]: _status(row["class"], project_actions[row["id"]]) for row in plan["projects"]}
        to_apply = [row["id"] for row in plan["projects"] if statuses[row["id"]] in ("added", "replaced")]
        incoming = incoming_entries(vb) if to_apply else {}
        local_entries = {e.get("id"): e for e in read_project_entries(store / "knowledge") or []}
        committed = _Applied([], [])
        replaced_integrations = [i for i, a in integration_actions.items() if a == REPLACE]

        def partial(exc: Exception, kind: str, item_id: str, not_applied: dict[str, Any]) -> PartialImportError:
            return PartialImportError(exc, {
                **getattr(exc, "details", {}),
                "committed": {
                    "projects": list(committed.projects),
                    "integrations": list(committed.integrations),
                    "planning": committed.planning,
                    "backlogs": committed.backlogs,
                },
                "failed": {"kind": kind, "id": item_id, "message": str(exc)},
                "not_applied": not_applied,
            })

        files_touched: list[str] = []
        embeddings_dirty = 0
        cfg = local_config.load()
        unresolved = []
        for index, project_id in enumerate(to_apply):
            entry = incoming[project_id]
            prefix = bundle.knowledge_entry_name(project_id, "")
            not_applied = {
                "projects": to_apply[index + 1:],
                "integrations": replaced_integrations,
                "planning": planning_action == REPLACE,
                "backlogs": backlogs_action == REPLACE,
            }
            before = local_entries.get(project_id)
            resolved_before = resolve(project_id, before, cfg) if before is not None else None
            try:
                result = tree_swap.replace_tree(
                    given, tree_swap.KIND_PROJECT, f"knowledge/projects/{project_id}",
                    lambda stage, prefix=prefix: vb.extract(prefix, stage), registry_entry=entry, store=store,
                )
            except tree_swap.CommittedError as exc:
                committed.projects.append(project_id)
                _keep_resolving(project_id, resolved_before, entry, cfg)
                raise partial(exc.cause, "project", project_id, not_applied) from exc
            except Exception as exc:
                raise partial(exc, "project", project_id, not_applied) from exc
            committed.projects.append(project_id)
            embeddings_dirty += result.embeddings_dirty
            files_touched.append(str(given / result.target))
            if _keep_resolving(project_id, resolved_before, entry, cfg):
                cfg = local_config.load()
            if not resolve(project_id, entry, cfg)["exists"]:
                unresolved.append(project_id)
        if committed.projects:
            files_touched.append(str(given / "knowledge" / "projects.json"))
        planning_left = {
            "projects": [],
            "integrations": [],
            "planning": planning_action == REPLACE,
            "backlogs": backlogs_action == REPLACE,
        }
        try:
            integration_statuses, blocked_by, to_write = _integration_phase(
                given, store, vb, plan, integration_actions)
        except Exception as exc:
            raise partial(exc, "integration", "", {**planning_left, "integrations": replaced_integrations}) from exc
        if to_write:
            try:
                written = _commit_integrations(given, store, vb, to_write)
            except tree_swap.CommittedError as exc:
                committed.integrations.extend(to_write)
                raise partial(exc.cause, "integration", to_write[0], planning_left) from exc
            except Exception as exc:
                raise partial(exc, "integration", to_write[0], {**planning_left, "integrations": to_write}) from exc
            committed.integrations.extend(to_write)
            embeddings_dirty += len(written)
            files_touched.append(str(given / "knowledge" / "integrations" / "index.json"))
        planning_status = None if vb.manifest.planning is None else "skipped"
        if planning_action == REPLACE:
            try:
                tree_swap.replace_tree(given, tree_swap.KIND_PLANNING, "planning",
                                       lambda stage: vb.extract(bundle.PLANNING_PREFIX, stage),
                                       precheck=lambda: check_no_running_runs(store), store=store)
            except tree_swap.CommittedError as exc:
                committed.planning = True
                raise partial(exc.cause, "planning", "planning", {**planning_left, "planning": False}) from exc
            except Exception as exc:
                raise partial(exc, "planning", "planning", {**planning_left, "planning": True}) from exc
            committed.planning = True
            planning_status = "replaced"
            files_touched.append(str(given / "planning"))
        backlogs_status = "not_in_bundle" if vb.manifest.backlogs is None else "skipped"
        if backlogs_action == REPLACE:
            backlogs_left = {"projects": [], "integrations": [], "planning": False, "backlogs": False}
            try:
                tree_swap.replace_tree(
                    given, tree_swap.KIND_BACKLOGS, "backlogs",
                    lambda stage: vb.extract(bundle.BACKLOGS_PREFIX, stage),
                    precheck=lambda: _check_no_running_runs_for_backlogs(store), store=store,
                )
            except tree_swap.CommittedError as exc:
                committed.backlogs = True
                raise partial(exc.cause, "backlogs", "backlogs", backlogs_left) from exc
            except Exception as exc:
                raise partial(exc, "backlogs", "backlogs", {**backlogs_left, "backlogs": True}) from exc
            committed.backlogs = True
            backlogs_status = "replaced"
            files_touched.append(str(given / "backlogs"))
        store_manifest.bump_manifest_best_effort(store)
    finally:
        gate.release()
    return {
        "statuses": statuses,
        "files_touched": files_touched,
        "extra": {
            "integrations": integration_statuses,
            "blocked_by": blocked_by,
            "planning": planning_status,
            "backlogs": backlogs_status,
            "embeddings_dirty": embeddings_dirty,
            "unresolved_locally": unresolved,
            "hint": _hint(embeddings_dirty, planning_status == "replaced"),
        },
    }


@click.command("import")
@click.argument("file")
@click.option("--preview", is_flag=True, help="Classify the bundle against this store and write nothing.")
@click.option("--dry-run", is_flag=True, help="Alias of --preview.")
@click.option("--decisions", default=None, help="JSON (or - for stdin): per-item replace or skip, and planning.")
@click.option("--replace-newer", is_flag=True, help="Apply every default decision; planning is skipped.")
@click.option("--replace-all", is_flag=True, help="Replace everything in the bundle, planning included.")
@click.pass_context
def import_cmd(ctx: click.Context, file: str, preview: bool, dry_run: bool, decisions: Optional[str],
               replace_newer: bool, replace_all: bool) -> None:
    """Validate a bundle, preview it against this store, or apply it."""
    opts = ImportOptions(file, preview, dry_run, decisions, replace_newer, replace_all)
    cfab_dir = Path(ctx.obj.get("cfab_dir", CFAB_DIR))
    try:
        _check_mode(opts)
        if not opts.is_preview and not os.path.exists(cfab_dir):
            from .setup import no_store

            no_store(VERB, cfab_dir)
        if opts.is_preview:
            data = run_preview(cfab_dir, opts)
        else:
            result = run_apply(cfab_dir, opts)
    except PartialImportError as exc:
        code, message, _details, exit_code = error_mapping.classify(exc.cause)
        env.error(VERB, code, message, exc.details, exit_code=exit_code)
    except epic_import.EpicCommittedError as exc:
        _code, message, details, _exit = error_mapping.classify(exc.cause)
        env.error(VERB, env.EC_IO, message, {**(details or {}), "committed": True}, exit_code=env.EXIT_IO)
    except Exception as exc:
        error_mapping.emit_mapped_error(VERB, exc)
    if opts.is_preview:
        env.data(VERB, data)
    env.success(VERB, result["statuses"], result["files_touched"], extra=result["extra"])
