"""mark-hand-off-handled write verb, and the mark of a review's follow-up.

A run's ``factory_runs[]`` entry carries ``hand_off``: whether its latest
sign-off left a follow-up for the planner, and whether that was handled.
``record-sign-off``, ``append-roadmap-log`` and this verb all set it through
``mark``. The verb writes ``feature.json`` only and changes no status.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import click

from ...config import CFAB_DIR
from ...engine.executed import latest_sign_off
from ...engine.hooks import now_utc
from ...engine.transaction import Transaction
from ...io.json_ops import read_json_optional
from ...validation.errors import PreconditionError
from ...views import roadmap_model as rm
from ... import envelope as env
from ...error_mapping import emit_mapped_error
from .record_run import check_run_id, recorded_entry, require_feature

VERB = "mark-hand-off-handled"
HANDLED_BY = "cfab-planner"
HAND_OFF_FILE = "backlog-handoff.md"
STATES = ("open", "none", "handled")


def mark(entry: dict[str, Any], state: str, signed_at: Any, handled_at: str | None = None,
         by: str | None = None, note: str | None = None) -> None:
    entry["hand_off"] = {"signed_at": signed_at, "state": state, "handled_at": handled_at, "by": by, "note": note}


def state_of(text: str | None) -> str:
    """``open`` when the review's hand-off text asks for something, else ``none``."""
    return "none" if text is None or not text.strip() or rm.says_none(text) else "open"


def hand_off_problems(entry: dict[str, Any]) -> list[str]:
    """What is wrong with an entry's stored mark, each as the end of a ``validate`` line; none for a missing one."""
    if "hand_off" not in entry:
        return []
    stored = entry["hand_off"]
    if not isinstance(stored, dict):
        return [" is not an object"]
    problems = []
    if stored.get("state") not in STATES:
        problems.append(f".state is unknown: {stored.get('state')!r}")
    signed = (latest_sign_off(entry) or {}).get("signed_at")
    if rm.parsed_time(stored.get("signed_at")) is None:
        problems.append(f".signed_at is not a time: {stored.get('signed_at')!r}")
    elif stored.get("signed_at") != signed:
        problems.append(f".signed_at is {stored.get('signed_at')!r}, but the latest sign-off is of {signed!r}")
    handled_at = stored.get("handled_at")
    if stored.get("state") == "handled" and rm.parsed_time(handled_at) is None:
        problems.append(".handled_at is missing on a handled one")
    if stored.get("state") != "handled" and handled_at is not None:
        problems.append(".handled_at is set, but the state is not handled")
    return problems


def _check_sign_off(entry: dict[str, Any], run_id: str, signed_at: str | None) -> str:
    latest = latest_sign_off(entry)
    if latest is None:
        raise PreconditionError(
            f"{VERB}: not_signed_off — run '{run_id}' has no sign-off, so it has no follow-up",
            details={"reason": "not_signed_off", "run_id": run_id},
        )
    if signed_at is not None and signed_at != latest.get("signed_at"):
        raise PreconditionError(
            f"{VERB}: newer_sign_off — run '{run_id}' was last signed off at {latest.get('signed_at')}, not {signed_at}",
            details={"reason": "newer_sign_off", "run_id": run_id, "signed_at": signed_at,
                     "latest_signed_at": latest.get("signed_at")},
        )
    return latest.get("signed_at")


@click.command(VERB)
@click.argument("epic_slug")
@click.argument("feature_slug")
@click.option("--run-id", "run_id", required=True, help="Factory run UUID.")
@click.option("--signed-at", "signed_at", default=None,
              help="The time of the sign-off that was handled; refused when the run has a newer one.")
@click.option("--note", default=None, help="Free-text note.")
@click.pass_context
def mark_hand_off_handled(ctx: click.Context, epic_slug: str, feature_slug: str, run_id: str,
                          signed_at: str | None, note: str | None) -> None:
    """Mark the follow-up of a run's latest sign-off as handled."""
    cfab_dir: Path = ctx.obj.get("cfab_dir", CFAB_DIR)
    epic_dir = cfab_dir / "planning" / "epics" / epic_slug
    epic_file = epic_dir / "epic.json"
    feature_file = epic_dir / "features" / feature_slug / "feature.json"
    changed = False

    try:
        check_run_id(run_id, VERB)
        # Refused before the lock, because taking it would create the folder of an unknown feature.
        require_feature(read_json_optional(feature_file), epic_file, VERB, epic_slug, feature_slug)
        with Transaction(cfab_dir, lock_files=[feature_file, epic_file]) as txn:
            feature_data = require_feature(read_json_optional(feature_file), epic_file, VERB, epic_slug, feature_slug)
            entry = recorded_entry(feature_data, run_id, VERB)
            latest = _check_sign_off(entry, run_id, signed_at)
            stored = entry.get("hand_off")
            changed = not (isinstance(stored, dict) and stored.get("state") == "handled"
                           and stored.get("signed_at") == latest)
            if changed:
                now = now_utc()
                mark(entry, "handled", latest, now, HANDLED_BY, note)
                feature_data["updated_at"] = now
                txn.write_json(feature_file, feature_data)
    except Exception as exc:
        emit_mapped_error(VERB, exc)

    env.success(VERB, statuses={run_id: "handled" if changed else "unchanged"},
                files_touched=[str(feature_file)] if changed else [])
