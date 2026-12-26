"""create-rd / refine-rd verbs (R5, §5.1).

create-rd CASCADE:
  WRITE rds/{order}-{scope}.md
  -> EDIT feature.json rds[] + status=rds_complete + updated_at
  -> EDIT epic.json features[].status + rd_progress
  -> [hook]

refine-rd CASCADE (status-preserving [D2]):
  EDIT the RD
  -> EDIT feature.json RD + feature updated_at ONLY.
  NO epic.json, NO status change.
"""

from __future__ import annotations

import sys
from pathlib import Path

import click

from ...config import CFAB_DIR
from ...engine.hooks import now_utc
from ...engine.preconditions import require_feature_status
from ...engine.transaction import Transaction
from ...io.json_ops import read_json_optional
from ...io.markdown_ops import read_markdown_optional
from ...validation.schemas import validate_rd_slug, validate_rd_slug_and_path
from ...validation.errors import PreconditionError
from ... import envelope as env


@click.command("create-rd")
@click.argument("epic_slug")
@click.argument("feature_slug")
@click.argument("rd_slug")
@click.argument("rd_name")
@click.option("--scope", default="", help="Project/scope for this RD")
@click.option("--layer", default=None, type=click.Choice(["backend", "frontend", "full-stack"]),
              help="RD layer")
@click.option(
    "--body-file",
    "body_file",
    default="-",
    help="Path to RD markdown content, or '-' for stdin.",
)
@click.pass_context
def create_rd(
    ctx: click.Context,
    epic_slug: str,
    feature_slug: str,
    rd_slug: str,
    rd_name: str,
    scope: str,
    layer: str | None,
    body_file: str,
) -> None:
    """Create a Requirements Document for a feature.

    Precondition: feature must be in status 'ready' (GAP-T3).
    """
    cfab_dir: Path = ctx.obj.get("cfab_dir", CFAB_DIR)
    planning_dir = cfab_dir / "planning"
    epic_dir = planning_dir / "epics" / epic_slug
    epic_file = epic_dir / "epic.json"
    feature_dir = epic_dir / "features" / feature_slug
    feature_file = feature_dir / "feature.json"
    epics_file = planning_dir / "epics.json"
    rd_path = feature_dir / "rds" / f"{rd_slug}.md"

    # Read body
    try:
        if body_file == "-":
            rd_content = sys.stdin.read()
        else:
            bp = Path(body_file)
            if not bp.exists():
                raise PreconditionError(
                    f"create-rd: body-file not found: {body_file}",
                    details={"body_file": body_file},
                )
            rd_content = bp.read_text(encoding="utf-8")
    except PreconditionError:
        raise
    except Exception as exc:
        env.error("create-rd", env.EC_IO, f"Failed to read body: {exc}", exit_code=env.EXIT_IO)

    try:
        # Validate slug pattern and path correspondence
        validate_rd_slug_and_path(rd_slug, f"rds/{rd_slug}.md")

        feature_data = read_json_optional(feature_file)
        if feature_data is None:
            raise PreconditionError(
                f"create-rd: feature '{feature_slug}' not found",
                details={"feature": feature_slug},
            )

        # Precondition: feature must be ready
        require_feature_status(feature_data, "ready", "create-rd")

        # Order uniqueness check
        existing_orders = set()
        for rd in feature_data.get("rds", []):
            order_part = rd.get("slug", "").split("-")[0]
            if order_part.isdigit():
                existing_orders.add(int(order_part))

        new_order = int(rd_slug.split("-")[0])
        if new_order in existing_orders:
            raise PreconditionError(
                f"create-rd: RD order {new_order} already exists in this feature",
                details={"order": new_order, "existing_orders": sorted(existing_orders)},
            )

        now = now_utc()

        rd_entry: dict = {
            "slug": rd_slug,
            "name": rd_name,
            "scope": scope,
            "status": "complete",
            "path": f"rds/{rd_slug}.md",
            "created_at": now,
            "updated_at": now,
        }
        if layer:
            rd_entry["layer"] = layer

        feature_data.setdefault("rds", []).append(rd_entry)
        feature_data["status"] = "rds_complete"
        feature_data["updated_at"] = now

        # Update epic.json features[]
        epic_data = read_json_optional(epic_file) or {}
        total_rds = len(feature_data["rds"])
        complete_rds = sum(1 for r in feature_data["rds"] if r.get("status") == "complete")
        for feat in epic_data.get("features", []):
            if feat.get("slug") == feature_slug:
                feat["status"] = "rds_complete"
                feat["rd_progress"] = f"{complete_rds}/{total_rds}"
                break
        epic_data["updated_at"] = now

        # epics.json hook
        registry = read_json_optional(epics_file) or {"version": "1.0", "epics": []}
        for entry in registry.get("epics", []):
            if entry.get("slug") == epic_slug:
                entry["updated_at"] = now
                break

        with Transaction(cfab_dir, lock_files=[epic_file]) as txn:
            txn.write_markdown(rd_path, rd_content)
            txn.write_json(feature_file, feature_data)
            txn.write_json(epic_file, epic_data)
            txn.write_json(epics_file, registry)

    except (PreconditionError,) as exc:
        env.error("create-rd", exc.code, exc.message, exc.details, exit_code=env.EXIT_VALIDATION)
    except Exception as exc:
        env.error("create-rd", env.EC_IO, str(exc), exit_code=env.EXIT_IO)

    env.success(
        "create-rd",
        statuses={feature_slug: "rds_complete", rd_slug: "complete"},
        files_touched=[str(rd_path), str(feature_file), str(epic_file)],
    )


