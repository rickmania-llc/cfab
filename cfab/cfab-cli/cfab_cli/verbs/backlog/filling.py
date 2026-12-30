"""Backlog first-fill commands: gather and fill."""

from __future__ import annotations

import os
from pathlib import Path

import click

from ... import envelope as env
from ... import error_mapping
from ...config import CFAB_DIR
from ...engine import backlog_fill_proposal as bf
from ...engine import backlog_proposal as bp
from ...engine import problem_filing as pf
from ...engine.hooks import now_utc
from ...validation.errors import ValidationError
from . import backlog_group
from .items import read_json_source


def _parse_renames(raw_renames: tuple[str, ...]) -> list[tuple[str, str]]:
    pairs: list[tuple[str, str]] = []
    for entry in raw_renames:
        if "=" not in entry:
            raise ValidationError(
                f"Invalid --rename {entry!r}: expected '<old>=<new>'",
                details={"reason": "bad_rename", "value": entry},
            )
        old, new = entry.split("=", 1)
        pairs.append((old, new))
    return pairs


def _gather_without_file(
    verb: str, cfab_dir: Path, project_id: str, also: list[str], renames: list[tuple[str, str]], *, count: bool, replace: bool, by: str
) -> None:
    """Answer with the numbers of past runs, or keep the gathered problems as a proposal."""
    if count:
        env.data(verb, {"project_id": project_id, **bf.count_past_runs(cfab_dir, project_id, also=also, renames=renames)})
    gathered = pf.gather_project_runs(cfab_dir, project_id, also=also, renames=renames)
    proposal = bf.store_fill(cfab_dir, project_id, gathered, replace=replace, by=by)
    env.success(
        verb, statuses={proposal["id"]: bp.WAITING}, files_touched=[str(bp.proposal_path(cfab_dir, project_id, proposal["id"]))],
        extra={
            "id": proposal["id"], "state": bp.WAITING, "revision": proposal["revision"], "groups": len(gathered["groups"]),
            "already_there": gathered["already_there"], "left_out": gathered["left_out"], "needs_bot": True,
        },
    )


@backlog_group.command("gather")
@click.argument("project_id")
@click.option("--out", "out_path", default=None, help="Output path for the gathered JSON file.")
@click.option("--propose", "propose", is_flag=True, help="Keep what was gathered as a proposal that waits for a bot and the user.")
@click.option("--replace", "replace", is_flag=True, help="With --propose: take the place of a first fill that waits.")
@click.option("--count", "count", is_flag=True, help="Only tell how many problems past runs left; writes nothing.")
@click.option("--also", "also_projects", multiple=True, help="Additional legacy project IDs to treat as this project.")
@click.option("--rename", "renames", multiple=True, help="Prefix rename '<old>=<new>' applied after stripping DIFF.md roots.")
@click.option("--by", default="user")
@click.pass_context
def gather_cmd(
    ctx: click.Context,
    project_id: str,
    out_path: str | None,
    propose: bool,
    replace: bool,
    count: bool,
    also_projects: tuple[str, ...],
    renames: tuple[str, ...],
    by: str,
) -> None:
    """Gather eligible findings from all recorded runs: into a file, as a proposal, or only their numbers."""
    verb = "backlog gather"
    cfab_dir: Path = ctx.obj.get("cfab_dir", CFAB_DIR)
    try:
        if sum((out_path is not None, propose, count)) != 1 or (replace and not propose):
            raise ValidationError(
                "Pass exactly one of --out, --propose and --count (--replace only with --propose)", details={"reason": "bad_input"}
            )
        rename_pairs = _parse_renames(renames)
        if out_path is None:
            _gather_without_file(verb, cfab_dir, project_id, list(also_projects), rename_pairs, count=count, replace=replace, by=by)
        out = Path(os.path.abspath(out_path))
        store_real = cfab_dir.resolve()
        if out.parent.resolve().is_relative_to(store_real) or out.resolve().is_relative_to(store_real):
            raise ValidationError("--out must not be inside the store", details={"reason": "out_in_store", "out": str(out)})
        if out.is_dir():
            raise ValidationError(f"--out points to an existing directory: {out}", details={"reason": "out_is_dir", "out": str(out)})
        data = pf.gather_project_runs(
            cfab_dir,
            project_id,
            also=list(also_projects),
            renames=rename_pairs,
        )
        pf._atomic_write_json(out, data)
    except Exception as exc:
        error_mapping.emit_mapped_error(verb, exc)

    env.data(
        verb,
        {
            "out": str(out),
            "project_id": project_id,
            "groups": len(data["groups"]),
            "already_there": data["already_there"],
            "left_out": data["left_out"],
        },
    )


@backlog_group.command("fill")
@click.argument("project_id")
@click.option("--gathered", "gathered_file", required=True, help="Path to the JSON file created by `backlog gather`.")
@click.option("--input", "input_file", required=True, help="JSON file (or '-') with decisions for every gathered group.")
@click.option("--preview", is_flag=True, help="Validate decisions and return planned counts without writing.")
@click.option("--by", default="user")
@click.pass_context
def fill_cmd(
    ctx: click.Context,
    project_id: str,
    gathered_file: str,
    input_file: str,
    preview: bool,
    by: str,
) -> None:
    """Apply first-fill group decisions atomically to a project's backlog."""
    verb = "backlog fill"
    cfab_dir: Path = ctx.obj.get("cfab_dir", CFAB_DIR)
    try:
        gathered = read_json_source(gathered_file)
        if not isinstance(gathered, dict):
            raise ValidationError(f"{verb}: --gathered must be a JSON object", details={"reason": "bad_input"})
        decisions = read_json_source(input_file)
        result, touched = pf.execute_fill(
            cfab_dir,
            project_id,
            gathered=gathered,
            raw_decisions=decisions,
            preview=preview,
            by=by,
            now=now_utc(),
        )
    except Exception as exc:
        error_mapping.emit_mapped_error(verb, exc)

    if preview:
        env.data(verb, result)
    summary = result["backlog"]
    statuses = {name: "filed" for name in summary["filed"]}
    for name in summary["seen_again"]:
        statuses.setdefault(name, "seen_again")
    env.success(verb, statuses=statuses, files_touched=touched, extra={"backlog": summary, "counts": result["counts"]})
