"""integration add|refine|sync|delete verbs (R5, §5.3).

CASCADE:
  W/E/DELETE integrations/{id}.md
  -> EDIT integrations/index.json (global) [+P10]
  Never per-project files.
  -> [hook reindex]

R4/G14: integration add now writes an id-keyed entry with the full agent
schema: {id, name, description, type, projects[], status, documented_at}.
Validation: project existence (against projects.json), min-2 projects,
enum membership (type/status), unique id.
"""

from __future__ import annotations

import sys
from pathlib import Path

import click

from ...config import CFAB_DIR
from ...engine.hooks import now_utc
from ...engine.transaction import Transaction
from ...io.json_ops import read_json_optional
from ...validation.errors import PreconditionError
from ... import envelope as env
from .arguments import safe_id

# Global integrations index — not per-project [+P10]
_INTEGRATIONS_INDEX = "integrations/index.json"

# Enumerated values for integration type and status (R4/G14)
_INTEGRATION_TYPES = frozenset({
    "rest_api", "graphql", "grpc", "message_queue", "database",
    "websocket", "event_stream", "file_exchange", "shared_auth", "custom",
})
_INTEGRATION_STATUSES = frozenset({"active", "deprecated", "planned"})


def _hook_reindex(cfab_dir: "Path | None" = None) -> None:
    """Replay any pending journal markers (startup/next-op seam, R3)."""
    if cfab_dir is None:
        from ...config import CFAB_DIR as _cd
        cfab_dir = _cd
    from ...search import journal
    from ...search.write_through import derive_from_disk
    try:
        journal.replay(cfab_dir, derive_from_disk)
    except Exception:
        import logging
        logging.getLogger("cfab.verbs.integration").warning(
            "journal replay failed (non-fatal)", exc_info=True
        )


def _integrations_index_path(cfab_dir: Path) -> Path:
    return cfab_dir / "knowledge" / "integrations" / "index.json"


def _integration_file_path(cfab_dir: Path, slug: str) -> Path:
    return cfab_dir / "knowledge" / "integrations" / f"{slug}.md"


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
    # still reports ok:true — same failure class as the system-sync
    # bodyless near-miss.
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


@click.group("integration")
def integration_group() -> None:
    """Knowledge-layer integration verbs (add, refine, sync, delete)."""


