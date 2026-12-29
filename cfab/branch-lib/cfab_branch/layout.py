"""Where a store's branch layout lives, and what state it is in.

Standard library only, and nothing from this package at module level:
``config`` derives its paths from ``resolve_layout()``, so the rule exists
once. Functions that need the lock or the registry import them in their body.
"""

from __future__ import annotations

import json
import os
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping, Optional

SHARED_DIR_NAME = "_shared"
SETUP_DIR_NAME = "_setup"
REGISTRY_NAME = "metadata.json"
LOCK_NAME = ".branch-lock"
MIGRATION_MARKER = "migration.json"
DEFAULT_STORE_NAME = ".cfab"

ABSENT = "absent"
PLAIN = "plain"
BRANCH = "branch"
INTERRUPTED = "interrupted"
UNSUPPORTED = "unsupported"


@dataclass(frozen=True)
class Layout:
    store_path: Path
    branches_root: Path
    state: str
    reason: str

    @property
    def shared_dir(self) -> Path:
        return self.branches_root / SHARED_DIR_NAME

    @property
    def registry_file(self) -> Path:
        return self.branches_root / REGISTRY_NAME

    @property
    def lock_file(self) -> Path:
        return self.branches_root / LOCK_NAME

    @property
    def setup_dir(self) -> Path:
        return self.branches_root / SETUP_DIR_NAME

    @property
    def migration_file(self) -> Path:
        return self.setup_dir / MIGRATION_MARKER


class _RegistryUnreadable(Exception):
    pass


def default_store_path(environ: Mapping[str, str] = os.environ) -> Path:
    """The store path every tool addresses: CFAB_DIR when set and not empty, else ~/.cfab."""
    value = environ.get("CFAB_DIR") or os.path.join("~", DEFAULT_STORE_NAME)
    return absolute_store_path(value)


def absolute_store_path(value: "str | os.PathLike[str]") -> Path:
    return Path(os.path.abspath(os.path.expanduser(os.fspath(value))))


def sibling_root(store_path: Path) -> Path:
    return store_path.parent / (store_path.name + "-branches")


def _sibling_holds_only(root: Path, allowed: frozenset[str]) -> bool:
    if not os.path.lexists(root):
        return True
    if root.is_symlink() or not root.is_dir():
        return False
    shared = root / SHARED_DIR_NAME
    if os.path.lexists(shared) and (shared.is_symlink() or not shared.is_dir()):
        return False
    return {p.name for p in root.iterdir()} <= allowed


def _sibling_unclaimed(root: Path) -> bool:
    # The old deploy script made _shared beside a plain store without a registry, so that root is still free.
    return _sibling_holds_only(root, frozenset({SHARED_DIR_NAME, SETUP_DIR_NAME, LOCK_NAME}))


