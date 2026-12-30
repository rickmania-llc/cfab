"""Replace a whole store subtree with a rename pair journaled by a swap record.

File operations use the store's resolved real path; search journal entries and
derive paths use the root spelling the caller was given, because replay and
derive drop any path that is not lexically under that root.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import tempfile
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Optional

from . import bundle, store_gate
from .transaction import LockTimeoutError, Transaction

logger = logging.getLogger("cfab.engine.tree_swap")

STAGING_DIR = ".import-staging"
RECORDS_DIR = "records"
RECORD_VERSION = 1
KIND_PROJECT = "project"
KIND_PLANNING = "planning"
KIND_EPIC = "epic"
KIND_BACKLOGS = "backlogs"
RUN_STATE_FILE = "index-run.json"

CHECKPOINTS = (
    "staged", "marker-written", "record-written", "old-moved", "new-moved",
    "registry-committed", "derived", "marker-cleared", "old-removed", "record-cleared",
)


def _checkpoint(name: str) -> None:
    """A no-op that tests replace to inject a crash after a step."""


def _rename(src: Path, dst: Path) -> None:
    os.rename(src, dst)


def staging_root(store: Path) -> Path:
    return store / STAGING_DIR


def records_dir(store: Path) -> Path:
    return staging_root(store) / RECORDS_DIR


def pending_records(store: Path) -> list[Path]:
    try:
        return sorted(p for p in records_dir(store).iterdir() if p.name.endswith(".json") and p.is_file())
    except OSError:
        return []


def _fsync_dir(path: Path) -> None:
    try:
        fd = os.open(str(path), os.O_RDONLY | os.O_DIRECTORY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


def _write_durable(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
    _fsync_dir(path.parent)


def _markdown_files(tree: Path) -> list[str]:
    files, _skipped = bundle.walk_planning(tree)
    return [rel for rel in files if rel.endswith(".md")]


def _is_indexable(rel: str) -> bool:
    name = rel.rsplit("/", 1)[-1]
    return rel.endswith(".md") and not name.startswith("CANDIDATES") and name != "README.md"


def _copy_preserved(target: Path, stage: Path) -> None:
    """Carry the local project files the bundle never holds into the stage."""
    _files, skipped = bundle.walk_project(target)
    for item in skipped:
        if item["reason"] != bundle.SKIP_NOT_ALLOW_LISTED:
            continue
        # A local run state would adopt the bundle's nodes under the wrong baseline.
        if item["path"] == RUN_STATE_FILE:
            continue
        src, dst = target / item["path"], stage / item["path"]
        if not src.is_file() or src.is_symlink() or dst.exists():
            continue
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst, follow_symlinks=False)


def _in_tree_lock_files(store: Path, kind: str, target_rel: str) -> list[Path]:
    if kind == KIND_PROJECT:
        candidates = [store / "knowledge" / "projects.json", store / target_rel / "index.json"]
    elif kind == KIND_EPIC:
        candidates = [store / "planning" / "epics.json", store / target_rel / "epic.json"]
    elif kind == KIND_BACKLOGS:
        backlogs_dir = store / "backlogs"
        candidates = []
        if backlogs_dir.is_dir() and not backlogs_dir.is_symlink():
            candidates = sorted(
                p / "backlog.json"
                for p in backlogs_dir.iterdir()
                if p.is_dir() and not p.is_symlink()
            )
    else:
        planning = store / "planning"
        candidates = [planning / "epics.json"]
        epics = planning / "epics"
        if epics.is_dir() and not epics.is_symlink():
            candidates += sorted(p / "epic.json" for p in epics.iterdir() if p.is_dir() and not p.is_symlink())
    return [p for p in candidates if p.parent.is_dir()]


class RegistryError(Exception):
    """A registry file exists but cannot be read as one, so it must not be overwritten."""


class CommittedError(Exception):
    """A step after the change reached disk failed; the change itself stays applied."""

    def __init__(self, cause: Exception) -> None:
        super().__init__(str(cause))
        self.cause = cause


class SettleError(Exception):
    """Swap records that could not be settled; each stays pending for the next attempt."""

    def __init__(self, failures: list[tuple[str, Exception]], settled: int = 0) -> None:
        self.settled = settled
        names = ", ".join(f"{name} ({exc})" for name, exc in failures)
        super().__init__(f"An interrupted import's swap records could not be settled: {names}")
        self.details = {"records": [name for name, _exc in failures]}


def read_registry(store: Path) -> dict[str, Any]:
    """The stored registry; a missing file is empty, one that cannot be read or has no projects list raises."""
    projects_file = store / "knowledge" / "projects.json"
    try:
        data = json.loads(projects_file.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {"projects": []}
    except (OSError, ValueError) as exc:
        raise RegistryError(f"{projects_file} cannot be read ({exc}); repair it and retry") from exc
    if not isinstance(data, dict) or not isinstance(data.get("projects"), list):
        raise RegistryError(f"{projects_file} holds no projects list; repair it and retry")
    return data


def _upsert_registry(store: Path, entry: dict[str, Any], lock: bool) -> None:
    projects_file = store / "knowledge" / "projects.json"
    with Transaction(store, lock_files=[projects_file] if lock else None) as txn:
        data = read_registry(store)
        projects = [p for p in data["projects"] if not (isinstance(p, dict) and p.get("id") == entry["id"])]
        index = next((i for i, p in enumerate(data["projects"])
                      if isinstance(p, dict) and p.get("id") == entry["id"]), len(projects))
        projects.insert(index, entry)
        data["projects"] = projects
        txn.write_json(projects_file, data)


EMPTY_EPICS_REGISTRY = {"version": "1.0", "epics": []}


def read_epics_registry(store: Path) -> dict[str, Any]:
    """planning/epics.json; a missing file is empty, one that cannot be read or has no epics list raises."""
    epics_file = store / "planning" / "epics.json"
    try:
        data = json.loads(epics_file.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {**EMPTY_EPICS_REGISTRY, "epics": []}
    except (OSError, ValueError) as exc:
        raise RegistryError(f"{epics_file} cannot be read ({exc}); repair it and retry") from exc
    if not isinstance(data, dict) or not isinstance(data.get("epics"), list):
        raise RegistryError(f"{epics_file} holds no epics list; repair it and retry")
    return data


def _upsert_epics_entry(store: Path, entry: dict[str, Any], lock: bool) -> None:
    epics_file = store / "planning" / "epics.json"
    with Transaction(store, lock_files=[epics_file] if lock else None) as txn:
        data = read_epics_registry(store)
        epics = data["epics"]
        matches = [i for i, e in enumerate(epics) if isinstance(e, dict) and e.get("slug") == entry["slug"]]
        if matches:
            epics[matches[0]] = entry
            data["epics"] = [e for i, e in enumerate(epics) if i not in matches[1:]]
        else:
            epics.append(entry)
        txn.write_json(epics_file, data)


def _rmtree(path: Path) -> None:
    if path.is_symlink() or path.is_file():
        path.unlink()
    elif path.exists():
        shutil.rmtree(path)


def _discard(path: Path) -> None:
    """Remove a displaced tree; one that resists is left for the next apply's leftover sweep."""
    try:
        _rmtree(path)
    except OSError as exc:
        logger.warning("could not remove %s; the next import apply removes it: %s", path, exc)


