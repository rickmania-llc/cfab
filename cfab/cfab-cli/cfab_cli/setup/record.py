"""The deployment record, the earlier deployment it or a legacy manifest describes, backups and containment."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

RECORD_NAME = "record.json"
RECORD_VERSION = 1
LEGACY_MANIFEST = ".deploy-manifest.json"

_LEGACY_KINDS = {"agent": ("claude", "agent"), "skill": ("claude", "skill"), "shared-file": ("store", "shared")}
_FROZEN = re.compile(r"^factory-v\d")


def record_path(roots) -> Path:
    return roots.setup_dir / RECORD_NAME


def read_record(roots) -> Optional[dict]:
    try:
        data = json.loads(record_path(roots).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _replace(src: str, dst: Path) -> None:
    os.replace(src, dst)


def write_json_atomic(path: Path, data: dict) -> None:
    """Temporary file in the destination directory, flushed, then renamed over the target."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2, sort_keys=True)
            fh.write("\n")
            fh.flush()
            os.fsync(fh.fileno())
        _replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def write_record(roots, record: dict) -> bool:
    """Write the record unless an equal one is already there; True when the file changed."""
    if read_record(roots) == record:
        return False
    write_json_atomic(record_path(roots), record)
    return True


def remove_record(roots) -> bool:
    try:
        record_path(roots).unlink()
    except FileNotFoundError:
        return False
    return True


def active_branch_dir(roots) -> Optional[Path]:
    """The directory the store path addresses now: the registry's active branch, else the store itself."""
    from ..branchlib.layout import registry_view

    active = (registry_view(roots.layout) or {}).get("active_branch")
    if active and (roots.branches_root / active).is_dir():
        return roots.branches_root / active
    return roots.store_path if roots.store_path.is_dir() else None


def legacy_manifest_path(roots) -> Optional[Path]:
    branch = active_branch_dir(roots)
    if branch is None:
        return None
    path = branch / LEGACY_MANIFEST
    return path if path.is_file() else None


def read_legacy_manifest(roots) -> list[dict]:
    """The deploy script's artifacts as file entries; an entry without a kind or a destination is dropped."""
    path = legacy_manifest_path(roots)
    if path is None:
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    entries = []
    for item in data.get("artifacts", []) if isinstance(data, dict) else []:
        if not isinstance(item, dict):
            continue
        kind, dest = item.get("kind"), item.get("dest")
        if not kind or not dest or kind not in _LEGACY_KINDS:
            continue
        component, mapped = _LEGACY_KINDS[kind]
        # The script spelled dest from $HOME as given ('//', '/./'); Path() collapses those and keeps '..'.
        entries.append({"component": component, "kind": mapped, "dest": str(Path(dest)),
                        "payload_path": None, "sha256": item.get("src_sha256")})
    return entries


def earlier_deployment(roots) -> tuple[str, list[dict]]:
    """("record", files), ("manifest", artifacts) or ("none", []): what an earlier run says it deployed."""
    record = read_record(roots)
    if record is not None:
        return "record", [f for f in record.get("files", []) if isinstance(f, dict) and f.get("dest") and f.get("kind")]
    entries = read_legacy_manifest(roots)
    if entries or legacy_manifest_path(roots) is not None:
        return "manifest", entries
    return "none", []


def contained(roots, path) -> bool:
    """Whether a path lies inside one of the directories setup may act on; relative and '..' paths never do."""
    text = os.fspath(path)
    if not os.path.isabs(text) or ".." in Path(text).parts:
        return False
    candidate = Path(text)
    return any(candidate != root and candidate.is_relative_to(root) for root in roots.allowed())


def is_kept(roots, path: Path) -> bool:
    """Frozen pipeline versions and Python caches are never written, removed or backed up."""
    parts = Path(path).parts
    if any(p in ("__pycache__",) for p in parts) or Path(path).name.endswith(".pyc"):
        return True
    try:
        rel = Path(path).relative_to(roots.shared_dir).parts
    except ValueError:
        return False
    return len(rel) >= 2 and rel[0] == "templates" and bool(_FROZEN.match(rel[1]))


def sha256_of(path: Path) -> Optional[str]:
    try:
        digest = hashlib.sha256()
        with open(path, "rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 16), b""):
                digest.update(chunk)
        return digest.hexdigest()
    except OSError:
        return None


def utc_stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")


def needs_backup(roots, path: Path, recorded_sha: Optional[str]) -> bool:
    """A file is backed up before it is replaced or removed unless it still holds what was deployed."""
    if is_kept(roots, path) or not path.is_file() or path.is_symlink():
        return False
    return sha256_of(path) != recorded_sha


def backup_target(roots, path: Path, stamp: str) -> Path:
    base = roots.home if Path(path).is_relative_to(roots.home) else next(
        (r.parent for r in roots.allowed() if Path(path).is_relative_to(r)), Path(path).parent)
    return roots.setup_dir / "backups" / stamp / Path(path).relative_to(base)


def back_up(roots, path: Path, stamp: str) -> Path:
    """Copy a file into the setup folder's backups at its relative location; never pruned by setup."""
    target = backup_target(roots, path, stamp)
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(path, target)
    return target
