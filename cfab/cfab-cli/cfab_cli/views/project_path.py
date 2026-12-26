"""``cfab project path <id>`` — path resolution (R4/R6).

Returns ``{project_id, path, branch, exists, folder, source}`` for a project,
replacing the MCP's ``get_project_path``.  The path comes from the shared
resolver (``cfab_cli.project_resolver``): the stored folder name mapped
through this machine's ``local.json``.  An unresolved project is still a
success, with ``path: null``.  The returned path may point outside the
gate — the agent then uses its Read tool directly.  No source-file bytes
are returned.

R6 (C5 one-call path joiner) adds an additive ``--source <rel>`` option: when
given, ``path`` becomes the ONE joined absolute path (project root +
normalized ``source_path``) instead of the bare project root, with
server-side leading-slash normalization and its own ``exists`` check — so
the app makes one call instead of two-plus-string-join for a code-map "open
source" navigation. Bare ``project path <id>`` (no ``--source``) is
byte-for-byte unchanged.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import click

from .. import envelope as env
from ..config import CFAB_DIR
from .knowledge_reader import KnowledgeReader


@click.group("project", cls=env.GatewayGroup)
def project_group() -> None:
    """Source-code project utilities (read-only)."""


@project_group.command("path")
@click.argument("project_id")
@click.option(
    "--source",
    "source_path",
    default=None,
    help=(
        "Relative source-code path to join onto the project root, returning "
        "ONE absolute path (server-side leading-slash normalization) with its "
        "own exists check (C5) — e.g. --source src/api or --source /src/api "
        "(equivalent). Additive: omitting this flag leaves bare `project path` "
        "unchanged."
    ),
)
@click.pass_context
def project_path(ctx: click.Context, project_id: str, source_path: str | None) -> None:
    """Resolve a project's source-repo path, branch, and existence.

    Bare (no --source): returns {project_id, path, branch, exists} — the
    project root, unchanged from before R6. The path may point outside
    ~/.cfab/ — it is a map for the agent's own Read tool, not file content.

    With --source <rel>: `path` becomes the joined absolute path (root +
    normalized rel) and `exists` reflects that joined path instead of the
    bare root; `source_path` is echoed back normalized.
    """
    cfab_dir: Path = ctx.obj.get("cfab_dir", CFAB_DIR)
    kr = KnowledgeReader(knowledge_root=cfab_dir / "knowledge")

    result = kr.get_project_path(project_id)
    if result is None:
        available = [p["id"] for p in kr.list_projects()]
        env.error(
            verb="project path",
            code=env.EC_VALIDATION,
            message=f"Project '{project_id}' not found in the knowledge registry.",
            details={"available_projects": available},
        )

    if source_path is not None:
        normalized = source_path.lstrip("/")
        joined = Path(result["path"]) / normalized if result["path"] is not None else None
        result = {
            **result,
            "path": str(joined) if joined is not None else None,
            "exists": joined.exists() if joined is not None else False,
            "source_path": normalized,
        }

    payload = {
        "ok": True,
        "verb": "project path",
        "data": result,
    }
    sys.stdout.write(json.dumps(payload, indent=2))
    sys.stdout.write("\n")
    sys.stdout.flush()
    sys.exit(0)