def _remove_if_empty(*paths: Path) -> None:
    for path in paths:
        try:
            path.rmdir()
        except OSError:
            pass


@dataclass
class SwapResult:
    target: str
    written: list[str] = field(default_factory=list)
    deleted: list[str] = field(default_factory=list)

    @property
    def embeddings_dirty(self) -> int:
        return sum(1 for rel in self.written + self.deleted if _is_indexable(rel))


def replace_tree(
    cfab_dir: Path,
    kind: str,
    target_rel: str,
    extract: Callable[[Path], None],
    registry_entry: Optional[dict[str, Any]] = None,
    precheck: Optional[Callable[[], None]] = None,
    store: Optional[Path] = None,
) -> SwapResult:
    """Replace ``target_rel`` in *store* (default: *cfab_dir* resolved) while the caller holds the exclusive gate."""
    from ..search import journal
    from ..search.write_through import derive_from_disk

    given = Path(cfab_dir)
    store = Path(store) if store is not None else given.resolve()
    target = store / target_rel
    knowledge = kind == KIND_PROJECT
    swap_id = uuid.uuid4().hex
    base = staging_root(store) / swap_id
    staged, old = base / "new", base / "old"
    record_path = records_dir(store) / f"{swap_id}.json"
    lock_files = _in_tree_lock_files(store, kind, target_rel)
    new_sidecars = [p.with_name(p.name + ".lock") for p in lock_files
                    if not os.path.lexists(p.with_name(p.name + ".lock"))]
    locker = Transaction(store, lock_files=lock_files)
    record_written = moved = False
    try:
        locker._acquire_locks()
        try:
            if precheck is not None:
                precheck()
            staged.mkdir(parents=True)
            extract(staged)
            if knowledge:
                _copy_preserved(target, staged)
            _checkpoint("staged")
            # An epic's guard is per feature, so it is checked again once staged: a run that started while the
            # merged epic was being built still blocks it. The planning replace keeps its single check.
            if precheck is not None and kind == KIND_EPIC:
                precheck()
            old_md = _markdown_files(target) if target.is_dir() else []
            new_md = _markdown_files(staged)
            marker = None
            if knowledge:
                union = sorted(set(old_md) | set(new_md))
                marker = journal.write_marker(store, written_paths=[(given / target_rel / rel, "upsert") for rel in union])
            _checkpoint("marker-written")
        except Exception:
            _rmtree(base)
            _remove_if_empty(records_dir(store), staging_root(store))
            # Nothing was swapped, so leave the old tree as it was, without the sidecars this call created.
            locker._release_locks()
            for sidecar in new_sidecars:
                sidecar.unlink(missing_ok=True)
            raise
        record = {
            "version": RECORD_VERSION, "swap_id": swap_id, "kind": kind, "target": target_rel,
            "staged": f"{STAGING_DIR}/{swap_id}/new", "old": f"{STAGING_DIR}/{swap_id}/old",
            "registry_entry": registry_entry, "created_at": datetime.now(timezone.utc).isoformat(),
            "pid": os.getpid(),
        }
        _write_durable(record_path, json.dumps(record, indent=2).encode("utf-8"))
        record_written = True
        _checkpoint("record-written")
        target.parent.mkdir(parents=True, exist_ok=True)
        if os.path.lexists(target):
            _rename(target, old)
        _checkpoint("old-moved")
        _rename(staged, target)
        moved = True
        _fsync_dir(target.parent)
        _checkpoint("new-moved")
        if knowledge and registry_entry is not None:
            _upsert_registry(store, registry_entry, lock=False)
        elif kind == KIND_EPIC and registry_entry is not None:
            _upsert_epics_entry(store, registry_entry, lock=False)
        _checkpoint("registry-committed")
        deleted = sorted(set(old_md) - set(new_md))
        if knowledge:
            derive_from_disk(store, written_paths=[target / r for r in new_md],
                             deleted_paths=[target / r for r in deleted])
        _checkpoint("derived")
        if marker is not None:
            journal.clear(marker)
        _checkpoint("marker-cleared")
        locker._release_locks()
        _discard(old)
        _remove_if_empty(base)
        _checkpoint("old-removed")
        record_path.unlink()
        _remove_if_empty(records_dir(store), staging_root(store))
        _checkpoint("record-cleared")
        return SwapResult(target_rel, written=new_md, deleted=deleted)
    except Exception as exc:
        if record_written:
            locker._release_locks()
            try:
                settle_pending(store)
            except SettleError as settle_exc:
                logger.warning("%s", settle_exc)
        if moved:
            raise CommittedError(exc) from exc
        raise
    finally:
        locker._release_locks()


