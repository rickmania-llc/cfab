"""Run-oriented backlog commands: file-run (Req 5), file-review (Req 6), known (Req 8)."""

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
