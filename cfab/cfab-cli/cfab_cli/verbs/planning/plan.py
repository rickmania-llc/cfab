"""create-plan / refine-plan verbs (R5, §5.1).

create-plan CASCADE:
  WRITE plans/{rd-slug}-plan.md
  -> EDIT feature.json plans[] (requirements not stories [GAP-V2])
     + status→planning(first)/complete(all) + updated_at
  -> EDIT epic.json features[].status
  -> [hook]

refine-plan CASCADE (status-preserving [D2]):
  EDIT the plan
  -> EDIT feature.json timestamps ONLY.
  NO epic.json.
"""

from __future__ import annotations

import sys
from pathlib import Path

import click

from ...config import CFAB_DIR
from ...engine.hooks import now_utc
from ...engine.preconditions import check_one_rd_one_plan_fk
from ...engine.transaction import Transaction
from ...io.json_ops import read_json_optional
from ...validation.errors import PreconditionError
from ... import envelope as env


@click.command("create-plan")
@click.argument("epic_slug")
@click.argument("feature_slug")
@click.argument("rd_slug")
@click.argument("plan_name")
@click.option("--requirements", "req_count", type=int, default=None, help="Number of requirements in the plan")
@click.option(
    "--body-file",
    "body_file",
    default="-",
    help="Path to plan markdown content, or '-' for stdin.",
)
@click.pass_context
def create_plan(
    ctx: click.Context,
    epic_slug: str,
    feature_slug: str,
    rd_slug: str,
    plan_name: str,
    req_count: int | None,
    body_file: str,
) -> None:
    """Create an implementation plan for a feature's RD.

    Precondition: target RD must have status 'complete' (GAP-T3).
    Uses 'requirements' (not 'stories') per [GAP-V2].
    """
    cfab_dir: Path = ctx.obj.get("cfab_dir", CFAB_DIR)
    planning_dir = cfab_dir / "planning"
    epic_dir = planning_dir / "epics" / epic_slug
    epic_file = epic_dir / "epic.json"
    feature_dir = epic_dir / "features" / feature_slug
    feature_file = feature_dir / "feature.json"
    epics_file = planning_dir / "epics.json"

    plan_slug = f"{rd_slug}-plan"
    plan_path = feature_dir / "plans" / f"{plan_slug}.md"

    # Read body
    try:
        if body_file == "-":
            plan_content = sys.stdin.read()
        else:
            bp = Path(body_file)
            if not bp.exists():
                raise PreconditionError(
                    f"create-plan: body-file not found: {body_file}",
                    details={"body_file": body_file},
                )
            plan_content = bp.read_text(encoding="utf-8")
    except PreconditionError:
        raise
    except Exception as exc:
        env.error("create-plan", env.EC_IO, f"Failed to read body: {exc}", exit_code=env.EXIT_IO)

    try:
        feature_data = read_json_optional(feature_file)
        if feature_data is None:
            raise PreconditionError(
                f"create-plan: feature '{feature_slug}' not found",
                details={"feature": feature_slug},
            )

        # Precondition: target RD must be complete
        rd_entry = next(
            (rd for rd in feature_data.get("rds", []) if rd.get("slug") == rd_slug),
            None,
        )
        if rd_entry is None:
            raise PreconditionError(
                f"create-plan: RD '{rd_slug}' not found in feature '{feature_slug}'",
                details={"rd_slug": rd_slug, "feature": feature_slug},
            )
        if rd_entry.get("status") != "complete":
            raise PreconditionError(
                f"create-plan: RD '{rd_slug}' must have status 'complete' but has '{rd_entry.get('status')}'",
                details={"rd_slug": rd_slug, "status": rd_entry.get("status")},
            )

        # 1-RD-1-Plan FK check
        check_one_rd_one_plan_fk(feature_data, rd_slug)

        now = now_utc()

        plan_entry: dict = {
            "slug": plan_slug,
            "name": plan_name,
            "rd_slug": rd_slug,
            "status": "complete",
            "path": f"plans/{plan_slug}.md",
            "created_at": now,
            "updated_at": now,
        }
        if req_count is not None:
            plan_entry["requirements"] = req_count

        feature_data.setdefault("plans", []).append(plan_entry)

        # Determine new feature status: planning (first plan) → complete (all RDs have plans)
        rd_slugs = {rd["slug"] for rd in feature_data.get("rds", [])}
        plan_rd_slugs = {p["rd_slug"] for p in feature_data["plans"]}
        if rd_slugs and rd_slugs == plan_rd_slugs:
            new_feature_status = "complete"
        else:
            new_feature_status = "planning"

        feature_data["status"] = new_feature_status
        feature_data["updated_at"] = now

        # Update epic.json features[]
        epic_data = read_json_optional(epic_file) or {}
        for feat in epic_data.get("features", []):
            if feat.get("slug") == feature_slug:
                feat["status"] = new_feature_status
                break
        epic_data["updated_at"] = now

        # epics.json hook
        registry = read_json_optional(epics_file) or {"version": "1.0", "epics": []}
        for entry in registry.get("epics", []):
            if entry.get("slug") == epic_slug:
                entry["updated_at"] = now
                break

        with Transaction(cfab_dir, lock_files=[epic_file]) as txn:
            txn.write_markdown(plan_path, plan_content)
            txn.write_json(feature_file, feature_data)
            txn.write_json(epic_file, epic_data)
            txn.write_json(epics_file, registry)

    except (PreconditionError,) as exc:
        env.error("create-plan", exc.code, exc.message, exc.details, exit_code=env.EXIT_VALIDATION)
    except Exception as exc:
        env.error("create-plan", env.EC_IO, str(exc), exit_code=env.EXIT_IO)

    env.success(
        "create-plan",
        statuses={feature_slug: new_feature_status, plan_slug: "complete"},
        files_touched=[str(plan_path), str(feature_file), str(epic_file)],
    )


