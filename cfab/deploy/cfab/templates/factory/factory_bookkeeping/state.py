"""state.py — run-state.json writer + SchemaVersionMismatch exception.

The run-state.json contract is FORKED from
``cfab-ui/backend/src/cfab_ui/services/factory_service.py:_save_run_state``.
It is a flat dict containing exactly these fields::

    run_id           : str         (UUID)
    status           : str         ("completed" | "failed" | "cancelled")
    phase            : str         (from PHASES whitelist)
    model            : str | None  (claude model slug)
    project_name     : str
    project_root     : str
    worktree_path    : str
    plan_path        : str
    base_branch      : str
    dev_branch       : str
    started_at       : str         (ISO-8601 with tz, e.g. "...+00:00")
    completed_at     : str | None
    total_cost_usd   : float
    pid              : int | None
    last_seq         : int

Recipe A v1 adds two CLI-specific fields::

    source             : "cli"     (drives UI watcher + adaptive polling)
    last_heartbeat_at  : str       (refreshed every ~10s during long phases)

Additive fields, appended after the keys above and never renamed::

    requirements   : list[dict]  (id/title/status per requirement, parsed
                                  from progress.md; "[]" until it parses)
    test_contract  : dict        (the locked contract's hash, stub ids and
                                  counts, or why there is none — contract.py)
    contract_gate  : dict        (the exit gate's latest result — contract.py)
    usage          : dict        (token counts by phase and role, and the
                                  pricing status — usage.py)

The last three are written only through the patch path
(``update_run_state``) or the terminal merge (``finalize_run_state``), so
``write_run_state``'s fixed key set never drops them once they exist.
Bootstrap's own additive fields go through ``write_run_state``'s
``additive_fields`` and land between ``requirements`` and ``artifacts``.

The testing phase adds five more, all optional: absent on runs recorded
before it and on runs of the earlier pipeline. Bootstrap writes
``test_track`` or ``test_status`` through ``additive_fields``; the rest go
through the patch path or the terminal merge::

    test_track          : dict        ({id, label, values} of the chosen track)
    test_status         : str         (pass | fixed | failing | not_run | n/a)
    test_status_reason  : str | None  (why a skip or failure verdict was set)
    testing             : dict        (phase progress: status, stage, step,
                                       rounds, placed files, e2e lock, pauses)
    testing_pause       : dict | None (the open environment pause, or null)

Every writer refreshes ``artifacts`` (``artifacts.py``) and holds the
sidecar ``run-state.json.lock`` across its read-modify-write.

``SCHEMA_VERSION``/``check_schema_version`` below gate **project.json**
reads only (``phases.py``'s ``advance_phase``/``update_project_json_fields``)
-- run-state.json carries no schema-version field of its own: extra keys
are tolerated by every reader, so purely additive fields need no bump.

Recipe A discipline: this module's ``write_run_state()`` is normally
called only with TERMINAL ``status`` values
(``completed | failed | cancelled``) — live visibility during
execution is handled by the ``last_heartbeat_at`` field, not by
transient ``"running"`` writes.

Recipe A v1 bootstrap exception: the CLI orchestrator's
``__main__.cmd_bootstrap`` makes ONE narrow exception and writes a
single transient ``status="running"`` record so the FS watcher in
cfab-ui has something to detect within ~3s of the run starting
(without this, the UI card would not appear until the terminal write
at process exit). The orchestrator overwrites this record with a
terminal status before exiting; if the orchestrator dies before that
overwrite, the backend's ``_reconcile_run`` CLI branch picks the
stale ``running`` entry up on its next startup and reclassifies it to
``failed`` based on the pid check (see ``run-state-schema.md`` for the
fuller discussion). All other writers in this module remain
terminal-only.
"""

from __future__ import annotations

import contextlib
import json
import logging
from collections.abc import Callable, Iterator, Mapping
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .artifacts import build_artifacts
from .locking import acquire_advisory_lock, atomic_write_json
from .paths import get_run_dir, get_run_state_path

logger = logging.getLogger(__name__)


TERMINAL_STATUSES = {"completed", "failed", "cancelled"}

SCHEMA_VERSION = 2


class SchemaVersionMismatch(Exception):
    """Raised when project.json is at an unsupported schema version.

    """
    pass


def check_schema_version(data: dict, run_id: str) -> None:
    """Raise SchemaVersionMismatch if ``data`` lacks schemaVersion: 2.

    Args:
        data: Parsed project.json dict.
        run_id: Run UUID (for the error message).

    Raises:
        SchemaVersionMismatch: If schemaVersion is missing or != 2.
    """
    schema_version = data.get("schemaVersion")
    if schema_version != SCHEMA_VERSION:
        raise SchemaVersionMismatch(
            f"project.json for run {run_id} is at v{schema_version or 1}, but "
            f"schemaVersion {SCHEMA_VERSION} is required. Pre-relocation (v1) "
            "runs predate the ~/.cfab/factory/runs/ layout and have no "
            "supported upgrade path — they are orphaned; discard this run "
            "and start a new one."
        )


