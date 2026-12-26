"""Automatic, idempotent, per-store migration of project paths to folder names.

Rewrites ``knowledge/projects.json`` legacy absolute paths to repo folder
names, drops ``path`` from every ``knowledge/projects/{id}/index.json``, and
reconciles the machine-local config so every locally present project still
resolves to the same directory afterwards.

The marker ``knowledge/.path-migration.json`` holds each project's
pre-migration absolute path.  That is machine data: it lives under
``knowledge/`` only so branch copies carry it with the migrated registry,
and any future store export must exclude it.
"""

from __future__ import annotations

import dataclasses
import os
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional
from urllib.parse import urlsplit, urlunsplit

from .. import local_config
from ..io.json_ops import JsonReadError, read_json, read_json_optional
from ..local_config import LocalConfig
from ..project_resolver import folder_name, is_legacy_path, resolve_under_roots
from .hooks import now_utc
from .transaction import Transaction

MARKER_NAME = ".path-migration.json"
MARKER_VERSION = 1
GIT_TIMEOUT_SECONDS = 5

STATUS_MIGRATED = "migrated"
STATUS_ALREADY_MIGRATED = "already_migrated"
STATUS_NO_REGISTRY = "no_projects_json"


class PathMigrationError(Exception):
    """The store cannot be migrated safely right now; it keeps resolving via legacy paths."""


class _AlreadyMigrated(Exception):
    pass


@dataclass
class MigrationResult:
    status: str
    migrated_at: Optional[str] = None
    legacy_roots: dict[str, str] = field(default_factory=dict)
    git_remotes_captured: list[str] = field(default_factory=list)
    overrides_written: list[str] = field(default_factory=list)
    missing_locally: list[str] = field(default_factory=list)
    seeded_roots: list[str] = field(default_factory=list)
    files_touched: list[str] = field(default_factory=list)


def sanitize_remote_url(url: str) -> str:
    """Strip ``user:token@`` userinfo from http(s) remotes; other forms pass through."""
    parts = urlsplit(url)
    if parts.scheme.lower() in ("http", "https") and "@" in parts.netloc:
        return urlunsplit(parts._replace(netloc=parts.netloc.rsplit("@", 1)[1]))
    return url