def read_registry(registry: Path) -> Optional[dict]:
    """The registry's data, None when there is no file; raises when it does not parse or has the wrong shape."""
    if not registry.is_file():
        return None
    try:
        data = json.loads(registry.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise _RegistryUnreadable(f"registry {registry} cannot be read: {exc}") from exc
    branches = data.get("branches", []) if isinstance(data, dict) else None
    if (not isinstance(branches, list)
            or not all(isinstance(b, dict) and isinstance(b.get("name"), str) for b in branches)
            or not isinstance(data.get("active_branch"), (str, type(None)))):
        raise _RegistryUnreadable(f"registry {registry} cannot be read: it is not an object with a list of "
                                  "named branches")
    return data


def registry_view(layout: "Layout") -> Optional[dict]:
    """The layout's registry when it is readable and well formed, else None."""
    try:
        return read_registry(layout.registry_file)
    except _RegistryUnreadable:
        return None


def _registered_names(parent: Path) -> Optional[list[str]]:
    """The branch names a registry in *parent* lists, None when there is no registry file."""
    data = read_registry(parent / REGISTRY_NAME)
    return None if data is None else [b["name"] for b in data.get("branches", [])]


def resolve_layout(store_path: "str | os.PathLike[str] | None" = None) -> Layout:
    """Classify a store path; pure reads, nothing is created or changed."""
    store = default_store_path() if store_path is None else absolute_store_path(store_path)
    sibling = sibling_root(store)
    is_link = store.is_symlink()
    exists = os.path.lexists(store)

    try:
        if exists and store.is_dir():
            branch_dir = Path(os.path.realpath(store)) if is_link else store
            names = _registered_names(branch_dir.parent)
            if names is not None and branch_dir.name in names:
                return Layout(store, branch_dir.parent, BRANCH, f"branch {branch_dir.name} of {branch_dir.parent}")
    except _RegistryUnreadable as exc:
        return Layout(store, sibling, UNSUPPORTED, str(exc))

    try:
        read_registry(sibling / REGISTRY_NAME)
    except _RegistryUnreadable as exc:
        return Layout(store, sibling, UNSUPPORTED, str(exc))

    unclaimed = _sibling_unclaimed(sibling)
    if exists and not is_link and store.is_dir() and unclaimed:
        return Layout(store, sibling, PLAIN, "a plain store directory")
    if not exists and unclaimed:
        return Layout(store, sibling, ABSENT, "no store yet")
    marker = sibling / SETUP_DIR_NAME / MIGRATION_MARKER
    if (not exists or is_link) and (marker.is_file() or (not exists and not unclaimed)):
        return Layout(store, sibling, INTERRUPTED, "a layout that was started and not finished")
    return Layout(store, sibling, UNSUPPORTED, _unsupported_reason(store, is_link, exists))


def _unsupported_reason(store: Path, is_link: bool, exists: bool) -> str:
    if is_link and not store.exists():
        return f"{store} is a link whose target is missing"
    if is_link:
        return f"{store} links to a directory no branch registry lists"
    if exists and not store.is_dir():
        return f"{store} is not a directory"
    return f"{store} is a plain directory beside a branches root that is already in use"


# Seconds to wait for the branch lock; tests shorten it.
LOCK_WAIT_SECONDS = 5.0

CREATED = "created"
COMPLETED = "completed"
UNCHANGED = "unchanged"

_STEP_NAMES = (
    "_step_directories",
    "_step_main_directory",
    "_step_shared_entries",
    "_step_scaffold",
    "_step_links",
    "_step_registry",
    "_step_store_link",
    "_step_marker",
)


def _utc_stamp() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def _registry_data(layout: Layout) -> Optional[dict]:
    return registry_view(layout)


def _branch_dirs(layout: Layout) -> list[Path]:
    data = _registry_data(layout)
    names = [b["name"] for b in data.get("branches", [])] if data else ["main"]
    return [layout.branches_root / n for n in names if (layout.branches_root / n).is_dir()]


def _step_directories(layout: Layout) -> bool:
    changed = False
    for path in (layout.branches_root, layout.shared_dir, layout.setup_dir):
        if not path.is_dir():
            path.mkdir(parents=True, exist_ok=True)
            changed = True
    return changed


def _step_main_directory(layout: Layout) -> bool:
    data = _registry_data(layout)
    if data and data.get("branches"):
        return False
    main = layout.branches_root / "main"
    if main.is_dir():
        return False
    main.mkdir()
    return True


def _step_shared_entries(layout: Layout) -> bool:
    from .config import SHARED_ARTIFACTS

    changed = False
    stamp = _utc_stamp()
    for branch_dir in _branch_dirs(layout):
        for entry in SHARED_ARTIFACTS:
            path = branch_dir / entry
            if not os.path.lexists(path) or path.is_symlink():
                continue
            shared = layout.shared_dir / entry
            if os.path.lexists(shared):
                dest = layout.setup_dir / "backups" / stamp / branch_dir.name / entry
                dest.parent.mkdir(parents=True, exist_ok=True)
                _rename(path, dest)
            else:
                layout.shared_dir.mkdir(parents=True, exist_ok=True)
                _rename(path, shared)
            changed = True
    return changed


def _step_scaffold(layout: Layout) -> bool:
    from .operations import _create_empty_scaffold

    main = layout.branches_root / "main"
    if not main.is_dir():
        return False
    stubs = [main / "knowledge" / "projects.json", main / "knowledge" / "integrations" / "index.json",
             main / "planning" / "epics.json"]
    dirs = [main / "knowledge" / "projects", main / "knowledge" / "integrations", main / "planning" / "epics",
            main / "backlogs"]
    if all(os.path.lexists(p) for p in stubs) and all(d.is_dir() for d in dirs):
        return False
    _create_empty_scaffold(main)
    return True


def _step_links(layout: Layout) -> bool:
    from .config import SHARED_ARTIFACTS
    from .paths import create_shared_symlinks

    changed = False
    for branch_dir in _branch_dirs(layout):
        if all(os.path.lexists(branch_dir / e) for e in SHARED_ARTIFACTS):
            continue
        create_shared_symlinks(branch_dir)
        changed = True
    return changed


def _step_registry(layout: Layout) -> bool:
    from datetime import datetime, timezone

    from .registry import BranchRegistry

    if layout.registry_file.exists():
        return False
    BranchRegistry(layout.registry_file).save({
        "version": 1,
        "active_branch": "main",
        "branches": [{"name": "main", "created_at": datetime.now(timezone.utc).isoformat(), "description": None}],
    })
    return True


def _step_store_link(layout: Layout) -> bool:
    if os.path.lexists(layout.store_path):
        return False
    data = _registry_data(layout) or {}
    active = data.get("active_branch") or "main"
    layout.store_path.parent.mkdir(parents=True, exist_ok=True)
    os.symlink(layout.branches_root / active, layout.store_path)
    return True


def _step_marker(layout: Layout) -> bool:
    try:
        layout.migration_file.unlink()
    except FileNotFoundError:
        return False
    return True


def run_layout_steps(layout: Layout, first: int = 1, last: int = 8) -> bool:
    """Run steps first..last of the layout, each a no-op when its result is in place; the caller holds the lock."""
    changed = False
    module = sys.modules[__name__]
    for name in _STEP_NAMES[first - 1:last]:
        changed = getattr(module, name)(layout) or changed
    return changed


def branch_lock(layout: Layout, operation: str = "setup", timeout: Optional[float] = None):
    from .lock import BranchLock

    lock = BranchLock(layout.lock_file, timeout=LOCK_WAIT_SECONDS if timeout is None else timeout)
    lock.operation = operation
    return lock


def ensure_layout(layout: Layout) -> str:
    """Create or complete the branch layout under the branch lock; safe to run again after any interruption."""
    if layout.state == BRANCH:
        return UNCHANGED
    with branch_lock(layout):
        changed = run_layout_steps(layout)
    if not changed:
        return UNCHANGED
    return CREATED if layout.state == ABSENT else COMPLETED


IMPORT_RECORDS = (".import-staging", "records")

MIGRATED = "migrated"


class MigrationRefused(Exception):
    """A plain store cannot be migrated now; nothing was changed."""

    def __init__(self, blockers: list[dict]) -> None:
        super().__init__("migration refused: " + "; ".join(b["detail"] for b in blockers))
        self.blockers = blockers


class MigrationError(Exception):
    """The move could not be made; what the call created was removed again."""

    def __init__(self, code: str, detail: str) -> None:
        super().__init__(f"{code}: {detail}")
        self.code = code
        self.detail = detail


def pending_import_records(store_path: Path) -> list[Path]:
    """Swap records an interrupted import left; the CLI settles them on its next start."""
    records = store_path.joinpath(*IMPORT_RECORDS)
    try:
        return sorted(p for p in records.iterdir() if p.name.endswith(".json") and p.is_file())
    except OSError:
        return []


def migration_blockers(layout: Layout) -> list[dict]:
    """What stops a plain store from being moved now; pure reads."""
    from . import mcp_notify
    from .operations import _find_in_flight_runs

    blockers: list[dict] = []
    processes = mcp_notify.find_mcp_processes()
    if processes:
        pids = [p["pid"] for p in processes]
        blockers.append({"code": "legacy_server_running", "pids": pids,
                         "detail": "a legacy cfab-mcp server is running (process ids "
                                   + ", ".join(str(p) for p in pids) + "); stop it first"})
    runs = _find_in_flight_runs(layout.store_path)
    if runs:
        blockers.append({"code": "factory_run_in_flight", "run_ids": runs,
                         "remedy": [f"cfab run cancel {r}" for r in runs],
                         "detail": "factory runs are in flight: " + ", ".join(runs) + "; finish them or run "
                                   + ", ".join(f"'cfab run cancel {r}'" for r in runs)})
    records = pending_import_records(layout.store_path)
    if records:
        names = [p.name for p in records]
        blockers.append({"code": "import_unsettled", "records": names,
                         "remedy": "run any other cfab verb against the store; the CLI settles the records when it starts",
                         "detail": "an interrupted import left swap records (" + ", ".join(names)
                                   + "); run any other cfab verb against the store to settle them"})
    if not _sibling_unclaimed(layout.branches_root):
        blockers.append({"code": "branches_root_exists", "path": str(layout.branches_root),
                         "detail": f"{layout.branches_root} already exists and is in use"})
    return blockers


def _rename(src: Path, dst: Path) -> None:
    os.rename(src, dst)


def _link_store(layout: Layout) -> None:
    os.symlink(layout.branches_root / "main", layout.store_path)


def _write_marker(layout: Layout) -> None:
    from datetime import datetime, timezone

    data = {"started_at": datetime.now(timezone.utc).isoformat(), "store_path": str(layout.store_path)}
    tmp = layout.migration_file.with_name(MIGRATION_MARKER + ".tmp")
    tmp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, layout.migration_file)


