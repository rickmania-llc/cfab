"""The single resolver from a project's stored ``path`` to a directory on this machine.

Shared store data holds only a repo folder name; the machine-local config
(``local_config``) maps it to a directory.  Every path consumer (views,
search, freshness, factory bundle) resolves through here.  Kept free of
click/rich so the standalone search reader can import it.
"""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from typing import Optional

from . import local_config
from .local_config import LocalConfig

logger = logging.getLogger("cfab.project_resolver")

SOURCE_OVERRIDE = "override"
SOURCE_LEGACY = "legacy_absolute"
SOURCE_UNRESOLVED = "unresolved"
HOME_ROOT_SPELLING = "~"


def is_legacy_path(stored: str) -> bool:
    """True for a pre-migration stored value: absolute or ``~``-prefixed."""
    return os.path.isabs(stored) or stored.startswith("~")


def folder_name(stored: str) -> str:
    """Return the repo folder name: the stored value, or a legacy value's basename."""
    if is_legacy_path(stored):
        return Path(os.path.expanduser(stored)).name
    return stored


def _is_single_segment(folder: str) -> bool:
    # A dotted or multi-segment value could land outside every root.
    return bool(folder) and folder not in (".", "..") and "/" not in folder


def root_spellings(cfg: LocalConfig) -> list[tuple[str, Path]]:
    """Return ``(root as written, expanded root)`` pairs in resolution order."""
    written = cfg.project_roots or [HOME_ROOT_SPELLING]
    return list(zip(written, local_config.effective_roots(cfg)))


def resolve_under_roots(folder: str, cfg: LocalConfig) -> Optional[tuple[Path, str]]:
    """Return ``(dir, root as written)`` for the first root holding *folder*, else None."""
    if not _is_single_segment(folder):
        return None
    for written, root in root_spellings(cfg):
        candidate = root / folder
        if candidate.is_dir():
            return candidate, written
    return None


def _result(project_id: str, path: Optional[Path], branch: str, folder: str, source: str) -> dict:
    return {
        "project_id": project_id,
        "path": str(path) if path is not None else None,
        "branch": branch,
        "exists": path is not None and path.is_dir(),
        "folder": folder,
        "source": source,
    }


def resolve(project_id: str, entry: dict, cfg: LocalConfig) -> dict:
    """Resolve one ``projects.json`` entry: override, then legacy absolute, then roots."""
    stored = entry.get("path") or ""
    branch = entry.get("branch", "main")
    folder = folder_name(stored)

    override = cfg.overrides.get(project_id)
    if override:
        return _result(project_id, Path(os.path.expanduser(override)), branch, folder, SOURCE_OVERRIDE)
    if is_legacy_path(stored):
        return _result(project_id, Path(os.path.expanduser(stored)), branch, folder, SOURCE_LEGACY)
    found = resolve_under_roots(folder, cfg)
    if found is not None:
        return _result(project_id, found[0], branch, folder, f"root:{found[1]}")
    return _result(project_id, None, branch, folder, SOURCE_UNRESOLVED)


def read_project_entries(knowledge_root: Path) -> Optional[list[dict]]:
    """Return the ``projects.json`` entries, or None when it is missing or unreadable."""
    projects_file = knowledge_root / "projects.json"
    if not projects_file.exists():
        return None
    try:
        data = json.loads(projects_file.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        logger.error("Failed to read %s: %s", projects_file, exc)
        return None
    projects = data.get("projects") if isinstance(data, dict) else None
    if not isinstance(projects, list):
        return None
    return [p for p in projects if isinstance(p, dict)]


def resolve_from_store(
    knowledge_root: Path, project_id: str, cfg: Optional[LocalConfig] = None
) -> Optional[dict]:
    """Resolve *project_id* from the store's registry; None when it is not registered."""
    entries = read_project_entries(knowledge_root)
    if entries is None:
        return None
    for entry in entries:
        if entry.get("id") == project_id:
            return resolve(project_id, entry, cfg if cfg is not None else local_config.load())
    return None
