"""Apply and dry run: the store step, then the assets under the branch lock, then the record, last."""

from __future__ import annotations

import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, Optional

from . import agy as agy_mod
from . import assets
from . import codex as codex_mod
from . import payload as payload_mod
from . import record as record_mod
from . import sessions as sessions_mod
from . import startup_line as startup_mod
from ..manifest import MANIFEST_FILENAME, bump_manifest
from .roots import Roots, prerequisites, resolve_roots

COMPONENTS = ("store", "claude", "codex", "agy", "sessions")

LEFT_UNDONE = ["the store layout", "the shared assets", "the Claude files", "the Codex adapter",
               "the Antigravity adapter", "the session helper", "the record"]
BACKUP_HINT = ("to keep a real backup first, run 'cfab export --all-projects --include-planning'")


class SetupRefused(Exception):
    """Setup will not run on this account now; nothing was written."""

    def __init__(self, message: str, details: dict) -> None:
        super().__init__(message)
        self.message = message
        self.details = details


class SetupLockTimeout(Exception):
    """The branch lock or the store gate was not free within the wait."""

    def __init__(self, message: str, details: Optional[dict] = None) -> None:
        super().__init__(message)
        self.message = message
        self.details = details or {}


class SetupIOError(Exception):
    """A file-system failure part way through; running again completes the work."""

    def __init__(self, message: str, details: dict) -> None:
        super().__init__(message)
        self.message = message
        self.details = details


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _layout_mod():
    from ..branchlib import layout

    return layout


def _cli_version() -> str:
    from ..manifest import CLI_VERSION

    return CLI_VERSION


def choose_components(requested: Optional[Iterable[str]], codex_present: bool, agy_present: bool = False) -> list[str]:
    """The default, auto, is store, claude and sessions, plus codex/agy when each binary is present."""
    if requested is None:
        return [c for c in COMPONENTS if (c != "codex" or codex_present) and (c != "agy" or agy_present)]
    return [c for c in COMPONENTS if c in set(requested)]


def _codex_absent_result(components: Optional[Iterable[str]], selected: list) -> Optional[dict]:
    """Auto leaves codex out when Codex is absent; the run still reports the component skipped, with the reason."""
    if components is None and "codex" not in selected:
        return codex_mod.skipped(codex_mod.NOT_FOUND)
    return None


def _agy_absent_result(components: Optional[Iterable[str]], selected: list) -> Optional[dict]:
    """Auto leaves agy out when agy is absent; the run still reports the component skipped, with the reason."""
    if components is None and "agy" not in selected:
        return agy_mod.skipped(agy_mod.NOT_FOUND)
    return None


def _in_flight(roots: Roots) -> list[str]:
    from ..branchlib.operations import _find_in_flight_runs

    if not roots.store_path.is_dir():
        return []
    return _find_in_flight_runs(roots.store_path)


def _refusal(roots: Roots, blockers: Optional[list] = None) -> Optional[SetupRefused]:
    layout = roots.layout
    if layout.state == "unsupported":
        real_dir = roots.store_path.is_dir() and not roots.store_path.is_symlink()
        found = _layout_mod().migration_blockers(layout) if real_dir else []
        return SetupRefused(
            f"the store at {roots.store_path} cannot be set up: {layout.reason}",
            {"store_state": layout.state, "reason": layout.reason, "store_path": str(roots.store_path),
             "blockers": found, "left_undone": LEFT_UNDONE})
    if layout.state == "plain":
        blockers = _layout_mod().migration_blockers(layout) if blockers is None else blockers
        if blockers:
            return SetupRefused(
                "the plain store at " + str(roots.store_path) + " cannot be migrated now: "
                + "; ".join(b["detail"] for b in blockers) + f"; {BACKUP_HINT}",
                {"store_state": layout.state, "reason": layout.reason, "store_path": str(roots.store_path),
                 "blockers": blockers, "left_undone": LEFT_UNDONE})
    return None


def _skipped_for_prerequisites(prereqs: dict, ident: dict) -> list[str]:
    skipped = []
    if not prereqs["codex"]["present"]:
        skipped.append("the Codex adapter: codex not found on PATH")
    if not prereqs["agy"]["present"]:
        skipped.append("the Antigravity adapter: agy not found on PATH")
    if not prereqs["git"]["present"] and ident.get("origin") == "checkout":
        skipped.append("the payload commit: git not found on PATH")
    return skipped


def prerequisite_notes(prereqs: dict) -> list[str]:
    notes = []
    if not prereqs["claude"]["present"]:
        notes.append("claude is not on PATH: the agents and skills were placed for when Claude Code arrives")
    if not prereqs["python3"]["present"]:
        notes.append("python3 is not on PATH: the factory's bookkeeping commands need it")
    return notes


def _store_status_planned(state: str) -> str:
    return {"absent": "created", "interrupted": "completed", "plain": "migrated"}.get(state, "unchanged")


def _sessions_ready(payload_root: Path, selected: list) -> Optional[sessions_mod.Ready]:
    return sessions_mod.readiness(payload_root) if "sessions" in selected else None


def _plan_assets(roots: Roots, payload_root: Path, files: list, ident: dict, selected: list,
                 recorded: dict, ready: Optional[sessions_mod.Ready], with_agy: bool) -> dict:
    plans = {}
    if "store" in selected:
        plans["store"] = assets.plan_store(roots, payload_root, files, ident, recorded, _current_shared(roots))
    if "claude" in selected:
        plans["claude"] = assets.plan_claude(roots, files, recorded)
    if ready is not None and ready.interpreter is not None:
        plans["sessions"] = sessions_mod.plan(roots, payload_root, ready.interpreter, with_agy, _cli_version(),
                                              recorded)
    return plans


