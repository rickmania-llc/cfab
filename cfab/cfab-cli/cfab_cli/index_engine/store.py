"""Store access for the index engine: locks, the registry, the run state and shared helpers."""

from __future__ import annotations

import contextlib
import json
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterator, Optional

from .. import local_config, project_resolver
from ..engine import transaction
from ..engine.hooks import now_utc
from ..engine.transaction import LockTimeoutError, Transaction
from ..validation.errors import PreconditionError, ValidationError
from .exclusions import choose_exclude_list
from .units import DEFAULT_UNIT_MAX_DIRS, DEFAULT_UNIT_MAX_FILES

REGISTRY_ATTEMPTS = 3
REGISTRY_RETRY_SECONDS = 0.02
RUN_STATE_VERSION = 1
RUN_STATE_FILE = "index-run.json"


def refuse(reason: str, message: str, **details) -> PreconditionError:
    return PreconditionError(message, details={"reason": reason, **details})


def knowledge_dir(cfab_dir: Path) -> Path:
    return cfab_dir / "knowledge"


def registry_path(cfab_dir: Path) -> Path:
    return knowledge_dir(cfab_dir) / "projects.json"


def project_dir(cfab_dir: Path, project_id: str) -> Path:
    return knowledge_dir(cfab_dir) / "projects" / project_id


def index_json_path(cfab_dir: Path, project_id: str) -> Path:
    return project_dir(cfab_dir, project_id) / "index.json"


def run_state_path(cfab_dir: Path, project_id: str) -> Path:
    return project_dir(cfab_dir, project_id) / RUN_STATE_FILE


def code_map_dir(cfab_dir: Path, project_id: str) -> Path:
    return project_dir(cfab_dir, project_id) / "code-map"


@contextlib.contextmanager
def project_lock(cfab_dir: Path, project_id: str) -> Iterator[None]:
    # The timeout is read here, not at import, so tests can shorten it.
    with transaction.advisory_lock(index_json_path(cfab_dir, project_id), timeout=transaction._LOCK_TIMEOUT):
        yield


@contextlib.contextmanager
def registry_lock(cfab_dir: Path) -> Iterator[None]:
    with transaction.advisory_lock(registry_path(cfab_dir), timeout=transaction._LOCK_TIMEOUT):
        yield


def _read_registry_text(path: Path) -> Optional[str]:
    try:
        return path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None


def load_registry(cfab_dir: Path) -> Optional[dict]:
    """The registry, or None when absent; a commit may move the file aside for an instant."""
    path = registry_path(cfab_dir)
    for attempt in range(REGISTRY_ATTEMPTS):
        text = _read_registry_text(path)
        if text is not None:
            data = json.loads(text)
            if not isinstance(data, dict):
                raise ValueError(f"{path}: top-level value is not a JSON object")
            return data
        if attempt + 1 < REGISTRY_ATTEMPTS:
            time.sleep(REGISTRY_RETRY_SECONDS)
    return None


def registry_entries(registry: Optional[dict]) -> list[dict]:
    projects = registry.get("projects") if isinstance(registry, dict) else None
    return [p for p in projects if isinstance(p, dict)] if isinstance(projects, list) else []


def find_entry(registry: Optional[dict], project_id: str) -> Optional[dict]:
    for entry in registry_entries(registry):
        if entry.get("id") == project_id:
            return entry
    return None


def require_entry(cfab_dir: Path, project_id: str) -> dict:
    registry = load_registry(cfab_dir)
    entry = find_entry(registry, project_id)
    if entry is None:
        available = [e.get("id") for e in registry_entries(registry)]
        raise refuse(
            "project_not_registered",
            f"Project '{project_id}' is not registered. Register it with `cfab register-project <path>`.",
            project_id=project_id,
            available_projects=available,
        )
    return entry


@contextlib.contextmanager
def locked_project(cfab_dir: Path, project_id: str) -> Iterator[dict]:
    """Hold the project lock and yield the entry as read under it."""
    # Checked before the lock too: taking a lock creates its directory.
    require_entry(cfab_dir, project_id)
    with project_lock(cfab_dir, project_id):
        yield require_entry(cfab_dir, project_id)


def change_entry(
    cfab_dir: Path,
    project_id: str,
    mutate: Callable[[dict], None],
    also: Optional[Callable[[Transaction], None]] = None,
) -> dict:
    """Under the registry lock: load, change one entry in place, stamp it and commit."""
    with registry_lock(cfab_dir):
        registry = load_registry(cfab_dir)
        entry = find_entry(registry, project_id)
        if entry is None:
            require_entry(cfab_dir, project_id)
        mutate(entry)
        entry["updated_at"] = now_utc()
        with Transaction(cfab_dir) as txn:
            txn.write_json(registry_path(cfab_dir), registry)
            if also is not None:
                also(txn)
    return entry


def read_run_state(cfab_dir: Path, project_id: str, attempts: int = 1) -> Optional[dict]:
    """The run state, or None; a lockless reader passes *attempts* to ride out a commit's move-aside."""
    path = run_state_path(cfab_dir, project_id)
    for attempt in range(attempts):
        try:
            text = path.read_text(encoding="utf-8")
            break
        except FileNotFoundError:
            if attempt + 1 < attempts:
                time.sleep(REGISTRY_RETRY_SECONDS)
    else:
        return None
    try:
        data = json.loads(text)
    except ValueError as exc:
        raise refuse(
            "run_state_unreadable",
            f"The run state of '{project_id}' cannot be read ({exc}). Run `cfab index reset {project_id} --confirm`.",
            project_id=project_id,
        ) from exc
    if not isinstance(data, dict):
        raise refuse(
            "run_state_unreadable",
            f"The run state of '{project_id}' is not a JSON object. Run `cfab index reset {project_id} --confirm`.",
            project_id=project_id,
        )
    return data