@integration_group.command("add")
@click.argument("integration_id", callback=safe_id)
@click.option("--name", default="", help="Integration display name")
@click.option("--body-file", "body_file", default="-", help="Path to integration markdown content.")
@click.option(
    "--projects",
    "projects_csv",
    default="",
    help="REQUIRED. Comma-separated list of ≥2 project IDs participating in this integration (R4/G14).",
)
@click.option(
    "--type",
    "integration_type",
    default="",
    help=(
        "REQUIRED. Integration type enum (R4/G14). One of: "
        "rest_api, graphql, grpc, message_queue, database, "
        "websocket, event_stream, file_exchange, shared_auth, custom."
    ),
)
@click.option(
    "--status",
    "integration_status",
    default="",
    help="REQUIRED. Integration status enum (R4/G14). One of: active, deprecated, planned.",
)
@click.option(
    "--description",
    "description",
    default="",
    help="Short description of this integration (R4/G14).",
)
@click.pass_context
def integration_add(
    ctx: click.Context,
    integration_id: str,
    name: str,
    body_file: str,
    projects_csv: str,
    integration_type: str,
    integration_status: str,
    description: str,
) -> None:
    """Add a new cross-project integration.

    Writes integrations/{id}.md and updates the global integrations/index.json
    using an id-keyed entry that matches the agent schema (R4/G14):
      {id, name, description, type, projects[], status, documented_at}

    Validates:
    - --projects must list ≥2 comma-separated project IDs
    - each project ID must exist in projects.json
    - --type must be a recognised enum value
    - --status must be a recognised enum value
    - integration_id must be unique in the index
    """
    cfab_dir: Path = ctx.obj.get("cfab_dir", CFAB_DIR)
    integ_file = _integration_file_path(cfab_dir, integration_id)
    index_file = _integrations_index_path(cfab_dir)
    projects_json = cfab_dir / "knowledge" / "projects.json"

    content = _read_body("integration add", body_file)

    # Parse projects list
    projects_list: list[str] = (
        [p.strip() for p in projects_csv.split(",") if p.strip()]
        if projects_csv
        else []
    )

    try:
        # Validation: unique id
        index_data = read_json_optional(index_file) or {"integrations": []}
        existing_ids = {i.get("id") for i in index_data.get("integrations", [])}
        if integration_id in existing_ids:
            raise PreconditionError(
                f"integration add: id '{integration_id}' already exists in the index",
                details={"id": integration_id},
                code="VALIDATION_ERROR",
            )

        # Validation: --projects is REQUIRED and must list ≥2 project IDs
        # (R4/G14, W1).  The verb is the sole gatekeeper post-migration — no
        # IntegrationModel backstops `cfab validate` — so a degenerate
        # integration (empty projects/type/status) must be rejected here.
        if len(projects_list) < 2:
            raise PreconditionError(
                "integration add: --projects is required and must list ≥2 project IDs",
                details={"projects": projects_list},
                code="VALIDATION_ERROR",
            )

        # Validation: every project ID must exist in projects.json
        projects_data = read_json_optional(projects_json) or {"projects": []}
        known_ids = {p.get("id") for p in projects_data.get("projects", [])}
        unknown = [pid for pid in projects_list if pid not in known_ids]
        if unknown:
            raise PreconditionError(
                f"integration add: unknown project IDs: {unknown}",
                details={"unknown_projects": unknown, "known_projects": sorted(known_ids)},
                code="VALIDATION_ERROR",
            )

        # Validation: --type is REQUIRED and must be a recognised enum (R4/G14, W1)
        if not integration_type:
            raise PreconditionError(
                "integration add: --type is required",
                details={"valid_types": sorted(_INTEGRATION_TYPES)},
                code="VALIDATION_ERROR",
            )
        if integration_type not in _INTEGRATION_TYPES:
            raise PreconditionError(
                f"integration add: invalid type '{integration_type}'",
                details={
                    "type": integration_type,
                    "valid_types": sorted(_INTEGRATION_TYPES),
                },
                code="VALIDATION_ERROR",
            )

        # Validation: --status is REQUIRED and must be a recognised enum (R4/G14, W1)
        if not integration_status:
            raise PreconditionError(
                "integration add: --status is required",
                details={"valid_statuses": sorted(_INTEGRATION_STATUSES)},
                code="VALIDATION_ERROR",
            )
        if integration_status not in _INTEGRATION_STATUSES:
            raise PreconditionError(
                f"integration add: invalid status '{integration_status}'",
                details={
                    "status": integration_status,
                    "valid_statuses": sorted(_INTEGRATION_STATUSES),
                },
                code="VALIDATION_ERROR",
            )

        now = now_utc()
        # Write id-keyed entry matching the agent schema (R4/G14)
        index_data.setdefault("integrations", []).append({
            "id": integration_id,
            "name": name or integration_id,
            "description": description,
            "type": integration_type,
            "projects": projects_list,
            "status": integration_status,
            "documented_at": now,
        })
        index_data["updated_at"] = now

        from ...search.write_through import derive_from_disk
        from ...search import journal

        with Transaction(cfab_dir) as txn:
            txn.write_markdown(integ_file, content)
            txn.write_json(index_file, index_data)
        marker = journal.write_marker(
            cfab_dir,
            written_paths=[(integ_file, "upsert")],
        )
        derive_from_disk(cfab_dir, written_paths=[integ_file])
        if marker is not None:
            journal.clear(marker)

        _hook_reindex(cfab_dir)

    except (PreconditionError,) as exc:
        env.error("integration add", exc.code, exc.message, exc.details, exit_code=env.EXIT_VALIDATION)
    except Exception as exc:
        env.error("integration add", env.EC_IO, str(exc), exit_code=env.EXIT_IO)

    env.success(
        "integration add",
        statuses={integration_id: "added"},
        files_touched=[str(integ_file), str(index_file)],
    )