def _sessions_entry(ready: sessions_mod.Ready, old_entry: Optional[dict],
                    startup: Optional[startup_mod.Change]) -> dict:
    """The answer about the start-up line is kept with the component; a skipped run leaves what is placed."""
    if ready.interpreter is None:
        if (old_entry or {}).get("status") == "deployed":
            return old_entry
        return {"status": "skipped", "reason": ready.reason}
    line = startup.entry if startup is not None else (old_entry or {}).get("startup_line")
    return {"status": "deployed", "startup_line": line}


def _adapter_entry(result: dict, old_entry: Optional[dict]) -> dict:
    """A skipped or failed run leaves the adapter's files where they are, so a recorded deployment stays recorded."""
    if result["status"] != "skipped":
        return {"status": "deployed"}
    if (old_entry or {}).get("status") == "deployed":
        return old_entry
    return {"status": "skipped", "reason": result["reason"]}


def _build_record(roots: Roots, ident: dict, selected: list, plans: dict, codex_result: Optional[dict],
                  old: Optional[dict], store_status: str, carried: Optional[list] = None,
                  agy_result: Optional[dict] = None, ready: Optional[sessions_mod.Ready] = None,
                  startup: Optional[startup_mod.Change] = None) -> dict:
    """*carried* are a legacy manifest's entries for components this run leaves alone; they stay recorded."""
    old = old or {}
    old_components = old.get("components") or {}
    old_files = [f for f in old.get("files", []) if isinstance(f, dict)] + list(carried or [])
    components = {}
    for name in COMPONENTS:
        if name == "codex" and codex_result is not None:
            components[name] = _adapter_entry(codex_result, old_components.get("codex"))
        elif name == "agy" and agy_result is not None:
            components[name] = _adapter_entry(agy_result, old_components.get("agy"))
        elif name == "sessions" and ready is not None:
            components[name] = _sessions_entry(ready, old_components.get("sessions"), startup)
        elif name not in selected:
            components[name] = old_components.get(name) or (
                {"status": "deployed"} if any(f.get("component") == name for f in carried or [])
                else {"status": "not_selected"})
        else:
            components[name] = {"status": "deployed"}
    replaced = [name for name in selected if name != "sessions" or name in plans]
    files = [f for f in old_files if f.get("component") not in replaced]
    for name in ("store", "claude", "sessions"):
        if name in plans:
            files.extend(plans[name].files)
    files.sort(key=lambda f: (f.get("component") or "", f.get("dest") or ""))
    old_store = old.get("store") or {}
    now = _now()
    created = old_store.get("layout_created_at") or (now if store_status in ("created", "migrated", "completed")
                                                      else None)
    migrated = old_store.get("migrated_at") or (now if store_status == "migrated" else None)
    return {
        "record_version": record_mod.RECORD_VERSION,
        "cli_version": _cli_version(),
        "deployed_at": now,
        "payload": {k: ident.get(k) for k in ("origin", "commit", "dirty", "digest", "file_count")},
        "store": {"store_path": str(roots.store_path), "branches_root": str(roots.branches_root),
                  "layout_created_at": created, "migrated_at": migrated},
        "components": components,
        "files": files,
    }


def _same_record(new: dict, old: Optional[dict]) -> bool:
    if old is None:
        return False
    return {k: v for k, v in new.items() if k != "deployed_at"} == {k: v for k, v in old.items() if k != "deployed_at"}


def _action_view(action) -> dict:
    return {"op": action.op, "component": action.component, "kind": action.kind, "path": str(action.dest),
            "reason": action.reason, "backup": action.backup or action.backup_beside}


def _common(roots: Roots, payload_root: Path, explicit: bool, components: Optional[Iterable[str]]):
    payload_mod.validate(payload_root, explicit)
    files = list(payload_mod.enumerate_files(payload_root))
    ident = payload_mod.identity(payload_root)
    prereqs = prerequisites()
    selected = choose_components(components, prereqs["codex"]["present"], prereqs["agy"]["present"])
    if "store" not in selected and roots.layout.state != "branch":
        raise SetupRefused(
            f"--components {','.join(selected)} without store needs a store that already has the branch layout; "
            f"the store at {roots.store_path} is {roots.layout.state}",
            {"store_state": roots.layout.state, "components": selected, "left_undone": LEFT_UNDONE})
    return files, ident, prereqs, selected


def _recorded_line(record: Optional[dict]) -> Optional[dict]:
    return (((record or {}).get("components") or {}).get("sessions") or {}).get("startup_line")


def _planned_startup(roots: Roots, record: Optional[dict], choice: Optional[str]) -> startup_mod.Change:
    """What happens to the start-up line; a file that cannot be read is a warning, and nothing is done to it."""
    entry = _recorded_line(record)
    try:
        return startup_mod.planned(roots.home, os.environ, roots.sessions_dir, entry, choice)
    except OSError as exc:
        return _startup_failed(entry, exc)


def _startup_failed(entry: Optional[dict], exc: OSError) -> startup_mod.Change:
    return startup_mod.Change("failed", entry, warnings=(
        f"the shell's start-up file {exc.filename or ''} could not be changed ({exc.strerror}); it is as it was",))


def _startup_paths(change: Optional[startup_mod.Change]) -> list[str]:
    return [str(each.path) for each in (change and change.before, change) if each and each.writes]


def _carry_out_startup(change: startup_mod.Change, before: Optional[dict]) -> startup_mod.Change:
    """Write the start-up file; a failure leaves it alone and the setup goes on."""
    try:
        for each in (change.before, change):
            if each is not None and each.writes:
                startup_mod.replace(each.path, each.data)
    except OSError as exc:
        return _startup_failed(before, OSError(exc.errno, exc.strerror, str(change.path)))
    return change


