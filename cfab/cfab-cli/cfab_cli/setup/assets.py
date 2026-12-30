"""What differs between the payload, the earlier deployment and the disk, and carrying that out.

plan_*() only reads and returns actions; execute() is the one place that writes.
Apply, dry run, check and remove all start from the same plan.
"""

from __future__ import annotations

import json
import os
import shutil
import stat
import tempfile
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from . import payload as payload_mod
from . import record as record_mod

WRITE = "write"
REMOVE = "remove"
MKDIR = "mkdir"

MISSING = "missing"
MODIFIED = "modified"
OUTDATED = "outdated"
OBSOLETE = "obsolete"

DEPLOY_JSON = ("templates", "factory", "DEPLOY.json")
TIERS = ("primary", "lens", "verify")


@dataclass
class Action:
    op: str
    component: str
    kind: str
    dest: Path
    reason: str
    payload_path: Optional[str] = None
    source: Optional[Path] = None
    content: Optional[bytes] = None
    backup: bool = False
    backup_beside: bool = False
    mode: Optional[int] = None


@dataclass
class Plan:
    actions: list = field(default_factory=list)
    files: list = field(default_factory=list)
    warnings: list = field(default_factory=list)
    unchanged: int = 0


@dataclass
class Outcome:
    written: list = field(default_factory=list)
    removed: list = field(default_factory=list)
    created_dirs: list = field(default_factory=list)
    backups: list = field(default_factory=list)


def deploy_json_path(roots) -> Path:
    return roots.shared_dir.joinpath(*DEPLOY_JSON)


def tiers_config_path(roots) -> Path:
    return roots.store_path / "factory" / "config.json"


def _compare(roots, plan: Plan, component: str, kind: str, dest: Path, item, recorded: dict,
             disk: Optional[Path] = None) -> None:
    """Add the action, if any, that brings one deployed file in line with the payload; *disk* is where it is now."""
    disk = disk or dest
    source_sha = payload_mod.sha256_file(item.path)
    plan.files.append({"component": component, "kind": kind, "dest": str(dest),
                       "payload_path": item.payload_path, "sha256": source_sha})
    if not disk.is_file():
        plan.actions.append(Action(WRITE, component, kind, dest, MISSING, item.payload_path, item.path))
        return
    disk_sha = record_mod.sha256_of(disk)
    if disk_sha == source_sha:
        plan.unchanged += 1
        return
    was = (recorded.get(str(dest)) or recorded.get(str(disk)) or {}).get("sha256")
    reason = OUTDATED if was is not None and disk_sha == was else MODIFIED
    plan.actions.append(Action(WRITE, component, kind, dest, reason, item.payload_path, item.path,
                               backup=record_mod.needs_backup(roots, disk, was)))


def _removal(roots, plan: Plan, component: str, kind: str, dest: Path, recorded: dict,
             disk: Optional[Path] = None) -> None:
    disk = disk or dest
    entry = recorded.get(str(dest)) or recorded.get(str(disk)) or {}
    plan.actions.append(Action(REMOVE, component, kind, dest, OBSOLETE, payload_path=entry.get("payload_path"),
                               backup=record_mod.needs_backup(roots, disk, entry.get("sha256"))))