def capture_git_remote(repo: Path) -> Optional[str]:
    """Return the sanitized ``origin`` URL of *repo*, or None; git failures are ignored."""
    if not (repo / ".git").exists():
        return None
    try:
        completed = subprocess.run(
            ["git", "-C", str(repo), "config", "--get", "remote.origin.url"],
            capture_output=True,
            text=True,
            timeout=GIT_TIMEOUT_SECONDS,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    url = completed.stdout.strip()
    if completed.returncode != 0 or not url:
        return None
    return sanitize_remote_url(url)


def _contract_home(path: str) -> str:
    home = os.path.normpath(str(Path.home()))
    if path == home:
        return "~"
    if path.startswith(home + os.sep):
        return "~/" + path[len(home) + 1:]
    return path


def seed_roots(legacy_paths: list[str]) -> list[str]:
    """Distinct legacy parents, most projects first, ties by first appearance, ``~``-contracted."""
    counts: dict[str, int] = {}
    for legacy in legacy_paths:
        parent = os.path.dirname(legacy)
        counts[parent] = counts.get(parent, 0) + 1
    ranked = sorted(counts, key=lambda parent: -counts[parent])
    return [_contract_home(parent) for parent in ranked]


def _index_files_with_path(knowledge: Path) -> list[Path]:
    projects_dir = knowledge / "projects"
    if not projects_dir.is_dir():
        return []
    found = []
    for index_file in sorted(projects_dir.glob("*/index.json")):
        try:
            data = read_json(index_file)
        except JsonReadError:
            continue
        if isinstance(data, dict) and "path" in data:
            found.append(index_file)
    return found


def _read_result_from_marker(marker: Path) -> MigrationResult:
    try:
        data = read_json_optional(marker) or {}
    except JsonReadError:
        data = {}
    return MigrationResult(
        status=STATUS_ALREADY_MIGRATED,
        migrated_at=data.get("migrated_at"),
        legacy_roots=data.get("legacy_roots") or {},
        git_remotes_captured=data.get("git_remotes_captured") or [],
        overrides_written=data.get("overrides_written") or [],
        missing_locally=data.get("missing_locally") or [],
    )


def _reconcile_local_config(
    present: list[tuple[str, str, str]]
) -> tuple[list[str], list[str], bool]:
    """Seed roots (only when local.json is absent) and pin projects the roots would not reach.

    Roots come from present projects only: a parent of a repo missing on this
    machine would resolve nothing and make every later roots save fail.
    Returns ``(seeded_roots, overrides_written, wrote_config)``.
    """
    seeded: list[str] = []
    written: list[str] = []
    if not present:
        return seeded, written, False

    def _mutate(cfg: LocalConfig) -> LocalConfig:
        if cfg.warnings:
            raise PathMigrationError(
                f"{local_config.config_path()} has problems ({'; '.join(cfg.warnings)}); "
                "fix it so the path migration can reconcile overrides"
            )
        roots = cfg.project_roots
        if not local_config.config_path().exists():
            roots = seed_roots([legacy for _, legacy, _ in present])
            seeded.extend(roots)
        candidate = dataclasses.replace(cfg, project_roots=roots)
        overrides = dict(cfg.overrides)
        for project_id, legacy, folder in present:
            if project_id in overrides:
                continue
            found = resolve_under_roots(folder, candidate)
            if found is None or os.path.normpath(str(found[0])) != legacy:
                overrides[project_id] = legacy
                written.append(project_id)
        return dataclasses.replace(candidate, overrides=overrides)

    local_config.update(_mutate)
    return seeded, written, bool(seeded or written)


def _stage_migration(
    txn: Transaction,
    knowledge: Path,
    index_files: list[Path],
    remote_reader: Callable[[Path], Optional[str]],
) -> MigrationResult:
    projects_file = knowledge / "projects.json"
    marker = knowledge / MARKER_NAME
    registry = read_json(projects_file)
    entries = registry.get("projects") if isinstance(registry, dict) else None
    if not isinstance(entries, list):
        raise PathMigrationError(f"{projects_file} has no 'projects' list")

    result = MigrationResult(status=STATUS_MIGRATED, migrated_at=now_utc())
    present: list[tuple[str, str, str]] = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        project_id, stored = entry.get("id"), entry.get("path")
        if not isinstance(project_id, str) or not isinstance(stored, str) or not is_legacy_path(stored):
            continue
        legacy = os.path.normpath(os.path.expanduser(stored))
        result.legacy_roots[project_id] = legacy
        entry["path"] = folder_name(stored)
        if not Path(legacy).is_dir():
            result.missing_locally.append(project_id)
            continue
        present.append((project_id, legacy, entry["path"]))
        remote = remote_reader(Path(legacy))
        if remote:
            entry["git_remote"] = remote
            result.git_remotes_captured.append(project_id)

    if result.legacy_roots:
        txn.write_json(projects_file, registry)
        result.files_touched.append(str(projects_file))
    for index_file in index_files:
        data = read_json(index_file)
        if isinstance(data, dict) and "path" in data:
            del data["path"]
            txn.write_json(index_file, data)
            result.files_touched.append(str(index_file))

    seeded, written, wrote_config = _reconcile_local_config(present)
    result.seeded_roots, result.overrides_written = seeded, written
    if wrote_config:
        result.files_touched.append(str(local_config.config_path()))

    txn.write_json(marker, {
        "version": MARKER_VERSION,
        "migrated_at": result.migrated_at,
        "legacy_roots": result.legacy_roots,
        "git_remotes_captured": result.git_remotes_captured,
        "overrides_written": result.overrides_written,
        "missing_locally": result.missing_locally,
    })
    result.files_touched.append(str(marker))
    return result


def ensure_store_migrated(
    cfab_dir: Path,
    remote_reader: Callable[[Path], Optional[str]] = capture_git_remote,
) -> MigrationResult:
    """Migrate *cfab_dir* once; a present marker makes every later call a single exists() check."""
    knowledge = cfab_dir / "knowledge"
    marker = knowledge / MARKER_NAME
    if marker.exists():
        return _read_result_from_marker(marker)
    projects_file = knowledge / "projects.json"
    if not projects_file.exists():
        return MigrationResult(status=STATUS_NO_REGISTRY)

    index_files = _index_files_with_path(knowledge)
    try:
        with Transaction(cfab_dir, lock_files=[projects_file, *index_files]) as txn:
            # Another process may have migrated while this one waited for the lock.
            if marker.exists():
                raise _AlreadyMigrated
            return _stage_migration(txn, knowledge, index_files, remote_reader)
    except _AlreadyMigrated:
        return _read_result_from_marker(marker)
