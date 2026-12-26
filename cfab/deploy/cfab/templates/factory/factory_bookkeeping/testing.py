"""testing.py — the testing phase's bookkeeping.

Tracks are named test environments from the project's test config; a run
holds the track recorded in its run-state ``test_track`` until its status is
terminal. Bookkeeping reads the test config only from the copy the
orchestrator passes as ``--test-config-file``.

Listed files are copied into a worktree for the test and removed again. They
are opened only by ``shutil.copyfile``: no value, and no source path, ever
reaches run-state, a plan, a log line or command output — problems name the
destination only.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import logging
import os
import re
import shutil
import stat
import subprocess
from collections.abc import Iterator
from datetime import datetime
from pathlib import Path, PurePosixPath
from typing import Any

from . import e2e, findings, passes, paths, state
from .locking import acquire_advisory_lock, atomic_write_json
from .models import PARALLEL_CASES_ALLOWED
from .passes import (RESULTS_FILENAME, REVIEW_RERUNS_FILENAME, SCREENSHOT_SUFFIXES, _EVIDENCE_NAME, _PRIORITY_RANK,
                     _case_number, _read_json)

logger = logging.getLogger(__name__)

TEST_STATUS_SKIPS = ("not_run", "n/a")


def load_test_config(path: Path | str) -> dict[str, Any] | None:
    """The parsed test config, or None when it is missing, unparseable or not an object."""
    try:
        with open(Path(path).expanduser(), "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError) as exc:
        logger.warning("load_test_config: %s is unreadable: %s", path, exc)
        return None
    return data if isinstance(data, dict) else None


def track_ids(config: dict[str, Any]) -> list[str]:
    tracks = config.get("tracks")
    if not isinstance(tracks, list):
        return []
    return [str(entry.get("id")) for entry in tracks if isinstance(entry, dict) and entry.get("id") is not None]


def find_track(config: dict[str, Any], track_id: str) -> dict[str, Any] | None:
    """``{id, label, values}`` of the config's track ``track_id``, or None when the config has no such track."""
    tracks = config.get("tracks")
    for entry in tracks if isinstance(tracks, list) else []:
        if isinstance(entry, dict) and entry.get("id") is not None and str(entry["id"]) == str(track_id):
            values = entry.get("values")
            return {
                "id": str(entry["id"]),
                "label": entry.get("label"),
                "values": dict(values) if isinstance(values, dict) else {},
            }
    return None


def tracks_in_use(
    project_name: str,
    *,
    exclude_run: str | None = None,
    cfab_dir: Path | str | None = None,
) -> list[dict[str, Any]]:
    """Every non-terminal run of the project that holds a track; a paused run keeps its status and so its track."""
    runs_dir = paths.get_runs_dir(cfab_dir)
    held: list[dict[str, Any]] = []
    if not runs_dir.is_dir():
        return held
    for run_dir in sorted(runs_dir.iterdir(), key=lambda p: p.name):
        if not run_dir.is_dir() or run_dir.name == exclude_run:
            continue
        data = state.read_run_state(run_dir.name, cfab_dir=cfab_dir)
        if data is None or data.get("project_name") != project_name:
            continue
        status = data.get("status")
        track = data.get("test_track")
        if state.is_terminal_status(str(status)) or not isinstance(track, dict) or track.get("id") is None:
            continue
        held.append({
            "track_id": str(track["id"]),
            "run_id": run_dir.name,
            "status": status,
            "phase": data.get("phase"),
            "paused": data.get("testing_pause") is not None,
        })
    return held


@contextlib.contextmanager
def tracks_lock(cfab_dir: Path | str | None = None) -> Iterator[bool]:
    """Hold ``factory/runs/.tracks.lock``; yields False when it could not be taken in time."""
    lock_path = paths.get_tracks_lock_path(cfab_dir)
    with acquire_advisory_lock(lock_path.with_name(lock_path.stem)) as acquired:
        yield acquired


PLACEHOLDER_RE = re.compile(r"(?<!\$)\{([A-Za-z_][A-Za-z0-9_]*)\}")
FILE_PROBLEMS = ("missing_source", "not_ignored", "copy_failed")
DESTINATION_EXISTS = "destination_exists"
PLACED_MODE_MASK = 0o755


def render_instructions(text: Any, values: dict[str, Any]) -> str:
    """Replace ``{name}`` with the track's value; ``${name}`` and names the track lacks stay as written."""
    if not isinstance(text, str):
        return ""

    def replace(match: re.Match[str]) -> str:
        name = match.group(1)
        return str(values[name]) if name in values else match.group(0)

    return PLACEHOLDER_RE.sub(replace, text)


def resolve_source(source: str, project_root: str | None) -> Path:
    """Absolute as written, ``~/`` against the running user's home, anything else under the project path."""
    if source.startswith("~/"):
        return Path.home() / source[2:]
    if os.path.isabs(source):
        return Path(source)
    return Path(project_root or ".") / source


def _listed_files(config: dict[str, Any]) -> list[dict[str, str]]:
    entries = config.get("files")
    listed = []
    for entry in entries if isinstance(entries, list) else []:
        if isinstance(entry, dict) and isinstance(entry.get("dest"), str):
            source = entry.get("source")
            listed.append({"dest": entry["dest"], "source": source if isinstance(source, str) else ""})
    return listed


def _check(config: dict[str, Any], key: str) -> dict[str, Any]:
    value = config.get(key)
    return value if isinstance(value, dict) else {}


def _not_ok(error: str, **extra: Any) -> dict[str, Any]:
    return {"ok": False, "error": error, **extra}


def testing_plan(
    run_id: str,
    test_config_file: Path | str,
    *,
    worktree: str | None = None,
    track_id: str | None = None,
    cfab_dir: Path | str | None = None,
) -> dict[str, Any]:
    """Render the deploy and e2e instructions with the track's current values and write ``testing/plan.json``."""
    run_state = state.read_run_state(run_id, cfab_dir=cfab_dir)
    if run_state is None:
        return _not_ok("run_state_missing")
    config = load_test_config(test_config_file)
    if config is None:
        return _not_ok("test_config_unreadable")

    recorded = run_state.get("test_track") if isinstance(run_state.get("test_track"), dict) else None
    wanted = track_id if track_id is not None else (recorded or {}).get("id")
    track = None
    values: dict[str, Any] = {}
    values_changed = False
    if wanted is not None:
        track = find_track(config, str(wanted))
        if track is None:
            return _not_ok("track_not_configured", track_id=str(wanted))
        values = track["values"]
        if recorded is not None and str(recorded.get("id")) == track["id"]:
            values_changed = (recorded.get("values") or {}) != values

    deploy = _check(config, "deploy")
    e2e_check = _check(config, "e2e")
    project_root = run_state.get("project_root")
    files = [
        {"dest": entry["dest"],
         "source_found": bool(entry["source"]) and resolve_source(entry["source"], project_root).is_file()}
        for entry in _listed_files(config)
    ]
    deploy_enabled = deploy.get("enabled") is True
    has_e2e = e2e_check.get("enabled") is True and bool(str(e2e_check.get("instructions") or "").strip())
    track_summary = {"id": track["id"], "label": track["label"]} if track else None
    plan = {
        "run_id": run_id,
        "track": track,
        "values_changed": values_changed,
        "worktree": worktree or run_state.get("worktree_path"),
        "deploy": {"enabled": deploy_enabled, "instructions": render_instructions(deploy.get("instructions"), values)},
        "e2e": {"enabled": e2e_check.get("enabled") is True,
                "instructions": render_instructions(e2e_check.get("instructions"), values)},
        "files": files,
    }
    plan_path = paths.make_private_factory_tmp_dir(run_id) / "testing" / "plan.json"
    plan_path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_json(plan_path, plan)
    return {
        "ok": True,
        "plan_path": str(plan_path),
        "deploy_enabled": deploy_enabled,
        "has_e2e_instructions": has_e2e,
        "files": files,
        "track": track_summary,
        "values_changed": values_changed,
    }


def _safe_dest(dest: str) -> bool:
    """A relative POSIX path inside the worktree that stays out of ``.git``."""
    if not dest or "\x00" in dest or dest.startswith("~") or os.path.isabs(dest):
        return False
    parts = PurePosixPath(dest).parts
    return ".." not in parts and ".git" not in parts


def _is_ignored(worktree: Path, dest: str) -> bool:
    try:
        proc = subprocess.run(
            ["git", "-C", str(worktree), "check-ignore", "-q", dest],
            capture_output=True, text=True, timeout=60,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return proc.returncode == 0


def _discard(target: Path, created_dirs: list[Path]) -> None:
    with contextlib.suppress(OSError):
        target.unlink()
    for folder in reversed(created_dirs):
        with contextlib.suppress(OSError):
            folder.rmdir()


def _no_link_on_the_way(worktree: Path, target: Path) -> bool:
    """No symlink at the destination or at any folder below the worktree, so the copy cannot land outside it."""
    current = worktree
    for part in target.relative_to(worktree).parts:
        current = current / part
        if current.is_symlink():
            return False
        if not current.exists():
            return True
    return True


def _owner_only(target: Path) -> None:
    """Create or narrow the destination to 0600 before the copy, so its content is never readable by others."""
    if target.exists():
        os.chmod(target, stat.S_IRUSR | stat.S_IWUSR)
    else:
        os.close(os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600))


def _place_one(worktree: Path, entry: dict[str, str], project_root: str | None, ours: list[str],
               claim: Any) -> tuple[str | None, str | None]:
    """Copy one listed file into the worktree; ``(problem, reason)``, or ``(None, None)`` once placed and ignored."""
    dest = entry["dest"]
    if not _safe_dest(dest):
        return "copy_failed", None
    source = resolve_source(entry["source"], project_root) if entry["source"] else None
    if source is None or not source.is_file():
        return "missing_source", None
    target = worktree / dest
    if not _no_link_on_the_way(worktree, target):
        return "copy_failed", None
    if target.exists() and dest not in ours:
        # Someone else's file (tracked, or a local ignored one): never overwrite or delete it.
        return ("copy_failed" if _is_ignored(worktree, dest) else "not_ignored"), DESTINATION_EXISTS
    created_dirs = [parent for parent in reversed(target.parents) if parent != worktree and not parent.exists()
                    and worktree in parent.parents]
    # Recorded before the copy, so a run killed mid-copy still owns and removes what it wrote.
    claim(dest)
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        _owner_only(target)
        shutil.copyfile(source, target)
        os.chmod(target, (stat.S_IMODE(source.stat().st_mode) & PLACED_MODE_MASK) | stat.S_IWUSR)
    except OSError:
        logger.warning("test_files: copying the file for %s failed", dest)
        _discard(target, created_dirs)
        return "copy_failed", None
    if not _is_ignored(worktree, dest):
        _discard(target, created_dirs)
        return "not_ignored", None
    return None, None


def _target_worktree(run_state: dict[str, Any], worktree: str | None) -> Path | None:
    chosen = worktree or run_state.get("worktree_path")
    return Path(chosen).expanduser() if chosen else None


