"""record-factory-run write verb.

The single crossing from the execution layer (``/cfab-factory`` and
``/cfab-review``) into the planning store. In one atomic ``Transaction``:

  1. Mirror the run's files from ``--reports`` (the run's factory_dir) into
     ``{feature}/factory-runs/{run_id}/`` through ``engine.run_mirror``: the
     reports, the run-record files and the evidence with its index. Only
     files that exist are mirrored; an evidence path that leaves the
     evidence folder refuses the verb before anything is written.
  2. Parse the QC and triage verdicts and the manual-test count from the
     reports, and the test verdict from ``run-state.json`` (else
     ``e2e-results.json``); explicit flags override the parsed values.
  3. Append or replace the run_id-keyed ``factory_runs[]`` entry, carrying
     an existing entry's sign-off over so a re-record never loses it.
  4. When the run allows it (``engine.executed.run_allows_executed``), mark
     the plan executed and promote the feature through
     ``engine.executed.mark_plan_executed``; a failing or not-run run without
     an approved sign-off marks nothing, and nothing is ever unmarked.
"""

from __future__ import annotations

import copy
import json
import re
from pathlib import Path
from typing import Any

import click

from ...config import CFAB_DIR
from ...engine import problem_filing as pf
from ...engine.executed import TEST_STATUS_VALUES, mark_plan_executed, run_allows_executed
from ...engine.hooks import now_utc
from ...engine.run_mirror import EVIDENCE_INDEX, RUN_RECORD_FILES, plan_mirror
from ...engine.transaction import Transaction
from ...io.json_ops import read_json_optional
from ...validation.errors import PreconditionError
from ... import envelope as env
from ... import error_mapping

# ---------------------------------------------------------------------------
# Report-parsing contracts — the verb's own authoritative copy.
#
# Textually identical to
# ``factory_bookkeeping/reports.py:parse_verdict_heading``/
# ``count_manual_tests`` by design (see the RD's "Notes for
# Implementation": the two contracts are kept in sync by hand until F2
# dedupes across the cfab-cli / factory_bookkeeping boundary).
# ---------------------------------------------------------------------------

_MANUAL_TEST_HEADING_RE = re.compile(r"(?m)^###\s+Test Case M-\d+")

# run_id is joined into store paths ({feature}/factory-runs/{run_id}/...), so
# it must be a plain identifier — UUIDs and slugs pass; path separators, dots,
# and empty strings are rejected (traversal guard on the gateway crossing).
_RUN_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")

QC_ALLOWED_VALUES = ("clean", "warnings", "blockers")
TRIAGE_ALLOWED_VALUES = ("clean", "partial", "unresolved")

# The mirrored report basenames, in the fixed order they are mirrored.
REPORT_FILES = ("triage-report.md", "e2e.md", "qc-report.md", "DIFF.md", "test-contract.md", "run-metrics.json")


def parse_verdict_heading(text: str, allowed_values: tuple[str, ...]) -> str | None:
    """Extract the ``## Verdict: <value>`` token (or its ``**Overall
    status:**`` fallback) from report markdown text.

    QC reports use ``clean|warnings|blockers``; triage reports use
    ``clean|partial|unresolved``. Returns ``None`` when no recognized
    verdict is present.
    """
    patterns = [
        re.compile(
            r"(?m)^##\s*Verdict\s*:\s*(" + "|".join(allowed_values) + r")\s*$",
            re.IGNORECASE,
        ),
        re.compile(
            r"(?m)^\*\*Overall status:\*\*\s*(" + "|".join(allowed_values) + r")\s*$",
            re.IGNORECASE,
        ),
    ]
    for pat in patterns:
        match = pat.search(text)
        if match:
            return match.group(1).lower()
    return None


def count_manual_tests(text: str) -> int:
    """Count ``### Test Case M-N`` headings in e2e.md text."""
    return len(_MANUAL_TEST_HEADING_RE.findall(text))


RUN_LABEL_KEYS = ("pipeline_version", "deploy_commit", "dev_branch")