def startup_question(payload_root: Path, components: Optional[Iterable[str]] = None, again: bool = False,
                     roots: Optional[Roots] = None) -> Optional[dict]:
    """The file and the lines to ask about, or None when nothing is to be asked; *again* repeats an answered one."""
    roots = roots or resolve_roots()
    if components is not None and "sessions" not in components or _refusal(roots) is not None:
        return None
    path = startup_mod.startup_file(roots.home, os.environ)
    entry = _recorded_line(record_mod.read_record(roots)) or {}
    wanted = startup_mod.block(roots.sessions_dir)
    if path is None or (entry.get("answer") == "no" and not again):
        return None
    try:
        data = startup_mod.read(path)
    except OSError:
        return None
    found = startup_mod.ABSENT if data is None else startup_mod.state(data, wanted)
    if found == startup_mod.DAMAGED or (entry.get("answer") == "yes" and found == startup_mod.RIGHT):
        return None
    if sessions_mod.readiness(payload_root).interpreter is None:
        return None
    return {"file": str(path), "lines": wanted.decode("utf-8").splitlines(), "found": found}


_LINE_STATES = {startup_mod.ABSENT: "missing", startup_mod.RIGHT: "present", startup_mod.CHANGED: "changed",
                startup_mod.DAMAGED: "damaged"}


def _not_set_up(roots: Roots, record: Optional[dict]) -> Optional[str]:
    """Why the helper cannot run in this account, or None."""
    entry = ((record or {}).get("components") or {}).get("sessions") or {}
    if entry.get("status") != "deployed":
        return "the session helper is not set up in this account"
    placed = [Path(each["dest"]) for each in (record or {}).get("files", []) if each.get("component") == "sessions"]
    runtime = [roots.sessions_dir / name for name in sessions_mod.ENTRY_FILES]
    runtime += [path for path in placed if path.is_relative_to(roots.sessions_dir)]
    gone = next((path for path in runtime if not path.is_file()), None)
    return gone and f"{gone.relative_to(roots.sessions_dir)} is missing"


def sessions_state(roots: Optional[Roots] = None) -> dict:
    """Whether the helper is set up and what the start-up file holds now, whatever was answered; nothing is written."""
    roots = roots or resolve_roots()
    reason = _not_set_up(roots, record_mod.read_record(roots))
    path = startup_mod.startup_file(roots.home, os.environ)
    line = {"state": "no_line_for_shell", "shell": startup_mod.login_shell(os.environ), "file": None, "lines": None}
    if path is not None:
        wanted = startup_mod.block(roots.sessions_dir)
        state = _LINE_STATES[startup_mod.state(startup_mod.read(path) or b"", wanted)]
        line.update(state=state, file=str(path), lines=wanted.decode("utf-8").splitlines())
    return {"set_up": reason is None, "reason": reason, "startup_line": line}


def set_startup_line(choice: Optional[str], roots: Optional[Roots] = None) -> dict:
    """Add the start-up line on an account that is set up, and record the answer; nothing else is touched."""
    roots = roots or resolve_roots()
    try:
        with _layout_mod().branch_lock(roots.layout):
            record = record_mod.read_record(roots)
            entry = ((record or {}).get("components") or {}).get("sessions") or {}
            if entry.get("status") != "deployed":
                raise SetupRefused("the session helper is not set up in this account; run cfab setup",
                                   {"store_path": str(roots.store_path), "remedy": "cfab setup"})
            change = _carry_out_startup(_planned_startup(roots, record, choice), entry.get("startup_line"))
            touched = _startup_paths(change)
            if change.entry != entry.get("startup_line"):
                components = {**record["components"], "sessions": {**entry, "startup_line": change.entry}}
                record_mod.write_record(roots, {**record, "components": components})
                touched.append(str(record_mod.record_path(roots)))
    except TimeoutError as exc:
        raise SetupLockTimeout(str(exc), {"store_path": str(roots.store_path)}) from exc
    except OSError as exc:
        raise SetupIOError(f"the setup record could not be written: {exc}", {}) from exc
    return {"startup_line": change.status, "file": change.path and str(change.path), "files_touched": touched,
            "warnings": list(change.warnings), "notes": list(change.notes)}


def _report_sessions(base: dict, roots: Roots, ready: Optional[sessions_mod.Ready],
                     startup: Optional[startup_mod.Change]) -> None:
    """The parts of a run's answer that are about the session helper."""
    base["startup_line"] = startup.status if startup is not None else None
    base["sessions"] = None
    if ready is None:
        return
    base["sessions"] = {"status": base["statuses"]["sessions"], "reason": ready.reason,
                        "runtime": str(roots.sessions_dir), "interpreter": ready.interpreter,
                        "startup_file": str(startup.path) if startup is not None and startup.path else None}
    if ready.reason:
        base["skipped"] = base["skipped"] + [f"the session helper: {ready.reason}"]
    if startup is not None:
        base["notes"] = base["notes"] + list(startup.notes)
        base["warnings"] = base["warnings"] + list(startup.warnings)