def _set_placed(run_id: str, placed: list[str], cfab_dir: Path | str | None) -> None:
    def record(data: dict[str, Any]) -> None:
        _testing_section(data)["placed_files"] = placed

    state.update_run_state(run_id, mutate=record, cfab_dir=cfab_dir)


def placed_files(run_state: dict[str, Any] | None) -> list[str]:
    testing = (run_state or {}).get("testing")
    placed = testing.get("placed_files") if isinstance(testing, dict) else None
    return [dest for dest in placed if isinstance(dest, str)] if isinstance(placed, list) else []


def place_files(
    run_id: str,
    test_config_file: Path | str,
    *,
    worktree: str | None = None,
    cfab_dir: Path | str | None = None,
) -> dict[str, Any]:
    """Copy every listed file into the worktree, keep only those git ignores, and record their destinations."""
    run_state = state.read_run_state(run_id, cfab_dir=cfab_dir)
    if run_state is None:
        return _not_ok("run_state_missing")
    config = load_test_config(test_config_file)
    if config is None:
        return _not_ok("test_config_unreadable")
    target_tree = _target_worktree(run_state, worktree)
    if target_tree is None or not target_tree.is_dir():
        return _not_ok("worktree_missing")

    placed: list[str] = []
    problems: list[dict[str, str]] = []
    recorded = placed_files(run_state)
    claimed: list[str] = []

    def claim(dest: str) -> None:
        if dest not in recorded:
            recorded.append(dest)
            claimed.append(dest)
            _set_placed(run_id, list(recorded), cfab_dir)

    for entry in _listed_files(config):
        problem, reason = _place_one(target_tree, entry, run_state.get("project_root"), recorded, claim)
        if problem is None:
            placed.append(entry["dest"])
            continue
        problems.append({"dest": entry["dest"], "problem": problem, **({"reason": reason} if reason else {})})
        if entry["dest"] in claimed:
            recorded.remove(entry["dest"])
    _set_placed(run_id, recorded, cfab_dir)
    return {"ok": True, "placed": placed, "removed": [], "problems": problems}


def remove_placed(target_tree: Path, dests: list[str]) -> list[str]:
    """Delete these destinations from one worktree, never through a symlinked folder; returns those removed."""
    removed: list[str] = []
    for dest in dests:
        if not _safe_dest(dest):
            continue
        target = target_tree / dest
        if (target.is_file() or target.is_symlink()) and _no_link_on_the_way(target_tree, target.parent):
            try:
                target.unlink()
                removed.append(dest)
            except OSError:
                logger.warning("test_files: removing %s failed", dest)
    return removed


def remove_files(
    run_id: str,
    *,
    worktree: str | None = None,
    cfab_dir: Path | str | None = None,
) -> dict[str, Any]:
    """Delete exactly the recorded destinations from the worktree; one already gone is not a problem."""
    run_state = state.read_run_state(run_id, cfab_dir=cfab_dir)
    if run_state is None:
        return _not_ok("run_state_missing")
    target_tree = _target_worktree(run_state, worktree)
    removed = remove_placed(target_tree, placed_files(run_state)) if target_tree is not None else []
    _set_placed(run_id, [], cfab_dir)
    return {"ok": True, "placed": [], "removed": removed, "problems": []}


TESTING_STAGES = ("initial", "round-1", "round-2", "round-3", "final", "end")
TESTING_STEPS = (
    "lock", "files", "build", "deploy", "readiness", "reach", "cases", "fix", "remove_files", "finalize", "done",
)
TESTING_PHASE_STATUSES = ("pending", "running", "done")
PAUSE_STEPS = ("files", "build", "deploy", "readiness", "reach")
PAUSE_TEXT_FIELDS = ("reason", "error", "tried", "check")
PAUSE_ACTIONS = ("resume", "skip", "cancel")
IN_PHASE_TEST_STATUSES = ("not_run",)
SKIPPED_AT_PAUSE = "skipped at an environment pause"


def _testing_section(data: dict[str, Any]) -> dict[str, Any]:
    section = data.get("testing")
    if not isinstance(section, dict):
        section = {}
        data["testing"] = section
    return section


def pause_problem(record: Any) -> str | None:
    """Why a pause record cannot be stored, or None."""
    if not isinstance(record, dict):
        return "the pause record is not an object"
    if record.get("step") not in PAUSE_STEPS:
        return f"step must be one of {', '.join(PAUSE_STEPS)}"
    if record.get("stage") not in TESTING_STAGES:
        return f"stage must be one of {', '.join(TESTING_STAGES)}"
    for field in PAUSE_TEXT_FIELDS:
        if record.get(field) is not None and not isinstance(record.get(field), str):
            return f"{field} must be a string"
    return None


def set_pause(run_id: str, record: Any, *, cfab_dir: Path | str | None = None) -> dict[str, Any]:
    """Open the environment pause; status, phase and the held track stay as they are."""
    problem = pause_problem(record)
    if problem is not None:
        return _not_ok("invalid_pause", message=problem)
    if state.read_run_state(run_id, cfab_dir=cfab_dir) is None:
        return _not_ok("run_state_missing")
    pause = {"step": record["step"], "stage": record["stage"]}
    pause.update({field: record.get(field) for field in PAUSE_TEXT_FIELDS})
    pause["paused_at"] = state.now_iso()

    def store(data: dict[str, Any]) -> None:
        data["testing_pause"] = pause

    state.update_run_state(run_id, mutate=store, cfab_dir=cfab_dir)
    return {"ok": True, "testing_pause": pause}


def clear_pause(run_id: str, action: str, *, cfab_dir: Path | str | None = None) -> dict[str, Any]:
    """Close the open pause into ``testing.pauses``; a skip also records the not_run verdict."""
    if state.read_run_state(run_id, cfab_dir=cfab_dir) is None:
        return _not_ok("run_state_missing")

    result: dict[str, Any] = {"ok": True, "cleared": False, "action": action}

    def close(data: dict[str, Any]) -> None:
        pause = data.get("testing_pause")
        if not isinstance(pause, dict):
            return
        section = _testing_section(data)
        pauses = section.get("pauses")
        section["pauses"] = [*(pauses if isinstance(pauses, list) else []), {**pause, "cleared_at": state.now_iso(), "action": action}]
        data["testing_pause"] = None
        result["cleared"] = True
        if action == "skip":
            data["test_status"] = "not_run"
            data["test_status_reason"] = SKIPPED_AT_PAUSE
            result.update(test_status="not_run", test_status_reason=SKIPPED_AT_PAUSE)

    state.update_run_state(run_id, mutate=close, cfab_dir=cfab_dir)
    return result


def record_progress(
    run_id: str,
    stage: str,
    step: str,
    *,
    status: str | None = None,
    test_status: str | None = None,
    test_reason: str | None = None,
    cfab_dir: Path | str | None = None,
) -> dict[str, Any]:
    """Record the stage and step about to start so resume can continue there, and refresh the heartbeat."""
    if stage not in TESTING_STAGES or step not in TESTING_STEPS:
        return _not_ok("invalid_progress")
    if status is not None and status not in TESTING_PHASE_STATUSES:
        return _not_ok("invalid_status")
    if test_status is not None and test_status not in IN_PHASE_TEST_STATUSES:
        return _not_ok("invalid_test_status")
    if test_status is not None and not (test_reason or "").strip():
        return _not_ok("test_reason_required")
    if test_status is None and test_reason is not None:
        return _not_ok("test_status_required")
    if state.read_run_state(run_id, cfab_dir=cfab_dir) is None:
        return _not_ok("run_state_missing")

    result: dict[str, Any] = {"ok": True}

    def record(data: dict[str, Any]) -> None:
        now = state.now_iso()
        section = _testing_section(data)
        section["stage"] = stage
        section["step"] = step
        if status is not None:
            section["status"] = status
            if status == "running" and not section.get("started_at"):
                section["started_at"] = now
            if status == "done":
                section["ended_at"] = now
        data["last_heartbeat_at"] = now
        result["testing"] = {"stage": stage, "step": step, "status": section.get("status")}
        if test_status is not None:
            data["test_status"] = test_status
            data["test_status_reason"] = test_reason
            result.update(test_status=test_status, test_status_reason=test_reason)

    state.update_run_state(run_id, mutate=record, cfab_dir=cfab_dir)
    return result


RESULTS_SCHEMA_VERSION = 1
RESULTS = ("pass", "fail", "deferred", "human-only", "flaky", "obsolete", "not-run")
RAN_RESULTS = ("pass", "fail", "flaky")
REVIEW_RESULTS = ("pass", "fail", "deferred", "flaky")
FAILURE_CLASSES = ("product-bug", "test-problem", "disputed-expectation", "flaky", "cannot-run")
REPAIR_VERDICTS = ("confirmed", "rejected")
RESULT_STATUSES = ("pass", "fixed", "failing", "not_run")
ITEM_ACTIONS = {"expectation-dispute": ("fix", "amend", "defer"), "failing-case": ("fix", "waive", "defer")}
ITEM_RECOMMENDERS = {"expectation-dispute": "dispute-checker", "failing-case": "failing-case-checker"}
COUNT_KEYS = ("pass", "fixed", "fail", "flaky", "deferred", "human_only", "obsolete")
RESULTS_KEYS = (
    "schema_version", "run_id", "written_at", "track", "status", "status_reason", "lock", "test_paths",
    "passes", "rounds", "cases", "items", "counts",
)
_ITEM_ID = re.compile(r"^T-[1-9]\d*$")
_COMMIT_ID = re.compile(r"[0-9a-fA-F]{7,64}")
_SHA256 = re.compile(r"[0-9a-f]{64}")
_SPEC_EXTENSION = r"(?:\.[A-Za-z0-9_-]+)+"


def _problem(errors: list[dict[str, Any]], item_id: Any, field: str, message: str) -> None:
    errors.append({"id": item_id if isinstance(item_id, str) else None, "field": field, "message": message})


