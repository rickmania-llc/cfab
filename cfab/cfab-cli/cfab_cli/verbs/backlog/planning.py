"""Backlog commands about features and runs: confirm, trail and counts."""

from __future__ import annotations

from pathlib import Path

import click

from ... import envelope as env
from ... import error_mapping
from ...config import CFAB_DIR
from ...engine import backlog_confirm
from ...validation.errors import ValidationError
from ..planning.record_run import check_run_id
from . import backlog_group
from .items import read_json_source, resolve_item_refs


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