def dry_run(payload_root: Path, explicit: bool = False, components: Optional[Iterable[str]] = None,
            roots: Optional[Roots] = None, startup_line: Optional[str] = None) -> dict:
    """The actions an apply would take now, as a plan; nothing is written."""
    roots = roots or resolve_roots()
    files, ident, prereqs, selected = _common(roots, payload_root, explicit, components)
    state = roots.layout.state
    base = _result_base(roots, ident, prereqs, selected)
    refusal = _refusal(roots)
    if refusal is not None:
        base.update({"refusal": {"message": refusal.message, "details": refusal.details}, "actions": [],
                     "files_touched": [], "statuses": {}})
        return base
    source, earlier = record_mod.earlier_deployment(roots)
    recorded = {f["dest"]: f for f in earlier}
    ready = _sessions_ready(payload_root, selected)
    plans = _plan_assets(roots, payload_root, files, ident, selected, recorded, ready, prereqs["agy"]["present"])
    actions = [a for p in plans.values() for a in p.actions]
    if state != "branch":
        actions = [a for a in actions if not (a.op == assets.MKDIR and a.kind == "dir")]
    codex_result = _codex_absent_result(components, selected)
    if "codex" in selected:
        # The adapter needs the shared factory assets; with the store selected, apply places the payload's copies first.
        store_dir = payload_root / "cfab" if "store" in selected else None
        codex_result = codex_mod.run_adapter(roots, payload_root, codex_mod.DRY_RUN, prereqs["codex"]["present"],
                                             store_dir=store_dir)
    agy_result = _agy_absent_result(components, selected)
    if "agy" in selected:
        store_dir = payload_root / "cfab" if "store" in selected else None
        agy_result = agy_mod.run_adapter(roots, payload_root, agy_mod.DRY_RUN, prereqs["agy"]["present"],
                                         store_dir=store_dir)
    old = record_mod.read_record(roots)
    startup = _planned_startup(roots, old, startup_line) if "sessions" in plans else None
    store_status = _store_status_planned(state) if "store" in selected else "not_selected"
    new_record = _build_record(roots, ident, selected, plans, codex_result, old, store_status,
                               _carried(source, earlier, selected), agy_result=agy_result, ready=ready,
                               startup=startup)
    record_planned = not _same_record(new_record, old)
    touched = [str(a.dest) for a in actions]
    if codex_result and codex_result["status"] != "skipped":
        touched += [c["path"] for c in codex_result["changes"]]
    if agy_result and agy_result["status"] != "skipped":
        touched += [c["path"] for c in agy_result["changes"]]
    touched += _startup_paths(startup)
    if record_planned:
        touched.append(str(record_mod.record_path(roots)))
    manifest = record_mod.legacy_manifest_path(roots) if source == "manifest" else None
    if manifest is not None:
        touched.append(str(manifest))
    store_manifest = _missing_store_manifest(roots, selected)
    if store_manifest is not None:
        touched.append(str(store_manifest))
    if store_status == "unchanged" and any(a.component == "store" for a in actions):
        store_status = "refreshed"
    base.update({
        "refusal": None,
        "statuses": _statuses(store_status, plans, selected, codex_result, record_planned, agy_result=agy_result,
                              ready=ready),
        "actions": [_action_view(a) for a in actions],
        "files_touched": touched,
        "written": sum(1 for a in actions if a.op == assets.WRITE) + len(_startup_paths(startup)),
        "removed": sum(1 for a in actions if a.op == assets.REMOVE),
        "unchanged": sum(p.unchanged for p in plans.values()),
        "backups": [str(a.dest) for a in actions if a.backup or a.backup_beside],
        "warnings": base["warnings"] + [w for p in plans.values() for w in p.warnings]
        + (codex_result["warnings"] if codex_result else [])
        + (agy_result["warnings"] if agy_result else []),
    })
    _report_sessions(base, roots, ready, startup)
    if store_status == "migrated":
        base["notes"] = base["notes"] + [f"the plain store at {roots.store_path} will be migrated; {BACKUP_HINT}"]
    return base


def _missing_store_manifest(roots: Roots, selected: list) -> Optional[Path]:
    """A store without its manifest makes the desktop app report that watching is unavailable until the first change."""
    if "store" not in selected:
        return None
    branch = record_mod.active_branch_dir(roots) or roots.store_path
    return None if (branch / MANIFEST_FILENAME).exists() else roots.store_path / MANIFEST_FILENAME


def _carried(source: str, earlier: list, selected: list) -> list:
    if source != "manifest":
        return []
    return [e for e in earlier if e.get("component") not in selected]


def _current_shared(roots: Roots) -> Optional[Path]:
    """Before a migration a plain store holds the shared entries itself; afterwards the shared area holds them."""
    return roots.store_path if roots.layout.state == "plain" else None


def _result_base(roots: Roots, ident: dict, prereqs: dict, selected: list) -> dict:
    warnings = []
    runs = _in_flight(roots) if roots.layout.state == "branch" else []
    if runs:
        warnings.append("factory runs are in flight in the store: " + ", ".join(runs))
    old = record_mod.read_record(roots)
    return {
        "state_before": "never_set_up" if old is None else "set_up",
        "store_state": roots.layout.state,
        "components": selected,
        "prerequisites": {name: {**v, "note": None} for name, v in prereqs.items()},
        "notes": prerequisite_notes(prereqs),
        "skipped": _skipped_for_prerequisites(prereqs, ident),
        "warnings": warnings,
        "in_flight_runs": runs,
        "payload": ident,
    }


def _statuses(store_status: str, plans: dict, selected: list, codex_result: Optional[dict],
              record_written: bool, agy_result: Optional[dict] = None,
              ready: Optional[sessions_mod.Ready] = None) -> dict:
    claude = "not_selected"
    if "claude" in selected:
        claude = "deployed" if plans["claude"].actions else "unchanged"
    codex = "not_selected"
    if codex_result is not None:
        codex = codex_result["status"] if codex_result["status"] in ("skipped", "unchanged") else "deployed"
    agy = "not_selected"
    if agy_result is not None:
        agy = agy_result["status"] if agy_result["status"] in ("skipped", "unchanged") else "deployed"
    sessions = "not_selected"
    if ready is not None:
        sessions = ("skipped" if "sessions" not in plans else
                    "deployed" if plans["sessions"].actions else "unchanged")
    return {"store": store_status, "claude": claude, "codex": codex, "agy": agy, "sessions": sessions,
            "record": "written" if record_written else "unchanged"}


