"""When a plan or feature may become executed, and when a run may be deleted.

``mark-executed`` (the manual path), ``record-factory-run`` and
``record-sign-off`` (the factory and review paths) and ``run cleanup`` all
decide through this module, so the paths can never drift apart. Everything
here works on in-memory dicts; callers read the files, apply preconditions
and commit the Transaction.
"""

from __future__ import annotations

import re
from typing import Any

TEST_STATUS_VALUES = ("pass", "fixed", "failing", "not_run", "n/a")
GATING_TEST_STATUSES = ("failing", "not_run")
_CASE_ID_RE = re.compile(r"^\s*M-(\d+)\s*$", re.IGNORECASE)


def canonical_case_id(value: Any) -> str | None:
    """``M-{int}`` for any spelling of a case id (``M-004`` → ``M-4``), else None."""
    match = _CASE_ID_RE.match(value) if isinstance(value, str) else None
    return f"M-{int(match.group(1))}" if match else None


def apply_mark_executed(
    feature_data: dict[str, Any],
    epic_data: dict[str, Any],
    feature_slug: str,
    now: str,
) -> None:
    """Apply the mark-executed cascade mutation in place.

    Sets ``feature_data["status"] = "executed"`` + ``executed_at`` +
    ``updated_at``, and mirrors ``status = "executed"`` onto the
    matching entry in ``epic_data["features"][]``.

    Args:
        feature_data: The feature.json dict (mutated in place).
        epic_data: The epic.json dict (mutated in place).
        feature_slug: Slug used to find the matching epic.json features[] entry.
        now: Timestamp to stamp onto executed_at / updated_at.
    """
    feature_data["status"] = "executed"
    feature_data["executed_at"] = now
    feature_data["updated_at"] = now

    for feat in epic_data.get("features", []):
        if feat.get("slug") == feature_slug:
            feat["status"] = "executed"
            break


def promote_feature(
    feature_data: dict[str, Any],
    epic_data: dict[str, Any],
    registry: dict[str, Any],
    feature_slug: str,
    epic_slug: str,
    now: str,
) -> None:
    """Mark the feature executed and stamp the epic and its registry entry, as every promotion path must."""
    apply_mark_executed(feature_data, epic_data, feature_slug, now)
    epic_data["updated_at"] = now
    for entry in registry.get("epics", []):
        if entry.get("slug") == epic_slug:
            entry["updated_at"] = now
            break


def latest_sign_off(entry: dict[str, Any]) -> dict[str, Any] | None:
    """The run's latest sign-off: ``sign_off``, else the last history element, else None."""
    sign_off = entry.get("sign_off")
    if isinstance(sign_off, dict):
        return sign_off
    history = entry.get("sign_off_history")
    if isinstance(history, list) and history and isinstance(history[-1], dict):
        return history[-1]
    return None


def _sign_off_outcome(entry: dict[str, Any]) -> str | None:
    sign_off = latest_sign_off(entry)
    return sign_off.get("outcome") if sign_off else None


def run_allows_executed(entry: dict[str, Any]) -> bool:
    """A run allows executed unless its verdict gates and its latest sign-off is not approved."""
    if entry.get("test_status") not in GATING_TEST_STATUSES:
        return True
    return _sign_off_outcome(entry) == "approved"


def latest_run_for_plan(feature: dict[str, Any], plan_slug: str | None) -> dict[str, Any] | None:
    """The plan's run with the greatest ``completed_at``; missing stamps sort first, ties go to the later entry."""
    latest: dict[str, Any] | None = None
    latest_key = ""
    for entry in feature.get("factory_runs") or []:
        if not isinstance(entry, dict) or entry.get("plan_slug") != plan_slug:
            continue
        key = entry.get("completed_at") or ""
        if latest is None or key >= latest_key:
            latest, latest_key = entry, key
    return latest


def blocking_runs(feature: dict[str, Any]) -> list[dict[str, Any]]:
    """Each plan's latest run that does not allow executed, in plan order."""
    blocked: list[dict[str, Any]] = []
    for plan in feature.get("plans") or []:
        if not isinstance(plan, dict):
            continue
        entry = latest_run_for_plan(feature, plan.get("slug"))
        if entry is not None and not run_allows_executed(entry):
            blocked.append(entry)
    return blocked


def blocking_run_summary(entry: dict[str, Any]) -> dict[str, Any]:
    """The refusal detail for one blocking run."""
    return {
        "run_id": entry.get("run_id"),
        "plan_slug": entry.get("plan_slug"),
        "test_status": entry.get("test_status"),
        "sign_off_outcome": _sign_off_outcome(entry),
    }


def mark_plan_executed(
    feature: dict[str, Any],
    epic: dict[str, Any],
    registry: dict[str, Any],
    plan_entry: dict[str, Any],
    feature_slug: str,
    epic_slug: str,
    now: str,
) -> bool:
    """Mark the plan executed and promote a complete feature whose plans are all executed; True when promoted.

    Promote-only: an executed feature's status is no longer ``complete``, so it is never restamped.
    """
    plan_entry["executed"] = True
    plans = feature.get("plans") or []
    all_executed = bool(plans) and all(p.get("executed") is True for p in plans)
    if not (all_executed and feature.get("status") == "complete"):
        return False
    promote_feature(feature, epic, registry, feature_slug, epic_slug, now)
    return True


def cleanup_decision(
    run_state: dict[str, Any] | None, entry: dict[str, Any] | None
) -> tuple[str, str]:
    """Whether a run dir may be deleted: ``(allowed|needs_confirm|needs_force, reason)``."""
    if entry is not None and latest_sign_off(entry) is not None:
        return "allowed", "signed_off"
    if not isinstance(run_state, dict):
        return "needs_force", "run_state_unreadable"
    status = run_state.get("status")
    if status == "failed":
        return "needs_confirm", "run_failed"
    if status == "cancelled":
        return "needs_confirm", "run_cancelled"
    if status == "completed":
        return "needs_force", "not_reviewed"
    return "needs_force", "run_active"
