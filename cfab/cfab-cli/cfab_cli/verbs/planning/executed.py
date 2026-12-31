"""mark-executed verb.

CASCADE (its mutation is shared with record-factory-run's promotion):
  EDIT feature.json status=executed + executed_at + updated_at
  -> EDIT epic.json features[].status=executed
  -> [hook]

Precondition: feature status==complete, or a dev_frd feature in any status.
A standard feature is also refused while any plan's latest factory run
withholds executed (a failing or not-run test verdict without an approved
sign-off). An already-executed dev_frd feature is a no-op success that
writes nothing.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import click

from ...config import CFAB_DIR
from ...engine.backlog_trail import items_of_feature
from ...engine.executed import blocking_run_summary, blocking_runs, promote_feature
from ...engine.hooks import now_utc
from ...engine.preconditions import require_feature_status
from ...engine.transaction import Transaction
from ...io.json_ops import read_json_optional
from ...validation.errors import PreconditionError
from ... import envelope as env


def _checked(feature_data: dict[str, Any] | None, feature_slug: str) -> tuple[dict[str, Any], bool]:
    """The feature once every precondition holds, and whether it is an already-executed dev_frd."""
    if feature_data is None:
        raise PreconditionError(
            f"mark-executed: feature '{feature_slug}' not found",
            details={"feature": feature_slug},
        )
    is_dev_frd = feature_data.get("type") == "dev_frd"
    if not is_dev_frd:
        require_feature_status(feature_data, "complete", "mark-executed")
        blocked = [blocking_run_summary(entry) for entry in blocking_runs(feature_data)]
        if blocked:
            first = blocked[0]
            raise PreconditionError(
                f"mark-executed: run '{first['run_id']}' of plan '{first['plan_slug']}' has test "
                f"verdict '{first['test_status']}' and no approved sign-off — finish /cfab-review "
                "with an approved sign-off first",
                details={"blocking_runs": blocked},
            )
    return feature_data, is_dev_frd and feature_data.get("status") == "executed"


@click.command("mark-executed")
@click.argument("epic_slug")
@click.argument("feature_slug")
@click.pass_context
def mark_executed(
    ctx: click.Context,
    epic_slug: str,
    feature_slug: str,
) -> None:
    """Mark a feature as executed (implementation code written).

    A standard feature must have status 'complete'. A dev_frd feature is
    accepted in any status; one already executed is left unchanged.
    """
    cfab_dir: Path = ctx.obj.get("cfab_dir", CFAB_DIR)
    planning_dir = cfab_dir / "planning"
    epic_dir = planning_dir / "epics" / epic_slug
    epic_file = epic_dir / "epic.json"
    feature_dir = epic_dir / "features" / feature_slug
    feature_file = feature_dir / "feature.json"
    epics_file = planning_dir / "epics.json"
    already_executed = False

    try:
        already_executed = _checked(read_json_optional(feature_file), feature_slug)[1]
        if not already_executed:
            with Transaction(cfab_dir, lock_files=[feature_file, epic_file]) as txn:
                # Re-check under the lock: a run recorded since the first read may now withhold executed.
                feature_data, already_executed = _checked(read_json_optional(feature_file), feature_slug)
                if not already_executed:
                    epic_data = read_json_optional(epic_file) or {}
                    registry = read_json_optional(epics_file) or {"version": "1.0", "epics": []}
                    promote_feature(feature_data, epic_data, registry, feature_slug, epic_slug, now_utc())
                    txn.write_json(feature_file, feature_data)
                    txn.write_json(epic_file, epic_data)
                    txn.write_json(epics_file, registry)

    except (PreconditionError,) as exc:
        env.error("mark-executed", exc.code, exc.message, exc.details, exit_code=env.EXIT_VALIDATION)
    except Exception as exc:
        env.error("mark-executed", env.EC_IO, str(exc), exit_code=env.EXIT_IO)

    if already_executed:
        env.success(
            "mark-executed",
            statuses={feature_slug: "executed"},
            files_touched=[],
            extra={"already_executed": True},
        )
    # Without a run there is no evidence, so the items stay planned until somebody checks them.
    planned = [row["item"] for row in items_of_feature(cfab_dir, epic_slug, feature_slug) if row["state"] == "planned"]
    env.success(
        "mark-executed",
        statuses={feature_slug: "executed"},
        files_touched=[str(feature_file), str(epic_file)],
        extra={"backlog_still_planned": planned} if planned else None,
    )
