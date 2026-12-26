"""``cfab run resume|cancel|cleanup`` — wrappers over ``factory_bookkeeping``.

Run-local state under ``~/.cfab/factory/runs/`` is agent-owned, so these
wrappers never route through ``engine/transaction.py``.

``cleanup`` is gated. Before bookkeeping is imported it reads the run's
``run-state.json``, finds the run's ``factory_runs[]`` entry (run-state
slugs, then the ``plan_path`` segments, then a scan of every feature) and
asks ``engine.executed.cleanup_decision``. A failed or cancelled run needs
``--confirm``; a completed but unreviewed, running, paused or unreadable run
needs ``--force``. A refusal is a ``PRECONDITION_ERROR`` (exit 1).

Every verb answers ``IO_ERROR`` (exit 2) when bookkeeping cannot be imported
or reports a failure, and ``cleanup`` also when the run dir is still there
afterwards, so no caller reads a no-op as done. A run dir that was already
gone is not a failure: ``cleanup`` then answers ``removed: false``.

``factory_bookkeeping`` ships as a deploy template, not a ``cfab_cli``
dependency; ``_import_factory_bookkeeping_main`` says where it is looked
for. Its ``cmd_cancel`` and ``cmd_cleanup`` remove the run's worktree
themselves, so the wrappers do not.
"""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import re
import sys
from pathlib import Path
from typing import Any

import click

from .. import envelope as env
from ..config import CFAB_DIR
from ..engine.executed import cleanup_decision, latest_sign_off


def _import_factory_bookkeeping_main(cfab_dir: Path):
    """Import ``factory_bookkeeping.__main__`` from PYTHONPATH, else the store's deployed templates, else the CLI's own payload, else the source tree.

    Only a login shell sets PYTHONPATH, and a store need not have deployed templates, so the payload the CLI carries
    is the copy a frozen or pip-installed CLI always has. Imported lazily, so a missing package breaks only ``run``.
    """
    from ..setup import payload as payload_mod

    try:
        from factory_bookkeeping import __main__ as fb_main

        return fb_main
    except ImportError:
        pass
    # parents[3] of cfab/cfab-cli/cfab_cli/verbs/run.py is the monorepo's cfab/.
    candidates = [
        cfab_dir / "templates" / "factory",
        payload_mod.locate(None) / "cfab" / "templates" / "factory",
        Path(__file__).resolve().parents[3] / "deploy" / "cfab" / "templates" / "factory",
    ]
    for candidate in candidates:
        if not (candidate / "factory_bookkeeping").is_dir():
            continue
        if str(candidate) not in sys.path:
            sys.path.append(str(candidate))
        try:
            from factory_bookkeeping import __main__ as fb_main

            return fb_main
        except ImportError:
            continue
    raise ImportError(
        "factory_bookkeeping is not on PYTHONPATH or in " + " or ".join(str(c) for c in candidates)
    )


def _cfab_dir(ctx: click.Context) -> Path:
    return Path((ctx.obj or {}).get("cfab_dir", CFAB_DIR))


def _call_fb_command(cmd_func, args: argparse.Namespace) -> dict[str, Any] | None:
    """Call a ``factory_bookkeeping`` ``cmd_*`` function, capturing its
    printed JSON line as the delegate result.

    Never raises: the delegates are best-effort, so any exception here
    (including a malformed/missing run) is swallowed into a
    ``{"ok": False, ...}`` result rather than propagating to a gating exit.
    """
    buf = io.StringIO()
    try:
        with contextlib.redirect_stdout(buf):
            cmd_func(args)
    except Exception as exc:  # noqa: BLE001 — best-effort by design
        return {"ok": False, "error": str(exc)}

    output = buf.getvalue().strip()
    if not output:
        return None
    try:
        return json.loads(output.splitlines()[-1])
    except (json.JSONDecodeError, IndexError):
        return None


def _emit_run_envelope(verb: str, run_id: str, result: dict[str, Any] | None) -> None:
    """Translate a factory_bookkeeping result into the gateway envelope; a missing or failed result is an IO_ERROR."""
    if result is not None and result.get("ok"):
        env.success(
            verb,
            statuses={run_id: result.get("command", verb)},
            files_touched=[],
            extra={"factory_bookkeeping_result": result},
        )
    reason = (result or {}).get("error") or "no output captured"
    env.error(
        verb, env.EC_IO,
        f"{verb}: factory_bookkeeping failed for run '{run_id}': {reason}",
        details={"run_id": run_id, "factory_bookkeeping_result": result},
        exit_code=env.EXIT_IO,
    )


