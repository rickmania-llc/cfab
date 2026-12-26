"""create-epic / archive-epic verbs (R5, §5.2 planning registry)."""

from __future__ import annotations

import sys
from pathlib import Path

import click

from ...config import CFAB_DIR, EPICS_FILE, EPICS_DIR
from ...engine.hooks import now_utc, build_epics_registry_sync
from ...engine.preconditions import check_slug_unique_in_list
from ...engine.transaction import Transaction
from ...io.json_ops import read_json_optional
from ...validation.errors import PreconditionError
from ... import envelope as env
from ... import error_mapping


# ---------------------------------------------------------------------------
# create-epic
# ---------------------------------------------------------------------------

@click.command("create-epic")
@click.argument("slug")
@click.argument("name")
@click.option(
    "--description",
    "description",
    default="",
    help="Epic description prose; written to description.md (G1).",
)
@click.pass_context
def create_epic(ctx: click.Context, slug: str, name: str, description: str) -> None:
    """Create a new epic and register it in epics.json.

    CASCADE:
      WRITE epic.json (active) -> EDIT epics.json registry [D7].
    Pass --description to write the epic's description.md (G1).
    """
    cfab_dir: Path = ctx.obj.get("cfab_dir", CFAB_DIR)
    planning_dir = cfab_dir / "planning"
    epics_file = planning_dir / "epics.json"
    epic_dir = planning_dir / "epics" / slug
    description_file = epic_dir / "description.md"

    try:
        # Precondition: slug must be unique
        registry = read_json_optional(epics_file) or {"version": "1.0", "epics": []}
        check_slug_unique_in_list(registry.get("epics", []), slug, "epic", "create-epic")

        now = now_utc()

        epic_data: dict = {
            "slug": slug,
            "name": name,
            "status": "active",
            "created_at": now,
            "updated_at": now,
            "quests": [],
            "features": [],
        }

        # Update epics.json
        registry.setdefault("epics", []).append(
            {
                "slug": slug,
                "name": name,
                "status": "active",
                "created_at": now,
                "updated_at": now,
            }
        )

        description_content = (
            f"# {name}\n\n{description}\n" if description
            else f"# {name}\n\n<!-- Describe this epic here -->\n"
        )
        touched = [str(epic_dir / "epic.json"), str(epics_file), str(description_file)]

        with Transaction(cfab_dir) as txn:
            txn.write_json(epic_dir / "epic.json", epic_data)
            txn.write_json(epics_file, registry)
            txn.write_markdown(description_file, description_content)

    except (PreconditionError,) as exc:
        env.error("create-epic", exc.code, exc.message, exc.details, exit_code=env.EXIT_VALIDATION)
    except Exception as exc:
        env.error("create-epic", env.EC_IO, str(exc), exit_code=env.EXIT_IO)

    env.success(
        "create-epic",
        statuses={slug: "active"},
        files_touched=touched,
    )


# ---------------------------------------------------------------------------
# archive-epic
# ---------------------------------------------------------------------------

@click.command("archive-epic")
@click.argument("slug")
@click.pass_context
def archive_epic(ctx: click.Context, slug: str) -> None:
    """Archive an existing epic.

    CASCADE:
      EDIT epic.json status=archived -> EDIT epics.json registry [D7].

    Archiving an already-archived epic is a precondition error (exit 1),
    not a silent ok:true re-archive (R4).
    """
    cfab_dir: Path = ctx.obj.get("cfab_dir", CFAB_DIR)
    planning_dir = cfab_dir / "planning"
    epics_file = planning_dir / "epics.json"
    epic_dir = planning_dir / "epics" / slug
    epic_file = epic_dir / "epic.json"

    try:
        epic_data = read_json_optional(epic_file)
        if epic_data is None:
            raise PreconditionError(
                f"archive-epic: epic '{slug}' not found",
                details={"slug": slug, "path": str(epic_file)},
            )
        if epic_data.get("status") == "archived":
            raise PreconditionError(
                f"archive-epic: epic '{slug}' is already archived",
                details={"slug": slug, "status": "archived"},
            )

        now = now_utc()
        # Record the pre-archive status so unarchive can restore it (R4 edge
        # case: round-trip archive->unarchive restores the prior status, as
        # archive-feature does). Fallback 'active' only for a store archived
        # before this field existed.
        epic_data["previous_status"] = epic_data.get("status", "active")
        epic_data["status"] = "archived"
        epic_data["updated_at"] = now

        registry = read_json_optional(epics_file) or {"version": "1.0", "epics": []}
        for entry in registry.get("epics", []):
            if entry.get("slug") == slug:
                entry["status"] = "archived"
                entry["updated_at"] = now
                break

        with Transaction(cfab_dir, lock_files=[epic_file]) as txn:
            txn.write_json(epic_file, epic_data)
            txn.write_json(epics_file, registry)

    except Exception as exc:
        error_mapping.emit_mapped_error("archive-epic", exc)

    env.success(
        "archive-epic",
        statuses={slug: "archived"},
        files_touched=[str(epic_file), str(epics_file)],
    )


# ---------------------------------------------------------------------------
# unarchive-epic — inverse of archive-epic (R4)
# ---------------------------------------------------------------------------

