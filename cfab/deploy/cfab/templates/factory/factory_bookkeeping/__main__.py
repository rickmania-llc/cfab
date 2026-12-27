"""CLI entry point: ``python3 -m factory_bookkeeping <command> [args...]``.

The orchestrator's Bash invocations all funnel through this module so
the on-disk contract has exactly one writer. Sub-commands:

- ``bootstrap``        — Create worktree dir, write project.json (phase=initialized)
                         to ``~/.cfab/factory/runs/{run_id}/``, write initial
                         run-state.json with last_heartbeat_at, the pipeline
                         labels, the planning slugs, (with ``--client``)
                         the resolved models and the launch's test track or
                         test verdict; a missing or taken track exits 2.
- ``tracks_in_use``    — List every non-terminal run of a project that holds a
                         test track, paused runs included; reads only
                         run-state.
- ``advance_phase``    — Update project.json phase + refresh run-state.json
                         heartbeat. Fast — used between sub-agent dispatches.
- ``heartbeat``        — Refresh ``last_heartbeat_at`` on run-state.json
                         without changing phase. Called during long-running
                         sub-agent sessions.
- ``post_qc``          — Parse qc-report.md verdict (already in run-dir),
                         update the RUN-LOCAL project.json.qcStatus +
                         run-state.json.qc_status. Does NOT touch
                         ``planning/`` — see the module-level note below.
- ``post_triage``      — Parse triage verdict + e2e.md count, generate
                         DIFF artifacts, capture and price the run's usage
                         (``--client`` / ``--config``), write terminal
                         run-state.json (status=completed) and
                         run-metrics.json, update project.json.triageStatus
                         + phase=complete, remove the worktree (branch
                         preserved in the main repo). Does NOT touch
                         ``planning/`` — see the module-level note below.
                         ``--defer-finalize`` only records the verdicts and
                         moves the run to phase ``testing``: no DIFF, no
                         usage, nothing terminal, the worktree stays.
- ``finalize``         — ``post_triage``'s work after the testing phase, with
                         the test verdict: settles ``e2e-results.json``,
                         renders ``test-report.md`` and the evidence index,
                         removes listed files still placed and records the
                         factory-side finding outcomes and testing escapes
                         first; prints ``test_status``, ``test_status_reason``
                         and ``testing_cost_usd`` as well.
- ``fail``             — Capture usage, write terminal run-state.json with
                         status=failed and run-metrics.json; remove any placed
                         test files, then the run worktree (best-effort,
                         unless ``--keep-worktree``).
                         Used by the orchestrator on fatal sub-agent failure.
- ``cancel``           — As ``fail`` with status=cancelled. Used by the
                         SIGINT handler.
- ``status``           — Print a one-line status summary for a run id.
- ``contract_status``  — Decide whether the stub author must run before
                         Execute (``action``: ``dispatch_stub_author`` |
                         ``execute``); records ``not_applicable`` when the
                         RD has no Unit Test Plan or its plan declares
                         that no unit tests are written.
- ``lock_contract``    — Hash the stub author's ``test-contract.md``,
                         record it and make the file read-only, or count a
                         failed authoring attempt (one retry at most).
- ``lock_e2e``         — Hash every ``e2e.md`` case into run-state
                         ``testing.e2e_lock`` and make the file read-only;
                         a recorded lock is returned, never replaced.
- ``e2e_lock_status``  — Report which locked cases changed, were added or
                         were removed since the lock.
- ``testing_plan``     — Render the track's current values into the deploy
                         and e2e instructions, check that each listed file's
                         source exists, and write ``testing/plan.json`` under
                         the run's temp directory.
- ``test_files``       — Copy the listed files into a worktree (``--place``)
                         and keep only those git ignores, or delete the
                         placed ones (``--remove``); records destinations only.
- ``test_pause``       — Open the environment pause (``--set``) or clear it
                         into ``testing.pauses`` with the user's reply
                         (``--clear resume|skip|cancel``); a skip records
                         ``test_status: not_run``. Status and phase stay.
- ``testing_state``    — Record the testing stage and step about to start
                         and refresh the heartbeat; the one in-phase writer of
                         a ``not_run`` verdict (``--test-status``).
- ``write_test_results`` — Validate the tester's results, re-check the
                         ``e2e.md`` lock, enforce the closing rule, assign
                         ``T-n`` ids, merge into ``e2e-results.json`` (or append
                         a rerun to ``review-reruns.json`` with ``--review``)
                         and rebuild ``evidence/index.json``; records tester
                         commits outside the declared test paths.
- ``rerun_set``        — Print a fix round's rerun set: every failing case,
                         every case sharing a fixed case's requirement and
                         every P0, in priority order. Writes nothing.
- ``pass_plan``        — Print what a testing pass replays from checked specs,
                         what it drives in batches and what it drives alone,
                         with the pass's evidence prefix. Writes nothing.
- ``validate_test_results`` — Validate an ``e2e-results.json`` or
                         ``review-reruns.json`` file; exits 1 when it is
                         invalid. The same validation backs every results write.
- ``scrub``            — Copy standard input to standard output with every
                         value of a sourced credentials file replaced by
                         ``[NAME]``. Prints the filtered stream, not a JSON
                         object; it exits 1, passing nothing through, when
                         the file cannot be read, holds anything but plain
                         assignments or was not sourced.
- ``base_checkout``    — Create ``trees/{project}-{id8}-base``, detached at the
                         merge-base of the base branch and the run's HEAD,
                         for QC's base rerun; ``--remove`` removes it. The
                         run's worktree is never touched.
- ``review_worktree``  — Create ``trees/{project}-{id8}-review``, detached at the
                         dev branch's tip, for review reruns; it works after
                         the run's own worktree is gone. ``--remove`` removes
                         it; the run's worktree and branch are never touched.
- ``write_findings``   — Validate a QC or triage stage input, assign ids,
                         route every item, derive the verdict and write
                         ``findings.json`` under its lock.
- ``render_findings``  — Print one QC or triage report section, rendered
                         from ``findings.json``, as markdown on stdout.
- ``contract_items``   — List the contract's disputes, uncovered stubs and a
                         changed contract, with review's titles; empty unless
                         a contract was locked.
- ``add_contract_decision`` — Upsert one contract checker's record into
                         ``findings.json`` as a ``contract`` decision.
- ``triage_outcomes``  — Record triage's per-item outcomes, move every open
                         triage item to an ``unresolved`` decision and derive
                         ``triage_status``.
- ``testing_outcomes`` — Record one fix round's commits, case findings and
                         fixer commits touching a declared test path in
                         ``e2e-results.json``, then the fixer's outcomes in
                         ``findings.json``.
- ``validate_findings``— Validate a ``findings.json`` file; exits 1 when it
                         is invalid. The same validation backs every write.
- ``record_outcomes``  — Record review's calls on findings, backlog proposals
                         and test-phase items, and the escapes it found:
                         ``F-n``/``B-n`` outcomes into ``findings.json``,
                         everything into ``run-metrics.json``.
- ``resolve_models``   — Resolve and validate the model tiers and
                         ``lens_waves`` from an explicit harness config;
                         writes nothing and exits 2 on any error.
- ``contract_gate``    — After Execute: check that every locked stub id is
                         tagged in a test added on the dev branch or
                         disputed, and that the contract hash still
                         matches; authorises at most one Execute
                         re-dispatch (``redispatch``). Never blocks.

There is no ``cleanup`` command: deleting a run goes through the gated
``cfab run cleanup``, which calls ``cmd_cleanup`` in process.

Every command is best-effort: errors are logged but the exit code is 0
unless the inputs themselves were invalid (argparse rejection). The
exceptions exit 2: ``resolve_models`` on any error, and ``bootstrap``,
``post_triage``, ``finalize``, ``fail`` and ``cancel`` given ``--client`` without
``--config`` (``config_required``, nothing written), and ``bootstrap`` given
unusable test flags, an unknown track or a track another active run holds. ``validate_findings``
and ``validate_test_results`` exit 1 when the file is invalid, and ``scrub``
exits 1 when it cannot filter. The orchestrator
drives the pipeline — bookkeeping never gates it.

Planning-store crossing: this package no
longer writes anything under ``planning/`` — the feature-dir report
mirror and the ``feature.json`` ``factory_runs[]``/``plans[].executed``
updates that ``post_qc``/``post_triage`` used to perform now go
EXCLUSIVELY through the ``cfab record-factory-run`` gateway verb (a
separate, precondition-enforcing, non-best-effort call the orchestrator
makes after this module's run-local writes finish). The
``feature_io.py`` module and the ``migrate_run`` command (the only
migration path for pre-relocation ``.factory/``-era runs, which are
already orphaned and unrecoverable) have been retired accordingly.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

from . import (contract, diff, e2e, findings, metrics, models, outcomes, passes, paths, phases, progress,
               reports, scrub, state, testing, usage)

logger = logging.getLogger("factory_bookkeeping")

PIPELINE_VERSION = "v2"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _setup_logging(verbose: bool = False) -> None:
    level = logging.DEBUG if verbose else logging.INFO
    logging.basicConfig(
        level=level,
        format="[%(levelname)s] %(name)s: %(message)s",
    )


def _emit_json(payload: dict) -> None:
    """Print a JSON status line to stdout (single line, no trailing
    newline beyond ``print``'s own)."""
    print(json.dumps(payload, default=str))


def _now_utc() -> str:
    return datetime.now(timezone.utc).isoformat()


def _supplied(**values) -> dict:
    """Keep only the values the caller actually has; None and "" are omitted so they never clobber."""
    return {key: value for key, value in values.items() if value is not None and value != ""}


def _progress_kwargs(run_id: str) -> dict:
    """R-D1 (d16-desktop-punch-list): best-effort ``progress.md`` parse,
    ready to splat into a ``state.update_run_state(run_id, **kwargs)``
    call. Returns ``{"requirements": [...]}`` when ``progress.md`` parsed
    (even to an empty list), or ``{}`` (nothing to splat -- the
    ``requirements`` kwarg is OMITTED, never passed as ``None``) when the
    file is missing/unreadable. Never raises -- a parse failure here must
    never block the phase-advance/heartbeat/QC write it's piggybacking on.
    """
    try:
        run_dir = paths.get_run_dir(run_id)
        parsed = progress.parse_progress_md(run_dir)
    except Exception as exc:  # noqa: BLE001 — best-effort
        logger.warning("_progress_kwargs: parse failed for %s: %s", run_id, exc)
        return {}
    return {"requirements": parsed} if parsed is not None else {}


def _config_required(args: argparse.Namespace, command: str) -> bool:
    """Refuse ``--client`` without ``--config``: a guessed config path would price a run from the wrong harness."""
    if getattr(args, "client", None) and not getattr(args, "config", None):
        _emit_json({"ok": False, "command": command, "error": "config_required"})
        return True
    return False


def _pricing_fields(measurement: dict) -> dict:
    record = measurement["usage"]
    return {"pricing": record.get("pricing"), "unpriced_models": list(record.get("unpriced_models") or [])}


def _measure_usage(args: argparse.Namespace, run_id: str, prior: dict) -> dict:
    """Capture and price the run's usage for a terminal write; bounded, and never raises.

    In-process callers such as ``cfab run cancel`` build their own Namespace
    without ``client``/``config``, so neither attribute may be assumed.
    """
    client = getattr(args, "client", None)
    try:
        started_at = prior.get("started_at") or getattr(args, "started_at", None)
        return usage.measure_run(client, run_id, started_at, getattr(args, "config", None))
    except Exception as exc:  # noqa: BLE001
        logger.warning("usage capture failed for %s: %s", run_id, exc)
        return {
            "usage": usage.empty_record(client, "adapter_error"),
            "phase_timings": {},
            "total_cost_usd": 0.0,
        }


def _cost_overrides(measurement: dict, legacy_total: float | None) -> dict:
    """A captured cost always wins; with an empty capture only the legacy flag may set the total."""
    overrides: dict = {"usage": usage.run_state_usage(measurement["usage"])}
    if measurement["usage"].get("status") == "captured":
        overrides["phase_timings"] = measurement["phase_timings"]
        overrides["total_cost_usd"] = measurement["total_cost_usd"]
    elif legacy_total is not None:
        overrides["total_cost_usd"] = legacy_total
    return overrides


def _write_metrics(run_id: str, status: str, overrides: dict, prior: dict, measurement: dict) -> list:
    """Write run-metrics.json from the terminal state; returns the disputes it recorded."""
    disputes: list = []
    try:
        disputes = progress.parse_disputes(paths.get_run_dir(run_id))
        # A failed terminal write leaves the pre-terminal file on disk, so the overrides always win.
        final_state = {**(state.read_run_state(run_id) or prior), **overrides}
        metrics.write_run_metrics(
            run_id,
            status=status,
            run_state=final_state,
            usage_record=measurement["usage"],
            disputes=disputes,
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("run-metrics.json not written for %s: %s", run_id, exc)
    return disputes


def _deploy_commit(deploy_json: Path | None = None) -> str | None:
    """The deployed commit, ``-dirty`` when flagged; None in a source checkout or when the file is unusable."""
    path = deploy_json or paths.get_deploy_json_path()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    commit = data.get("commit") if isinstance(data, dict) else None
    if not isinstance(commit, str) or not commit:
        return None
    return f"{commit}-dirty" if data.get("dirty") is True else commit


def _bootstrap_fields(args: argparse.Namespace, resolution: dict | None) -> dict:
    fields = {
        "pipeline_version": PIPELINE_VERSION,
        "deploy_commit": _deploy_commit(),
        "epic_slug": args.epic_slug,
        "feature_slug": args.feature_slug,
        "rd_slug": args.rd_slug,
    }
    if resolution is not None:
        fields["models"] = models.models_record(resolution)
    session = _session_field()
    if session:
        fields["session"] = session
    return fields


_SESSION_ID = re.compile(r"[0-9a-f]{16}")
# The variable in which each agent names the conversation to the commands it runs.
_CONVERSATION_VARIABLES = {"claude": "CLAUDE_CODE_SESSION_ID", "agy": "ANTIGRAVITY_CONVERSATION_ID"}
_NOTE_LIMIT = 2


def _session_field() -> dict:
    """The agent session that started the run, as far as the environment names it."""
    session = {}
    if _SESSION_ID.fullmatch(os.environ.get("CFAB_SESSION_ID") or ""):
        session["id"] = os.environ["CFAB_SESSION_ID"]
    for agent, variable in _CONVERSATION_VARIABLES.items():
        if os.environ.get(variable):
            return {**session, "agent": agent, "conversation_id": os.environ[variable]}
    return session


def _note_run(run_id: str, epic: str | None, feature: str | None) -> None:
    """Let the session's own record name the run. Best effort: no answer waits longer than the limit for it."""
    # A frozen program is no interpreter's child, and its verb table links the run instead.
    if getattr(sys, "frozen", False) or not _session_field():
        return
    data = os.environ.get("XDG_DATA_HOME") or os.path.join(os.path.expanduser("~"), ".local", "share")
    runtime = Path(data) / "cfab" / "sessions"
    try:
        if not (runtime / "run.py").is_file():
            return
        interpreter = (runtime / "interpreter").read_text(encoding="utf-8").strip()
        command = [interpreter, "-I", "-S", str(runtime / "run.py"), "note-run", "--run-id", run_id]
        command += [part for name, value in (("--epic", epic), ("--feature", feature)) if value
                    for part in (name, value)]
        subprocess.run(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       timeout=_NOTE_LIMIT, check=False)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        logger.info("the session was not told about the run: %s", exc)


def _work_of(run_id: str) -> tuple[str | None, str | None]:
    """The epic and the feature a run was started for; a state file that cannot be read names none."""
    try:
        found = state.read_run_state(run_id) or {}
    except Exception as exc:  # noqa: BLE001
        logger.info("the work of the run is not known: %s", exc)
        return None, None
    epic, feature = (found.get(key) for key in ("epic_slug", "feature_slug"))
    return (epic if isinstance(epic, str) else None), (feature if isinstance(feature, str) else None)


def _ensure_worktree(
    project_root: Path,
    worktree_path: Path,
    base_branch: str,
    dev_branch: str,
) -> None:
    """Create a git worktree at ``worktree_path`` on ``dev_branch``.

    No-op if the worktree directory already exists. Uses ``git worktree
    add -B {dev} {worktree} {base}`` to create OR reset the dev branch.
    Errors are logged but not raised — the orchestrator may have
    pre-created the worktree.
    """
    if worktree_path.exists():
        logger.info("worktree already exists at %s", worktree_path)
        return

    worktree_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        "git",
        "worktree",
        "add",
        "-B",
        dev_branch,
        str(worktree_path),
        base_branch,
    ]
    try:
        subprocess.run(
            cmd,
            cwd=str(project_root),
            check=True,
            capture_output=True,
            text=True,
            timeout=60,
        )
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired, OSError) as exc:
        stderr = getattr(exc, "stderr", "")
        logger.warning(
            "git worktree add failed (cwd=%s): %s\n%s",
            project_root,
            exc,
            stderr,
        )