def apply(payload_root: Path, explicit: bool = False, components: Optional[Iterable[str]] = None,
          roots: Optional[Roots] = None, startup_line: Optional[str] = None) -> dict:
    """Bring the account to a complete and current install; refused before any write when unsafe."""
    roots = roots or resolve_roots()
    files, ident, prereqs, selected = _common(roots, payload_root, explicit, components)
    refusal = _refusal(roots)
    if refusal is not None:
        raise refusal
    layout_mod = _layout_mod()
    state = roots.layout.state
    base = _result_base(roots, ident, prereqs, selected)
    done: list[str] = []

    store_status = "not_selected"
    if "store" in selected:
        store_status = "unchanged"
        try:
            if state in ("absent", "interrupted"):
                store_status = layout_mod.ensure_layout(roots.layout)
            elif state == "plain":
                from ..engine import store_gate

                store_status = layout_mod.migrate_plain_store(roots.layout, store_gate.acquire_exclusive)
        except TimeoutError as exc:
            raise SetupLockTimeout(str(exc), {"store_path": str(roots.store_path)}) from exc
        except layout_mod.MigrationRefused as exc:
            raise SetupRefused(str(exc), {"store_state": state, "blockers": exc.blockers,
                                          "left_undone": LEFT_UNDONE}) from exc
        except layout_mod.MigrationError as exc:
            if exc.code == "store_busy":
                raise SetupLockTimeout(str(exc), {"code": exc.code, "detail": exc.detail}) from exc
            raise SetupIOError(str(exc), {"code": exc.code, "detail": exc.detail, "done": done}) from exc
        except OSError as exc:
            raise SetupIOError(f"the store layout could not be completed: {exc}", {"done": done}) from exc
        if store_status != "unchanged":
            done.append(f"store layout {store_status}")
        roots = _reresolve(roots)

    touched: list[str] = []
    backups: list[str] = []
    codex_result = _codex_absent_result(components, selected)
    agy_result = _agy_absent_result(components, selected)
    ready = _sessions_ready(payload_root, selected)
    startup: Optional[startup_mod.Change] = None
    plans: dict = {}
    record_written = False
    try:
        with layout_mod.branch_lock(roots.layout):
            old = record_mod.read_record(roots)
            source, earlier = record_mod.earlier_deployment(roots)
            recorded = {f["dest"]: f for f in earlier}
            plans = _plan_assets(roots, payload_root, files, ident, selected, recorded, ready,
                                 prereqs["agy"]["present"])
            if "sessions" in plans:
                sessions_mod.make_private(roots)
            for name in ("store", "claude", "sessions"):
                if name in plans:
                    outcome = assets.execute(roots, plans[name].actions)
                    touched += outcome.written + outcome.removed + outcome.created_dirs
                    backups += outcome.backups
                    done.append(f"{name}: {len(outcome.written)} written, {len(outcome.removed)} removed")
            store_manifest = _missing_store_manifest(roots, selected)
            if store_manifest is not None:
                bump_manifest(roots.store_path, active_branch=_registry_view(roots)[0])
                touched.append(str(store_manifest))
            if "codex" in selected:
                codex_result = codex_mod.run_adapter(roots, payload_root, codex_mod.DEPLOY,
                                                     prereqs["codex"]["present"])
                if codex_result["status"] != "skipped":
                    touched += [c["path"] for c in codex_result["changes"]]
            if "agy" in selected:
                agy_result = agy_mod.run_adapter(roots, payload_root, agy_mod.DEPLOY,
                                                 prereqs["agy"]["present"])
                if agy_result["status"] != "skipped":
                    touched += [c["path"] for c in agy_result["changes"]]
            if "sessions" in plans:
                startup = _carry_out_startup(_planned_startup(roots, old, startup_line), _recorded_line(old))
                touched += _startup_paths(startup)
            new_record = _build_record(roots, ident, selected, plans, codex_result, old, store_status,
                                       _carried(source, earlier, selected), agy_result=agy_result, ready=ready,
                                       startup=startup)
            if not _same_record(new_record, old):
                record_mod.write_record(roots, new_record)
                record_written = True
                touched.append(str(record_mod.record_path(roots)))
            if source == "manifest":
                manifest = record_mod.legacy_manifest_path(roots)
                if manifest is not None:
                    manifest.unlink(missing_ok=True)
                    touched.append(str(manifest))
    except TimeoutError as exc:
        raise SetupLockTimeout(str(exc), {"store_path": str(roots.store_path)}) from exc
    except OSError as exc:
        raise SetupIOError(f"setup stopped on a file-system failure: {exc}; run it again to complete the work",
                           {"done": done, "files_touched": touched}) from exc

    if store_status == "unchanged" and any(a.component == "store" for a in plans.get("store", assets.Plan()).actions):
        store_status = "refreshed"
    actions = [a for p in plans.values() for a in p.actions]
    base.update({
        "statuses": _statuses(store_status, plans, selected, codex_result, record_written, agy_result=agy_result,
                              ready=ready),
        "files_touched": touched,
        "written": sum(1 for a in actions if a.op == assets.WRITE) + len(_startup_paths(startup)),
        "removed": sum(1 for a in actions if a.op == assets.REMOVE),
        "unchanged": sum(p.unchanged for p in plans.values()),
        "backups": backups,
        "skipped": base["skipped"]
        + ([f"the Codex adapter: {codex_result['reason']}"]
           if codex_result and codex_result["status"] == "skipped"
           and "codex" in selected and prereqs["codex"]["present"] else [])
        + ([f"the Antigravity adapter: {agy_result['reason']}"]
           if agy_result and agy_result["status"] == "skipped"
           and "agy" in selected and prereqs["agy"]["present"] else []),
        "warnings": base["warnings"] + [w for p in plans.values() for w in p.warnings]
        + (codex_result["warnings"] if codex_result else [])
        + (agy_result["warnings"] if agy_result else []),
        "codex": codex_result and {k: codex_result[k] for k in ("status", "reason", "changes", "kept")},
        "agy": agy_result and {k: agy_result[k] for k in ("status", "reason", "changes", "kept")},
    })
    _report_sessions(base, roots, ready, startup)
    return base