def plan_store(roots, payload_root: Path, files: list, ident: dict, recorded: dict,
               current_shared: Optional[Path] = None) -> Plan:
    """The shared area mirrored from the payload, DEPLOY.json, the tiers and the per-branch directories.

    *current_shared* is where the shared entries are now when that is not the shared area: a plain store's
    own directory, whose entries the migration moves there. Actions still name the shared-area paths.
    """
    plan = Plan()

    def current(top: str) -> Path:
        # The migration keeps an entry the shared area already has and backs up the plain store's copy.
        if current_shared is None or os.path.lexists(roots.shared_dir / top):
            return roots.shared_dir
        return current_shared

    wanted = set()
    for item in files:
        if item.kind != payload_mod.SHARED:
            continue
        dest = roots.shared_dir / item.dest
        wanted.add(dest)
        _compare(roots, plan, "store", "shared", dest, item, recorded, current(Path(item.dest).parts[0]) / item.dest)

    for entry in payload_mod.SHARED_ENTRIES if current_shared is not None else ():
        own = current_shared / entry
        if current(entry) == roots.shared_dir and os.path.lexists(own) and not own.is_symlink():
            plan.warnings.append(f"the migration keeps {roots.shared_dir / entry} and moves this store's own "
                                 f"{entry} under {roots.setup_dir / 'backups'}")

    deploy_json = deploy_json_path(roots)
    for entry in payload_mod.MIRRORED_DIRS:
        base = current(entry)
        top = base / entry
        if not top.is_dir():
            continue
        for dirpath, dirnames, filenames in os.walk(top):
            dirnames.sort()
            for name in sorted(filenames):
                path = roots.shared_dir / (Path(dirpath) / name).relative_to(base)
                if path in wanted or path == deploy_json or record_mod.is_kept(roots, path):
                    continue
                _removal(roots, plan, "store", "shared", path, recorded, base / path.relative_to(roots.shared_dir))

    for dest, entry in sorted(recorded.items()):
        if entry.get("component") == "store" and not record_mod.contained(roots, dest):
            plan.warnings.append(f"recorded path {dest} is outside the directories setup manages; skipped")

    _plan_deploy_json(roots, plan, payload_root, ident, current("templates"))
    _plan_tiers(roots, plan)
    _plan_branch_dirs(roots, plan)
    return plan


def claude_dest(roots, item) -> Path:
    sub = "agents" if item.kind == payload_mod.AGENT else "skills"
    return roots.claude_dir / sub / item.dest


def plan_claude(roots, files: list, recorded: dict) -> Plan:
    """Agents and skill files placed in the Claude directory; only files an earlier run recorded are ever removed."""
    plan = Plan()
    wanted = set()
    for item in files:
        if item.kind not in (payload_mod.AGENT, payload_mod.SKILL):
            continue
        dest = claude_dest(roots, item)
        wanted.add(str(dest))
        _compare(roots, plan, "claude", item.kind, dest, item, recorded)
    for dest, entry in sorted(recorded.items()):
        if entry.get("component") != "claude" or dest in wanted:
            continue
        if not record_mod.contained(roots, dest):
            plan.warnings.append(f"recorded path {dest} is outside the directories setup manages; skipped")
            continue
        if Path(dest).is_file():
            _removal(roots, plan, "claude", entry.get("kind") or "agent", Path(dest), recorded)
    return plan


def _deploy_json_content(payload_root: Path, ident: dict) -> dict:
    return {"pipeline_version": payload_mod.pipeline_version(payload_root), "commit": ident.get("commit"),
            "dirty": ident.get("dirty")}


def read_deploy_json(roots, shared: Optional[Path] = None) -> Optional[dict]:
    path = (shared or roots.shared_dir).joinpath(*DEPLOY_JSON)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _plan_deploy_json(roots, plan: Plan, payload_root: Path, ident: dict, shared: Optional[Path] = None) -> None:
    wanted = _deploy_json_content(payload_root, ident)
    current = read_deploy_json(roots, shared)
    if current is not None and all(current.get(k) == v for k, v in wanted.items()) and "deployed_at" in current:
        plan.unchanged += 1
        return
    reason = MISSING if current is None else MODIFIED
    plan.actions.append(Action(WRITE, "store", "deploy_json", deploy_json_path(roots), reason,
                               content=json.dumps(wanted).encode("utf-8")))


def completed_tiers(data: dict) -> dict:
    """Exactly what the deploy script did: missing tiers become default, a missing lens_waves becomes 1."""
    result = json.loads(json.dumps(data))
    tiers = result.setdefault("model_tiers", {})
    for tier in TIERS:
        tiers.setdefault(tier, "default")
    result.setdefault("lens_waves", 1)
    return result