@click.command("refine-rd")
@click.argument("epic_slug")
@click.argument("feature_slug")
@click.argument("rd_slug")
@click.option(
    "--body-file",
    "body_file",
    default="-",
    help="Path to updated RD markdown content, or '-' for stdin.",
)
@click.pass_context
def refine_rd(
    ctx: click.Context,
    epic_slug: str,
    feature_slug: str,
    rd_slug: str,
    body_file: str,
) -> None:
    """Refine (update content of) an existing RD. Status-preserving [D2].

    Does NOT change feature status or touch epic.json.
    Only updates the RD file and feature.json timestamps.
    """
    cfab_dir: Path = ctx.obj.get("cfab_dir", CFAB_DIR)
    planning_dir = cfab_dir / "planning"
    feature_dir = planning_dir / "epics" / epic_slug / "features" / feature_slug
    feature_file = feature_dir / "feature.json"
    rd_path = feature_dir / "rds" / f"{rd_slug}.md"

    # Read body
    try:
        if body_file == "-":
            rd_content = sys.stdin.read()
        else:
            bp = Path(body_file)
            if not bp.exists():
                raise PreconditionError(
                    f"refine-rd: body-file not found: {body_file}",
                    details={"body_file": body_file},
                )
            rd_content = bp.read_text(encoding="utf-8")
    except PreconditionError:
        raise
    except Exception as exc:
        env.error("refine-rd", env.EC_IO, f"Failed to read body: {exc}", exit_code=env.EXIT_IO)

    try:
        if not rd_path.exists():
            raise PreconditionError(
                f"refine-rd: RD '{rd_slug}' not found at {rd_path}",
                details={"rd_slug": rd_slug, "path": str(rd_path)},
            )

        feature_data = read_json_optional(feature_file)
        if feature_data is None:
            raise PreconditionError(
                f"refine-rd: feature '{feature_slug}' not found",
                details={"feature": feature_slug},
            )

        # Verify RD exists in feature.json
        rd_found = any(rd.get("slug") == rd_slug for rd in feature_data.get("rds", []))
        if not rd_found:
            raise PreconditionError(
                f"refine-rd: RD '{rd_slug}' not registered in feature.json",
                details={"rd_slug": rd_slug, "feature": feature_slug},
            )

        now = now_utc()

        # Status-preserving: update timestamps ONLY (D2)
        for rd in feature_data.get("rds", []):
            if rd.get("slug") == rd_slug:
                rd["updated_at"] = now
                break
        feature_data["updated_at"] = now

        with Transaction(cfab_dir) as txn:
            txn.write_markdown(rd_path, rd_content)
            txn.write_json(feature_file, feature_data)

    except (PreconditionError,) as exc:
        env.error("refine-rd", exc.code, exc.message, exc.details, exit_code=env.EXIT_VALIDATION)
    except Exception as exc:
        env.error("refine-rd", env.EC_IO, str(exc), exit_code=env.EXIT_IO)

    env.success(
        "refine-rd",
        statuses={rd_slug: "updated"},
        files_touched=[str(rd_path), str(feature_file)],
    )