def _target_is_absent(target: Path) -> bool:
    """A missing target, or a real directory holding nothing but lock sidecars, counts as absent; symlinks never do."""
    if not os.path.lexists(target):
        return True
    if target.is_symlink() or not target.is_dir():
        return False
    for dirpath, dirnames, filenames in os.walk(target, followlinks=False):
        for name in dirnames + filenames:
            full = os.path.join(dirpath, name)
            if os.path.islink(full) or (name in filenames and not name.endswith(".lock")):
                return False
    shutil.rmtree(target)
    return True


def _settle(store: Path, record: dict[str, Any]) -> None:
    target = store / record["target"]
    staged = store / record["staged"]
    old = store / record["old"]
    # Once staged has been moved onto target, an intentionally empty backlogs/ import
    # is the committed target and must not be deleted and rolled back to old.
    if not staged.exists() and record.get("kind") == KIND_BACKLOGS and target.is_dir() and not target.is_symlink():
        absent = False
    else:
        absent = _target_is_absent(target)
    if staged.exists():
        if absent and old.exists():
            target.parent.mkdir(parents=True, exist_ok=True)
            _rename(old, target)
        _discard(staged)
    elif not absent:
        entry = record.get("registry_entry")
        if record.get("kind") == KIND_PROJECT and isinstance(entry, dict) and entry.get("id"):
            _upsert_registry(store, entry, lock=True)
        elif record.get("kind") == KIND_EPIC and isinstance(entry, dict) and entry.get("slug"):
            _upsert_epics_entry(store, entry, lock=True)
        _discard(old)
    elif old.exists():
        target.parent.mkdir(parents=True, exist_ok=True)
        _rename(old, target)
    _remove_if_empty(old.parent)


