"""system add|refine|sync|delete verbs (R5, §5.3).

CASCADE:
  W/E/DELETE systems/{slug}.md
  -> EDIT index.json systems[] partition ONLY + own files[] entries [D10/P6]
  -> [hook reindex]

index.json 3-writer partition (D10/P6):
  system * writes ONLY systems[] — never files[]+components[].
  Enforced by construction: the code only touches index_data["systems"].
"""

from __future__ import annotations

import sys
from pathlib import Path

import click

from ...config import CFAB_DIR
from ...engine.hooks import now_utc
from ...engine.transaction import Transaction
from ...io.json_ops import read_json_optional
from ...io.markdown_ops import read_markdown_optional
from ...validation.errors import PreconditionError
from ... import envelope as env
from .arguments import safe_id


def _hook_reindex(cfab_dir: "Path | None" = None) -> None:
    """Replay any pending journal markers (startup/next-op seam, R3).

    Runs idempotent journal replay so any SQLite derives that were interrupted
    by a prior crash are re-derived from the committed files on disk.  Called
    after every content-mutating verb as the next-op seam.

    Args:
        cfab_dir: Store root to replay against.  Defaults to the global
                    ``CFAB_DIR`` (re-imported each call so env-var overrides
                    in tests are honoured).
    """
    if cfab_dir is None:
        from ...config import CFAB_DIR as _cd
        cfab_dir = _cd
    from ...search import journal
    from ...search.write_through import derive_from_disk
    try:
        journal.replay(cfab_dir, derive_from_disk)
    except Exception:
        import logging
        logging.getLogger("cfab.verbs.system").warning(
            "journal replay failed (non-fatal)", exc_info=True
        )


@click.group("system")
def system_group() -> None:
    """Knowledge-layer system verbs (add, refine, sync, delete)."""


def _read_body(verb: str, body_file: str) -> str:
    # Failures are emitted as envelopes directly (env.error exits) because
    # the verbs call this helper before their own try/except blocks.
    try:
        if body_file == "-":
            content = sys.stdin.read()
        else:
            bp = Path(body_file)
            if not bp.exists():
                env.error(
                    verb,
                    "PRECONDITION_ERROR",
                    f"{verb}: body-file not found: {body_file}",
                    details={"body_file": body_file},
                    exit_code=env.EXIT_VALIDATION,
                )
            content = bp.read_text(encoding="utf-8")
    except Exception as exc:
        env.error(verb, env.EC_IO, str(exc), exit_code=env.EXIT_IO)
    # A zero-byte body would truncate the doc on disk while the envelope
    # still reports ok:true — the sync-without---body-file near-miss.
    if not content.strip():
        hint = (
            " (stdin was empty — was --body-file forgotten?)"
            if body_file == "-"
            else ""
        )
        env.error(
            verb,
            "VALIDATION_ERROR",
            f"{verb}: body is empty — refusing to write a zero-byte doc{hint}",
            details={"body_file": body_file},
            exit_code=env.EXIT_VALIDATION,
        )
    return content


