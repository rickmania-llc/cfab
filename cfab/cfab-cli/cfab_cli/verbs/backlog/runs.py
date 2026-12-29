"""Run-oriented backlog commands: file-run, file-review, and known."""

from __future__ import annotations

from pathlib import Path

import click

from ... import envelope as env
from ... import error_mapping
from ...config import CFAB_DIR
from ...engine import problem_filing as pf
from ...engine.hooks import now_utc
from ...validation.errors import PreconditionError
from ..planning.record_run import check_run_id
from . import backlog_group
from .items import read_json_source


@backlog_group.command("file-run")
@click.argument("run_id")
@click.option("--findings", "findings_csv", default=None, help="Comma-separated finding IDs/keys to file regardless of impact.")
@click.option("--by", default="factory")
@click.pass_context
def file_run_cmd(
    ctx: click.Context,
    run_id: str,
    findings_csv: str | None,
    by: str,
) -> None:
    """File eligible pre-existing findings from a run without touching planning files."""
    verb = "backlog file-run"
    cfab_dir: Path = ctx.obj.get("cfab_dir", CFAB_DIR)
    try:
        check_run_id(run_id, verb)
        reports_dir, epic_slug, feature_slug, recorded_project = pf.locate_run_reports(cfab_dir, run_id)
        if reports_dir is None:
            raise PreconditionError(
                f"{verb}: unknown run '{run_id}'",
                details={"reason": "unknown_run", "run_id": run_id},
            )
        explicit = (
            {tok.strip() for tok in findings_csv.split(",") if tok.strip()}
            if findings_csv is not None
            else None
        )
        stamp = now_utc()
        plan = pf.prepare_run_filing(
            cfab_dir,
            run_id=run_id,
            reports_dir=reports_dir,
            epic_slug=epic_slug,
            feature_slug=feature_slug,
            fallback_project=recorded_project,
            explicit_findings=explicit,
            now=stamp,
        )
        summary, touched = pf.execute_standalone_filing(cfab_dir, plan, by=by, now=stamp)
    except Exception as exc:
        error_mapping.emit_mapped_error(verb, exc)

    statuses = {name: "filed" for name in summary["filed"]}
    for name in summary["seen_again"]:
        statuses.setdefault(name, "seen_again")
    env.success(verb, statuses=statuses, files_touched=touched, extra={"backlog": summary})


@backlog_group.command("file-review")
@click.argument("run_id")
@click.option("--input", "input_file", required=True, help="JSON file (or '-') with disposition, by, and deferred/extra items.")
@click.option("--by", "by_override", default=None)
@click.pass_context
def file_review_cmd(
    ctx: click.Context,
    run_id: str,
    input_file: str,
    by_override: str | None,
) -> None:
    """File deferred and extra review findings according to the review disposition."""
    verb = "backlog file-review"
    cfab_dir: Path = ctx.obj.get("cfab_dir", CFAB_DIR)
    try:
        check_run_id(run_id, verb)
        reports_dir, epic_slug, feature_slug, recorded_project = pf.locate_run_reports(cfab_dir, run_id)
        if reports_dir is None:
            raise PreconditionError(
                f"{verb}: unknown run '{run_id}'",
                details={"reason": "unknown_run", "run_id": run_id},
            )
        payload = read_json_source(input_file)
        stamp = now_utc()
        plan, not_filed, by_from_input = pf.prepare_review_filing(
            cfab_dir,
            run_id=run_id,
            reports_dir=reports_dir,
            payload=payload,
            epic_slug=epic_slug,
            feature_slug=feature_slug,
            fallback_project=recorded_project,
            now=stamp,
        )
        summary, touched = pf.execute_standalone_filing(
            cfab_dir, plan, by=by_override or by_from_input, now=stamp
        )
    except Exception as exc:
        error_mapping.emit_mapped_error(verb, exc)

    statuses = {name: "filed" for name in summary["filed"]}
    for name in summary["seen_again"]:
        statuses.setdefault(name, "seen_again")
    env.success(
        verb,
        statuses=statuses,
        files_touched=touched,
        extra={"backlog": summary, "not_filed": not_filed},
    )


@backlog_group.command("known")
@click.option("--run-id", "run_id", required=True, help="Factory run UUID.")
@click.option("--input", "input_file", required=True, help="JSON file (or '-') with {'findings': [...]}.")
@click.pass_context
def known_cmd(
    ctx: click.Context,
    run_id: str,
    input_file: str,
) -> None:
    """Select ranked backlog candidates for QC findings and record offered items."""
    verb = "backlog known"
    cfab_dir: Path = ctx.obj.get("cfab_dir", CFAB_DIR)
    try:
        check_run_id(run_id, verb)
        payload = read_json_source(input_file)
        if not isinstance(payload, dict):
            raise PreconditionError(
                f"{verb}: input must be a JSON object",
                details={"reason": "bad_input"},
            )
        data = pf.find_known_candidates(cfab_dir, run_id=run_id, payload=payload)
    except Exception as exc:
        error_mapping.emit_mapped_error(verb, exc)

    env.data(verb, data)