def _plan_tiers(roots, plan: Plan) -> None:
    config = tiers_config_path(roots)
    if config.exists():
        try:
            data = json.loads(config.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            plan.warnings.append(f"factory config {config} is unusable ({exc}); left untouched")
            return
        if not isinstance(data, dict) or not isinstance(data.get("model_tiers", {}), dict):
            plan.warnings.append(f"factory config {config} is not an object with an object model_tiers; left untouched")
            return
        completed = completed_tiers(data)
        if completed == data:
            return
        plan.actions.append(Action(WRITE, "store", "tiers", config, MODIFIED,
                                   content=(json.dumps(completed, indent=2) + "\n").encode("utf-8"),
                                   backup_beside=True))
        return
    plan.actions.append(Action(WRITE, "store", "tiers", config, MISSING,
                               content=(json.dumps(completed_tiers({}), indent=2) + "\n").encode("utf-8")))


BRANCH_DIRS = ("knowledge", "planning", "backlogs")


def _plan_branch_dirs(roots, plan: Plan) -> None:
    for name in BRANCH_DIRS:
        path = roots.store_path / name
        if not path.is_dir():
            plan.actions.append(Action(MKDIR, "store", "dir", path, MISSING))


def _replace(src: str, dst: Path) -> None:
    os.replace(src, dst)


def write_atomic(dest: Path, data: bytes, mode: Optional[int] = None) -> None:
    """Temporary file in the destination directory, then a rename, with the permission bits given."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(dest.parent), prefix=f".{dest.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        if mode is not None:
            os.chmod(tmp, mode)
        _replace(tmp, dest)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _umask() -> int:
    current = os.umask(0o022)
    os.umask(current)
    return current


def deployed_mode(source_mode: Optional[int] = None) -> int:
    """A payload file keeps its execute bits, but never setuid, setgid, sticky or world-write, and the umask applies."""
    if source_mode is None:
        return 0o666 & ~_umask()
    allowed = stat.S_IMODE(source_mode) & ~(stat.S_ISUID | stat.S_ISGID | stat.S_ISVTX | stat.S_IWOTH)
    return allowed & ~_umask()


def _content_of(action: Action) -> tuple[bytes, Optional[int]]:
    if action.kind == "deploy_json":
        data = json.loads(action.content)
        data["deployed_at"] = datetime.now(timezone.utc).isoformat()
        return (json.dumps(data, indent=2) + "\n").encode("utf-8"), deployed_mode()
    if action.content is not None:
        return action.content, deployed_mode() if action.mode is None else action.mode
    return action.source.read_bytes(), deployed_mode(action.source.stat().st_mode)


def execute(roots, actions: list, stamp: Optional[str] = None) -> Outcome:
    """Carry out planned actions: back up first where the plan says so, then write or remove."""
    outcome = Outcome()
    stamp = stamp or record_mod.utc_stamp()
    for action in actions:
        if action.op == MKDIR:
            action.dest.mkdir(parents=True, exist_ok=True)
            outcome.created_dirs.append(str(action.dest))
            continue
        if action.backup and action.dest.is_file():
            outcome.backups.append(str(record_mod.back_up(roots, action.dest, stamp)))
        if action.backup_beside and action.dest.is_file():
            beside = action.dest.with_name(f"{action.dest.name}.{datetime.now(timezone.utc):%Y%m%d-%H%M%S}.bak")
            shutil.copy2(action.dest, beside)
            outcome.backups.append(str(beside))
        if action.op == WRITE:
            data, mode = _content_of(action)
            write_atomic(action.dest, data, mode)
            outcome.written.append(str(action.dest))
        elif action.op == REMOVE:
            try:
                action.dest.unlink()
            except FileNotFoundError:
                continue
            outcome.removed.append(str(action.dest))
            _prune_empty_dirs(roots, action.dest.parent)
    return outcome


def _prune_empty_dirs(roots, directory: Path) -> None:
    """Remove directories a removal left empty, up to (not including) a mirrored directory or skills/."""
    stops = {roots.shared_dir / d for d in payload_mod.MIRRORED_DIRS} | {
        roots.shared_dir, roots.claude_dir / "skills", roots.claude_dir / "agents", roots.gemini_config / "plugins",
        roots.sessions_dir.parent}
    current = directory
    while current not in stops and any(current.is_relative_to(s) for s in stops):
        try:
            current.rmdir()
        except OSError:
            return
        current = current.parent
