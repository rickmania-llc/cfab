"""``cfab migrate-paths`` — rewrite legacy absolute project paths in store prose.

Dry run by default: scans knowledge and planning prose, reports per-project
and per-file-type counts plus the unmappable residue, and writes nothing.
``--apply`` rewrites mappable tokens to ``project-id:rel`` one entity (epic,
quest, feature, knowledge project) per Transaction, holding that entity's
gateway lock, and re-derives rewritten knowledge docs into the search index.
An entity that cannot be written (e.g. its lock times out) is skipped and
reported; the others still apply, and a rerun finishes the skipped ones.
"""

from __future__ import annotations

import json
import logging
import os
import sys
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

import click

from .. import envelope as env
from .. import error_mapping
from .. import manifest as _manifest
from ..config import CFAB_DIR
from ..engine.path_migration import MARKER_NAME, ensure_store_migrated
from ..engine.prose_paths import (
    PathMap,
    ScopedFile,
    TokenHit,
    iter_scope,
    rewrite_json_value,
    scan_file,
)
from ..engine.transaction import Transaction
from ..io.json_ops import JsonReadError, read_json_optional
from ..project_resolver import is_legacy_path, read_project_entries
from ..validation.errors import ValidationError

logger = logging.getLogger("cfab.verbs.migrate_paths")

RESIDUE_CAP = 500
VERB = "migrate-paths"


@dataclass
class ScanReport:
    files_scanned: int = 0
    files_with_matches: int = 0
    rewrites_total: int = 0
    by_project: Counter = field(default_factory=Counter)
    by_file_type: Counter = field(default_factory=Counter)
    residue: list[dict] = field(default_factory=list)

    def record(self, scoped: ScopedFile, hits: list[TokenHit]) -> None:
        self.files_scanned += 1
        mapped = [hit for hit in hits if hit.token.project_id is not None]
        if mapped:
            self.files_with_matches += 1
        self.rewrites_total += len(mapped)
        for hit in mapped:
            self.by_project[hit.token.project_id] += 1
            self.by_file_type[scoped.file_type] += 1
        self.residue.extend(
            {"file": scoped.rel, "line": hit.line, "text": hit.token.text}
            for hit in hits
            if hit.token.project_id is None
        )

    def summary(self) -> dict[str, Any]:
        return {
            "files_scanned": self.files_scanned,
            "files_with_matches": self.files_with_matches,
            "rewrites_total": self.rewrites_total,
            "by_project": dict(self.by_project),
            "by_file_type": dict(self.by_file_type),
            "residue_count": len(self.residue),
            "residue": self.residue[:RESIDUE_CAP],
            "residue_truncated": len(self.residue) > RESIDUE_CAP,
        }


def legacy_roots(cfab_dir: Path, auto_migrate: bool) -> dict[str, str]:
    """Map project id to pre-migration root: the marker's record, else the live legacy paths."""
    knowledge = cfab_dir / "knowledge"
    marker = knowledge / MARKER_NAME
    if auto_migrate and not marker.exists():
        ensure_store_migrated(cfab_dir)
    roots = {}
    for entry in read_project_entries(knowledge) or []:
        project_id, stored = entry.get("id"), entry.get("path")
        if isinstance(project_id, str) and isinstance(stored, str) and is_legacy_path(stored):
            roots[project_id] = os.path.normpath(os.path.expanduser(stored))
    try:
        recorded = (read_json_optional(marker) or {}).get("legacy_roots") or {}
    except JsonReadError:
        recorded = {}
    roots.update({k: v for k, v in recorded.items() if isinstance(v, str)})
    return roots


def read_scoped(scoped: ScopedFile) -> Optional[str]:
    try:
        return scoped.path.read_text(encoding="utf-8")
    except (OSError, ValueError) as exc:
        logger.warning("migrate-paths: skipping unreadable %s: %s", scoped.rel, exc)
        return None


def scan_hits(path_map: PathMap, scoped: ScopedFile, text: str) -> Optional[list[TokenHit]]:
    try:
        return scan_file(path_map, scoped, text)
    except ValueError as exc:
        logger.warning("migrate-paths: skipping malformed %s: %s", scoped.rel, exc)
        return None


def scan_store(cfab_dir: Path, path_map: PathMap) -> ScanReport:
    report = ScanReport()
    for scoped in iter_scope(cfab_dir):
        text = read_scoped(scoped)
        hits = scan_hits(path_map, scoped, text) if text is not None else None
        if hits is not None:
            report.record(scoped, hits)
    return report


class _NothingToWrite(Exception):
    pass


def _has_mapped(hits: list[TokenHit]) -> bool:
    return any(hit.token.project_id is not None for hit in hits)


def _entity_batches(cfab_dir: Path) -> list[list[ScopedFile]]:
    batches: dict[tuple[str, ...], list[ScopedFile]] = {}
    for scoped in iter_scope(cfab_dir):
        batches.setdefault(scoped.entity, []).append(scoped)
    return list(batches.values())


def _reindex(cfab_dir: Path, written: list[Path]) -> None:
    """Journal-guarded derive so keyword search reflects the rewrite without a rebuild."""
    from ..search import journal
    from ..search.write_through import derive_from_disk

    marker = journal.write_marker(cfab_dir, written_paths=[(p, "upsert") for p in written])
    derive_from_disk(cfab_dir, written_paths=written)
    if marker is not None:
        journal.clear(marker)