@integration_group.command("refine")
@click.argument("integration_id", callback=safe_id)
@click.option("--body-file", "body_file", default="-", help="Path to updated integration markdown content.")
@click.pass_context
def integration_refine(
    ctx: click.Context,
    integration_id: str,
    body_file: str,
) -> None:
    """Refine (update) an existing integration's documentation."""
    cfab_dir: Path = ctx.obj.get("cfab_dir", CFAB_DIR)
    integ_file = _integration_file_path(cfab_dir, integration_id)

    content = _read_body("integration refine", body_file)

    try:
        if not integ_file.exists():
            raise PreconditionError(
                f"integration refine: integration '{integration_id}' not found at {integ_file}",
                details={"id": integration_id, "path": str(integ_file)},
            )

        from ...search.write_through import derive_from_disk
        from ...search import journal

        with Transaction(cfab_dir) as txn:
            txn.write_markdown(integ_file, content)
        marker = journal.write_marker(
            cfab_dir,
            written_paths=[(integ_file, "upsert")],
        )
        derive_from_disk(cfab_dir, written_paths=[integ_file])
        if marker is not None:
            journal.clear(marker)

        _hook_reindex(cfab_dir)

    except (PreconditionError,) as exc:
        env.error("integration refine", exc.code, exc.message, exc.details, exit_code=env.EXIT_VALIDATION)
    except Exception as exc:
        env.error("integration refine", env.EC_IO, str(exc), exit_code=env.EXIT_IO)

    env.success(
        "integration refine",
        statuses={integration_id: "refined"},
        files_touched=[str(integ_file)],
    )


@integration_group.command("sync")
@click.argument("integration_id", callback=safe_id)
@click.option("--name", "name", default=None, help="New integration display name.")
@click.option("--description", "description", default=None, help="New short description.")
@click.option(
    "--type",
    "integration_type",
    default=None,
    help=(
        "New integration type enum. One of: rest_api, graphql, grpc, message_queue, "
        "database, websocket, event_stream, file_exchange, shared_auth, custom."
    ),
)
@click.option(
    "--status",
    "integration_status",
    default=None,
    help="New integration status enum. One of: active, deprecated, planned.",
)
@click.option(
    "--projects",
    "projects_csv",
    default=None,
    help="Comma-separated list of ≥2 project IDs (replaces the participant list).",
)
@click.option(
    "--body-file",
    "body_file",
    default=None,
    help="Optional path to updated integration markdown content, or '-' for stdin.",
)
@click.pass_context
def integration_sync(
    ctx: click.Context,
    integration_id: str,
    name: str | None,
    description: str | None,
    integration_type: str | None,
    integration_status: str | None,
    projects_csv: str | None,
    body_file: str | None,
) -> None:
    """Sync an integration's registry metadata (and optionally its .md).

    Updates only the fields you pass on the id-keyed integrations/index.json
    entry: name, description, type, status, projects[].  Enum and project-
    existence validation matches `integration add`; `documented_at` is
    preserved and the entry's `updated_at` advances.  Pass --body-file to also
    rewrite the .md in the same call.
    """
    cfab_dir: Path = ctx.obj.get("cfab_dir", CFAB_DIR)
    integ_file = _integration_file_path(cfab_dir, integration_id)
    index_file = _integrations_index_path(cfab_dir)
    projects_json = cfab_dir / "knowledge" / "projects.json"

    content: str | None = None
    if body_file is not None:
        content = _read_body("integration sync", body_file)

    try:
        provided = [
            v for v in (name, description, integration_type, integration_status, projects_csv, body_file)
            if v is not None
        ]
        if not provided:
            raise PreconditionError(
                "integration sync: nothing to sync — pass at least one of --name, "
                "--description, --type, --status, --projects, or --body-file",
                details={"id": integration_id},
                code="VALIDATION_ERROR",
            )

        index_data = read_json_optional(index_file) or {"integrations": []}
        entry = None
        for i in index_data.get("integrations", []):
            if i.get("id") == integration_id:
                entry = i
                break
        if entry is None:
            available = [i.get("id") for i in index_data.get("integrations", [])]
            raise PreconditionError(
                f"integration sync: integration '{integration_id}' not found in the index",
                details={"id": integration_id, "available_integrations": available},
            )

        # Enum / participant validation — same gates as `integration add` (W1).
        if integration_type is not None and integration_type not in _INTEGRATION_TYPES:
            raise PreconditionError(
                f"integration sync: invalid type '{integration_type}'",
                details={"type": integration_type, "valid_types": sorted(_INTEGRATION_TYPES)},
                code="VALIDATION_ERROR",
            )
        if integration_status is not None and integration_status not in _INTEGRATION_STATUSES:
            raise PreconditionError(
                f"integration sync: invalid status '{integration_status}'",
                details={"status": integration_status, "valid_statuses": sorted(_INTEGRATION_STATUSES)},
                code="VALIDATION_ERROR",
            )
        if projects_csv is not None:
            projects_list = [p.strip() for p in projects_csv.split(",") if p.strip()]
            if len(projects_list) < 2:
                raise PreconditionError(
                    "integration sync: --projects must list ≥2 project IDs",
                    details={"projects": projects_list},
                    code="VALIDATION_ERROR",
                )
            projects_data = read_json_optional(projects_json) or {"projects": []}
            known_ids = {p.get("id") for p in projects_data.get("projects", [])}
            unknown = [pid for pid in projects_list if pid not in known_ids]
            if unknown:
                raise PreconditionError(
                    f"integration sync: unknown project IDs: {unknown}",
                    details={"unknown_projects": unknown, "known_projects": sorted(known_ids)},
                    code="VALIDATION_ERROR",
                )
            entry["projects"] = projects_list

        if name is not None:
            entry["name"] = name
        if description is not None:
            entry["description"] = description
        if integration_type is not None:
            entry["type"] = integration_type
        if integration_status is not None:
            entry["status"] = integration_status

        now = now_utc()
        # documented_at is preserved; the entry's own updated_at advances.
        entry["updated_at"] = now
        index_data["updated_at"] = now

        touched = [str(index_file)]

        if content is not None:
            if not integ_file.exists():
                raise PreconditionError(
                    f"integration sync: integration doc not found at {integ_file}",
                    details={"id": integration_id, "path": str(integ_file)},
                )
            from ...search.write_through import derive_from_disk
            from ...search import journal

            with Transaction(cfab_dir) as txn:
                txn.write_markdown(integ_file, content)
                txn.write_json(index_file, index_data)
            marker = journal.write_marker(
                cfab_dir,
                written_paths=[(integ_file, "upsert")],
            )
            derive_from_disk(cfab_dir, written_paths=[integ_file])
            if marker is not None:
                journal.clear(marker)
            touched.insert(0, str(integ_file))
        else:
            # Metadata-only sync — index.json is not search-indexed, no journal.
            with Transaction(cfab_dir) as txn:
                txn.write_json(index_file, index_data)

        _hook_reindex(cfab_dir)

    except (PreconditionError,) as exc:
        env.error("integration sync", exc.code, exc.message, exc.details, exit_code=env.EXIT_VALIDATION)
    except Exception as exc:
        env.error("integration sync", env.EC_IO, str(exc), exit_code=env.EXIT_IO)

    env.success(
        "integration sync",
        statuses={integration_id: "synced"},
        files_touched=touched,
    )