@system_group.command("add")
@click.argument("project_id", callback=safe_id)
@click.argument("system_slug", callback=safe_id)
@click.option("--body-file", "body_file", default="-", help="Path to system markdown content.")
@click.option("--name", default="", help="System display name")
@click.option(
    "--entry-points",
    "entry_points",
    default="",
    help="Comma-separated list of ≤3 entry-point file paths (R3/G12).",
)
@click.option(
    "--indexed",
    "indexed",
    default="",
    help="Git commit SHA when this system was last indexed (R3/G12).",
)
@click.option(
    "--description",
    "description",
    default="",
    help="Short description of this system (R3/G12).",
)
@click.pass_context
def system_add(
    ctx: click.Context,
    project_id: str,
    system_slug: str,
    body_file: str,
    name: str,
    entry_points: str,
    indexed: str,
    description: str,
) -> None:
    """Add a new system to a project's knowledge index.

    Aligns the systems[] entry shape with the agent schema:
      {slug, name, description, entry_points, indexed}
    Pass --entry-points as a comma-separated list (≤3), --indexed as the
    agent-computed git SHA, and --description for the system summary (R3/G12).
    """
    cfab_dir: Path = ctx.obj.get("cfab_dir", CFAB_DIR)
    knowledge_dir = cfab_dir / "knowledge"
    proj_dir = knowledge_dir / "projects" / project_id
    systems_dir = proj_dir / "systems"
    system_file = systems_dir / f"{system_slug}.md"
    index_json = proj_dir / "index.json"

    content = _read_body("system add", body_file)

    # Parse entry_points: comma-separated string → list (≤3 items).
    entry_points_list: list[str] = (
        [ep.strip() for ep in entry_points.split(",") if ep.strip()]
        if entry_points
        else []
    )

    try:
        # Validation: --entry-points bound (R3/G12, W2) — the help text and RD
        # advertise "≤3"; enforce it so the verb does not silently persist more.
        if len(entry_points_list) > 3:
            raise PreconditionError(
                "system add: --entry-points accepts at most 3 paths",
                details={"entry_points": entry_points_list, "count": len(entry_points_list)},
                code="VALIDATION_ERROR",
            )

        # index.json — systems[] partition ONLY [D10/P6]
        # Entry shape aligned with agent schema: {slug, name, description, entry_points, indexed}
        index_data = read_json_optional(index_json) or {}
        now = now_utc()
        systems = index_data.get("systems", [])

        # Validation: unique slug (parity with `integration add`).  A blind
        # append after a partial failure leaves a duplicate systems[] entry
        # that `list systems` (which reads only the .md files) cannot surface.
        if system_slug in {s.get("slug") for s in systems} or system_file.exists():
            raise PreconditionError(
                f"system add: system '{system_slug}' already exists — use "
                "`system refine`/`system sync` to update it, or `system delete` first",
                details={"system_slug": system_slug},
                code="VALIDATION_ERROR",
            )

        systems.append({
            "slug": system_slug,
            "name": name or system_slug,
            "description": description,
            "entry_points": entry_points_list,
            "indexed": indexed,
        })
        index_data["systems"] = systems
        index_data["updated_at"] = now

        # File-first ordering (R1/R3): Transaction commits the .md first;
        # journal marker is written durably after the commit but before the
        # SQLite derive; derive reads from the committed file; marker cleared
        # only after the derive commits.
        from ...search.write_through import derive_from_disk
        from ...search import journal

        with Transaction(cfab_dir, lock_files=[index_json]) as txn:
            txn.write_markdown(system_file, content)
            txn.write_json(index_json, index_data)
        # Transaction committed — .md is on disk.  Write durable journal marker.
        marker = journal.write_marker(
            cfab_dir,
            written_paths=[(system_file, "upsert")],
        )
        # Re-derive the keyword leg from the committed file on disk.
        derive_from_disk(cfab_dir, written_paths=[system_file])
        # Derive committed — clear the journal marker.
        if marker is not None:
            journal.clear(marker)

        _hook_reindex(cfab_dir)

    except (PreconditionError,) as exc:
        env.error("system add", exc.code, exc.message, exc.details, exit_code=env.EXIT_VALIDATION)
    except Exception as exc:
        env.error("system add", env.EC_IO, str(exc), exit_code=env.EXIT_IO)

    env.success(
        "system add",
        statuses={system_slug: "added"},
        files_touched=[str(system_file), str(index_json)],
    )


@system_group.command("refine")
@click.argument("project_id", callback=safe_id)
@click.argument("system_slug", callback=safe_id)
@click.option("--body-file", "body_file", default="-", help="Path to updated system markdown content.")
@click.pass_context
def system_refine(
    ctx: click.Context,
    project_id: str,
    system_slug: str,
    body_file: str,
) -> None:
    """Refine (update content of) an existing system."""
    cfab_dir: Path = ctx.obj.get("cfab_dir", CFAB_DIR)
    knowledge_dir = cfab_dir / "knowledge"
    system_file = knowledge_dir / "projects" / project_id / "systems" / f"{system_slug}.md"

    content = _read_body("system refine", body_file)

    try:
        if not system_file.exists():
            raise PreconditionError(
                f"system refine: system '{system_slug}' not found at {system_file}",
                details={"system_slug": system_slug, "path": str(system_file)},
            )

        from ...search.write_through import derive_from_disk
        from ...search import journal

        with Transaction(cfab_dir) as txn:
            txn.write_markdown(system_file, content)
        marker = journal.write_marker(
            cfab_dir,
            written_paths=[(system_file, "upsert")],
        )
        derive_from_disk(cfab_dir, written_paths=[system_file])
        if marker is not None:
            journal.clear(marker)

        _hook_reindex(cfab_dir)

    except (PreconditionError,) as exc:
        env.error("system refine", exc.code, exc.message, exc.details, exit_code=env.EXIT_VALIDATION)
    except Exception as exc:
        env.error("system refine", env.EC_IO, str(exc), exit_code=env.EXIT_IO)

    env.success(
        "system refine",
        statuses={system_slug: "refined"},
        files_touched=[str(system_file)],
    )