def _remove_worktree(
    project_root: Path,
    worktree_path: Path,
) -> tuple[bool, str]:
    """Remove a git worktree, preserving the branch in the main repo.

    Tries ``git worktree remove --force`` first; falls back to a manual
    directory delete if the git command refuses (e.g. the worktree was
    already partially removed). ``git worktree prune`` is issued ONLY
    once ``worktree_path`` is verified gone from disk — never a blanket
    prune while the target still exists, since that can silently drop
    OTHER live worktree registrations under the same parent repo (R6).
    Both paths are canonicalized (``.expanduser().resolve()``) before
    any git operation, per the path-canonicalization contract shared
    with R1's report-mirror matching and the branch-lib switch guard.

    Best-effort — callers should log but not abort on failure.
    """
    project_root = Path(project_root).expanduser().resolve()
    worktree_path = Path(worktree_path).expanduser().resolve()

    try:
        subprocess.run(
            ["git", "worktree", "remove", "--force", str(worktree_path)],
            cwd=str(project_root),
            check=True,
            capture_output=True,
            text=True,
            timeout=60,
        )
        return True, f"worktree removed: {worktree_path}"
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired, OSError):
        pass

    try:
        if worktree_path.exists():
            shutil.rmtree(worktree_path)
    except Exception as exc:  # noqa: BLE001
        return False, f"worktree removal failed: {exc}"

    if worktree_path.exists():
        # The target is still on disk after our best attempt — never
        # issue a blanket `git worktree prune` in this state.
        return False, f"worktree removal failed: path still exists after rmtree: {worktree_path}"

    try:
        subprocess.run(
            ["git", "worktree", "prune"],
            cwd=str(project_root),
            capture_output=True,
            text=True,
            timeout=30,
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "worktree prune failed (non-fatal, target already removed): %s", exc
        )

    return True, f"worktree force-cleaned: {worktree_path}"


class GitError(Exception):
    """A git command failed; the message carries its stderr."""


def _git(cwd: Path, *args: str) -> str:
    try:
        proc = subprocess.run(["git", *args], cwd=str(cwd), capture_output=True, text=True, timeout=120)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise GitError(f"git {' '.join(args)}: {exc}") from exc
    if proc.returncode != 0:
        raise GitError(f"git {' '.join(args)}: {proc.stderr.strip() or proc.returncode}")
    return proc.stdout.strip()


# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------


def _bootstrap_refusal(error: str, message: str, **details) -> int:
    _emit_json({"ok": False, "command": "bootstrap", "error": error, "message": message, **details})
    return 2