def migrate_plain_store(layout: Layout, acquire_gate) -> str:
    """Move a plain store directory to become the main branch, with one rename and no copy."""
    import shutil

    blockers = migration_blockers(layout)
    if blockers:
        raise MigrationRefused(blockers)

    root = layout.branches_root
    created_root = not os.path.lexists(root)
    root.mkdir(parents=True, exist_ok=True)
    created_setup = False

    def undo() -> None:
        # Another setup may have filled the root meanwhile; this call created it, so even a _shared is a peer's.
        try:
            layout.migration_file.unlink()
        except FileNotFoundError:
            pass
        if created_root and _sibling_holds_only(root, frozenset({SETUP_DIR_NAME, LOCK_NAME})):
            shutil.rmtree(root, ignore_errors=True)
        elif created_setup and not os.path.lexists(root / "main"):
            shutil.rmtree(layout.setup_dir, ignore_errors=True)

    try:
        lock = branch_lock(layout)
        lock.__enter__()
    except BaseException:
        # The lock's holder owns what is in the root now, its lock file included.
        if created_root:
            try:
                root.rmdir()
            except OSError:
                pass
        raise
    gate = None
    try:
        current = resolve_layout(layout.store_path)
        if current.state != PLAIN:
            if current.state == BRANCH:
                return UNCHANGED
            if current.state == INTERRUPTED:
                return COMPLETED if run_layout_steps(current) else UNCHANGED
            raise MigrationError("not_movable", f"the store changed while setup waited for the lock: {current.reason}")
        created_setup = not layout.setup_dir.exists()
        layout.setup_dir.mkdir(exist_ok=True)
        _write_marker(layout)
        try:
            gate = acquire_gate(layout.store_path, timeout=LOCK_WAIT_SECONDS)
        except Exception as exc:
            undo()
            raise MigrationError("store_busy", f"the store gate could not be taken: {exc}") from exc
        try:
            _rename(layout.store_path, root / "main")
        except OSError as exc:
            undo()
            raise MigrationError("not_movable", f"{layout.store_path} could not be moved: {exc}") from exc
        _link_store(layout)
        run_layout_steps(layout, 3, 8)
    finally:
        if gate is not None:
            gate.release()
        lock.__exit__(None, None, None)
    return MIGRATED