_held_locks: set[str] = set()


@contextlib.contextmanager
def _run_state_lock(target: Path) -> Iterator[None]:
    """Hold the run-state lock once per public call; a timeout still writes, since a lost terminal write costs more than a lost merge.

    Nested writers reuse the held lock: a second flock on a new handle would block on this same process.
    """
    key = str(target)
    if key in _held_locks:
        yield
        return
    with acquire_advisory_lock(target) as acquired:
        if not acquired:
            logger.warning("run-state lock on %s timed out; writing without it", target)
        _held_locks.add(key)
        try:
            yield
        finally:
            _held_locks.discard(key)


def _store(target: Path, data: dict[str, Any]) -> None:
    """Refresh ``artifacts`` (in place when present, appended otherwise) and write without a trailing newline."""
    data["artifacts"] = build_artifacts(target.parent)
    atomic_write_json(target, data, trailing_newline=False)


def write_run_state(
    run_id: str,
    *,
    status: str,
    phase: str,
    project_name: str,
    project_root: str,
    worktree_path: str,
    plan_path: str,
    base_branch: str,
    dev_branch: str,
    started_at: str,
    completed_at: str | None = None,
    model: str | None = None,
    total_cost_usd: float = 0.0,
    pid: int | None = None,
    last_seq: int = 0,
    qc_status: str | None = None,
    triage_status: str | None = None,
    phase_timings: dict[str, Any] | None = None,
    source: str = "cli",
    last_heartbeat_at: str | None = None,
    requirements: list[dict[str, Any]] | None = None,
    additive_fields: Mapping[str, Any] | None = None,
    cfab_dir: Path | str | None = None,
) -> Path:
    """Write ``~/.cfab/factory/runs/{run_id}/run-state.json`` atomically.

    No trailing newline. Atomic-rename via ``os.replace``.

    Args:
        run_id: Full UUID for the run.
        status: One of the Pydantic RunStatus values. For Recipe A v1
            CLI runs this should be a TERMINAL status — written once at
            process exit.
        phase: Current phase from PHASES whitelist.
        project_name, project_root, worktree_path, plan_path,
        base_branch, dev_branch: Run metadata (all required).
        started_at: ISO-8601 timestamp string (must already be set
            before this call).
        completed_at: ISO-8601 string or None.
        model: Optional Claude model slug (``"opus"`` / ``"sonnet"`` /
            ``"haiku"`` / ``"default"`` / None).
        total_cost_usd: Cumulative cost across all sub-agent sessions.
        pid: Process id of the orchestrator (still alive at terminal
            write time? typically yes — process exits AFTER this write).
        last_seq: Latest event sequence number observed.
        qc_status: ``"clean" | "warnings" | "blockers" | None``.
        triage_status: ``"clean" | "partial" | "unresolved" | None``.
        phase_timings: Per-phase timing/cost dict (may be empty).
        source: Always ``"cli"`` for CLI orchestrator runs.
        last_heartbeat_at: ISO-8601 timestamp of the most recent
            heartbeat update. May be None at terminal write.
        requirements: Per-requirement completions (R-D1) -- a list of
            ``{"id": int, "title": str, "status": str}`` dicts, typically
            ``progress.py.parse_progress_md()``'s output. ``None``
            (the default) writes an empty list, never a null -- callers
            that HAVE a parsed list (e.g. ``cmd_post_triage``'s terminal
            write) should always pass it explicitly.
        additive_fields: Extra keys written after ``requirements`` and
            before ``artifacts``, in the mapping's order.
        cfab_dir: Optional override of ``~/.cfab`` (for tests).

    Returns:
        Absolute path to the run-state.json that was written.
    """
    run_dir = get_run_dir(run_id, cfab_dir=cfab_dir)
    run_dir.mkdir(parents=True, exist_ok=True)

    data: dict[str, Any] = {
        "run_id": run_id,
        "status": status,
        "phase": phase,
        "model": model,
        "project_name": project_name,
        "project_root": project_root,
        "worktree_path": worktree_path,
        "plan_path": plan_path,
        "base_branch": base_branch,
        "dev_branch": dev_branch,
        "started_at": started_at,
        "completed_at": completed_at,
        "total_cost_usd": total_cost_usd,
        "qc_status": qc_status,
        "triage_status": triage_status,
        "phase_timings": phase_timings or {},
        "pid": pid,
        "last_seq": last_seq,
        # CLI-specific live-visibility fields. These travel through the
        # cfab-ui watcher + reconciliation patch without disturbing
        # the schema contract (extra keys are tolerated).
        "source": source,
        "last_heartbeat_at": last_heartbeat_at,
        # R-D1 (d16-desktop-punch-list): per-requirement completions,
        # shaped to match the desktop's `FactoryRequirement[]` directly
        # (see this module's docstring + progress.py). "[]" (never null)
        # when the caller has nothing parsed yet.
        "requirements": requirements or [],
    }
    data.update(additive_fields or {})

    target = get_run_state_path(run_id, cfab_dir=cfab_dir)
    with _run_state_lock(target):
        _store(target, data)
    logger.debug(
        "write_run_state: %s status=%s phase=%s",
        target,
        status,
        phase,
    )
    return target