def _apply_batch(
    cfab_dir: Path, path_map: PathMap, files: list[ScopedFile], report: ScanReport, touched: list[str]
) -> None:
    """Re-read and rewrite one entity's files under its gateway lock(s)."""
    locks = sorted({lock for scoped in files for lock in scoped.lock_files})
    scanned: list[tuple[ScopedFile, list[TokenHit]]] = []
    written: list[ScopedFile] = []
    try:
        with Transaction(cfab_dir, lock_files=locks) as txn:
            for scoped in files:
                text = read_scoped(scoped)
                hits = scan_hits(path_map, scoped, text) if text is not None else None
                if hits is None:
                    continue
                scanned.append((scoped, hits))
                if not _has_mapped(hits):
                    continue
                if scoped.is_json:
                    txn.write_json(scoped.path, rewrite_json_value(path_map, json.loads(text)))
                else:
                    txn.write_markdown(scoped.path, path_map.rewrite(text)[0])
                written.append(scoped)
            # Abort rather than commit an empty transaction, which would still bump the manifest.
            if not written:
                raise _NothingToWrite
    except _NothingToWrite:
        pass
    # Counted only once committed, so a batch that fails leaves the report and touched list as they were.
    for scoped, hits in scanned:
        report.record(scoped, hits)
    touched.extend(str(scoped.path) for scoped in written)
    knowledge_written = [scoped.path for scoped in written if scoped.file_type == "knowledge_md"]
    if knowledge_written:
        _reindex(cfab_dir, knowledge_written)


def apply_store(
    cfab_dir: Path, path_map: PathMap
) -> tuple[ScanReport, list[str], list[tuple[dict, int]]]:
    """Apply every entity batch; returns the report, files touched, and each failed entity with its exit code."""
    report, touched, failed = ScanReport(), [], []
    for files in _entity_batches(cfab_dir):
        scanned = []
        for scoped in files:
            text = read_scoped(scoped)
            scanned.append((scoped, scan_hits(path_map, scoped, text) if text is not None else None))
        if any(hits is not None and _has_mapped(hits) for _, hits in scanned):
            try:
                _apply_batch(cfab_dir, path_map, files, report, touched)
            except Exception as exc:
                # One locked or failing entity must not strand the rest of the store.
                code, message, _, exit_code = error_mapping.classify(exc)
                entry = {
                    "entity": "/".join(files[0].entity),
                    "files": [scoped.rel for scoped in files],
                    "code": code,
                    "message": message,
                }
                failed.append((entry, exit_code))
            continue
        for scoped, hits in scanned:
            if hits is not None:
                report.record(scoped, hits)
    return report, touched, failed


def store_branch(cfab_dir: Path) -> Optional[str]:
    manifest = _manifest.read_manifest(cfab_dir) or {}
    if manifest.get("active_branch"):
        return manifest["active_branch"]
    resolved = cfab_dir.resolve()
    return resolved.name if resolved.parent.name == ".cfab-branches" else None


def residue_target(cfab_dir: Path, residue_file: Optional[str]) -> Optional[Path]:
    if residue_file is None:
        return None
    target = Path(residue_file).expanduser().resolve()
    if target.is_relative_to(cfab_dir.resolve()):
        raise ValidationError(
            "--residue-file must point outside the store",
            details={"residue_file": str(target), "cfab_dir": str(cfab_dir)},
        )
    return target


def write_residue_file(target: Path, branch: Optional[str], residue: list[dict]) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = {"store_branch": branch, "residue_count": len(residue), "residue": residue}
    target.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


@click.command("migrate-paths")
@click.option(
    "--apply",
    "apply_changes",
    is_flag=True,
    default=False,
    help="Rewrite mappable paths to project-id:path[:line] (default: dry run, writes nothing).",
)
@click.option(
    "--residue-file",
    "residue_file",
    default=None,
    help="Write the full residue list (unmappable absolute paths) as JSON to this path outside the store.",
)
@click.pass_context
def migrate_paths_cmd(ctx: click.Context, apply_changes: bool, residue_file: Optional[str]) -> None:
    """Rewrite legacy absolute project paths in store prose to project-id:path[:line].

    Without --apply this is a dry run that reports counts and residue and writes nothing.
    """
    cfab_dir = Path(ctx.obj.get("cfab_dir", CFAB_DIR))
    try:
        target = residue_target(cfab_dir, residue_file)
        path_map = PathMap(legacy_roots(cfab_dir, ctx.obj.get("auto_migrate") is not False), Path.home())
        if apply_changes:
            report, touched, failed = apply_store(cfab_dir, path_map)
        else:
            report = scan_store(cfab_dir, path_map)
        branch = store_branch(cfab_dir)
        if target is not None:
            write_residue_file(target, branch, report.residue)
    except Exception as exc:
        error_mapping.emit_mapped_error(VERB, exc)

    if apply_changes:
        extra = {"mode": "apply", "store_branch": branch, **report.summary()}
        if failed:
            first, exit_code = failed[0]
            env.error(
                VERB,
                first["code"],
                f"{len(failed)} of the store's entities could not be rewritten "
                f"({first['message']}); the rest were applied. Rerun --apply to finish.",
                {**extra, "files_touched": touched, "failed": [entry for entry, _ in failed]},
                exit_code=exit_code,
            )
        env.success(VERB, files_touched=touched, extra=extra)
    data = {"mode": "dry_run", "store_branch": branch, **report.summary()}
    sys.stdout.write(json.dumps({"ok": True, "verb": VERB, "data": data}, indent=2))
    sys.stdout.write("\n")
    sys.stdout.flush()
    sys.exit(0)