def _emit_unavailable(verb: str, run_id: str, exc: Exception) -> None:
    env.error(
        verb, env.EC_IO,
        f"{verb}: nothing was done to run '{run_id}': {exc}",
        details={"run_id": run_id},
        exit_code=env.EXIT_IO,
    )


# ---------------------------------------------------------------------------
# Group
# ---------------------------------------------------------------------------


@click.group("run", cls=env.GatewayGroup)
def run_group() -> None:
    """Factory run lifecycle wrappers over factory_bookkeeping; cleanup is gated."""


@run_group.command("resume")
@click.argument("run_id")
@click.option("--pid", type=int, default=None, help="Process id to record as the resuming orchestrator's pid.")
@click.pass_context
def run_resume(ctx: click.Context, run_id: str, pid: int | None) -> None:
    """Resume a run: bump pid + heartbeat (relaunch-orchestrator model).

    Models `resume` as relaunch-orchestrator, not a lone mutation — it
    delegates to `cmd_resume_bootstrap` (bump pid + heartbeat); the
    orchestrator itself re-dispatches the factory run.
    """
    verb = "run resume"
    try:
        fb_main = _import_factory_bookkeeping_main(_cfab_dir(ctx))
    except ImportError as exc:
        _emit_unavailable(verb, run_id, exc)
        return

    args = argparse.Namespace(run_id=run_id, pid=pid)
    result = _call_fb_command(fb_main.cmd_resume_bootstrap, args)
    _emit_run_envelope(verb, run_id, result)


@run_group.command("cancel")
@click.argument("run_id")
@click.option(
    "--keep-worktree", is_flag=True, default=False,
    help="Skip worktree removal (debugging).",
)
@click.pass_context
def run_cancel(ctx: click.Context, run_id: str, keep_worktree: bool) -> None:
    """Cancel a run: write terminal status=cancelled and tear down its worktree.

    Delegates to `factory_bookkeeping.cmd_cancel`, which already removes
    the run's worktree internally (best-effort) unless --keep-worktree.
    """
    verb = "run cancel"
    try:
        fb_main = _import_factory_bookkeeping_main(_cfab_dir(ctx))
    except ImportError as exc:
        _emit_unavailable(verb, run_id, exc)
        return

    args = argparse.Namespace(
        run_id=run_id,
        worktree_path=None,
        plan_path=None,
        project_name=None,
        project_root=None,
        base_branch=None,
        dev_branch=None,
        started_at=None,
        phase=None,
        model=None,
        pid=None,
        keep_worktree=keep_worktree,
    )
    result = _call_fb_command(fb_main.cmd_cancel, args)
    _emit_run_envelope(verb, run_id, result)


_SAFE_SLUG = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")