def read_run_labels(reports_path: Path) -> dict[str, str]:
    """The run's non-empty text labels from ``run-state.json``; a missing or unusable file gives none."""
    try:
        data = json.loads((reports_path / "run-state.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {key: data[key] for key in RUN_LABEL_KEYS if isinstance(data.get(key), str) and data[key]}


RUN_RECORD_PATH_KEYS = {
    "findings.json": "findings_path",
    "e2e-results.json": "e2e_results_path",
    "test-report.md": "test_report_path",
    EVIDENCE_INDEX: "evidence_index_path",
}
SIGN_OFF_KEYS = ("sign_off", "sign_off_history", "hand_off")


def _read_json_object(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def read_test_verdict(reports_path: Path) -> dict[str, Any]:
    """The run's test verdict, reason and track label from run-state, else the e2e-results status."""
    run_state = _read_json_object(reports_path / "run-state.json")
    verdict: dict[str, Any] = {}
    if run_state.get("test_status") in TEST_STATUS_VALUES:
        verdict["test_status"] = run_state["test_status"]
        verdict["test_status_reason"] = run_state.get("test_status_reason")
    else:
        results = _read_json_object(reports_path / "e2e-results.json")
        if results.get("status") in TEST_STATUS_VALUES:
            verdict["test_status"] = results["status"]
            verdict["test_status_reason"] = results.get("status_reason")
    track = run_state.get("test_track")
    if isinstance(track, dict) and isinstance(track.get("id"), str):
        verdict["test_track"] = {"id": track["id"], "label": track.get("label")}
    return verdict


def require_feature(
    feature_data: dict[str, Any] | None, epic_file: Path, verb: str, epic_slug: str, feature_slug: str
) -> dict[str, Any]:
    """The feature record, or a structured precondition error naming the epic's features."""
    if feature_data is None:
        epic_data_probe = read_json_optional(epic_file) or {}
        available = [f.get("slug") for f in epic_data_probe.get("features", [])]
        raise PreconditionError(
            f"{verb}: feature '{feature_slug}' not found in epic '{epic_slug}'",
            details={"epic": epic_slug, "feature": feature_slug, "available_features": available},
        )
    return feature_data


def resolve_run_target(
    feature_data: dict[str, Any] | None,
    epic_file: Path,
    verb: str,
    epic_slug: str,
    feature_slug: str,
    rd_slug: str,
    plan_slug_opt: str | None,
) -> dict[str, Any]:
    """The plan entry a run is recorded against; each missing link is a structured precondition error."""
    feature_data = require_feature(feature_data, epic_file, verb, epic_slug, feature_slug)
    rds = feature_data.get("rds", [])
    if not any(rd.get("slug") == rd_slug for rd in rds):
        raise PreconditionError(
            f"{verb}: RD '{rd_slug}' not found in feature '{feature_slug}'",
            details={"rd_slug": rd_slug, "available_rds": [rd.get("slug") for rd in rds]},
        )
    plans: list[dict[str, Any]] = feature_data.setdefault("plans", [])
    if plan_slug_opt:
        plan_entry = next((p for p in plans if p.get("slug") == plan_slug_opt), None)
    else:
        plan_entry = next((p for p in plans if p.get("rd_slug") == rd_slug), None)
    if plan_entry is None:
        raise PreconditionError(
            f"{verb}: no plan found for RD '{rd_slug}' in feature '{feature_slug}'",
            details={
                "rd_slug": rd_slug,
                "plan_slug": plan_slug_opt,
                "available_plans": [p.get("slug") for p in plans],
            },
        )
    return plan_entry


def check_run_id(run_id: str, verb: str) -> None:
    """Refuse a run_id that is not a plain identifier, since it becomes a store path segment."""
    if not _RUN_ID_RE.fullmatch(run_id):
        raise PreconditionError(
            f"{verb}: invalid --run-id '{run_id}' — must match "
            "[A-Za-z0-9][A-Za-z0-9_-]{0,63} (a UUID or plain slug; no path separators)",
            details={"run_id": run_id},
            code="VALIDATION_ERROR",
        )


def recorded_entry(feature_data: dict[str, Any], run_id: str, verb: str) -> dict[str, Any]:
    """The run's ``factory_runs[]`` entry, or a structured refusal."""
    entry = next((r for r in feature_data.get("factory_runs") or [] if r.get("run_id") == run_id), None)
    if entry is None:
        raise PreconditionError(
            f"{verb}: run_not_recorded — run '{run_id}' has no factory_runs entry; record it first",
            details={"reason": "run_not_recorded", "run_id": run_id},
        )
    return entry


@click.command("record-factory-run")
@click.argument("epic_slug")
@click.argument("feature_slug")
@click.argument("rd_slug")
@click.option("--run-id", "run_id", required=True, help="Factory run UUID.")
@click.option(
    "--reports",
    "reports_dir",
    required=True,
    help="Path to the run's factory_dir containing the report artifacts to mirror.",
)
@click.option("--source", default=None, type=click.Choice(["cli", "ui"]), help="Run originator.")
@click.option(
    "--plan-slug", "plan_slug_opt", default=None,
    help="Explicit plan slug to target (default: resolve the plan whose rd_slug matches).",
)
@click.option("--status", default="completed", help="Overall run status (default: completed).")
@click.option(
    "--qc-status", "qc_status_flag", default=None,
    type=click.Choice(QC_ALLOWED_VALUES),
    help="Override the QC verdict parsed from qc-report.md.",
)
@click.option(
    "--triage-status", "triage_status_flag", default=None,
    type=click.Choice(TRIAGE_ALLOWED_VALUES),
    help="Override the triage verdict parsed from triage-report.md.",
)
@click.option("--started-at", "started_at", default=None, help="ISO-8601 run start timestamp.")
@click.option("--completed-at", "completed_at", default=None, help="ISO-8601 run completion timestamp.")
@click.option(
    "--manual-test-count", "manual_test_count_flag", type=int, default=None,
    help="Override the manual-test count parsed from e2e.md.",
)
@click.option(
    "--test-status", "test_status_flag", default=None,
    type=click.Choice(TEST_STATUS_VALUES),
    help="Override the test verdict read from run-state.json or e2e-results.json.",
)
@click.pass_context
def record_factory_run(
    ctx: click.Context,
    epic_slug: str,
    feature_slug: str,
    rd_slug: str,
    run_id: str,
    reports_dir: str,
    source: str | None,
    plan_slug_opt: str | None,
    status: str,
    qc_status_flag: str | None,
    triage_status_flag: str | None,
    started_at: str | None,
    completed_at: str | None,
    manual_test_count_flag: int | None,
    test_status_flag: str | None,
) -> None:
    """Record a completed factory run against the planning store.

    The single gateway crossing for the execution layer: mirrors the run's
    files, parses verdicts, appends/replaces the feature's
    ``factory_runs[]`` entry, and marks the target plan executed when the
    run's test verdict allows it.

    Preconditions: the feature, the target RD, and a plan for that RD
    must all exist — each miss raises a structured ``PreconditionError``
    with ``available_*`` details.
    """
    cfab_dir: Path = ctx.obj.get("cfab_dir", CFAB_DIR)
    planning_dir = cfab_dir / "planning"
    epic_dir = planning_dir / "epics" / epic_slug
    epic_file = epic_dir / "epic.json"
    feature_dir = epic_dir / "features" / feature_slug
    feature_file = feature_dir / "feature.json"
    epics_file = planning_dir / "epics.json"
    reports_path = Path(reports_dir).expanduser()

    promote = False
    backlog_summary: dict[str, Any] = {}
    backlog_touched: list[str] = []
    try:
        check_run_id(run_id, "record-factory-run")
        pre_feature = read_json_optional(feature_file)
        plan_slug = resolve_run_target(
            pre_feature, epic_file, "record-factory-run", epic_slug, feature_slug, rd_slug,
            plan_slug_opt,
        )["slug"]
        prior_entry = next(
            (r for r in (pre_feature or {}).get("factory_runs") or [] if isinstance(r, dict) and r.get("run_id") == run_id),
            None,
        )
        prior_project_id = (
            prior_entry.get("project_id")
            if isinstance(prior_entry, dict) and isinstance(prior_entry.get("project_id"), str)
            else None
        )

        feature_run_dir = feature_dir / "factory-runs" / run_id
        mirror = plan_mirror(reports_path, feature_run_dir, REPORT_FILES + RUN_RECORD_FILES)
        mirror_content = mirror.texts
        mirrored = {name: f"factory-runs/{run_id}/{name}" for name in mirror.mirrored}

        parsed_qc = (
            parse_verdict_heading(mirror_content["qc-report.md"], QC_ALLOWED_VALUES)
            if "qc-report.md" in mirror_content
            else None
        )
        parsed_triage = (
            parse_verdict_heading(mirror_content["triage-report.md"], TRIAGE_ALLOWED_VALUES)
            if "triage-report.md" in mirror_content
            else None
        )
        parsed_manual_count = (
            count_manual_tests(mirror_content["e2e.md"]) if "e2e.md" in mirror_content else 0
        )

        qc_status = qc_status_flag if qc_status_flag is not None else parsed_qc
        triage_status = triage_status_flag if triage_status_flag is not None else parsed_triage
        manual_test_count = (
            manual_test_count_flag if manual_test_count_flag is not None else parsed_manual_count
        )

        now = now_utc()
        filing_plan = pf.prepare_run_filing(
            cfab_dir,
            run_id=run_id,
            reports_dir=reports_path,
            epic_slug=epic_slug,
            feature_slug=feature_slug,
            fallback_project=prior_project_id,
            now=now,
        )

        base_entry: dict[str, Any] = {
            "run_id": run_id,
            "plan_slug": plan_slug,
            "started_at": started_at,
            "completed_at": completed_at,
            "status": status,
            "qc_status": qc_status,
            "triage_status": triage_status,
            "qc_report_path": mirrored.get("qc-report.md"),
            "triage_report_path": mirrored.get("triage-report.md"),
            "manual_test_suite_path": mirrored.get("e2e.md"),
            "manual_test_count": manual_test_count,
            "diff_path": mirrored.get("DIFF.md"),
        }
        if source is not None:
            base_entry["source"] = source
        if filing_plan.run_project_id:
            base_entry["project_id"] = filing_plan.run_project_id
        base_entry.update(read_run_labels(reports_path))
        verdict = read_test_verdict(reports_path)
        if test_status_flag is not None and verdict.get("test_status") != test_status_flag:
            verdict["test_status"] = test_status_flag
            verdict.pop("test_status_reason", None)
        base_entry.update(verdict)
        for name, key in RUN_RECORD_PATH_KEYS.items():
            if name in mirrored:
                base_entry[key] = mirrored[name]

        backlog_locks = pf.backlog_lock_files_for_plan(cfab_dir, filing_plan)
        lock_files = [feature_file, epic_file, *backlog_locks]

        entry: dict[str, Any] = copy.deepcopy(base_entry)
        executed_withheld = False
        for attempt in range(pf.MAX_LOCK_RETRIES + 1):
            entry = copy.deepcopy(base_entry)
            promote = False
            executed_withheld = False
            try:
                with Transaction(cfab_dir, lock_files=lock_files) as txn:
                    # Read under the lock so a sign-off or run recorded meanwhile is carried over, never overwritten.
                    feature_data = require_feature(
                        read_json_optional(feature_file), epic_file, "record-factory-run", epic_slug, feature_slug
                    )
                    plan_entry = resolve_run_target(
                        feature_data, epic_file, "record-factory-run", epic_slug, feature_slug, rd_slug, plan_slug_opt
                    )
                    entry["plan_slug"] = plan_entry["slug"]
                    runs: list[dict[str, Any]] = feature_data.setdefault("factory_runs", [])
                    existing_idx = next((i for i, r in enumerate(runs) if r.get("run_id") == run_id), None)
                    if existing_idx is None:
                        runs.append(entry)
                    else:
                        for key in SIGN_OFF_KEYS:
                            if key in runs[existing_idx]:
                                entry[key] = runs[existing_idx][key]
                        if "project_id" not in entry and "project_id" in runs[existing_idx]:
                            entry["project_id"] = runs[existing_idx]["project_id"]
                        runs[existing_idx] = entry

                    feature_data["updated_at"] = now

                    executed_withheld = not run_allows_executed(entry)
                    epic_data: dict[str, Any] = read_json_optional(epic_file) or {}
                    registry: dict[str, Any] = read_json_optional(epics_file) or {"version": "1.0", "epics": []}
                    if not executed_withheld:
                        # plan_entry is the element resolved by slug, never a path-suffix match, so '1-x' cannot mark '11-x'.
                        promote = mark_plan_executed(
                            feature_data, epic_data, registry, plan_entry, feature_slug, epic_slug, now
                        )

                    backlog_summary, backlog_touched = pf.apply_prepared_filing_in_txn(
                        txn,
                        cfab_dir,
                        filing_plan,
                        by="factory",
                        now=now,
                        allow_retry=(attempt < pf.MAX_LOCK_RETRIES),
                    )

                    mirror.stage(txn)
                    txn.write_json(feature_file, feature_data)
                    if promote:
                        txn.write_json(epic_file, epic_data)
                        txn.write_json(epics_file, registry)
                break
            except pf.RetryWithFreshFacts:
                pf.refresh_missing_git_facts(cfab_dir, filing_plan)

    except Exception as exc:
        error_mapping.emit_mapped_error("record-factory-run", exc)

    files_touched = mirror.files_touched + [str(feature_file)]
    if promote:
        files_touched += [str(epic_file), str(epics_file)]
    files_touched += backlog_touched

    env.success(
        "record-factory-run",
        statuses={feature_slug: feature_data["status"], run_id: entry["status"]},
        files_touched=files_touched,
        extra={
            "backlog": backlog_summary,
            "extra": {
                "test_status": entry.get("test_status"),
                "executed_withheld": executed_withheld,
                "mirrored": mirror.mirrored,
                "evidence_bytes": mirror.evidence_bytes,
                "backlog": backlog_summary,
            },
        },
    )