@system_group.command("sync")
@click.argument("project_id", callback=safe_id)
@click.argument("system_slug", callback=safe_id)
@click.option(
    "--body-file",
    "body_file",
    default=None,
    help=(
        "Optional path to synced system markdown content, or '-' for stdin. "
        "Omit for a metadata-only sync (the .md is left untouched)."
    ),
)
@click.option(
    "--files-json",
    "files_json",
    default=None,
    help=(
        "JSON array of per-system files[] entries. Omit to leave the entry's "
        "files list untouched (no key is injected); pass '[]' to clear it explicitly."
    ),
)
@click.option(
    "--name",
    "name",
    default="",
    help="New system display name (renames the systems[] entry).",
)
@click.option(
    "--entry-points",
    "entry_points",
    default="",
    help="Comma-separated list of ≤3 entry-point file paths (R3/G12).",
)
@click.option(
    "--indexed",
    "indexed",
    default="",
    help="Git commit SHA when this system was last indexed (R3/G12).",
)
@click.option(
    "--description",
    "description",
    default="",
    help="Short description of this system (R3/G12).",
)
@click.pass_context
def system_sync(
    ctx: click.Context,
    project_id: str,
    system_slug: str,
    body_file: str | None,
    files_json: str | None,
    name: str,
    entry_points: str,
    indexed: str,
    description: str,
) -> None:
    """Sync a system's metadata in index.json (and optionally its .md).

    Updates name/entry_points/indexed/description in the systems[] entry to
    align with the agent schema {slug,name,description,entry_points,indexed}
    (R3/G12).  --name renames the system in place (the slug never changes).
    --files-json sets the entry's per-system files list only when explicitly
    provided — omission never injects or touches the key.  Pass --body-file
    to also rewrite the .md in the same call; omit it for a metadata-only
    sync (parity with `integration sync` — omission never touches the doc).
    """
    import json as _json

    cfab_dir: Path = ctx.obj.get("cfab_dir", CFAB_DIR)
    knowledge_dir = cfab_dir / "knowledge"
    proj_dir = knowledge_dir / "projects" / project_id
    system_file = proj_dir / "systems" / f"{system_slug}.md"
    index_json = proj_dir / "index.json"

    content: str | None = None
    if body_file is not None:
        content = _read_body("system sync", body_file)

    # Parse entry_points: comma-separated string → list (≤3 items).
    entry_points_list: list[str] = (
        [ep.strip() for ep in entry_points.split(",") if ep.strip()]
        if entry_points
        else []
    )

    try:
        # Validation: --entry-points bound (R3/G12, W2) — enforce the advertised
        # "≤3" so sync cannot silently persist more than the documented maximum.
        if len(entry_points_list) > 3:
            raise PreconditionError(
                "system sync: --entry-points accepts at most 3 paths",
                details={"entry_points": entry_points_list, "count": len(entry_points_list)},
                code="VALIDATION_ERROR",
            )

        try:
            new_files = _json.loads(files_json) if files_json is not None else None
        except _json.JSONDecodeError as exc:
            raise PreconditionError(
                f"system sync: invalid files-json: {exc}",
                details={"error": str(exc)},
            )

        if not (
            name
            or entry_points_list
            or indexed
            or description
            or files_json is not None
            or body_file is not None
        ):
            raise PreconditionError(
                "system sync: nothing to sync — pass at least one of --name, "
                "--entry-points, --indexed, --description, --files-json, or "
                "--body-file",
                details={"system_slug": system_slug},
                code="VALIDATION_ERROR",
            )

        if not system_file.exists():
            raise PreconditionError(
                f"system sync: system '{system_slug}' not found",
                details={"system_slug": system_slug},
            )

        now = now_utc()
        index_data = read_json_optional(index_json) or {}
        # Update systems[] entry [D10/P6] — never touch files[]+components[]
        # Persist entry_points/indexed/description alongside files (R3/G12).
        systems = index_data.get("systems", [])
        for sys_entry in systems:
            if sys_entry.get("slug") == system_slug:
                if name:
                    sys_entry["name"] = name
                if entry_points_list:
                    sys_entry["entry_points"] = entry_points_list
                if indexed:
                    sys_entry["indexed"] = indexed
                if description:
                    sys_entry["description"] = description
                # Preserve-if-absent: only touch the per-system files list when
                # the caller explicitly provided --files-json (omission must
                # not inject a phantom "files": [] key — parity-test finding).
                if new_files is not None:
                    sys_entry["files"] = new_files
                break
        index_data["systems"] = systems
        index_data["updated_at"] = now

        touched = [str(index_json)]

        if content is not None:
            from ...search.write_through import derive_from_disk
            from ...search import journal

            with Transaction(cfab_dir, lock_files=[index_json]) as txn:
                txn.write_markdown(system_file, content)
                txn.write_json(index_json, index_data)
            marker = journal.write_marker(
                cfab_dir,
                written_paths=[(system_file, "upsert")],
            )
            derive_from_disk(cfab_dir, written_paths=[system_file])
            if marker is not None:
                journal.clear(marker)
            touched.insert(0, str(system_file))
        else:
            # Metadata-only sync — the .md is untouched, so nothing to journal
            # or re-derive (index.json is not search-indexed).
            with Transaction(cfab_dir, lock_files=[index_json]) as txn:
                txn.write_json(index_json, index_data)

        _hook_reindex(cfab_dir)

    except (PreconditionError,) as exc:
        env.error("system sync", exc.code, exc.message, exc.details, exit_code=env.EXIT_VALIDATION)
    except Exception as exc:
        env.error("system sync", env.EC_IO, str(exc), exit_code=env.EXIT_IO)

    env.success(
        "system sync",
        statuses={system_slug: "synced"},
        files_touched=touched,
    )