def update_run_state(
    run_id: str,
    *,
    cfab_dir: Path | str | None = None,
    mutate: Callable[[dict[str, Any]], None] | None = None,
    **fields: Any,
) -> Path:
    """Patch fields in an existing run-state.json (atomic-rename).

    Used by the heartbeat command to refresh ``phase`` and
    ``last_heartbeat_at`` without rewriting the whole struct. Also how
    R-D1 (d16-desktop-punch-list) mirrors per-requirement completions in
    (``requirements=parse_progress_md(run_dir)``) at the existing
    ``advance_phase``/``heartbeat``/``post_qc`` call sites (``__main__.py``)
    -- callers MUST omit the ``requirements`` kwarg entirely when
    ``parse_progress_md`` returns ``None`` (a missing/unreadable
    ``progress.md``), never pass ``requirements=None`` explicitly: this
    function's ``data.update(fields)`` would otherwise clobber a
    previously-known array with a JSON ``null``.

    Args:
        run_id: The run to update.
        cfab_dir: Optional override.
        mutate: Optional callable applied to the loaded state under the
            same lock, before ``fields``; nested objects such as
            ``testing`` need that read-modify-write.
        **fields: keys to overwrite (e.g. ``phase="executing"``,
            ``last_heartbeat_at="..."``, ``requirements=[...]``).

    Returns:
        Path to the rewritten run-state.json.

    Raises:
        FileNotFoundError: If the file does not exist (caller must have
            already written the initial state).
    """
    target = get_run_state_path(run_id, cfab_dir=cfab_dir)
    # Checked before locking: the lock helper creates the run dir, which would leave a ghost run behind.
    if not target.exists():
        raise FileNotFoundError(
            f"run-state.json not found at {target} — call write_run_state first."
        )
    with _run_state_lock(target):
        with open(target, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        if mutate is not None:
            mutate(data)
        data.update(fields)
        _store(target, data)
    return target


def read_run_state(
    run_id: str, *, cfab_dir: Path | str | None = None
) -> dict[str, Any] | None:
    """Return the parsed run-state.json, or None when it is missing, unreadable or not an object."""
    target = get_run_state_path(run_id, cfab_dir=cfab_dir)
    try:
        with open(target, "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError) as exc:
        if target.exists():
            logger.warning("read_run_state: %s is unreadable: %s", target, exc)
        return None
    return data if isinstance(data, dict) else None


_MISSING = object()


def finalize_run_state(
    run_id: str,
    *,
    overrides: dict[str, Any],
    fallback: dict[str, Any],
    cfab_dir: Path | str | None = None,
) -> Path:
    """Write the terminal run-state.json by merging ``overrides`` onto the prior file.

    Unnamed keys, unknown ones included, keep their position and new keys are appended;
    with no usable prior file, ``fallback`` is written and any override it does not match is patched on.
    """
    run_dir = get_run_dir(run_id, cfab_dir=cfab_dir)
    run_dir.mkdir(parents=True, exist_ok=True)
    target = get_run_state_path(run_id, cfab_dir=cfab_dir)
    with _run_state_lock(target):
        prior = read_run_state(run_id, cfab_dir=cfab_dir)
        if prior is None:
            write_run_state(run_id, cfab_dir=cfab_dir, **fallback)
            remaining = {
                key: value
                for key, value in overrides.items()
                if fallback.get(key, _MISSING) != value
            }
            if remaining:
                update_run_state(run_id, cfab_dir=cfab_dir, **remaining)
            return target

        merged = dict(prior)
        merged.update(overrides)
        _store(target, merged)
    return target


def now_iso() -> str:
    """Return ``datetime.now(timezone.utc).isoformat()`` — the CLI
    canonical timestamp."""
    return datetime.now(timezone.utc).isoformat()


def is_terminal_status(status: str) -> bool:
    """True if ``status`` is one of completed/failed/cancelled."""
    return status in TERMINAL_STATUSES