def _test_selection(args: argparse.Namespace) -> tuple[dict, dict | None]:
    """The run-state test fields the launch choice records, or a refusal payload when the flags are unusable."""
    if args.test_track is not None:
        if args.test_reason is not None:
            return {}, {"error": "invalid_test_flags", "message": "--test-reason needs --test-status, not --test-track"}
        if not args.test_config_file:
            return {}, {"error": "test_config_file_required", "message": "--test-track requires --test-config-file"}
        config = testing.load_test_config(args.test_config_file)
        if config is None:
            return {}, {"error": "test_config_unreadable", "message": "the --test-config-file could not be read as a JSON object"}
        track = testing.find_track(config, args.test_track)
        if track is None:
            return {}, {
                "error": "unknown_track",
                "message": f"track {args.test_track} is not in the test config",
                "track_id": args.test_track,
                "available": testing.track_ids(config),
            }
        return {"test_track": track}, None
    orphans = [flag for flag, value in (
        ("--test-config-file", args.test_config_file),
        ("--allow-taken-track", args.allow_taken_track),
    ) if value]
    if args.test_status is None and args.test_reason is not None:
        orphans.append("--test-reason")
    if orphans:
        return {}, {"error": "invalid_test_flags", "message": f"{', '.join(orphans)} needs its own flag group"}
    if args.test_status is not None and not (args.test_reason or "").strip():
        return {}, {"error": "test_reason_required", "message": "--test-status needs a non-empty --test-reason"}
    if args.test_status is not None:
        return {"test_status": args.test_status, "test_status_reason": args.test_reason}, None
    return {}, None


def cmd_bootstrap(args: argparse.Namespace) -> int:
    """Initialize a new CLI run: create worktree, write project.json + run-state.json.

    project.json is written to ~/.cfab/factory/runs/{run_id}/project.json
    (not to {worktree}/.factory/). The worktree itself is still created via
    git worktree add.

    ``--client``/``--config`` and the test flags are validated before any side
    effect: on an error it exits 2 with no worktree and no run dir.
    """
    if _config_required(args, "bootstrap"):
        return 2
    resolution = None
    if args.client:
        resolution = models.resolve_models(args.client, args.config)
        if not resolution["ok"]:
            _emit_json({
                "ok": False,
                "command": "bootstrap",
                "error": "invalid_models",
                "errors": resolution["errors"],
                "warnings": resolution["warnings"],
            })
            return 2
    test_fields, refusal = _test_selection(args)
    if refusal is not None:
        return _bootstrap_refusal(**refusal)

    run_id = args.run_id or str(uuid.uuid4())
    track = test_fields.get("test_track")
    if track is None:
        return _bootstrap_run(args, resolution, run_id, test_fields)
    # Held from the hold check until test_track is in run-state, worktree creation included,
    # so two racing bootstraps cannot both take one track; an exception releases it with
    # nothing recorded.
    with testing.tracks_lock() as acquired:
        if not acquired:
            return _bootstrap_refusal("tracks_lock_timeout", "another bootstrap held the tracks lock too long")
        holder = next(
            (held for held in testing.tracks_in_use(args.project_name, exclude_run=run_id)
             if held["track_id"] == track["id"]),
            None,
        )
        if holder is not None and not args.allow_taken_track:
            paused = ", paused" if holder["paused"] else ""
            return _bootstrap_refusal(
                "track_taken",
                f"track {track['id']} is held by run {holder['run_id']} ({holder['status']}{paused})",
                holder=holder,
            )
        return _bootstrap_run(args, resolution, run_id, test_fields)