@click.command("unarchive-epic")
@click.argument("slug")
@click.pass_context
def unarchive_epic(ctx: click.Context, slug: str) -> None:
    """Unarchive a previously-archived epic, restoring its prior status.

    CASCADE:
      EDIT epic.json status=<previous_status> -> EDIT epics.json registry [D7].

    Unarchiving an epic that is not currently archived is a precondition
    error (exit 1), not a silent ok:true. Restores the status recorded by
    archive-epic in `previous_status` (falling back to 'active' if absent,
    e.g. a store archived before this field existed).
    """
    cfab_dir: Path = ctx.obj.get("cfab_dir", CFAB_DIR)
    planning_dir = cfab_dir / "planning"
    epics_file = planning_dir / "epics.json"
    epic_dir = planning_dir / "epics" / slug
    epic_file = epic_dir / "epic.json"

    try:
        epic_data = read_json_optional(epic_file)
        if epic_data is None:
            raise PreconditionError(
                f"unarchive-epic: epic '{slug}' not found",
                details={"slug": slug, "path": str(epic_file)},
            )
        if epic_data.get("status") != "archived":
            raise PreconditionError(
                f"unarchive-epic: epic '{slug}' is not archived (status: "
                f"{epic_data.get('status')!r})",
                details={"slug": slug, "status": epic_data.get("status")},
            )

        now = now_utc()
        # Restore the status recorded at archive time; 'active' is only a
        # fallback for a legacy store archived before previous_status existed.
        restored_status = epic_data.pop("previous_status", None) or "active"
        epic_data["status"] = restored_status
        epic_data["updated_at"] = now

        registry = read_json_optional(epics_file) or {"version": "1.0", "epics": []}
        for entry in registry.get("epics", []):
            if entry.get("slug") == slug:
                entry["status"] = restored_status
                entry["updated_at"] = now
                break

        with Transaction(cfab_dir, lock_files=[epic_file]) as txn:
            txn.write_json(epic_file, epic_data)
            txn.write_json(epics_file, registry)

    except Exception as exc:
        error_mapping.emit_mapped_error("unarchive-epic", exc)

    env.success(
        "unarchive-epic",
        statuses={slug: restored_status},
        files_touched=[str(epic_file), str(epics_file)],
    )


# ---------------------------------------------------------------------------
# refine-epic
# ---------------------------------------------------------------------------

@click.command("refine-epic")
@click.argument("slug")
@click.option("--name", "new_name", default=None, help="New epic display name (syncs epics.json).")
@click.option(
    "--description",
    "description",
    default=None,
    help="Short description prose; description.md becomes '# {name}' + this text.",
)
@click.option(
    "--body-file",
    "body_file",
    default=None,
    help="Path to a full description.md replacement, or '-' for stdin. Mutually exclusive with --description.",
)
@click.pass_context
def refine_epic(
    ctx: click.Context,
    slug: str,
    new_name: str | None,
    description: str | None,
    body_file: str | None,
) -> None:
    """Refine an epic's name and/or description.md. Status-preserving.

    CASCADE:
      EDIT epic.json (name/updated_at) -> W description.md -> EDIT epics.json entry.
    """
    cfab_dir: Path = ctx.obj.get("cfab_dir", CFAB_DIR)
    planning_dir = cfab_dir / "planning"
    epics_file = planning_dir / "epics.json"
    epic_dir = planning_dir / "epics" / slug
    epic_file = epic_dir / "epic.json"
    description_file = epic_dir / "description.md"

    try:
        if new_name is None and description is None and body_file is None:
            raise PreconditionError(
                "refine-epic: nothing to refine — pass --name, --description, or --body-file",
                details={"slug": slug},
                code="VALIDATION_ERROR",
            )
        if description is not None and body_file is not None:
            raise PreconditionError(
                "refine-epic: --description and --body-file are mutually exclusive",
                details={"slug": slug},
                code="VALIDATION_ERROR",
            )

        description_content: str | None = None
        if body_file is not None:
            if body_file == "-":
                description_content = sys.stdin.read()
            else:
                bp = Path(body_file)
                if not bp.exists():
                    raise PreconditionError(
                        f"refine-epic: body-file not found: {body_file}",
                        details={"body_file": body_file},
                    )
                description_content = bp.read_text(encoding="utf-8")

        epic_data = read_json_optional(epic_file)
        if epic_data is None:
            raise PreconditionError(
                f"refine-epic: epic '{slug}' not found",
                details={"slug": slug, "path": str(epic_file)},
            )

        now = now_utc()
        if new_name is not None:
            epic_data["name"] = new_name
        epic_data["updated_at"] = now

        if description is not None:
            description_content = f"# {epic_data.get('name', slug)}\n\n{description}\n"

        registry = read_json_optional(epics_file) or {"version": "1.0", "epics": []}
        for entry in registry.get("epics", []):
            if entry.get("slug") == slug:
                if new_name is not None:
                    entry["name"] = new_name
                entry["updated_at"] = now
                break

        touched = [str(epic_file), str(epics_file)]
        if description_content is not None:
            touched.append(str(description_file))

        with Transaction(cfab_dir, lock_files=[epic_file]) as txn:
            txn.write_json(epic_file, epic_data)
            txn.write_json(epics_file, registry)
            if description_content is not None:
                txn.write_markdown(description_file, description_content)

    except (PreconditionError,) as exc:
        env.error("refine-epic", exc.code, exc.message, exc.details, exit_code=env.EXIT_VALIDATION)
    except Exception as exc:
        env.error("refine-epic", env.EC_IO, str(exc), exit_code=env.EXIT_IO)

    env.success(
        "refine-epic",
        statuses={slug: "refined"},
        files_touched=touched,
    )