def _text(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def evidence_problem(raw: Any, factory_dir: Path) -> str | None:
    """Why one evidence path is unusable, or None; it must name an existing file under ``evidence/``."""
    if not isinstance(raw, str) or not raw:
        return "evidence paths must be relative path strings"
    pure = PurePosixPath(raw)
    if pure.is_absolute() or raw.startswith("~"):
        return f"{raw} is absolute; evidence is named relative to the run dir"
    if not pure.parts or pure.parts[0] != paths.EVIDENCE_DIRNAME or ".." in pure.parts:
        return f"{raw} is not under evidence/"
    target = factory_dir / raw
    if not target.resolve().is_relative_to((factory_dir / paths.EVIDENCE_DIRNAME).resolve()):
        return f"{raw} resolves outside evidence/"
    if not target.is_file():
        return f"{raw} does not exist"
    return None


def _validate_evidence(errors: list, case_id: Any, evidence: Any, result: Any, factory_dir: Path) -> None:
    if not isinstance(evidence, list):
        _problem(errors, case_id, "evidence", "must be a list of evidence paths")
        return
    for raw in evidence:
        problem = evidence_problem(raw, factory_dir)
        if problem:
            _problem(errors, case_id, "evidence", problem)
    if result in RAN_RESULTS and not any(
        isinstance(raw, str) and raw.lower().endswith(SCREENSHOT_SUFFIXES) for raw in evidence
    ):
        _problem(errors, case_id, "evidence", f"a case that ran ({result}) needs at least one screenshot")


def validate_outside_cases(errors: list, entries: Any, factory_dir: Path, *, recorded: bool = False) -> None:
    """Problems the tester saw outside every case: ``{title, description, case, evidence}``, plus ``stage`` once recorded."""
    if not isinstance(entries, list):
        _problem(errors, None, "outside_cases", "must be a list")
        return
    for index, entry in enumerate(entries):
        field = f"outside_cases[{index}]"
        if not isinstance(entry, dict):
            _problem(errors, None, field, "must be {title, description, case, evidence}")
            continue
        for name in ("title", "description"):
            if not _text(entry.get(name)):
                _problem(errors, None, f"{field}.{name}", "must be a non-empty string")
        if entry.get("case") is not None and findings.canonical_case_id(entry.get("case")) is None:
            _problem(errors, None, f"{field}.case", "must be null or the case you were running")
        if recorded and entry.get("stage") not in TESTING_STAGES:
            _problem(errors, None, f"{field}.stage", f"must be one of {', '.join(TESTING_STAGES)}")
        evidence = entry.get("evidence", [])
        if not isinstance(evidence, list):
            _problem(errors, None, f"{field}.evidence", "must be a list of evidence paths")
            continue
        for raw in evidence:
            problem = evidence_problem(raw, factory_dir)
            # Only case folders are indexed, and recording a run keeps only what the index lists.
            if problem is None and (len(PurePosixPath(raw).parts) < 3
                                    or findings.canonical_case_id(PurePosixPath(raw).parts[1]) is None):
                problem = f"{raw} is not in a case's evidence folder, so it would not be kept"
            if problem:
                _problem(errors, None, f"{field}.evidence", problem)


def _merge_outside_cases(recorded: list, reported: list, stage: str) -> list[dict[str, Any]]:
    """Each problem once by title: a later report updates it and keeps the stage it was first seen at."""
    merged = [dict(entry) for entry in recorded if isinstance(entry, dict)]
    by_title = {entry.get("title"): entry for entry in merged}
    for entry in reported:
        title = entry["title"].strip()
        case = findings.canonical_case_id(entry.get("case"))
        evidence = list(entry.get("evidence") or [])
        known = by_title.get(title)
        if known is None:
            known = by_title[title] = {"title": title, "description": "", "case": case, "evidence": [], "stage": stage}
            merged.append(known)
        known.update(description=entry["description"].strip(), case=case or known.get("case"),
                     evidence=_union(known.get("evidence") or [], evidence))
    return merged


def _validate_check(errors: list, case_id: Any, field: str, check: Any, shape: str) -> bool:
    """One checker's verdict on a repair or a spec; False when it is not an object."""
    if not isinstance(check, dict):
        _problem(errors, case_id, field, f"must be {shape}")
        return False
    if check.get("verdict") not in REPAIR_VERDICTS:
        _problem(errors, case_id, f"{field}.verdict",
                 f"{check.get('verdict')!r} is not one of {', '.join(REPAIR_VERDICTS)}")
    if not _text(check.get("by")):
        _problem(errors, case_id, f"{field}.by", "names the checker that judged it")
    if not isinstance(check.get("why"), str):
        _problem(errors, case_id, f"{field}.why", "must be a string")
    return True


def _validate_spec(errors: list, case_id: Any, spec: Any) -> None:
    """The record's shape only: whether its file is still the checked one matters to new input alone."""
    if spec is None:
        return
    if not isinstance(spec, dict):
        _problem(errors, case_id, "spec", "must be null, {path, look, check} or {path: null, reason}")
        return
    path = spec.get("path")
    if path is None:
        if not _text(spec.get("reason")):
            _problem(errors, case_id, "spec.reason", "a case without a spec says why")
        return
    own = rf"{passes.SPECS_DIRNAME}/{re.escape(str(case_id))}{_SPEC_EXTENSION}"
    if not isinstance(path, str) or not re.fullmatch(own, path):
        _problem(errors, case_id, "spec.path", f"must be {passes.SPECS_DIRNAME}/{case_id}.<extension>")
    look = spec.get("look")
    if not isinstance(look, list) or not all(_text(entry) for entry in look):
        _problem(errors, case_id, "spec.look", "must list the results a script cannot judge, [] when there is none")
    check = spec.get("check")
    if _validate_check(errors, case_id, "spec.check", check, "{verdict, by, why, sha256}") and not (
        isinstance(check.get("sha256"), str) and _SHA256.fullmatch(check["sha256"])
    ):
        _problem(errors, case_id, "spec.check.sha256", "must be the 64 lower-case hex digits of the file's sha256")


def _validate_repair(errors: list, case_id: Any, repair: Any) -> None:
    if repair is None:
        return
    if not isinstance(repair, dict):
        _problem(errors, case_id, "test_repair", "must be null or {note, commits, check}")
        return
    if not isinstance(repair.get("note"), str):
        _problem(errors, case_id, "test_repair.note", "must be a string")
    commits = repair.get("commits")
    if not isinstance(commits, list) or not all(isinstance(sha, str) for sha in commits):
        _problem(errors, case_id, "test_repair.commits", "must be a list of commit shas")
    _validate_check(errors, case_id, "test_repair.check", repair.get("check"), "{verdict, by, why}")


def validate_case(errors: list, case: Any, factory_dir: Path, *, results: tuple[str, ...] = RESULTS) -> None:
    """The one rule for a case result, whether the tester reports it or the results file holds it."""
    if not isinstance(case, dict):
        _problem(errors, None, "cases", "every case must be an object")
        return
    case_id = case.get("id")
    if not isinstance(case_id, str) or findings.canonical_case_id(case_id) != case_id:
        _problem(errors, case_id, "id", f"{case_id!r} is not a case id of the form M-n")
    result = case.get("result")
    if result not in results:
        _problem(errors, case_id, "result", f"{result!r} is not one of {', '.join(results)}")
    failure_class = case.get("failure_class")
    if failure_class is not None and failure_class not in FAILURE_CLASSES:
        _problem(errors, case_id, "failure_class",
                 f"{failure_class!r} is not one of {', '.join(FAILURE_CLASSES)}; an environment problem pauses the run")
    if case.get("observed") is not None and not isinstance(case.get("observed"), str):
        _problem(errors, case_id, "observed", "must be a string")
    _validate_evidence(errors, case_id, case.get("evidence", []), result, factory_dir)
    deferred = case.get("deferred")
    if result == "deferred" or deferred is not None:
        if not isinstance(deferred, dict) or not _text(deferred.get("reason")) or not _text(deferred.get("human_action")):
            _problem(errors, case_id, "deferred", "a deferred case needs {reason, human_action}")
    _validate_repair(errors, case_id, case.get("test_repair"))
    if case.get("method") not in (None, *passes.METHODS):
        _problem(errors, case_id, "method",
                 f"{case.get('method')!r} is not null or one of {', '.join(passes.METHODS)}")
    _validate_spec(errors, case_id, case.get("spec"))


def validate_item(errors: list, item: Any, *, with_id: bool = True) -> None:
    """A human-routed test item: its kind, case and a recommendation from the one role allowed to make it."""
    if not isinstance(item, dict):
        _problem(errors, None, "items", "every item must be an object")
        return
    label = item.get("id") if with_id else item.get("case")
    if with_id and (not isinstance(item.get("id"), str) or not _ITEM_ID.match(item["id"])):
        _problem(errors, label, "id", f"{item.get('id')!r} is not an item id of the form T-n")
    kind = item.get("kind")
    if kind not in ITEM_ACTIONS:
        _problem(errors, label, "kind", f"{kind!r} is not one of {', '.join(ITEM_ACTIONS)}")
    case_id = item.get("case")
    if not isinstance(case_id, str) or findings.canonical_case_id(case_id) != case_id:
        _problem(errors, label, "case", f"{case_id!r} is not a case id of the form M-n")
    for field in ("title", "description"):
        if not isinstance(item.get(field, ""), str):
            _problem(errors, label, field, "must be a string")
    if kind in ITEM_ACTIONS:
        errors.extend(findings.recommendation_problems(
            item.get("recommendation"), ITEM_ACTIONS[kind], ITEM_RECOMMENDERS[kind], kind,
            item_id=label if isinstance(label, str) else None,
        ))
    if with_id and item.get("outcome") is not None and not isinstance(item.get("outcome"), str):
        _problem(errors, label, "outcome", "must be null or a string")


def _list_of(errors: list, document: dict[str, Any], field: str) -> list:
    value = document.get(field)
    if not isinstance(value, list):
        _problem(errors, None, field, "must be a list")
        return []
    return value


def _validate_case_record(errors: list, case: dict[str, Any]) -> None:
    case_id = case.get("id")
    requirements = case.get("requirements", [])
    if not isinstance(requirements, list) or not all(isinstance(number, str) for number in requirements):
        _problem(errors, case_id, "requirements", "must be a list of requirement numbers")
    if case.get("human_only") is not None and not isinstance(case.get("human_only"), str):
        _problem(errors, case_id, "human_only", "must be null or the reason")
    if not isinstance(case.get("obsolete", False), bool):
        _problem(errors, case_id, "obsolete", "must be a boolean")
    if case.get("fixed_in_round") not in (None, *findings.TESTING_ROUNDS):
        _problem(errors, case_id, "fixed_in_round", "must be null or a round 1-3")
    if case.get("item") is not None and not (isinstance(case["item"], str) and _ITEM_ID.match(case["item"])):
        _problem(errors, case_id, "item", "must be null or a T-n id")
    if not isinstance(case.get("history", []), list):
        _problem(errors, case_id, "history", "must be a list")


def _validate_lock(errors: list, lock: Any) -> None:
    if not isinstance(lock, dict) or lock.get("intact") not in (True, False, None) or not isinstance(
        lock.get("violations"), list
    ):
        _problem(errors, None, "lock", "must be {sha256, intact, violations}")


def _validate_cases(errors: list, cases: list, factory_dir: Path, results: tuple[str, ...], *, record: bool) -> None:
    seen: set[str] = set()
    for case in cases:
        validate_case(errors, case, factory_dir, results=results)
        if not isinstance(case, dict):
            continue
        if record:
            _validate_case_record(errors, case)
        case_id = case.get("id")
        if isinstance(case_id, str) and case_id in seen:
            _problem(errors, case_id, "id", f"{case_id} appears twice")
        seen.add(case_id if isinstance(case_id, str) else "")


def _validate_results_document(errors: list, document: dict[str, Any], factory_dir: Path) -> None:
    for key in RESULTS_KEYS:
        if key not in document:
            _problem(errors, None, key, "is missing")
    if document.get("status") is not None and document.get("status") not in RESULT_STATUSES:
        _problem(errors, None, "status", f"must be null or one of {', '.join(RESULT_STATUSES)}")
    if document.get("status_reason") is not None and not isinstance(document.get("status_reason"), str):
        _problem(errors, None, "status_reason", "must be null or a string")
    if document.get("track") is not None and not isinstance(document.get("track"), dict):
        _problem(errors, None, "track", "must be null or {id, label, values}")
    if "lock" in document:
        _validate_lock(errors, document["lock"])
    if "test_paths" in document and not (
        isinstance(document["test_paths"], list) and all(isinstance(path, str) for path in document["test_paths"])
    ):
        _problem(errors, None, "test_paths", "must be a list of paths")
    for entry in _list_of(errors, document, "passes") if "passes" in document else []:
        if not isinstance(entry, dict) or not isinstance(entry.get("pass"), int) or entry.get("stage") not in TESTING_STAGES:
            _problem(errors, None, "passes", "every pass must be {pass, stage, kind, cases, head, deployed, ...}")
    for entry in _list_of(errors, document, "rounds") if "rounds" in document else []:
        if not isinstance(entry, dict) or entry.get("round") not in findings.TESTING_ROUNDS:
            _problem(errors, None, "rounds", "every round must be {round: 1-3, ...}")
    _validate_cases(errors, _list_of(errors, document, "cases"), factory_dir, RESULTS, record=True)
    seen: set[str] = set()
    for item in _list_of(errors, document, "items"):
        validate_item(errors, item)
        item_id = item.get("id") if isinstance(item, dict) else None
        if isinstance(item_id, str) and item_id in seen:
            _problem(errors, item_id, "id", f"{item_id} appears twice")
        seen.add(item_id if isinstance(item_id, str) else "")
    counts = document.get("counts")
    if "counts" in document and not (
        isinstance(counts, dict) and all(isinstance(counts.get(key), int) for key in COUNT_KEYS)
    ):
        _problem(errors, None, "counts", f"must hold an integer for each of {', '.join(COUNT_KEYS)}")
    if "outside_cases" in document:
        validate_outside_cases(errors, document["outside_cases"], factory_dir, recorded=True)


def _validate_reruns_document(errors: list, document: dict[str, Any], factory_dir: Path) -> None:
    for rerun in _list_of(errors, document, "reruns"):
        if not isinstance(rerun, dict) or not isinstance(rerun.get("rerun"), int):
            _problem(errors, None, "reruns", "every rerun must be {rerun, at, track, head, cases}")
            continue
        if rerun.get("track") is not None and not isinstance(rerun.get("track"), dict):
            _problem(errors, None, "reruns.track", "must be null or {id, label}")
        _validate_cases(errors, _list_of(errors, rerun, "cases"), factory_dir, REVIEW_RESULTS, record=False)


def validate_results(document: Any, factory_dir: Path | str) -> list[dict[str, Any]]:
    """Every problem in an ``e2e-results.json`` or ``review-reruns.json`` document; empty means valid. Never raises."""
    errors: list[dict[str, Any]] = []
    if not isinstance(document, dict):
        _problem(errors, None, "", "a results document must be a JSON object")
        return errors
    if document.get("schema_version") != RESULTS_SCHEMA_VERSION:
        _problem(errors, None, "schema_version", f"must be {RESULTS_SCHEMA_VERSION}")
    if not _text(document.get("run_id")):
        _problem(errors, None, "run_id", "must name the run")
    if "reruns" in document:
        _validate_reruns_document(errors, document, Path(factory_dir))
    else:
        _validate_results_document(errors, document, Path(factory_dir))
    return errors


def validate_results_file(path: Path | str) -> dict[str, Any]:
    """``{ok, errors}`` for a results file; its evidence resolves against the folder holding it."""
    target = Path(path)
    try:
        document = json.loads(target.read_text(encoding="utf-8"))
    except OSError as exc:
        return {"ok": False, "errors": [{"id": None, "field": "", "message": f"cannot read {target}: {exc}"}]}
    except ValueError as exc:
        return {"ok": False, "errors": [{"id": None, "field": "", "message": f"{target} is not valid JSON: {exc}"}]}
    errors = validate_results(document, target.parent)
    return {"ok": not errors, "errors": errors}



EVIDENCE_INDEX_FILENAME = "index.json"
TESTER_PREFIX = "test(e2e):"
FIXER_PREFIX = "fix(e2e):"
UNJUSTIFIED_CLOSE = "unjustified_close"
UNKNOWN_CASE = "unknown_case"
INCOMPLETE_PASS = "incomplete_pass"
FLAG_MISMATCH = "flag_mismatch"
NEVER_REPORTED_NOTE = "never reported by the tester"
UNREPORTED_REASON = "locked cases not run"
LOCK_VIOLATION_NOTE = "lock violation: the case changed after e2e.md was locked, so it cannot close"
_STAGE_INDEX = {"initial": 0, "round-1": 1, "round-2": 2, "round-3": 3, "final": 4, "end": 5}


def _refusal(errors: list[dict[str, Any]], **fields: Any) -> dict[str, Any]:
    return {"ok": False, **fields, "errors": errors}


def _normalised_input(payload: dict[str, Any]) -> dict[str, Any]:
    """The tester's input with every case id in its canonical ``M-n`` form."""
    normalised = dict(payload)
    for key, field in (("cases", "id"), ("items", "case")):
        entries = payload.get(key)
        if isinstance(entries, list):
            normalised[key] = [
                {**entry, field: findings.canonical_case_id(entry.get(field)) or entry.get(field)}
                if isinstance(entry, dict) else entry
                for entry in entries
            ]
    parallel = payload.get("parallel")
    if isinstance(parallel, dict) and isinstance(parallel.get("not_repeated"), list):
        normalised["parallel"] = {**parallel, "not_repeated": [
            findings.canonical_case_id(value) or value for value in parallel["not_repeated"]]}
    return normalised


def _validate_parallel(errors: list, parallel: Any, cases: list) -> None:
    if parallel is None:
        return
    if not isinstance(parallel, dict):
        _problem(errors, None, "parallel", "must be {max, not_repeated}")
        return
    most = parallel.get("max")
    if isinstance(most, bool) or not isinstance(most, int) or most not in PARALLEL_CASES_ALLOWED:
        _problem(errors, None, "parallel.max", f"{most!r} is not an integer from 1 to 4")
    reported = [case.get("id") for case in cases if isinstance(case, dict)]
    listed = parallel.get("not_repeated")
    if not isinstance(listed, list):
        _problem(errors, None, "parallel.not_repeated", "must be a list of case ids, [] when there is none")
        return
    for case_id in listed:
        if case_id not in reported:
            _problem(errors, None, "parallel.not_repeated", f"{case_id!r} is not a case in this input")


def _validate_input(payload: Any, factory_dir: Path, *, review: bool) -> list[dict[str, Any]]:
    errors: list[dict[str, Any]] = []
    if not isinstance(payload, dict):
        _problem(errors, None, "input", "the tester's input must be a JSON object")
        return errors
    cases = payload.get("cases")
    if not isinstance(cases, list):
        _problem(errors, None, "cases", "must be a list of case results")
        cases = []
    _validate_cases(errors, cases, factory_dir, REVIEW_RESULTS if review else RESULTS, record=False)
    _validate_parallel(errors, payload.get("parallel"), cases)
    items = payload.get("items", [])
    if review and items:
        _problem(errors, None, "items", "a review rerun carries no items")
    for item in items if isinstance(items, list) else []:
        validate_item(errors, item, with_id=False)
    if not isinstance(items, list):
        _problem(errors, None, "items", "must be a list")
    outside = payload.get("outside_cases", [])
    if review and outside:
        _problem(errors, None, "outside_cases", "a review rerun carries no outside_cases; describe them in your answer")
    elif not review:
        validate_outside_cases(errors, outside, factory_dir)
    test_paths = payload.get("test_paths", [])
    if not isinstance(test_paths, list) or not all(_text(path) for path in test_paths):
        _problem(errors, None, "test_paths", "must be a list of paths")
    for field in ("head", "started_at", "ended_at"):
        if payload.get(field) is not None and not isinstance(payload.get(field), str):
            _problem(errors, None, field, "must be a string")
    if payload.get("deployed") is not None and not isinstance(payload.get("deployed"), bool):
        _problem(errors, None, "deployed", "must be a boolean")
    if payload.get("kind") is not None and payload.get("kind") not in ("full", "targeted"):
        _problem(errors, None, "kind", "must be full or targeted")
    if review and payload.get("track") is not None and not isinstance(payload.get("track"), dict):
        _problem(errors, None, "track", "must be null or {id, label}")
    return errors


def _git_lines(worktree: Path, *args: str) -> list[str] | None:
    try:
        proc = subprocess.run(["git", "-C", str(worktree), *args], capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=120)
    except (OSError, subprocess.SubprocessError):
        return None
    return proc.stdout.splitlines() if proc.returncode == 0 else None


def scoped_commits(run_state: dict[str, Any], prefix: str) -> list[dict[str, Any]]:
    """The run's commits since the merge base whose subject starts with ``prefix``, with the files each changed."""
    worktree = run_state.get("worktree_path")
    base = run_state.get("base_branch")
    if not worktree or not base or not Path(worktree).is_dir():
        return []
    merge_base = _git_lines(Path(worktree), "merge-base", str(base), "HEAD")
    if not merge_base:
        return []
    log = _git_lines(Path(worktree), "log", "--format=%H%x1f%s", f"{merge_base[0]}..HEAD") or []
    commits = []
    for line in reversed(log):
        sha, _, subject = line.partition("\x1f")
        if subject.startswith(prefix):
            files = _git_lines(Path(worktree), "diff-tree", "--no-commit-id", "--name-only", "-r", sha) or []
            commits.append({"commit": sha, "subject": subject, "files": files})
    return commits


def _inside(path: str, test_paths: list[str]) -> bool:
    return any(path == root.rstrip("/") or path.startswith(root.rstrip("/") + "/") for root in test_paths)


def scope_violations(commits: list[dict[str, Any]], test_paths: list[str], role: str) -> list[dict[str, Any]]:
    """Tester commits may only touch the declared test paths; fixer commits may never touch them."""
    violations = []
    for entry in commits:
        offending = [path for path in entry["files"] if _inside(path, test_paths) == (role == "fixer")]
        if offending:
            violations.append({"commit": entry["commit"], "subject": entry["subject"], "role": role,
                               "paths": offending})
    return violations


def _empty_counts() -> dict[str, int]:
    return {key: 0 for key in COUNT_KEYS}


def _counts(cases: list[dict[str, Any]]) -> dict[str, int]:
    counts = _empty_counts()
    for case in cases:
        result = case.get("result")
        if result == "pass":
            counts["fixed" if case.get("fixed_in_round") else "pass"] += 1
        elif result == "human-only":
            counts["human_only"] += 1
        elif result in counts:
            counts[result] += 1
    return counts


def _new_results(run_id: str, run_state: dict[str, Any]) -> dict[str, Any]:
    track = run_state.get("test_track") if isinstance(run_state.get("test_track"), dict) else None
    return {
        "schema_version": RESULTS_SCHEMA_VERSION,
        "run_id": run_id,
        "written_at": state.now_iso(),
        "track": track,
        "status": None,
        "status_reason": None,
        "lock": {"sha256": None, "intact": None, "violations": []},
        "test_paths": [],
        "passes": [],
        "rounds": [],
        "cases": [],
        "items": [],
        "counts": _empty_counts(),
        "commit_violations": [],
        "outside_cases": [],
    }


def _lock_view(run_id: str, run_state: dict[str, Any], cfab_dir: Path | str | None) -> tuple[dict, dict, set[str]]:
    """The recorded lock, today's parsed cases by id, and the ids that violate the lock."""
    record = e2e.recorded_lock(run_state) or {}
    try:
        text = paths.get_e2e_path(run_id, cfab_dir).read_text(encoding="utf-8", errors="replace")
    except OSError:
        text = ""
    parsed = {case["id"]: case for case in e2e.parse_cases(text)}
    if not record:
        return record, parsed, set()
    status = e2e.compare(record, list(parsed.values()))
    violating = {case_id for change in ("changed", "added", "removed") for case_id in status[change]}
    return record, parsed, violating


def _lock_record(prior: dict[str, Any], record: dict[str, Any], parsed: dict, violating: set[str]) -> dict[str, Any]:
    if not record:
        return {"sha256": None, "intact": None, "violations": list((prior.get("lock") or {}).get("violations") or [])}
    status = e2e.compare(record, list(parsed.values()))
    violations = list((prior.get("lock") or {}).get("violations") or [])
    for change in ("changed", "added", "removed"):
        for case_id in status[change]:
            entry = {"case": case_id, "change": change}
            if entry not in violations:
                violations.append(entry)
    return {"sha256": record.get("sha256"), "intact": not violating, "violations": violations}


def _last_pass(document: dict[str, Any], case_id: str) -> dict[str, Any] | None:
    for entry in reversed(document.get("passes") or []):
        if case_id in (entry.get("cases") or []):
            return entry
    return None


def _fix_round_after(document: dict[str, Any], failed_stage: str | None, stage: str) -> int | None:
    """The latest fix round with a commit that ran after a failure seen at ``failed_stage`` and before ``stage``."""
    after = _STAGE_INDEX.get(failed_stage or "initial", 0)
    limit = _STAGE_INDEX[stage] if stage.startswith("round-") else len(findings.TESTING_ROUNDS)
    rounds = [
        entry.get("round") for entry in document.get("rounds") or []
        if entry.get("fix_commits") and isinstance(entry.get("round"), int) and after < entry["round"] <= limit
    ]
    return max(rounds) if rounds else None


def _repair_confirmed(entry: dict[str, Any]) -> bool:
    repair = entry.get("test_repair")
    return isinstance(repair, dict) and (repair.get("check") or {}).get("verdict") == "confirmed"


def _new_case(case_id: str, entry: dict[str, Any], record: dict[str, Any], parsed: dict) -> dict[str, Any]:
    locked = (record.get("cases") or {}).get(case_id) or {}
    source = parsed.get(case_id) or {}
    return {
        "id": case_id,
        "title": source.get("title") or entry.get("title") or "",
        "requirements": list(locked.get("requirements") or source.get("requirements") or []),
        "priority": locked.get("priority") or source.get("priority"),
        "human_only": locked.get("human_only") if locked else source.get("human_only"),
        "obsolete": bool(locked.get("obsolete") if locked else source.get("obsolete")),
        "result": None,
        "failure_class": None,
        "fixed_in_round": None,
        "observed": None,
        "evidence": [],
        "deferred": None,
        "test_repair": None,
        "method": None,
        "spec": None,
        "item": None,
        "history": [],
    }


def _check_reported_ids(errors: list, payload: dict[str, Any], record: dict[str, Any], parsed: dict) -> None:
    """Every reported case must be one e2e.md holds, and an obsolete or human-only result must match the lock."""
    locked = record.get("cases") or {}
    known = set(locked) | set(parsed)
    reported = [entry["id"] for entry in payload["cases"]] + [entry.get("case") for entry in payload.get("items") or []]
    for case_id in dict.fromkeys(reported):
        if known and case_id not in known:
            _problem(errors, case_id, "id", f"{UNKNOWN_CASE}: {case_id} is in neither the locked nor today's e2e.md")
    for entry in payload["cases"]:
        flags = locked.get(entry["id"])
        if flags is None:
            continue
        if entry["result"] == "obsolete" and not flags.get("obsolete"):
            _problem(errors, entry["id"], "result", f"{FLAG_MISMATCH}: {entry['id']} is not obsolete in the lock")
        if entry["result"] == "human-only" and flags.get("human_only") is None:
            _problem(errors, entry["id"], "result", f"{FLAG_MISMATCH}: {entry['id']} is not human-only in the lock")


def _covers(record: dict[str, Any], reported: list[str]) -> bool:
    return all(case_id in reported for case_id, flags in (record.get("cases") or {}).items() if not flags.get("obsolete"))


def _check_full_pass(errors: list, payload: dict[str, Any], stage: str, record: dict[str, Any]) -> None:
    """A full pass at initial or final reports every locked case that is not obsolete."""
    if stage not in ("initial", "final") or payload.get("kind") != "full":
        return
    reported = {entry["id"] for entry in payload["cases"]}
    for case_id, flags in (record.get("cases") or {}).items():
        if not flags.get("obsolete") and case_id not in reported:
            _problem(errors, case_id, "cases",
                     f"{INCOMPLETE_PASS}: {case_id} is locked and this full pass has no result for it; report "
                     "every case that is not obsolete, as human-only, deferred or not-run when it cannot pass or fail")


def _closing(errors: list, document: dict[str, Any], by_id: dict[str, dict], entry: dict[str, Any], stage: str,
             violating: set[str]) -> dict[str, Any]:
    """Apply the lock and the closing rule to one reported result: the result, observation and fix round to store."""
    case_id = entry["id"]
    existing = by_id.get(case_id)
    result = entry["result"]
    observed = entry.get("observed")
    if case_id in violating and result == "pass":
        result = "fail"
        observed = f"{observed} ({LOCK_VIOLATION_NOTE})" if observed else LOCK_VIOLATION_NOTE
    fixed_in_round = existing.get("fixed_in_round") if existing and result == "pass" else None
    if result != "fail" and existing and existing.get("result") == "fail":
        failed_at = _last_pass(document, case_id)
        fix_round = _fix_round_after(document, (failed_at or {}).get("stage"), stage)
        if fix_round is None and not _repair_confirmed(entry):
            _problem(errors, case_id, "result",
                     f"{UNJUSTIFIED_CLOSE}: {case_id} failed before and neither a fix round's commit nor a "
                     f"confirmed test repair has landed since, so it cannot become {result}")
        fixed_in_round = fix_round if result == "pass" else None
    return {"result": result, "observed": observed, "fixed_in_round": fixed_in_round}


def _stored_method(entry: dict[str, Any], result: str) -> str | None:
    if result not in RAN_RESULTS:
        return None
    return passes.REPLAY if entry.get("method") == passes.REPLAY else passes.MANUAL


def _merge_case(document: dict[str, Any], by_id: dict[str, dict], entry: dict[str, Any], closed: dict[str, Any],
                record: dict, parsed: dict) -> tuple[dict[str, Any], dict[str, Any] | None]:
    """Store one reported result as ``_closing`` settled it; returns the stored case and its result before this write."""
    case_id = entry["id"]
    existing = by_id.get(case_id)
    before = dict(existing) if existing else None
    case = existing if existing else _new_case(case_id, entry, record, parsed)
    if existing:
        previous = _last_pass(document, case_id)
        case["history"] = [*(case.get("history") or []), {
            "pass": (previous or {}).get("pass"), "result": existing.get("result"),
            "failure_class": existing.get("failure_class"), "observed": existing.get("observed"),
            "evidence": list(existing.get("evidence") or []), "method": existing.get("method"),
        }]
    else:
        document["cases"].append(case)
        by_id[case_id] = case
    case.update(result=closed["result"], failure_class=entry.get("failure_class"),
                fixed_in_round=closed["fixed_in_round"], observed=closed["observed"],
                evidence=list(entry.get("evidence") or []), deferred=entry.get("deferred"),
                test_repair=entry.get("test_repair"), method=_stored_method(entry, closed["result"]))
    if entry.get("spec") is not None:
        case["spec"] = entry["spec"]
    return case, before


def _merge_items(document: dict[str, Any], items: list[dict[str, Any]]) -> dict[str, str]:
    """New items get the next ``T-n`` in write order, and one reported again keeps its id; returns case to item id."""
    linked: dict[str, str] = {}
    stored = document["items"]
    next_number = max((int(item["id"][2:]) for item in stored if _ITEM_ID.match(str(item.get("id")))), default=0)
    for entry in items:
        match = next((item for item in stored if item.get("kind") == entry["kind"] and item.get("case") == entry["case"]),
                     None)
        if match is None:
            next_number += 1
            match = {"id": f"T-{next_number}", "kind": entry["kind"], "case": entry["case"], "outcome": None}
            stored.append(match)
        match.update(title=entry.get("title", ""), description=entry.get("description", ""),
                     recommendation=entry.get("recommendation"))
        ordered = {key: match[key] for key in ("id", "kind", "case", "title", "description", "recommendation", "outcome")}
        match.clear()
        match.update(ordered)
        linked[entry["case"]] = match["id"]
    return linked


def _upsert_round(document: dict[str, Any], round_number: int, **fields: Any) -> dict[str, Any]:
    rounds = document.setdefault("rounds", [])
    record = next((entry for entry in rounds if entry.get("round") == round_number), None)
    if record is None:
        record = {"round": round_number, "fix_commits": [], "targeted": [], "progress": None, "case_findings": {},
                  "commit_violations": []}
        rounds.append(record)
        rounds.sort(key=lambda entry: entry.get("round") or 0)
    record.update(fields)
    return record


def _union(first: list, second: list) -> list:
    return list(dict.fromkeys([*first, *second]))


def _failing(cases: list[dict[str, Any]], failure_class: str | None = None) -> list[str]:
    ids = [case["id"] for case in cases if case.get("result") == "fail"
           and (failure_class is None or case.get("failure_class") == failure_class)]
    return sorted(ids, key=_case_number)


def _phase_document(errors: list, prior: dict[str, Any] | None, payload: dict[str, Any], stage: str, run_id: str,
                    run_state: dict[str, Any], cfab_dir: Path | str | None) -> tuple[dict[str, Any], dict[str, Any]]:
    errors.extend(passes.new_input_problems(payload["cases"], prior, None, paths.get_run_dir(run_id, cfab_dir),
                                            f"p{passes.pass_number(prior)}"))
    document = json.loads(json.dumps(prior)) if prior else _new_results(run_id, run_state)
    record, parsed, violating = _lock_view(run_id, run_state, cfab_dir)
    _check_reported_ids(errors, payload, record, parsed)
    _check_full_pass(errors, payload, stage, record)
    by_id = {case["id"]: case for case in document["cases"]}
    round_number = _STAGE_INDEX[stage] if stage.startswith("round-") else None
    progress = False
    reported = []
    closed = {entry["id"]: _closing(errors, document, by_id, entry, stage, violating) for entry in payload["cases"]}
    linked = _merge_items(document, payload.get("items") or [])
    for entry in payload["cases"]:
        case, before = _merge_case(document, by_id, entry, closed[entry["id"]], record, parsed)
        reported.append(case["id"])
        if before and before.get("result") == "fail" and before.get("failure_class") == "product-bug" \
                and case["result"] == "pass":
            progress = True
    for case_id, item_id in linked.items():
        if case_id in by_id:
            by_id[case_id]["item"] = item_id
    if reported:
        now = state.now_iso()
        parallel = payload.get("parallel") or {}
        methods = [by_id[case_id]["method"] for case_id in reported]
        document["passes"].append({
            "pass": passes.pass_number(document),
            "stage": stage,
            "kind": payload.get("kind") or ("full" if not round_number and _covers(record, reported) else "targeted"),
            "cases": reported,
            "head": payload.get("head"),
            "deployed": payload.get("deployed"),
            "started_at": payload.get("started_at") or now,
            "ended_at": payload.get("ended_at") or now,
            "replayed": methods.count(passes.REPLAY),
            "driven": methods.count(passes.MANUAL),
            "max_parallel": parallel.get("max", 1),
            "not_repeated": list(dict.fromkeys(parallel.get("not_repeated") or [])),
        })
    if round_number:
        existing: dict[str, Any] = next(
            (entry for entry in document["rounds"] if entry.get("round") == round_number), {})
        _upsert_round(document, round_number, targeted=reported, progress=bool(existing.get("progress")) or progress)
    document["test_paths"] = _union(document.get("test_paths") or [], payload.get("test_paths") or [])
    document["lock"] = _lock_record(document, record, parsed, violating)
    tester = scope_violations(scoped_commits(run_state, TESTER_PREFIX), document["test_paths"], "tester")
    known = {entry.get("commit") for entry in document.get("commit_violations") or []}
    document["commit_violations"] = [*(document.get("commit_violations") or []),
                                     *(entry for entry in tester if entry["commit"] not in known)]
    document["outside_cases"] = _merge_outside_cases(document.get("outside_cases") or [],
                                                     payload.get("outside_cases") or [], stage)
    document["counts"] = _counts(document["cases"])
    document["written_at"] = state.now_iso()
    fields = {
        "stage": stage,
        "pass": len(document["passes"]) if reported else None,
        "product_bugs": _failing(document["cases"], "product-bug"),
        "failing": _failing(document["cases"]),
        "progress": progress if round_number else None,
        "counts": document["counts"],
        "items": [{"id": item["id"], "kind": item["kind"], "case": item["case"]} for item in document["items"]],
        "outside_cases": [entry["title"] for entry in document["outside_cases"]],
        "commit_violations": tester,
    }
    return document, fields


def _last_results(results: dict[str, Any] | None, reruns: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Each case's latest result and the head it was seen at: the factory's final one, then each rerun in order."""
    latest: dict[str, dict[str, Any]] = {}
    results = results or {}
    for case in results.get("cases") or []:
        seen = _last_pass(results, case.get("id")) or {}
        latest[case.get("id")] = {"result": case.get("result"), "head": seen.get("head")}
    for rerun in reruns.get("reruns") or []:
        for case in rerun.get("cases") or []:
            latest[case.get("id")] = {"result": case.get("result"), "head": rerun.get("head")}
    return latest


def _dev_commit_since(run_state: dict[str, Any], failed_head: Any, head: Any) -> bool:
    """Whether the dev branch gained a commit other than the tester's after the head a case failed at.

    The rerun tester's own commits sit on a detached review worktree, so only the dev branch counts. Without a
    repository to ask, the recorded heads are compared as written.
    """
    if not isinstance(failed_head, str) or not failed_head:
        return False
    repo, dev = run_state.get("project_root"), run_state.get("dev_branch")
    if not repo or not dev or not Path(repo).is_dir():
        return bool(head) and head != failed_head
    if not _COMMIT_ID.fullmatch(failed_head):
        return False
    base = _git_lines(Path(repo), "merge-base", failed_head, str(dev))
    if not base:
        return False
    subjects = _git_lines(Path(repo), "log", "--format=%s", f"{base[0]}..{dev}") or []
    return any(not subject.startswith(TESTER_PREFIX) for subject in subjects)


def _review_document(errors: list, results: dict[str, Any] | None, reruns: dict[str, Any] | None,
                     payload: dict[str, Any], run_id: str, run_state: dict[str, Any],
                     cfab_dir: Path | str | None) -> tuple[dict[str, Any], dict[str, Any]]:
    errors.extend(passes.new_input_problems(payload["cases"], results, reruns, paths.get_run_dir(run_id, cfab_dir),
                                            f"r{passes.rerun_number(reruns)}"))
    document: dict[str, Any] = json.loads(json.dumps(reruns)) if reruns else {
        "schema_version": RESULTS_SCHEMA_VERSION, "run_id": run_id, "reruns": [],
    }
    record, parsed, violating = _lock_view(run_id, run_state, cfab_dir)
    _check_reported_ids(errors, payload, record, parsed)
    latest = _last_results(results, document)
    head = payload.get("head")
    cases = []
    for entry in payload["cases"]:
        case_id = entry["id"]
        result = entry["result"]
        observed = entry.get("observed")
        if case_id in violating and result == "pass":
            result = "fail"
            observed = f"{observed} ({LOCK_VIOLATION_NOTE})" if observed else LOCK_VIOLATION_NOTE
        previous = latest.get(case_id) or {}
        if result != "fail" and previous.get("result") == "fail" \
                and not _dev_commit_since(run_state, previous.get("head"), head) and not _repair_confirmed(entry):
            _problem(errors, case_id, "result",
                     f"{UNJUSTIFIED_CLOSE}: {case_id} failed at head {previous.get('head')} and no dev-branch commit "
                     f"since then nor a confirmed test repair lets it become {result}")
        case = {"id": case_id, "result": result, "failure_class": entry.get("failure_class"), "observed": observed,
                "evidence": list(entry.get("evidence") or []), "method": _stored_method(entry, result)}
        for field in ("test_repair", "spec"):
            if entry.get(field) is not None:
                case[field] = entry[field]
        cases.append(case)
    track = payload.get("track") if isinstance(payload.get("track"), dict) else None
    rerun_number = passes.rerun_number(document)
    document["reruns"].append({
        "rerun": rerun_number,
        "at": state.now_iso(),
        "track": {"id": track.get("id"), "label": track.get("label")} if track else None,
        "head": head,
        "cases": cases,
    })
    counts = {result: sum(1 for case in cases if case["result"] == result) for result in REVIEW_RESULTS}
    fields = {
        "rerun": rerun_number,
        "product_bugs": _failing(cases, "product-bug"),
        "failing": _failing(cases),
        "progress": None,
        "counts": counts,
        "items": [],
    }
    return document, fields


def _evidence_kind(suffix: str, caption: str) -> str:
    if suffix in (".png", ".jpg", ".jpeg"):
        return "screenshot"
    return "log" if "log" in caption.lower() else "observation"


def build_evidence_index(run_id: str, factory_dir: Path) -> dict[str, Any]:
    """Every file in the run's case evidence folders, with its size and hash; symlinks are never followed."""
    root = factory_dir / paths.EVIDENCE_DIRNAME
    entries: list[dict[str, Any]] = []
    folders = [folder for folder in root.iterdir() if folder.is_dir() and not folder.is_symlink()] if root.is_dir() else []
    for folder in sorted(folders, key=lambda folder: (_case_number(folder.name), folder.name)):
        case_id = findings.canonical_case_id(folder.name)
        if case_id is None:
            continue
        for file in sorted(folder.iterdir(), key=lambda file: file.name):
            if file.is_symlink() or not file.is_file():
                continue
            data = file.read_bytes()
            match = _EVIDENCE_NAME.match(file.name)
            caption = match.group(3) if match else file.stem
            review = match is not None and match.group(1) == "r"
            entry: dict[str, Any] = {
                "case": case_id,
                "path": f"{paths.EVIDENCE_DIRNAME}/{folder.name}/{file.name}",
                "kind": _evidence_kind(file.suffix.lower(), caption),
                "caption": caption,
                "source": "review" if review else "factory",
            }
            if match:
                entry["rerun" if review else "pass"] = int(match.group(2))
            entry.update(bytes=len(data), sha256=hashlib.sha256(data).hexdigest())
            entries.append(entry)
    return {"schema_version": RESULTS_SCHEMA_VERSION, "run_id": run_id, "written_at": state.now_iso(),
            "entries": entries}


def write_evidence_index(run_id: str, factory_dir: Path) -> Path:
    target = factory_dir / paths.EVIDENCE_DIRNAME / EVIDENCE_INDEX_FILENAME
    atomic_write_json(target, build_evidence_index(run_id, factory_dir), trailing_newline=True)
    return target


def _record_phase_progress(run_id: str, document: dict[str, Any], payload: dict[str, Any] | None,
                           cfab_dir: Path | str | None) -> None:
    """Mirror the fix rounds run so far, and the head a deployed pass ran at, into run-state ``testing``."""
    def mirror(data: dict[str, Any]) -> None:
        section = _testing_section(data)
        section["rounds_used"] = sum(1 for entry in document.get("rounds") or [] if isinstance(entry, dict))
        if payload and payload.get("deployed") is True and isinstance(payload.get("head"), str):
            section["last_deploy_head"] = payload["head"]

    try:
        state.update_run_state(run_id, mutate=mirror, cfab_dir=cfab_dir)
    except (OSError, ValueError) as exc:
        logger.warning("testing: run-state progress not recorded: %s", exc)


def _results_target(run_id: str, cfab_dir: Path | str | None) -> Path:
    return paths.get_run_dir(run_id, cfab_dir) / RESULTS_FILENAME


def write_test_results(
    run_id: str,
    stage: str,
    input_path: Path | str,
    *,
    review: bool = False,
    cfab_dir: Path | str | None = None,
) -> dict[str, Any]:
    """Validate the tester's results, apply the lock and the closing rule, merge them and rebuild the evidence index.

    Phase writes go to ``e2e-results.json``; ``review`` appends a rerun to ``review-reruns.json`` instead.
    """
    if stage not in TESTING_STAGES:
        return _refusal([{"id": None, "field": "stage", "message": f"{stage!r} is not a testing stage"}])
    factory_dir = paths.get_run_dir(run_id, cfab_dir)
    if not factory_dir.is_dir():
        return _refusal([{"id": None, "field": "run_id", "message": f"no run dir for {run_id}"}])
    raw, problem = _read_json(Path(input_path))
    if problem or raw is None:
        return _refusal([{"id": None, "field": "input", "message": problem or f"{input_path} does not exist"}])
    payload = _normalised_input(raw) if isinstance(raw, dict) else raw
    errors = _validate_input(payload, factory_dir, review=review)
    if errors:
        return _refusal(errors)
    target = _results_target(run_id, cfab_dir)
    destination = factory_dir / REVIEW_RERUNS_FILENAME if review else target
    with contextlib.ExitStack() as held:
        for locked in dict.fromkeys((target, destination)):
            if not held.enter_context(acquire_advisory_lock(locked)):
                return _refusal([{"id": None, "field": "", "message": f"timed out waiting for the lock on {locked}"}])
        run_state = state.read_run_state(run_id, cfab_dir=cfab_dir) or {}
        prior, problem = _read_json(target)
        if problem:
            return _refusal([{"id": None, "field": RESULTS_FILENAME, "message": problem}])
        if review:
            reruns, problem = _read_json(destination)
            if problem:
                return _refusal([{"id": None, "field": REVIEW_RERUNS_FILENAME, "message": problem}])
            document, fields = _review_document(errors, prior, reruns, payload, run_id, run_state, cfab_dir)
        else:
            document, fields = _phase_document(errors, prior, payload, stage, run_id, run_state, cfab_dir)
        if not errors:
            errors = validate_results(document, factory_dir)
        if errors:
            return _refusal(errors)
        write_evidence_index(run_id, factory_dir)
        atomic_write_json(destination, document, trailing_newline=True)
        if not review:
            _record_phase_progress(run_id, document, payload, cfab_dir)
    return {"ok": True, **fields, "errors": []}


def rerun_set(run_id: str, fixed: list[str], *, cfab_dir: Path | str | None = None) -> dict[str, Any]:
    """The cases a fix round reruns: every failing case, every case sharing a fixed case's requirement, every P0."""
    run_state = state.read_run_state(run_id, cfab_dir=cfab_dir) or {}
    results, problem = _read_json(_results_target(run_id, cfab_dir))
    if problem:
        return {"ok": False, "error": "results_unreadable", "message": problem, "cases": []}
    known: dict[str, dict[str, Any]] = {}
    for case_id, entry in ((e2e.recorded_lock(run_state) or {}).get("cases") or {}).items():
        known[case_id] = {"priority": entry.get("priority"), "requirements": entry.get("requirements") or [],
                          "human_only": entry.get("human_only"), "obsolete": bool(entry.get("obsolete")), "result": None}
    for case in (results or {}).get("cases") or []:
        known[case.get("id")] = {key: case.get(key) for key in ("priority", "requirements", "human_only", "obsolete",
                                                                "result")}
    canonical = [findings.canonical_case_id(value) for value in fixed]
    fixed_ids = list(dict.fromkeys(case_id for case_id in canonical if case_id))
    ignored = [value for value, case_id in zip(fixed, canonical) if case_id is None]
    shared = {str(number) for case_id in fixed_ids for number in (known.get(case_id) or {}).get("requirements") or []}

    def excluded(case: dict[str, Any]) -> bool:
        return case.get("human_only") is not None or bool(case.get("obsolete")) or case.get("result") in (
            "human-only", "obsolete")

    chosen = [
        case_id for case_id, case in known.items()
        if not excluded(case) and (
            case.get("result") == "fail" or shared & {str(number) for number in case.get("requirements") or []}
            or case.get("priority") == "P0"
        )
    ]
    chosen.sort(key=lambda case_id: (_PRIORITY_RANK.get(str(known[case_id].get("priority")), len(_PRIORITY_RANK)),
                                     _case_number(case_id)))
    return {"ok": True, "fixed": fixed_ids, "ignored": ignored, "cases": chosen}


def record_round_outcomes(
    run_id: str,
    round_number: Any,
    input_path: Path | str,
    *,
    cfab_dir: Path | str | None = None,
) -> dict[str, Any]:
    """Write one fix round's commits, case findings and fixer commit-scope violations into ``e2e-results.json``.

    The round's record is replaced, not merged, so a corrected ``testing_outcomes`` call rewrites it cleanly.
    """
    if round_number not in findings.TESTING_ROUNDS:
        return _refusal([{"id": None, "field": "round", "message": f"a fix round is 1, 2 or 3, not {round_number!r}"}])
    target = _results_target(run_id, cfab_dir)
    if not target.is_file():
        return {"ok": True, "recorded": False, "commit_violations": [], "errors": []}
    payload, problem = _read_json(Path(input_path))
    if problem or not isinstance(payload, dict):
        return _refusal([{"id": None, "field": "input", "message": problem or "the outcomes input must be an object"}])
    commits: list[str] = []
    case_findings: dict[str, Any] = {}
    for key in ("items", "also_fixed", "cases"):
        for entry in payload.get(key) or []:
            if isinstance(entry, dict) and isinstance(entry.get("commits"), list):
                commits = _union(commits, [sha for sha in entry["commits"] if isinstance(sha, str)])
    for entry in payload.get("cases") or []:
        case_id = findings.canonical_case_id(entry.get("case")) if isinstance(entry, dict) else None
        if case_id:
            case_findings[case_id] = entry.get("qc_finding")
    with acquire_advisory_lock(target) as acquired:
        if not acquired:
            return _refusal([{"id": None, "field": "", "message": f"timed out waiting for the lock on {target}"}])
        document, problem = _read_json(target)
        if problem or not isinstance(document, dict):
            return _refusal([{"id": None, "field": RESULTS_FILENAME, "message": problem or "not a results document"}])
        run_state = state.read_run_state(run_id, cfab_dir=cfab_dir) or {}
        earlier = {entry.get("commit") for record in document.get("rounds") or [] if record.get("round") != round_number
                   for entry in record.get("commit_violations") or []}
        fixer = [entry for entry in scope_violations(scoped_commits(run_state, FIXER_PREFIX),
                                                     document.get("test_paths") or [], "fixer")
                 if entry["commit"] not in earlier]
        _upsert_round(document, round_number, fix_commits=commits, case_findings=case_findings,
                      commit_violations=fixer)
        document["written_at"] = state.now_iso()
        errors = validate_results(document, target.parent)
        if errors:
            return _refusal(errors)
        atomic_write_json(target, document, trailing_newline=True)
        _record_phase_progress(run_id, document, None, cfab_dir)
    return {"ok": True, "recorded": True, "commit_violations": fixer, "errors": []}


TEST_STATUSES = ("pass", "fixed", "failing", "not_run", "n/a")
NO_RUNNABLE_CASE = "no runnable case"
TEST_REPORT_FILENAME = "test-report.md"
_COUNT_LABELS = (("pass", "Passed"), ("fixed", "Passed after fixes"), ("fail", "Failing"), ("flaky", "Flaky"),
                 ("deferred", "Deferred"), ("human_only", "Human-only"), ("obsolete", "Obsolete"))


def derive_test_status(run_state: dict[str, Any] | None, results: dict[str, Any] | None) -> tuple[str, str | None]:
    """The run's test verdict and its reason; a skip recorded earlier always stands."""
    run_state = run_state if isinstance(run_state, dict) else {}
    if run_state.get("test_status") in TEST_STATUS_SKIPS:
        return run_state["test_status"], run_state.get("test_status_reason")
    cases = [case for case in (results or {}).get("cases") or [] if isinstance(case, dict)]
    finals = [case.get("result") for case in cases]
    if not any(result in ("pass", "fail") for result in finals):
        return "not_run", NO_RUNNABLE_CASE
    if "fail" in finals:
        return "failing", None
    if any(entry.get("fix_commits") for entry in (results or {}).get("rounds") or [] if isinstance(entry, dict)):
        return "fixed", None
    return "pass", None


def _or_none(lines: list[str]) -> list[str]:
    return lines or ["- None"]


def _evidence_line(case: dict[str, Any]) -> list[str]:
    evidence = case.get("evidence") or []
    return [f"  - Evidence: {', '.join(f'`{path}`' for path in evidence)}"] if evidence else []


def _replay_line(case: dict[str, Any]) -> list[str]:
    path = (case.get("spec") or {}).get("path")
    return [f"  - Replayed from `{path}`"] if case.get("method") == passes.REPLAY and path else []


def _case_heading(case: dict[str, Any]) -> str:
    requirements = ", ".join(str(number) for number in case.get("requirements") or []) or "—"
    return f"- **{case.get('id')}** {case.get('title') or ''} ({case.get('priority') or '—'}; requirements {requirements})"


def _item_line(item: dict[str, Any] | None) -> list[str]:
    if not item:
        return []
    rec = item.get("recommendation") or {}
    return [f"  - {item.get('id')} {item.get('kind')}: {item.get('title') or ''} — recommendation "
            f"**{rec.get('action')}** ({rec.get('confidence')}): {rec.get('why')}"]


def _tried(case: dict[str, Any], final_pass: Any) -> list[str]:
    tried = [f"    - pass {entry.get('pass') or '—'} ({entry.get('result')}): {entry.get('observed') or '—'}"
             for entry in case.get("history") or [] if isinstance(entry, dict)]
    tried.append(f"    - pass {final_pass or '—'} ({case.get('result')}): {case.get('observed') or '—'}")
    return ["  - Tried:", *tried]


def _report_entries(results: dict[str, Any]) -> dict[str, list[str]]:
    items = {item.get("id"): item for item in results.get("items") or [] if isinstance(item, dict)}
    sections: dict[str, list[str]] = {name: [] for name in ("fail", "fixed", "pass", "flaky", "other")}
    for case in results.get("cases") or []:
        result = case.get("result")
        seen = (_last_pass(results, case.get("id")) or {}).get("pass")
        lines = [_case_heading(case)]
        if result == "fail":
            section = "fail"
            lines += [f"  - Failure class: {case.get('failure_class') or '—'}", *_tried(case, seen),
                      *_evidence_line(case), *_item_line(items.get(case.get("item")))]
        elif result == "pass" and case.get("fixed_in_round"):
            section = "fixed"
            before = next((entry.get("observed") for entry in reversed(case.get("history") or [])
                           if isinstance(entry, dict) and entry.get("result") == "fail"), None)
            lines += [f"  - Fixed in round {case['fixed_in_round']}", f"  - Before: {before or '—'}",
                      f"  - After: {case.get('observed') or '—'}", *_replay_line(case), *_evidence_line(case)]
        elif result == "pass":
            section = "pass"
            lines += [f"  - Observed: {case.get('observed') or '—'}", *_replay_line(case), *_evidence_line(case)]
        elif result == "flaky":
            section = "flaky"
            lines += [f"  - Observed: {case.get('observed') or '—'}", *_evidence_line(case)]
        else:
            section = "other"
            deferred = case.get("deferred") or {}
            detail = {
                "deferred": f"deferred: {deferred.get('reason') or '—'}; human action: {deferred.get('human_action') or '—'}",
                "human-only": f"human-only: {case.get('human_only') or '—'}",
            }.get(result, str(result))
            lines += [f"  - {detail}", *_evidence_line(case)]
        sections[section].extend(lines)
    return sections


def _outside_lines(results: dict[str, Any]) -> list[str]:
    lines: list[str] = []
    for entry in results.get("outside_cases") or []:
        if not isinstance(entry, dict):
            continue
        running = f", while running {entry['case']}" if entry.get("case") else ""
        lines += [f"- **{entry.get('title')}** (stage {entry.get('stage') or '—'}{running})",
                  f"  - {entry.get('description') or '—'}", *_evidence_line(entry)]
    return lines


def _round_lines(results: dict[str, Any], findings_doc: dict[str, Any] | None) -> list[str]:
    rounds = sorted((entry for entry in results.get("rounds") or [] if isinstance(entry, dict)),
                    key=lambda entry: entry.get("round") or 0)
    if not rounds:
        return ["- No fix round ran"]
    lines: list[str] = []
    for entry in rounds:
        commits = ", ".join(f"`{sha}`" for sha in entry.get("fix_commits") or []) or "none"
        progress = {True: "yes", False: "no"}.get(entry["progress"], "—") if isinstance(entry.get("progress"), bool) \
            else "—"
        targeted = ", ".join(entry.get("targeted") or []) or "—"
        if findings_doc is None:
            self_check = "- The self-check cannot be shown: no findings.json"
        else:
            self_check = findings.render(findings_doc, "testing-self-check", entry.get("round"))
        lines += [f"### Round {entry.get('round')}", "", f"- **Commits:** {commits}", f"- **Targeted:** {targeted}",
                  f"- **Progress:** {progress}", "- **Self-check:**", "", self_check, ""]
    return lines[:-1]


def render_test_report(results: dict[str, Any], findings_doc: dict[str, Any] | None = None) -> str:
    """``test-report.md`` from ``e2e-results.json``; it carries no ``## Verdict:`` heading on purpose."""
    track = results.get("track") if isinstance(results.get("track"), dict) else None
    counts = _counts([case for case in results.get("cases") or [] if isinstance(case, dict)])
    disputes = [item for item in results.get("items") or []
                if isinstance(item, dict) and item.get("kind") == "expectation-dispute"]
    entries = _report_entries(results)
    rounds_used = sum(1 for entry in results.get("rounds") or [] if isinstance(entry, dict))
    out = [
        f"# Test Report: {results.get('run_id') or ''}".rstrip(),
        "",
        f"**Test verdict:** {results.get('status') or '—'}",
        "",
        f"- **Reason:** {results.get('status_reason') or 'none'}",
        f"- **Track:** {track.get('label')} (`{track.get('id')}`)" if track else "- **Track:** none",
        f"- **Rounds used:** {rounds_used}",
        "",
        "| Result | Cases |",
        "|---|---|",
        *(f"| {label} | {counts.get(key, 0)} |" for key, label in _COUNT_LABELS),
        "",
        "## Failing cases", "", *_or_none(entries["fail"]), "",
        "## Fixed cases", "", *_or_none(entries["fixed"]), "",
        "## Passed cases", "", *_or_none(entries["pass"]), "",
        "## Flaky cases", "", *_or_none(entries["flaky"]), "",
        "## Deferred and human-only cases", "", *_or_none(entries["other"]), "",
        "## Disputed expectations", "",
        *_or_none([line for item in disputes for line in (f"- **{item.get('case')}**", *_item_line(item))]), "",
        "## Seen outside the cases", "", *_or_none(_outside_lines(results)), "",
        "## Fix rounds", "", *_round_lines(results, findings_doc),
    ]
    return "\n".join(out) + "\n"


def write_test_report(run_id: str, *, cfab_dir: Path | str | None = None) -> Path | None:
    """Render ``test-report.md`` from the run's results and findings; None when there are no results."""
    factory_dir = paths.get_run_dir(run_id, cfab_dir)
    results, problem = _read_json(factory_dir / RESULTS_FILENAME)
    if problem or not isinstance(results, dict):
        return None
    findings_doc, problem = _read_json(factory_dir / findings.FINDINGS_FILENAME)
    target = factory_dir / TEST_REPORT_FILENAME
    target.write_text(render_test_report(results, findings_doc if isinstance(findings_doc, dict) and not problem
                                         else None), encoding="utf-8")
    return target


def _close_violations(document: dict[str, Any], violating: set[str]) -> None:
    """A case whose locked text changed after its last pass can never stay a pass."""
    for case in document.get("cases") or []:
        if isinstance(case, dict) and case.get("id") in violating and case.get("result") == "pass":
            observed = case.get("observed")
            case.update(result="fail", fixed_in_round=None,
                        observed=f"{observed} ({LOCK_VIOLATION_NOTE})" if observed else LOCK_VIOLATION_NOTE)


def _coverage_gap(document: dict[str, Any], record: dict[str, Any]) -> tuple[str, list[str]]:
    """The stage that had to run every locked case (final once a round ran, else initial) and the cases it missed."""
    passes = [entry for entry in document.get("passes") or [] if isinstance(entry, dict)]
    stage = "final" if document.get("rounds") or any(entry.get("stage") == "final" for entry in passes) else "initial"
    covered = {case_id for entry in passes if entry.get("stage") == stage for case_id in entry.get("cases") or []}
    missing = [case_id for case_id, flags in (record.get("cases") or {}).items()
               if not flags.get("obsolete") and case_id not in covered]
    return stage, sorted(missing, key=_case_number)


def _add_unreported(document: dict[str, Any], record: dict[str, Any], parsed: dict) -> None:
    """A locked case the tester never reported is listed as not run, so it shows in the report."""
    stored = {case.get("id") for case in document.get("cases") or [] if isinstance(case, dict)}
    for case_id, flags in sorted((record.get("cases") or {}).items(), key=lambda pair: _case_number(pair[0])):
        if case_id not in stored and not flags.get("obsolete"):
            case = _new_case(case_id, {}, record, parsed)
            case.update(result="not-run", observed=NEVER_REPORTED_NOTE)
            document.setdefault("cases", []).append(case)


def _settled(document: dict[str, Any], run_id: str, run_state: dict[str, Any],
             cfab_dir: Path | str | None) -> tuple[dict[str, Any], str, str | None]:
    settled = json.loads(json.dumps(document))
    record, parsed, violating = _lock_view(run_id, run_state, cfab_dir)
    _close_violations(settled, violating)
    gap_stage, missing = _coverage_gap(settled, record)
    _add_unreported(settled, record, parsed)
    settled["lock"] = _lock_record(settled, record, parsed, violating)
    status, reason = derive_test_status(run_state, settled)
    if missing and status in ("pass", "fixed"):
        status, reason = "not_run", f"{UNREPORTED_REASON} at {gap_stage}: {', '.join(missing)}"
    recorded = status if status in RESULT_STATUSES else None
    settled.update(status=recorded, status_reason=reason if recorded else None,
                   counts=_counts([case for case in settled.get("cases") or [] if isinstance(case, dict)]),
                   written_at=state.now_iso())
    return settled, status, reason


def finalize_results(run_id: str, *, cfab_dir: Path | str | None = None) -> dict[str, Any]:
    """Settle the verdict and the final lock status in ``e2e-results.json``, then render the report and evidence index.

    An unreadable or invalid file is left as it is; the verdict is still derived so the run can finish.
    """
    factory_dir = paths.get_run_dir(run_id, cfab_dir)
    target = factory_dir / RESULTS_FILENAME
    run_state = state.read_run_state(run_id, cfab_dir=cfab_dir) or {}
    if not target.exists():
        if (factory_dir / paths.EVIDENCE_DIRNAME).is_dir():
            write_evidence_index(run_id, factory_dir)
        status, reason = derive_test_status(run_state, None)
        return {"ok": True, "test_status": status, "test_status_reason": reason, "results": None, "errors": []}
    with acquire_advisory_lock(target) as acquired:
        document, problem = _read_json(target) if acquired else (None, f"timed out waiting for the lock on {target}")
        if problem or not isinstance(document, dict):
            status, reason = derive_test_status(run_state, None)
            return _refusal([{"id": None, "field": RESULTS_FILENAME, "message": problem or "must be a JSON object"}],
                            test_status=status, test_status_reason=reason, results=None)
        settled, status, reason = _settled(document, run_id, run_state, cfab_dir)
        errors = validate_results(settled, factory_dir)
        if errors:
            return _refusal(errors, test_status=status, test_status_reason=reason, results=document)
        write_evidence_index(run_id, factory_dir)
        atomic_write_json(target, settled, trailing_newline=True)
    write_test_report(run_id, cfab_dir=cfab_dir)
    return {"ok": True, "test_status": status, "test_status_reason": reason, "results": settled, "errors": []}


def _seconds(started: Any, ended: Any) -> int | None:
    """None rather than a guess when a time is missing, does not parse or has no zone to compare by."""
    try:
        first, last = (datetime.fromisoformat(value.replace("Z", "+00:00")) for value in (started, ended))
        return round((last - first).total_seconds())
    except (AttributeError, TypeError, ValueError):
        return None


def _pass_detail(entry: dict[str, Any]) -> dict[str, Any]:
    """One pass for the run metrics; a figure an older entry does not hold is null, never 0."""
    def count(field: str) -> int | None:
        return len(entry[field]) if isinstance(entry.get(field), list) else None

    return {
        "pass": entry.get("pass"), "stage": entry.get("stage"), "kind": entry.get("kind"), "cases": count("cases"),
        "replayed": entry.get("replayed"), "driven": entry.get("driven"), "max_parallel": entry.get("max_parallel"),
        "not_repeated": count("not_repeated"), "started_at": entry.get("started_at"),
        "ended_at": entry.get("ended_at"), "seconds": _seconds(entry.get("started_at"), entry.get("ended_at")),
    }


def testing_summary(run_state: dict[str, Any] | None, results: dict[str, Any] | None,
                    cost_usd: float) -> dict[str, Any]:
    """The run-metrics ``testing`` block: rounds that ran, passes written and each one's figures, pauses, cost."""
    section = (run_state or {}).get("testing")
    pauses = section.get("pauses") if isinstance(section, dict) else None
    results = results if isinstance(results, dict) else {}
    recorded = [entry for entry in results.get("passes") or [] if isinstance(entry, dict)]
    return {
        "rounds_used": sum(1 for entry in results.get("rounds") or [] if isinstance(entry, dict)),
        "passes": len(recorded),
        "pauses": len(pauses) if isinstance(pauses, list) else 0,
        "cost_usd": cost_usd,
        "pass_details": [_pass_detail(entry) for entry in recorded],
    }