def _reresolve(roots: Roots) -> Roots:
    """The same roots with the layout read again after the store step changed it."""
    from dataclasses import replace

    return replace(roots, layout=_layout_mod().resolve_layout(roots.store_path))


def _registry_view(roots: Roots) -> tuple[Optional[str], Optional[list]]:
    data = _layout_mod().registry_view(roots.layout)
    if data is None:
        return None, None
    return data.get("active_branch"), [b["name"] for b in data.get("branches", [])]


def _legacy_deploy(roots: Roots) -> bool:
    if record_mod.legacy_manifest_path(roots) is not None:
        return True
    shared = roots.shared_dir
    return any((shared / d).is_dir() and any((shared / d).iterdir()) for d in payload_mod.MIRRORED_DIRS)


def _difference(action) -> dict:
    return {"component": action.component, "path": str(action.dest), "kind": action.reason}


def _deploy_json_difference(roots: Roots, record: dict) -> Optional[dict]:
    path = assets.deploy_json_path(roots)
    current = assets.read_deploy_json(roots)
    if current is None:
        return {"component": "store", "path": str(path), "kind": assets.MISSING}
    recorded = record.get("payload") or {}
    if current.get("commit") != recorded.get("commit") or current.get("dirty") != recorded.get("dirty"):
        return {"component": "store", "path": str(path), "kind": assets.MODIFIED}
    return None


UNCHECKED = "unchecked"


def _codex_differences(roots: Roots, payload_root: Path) -> list[dict]:
    """The adapter's own check: each pending write or removal, each edited artifact it keeps, or why it could not run."""
    result = codex_mod.run_adapter(roots, payload_root, codex_mod.CHECK, True)
    if result["status"] == "skipped":
        # A prerequisite skip (Python 3.10) is what apply records too, so only a failure is a difference.
        if not codex_mod.failed(result):
            return []
        return [{"component": "codex", "path": str(roots.codex_home), "kind": UNCHECKED, "reason": result["reason"]}]
    found = []
    for change in result["changes"]:
        exists = Path(change["path"]).exists()
        kind = assets.OBSOLETE if change["op"] == "remove" else (assets.MODIFIED if exists else assets.MISSING)
        found.append({"component": "codex", "path": change["path"], "kind": kind})
    found += [{"component": "codex", "path": path, "kind": assets.MODIFIED} for path in result["kept"]]
    if result["returncode"] == 3 and not found:
        found.append({"component": "codex", "path": str(roots.codex_home), "kind": assets.MISSING,
                      "reason": "the Codex adapter has no manifest of its deployment"})
    return found


def _agy_differences(roots: Roots, payload_root: Path) -> list[dict]:
    """The Antigravity adapter's own check: pending writes/removals, kept files, or why it could not run."""
    result = agy_mod.run_adapter(roots, payload_root, agy_mod.CHECK, True)
    if result["status"] == "skipped":
        if not agy_mod.failed(result):
            return []
        return [{"component": "agy", "path": str(roots.gemini_config), "kind": UNCHECKED, "reason": result["reason"]}]
    found = []
    for change in result["changes"]:
        exists = Path(change["path"]).exists()
        kind = assets.OBSOLETE if change["op"] == "remove" else (assets.MODIFIED if exists else assets.MISSING)
        found.append({"component": "agy", "path": change["path"], "kind": kind})
    found += [{"component": "agy", "path": path, "kind": assets.MODIFIED} for path in result["kept"]]
    if result["returncode"] == 3 and not found:
        found.append({"component": "agy", "path": str(roots.gemini_config), "kind": assets.MISSING,
                      "reason": "the Antigravity adapter has no manifest of its deployment"})
    return found