@system_group.command("delete")
@click.argument("project_id", callback=safe_id)
@click.argument("system_slug", callback=safe_id)
@click.pass_context
def system_delete(
    ctx: click.Context,
    project_id: str,
    system_slug: str,
) -> None:
    """Delete a system from the knowledge index."""
    cfab_dir: Path = ctx.obj.get("cfab_dir", CFAB_DIR)
    knowledge_dir = cfab_dir / "knowledge"
    proj_dir = knowledge_dir / "projects" / project_id
    system_file = proj_dir / "systems" / f"{system_slug}.md"
    index_json = proj_dir / "index.json"

    try:
        if not system_file.exists():
            raise PreconditionError(
                f"system delete: system '{system_slug}' not found",
                details={"system_slug": system_slug},
            )

        now = now_utc()
        index_data = read_json_optional(index_json) or {}
        # Remove from systems[] — never touch files[]+components[] [D10/P6]
        systems = [s for s in index_data.get("systems", []) if s.get("slug") != system_slug]
        index_data["systems"] = systems
        index_data["updated_at"] = now

        # File-first delete ordering (R4/W-3): the .md unlink is the authoritative
        # act.  Write a durable journal marker so replay can converge to
        # "file absent => index row absent" even after a crash.
        from ...search.write_through import derive_from_disk
        from ...search import journal

        # 1. Commit the index.json update via Transaction.
        with Transaction(cfab_dir, lock_files=[index_json]) as txn:
            txn.write_json(index_json, index_data)
        # 2. Write durable delete marker before the unlink.
        marker = journal.write_marker(
            cfab_dir,
            deleted_paths=[system_file],
        )
        # 3. Unlink the .md — the authoritative act.
        system_file.unlink(missing_ok=True)
        # 4. Re-derive (delete) the index row from the now-absent file.
        derive_from_disk(cfab_dir, deleted_paths=[system_file])
        # 5. Derive committed — clear the journal marker.
        if marker is not None:
            journal.clear(marker)

        _hook_reindex(cfab_dir)

    except (PreconditionError,) as exc:
        env.error("system delete", exc.code, exc.message, exc.details, exit_code=env.EXIT_VALIDATION)
    except Exception as exc:
        env.error("system delete", env.EC_IO, str(exc), exit_code=env.EXIT_IO)

    env.success(
        "system delete",
        statuses={system_slug: "deleted"},
        files_touched=[str(system_file), str(index_json)],
    )