def _read_run_state(run_dir: Path) -> dict[str, Any] | None:
    try:
        data = json.loads((run_dir / "run-state.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _run_entry(feature_file: Path, run_id: str) -> dict[str, Any] | None:
    try:
        feature = json.loads(feature_file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    runs = feature.get("factory_runs") if isinstance(feature, dict) else None
    return next(
        (r for r in runs or [] if isinstance(r, dict) and r.get("run_id") == run_id), None
    )


def _slug_pair(epic: Any, feature: Any) -> tuple[str, str] | None:
    pair = (epic, feature)
    if all(isinstance(s, str) and _SAFE_SLUG.match(s) and ".." not in s for s in pair):
        return pair
    return None


def _plan_path_slugs(plan_path: Any) -> tuple[str, str] | None:
    """``(epic, feature)`` from a ``…/epics/{epic}/features/{feature}/plans/…`` path."""
    if not isinstance(plan_path, str):
        return None
    parts = Path(plan_path).parts
    for i in range(len(parts) - 4, -1, -1):
        if parts[i] == "epics" and parts[i + 2] == "features" and parts[i + 4] == "plans":
            return _slug_pair(parts[i + 1], parts[i + 3])
    return None


def run_feature(state: dict[str, Any]) -> tuple[str, str] | None:
    """``(epic, feature)`` a run works on: its run-state slugs, else its ``plan_path``."""
    return _slug_pair(state.get("epic_slug"), state.get("feature_slug")) or _plan_path_slugs(state.get("plan_path"))


def find_run_entry(cfab_dir: Path, run_id: str, run_state: dict[str, Any] | None) -> dict[str, Any] | None:
    """The run's ``factory_runs[]`` entry: run-state slugs, then ``plan_path``, then a scan of every feature."""
    epics_dir = cfab_dir / "planning" / "epics"
    state = run_state or {}
    hinted = [
        _slug_pair(state.get("epic_slug"), state.get("feature_slug")),
        _plan_path_slugs(state.get("plan_path")),
    ]
    candidates = [epics_dir / epic / "features" / feature / "feature.json" for epic, feature in filter(None, hinted)]
    candidates += sorted(epics_dir.glob("*/features/*/feature.json"))
    for feature_file in candidates:
        entry = _run_entry(feature_file, run_id)
        if entry is not None:
            return entry
    return None


def _refuse_cleanup(
    run_id: str, run_state: dict[str, Any] | None, entry: dict[str, Any] | None, reason: str, needs: str
) -> None:
    state = run_state or {}
    sign_off = latest_sign_off(entry) if entry is not None else None
    test_status = (entry or {}).get("test_status", state.get("test_status"))
    status = state.get("status")
    env.error(
        "run cleanup",
        env.EC_PRECONDITION,
        f"run cleanup: run '{run_id}' ({status or 'unknown status'}, {reason}) is not deleted without {needs}",
        details={
            "run_id": run_id,
            "status": status,
            "test_status": test_status,
            "sign_off_outcome": sign_off.get("outcome") if sign_off else None,
            "reason": reason,
            "needs": needs,
        },
        exit_code=env.EXIT_VALIDATION,
    )


_SAFE_RUN_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")


@run_group.command("cleanup")
@click.argument("run_id")
@click.option("--confirm", is_flag=True, default=False, help="Delete a failed or cancelled run.")
@click.option(
    "--force", is_flag=True, default=False,
    help="Delete a run that is unreviewed, still running or paused, or unreadable.",
)
@click.option(
    "--keep-worktree", is_flag=True, default=False,
    help="Skip worktree removal (debugging).",
)
@click.pass_context
def run_cleanup(ctx: click.Context, run_id: str, confirm: bool, force: bool, keep_worktree: bool) -> None:
    """Remove a run's per-run directory and (best-effort) its worktree.

    A signed-off run is removed outright. A failed or cancelled run needs
    --confirm; a completed but unreviewed, running, paused or unreadable run
    needs --force. Delegates to `factory_bookkeeping.cmd_cleanup`, which
    removes the worktree unless --keep-worktree.
    """
    verb = "run cleanup"
    if not _SAFE_RUN_ID.fullmatch(run_id) or ".." in run_id:
        env.error(
            verb, env.EC_VALIDATION,
            f"run cleanup: '{run_id}' is not a run id (one path segment of letters, digits, '.', '_' or '-')",
            details={"run_id": run_id}, exit_code=env.EXIT_VALIDATION,
        )
    cfab_dir = _cfab_dir(ctx)
    run_dir = cfab_dir / "factory" / "runs" / run_id
    if run_dir.exists():
        run_state = _read_run_state(run_dir)
        entry = find_run_entry(cfab_dir, run_id, run_state)
        decision, reason = cleanup_decision(run_state, entry)
        if decision == "needs_confirm" and not (confirm or force):
            _refuse_cleanup(run_id, run_state, entry, reason, "--confirm")
        elif decision == "needs_force" and not force:
            _refuse_cleanup(run_id, run_state, entry, reason, "--force")

    try:
        fb_main = _import_factory_bookkeeping_main(cfab_dir)
    except ImportError as exc:
        _emit_unavailable(verb, run_id, exc)
        return

    args = argparse.Namespace(run_id=run_id, keep_worktree=keep_worktree)
    result = _call_fb_command(fb_main.cmd_cleanup, args)
    # Bookkeeping only logs a failed rmtree and still answers ok, so the run dir itself is the evidence.
    if run_dir.exists():
        env.error(
            verb, env.EC_IO,
            f"run cleanup: run '{run_id}' was not removed; {run_dir} is still there",
            details={"run_id": run_id, "factory_bookkeeping_result": result},
            exit_code=env.EXIT_IO,
        )
    _emit_run_envelope(verb, run_id, result)