@integration_group.command("delete")
@click.argument("integration_id", callback=safe_id)
@click.pass_context
def integration_delete(
    ctx: click.Context,
    integration_id: str,
) -> None:
    """Delete an integration and remove it from the global index."""
    cfab_dir: Path = ctx.obj.get("cfab_dir", CFAB_DIR)
    integ_file = _integration_file_path(cfab_dir, integration_id)
    index_file = _integrations_index_path(cfab_dir)

    try:
        if not integ_file.exists():
            raise PreconditionError(
                f"integration delete: integration '{integration_id}' not found",
                details={"id": integration_id},
            )

        now = now_utc()
        index_data = read_json_optional(index_file) or {"integrations": []}
        index_data["integrations"] = [
            i for i in index_data.get("integrations", [])
            if i.get("id") != integration_id
        ]
        index_data["updated_at"] = now

        # File-first delete ordering (R4/W-3): unlink is the authoritative act;
        # journal marker drives index derive so replay converges to
        # "file absent => index row absent".
        from ...search.write_through import derive_from_disk
        from ...search import journal

        with Transaction(cfab_dir) as txn:
            txn.write_json(index_file, index_data)
        marker = journal.write_marker(
            cfab_dir,
            deleted_paths=[integ_file],
        )
        integ_file.unlink(missing_ok=True)
        derive_from_disk(cfab_dir, deleted_paths=[integ_file])
        if marker is not None:
            journal.clear(marker)

        _hook_reindex(cfab_dir)

    except (PreconditionError,) as exc:
        env.error("integration delete", exc.code, exc.message, exc.details, exit_code=env.EXIT_VALIDATION)
    except Exception as exc:
        env.error("integration delete", env.EC_IO, str(exc), exit_code=env.EXIT_IO)

    env.success(
        "integration delete",
        statuses={integration_id: "deleted"},
        files_touched=[str(integ_file), str(index_file)],
    )