def listed_files(index: dict) -> list:
    """The ``files`` of an index.json object; a value that is not a list counts as none."""
    files = index.get("files")
    return files if isinstance(files, list) else []


def run_state_exists(cfab_dir: Path, project_id: str) -> bool:
    return run_state_path(cfab_dir, project_id).exists()


def new_run_state(baseline: str, orientation: str) -> dict:
    now = now_utc()
    return {
        "version": RUN_STATE_VERSION,
        "baseline_commit": baseline,
        "started_at": now,
        "orientation": orientation,
        "orientation_set_at": now,
    }


def write_run_state(cfab_dir: Path, project_id: str, state: dict, txn: Optional[Transaction] = None) -> None:
    if txn is not None:
        txn.write_json(run_state_path(cfab_dir, project_id), state)
        return
    with Transaction(cfab_dir) as own:
        own.write_json(run_state_path(cfab_dir, project_id), state)


def remove_run_state(cfab_dir: Path, project_id: str) -> bool:
    path = run_state_path(cfab_dir, project_id)
    try:
        path.unlink()
    except FileNotFoundError:
        return False
    return True


def has_stored_list(entry: dict) -> bool:
    config = entry.get("index_config")
    return isinstance(config, dict) and isinstance(config.get("exclude"), list)


def check_exclude_list(entry: dict, run_state: Optional[dict]) -> None:
    """A run state on an entry with no stored list is refused; the machine list never stands in."""
    if run_state is not None and not has_stored_list(entry):
        project_id = entry.get("id")
        raise refuse(
            "exclude_list_missing",
            f"Project '{project_id}' has a run in progress but no stored exclusion list. "
            f"Run `cfab index reset {project_id} --confirm` and start the run again.",
            project_id=project_id,
        )


def resolve_project_dir(entry: dict, cfg: Optional[local_config.LocalConfig] = None) -> Path:
    project_id = entry.get("id")
    resolved = project_resolver.resolve(project_id, entry, cfg if cfg is not None else local_config.load())
    if resolved["path"] is None or not resolved["exists"]:
        raise refuse(
            "project_unresolved",
            f"Project '{project_id}' does not resolve to a directory on this machine. Fix it with "
            f"`cfab config project-roots add <dir>` or `cfab config override set {project_id} <dir>`.",
            project_id=project_id,
            folder=resolved["folder"],
        )
    return Path(resolved["path"])


def nodes_on_disk(cfab_dir: Path, project_id: str) -> list[str]:
    """Every directory that has a node file, as a plan path."""
    root = code_map_dir(cfab_dir, project_id)
    if not root.is_dir():
        return []
    found = []
    for node in root.rglob("index.md"):
        if not node.is_file():
            continue
        rel = node.parent.relative_to(root).as_posix()
        found.append("." if rel in ("", ".") else rel)
    return sorted(found)


def documented_set(cfab_dir: Path, project_id: str, plan) -> set[str]:
    return {d for d in nodes_on_disk(cfab_dir, project_id) if d in plan.directories}


@dataclass(frozen=True)
class EffectiveConfig:
    exclude: list[str]
    exclude_source: str
    max_dirs: int
    max_files: int


def _limit(config: dict, key: str, default: int) -> int:
    value = config.get(key)
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 1 else default


def effective_config(entry: dict, machine_list: Optional[list[str]]) -> EffectiveConfig:
    exclude, source = choose_exclude_list(entry, machine_list)
    config = entry.get("index_config") if isinstance(entry.get("index_config"), dict) else {}
    return EffectiveConfig(
        exclude=exclude,
        exclude_source=source,
        max_dirs=_limit(config, "unit_max_dirs", DEFAULT_UNIT_MAX_DIRS),
        max_files=_limit(config, "unit_max_files", DEFAULT_UNIT_MAX_FILES),
    )


def machine_list_for_copy() -> tuple[list[str], str]:
    """The effective machine list, for copying into a project; a config with problems is refused."""
    cfg = local_config.load()
    if cfg.warnings:
        raise ValidationError(
            "local.json has problems; fix or remove it before the CLI copies its exclusion list",
            details={"config_path": str(local_config.config_path()), "warnings": cfg.warnings},
        )
    return local_config.effective_index_excludes(cfg)


def machine_list_for_view() -> tuple[Optional[list[str]], list[str]]:
    """The user's machine list or None, and the load warnings; a config with problems gives None."""
    cfg = local_config.load()
    if cfg.warnings:
        return None, list(cfg.warnings)
    return cfg.index_excludes, []


def map_db_error(exc: BaseException) -> BaseException:
    """A locked or busy search database becomes a lock timeout; anything else is left alone."""
    if isinstance(exc, sqlite3.OperationalError):
        text = str(exc).lower()
        if "locked" in text or "busy" in text:
            return LockTimeoutError(f"The search database is busy: {exc}")
    return exc