def check(payload_root: Path, explicit: bool = False, components: Optional[Iterable[str]] = None,
          roots: Optional[Roots] = None) -> dict:
    """Read-only: what an apply would find, compared with the record and this CLI's payload; takes no lock."""
    roots = roots or resolve_roots()
    payload_mod.validate(payload_root, explicit)
    files = list(payload_mod.enumerate_files(payload_root))
    ident = payload_mod.identity(payload_root)
    prereqs = prerequisites()
    selected = choose_components(components, prereqs["codex"]["present"], prereqs["agy"]["present"])
    layout = roots.layout
    record = record_mod.read_record(roots)
    _, earlier = record_mod.earlier_deployment(roots)
    recorded = {f["dest"]: f for f in earlier}

    ready = _sessions_ready(payload_root, selected)
    differences: list[dict] = []
    if layout.state in ("branch", "plain", "interrupted") or record is not None:
        plans = _plan_assets(roots, payload_root, files, ident, selected, recorded, ready,
                             prereqs["agy"]["present"])
        for plan in plans.values():
            differences += [_difference(a) for a in plan.actions if a.kind not in ("deploy_json", "tiers", "dir")]
        if "store" in selected and record is not None:
            found = _deploy_json_difference(roots, record)
            if found:
                differences.append(found)
    if "codex" in selected and prereqs["codex"]["present"]:
        differences += _codex_differences(roots, payload_root)
    if "agy" in selected and prereqs["agy"]["present"]:
        differences += _agy_differences(roots, payload_root)
    if ready is not None and ready.interpreter is not None:
        kind = startup_mod.difference(roots.sessions_dir, _recorded_line(record))
        if kind:
            differences.append({"component": "sessions", "path": _recorded_line(record)["file"], "kind": kind})

    if record is None:
        state = "never_set_up"
    elif layout.state == "branch" and not differences:
        state = "current"
    else:
        state = "drifted"
    active, branches = _registry_view(roots)
    blockers = _layout_mod().migration_blockers(layout) if layout.state == "plain" else []
    record_components = (record or {}).get("components") or {}
    return {
        "state": state,
        "store": {
            "state": layout.state, "reason": layout.reason, "store_path": str(roots.store_path),
            "branches_root": str(roots.branches_root), "active_branch": active, "branches": branches,
            "migration": {"needed": layout.state == "plain", "blockers": blockers},
        },
        "record": None if record is None else {k: record.get(k) for k in ("cli_version", "deployed_at", "payload")},
        "payload": {k: ident.get(k) for k in ("origin", "commit", "dirty", "digest")},
        "components": {
            name: {"recorded": (record_components.get(name) or {}).get("status"),
                   "would_deploy": name in selected and (name not in ("codex", "agy") or prereqs[name]["present"])
                   and (name != "sessions" or ready.interpreter is not None)}
            for name in COMPONENTS
        },
        "differences": differences,
        "prerequisites": prereqs,
        "in_flight_runs": _in_flight(roots) if layout.state in ("branch", "plain") else [],
        "legacy_deploy": record is None and _legacy_deploy(roots),
    }


def _remove_selection(roots: Roots, components: Optional[Iterable[str]], prereqs: dict) -> list[str]:
    """Auto also covers recorded Codex/Antigravity deployments: removing adapter files needs no client binary."""
    selected = choose_components(components, prereqs["codex"]["present"], prereqs["agy"]["present"])
    record = record_mod.read_record(roots)
    record_components = (record or {}).get("components") or {}
    for name in ("codex", "agy"):
        recorded_status = (record_components.get(name) or {}).get("status")
        if components is None and name not in selected and recorded_status == "deployed":
            selected.append(name)
    return selected


def _plan_remove(roots: Roots, selected: list, components: Optional[Iterable[str]]) -> dict:
    """What a remove would do now, from the record or the legacy manifest; refused when nothing is recorded."""
    source, entries = record_mod.earlier_deployment(roots)
    if source == "none":
        raise SetupRefused(f"nothing is recorded for {roots.store_path}: there is no setup record and no deploy "
                           "manifest, so there is nothing to remove",
                           {"store_path": str(roots.store_path), "store_state": roots.layout.state})
    if "store" in selected:
        runs = _in_flight(roots)
        if runs:
            raise SetupRefused("the store component cannot be removed while factory runs are in flight: "
                               + ", ".join(runs), {"in_flight_runs": runs, "components": selected})
    warnings: list[str] = []
    kept: list[str] = []
    actions = []
    for entry in entries:
        if entry.get("component") not in selected or entry.get("component") in ("codex", "agy"):
            continue
        dest = Path(entry["dest"])
        if not record_mod.contained(roots, dest):
            warnings.append(f"recorded path {dest} is outside the directories setup manages; left in place")
            kept.append(str(dest))
            continue
        if record_mod.is_kept(roots, dest) or not dest.is_file():
            continue
        actions.append(assets.Action(assets.REMOVE, entry["component"], entry.get("kind") or "file", dest,
                                     assets.OBSOLETE, backup=record_mod.needs_backup(roots, dest,
                                                                                     entry.get("sha256"))))
    if "store" in selected:
        deploy_json = assets.deploy_json_path(roots)
        if deploy_json.is_file():
            actions.append(assets.Action(assets.REMOVE, "store", "deploy_json", deploy_json, assets.OBSOLETE))
    record = record_mod.read_record(roots)
    record_components = (record or {}).get("components") or {}
    startup = startup_mod.Change("absent")
    if "sessions" in selected:
        try:
            startup = startup_mod.removal(_recorded_line(record))
        except OSError as exc:
            startup = _startup_failed(None, exc)
        warnings += startup.warnings
        warnings += [f"the session {name} is running and goes on; cfab sessions still lists, opens and ends it"
                     for name in sessions_mod.running_names()]
        kept += [str(startup.path)] if startup.status == "damaged" else []
    recorded_codex = (record_components.get("codex") or {}).get("status")
    recorded_agy = (record_components.get("agy") or {}).get("status")
    remaining = [e for e in ((record or {}).get("files", []) if record is not None else entries)
                 if isinstance(e, dict) and e.get("component") not in selected]
    return {"source": source, "record": record, "actions": actions, "warnings": warnings, "kept": kept,
            "remaining": remaining, "startup": startup,
            "run_codex": "codex" in selected and (recorded_codex == "deployed" or components is not None),
            "run_agy": "agy" in selected and (recorded_agy == "deployed" or components is not None)}


def _record_after_remove(roots: Roots, payload_root: Path, plan: dict, selected: list,
                         codex_result: Optional[dict], agy_result: Optional[dict] = None) -> Optional[dict]:
    """The record a remove leaves, or None when nothing deployed is left to describe."""
    record = plan["record"]
    if record is None:
        if not plan["remaining"]:
            return None
        ident = payload_mod.identity(payload_root)
        return _build_record(roots, ident, [], {}, None, None, "unchanged", plan["remaining"])
    components_view = dict(record.get("components") or {})
    for name in selected:
        if name == "codex" and (codex_result is None or codex_result["status"] == "skipped"):
            continue
        if name == "agy" and (agy_result is None or agy_result["status"] == "skipped"):
            continue
        components_view[name] = {"status": "not_selected"}
    if not plan["remaining"] and not any((c or {}).get("status") == "deployed" for c in components_view.values()):
        return None
    return {**record, "files": plan["remaining"], "components": components_view, "deployed_at": _now()}