@click.command("refine-plan")
@click.argument("epic_slug")
@click.argument("feature_slug")
@click.argument("rd_slug")
@click.option(
    "--body-file",
    "body_file",
    default="-",
    help="Path to updated plan markdown content, or '-' for stdin.",
)
@click.pass_context
def refine_plan(
    ctx: click.Context,
    epic_slug: str,
    feature_slug: str,
    rd_slug: str,
    body_file: str,
) -> None:
    """Refine (update content of) an existing plan. Status-preserving [D2].

    Does NOT change feature status or touch epic.json.
    Only updates the plan file and feature.json timestamps.
    """
    cfab_dir: Path = ctx.obj.get("cfab_dir", CFAB_DIR)
    planning_dir = cfab_dir / "planning"
    feature_dir = planning_dir / "epics" / epic_slug / "features" / feature_slug
    feature_file = feature_dir / "feature.json"
    plan_slug = f"{rd_slug}-plan"
    plan_path = feature_dir / "plans" / f"{plan_slug}.md"

    # Read body
    try:
        if body_file == "-":
            plan_content = sys.stdin.read()
        else:
            bp = Path(body_file)
            if not bp.exists():
                raise PreconditionError(
                    f"refine-plan: body-file not found: {body_file}",
                    details={"body_file": body_file},
                )
            plan_content = bp.read_text(encoding="utf-8")
    except PreconditionError:
        raise
    except Exception as exc:
        env.error("refine-plan", env.EC_IO, f"Failed to read body: {exc}", exit_code=env.EXIT_IO)

    try:
        if not plan_path.exists():
            raise PreconditionError(
                f"refine-plan: plan for RD '{rd_slug}' not found at {plan_path}",
                details={"rd_slug": rd_slug, "path": str(plan_path)},
            )

        feature_data = read_json_optional(feature_file)
        if feature_data is None:
            raise PreconditionError(
                f"refine-plan: feature '{feature_slug}' not found",
                details={"feature": feature_slug},
            )

        now = now_utc()

        # Status-preserving: timestamps ONLY (D2)
        for plan in feature_data.get("plans", []):
            if plan.get("rd_slug") == rd_slug:
                plan["updated_at"] = now
                break
        feature_data["updated_at"] = now

        with Transaction(cfab_dir) as txn:
            txn.write_markdown(plan_path, plan_content)
            txn.write_json(feature_file, feature_data)

    except (PreconditionError,) as exc:
        env.error("refine-plan", exc.code, exc.message, exc.details, exit_code=env.EXIT_VALIDATION)
    except Exception as exc:
        env.error("refine-plan", env.EC_IO, str(exc), exit_code=env.EXIT_IO)

    env.success(
        "refine-plan",
        statuses={plan_slug: "updated"},
        files_touched=[str(plan_path), str(feature_file)],
    )