def _bootstrap_run(args: argparse.Namespace, resolution: dict | None, run_id: str, test_fields: dict) -> int:
    project_root = Path(args.project_root).expanduser().resolve()
    project_name = args.project_name
    plan_path = str(Path(args.plan_path).expanduser().resolve())
    base_branch = args.base_branch
    dev_branch = args.dev_branch
    model = args.model
    pid = args.pid
    rd_path = args.rd_path
    requirement_count = args.requirement_count

    worktree_path = paths.get_worktree_path(project_name, run_id)

    _ensure_worktree(project_root, worktree_path, base_branch, dev_branch)

    # Write project.json to ~/.cfab/factory/runs/{run_id}/project.json
    try:
        phases.write_project_json(
            run_id,
            worktree_path=worktree_path,
            project_name=project_name,
            project_root=str(project_root),
            plan_path=plan_path,
            base_branch=base_branch,
            dev_branch=dev_branch,
            phase="initialized",
            requirement_count=requirement_count or 0,
            rd_path=rd_path,
        )
    except Exception as exc:  # noqa: BLE001 — best-effort
        logger.warning("bootstrap: write_project_json failed: %s", exc)

    # Write initial run-state.json. Recipe A: status starts as a
    # placeholder (the orchestrator MUST overwrite this with a terminal
    # status before exiting). However, the watcher needs SOMETHING on
    # disk to detect the run — we write status="running" here as the
    # ONLY exception, then the terminal write replaces it at exit.
    # Without this single transient write, the watcher cannot make the
    # card appear within ~3s.
    started_at = _now_utc()
    try:
        state.write_run_state(
            run_id,
            status="running",
            phase="initialized",
            project_name=project_name,
            project_root=str(project_root),
            worktree_path=str(worktree_path),
            plan_path=plan_path,
            base_branch=base_branch,
            dev_branch=dev_branch,
            started_at=started_at,
            completed_at=None,
            model=model,
            pid=pid,
            last_seq=0,
            source="cli",
            last_heartbeat_at=started_at,
            additive_fields={**_bootstrap_fields(args, resolution), **test_fields},
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("bootstrap: write_run_state failed: %s", exc)

    _note_run(run_id, args.epic_slug, args.feature_slug)
    _emit_json({
        "ok": True,
        "command": "bootstrap",
        "run_id": run_id,
        "worktree_path": str(worktree_path),
        "started_at": started_at,
    })
    return 0


def cmd_advance_phase(args: argparse.Namespace) -> int:
    """Update project.json phase + refresh run-state.json heartbeat.

    Uses --run-id as the project.json anchor (reads from
    ~/.cfab/factory/runs/{run_id}/project.json).
    """
    new_phase = args.phase
    run_id = args.run_id

    try:
        phases.advance_phase(run_id, new_phase=new_phase)
    except phases.InvalidPhaseError as exc:
        # Invalid phase is the ONE error we surface as a non-zero exit
        # so the orchestrator can react to programmer mistakes.
        logger.error("advance_phase: %s", exc)
        _emit_json({"ok": False, "command": "advance_phase", "error": str(exc)})
        return 2
    except Exception as exc:  # noqa: BLE001
        logger.warning("advance_phase: project.json update failed: %s", exc)

    try:
        state.update_run_state(
            run_id,
            phase=new_phase,
            last_heartbeat_at=_now_utc(),
            # R-D1 (d16-desktop-punch-list): mirrors progress.md's
            # per-requirement checkpoints in at every phase advance --
            # best-effort, omitted entirely (never `None`) on a parse miss.
            **_progress_kwargs(run_id),
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("advance_phase: run-state.json update failed: %s", exc)

    _emit_json({
        "ok": True,
        "command": "advance_phase",
        "run_id": run_id,
        "phase": new_phase,
    })
    return 0


def cmd_heartbeat(args: argparse.Namespace) -> int:
    """Refresh ``last_heartbeat_at`` on run-state.json without other changes.

    R-D1 (d16-desktop-punch-list): also mirrors progress.md's
    per-requirement checkpoints in -- this is the highest-value call site
    for LIVE requirement progress, since a single long ``executing`` phase
    (factory-execute working through 20+ requirements) is refreshed by
    repeated heartbeats, not by ``advance_phase`` (which only fires at
    phase BOUNDARIES).
    """
    run_id = args.run_id
    try:
        state.update_run_state(
            run_id,
            last_heartbeat_at=_now_utc(),
            **_progress_kwargs(run_id),
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("heartbeat: %s", exc)
    _emit_json({"ok": True, "command": "heartbeat", "run_id": run_id})
    return 0


def cmd_post_qc(args: argparse.Namespace) -> int:
    """Parse qc-report.md verdict (already in run-dir), patch project.json.

    When ``findings.json`` is present and its ``qc.qc_status`` differs from the
    heading, ``qc_verdict_mismatch`` is recorded in run-state; neither file is edited.

    ``--plan-path`` remains accepted (and required) for CLI-signature
    compatibility with the current orchestrator, which still passes it,
    but it is no longer read here: the feature-dir mirror + `feature.json`
    update now go through the ``cfab record-factory-run`` gateway verb
    (execution-gateway-surface R5) instead of this run-local command.
    """
    run_id = args.run_id

    run_dir = paths.get_run_dir(run_id)
    qc_src = run_dir / "qc-report.md"
    verdict = reports.parse_verdict_heading(
        qc_src, allowed_values=("clean", "warnings", "blockers")
    )

    if verdict is not None:
        try:
            phases.update_project_json_fields(
                run_id, qcStatus=verdict
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("post_qc: project.json patch failed: %s", exc)
    mismatch_kwargs = _qc_verdict_mismatch(run_id, verdict)

    # Heartbeat run-state.json with the new qc_status field if present --
    # also mirrors progress.md's per-requirement checkpoints in (R-D1,
    # d16-desktop-punch-list), same as advance_phase/heartbeat.
    try:
        progress_kwargs = _progress_kwargs(run_id)
        if verdict is not None:
            state.update_run_state(
                run_id,
                qc_status=verdict,
                last_heartbeat_at=_now_utc(),
                **progress_kwargs,
                **mismatch_kwargs,
            )
        else:
            state.update_run_state(run_id, last_heartbeat_at=_now_utc(), **progress_kwargs, **mismatch_kwargs)
    except Exception as exc:  # noqa: BLE001
        logger.warning("post_qc: run-state.json update failed: %s", exc)

    _emit_json({
        "ok": True,
        "command": "post_qc",
        "run_id": run_id,
        "qc_status": verdict,
    })
    return 0


def _qc_verdict_mismatch(run_id: str, verdict: str | None) -> dict:
    """Diagnose a report heading that disagrees with findings.json; neither file is ever edited."""
    derived = findings.read_qc_status(findings.findings_path(run_id))
    if derived is not None and derived != verdict:
        return {"qc_verdict_mismatch": {"report": verdict, "findings": derived}}
    prior = state.read_run_state(run_id) or {}
    return {"qc_verdict_mismatch": None} if prior.get("qc_verdict_mismatch") else {}


def cmd_post_triage(args: argparse.Namespace) -> int:
    """Finalize the run: generate diff, write terminal run-state.json, advance project.json, remove the worktree.

    With ``--defer-finalize`` it only records the verdicts and moves the run to the testing phase; ``finalize``
    does the rest. ``--plan-slug`` stays required for CLI compatibility but is unread: the feature-dir mirror
    and the ``feature.json`` updates go through ``cfab record-factory-run``.
    """
    if _config_required(args, "post_triage"):
        return 2
    if getattr(args, "defer_finalize", False):
        return _defer_finalize(args)
    return _finalize_run(args, "post_triage")


def cmd_finalize(args: argparse.Namespace) -> int:
    """Finish a run after its testing phase: today's post_triage plus the test verdict, report and outcomes."""
    if _config_required(args, "finalize"):
        return 2
    return _finalize_run(args, "finalize")


def _report_verdicts(run_dir: Path) -> tuple[str | None, str | None]:
    triage_verdict = reports.parse_verdict_heading(
        run_dir / "triage-report.md", allowed_values=("clean", "partial", "unresolved")
    )
    qc_verdict = reports.parse_verdict_heading(
        run_dir / "qc-report.md", allowed_values=("clean", "warnings", "blockers")
    )
    return triage_verdict, qc_verdict


def _defer_finalize(args: argparse.Namespace) -> int:
    """Record the verdicts and enter the testing phase in one call, so an interruption cannot resume into triage."""
    run_id = args.run_id
    run_dir = paths.get_run_dir(run_id)
    triage_verdict, qc_verdict = _report_verdicts(run_dir)
    manual_test_count = reports.count_manual_tests(run_dir / "e2e.md")

    if triage_verdict is not None:
        try:
            phases.update_project_json_fields(run_id, triageStatus=triage_verdict)
        except Exception as exc:  # noqa: BLE001
            logger.warning("post_triage: triageStatus patch failed: %s", exc)
    try:
        phases.advance_phase(run_id, new_phase="testing")
    except Exception as exc:  # noqa: BLE001
        logger.warning("post_triage: advance_phase failed: %s", exc)

    fields = {
        **_supplied(qc_status=qc_verdict, triage_status=triage_verdict),
        "phase": "testing",
        "last_heartbeat_at": _now_utc(),
        **_progress_kwargs(run_id),
    }

    def enter_testing(data: dict) -> None:
        section = data.get("testing")
        data.update(fields, testing={**(section if isinstance(section, dict) else {}), "status": "pending"})

    try:
        state.update_run_state(run_id, mutate=enter_testing)
    except Exception as exc:  # noqa: BLE001
        logger.warning("post_triage: run-state.json update failed: %s", exc)

    _emit_json({
        "ok": True,
        "command": "post_triage",
        "deferred": True,
        "qc_status": qc_verdict,
        "triage_status": triage_verdict,
        "manual_test_count": manual_test_count,
    })
    return 0


def _finalize_testing(run_id: str, worktree_path: Path) -> dict:
    """Settle the test verdict, report and lock, remove listed files still placed, and record factory-side outcomes."""
    try:
        settled = testing.finalize_results(run_id)
    except Exception as exc:  # noqa: BLE001
        logger.warning("finalize: settling e2e-results.json failed: %s", exc)
        status, reason = testing.derive_test_status(state.read_run_state(run_id), None)
        settled = {"ok": False, "test_status": status, "test_status_reason": reason, "results": None, "errors": []}
    if not settled["ok"]:
        logger.warning("finalize: e2e-results.json left unsettled: %s", settled["errors"])
    if testing.placed_files(state.read_run_state(run_id)):
        try:
            testing.remove_files(run_id, worktree=str(worktree_path))
        except Exception as exc:  # noqa: BLE001
            logger.warning("finalize: removing placed test files failed: %s", type(exc).__name__)
    try:
        recorded = outcomes.write_factory_outcomes(run_id)
        if not recorded["ok"]:
            logger.warning("finalize: finding outcomes not recorded: %s", recorded["errors"])
    except Exception as exc:  # noqa: BLE001
        logger.warning("finalize: finding outcomes not recorded: %s", exc)
    return settled


def _testing_terminal_fields(prior: dict, settled: dict, completed_at: str) -> dict:
    found = prior.get("testing")
    section: dict = found if isinstance(found, dict) else {}
    rounds_used = testing.testing_summary(prior, settled["results"], 0.0)["rounds_used"]
    return {
        "test_status": settled["test_status"],
        "test_status_reason": settled["test_status_reason"],
        "testing": {**section, "status": "done", "step": "done", "rounds_used": rounds_used,
                    "ended_at": section.get("ended_at") or completed_at},
    }


def _finalize_run(args: argparse.Namespace, command: str) -> int:
    """The shared terminal body of post_triage and finalize; only finalize settles the testing phase."""
    worktree_path = Path(args.worktree_path).expanduser()
    run_id = args.run_id
    plan_path = args.plan_path
    project_root = Path(args.project_root).expanduser()
    base_branch = args.base_branch
    dev_branch = args.dev_branch
    started_at = args.started_at
    model = args.model
    project_name = args.project_name
    pid = args.pid
    triage_cap_reason = args.triage_cap_reason

    run_dir = paths.get_run_dir(run_id)
    triage_verdict, qc_verdict = _report_verdicts(run_dir)
    manual_test_count = reports.count_manual_tests(run_dir / "e2e.md")
    finalizing = command == "finalize"
    settled = _finalize_testing(run_id, worktree_path) if finalizing else {}

    # Generate DIFF.md + diff.html (run-dir only — no feature-dir mirror).
    diff.generate_diff_artifacts(
        run_id,
        project_root=project_root,
        base_branch=base_branch,
        dev_branch=dev_branch,
        run_dir=run_dir,
    )

    # Advance project.json to "complete" and record triageStatus.
    try:
        phases.advance_phase(run_id, new_phase="complete")
    except Exception as exc:  # noqa: BLE001
        logger.warning("%s: advance_phase failed: %s", command, exc)

    if triage_verdict is not None:
        try:
            phases.update_project_json_fields(
                run_id, triageStatus=triage_verdict
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "%s: triageStatus patch failed: %s", command, exc
            )

    prior = state.read_run_state(run_id) or {}
    measurement = _measure_usage(args, run_id, prior)
    cost_overrides = _cost_overrides(measurement, args.total_cost_usd)

    # status=completed even when triage is unresolved: status is the run
    # lifecycle, triage_status carries the finding result.
    completed_at = _now_utc()
    progress_kwargs = _progress_kwargs(run_id)
    overrides = {
        "status": "completed",
        "phase": "complete",
        "completed_at": completed_at,
        "last_heartbeat_at": completed_at,
        "source": "cli",
        **_supplied(
            project_name=project_name,
            project_root=str(project_root) if args.project_root else None,
            worktree_path=str(worktree_path) if args.worktree_path else None,
            plan_path=plan_path,
            base_branch=base_branch,
            dev_branch=dev_branch,
            started_at=started_at,
            model=model,
            pid=pid,
            qc_status=qc_verdict,
            triage_status=triage_verdict,
        ),
        **progress_kwargs,
        **cost_overrides,
        **(_testing_terminal_fields(prior, settled, completed_at) if finalizing else {}),
    }
    fallback = dict(
        status="completed",
        phase="complete",
        project_name=project_name,
        project_root=str(project_root),
        worktree_path=str(worktree_path),
        plan_path=plan_path,
        base_branch=base_branch,
        dev_branch=dev_branch,
        started_at=started_at,
        completed_at=completed_at,
        model=model,
        total_cost_usd=cost_overrides.get("total_cost_usd", 0.0),
        pid=pid,
        last_seq=0,
        qc_status=qc_verdict,
        triage_status=triage_verdict,
        phase_timings=cost_overrides.get("phase_timings"),
        source="cli",
        last_heartbeat_at=completed_at,
        **progress_kwargs,
    )
    try:
        state.finalize_run_state(run_id, overrides=overrides, fallback=fallback)
    except Exception as exc:  # noqa: BLE001
        logger.warning("%s: terminal run-state write failed: %s", command, exc)

    # Before the worktree goes: the orchestrator's record-factory-run call
    # mirrors this file and must find it on disk.
    disputes = _write_metrics(run_id, "completed", overrides, prior, measurement)
    testing_cost = float((measurement["phase_timings"].get("testing") or {}).get("cost_usd", 0.0))
    if finalizing:
        try:
            metrics.merge_run_metrics(run_id, {
                "test_status": settled["test_status"],
                "test_status_reason": settled["test_status_reason"],
                "testing": testing.testing_summary(prior, settled["results"], testing_cost),
            })
        except Exception as exc:  # noqa: BLE001
            logger.warning("finalize: run-metrics.json testing keys not written: %s", exc)

    # Remove the worktree (branch preserved). Best-effort: a leftover
    # worktree never blocks completion — the run is already terminal.
    worktree_removed = False
    worktree_removal_message: str | None = None
    try:
        worktree_removed, worktree_removal_message = _remove_worktree(
            project_root, worktree_path
        )
        if not worktree_removed:
            logger.warning("%s: %s", command, worktree_removal_message)
    except Exception as exc:  # noqa: BLE001
        worktree_removal_message = f"worktree removal error: {exc}"
        logger.warning("%s: %s", command, worktree_removal_message)

    payload = {
        "ok": True,
        "command": command,
        "run_id": run_id,
        "qc_status": qc_verdict,
        "triage_status": triage_verdict,
        "manual_test_count": manual_test_count,
        "completed_at": completed_at,
        "triage_cap_reason": triage_cap_reason,
        "worktree_removed": worktree_removed,
        "worktree_removal_message": worktree_removal_message,
        "total_cost_usd": overrides.get("total_cost_usd", prior.get("total_cost_usd", 0.0)),
        "usage_status": measurement["usage"].get("status"),
        **_pricing_fields(measurement),
        "dispute_count": len(disputes),
    }
    if finalizing:
        payload.update(test_status=settled["test_status"], test_status_reason=settled["test_status_reason"],
                       testing_cost_usd=testing_cost)
    _emit_json(payload)
    return 0


def _write_terminal_state(
    *,
    args: argparse.Namespace,
    status: str,
    command: str,
) -> int:
    """Shared body for cmd_fail and cmd_cancel.

    Removes the run's worktree best-effort (a git failure still exits 0) unless
    ``--keep-worktree`` is set or the worktree/project-root paths are empty.
    Listed test files still placed are removed first, so a kept worktree holds none.
    """
    if _config_required(args, command):
        return 2
    run_id = args.run_id
    completed_at = _now_utc()

    # The orchestrator's fail/cancel calls omit --worktree-path, so the
    # paths needed for worktree removal come from the prior run-state.
    prior = state.read_run_state(run_id) or {}
    project_root = args.project_root or (prior.get("project_root") or "")
    worktree_path = args.worktree_path or (prior.get("worktree_path") or "")
    measurement = _measure_usage(args, run_id, prior)
    cost_overrides = _cost_overrides(measurement, None)

    overrides = {
        "status": status,
        "completed_at": completed_at,
        "last_heartbeat_at": completed_at,
        "source": "cli",
        **_supplied(
            phase=args.phase,
            project_name=args.project_name,
            project_root=args.project_root,
            worktree_path=args.worktree_path,
            plan_path=args.plan_path,
            base_branch=args.base_branch,
            dev_branch=args.dev_branch,
            started_at=args.started_at,
            model=args.model,
            pid=args.pid,
        ),
        **cost_overrides,
    }
    fallback = dict(
        status=status,
        phase=args.phase or "executing",
        project_name=args.project_name or "",
        project_root=project_root,
        worktree_path=worktree_path,
        plan_path=args.plan_path or "",
        base_branch=args.base_branch or "",
        dev_branch=args.dev_branch or "",
        started_at=args.started_at or completed_at,
        completed_at=completed_at,
        model=args.model,
        total_cost_usd=cost_overrides.get("total_cost_usd", 0.0),
        pid=args.pid,
        last_seq=0,
        phase_timings=cost_overrides.get("phase_timings"),
        source="cli",
        last_heartbeat_at=completed_at,
    )
    if testing.placed_files(prior) and worktree_path:
        try:
            testing.remove_files(run_id, worktree=worktree_path)
        except Exception as exc:  # noqa: BLE001
            logger.warning("%s: removing placed test files failed: %s", status, type(exc).__name__)
    try:
        state.finalize_run_state(run_id, overrides=overrides, fallback=fallback)
    except Exception as exc:  # noqa: BLE001
        logger.warning("write terminal state (%s) failed: %s", status, exc)

    _write_metrics(run_id, status, overrides, prior, measurement)

    worktree_removed = False
    worktree_removal_message: str | None = None
    keep_worktree = getattr(args, "keep_worktree", False)
    if not keep_worktree and project_root and worktree_path:
        try:
            worktree_removed, worktree_removal_message = _remove_worktree(
                Path(project_root), Path(worktree_path)
            )
            if not worktree_removed:
                logger.warning("%s: %s", status, worktree_removal_message)
        except Exception as exc:  # noqa: BLE001
            worktree_removal_message = f"worktree removal error: {exc}"
            logger.warning("%s: %s", status, worktree_removal_message)

    _emit_json({
        "ok": True,
        "command": status,
        "run_id": run_id,
        "completed_at": completed_at,
        "worktree_removed": worktree_removed,
        "worktree_removal_message": worktree_removal_message,
        **_pricing_fields(measurement),
    })
    return 0


def cmd_fail(args: argparse.Namespace) -> int:
    """Write terminal status=failed."""
    return _write_terminal_state(args=args, status="failed", command="fail")


def cmd_cancel(args: argparse.Namespace) -> int:
    """Write terminal status=cancelled (SIGINT handler)."""
    return _write_terminal_state(args=args, status="cancelled", command="cancel")


def cmd_status(args: argparse.Namespace) -> int:
    """Print a one-line status JSON for a run id."""
    run_state_path = paths.get_run_state_path(args.run_id)
    if not run_state_path.exists():
        _emit_json({
            "ok": False,
            "command": "status",
            "error": "not_found",
            "run_id": args.run_id,
        })
        return 0
    try:
        with open(run_state_path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, json.JSONDecodeError) as exc:
        _emit_json({
            "ok": False,
            "command": "status",
            "error": str(exc),
            "run_id": args.run_id,
        })
        return 0
    _emit_json({"ok": True, "command": "status", "state": data})
    return 0


_SAFE_RUN_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")


def _read_state_file(run_id: str) -> dict:
    try:
        with open(paths.get_run_state_path(run_id), "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, json.JSONDecodeError) as exc:
        logger.warning("cleanup: failed to read run-state.json: %s", exc)
        return {}
    return data if isinstance(data, dict) else {}


def cmd_cleanup(args: argparse.Namespace) -> int:
    """Remove the per-run directory, the review worktree, the run's /tmp folder and (best-effort) the run's worktree.

    Only the gated ``cfab run cleanup`` calls it. Everything is recovered from ``run-state.json`` before the run
    dir goes, since that file holds the only record of the worktrees and the placed listed files.
    """
    if not _SAFE_RUN_ID.fullmatch(str(args.run_id)) or ".." in str(args.run_id):
        _emit_json({"ok": False, "command": "cleanup", "run_id": args.run_id, "error": "invalid_run_id",
                    "removed": False})
        return 0
    run_dir = paths.get_run_dir(args.run_id)
    keep_worktree = getattr(args, "keep_worktree", False)
    run_state = _read_state_file(args.run_id) if paths.get_run_state_path(args.run_id).exists() else {}
    project_root_str = run_state.get("project_root") or ""
    worktree_path_str = run_state.get("worktree_path") or ""

    worktree_removed = False
    worktree_removal_message: str | None = None
    if not keep_worktree and worktree_path_str and project_root_str:
        worktree_removed, worktree_removal_message = _remove_worktree(
            Path(project_root_str), Path(worktree_path_str)
        )
        if not worktree_removed:
            logger.warning("cleanup: %s", worktree_removal_message)

    review_worktree_removed = False
    review: Path | None = None
    if run_state.get("project_name") and project_root_str:
        review = paths.get_review_worktree_path(run_state["project_name"], args.run_id)
        if review.exists():
            review_worktree_removed, message = _remove_worktree(Path(project_root_str), review)
            if not review_worktree_removed:
                logger.warning("cleanup: %s", message)

    placed = testing.placed_files(run_state)
    surviving = [tree for tree in (Path(worktree_path_str) if worktree_path_str else None, review)
                 if tree is not None and tree.is_dir()]
    for tree in surviving if placed else []:
        testing.remove_placed(tree, placed)

    # A read-only file blocks rmtree on some platforms.
    for locked_path in (paths.get_test_contract_path(args.run_id), paths.get_e2e_path(args.run_id)):
        if locked_path.exists():
            contract.make_writable(locked_path)

    removed = False
    if run_dir.exists():
        try:
            shutil.rmtree(run_dir)
            removed = True
        except OSError as exc:
            logger.warning("cleanup: failed to remove %s: %s", run_dir, exc)
    tmp_dir = paths.get_factory_tmp_dir(args.run_id)
    if tmp_dir.exists():
        shutil.rmtree(tmp_dir, ignore_errors=True)
    _emit_json({
        "ok": True,
        "command": "cleanup",
        "run_id": args.run_id,
        "removed": removed,
        "worktree_removed": worktree_removed,
        "worktree_removal_message": worktree_removal_message,
        "review_worktree_removed": review_worktree_removed,
        "tmp_removed": not tmp_dir.exists(),
    })
    return 0


def cmd_contract_status(args: argparse.Namespace) -> int:
    """Tell the orchestrator whether to dispatch the stub author or go straight to Execute."""
    payload = {"ok": True, "command": "contract_status", "run_id": args.run_id}
    try:
        payload.update(contract.contract_status(args.run_id))
    except Exception as exc:  # noqa: BLE001
        logger.warning("contract_status: %s", exc)
        payload.update(
            applicable=False,
            status=None,
            reason=type(exc).__name__,
            action="execute",
            test_contract="none",
        )
    _emit_json(payload)
    return 0


def cmd_lock_contract(args: argparse.Namespace) -> int:
    """Lock the contract the stub author just wrote, or authorise its single retry."""
    payload = {"ok": True, "command": "lock_contract", "run_id": args.run_id}
    try:
        payload.update(contract.lock_contract(args.run_id))
    except Exception as exc:  # noqa: BLE001
        logger.warning("lock_contract: %s", exc)
        payload.update(
            locked=False,
            reason=type(exc).__name__,
            stub_count=0,
            action="execute",
            test_contract="none",
        )
    _emit_json(payload)
    return 0


def cmd_tracks_in_use(args: argparse.Namespace) -> int:
    """List the project's tracks held by non-terminal runs, paused runs included."""
    payload = {"ok": True, "command": "tracks_in_use", "project_name": args.project_name}
    try:
        payload["held"] = testing.tracks_in_use(args.project_name, exclude_run=args.exclude_run)
    except Exception as exc:  # noqa: BLE001
        logger.warning("tracks_in_use: %s", exc)
        payload.update(ok=False, held=[], error=type(exc).__name__)
    _emit_json(payload)
    return 0


def cmd_lock_e2e(args: argparse.Namespace) -> int:
    """Hash and freeze e2e.md at the start of the testing phase."""
    payload = {"ok": True, "command": "lock_e2e", "run_id": args.run_id}
    try:
        payload.update(e2e.lock_e2e(args.run_id))
    except Exception as exc:  # noqa: BLE001
        logger.warning("lock_e2e: %s", exc)
        payload.update(locked=False, reason=type(exc).__name__, cases=[])
    _emit_json(payload)
    return 0


def cmd_e2e_lock_status(args: argparse.Namespace) -> int:
    """Report which locked cases changed, appeared or vanished since the lock."""
    payload = {"ok": True, "command": "e2e_lock_status", "run_id": args.run_id}
    try:
        payload.update(e2e.e2e_lock_status(args.run_id))
    except Exception as exc:  # noqa: BLE001
        logger.warning("e2e_lock_status: %s", exc)
        payload.update(intact=None, changed=[], added=[], removed=[], reason=type(exc).__name__)
    _emit_json(payload)
    return 0


def cmd_testing_plan(args: argparse.Namespace) -> int:
    """Render the track into the deploy and e2e instructions and print where the plan was written."""
    payload = {"ok": True, "command": "testing_plan", "run_id": args.run_id}
    try:
        payload.update(testing.testing_plan(
            args.run_id, args.test_config_file, worktree=args.worktree, track_id=args.track,
        ))
    except Exception as exc:  # noqa: BLE001
        logger.warning("testing_plan: %s", type(exc).__name__)
        payload.update(ok=False, error=type(exc).__name__)
    _emit_json(payload)
    return 0


def cmd_test_files(args: argparse.Namespace) -> int:
    """Place the listed files into a worktree, or remove the ones placed."""
    payload = {"ok": True, "command": "test_files", "run_id": args.run_id}
    try:
        if args.remove:
            payload.update(testing.remove_files(args.run_id, worktree=args.worktree))
        elif not args.test_config_file:
            payload.update(ok=False, error="test_config_file_required", placed=[], removed=[], problems=[])
        else:
            payload.update(testing.place_files(args.run_id, args.test_config_file, worktree=args.worktree))
    except Exception as exc:  # noqa: BLE001
        logger.warning("test_files: %s", type(exc).__name__)
        payload.update(ok=False, error=type(exc).__name__)
    _emit_json(payload)
    return 0


def cmd_test_pause(args: argparse.Namespace) -> int:
    """Open the environment pause from a JSON record, or clear it with the user's reply."""
    payload = {"ok": True, "command": "test_pause", "run_id": args.run_id}
    try:
        if args.clear:
            payload.update(testing.clear_pause(args.run_id, args.clear))
        else:
            try:
                with open(args.set, "r", encoding="utf-8") as fh:
                    record = json.load(fh)
            except (OSError, ValueError) as exc:
                payload.update(ok=False, error="pause_unreadable", message=str(exc))
            else:
                payload.update(testing.set_pause(args.run_id, record))
    except Exception as exc:  # noqa: BLE001
        logger.warning("test_pause: %s", exc)
        payload.update(ok=False, error=type(exc).__name__)
    _emit_json(payload)
    return 0


def cmd_testing_state(args: argparse.Namespace) -> int:
    """Record the testing stage and step about to start, refreshing the heartbeat."""
    payload = {"ok": True, "command": "testing_state", "run_id": args.run_id}
    try:
        payload.update(testing.record_progress(
            args.run_id, args.stage, args.step,
            status=args.status, test_status=args.test_status, test_reason=args.test_reason,
        ))
    except Exception as exc:  # noqa: BLE001
        logger.warning("testing_state: %s", exc)
        payload.update(ok=False, error=type(exc).__name__)
    _emit_json(payload)
    return 0


def cmd_write_test_results(args: argparse.Namespace) -> int:
    """Merge the tester's results into e2e-results.json (or review-reruns.json); ``ok: false`` means nothing was written."""
    try:
        result = testing.write_test_results(args.run_id, args.stage, args.input, review=args.review)
    except Exception as exc:  # noqa: BLE001
        logger.warning("write_test_results: %s", exc)
        result = {"ok": False, "errors": [{"id": None, "field": "", "message": str(exc)}]}
    _emit_json({"ok": result["ok"], "command": "write_test_results", "run_id": args.run_id, **result})
    return 0


def cmd_rerun_set(args: argparse.Namespace) -> int:
    """Print the cases a fix round reruns; writes nothing."""
    payload = {"ok": True, "command": "rerun_set", "run_id": args.run_id}
    try:
        payload.update(testing.rerun_set(args.run_id, [part.strip() for part in args.fixed.split(",") if part.strip()]))
    except Exception as exc:  # noqa: BLE001
        logger.warning("rerun_set: %s", exc)
        payload.update(ok=False, error=type(exc).__name__, cases=[])
    _emit_json(payload)
    return 0


def cmd_pass_plan(args: argparse.Namespace) -> int:
    """Print what the pass replays, batches and drives alone; writes nothing."""
    payload = {"ok": True, "command": "pass_plan", "run_id": args.run_id}
    try:
        payload.update(passes.pass_plan(
            args.run_id, args.stage, args.cases, parallel=args.parallel, replay_failed=args.replay_failed,
            review=args.review,
        ))
    except Exception as exc:  # noqa: BLE001
        logger.warning("pass_plan: %s", exc)
        payload.update(ok=False, error=type(exc).__name__)
    _emit_json(payload)
    return 0


def cmd_validate_test_results(args: argparse.Namespace) -> int:
    """Validate an e2e-results.json or review-reruns.json file; exits 1 when it is invalid."""
    result = testing.validate_results_file(args.path)
    _emit_json(result)
    return 0 if result["ok"] else 1


def cmd_scrub(args: argparse.Namespace) -> int:
    """Filter credential values out of standard input; an error names its type only, never the text."""
    try:
        return scrub.main(args.credentials)
    except Exception as exc:  # noqa: BLE001
        print(f"scrub: {type(exc).__name__}; the output is incomplete", file=sys.stderr)
        return 1


def cmd_contract_gate(args: argparse.Namespace) -> int:
    """Run the exit gate over Execute's work; the orchestrator follows ``redispatch``."""
    payload = {"ok": True, "command": "contract_gate", "run_id": args.run_id}
    try:
        payload.update(contract.run_gate(args.run_id))
    except Exception as exc:  # noqa: BLE001
        logger.warning("contract_gate: %s", exc)
        payload.update(result="error", hash_ok=None, missing=[], redispatch=False)
    _emit_json(payload)
    return 0


def cmd_resolve_models(args: argparse.Namespace) -> int:
    """Resolve and validate the model tiers; exit 2 on any error so the orchestrator never starts a run on them."""
    result = models.resolve_models(args.client, args.config)
    _emit_json({"ok": result["ok"], "command": "resolve_models", **{k: v for k, v in result.items() if k != "ok"}})
    return 0 if result["ok"] else 2


def _base_checkout_create(project_root: Path, worktree: Path | None, base_branch: str, target: Path) -> str:
    """Detach ``target`` at the merge-base of the base branch and the run's HEAD; the run's worktree is only read."""
    if worktree is None or not worktree.is_dir() or not base_branch:
        raise GitError(f"the run's worktree {worktree} or its base branch is missing")
    head = _git(worktree, "rev-parse", "HEAD")
    commit = _git(project_root, "merge-base", base_branch, head)
    if target.exists():
        if _git(target, "rev-parse", "HEAD") != commit:
            _git(target, "checkout", "--quiet", "--detach", "--force", commit)
        return commit
    try:
        # -f overrides a registration whose directory was deleted by hand.
        _git(project_root, "worktree", "add", "--quiet", "--detach", "-f", str(target), commit)
    except GitError:
        shutil.rmtree(target, ignore_errors=True)
        raise
    return commit


def cmd_base_checkout(args: argparse.Namespace) -> int:
    """Create (or with ``--remove`` remove) the detached merge-base checkout QC reruns failing checks in."""
    run_id = args.run_id
    payload: dict = {"ok": False, "command": "base_checkout", "run_id": run_id}
    run_state = state.read_run_state(run_id) or {}
    project_name = run_state.get("project_name")
    project_root = run_state.get("project_root")
    if not project_name or not project_root:
        payload["error"] = f"no run-state with a project for {run_id}"
        _emit_json(payload)
        return 0
    target = paths.get_base_worktree_path(project_name, run_id)
    payload["path"] = str(target)
    if args.remove:
        if target.exists():
            removed, message = _remove_worktree(Path(project_root), target)
            payload.update(ok=removed, removed=removed)
            if not removed:
                payload["error"] = message
        else:
            payload.update(ok=True, removed=False)
        _emit_json(payload)
        return 0
    try:
        worktree = run_state.get("worktree_path")
        payload["commit"] = _base_checkout_create(
            Path(project_root), Path(worktree) if worktree else None, run_state.get("base_branch") or "", target
        )
        payload["ok"] = True
    except GitError as exc:
        payload["error"] = str(exc)
    _emit_json(payload)
    return 0


def cmd_review_worktree(args: argparse.Namespace) -> int:
    """Create (or with ``--remove`` remove) the detached checkout of the dev branch's tip that review reruns use."""
    run_id = args.run_id
    payload: dict = {"ok": False, "command": "review_worktree", "run_id": run_id}
    run_state = state.read_run_state(run_id) or {}
    project_name = run_state.get("project_name")
    project_root = run_state.get("project_root")
    dev_branch = run_state.get("dev_branch")
    if not project_name or not project_root or not dev_branch:
        payload["error"] = f"no run-state with a project and dev branch for {run_id}"
        _emit_json(payload)
        return 0
    target = paths.get_review_worktree_path(project_name, run_id)
    payload["path"] = str(target)
    if args.remove:
        removed, message = _remove_worktree(Path(project_root), target) if target.exists() else (False, None)
        payload.update(ok=removed or not target.exists(), removed=removed)
        if message and not removed:
            payload["error"] = message
        _emit_json(payload)
        return 0
    try:
        head = _git(Path(project_root), "rev-parse", "--verify", "--quiet", f"refs/heads/{dev_branch}^{{commit}}")
        if target.exists():
            if _git(target, "rev-parse", "HEAD") != head:
                _git(target, "checkout", "--quiet", "--detach", "--force", head)
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            # -f overrides a registration whose directory was deleted by hand.
            _git(Path(project_root), "worktree", "add", "--quiet", "--detach", "-f", str(target), head)
        payload.update(ok=True, head=head)
    except GitError as exc:
        payload["error"] = f"{dev_branch}: {exc}"
    _emit_json(payload)
    return 0


def cmd_write_findings(args: argparse.Namespace) -> int:
    """Validate a stage input, route it and write findings.json; ``ok: false`` means nothing was written."""
    try:
        if args.stage == "testing":
            result = findings.write_testing(args.run_id, args.input, args.round)
        elif args.round is not None:
            result = {"ok": False, "errors": [{"id": None, "field": "round",
                                               "message": "--round applies to the testing stage only"}]}
        else:
            writer = findings.write_qc if args.stage == "qc" else findings.write_triage
            result = writer(args.run_id, args.input)
    except Exception as exc:  # noqa: BLE001
        logger.warning("write_findings: %s", exc)
        result = {"ok": False, "errors": [{"id": None, "field": "", "message": str(exc)}]}
    _emit_json({"ok": result["ok"], "command": "write_findings", "run_id": args.run_id, "stage": args.stage, **result})
    return 0


def cmd_render_findings(args: argparse.Namespace) -> int:
    """Print one report section as markdown (not JSON); a missing file is reported in the markdown itself."""
    path = findings.findings_path(args.run_id)
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
        text = findings.render(document, args.section, args.round)
    except (OSError, ValueError) as exc:
        logger.warning("render_findings: %s", exc)
        text = f"- findings.json is missing or unreadable at {path}: {exc}"
    except Exception as exc:  # noqa: BLE001
        logger.warning("render_findings: %s", exc)
        text = f"- findings.json could not be rendered ({type(exc).__name__}: {exc})"
    print(text)
    return 0


def cmd_contract_items(args: argparse.Namespace) -> int:
    """List the contract items the orchestrator dispatches a contract checker for."""
    payload: dict = {"ok": True, "command": "contract_items", "run_id": args.run_id}
    try:
        payload["items"] = contract.contract_items(args.run_id)
    except Exception as exc:  # noqa: BLE001
        logger.warning("contract_items: %s", exc)
        payload.update(ok=False, items=[], error=str(exc))
    _emit_json(payload)
    return 0


def cmd_add_contract_decision(args: argparse.Namespace) -> int:
    """Record one contract checker's decision in findings.json; ``ok: false`` means nothing was written."""
    try:
        result = findings.add_contract_decision(args.run_id, args.input)
    except Exception as exc:  # noqa: BLE001
        logger.warning("add_contract_decision: %s", exc)
        result = {"ok": False, "errors": [{"id": None, "field": "", "message": str(exc)}]}
    _emit_json({"ok": result["ok"], "command": "add_contract_decision", "run_id": args.run_id, **result})
    return 0


def cmd_triage_outcomes(args: argparse.Namespace) -> int:
    """Apply triage's outcomes to findings.json; ``ok: false`` means nothing was written."""
    try:
        result = findings.triage_outcomes(args.run_id, args.input)
    except Exception as exc:  # noqa: BLE001
        logger.warning("triage_outcomes: %s", exc)
        result = {"ok": False, "errors": [{"id": None, "field": "", "message": str(exc)}]}
    _emit_json({"ok": result["ok"], "command": "triage_outcomes", "run_id": args.run_id, **result})
    return 0


def cmd_testing_outcomes(args: argparse.Namespace) -> int:
    """Record one fix round in e2e-results.json, then apply the fixer's outcomes to findings.json.

    The round record is replaced on every call, so a refused findings write can simply be called again.
    """
    try:
        round_record = testing.record_round_outcomes(args.run_id, args.round, args.input)
        if round_record["ok"]:
            result = findings.testing_outcomes(args.run_id, args.input, args.round)
            result["round_record"] = {key: round_record[key] for key in ("recorded", "commit_violations")}
        else:
            result = {"ok": False, "errors": round_record["errors"]}
    except Exception as exc:  # noqa: BLE001
        logger.warning("testing_outcomes: %s", exc)
        result = {"ok": False, "errors": [{"id": None, "field": "", "message": str(exc)}]}
    _emit_json({"ok": result["ok"], "command": "testing_outcomes", "run_id": args.run_id, **result})
    return 0


def cmd_record_outcomes(args: argparse.Namespace) -> int:
    """Record review's outcomes and escapes; ``ok: false`` means nothing was written."""
    try:
        result = outcomes.record_outcomes(args.run_id, args.input)
    except Exception as exc:  # noqa: BLE001
        logger.warning("record_outcomes: %s", exc)
        result = {"ok": False, "errors": [{"id": None, "field": "", "message": str(exc)}]}
    _emit_json({"ok": result["ok"], "command": "record_outcomes", "run_id": args.run_id, **result})
    return 0


def cmd_validate_findings(args: argparse.Namespace) -> int:
    """Validate a findings.json file; exits 1 when it is invalid."""
    result = findings.validate_file(args.path)
    _emit_json(result)
    return 0 if result["ok"] else 1


def cmd_resume_bootstrap(args: argparse.Namespace) -> int:
    """Re-touch run-state.json on resume — refresh heartbeat + pid.

    The original run-state.json is left in place; this command only
    bumps the live-visibility fields so the watcher (and any UI
    poller) sees the resume immediately.
    """
    run_id = args.run_id
    try:
        state.update_run_state(
            run_id,
            pid=args.pid,
            last_heartbeat_at=_now_utc(),
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("resume_bootstrap: %s", exc)
    _note_run(run_id, *_work_of(run_id))
    _emit_json({
        "ok": True,
        "command": "resume_bootstrap",
        "run_id": run_id,
    })
    return 0


# ---------------------------------------------------------------------------
# Argparse wiring
# ---------------------------------------------------------------------------


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="factory_bookkeeping",
        description="Deterministic file I/O for the /cfab-factory CLI orchestrator.",
    )
    parser.add_argument(
        "--verbose", "-v", action="store_true", help="Enable debug logging"
    )
    sub = parser.add_subparsers(dest="command", required=True)

    # bootstrap
    p = sub.add_parser("bootstrap", help="Initialize a new CLI run")
    p.add_argument("--run-id", help="Run UUID (generated if omitted)")
    p.add_argument("--project-name", required=True)
    p.add_argument("--project-root", required=True)
    p.add_argument("--plan-path", required=True)
    p.add_argument("--base-branch", required=True)
    p.add_argument("--dev-branch", required=True)
    p.add_argument("--model")
    p.add_argument("--pid", type=int)
    p.add_argument("--rd-path")
    p.add_argument("--requirement-count", type=int, default=0)
    p.add_argument("--epic-slug")
    p.add_argument("--feature-slug")
    p.add_argument("--rd-slug")
    p.add_argument("--client", help="Harness id whose tiers are resolved and recorded; requires --config.")
    p.add_argument("--config", help="That harness's factory config.")
    launch_choice = p.add_mutually_exclusive_group()
    launch_choice.add_argument("--test-track", help="Id of the test track the run holds; requires --test-config-file.")
    launch_choice.add_argument("--test-status", choices=testing.TEST_STATUS_SKIPS,
                               help="Record a test verdict at launch instead of a track.")
    p.add_argument("--test-config-file", help="The orchestrator's copy of the project test config.")
    p.add_argument("--allow-taken-track", action="store_true", help="Take a track another active run holds.")
    p.add_argument("--test-reason", help="Why --test-status was recorded; required with it.")
    p.set_defaults(func=cmd_bootstrap)

    p = sub.add_parser("tracks_in_use", help="List the project's tracks held by non-terminal runs")
    p.add_argument("--project-name", required=True)
    p.add_argument("--exclude-run")
    p.set_defaults(func=cmd_tracks_in_use)

    # advance_phase
    p = sub.add_parser("advance_phase", help="Advance project.json phase")
    p.add_argument("--run-id", required=True)
    p.add_argument("--phase", required=True, help="New phase value")
    p.set_defaults(func=cmd_advance_phase)

    # heartbeat
    p = sub.add_parser("heartbeat", help="Refresh last_heartbeat_at")
    p.add_argument("--run-id", required=True)
    p.set_defaults(func=cmd_heartbeat)

    # post_qc
    p = sub.add_parser(
        "post_qc",
        help="Copy QC report to feature-dir + patch state "
        "(report already in run-dir after relocation)",
    )
    p.add_argument("--run-id", required=True)
    p.add_argument("--plan-path", required=True)
    p.set_defaults(func=cmd_post_qc)

    # post_triage
    p = sub.add_parser(
        "post_triage",
        help="Finalize run: generate diff, advance run-local project.json, "
        "write terminal run-state.json (no feature-dir writes after R5)",
    )
    _add_post_triage_args(p)
    p.add_argument(
        "--defer-finalize", action="store_true", default=False,
        help="Record the verdicts and enter the testing phase; `finalize` does the rest.",
    )
    p.set_defaults(func=cmd_post_triage)

    p = sub.add_parser(
        "finalize",
        help="Finish a run after its testing phase: post_triage's work plus the test verdict",
    )
    _add_post_triage_args(p)
    p.set_defaults(func=cmd_finalize)

    # fail
    p = sub.add_parser("fail", help="Write terminal status=failed")
    _add_terminal_args(p)
    p.set_defaults(func=cmd_fail)

    # cancel
    p = sub.add_parser("cancel", help="Write terminal status=cancelled (SIGINT)")
    _add_terminal_args(p)
    p.set_defaults(func=cmd_cancel)

    # status
    p = sub.add_parser("status", help="Print run-state.json for a run id")
    p.add_argument("--run-id", required=True)
    p.set_defaults(func=cmd_status)

    # resume_bootstrap
    p = sub.add_parser(
        "resume_bootstrap",
        help="Refresh pid + heartbeat after orchestrator restart",
    )
    p.add_argument("--run-id", required=True)
    p.add_argument("--pid", type=int)
    p.set_defaults(func=cmd_resume_bootstrap)

    p = sub.add_parser("base_checkout", help="Create or remove the merge-base checkout for QC's base rerun")
    p.add_argument("--run-id", required=True)
    p.add_argument("--remove", action="store_true", default=False)
    p.set_defaults(func=cmd_base_checkout)

    p = sub.add_parser("review_worktree", help="Create or remove the detached dev-branch checkout for review reruns")
    p.add_argument("--run-id", required=True)
    p.add_argument("--remove", action="store_true", default=False)
    p.set_defaults(func=cmd_review_worktree)

    p = sub.add_parser("write_findings", help="Route a stage input and write findings.json")
    p.add_argument("--run-id", required=True)
    p.add_argument("--stage", required=True, choices=("qc", "triage", "testing"))
    p.add_argument("--round", type=int, help="The fix round (1-3); testing stage only.")
    p.add_argument("--input", required=True, help="The stage input JSON file.")
    p.set_defaults(func=cmd_write_findings)

    p = sub.add_parser("render_findings", help="Print one report section from findings.json as markdown")
    p.add_argument("--run-id", required=True)
    p.add_argument("--section", required=True, choices=tuple(findings.RENDERERS))
    p.add_argument("--round", type=int, help="The fix round for testing-self-check; every round when omitted.")
    p.set_defaults(func=cmd_render_findings)

    p = sub.add_parser("contract_items", help="List the run's contract items for the contract checker")
    p.add_argument("--run-id", required=True)
    p.set_defaults(func=cmd_contract_items)

    p = sub.add_parser("add_contract_decision", help="Upsert one contract checker record into findings.json")
    p.add_argument("--run-id", required=True)
    p.add_argument("--input", required=True)
    p.set_defaults(func=cmd_add_contract_decision)

    p = sub.add_parser("triage_outcomes", help="Record triage outcomes and re-route open items to unresolved")
    p.add_argument("--run-id", required=True)
    p.add_argument("--input", required=True)
    p.set_defaults(func=cmd_triage_outcomes)

    p = sub.add_parser("testing_outcomes", help="Record one fix round's outcomes and re-route its open items")
    p.add_argument("--run-id", required=True)
    p.add_argument("--round", required=True, type=int)
    p.add_argument("--input", required=True)
    p.set_defaults(func=cmd_testing_outcomes)

    p = sub.add_parser("record_outcomes", help="Record review's outcomes and escapes into findings.json and run metrics")
    p.add_argument("--run-id", required=True)
    p.add_argument("--input", required=True, help="JSON {by, items: [{id, value, note}], escapes: [...]}.")
    p.set_defaults(func=cmd_record_outcomes)

    p = sub.add_parser("validate_findings", help="Validate a findings.json file (exit 1 when invalid)")
    p.add_argument("--path", required=True)
    p.set_defaults(func=cmd_validate_findings)

    p = sub.add_parser("resolve_models", help="Resolve and validate the model tiers from a config")
    p.add_argument("--client", required=True, help="Harness id: claude-code, codex, or agy.")
    p.add_argument("--config", required=True, help="That harness's factory config file.")
    p.set_defaults(func=cmd_resolve_models)

    p = sub.add_parser(
        "contract_status",
        help="Decide whether the stub author runs before Execute",
    )
    p.add_argument("--run-id", required=True)
    p.set_defaults(func=cmd_contract_status)

    p = sub.add_parser(
        "lock_contract",
        help="Hash and freeze test-contract.md, or count a failed authoring attempt",
    )
    p.add_argument("--run-id", required=True)
    p.set_defaults(func=cmd_lock_contract)

    p = sub.add_parser("lock_e2e", help="Hash every e2e.md case into run-state and make the file read-only")
    p.add_argument("--run-id", required=True)
    p.set_defaults(func=cmd_lock_e2e)

    p = sub.add_parser("e2e_lock_status", help="Compare e2e.md with its recorded lock")
    p.add_argument("--run-id", required=True)
    p.set_defaults(func=cmd_e2e_lock_status)

    p = sub.add_parser("testing_plan", help="Render the track into the deploy and e2e instructions")
    p.add_argument("--run-id", required=True)
    p.add_argument("--test-config-file", required=True, help="The orchestrator's copy of the project test config.")
    p.add_argument("--worktree", help="The worktree the plan targets (default: the run's own).")
    p.add_argument("--track", help="Render with this track instead of the recorded one.")
    p.set_defaults(func=cmd_testing_plan)

    p = sub.add_parser("test_files", help="Place the listed files into a worktree, or remove them")
    p.add_argument("--run-id", required=True)
    file_action = p.add_mutually_exclusive_group(required=True)
    file_action.add_argument("--place", action="store_true")
    file_action.add_argument("--remove", action="store_true")
    p.add_argument("--test-config-file", help="The orchestrator's copy of the project test config; --place only.")
    p.add_argument("--worktree", help="The worktree to place into or remove from (default: the run's own).")
    p.set_defaults(func=cmd_test_files)

    p = sub.add_parser("test_pause", help="Open or clear the testing phase's environment pause")
    p.add_argument("--run-id", required=True)
    pause_action = p.add_mutually_exclusive_group(required=True)
    pause_action.add_argument("--set", help="JSON file holding {step, stage, reason, error, tried, check}.")
    pause_action.add_argument("--clear", choices=testing.PAUSE_ACTIONS, help="The user's reply.")
    p.set_defaults(func=cmd_test_pause)

    p = sub.add_parser("testing_state", help="Record the testing stage and step about to start")
    p.add_argument("--run-id", required=True)
    p.add_argument("--stage", required=True, choices=testing.TESTING_STAGES)
    p.add_argument("--step", required=True, choices=testing.TESTING_STEPS)
    p.add_argument("--status", choices=("running", "done"))
    p.add_argument("--test-status", choices=testing.IN_PHASE_TEST_STATUSES,
                   help="Record a not_run verdict from inside the phase; requires --test-reason.")
    p.add_argument("--test-reason")
    p.set_defaults(func=cmd_testing_state)

    p = sub.add_parser("write_test_results", help="Merge the tester's results into e2e-results.json")
    p.add_argument("--run-id", required=True)
    p.add_argument("--stage", required=True, choices=testing.TESTING_STAGES)
    p.add_argument("--input", required=True, help="The tester's results JSON file.")
    p.add_argument("--review", action="store_true", default=False,
                   help="Append a review rerun to review-reruns.json instead.")
    p.set_defaults(func=cmd_write_test_results)

    p = sub.add_parser("rerun_set", help="List the cases a fix round reruns")
    p.add_argument("--run-id", required=True)
    p.add_argument("--fixed", required=True, help="Comma-separated ids of the cases the round fixed.")
    p.set_defaults(func=cmd_rerun_set)

    p = sub.add_parser("pass_plan", help="List what a testing pass replays, batches and drives alone")
    p.add_argument("--run-id", required=True)
    p.add_argument("--stage", required=True, choices=[stage for stage in testing.TESTING_STAGES if stage != "end"])
    p.add_argument("--cases", required=True, help="'all', or the comma-separated ids of the stage's cases.")
    p.add_argument("--parallel", type=int, choices=models.PARALLEL_CASES_ALLOWED, default=1,
                   help="The most cases driven at once.")
    p.add_argument("--replay-failed", help="The cases whose replay did not count; '' when all did. Ends the replay.")
    p.add_argument("--review", action="store_true", default=False, help="Plan a review rerun.")
    p.set_defaults(func=cmd_pass_plan)

    p = sub.add_parser("validate_test_results", help="Validate a testing results file (exit 1 when invalid)")
    p.add_argument("--path", required=True)
    p.set_defaults(func=cmd_validate_test_results)

    p = sub.add_parser("scrub", help="Copy stdin to stdout without the values of a sourced credentials file")
    p.add_argument("--credentials", required=True, help="The credentials file, sourced in the same shell call.")
    p.set_defaults(func=cmd_scrub)

    p = sub.add_parser(
        "contract_gate",
        help="Check stub coverage and the contract hash after Execute",
    )
    p.add_argument("--run-id", required=True)
    p.set_defaults(func=cmd_contract_gate)

    # migrate_run has been retired (execution-gateway-surface R5): the only
    # runs it served (.factory/-era, pre-relocation) are already orphaned
    # and unrecoverable. Passing "migrate_run" now falls through to
    # argparse's own "invalid choice" rejection.

    return parser


def _add_post_triage_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("--run-id", required=True)
    p.add_argument("--worktree-path", required=True)
    p.add_argument("--plan-path", required=True)
    p.add_argument("--plan-slug", required=True)
    p.add_argument("--project-name", required=True)
    p.add_argument("--project-root", required=True)
    p.add_argument("--base-branch", required=True)
    p.add_argument("--dev-branch", required=True)
    p.add_argument("--started-at", required=True)
    p.add_argument("--model")
    p.add_argument("--pid", type=int)
    p.add_argument(
        "--total-cost-usd", type=float,
        help="Legacy; ignored whenever usage is captured.",
    )
    p.add_argument("--triage-cap-reason")
    _add_usage_args(p)


def _add_terminal_args(p: argparse.ArgumentParser) -> None:
    """Shared args used by ``fail`` and ``cancel`` so they can write a
    valid terminal run-state.json from minimal context."""
    p.add_argument("--run-id", required=True)
    p.add_argument("--worktree-path")
    p.add_argument("--plan-path")
    p.add_argument("--project-name")
    p.add_argument("--project-root")
    p.add_argument("--base-branch")
    p.add_argument("--dev-branch")
    p.add_argument("--started-at")
    p.add_argument("--phase")
    p.add_argument("--model")
    p.add_argument("--pid", type=int)
    p.add_argument(
        "--keep-worktree", action="store_true", default=False,
        help="Skip worktree removal (debugging).",
    )
    _add_usage_args(p)


def _add_usage_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("--client", help="Client id whose usage adapter captures this run's cost; requires --config.")
    p.add_argument("--config", help="The harness's factory config, holding usage_prices.")


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    _setup_logging(args.verbose)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