def _remove_result(roots: Roots, plan: dict, selected: list, codex_result: Optional[dict],
                   new_record: Optional[dict], agy_result: Optional[dict] = None) -> dict:
    actions = plan["actions"]
    warnings, kept = list(plan["warnings"]), list(plan["kept"])
    touched = [str(a.dest) for a in actions] + _startup_paths(plan["startup"])
    for name, label, adapter_result in (
        ("codex", "Codex", codex_result),
        ("agy", "Antigravity", agy_result),
    ):
        if adapter_result is not None:
            warnings += adapter_result["warnings"]
            if adapter_result["status"] == "skipped":
                recorded = ((plan["record"] or {}).get("components") or {}).get(name, {}).get("status")
                if recorded == "deployed":
                    warnings.append(f"the {label} adapter's files were not removed ({adapter_result['reason']}); "
                                    "the record still lists the component as deployed")
            else:
                touched += [c["path"] for c in adapter_result["changes"]]
                kept += adapter_result["kept"]
    record_status = "unchanged"
    if plan["record"] is not None:
        record_status = "written" if new_record is not None else "removed"
        touched.append(str(record_mod.record_path(roots)))
    elif new_record is not None:
        record_status = "written"
        touched.append(str(record_mod.record_path(roots)))
    manifest = record_mod.legacy_manifest_path(roots) if plan["source"] == "manifest" else None
    if manifest is not None:
        touched.append(str(manifest))
    statuses = {name: ("not_selected" if name not in selected else
                       "removed" if any(a.component == name for a in actions) else "unchanged")
                for name in ("store", "claude", "sessions")}
    statuses["codex"] = ("not_selected" if codex_result is None else
                         "skipped" if codex_result["status"] == "skipped" else "removed")
    statuses["agy"] = ("not_selected" if agy_result is None else
                       "skipped" if agy_result["status"] == "skipped" else "removed")
    statuses["record"] = record_status
    return {"store_state": roots.layout.state, "components": selected, "source": plan["source"],
            "statuses": statuses, "files_touched": touched, "kept": kept, "warnings": warnings, "backups": [],
            "actions": [_action_view(a) for a in actions]}


def remove(payload_root: Path, explicit: bool = False, components: Optional[Iterable[str]] = None,
           dry_run: bool = False, roots: Optional[Roots] = None) -> dict:
    """Undo what the record (or a legacy manifest) lists; branch data, the layout and backups stay."""
    roots = roots or resolve_roots()
    payload_mod.validate(payload_root, explicit)
    prereqs = prerequisites()
    selected = _remove_selection(roots, components, prereqs)
    plan = _plan_remove(roots, selected, components)
    if dry_run:
        codex_result = None
        if plan["run_codex"]:
            codex_result = codex_mod.run_adapter(roots, payload_root, codex_mod.UNINSTALL_DRY_RUN,
                                                 prereqs["codex"]["present"])
        agy_result = None
        if plan["run_agy"]:
            agy_result = agy_mod.run_adapter(roots, payload_root, agy_mod.UNINSTALL_DRY_RUN,
                                             prereqs["agy"]["present"])
        new_record = _record_after_remove(roots, payload_root, plan, selected, codex_result, agy_result=agy_result)
        result = _remove_result(roots, plan, selected, codex_result, new_record, agy_result=agy_result)
        result["removed"] = [str(a.dest) for a in plan["actions"]]
        result["backups"] = [str(a.dest) for a in plan["actions"] if a.backup]
        return result

    try:
        with _layout_mod().branch_lock(roots.layout):
            plan = _plan_remove(roots, selected, components)
            # The start-up line goes first: a shell that opens in between then finds nothing half removed.
            startup = _carry_out_startup(plan["startup"], None)
            plan["warnings"] += startup.warnings if startup is not plan["startup"] else ()
            plan["startup"] = startup
            outcome = assets.execute(roots, plan["actions"])
            if "sessions" in selected:
                sessions_mod.clear_caches(roots)
            codex_result = None
            if plan["run_codex"]:
                codex_result = codex_mod.run_adapter(roots, payload_root, codex_mod.UNINSTALL,
                                                     prereqs["codex"]["present"])
            agy_result = None
            if plan["run_agy"]:
                agy_result = agy_mod.run_adapter(roots, payload_root, agy_mod.UNINSTALL,
                                                 prereqs["agy"]["present"])
            new_record = _record_after_remove(roots, payload_root, plan, selected, codex_result, agy_result=agy_result)
            if new_record is not None:
                record_mod.write_record(roots, new_record)
            elif plan["record"] is not None:
                record_mod.remove_record(roots)
            manifest = record_mod.legacy_manifest_path(roots) if plan["source"] == "manifest" else None
            if manifest is not None:
                manifest.unlink(missing_ok=True)
    except TimeoutError as exc:
        raise SetupLockTimeout(str(exc), {"store_path": str(roots.store_path)}) from exc
    except OSError as exc:
        raise SetupIOError(f"remove stopped on a file-system failure: {exc}; run it again to complete it",
                           {"files_touched": [str(a.dest) for a in plan["actions"]]}) from exc
    result = _remove_result(roots, plan, selected, codex_result, new_record, agy_result=agy_result)
    result["removed"] = outcome.removed
    result["backups"] = outcome.backups
    return result