def settle_pending(store: Path) -> int:
    """Settle every swap record from disk state alone, raising SettleError for any that failed; the caller holds the gate."""
    settled = 0
    failures: list[tuple[str, Exception]] = []
    for path in pending_records(store):
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
            for key in ("target", "staged", "old"):
                if not isinstance(record.get(key), str) or os.path.isabs(record[key]) or ".." in record[key].split("/"):
                    raise ValueError(f"bad {key}")
        except (OSError, ValueError, AttributeError) as exc:
            logger.warning("swap record %s is unreadable and was set aside: %s", path.name, exc)
            os.replace(path, path.with_name(path.name + ".unreadable"))
            continue
        try:
            _settle(store, record)
        except Exception as exc:
            logger.warning("swap record %s could not be settled and stays pending: %s", path.name, exc)
            failures.append((path.name, exc))
            continue
        path.unlink(missing_ok=True)
        settled += 1
    _remove_if_empty(records_dir(store), staging_root(store))
    if failures:
        raise SettleError(failures, settled)
    return settled


def recover_pending(cfab_dir: Path, wait: bool, timeout: Optional[float] = None) -> bool:
    """Settle swap records a crashed import left behind; True while records are still pending."""
    store = Path(cfab_dir).resolve()
    if not pending_records(store):
        return False
    try:
        gate = store_gate.acquire_exclusive(store, timeout=timeout, blocking=wait)
    except LockTimeoutError:
        return True
    except store_gate.GateUnsupportedError as exc:
        logger.warning("store gate unavailable, recovering swap records ungated: %s", exc)
        gate = None
    settled = 0
    try:
        settled = settle_pending(store)
    except SettleError as exc:
        settled = exc.settled
        raise
    finally:
        if settled:
            from .. import manifest

            manifest.bump_manifest_best_effort(store)
        if gate is not None:
            gate.release()
    return bool(pending_records(store))


def acquire_shared_settled(cfab_dir: Path, timeout: Optional[float] = None) -> store_gate.GateHandle:
    """The shared gate, returned only once no swap record is pending, so a reader never sees a half-swapped tree."""
    import time

    store = Path(cfab_dir).resolve()
    deadline = time.monotonic() + (timeout if timeout is not None else _lock_timeout())
    while True:
        handle = store_gate.acquire_shared(store, timeout=max(0.0, deadline - time.monotonic()))
        if not pending_records(store):
            return handle
        handle.release()
        if time.monotonic() >= deadline:
            raise LockTimeoutError("An interrupted import's swap records could not be settled before the lock timeout")
        recover_pending(store, wait=True, timeout=max(0.0, deadline - time.monotonic()))


def _lock_timeout() -> float:
    from . import transaction

    return transaction._LOCK_TIMEOUT
