"""candidate explore|remove verbs (R5, §5.3).

explore:
  DESTRUCTIVE full-file overwrite of CANDIDATES.json [+P8]
  NOT MCP-indexed — direct path only, no reindex hook.

remove:
  read-drop-write CANDIDATES.json.
  NOT MCP-indexed.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import click

from ...config import CFAB_DIR
from ...engine.transaction import Transaction
from ...io.json_ops import read_json_optional
from ...validation.errors import PreconditionError
from ... import envelope as env
from .arguments import safe_id


def _candidates_path(cfab_dir: Path, project_id: str) -> Path:
    return cfab_dir / "knowledge" / "projects" / project_id / "systems" / "CANDIDATES.json"


@click.group("candidate")
def candidate_group() -> None:
    """Knowledge-layer candidate verbs (explore, remove)."""


@candidate_group.command("explore")
@click.argument("project_id", callback=safe_id)
@click.option(
    "--candidates-file",
    "candidates_file",
    default="-",
    help="Path to JSON file containing the full candidates list, or '-' for stdin.",
)
@click.pass_context
def candidate_explore(
    ctx: click.Context,
    project_id: str,
    candidates_file: str,
) -> None:
    """Destructively overwrite CANDIDATES.json with new candidates.

    NOT MCP-indexed — no [hook reindex] is called [+P8].
    """
    cfab_dir: Path = ctx.obj.get("cfab_dir", CFAB_DIR)
    candidates_path = _candidates_path(cfab_dir, project_id)

    # Read candidates body
    try:
        if candidates_file == "-":
            raw = sys.stdin.read()
        else:
            bp = Path(candidates_file)
            if not bp.exists():
                raise PreconditionError(
                    f"candidate explore: candidates-file not found: {candidates_file}",
                    details={"candidates_file": candidates_file},
                )
            raw = bp.read_text(encoding="utf-8")
    except PreconditionError:
        raise
    except Exception as exc:
        env.error("candidate explore", env.EC_IO, str(exc), exit_code=env.EXIT_IO)

    try:
        try:
            candidates_data = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise PreconditionError(
                f"candidate explore: invalid JSON: {exc}",
                details={"error": str(exc)},
            )

        # Destructive full-file overwrite [+P8]
        with Transaction(cfab_dir) as txn:
            txn.write_json(candidates_path, candidates_data)

        # NOT MCP-indexed — no _hook_reindex() call

    except (PreconditionError,) as exc:
        env.error("candidate explore", exc.code, exc.message, exc.details, exit_code=env.EXIT_VALIDATION)
    except Exception as exc:
        env.error("candidate explore", env.EC_IO, str(exc), exit_code=env.EXIT_IO)

    env.success(
        "candidate explore",
        statuses={project_id: "candidates-overwritten"},
        files_touched=[str(candidates_path)],
    )


@candidate_group.command("remove")
@click.argument("project_id", callback=safe_id)
@click.argument("candidate_slug")
@click.pass_context
def candidate_remove(
    ctx: click.Context,
    project_id: str,
    candidate_slug: str,
) -> None:
    """Remove a candidate from CANDIDATES.json (read-drop-write).

    NOT MCP-indexed.
    """
    cfab_dir: Path = ctx.obj.get("cfab_dir", CFAB_DIR)
    candidates_path = _candidates_path(cfab_dir, project_id)

    try:
        candidates_data = read_json_optional(candidates_path)
        if candidates_data is None:
            raise PreconditionError(
                f"candidate remove: CANDIDATES.json not found for project '{project_id}'",
                details={"project_id": project_id, "path": str(candidates_path)},
            )

        # Drop the candidate entry
        candidates_list = candidates_data.get("candidates", candidates_data)
        if isinstance(candidates_list, list):
            original_len = len(candidates_list)
            candidates_list = [c for c in candidates_list if c.get("slug") != candidate_slug]
            if len(candidates_list) == original_len:
                raise PreconditionError(
                    f"candidate remove: slug '{candidate_slug}' not found in CANDIDATES.json",
                    details={"candidate_slug": candidate_slug},
                )
            if isinstance(candidates_data, list):
                new_data = candidates_list
            else:
                candidates_data["candidates"] = candidates_list
                new_data = candidates_data
        else:
            raise PreconditionError(
                f"candidate remove: unexpected CANDIDATES.json structure",
                details={"structure_type": type(candidates_list).__name__},
            )

        with Transaction(cfab_dir) as txn:
            txn.write_json(candidates_path, new_data)

        # NOT MCP-indexed

    except (PreconditionError,) as exc:
        env.error("candidate remove", exc.code, exc.message, exc.details, exit_code=env.EXIT_VALIDATION)
    except Exception as exc:
        env.error("candidate remove", env.EC_IO, str(exc), exit_code=env.EXIT_IO)

    env.success(
        "candidate remove",
        statuses={candidate_slug: "removed"},
        files_touched=[str(candidates_path)],
    )
