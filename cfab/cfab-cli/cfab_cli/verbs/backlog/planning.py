"""Backlog commands about features and runs: confirm, trail and counts."""

from __future__ import annotations

from pathlib import Path

import click

from ... import envelope as env
from ... import error_mapping
from ...config import CFAB_DIR
from ...engine import backlog_confirm, backlog_trail
from ...validation.errors import ValidationError
from ..planning.record_run import check_run_id
from . import backlog_group
from .items import parse_feature_ref, read_json_source, resolve_item_refs


@backlog_group.command("confirm")
@click.argument("run_id")
@click.option("--checks-file", "checks_file", required=True, help="JSON file (or '-') with a list of check records.")
@click.option("--by", default="backlog-checker")
@click.pass_context
def confirm_cmd(ctx: click.Context, run_id: str, checks_file: str, by: str) -> None:
    """Store which items a run fixed, with evidence; the sign-off changes the items, not this command."""
    verb = "backlog confirm"
    cfab_dir: Path = ctx.obj.get("cfab_dir", CFAB_DIR)
    try:
        check_run_id(run_id, verb)
        records = read_json_source(checks_file)
        if not isinstance(records, list) or any(not isinstance(r, dict) or not isinstance(r.get("item"), str) for r in records):
            raise ValidationError(
                "--checks-file must hold a JSON list of check records, each with its item", details={"reason": "bad_input"}
            )
        pairs, _cache = resolve_item_refs(cfab_dir, [r["item"] for r in records])
        path, results, missing = backlog_confirm.confirm(
            cfab_dir, run_id, [(pid, num, record) for (pid, num), record in zip(pairs, records)], by=by
        )
    except Exception as exc:
        error_mapping.emit_mapped_error(verb, exc)

    env.success(verb, statuses=results, files_touched=[str(path)] if results else [], extra={"missing": missing})


@backlog_group.command("trail")
@click.option("--run", "run_id", default=None, help="Run ID.")
@click.option("--feature", default=None, help="Feature in format <epic>/<feature>.")
@click.pass_context
def trail_cmd(ctx: click.Context, run_id: str | None, feature: str | None) -> None:
    """Show what a run or a feature did to backlog items."""
    verb = "backlog trail"
    cfab_dir: Path = ctx.obj.get("cfab_dir", CFAB_DIR)
    try:
        if (run_id is None) == (feature is None):
            raise ValidationError("Pass exactly one of --run and --feature", details={"reason": "bad_input"})
        if feature is not None:
            ref = parse_feature_ref(cfab_dir, feature)
            answer = backlog_trail.trail_of_feature(cfab_dir, ref["epic"], ref["feature"])
        else:
            check_run_id(run_id, verb)
            answer = backlog_confirm.trail_of_run(cfab_dir, run_id)
    except Exception as exc:
        error_mapping.emit_mapped_error(verb, exc)

    env.data(verb, answer)


@backlog_group.command("counts")
@click.argument("project_ids", nargs=-1)
@click.pass_context
def counts_cmd(ctx: click.Context, project_ids: tuple[str, ...]) -> None:
    """Count the items of the named projects, or of all."""
    verb = "backlog counts"
    cfab_dir: Path = ctx.obj.get("cfab_dir", CFAB_DIR)
    try:
        projects = backlog_trail.counts(cfab_dir, list(project_ids))
    except Exception as exc:
        error_mapping.emit_mapped_error(verb, exc)

    env.data(verb, {"projects": projects})
