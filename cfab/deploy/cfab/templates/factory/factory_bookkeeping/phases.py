"""phases.py — PHASES whitelist and project.json writes.

The PHASES constant is the contract surface for the project.json
``phase`` field, and project-json-contract.md restates it.

Values::

    initialized  → fresh worktree, ready for execute
    executing    → execute agent running implementation
    qc           → QC inspector running
    triaging     → triage agent fixing findings
    testing      → e2e testing phase: tester, fix rounds, environment pauses
    complete     → terminal phase, pipeline finished

Note: ``project.json`` uses **camelCase** keys (projectName, projectRoot,
worktreePath, planPath, baseBranch, devBranch, phase, requirementCount,
rdPath, qcStatus, triageStatus, updatedAt, schemaVersion, runId) — this
matches the ProjectState contract that the UI's reconciliation reads via
``ProjectState.load()``.

``updatedAt`` is ``datetime.now().isoformat()`` (local time, no Z
suffix) for byte parity with the UI writer.

After this module lands (schemaVersion-2), all project.json writes emit
``schemaVersion: 2`` and ``runId``. Readers raise
``SchemaVersionMismatch`` on v1 JSON.
"""

from __future__ import annotations

import logging
from datetime import datetime
from pathlib import Path
from typing import Any

from .locking import atomic_write_json
from .paths import get_project_json_path
from .state import SchemaVersionMismatch, check_schema_version, SCHEMA_VERSION

logger = logging.getLogger(__name__)


PHASES: list[str] = [
    "initialized",
    "executing",
    "qc",
    "triaging",
    "testing",
    "complete",
]


class InvalidPhaseError(ValueError):
    """Raised when a phase string is not in the PHASES whitelist."""


def validate_phase(phase: str) -> None:
    """Raise InvalidPhaseError if ``phase`` is not in PHASES."""
    if phase not in PHASES:
        raise InvalidPhaseError(
            f"Invalid phase '{phase}'. Must be one of: {PHASES}"
        )


def write_project_json(
    run_id: str,
    *,
    worktree_path: Path | str,
    project_name: str,
    project_root: str,
    plan_path: str,
    base_branch: str,
    dev_branch: str,
    phase: str = "initialized",
    requirement_count: int = 0,
    rd_path: str | None = None,
    qc_status: str | None = None,
    triage_status: str | None = None,
    cfab_dir: Path | str | None = None,
) -> Path:
    """Write ``~/.cfab/factory/runs/{run_id}/project.json`` atomically.

    Emits ``schemaVersion: 2`` and ``runId`` on every write. Keeps the
    ``worktreePath`` field so resume flows can locate source code.

    Args:
        run_id: Full UUID for the factory run (used to locate run dir).
        worktree_path: Absolute path of the worktree (``worktreePath``
            field — the run-dir → source-code bridge for resume).
        project_name: Project slug (camelCase: ``projectName``).
        project_root: Absolute path to the canonical repo
            (``projectRoot``).
        plan_path: Absolute path to the implementation plan
            (``planPath``).
        base_branch: Git base branch (``baseBranch``).
        dev_branch: Git dev branch (``devBranch``).
        phase: Phase value (must be in PHASES).
        requirement_count: Total requirement count from the plan.
        rd_path: Absolute path to the RD (optional).
        qc_status: One of ``"clean" | "warnings" | "blockers" | None``.
        triage_status: One of ``"clean" | "partial" | "unresolved" |
            None``.
        cfab_dir: Optional override of ``~/.cfab`` (for tests).

    Returns:
        The absolute path that was written.

    Raises:
        InvalidPhaseError: If ``phase`` is not in PHASES.
        ValueError: If ``run_id`` is empty.
    """
    if not run_id:
        raise ValueError("run_id must be a non-empty string")
    validate_phase(phase)

    data: dict[str, Any] = {
        "schemaVersion": SCHEMA_VERSION,
        "runId": run_id,
        "projectName": project_name,
        "projectRoot": project_root,
        "worktreePath": str(worktree_path),
        "planPath": plan_path,
        "baseBranch": base_branch,
        "devBranch": dev_branch,
        "phase": phase,
        "requirementCount": requirement_count,
    }
    if rd_path is not None:
        data["rdPath"] = rd_path
    if qc_status is not None:
        data["qcStatus"] = qc_status
    if triage_status is not None:
        data["triageStatus"] = triage_status
    # Local time, no Z suffix; existing runs hold this form.
    data["updatedAt"] = datetime.now().isoformat()

    target = get_project_json_path(run_id, cfab_dir)
    target.parent.mkdir(parents=True, exist_ok=True)
    # project.json is NOT followed by a trailing newline.
    atomic_write_json(target, data, trailing_newline=False)
    logger.debug(
        "write_project_json: wrote %s (phase=%s)", target, phase
    )
    return target


def advance_phase(
    run_id: str,
    *,
    new_phase: str,
    cfab_dir: Path | str | None = None,
) -> Path:
    """Read project.json, set ``phase = new_phase``, atomic-rewrite.

    Validates ``new_phase`` against PHASES BEFORE touching the file —
    bad input raises ``InvalidPhaseError`` and leaves the existing
    project.json untouched.

    Args:
        run_id: Full UUID for the factory run.
        new_phase: New phase string (must be in PHASES).
        cfab_dir: Optional override of ``~/.cfab`` (for tests).

    Returns:
        Path to the rewritten project.json.

    Raises:
        InvalidPhaseError: If ``new_phase`` is not valid.
        SchemaVersionMismatch: If project.json is not schemaVersion 2.
        FileNotFoundError: If project.json doesn't exist.
        ValueError: If project.json is unparseable.
    """
    validate_phase(new_phase)

    target = get_project_json_path(run_id, cfab_dir)
    if not target.exists():
        raise FileNotFoundError(
            f"project.json not found at {target} — bootstrap first."
        )

    import json

    with open(target, "r", encoding="utf-8") as fh:
        try:
            data = json.load(fh)
        except json.JSONDecodeError as exc:
            raise ValueError(
                f"project.json at {target} is malformed: {exc}"
            ) from exc

    check_schema_version(data, run_id)

    data["phase"] = new_phase
    data["updatedAt"] = datetime.now().isoformat()

    atomic_write_json(target, data, trailing_newline=False)
    logger.info(
        "advance_phase: run_id=%s phase=%s", run_id, new_phase
    )
    return target


def update_project_json_fields(
    run_id: str,
    *,
    cfab_dir: Path | str | None = None,
    **fields: Any,
) -> Path:
    """Patch arbitrary fields into project.json without changing phase.

    Used to record qcStatus / triageStatus / requirementCount after the
    QC and Triage sub-agents have written their reports.

    Args:
        run_id: Full UUID for the factory run.
        cfab_dir: Optional override of ``~/.cfab`` (for tests).
        **fields: camelCase field names → new values. ``updatedAt`` is
            always refreshed.

    Returns:
        Path to the rewritten project.json.

    Raises:
        SchemaVersionMismatch: If project.json is not schemaVersion 2.
        FileNotFoundError: If project.json doesn't exist.
    """
    target = get_project_json_path(run_id, cfab_dir)
    if not target.exists():
        raise FileNotFoundError(
            f"project.json not found at {target} — bootstrap first."
        )

    import json

    with open(target, "r", encoding="utf-8") as fh:
        data = json.load(fh)

    check_schema_version(data, run_id)

    data.update(fields)
    data["updatedAt"] = datetime.now().isoformat()

    atomic_write_json(target, data, trailing_newline=False)
    return target
