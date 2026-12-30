"""record-sign-off write verb.

``/cfab-review``'s one planning-store write. In one ``Transaction`` it
records the reviewer's outcome on the run's ``factory_runs[]`` entry
(``sign_off`` holds the latest, ``sign_off_history`` every one, ``hand_off``
whether it left a follow-up), copies the review files and any new evidence into ``{feature}/factory-runs/{run_id}/``,
and, on ``approved``, marks the plan executed and promotes the feature
through ``engine.executed.mark_plan_executed``.

``approved`` needs a waiver note on every failing case (its last result,
from the factory or a later review rerun, is ``fail``) and a run waiver on
a ``not_run`` run. Nothing is ever unmarked.

The same transaction settles the backlog items planned for the feature: an approved
sign-off closes what the run confirmed and puts the rest back to open.
"""

from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any

import click

from ...config import CFAB_DIR
from ...engine.backlog_confirm import FILE_NAME, SignOffItems
from ...engine.executed import canonical_case_id, mark_plan_executed
from ...engine.hooks import now_utc
from ...engine.problem_filing import MAX_LOCK_RETRIES, RetryWithFreshFacts
from ...engine.run_mirror import SIGN_OFF_FILES, MirrorPlan, plan_mirror
from ...engine.transaction import LockTimeoutError, Transaction
from ...io.json_ops import read_json_optional
from ...validation.errors import PreconditionError, ValidationError
from ... import envelope as env
from ... import error_mapping
from ..session_guard import refuse_reading_session
from .hand_off import HAND_OFF_FILE, mark, state_of
from .record_run import check_run_id, recorded_entry, require_feature, resolve_run_target

VERB = "record-sign-off"
OUTCOMES = ("approved", "changes-requested", "blocked")
SIGNED_BY = "cfab-review"
_CASE_HEADING_RE = re.compile(r"^###\s+Test Case (M-\d+)", re.MULTILINE | re.IGNORECASE)


def _case_number(case_id: str) -> int:
    return int(case_id.split("-", 1)[1])


def _read_object(*candidates: Path) -> dict[str, Any] | None:
    """The first candidate file that parses to a JSON object."""
    for path in candidates:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(data, dict):
            return data
    return None


def _case_rows(rows: Any):
    for row in rows if isinstance(rows, list) else []:
        case_id = canonical_case_id(row.get("id")) if isinstance(row, dict) else None
        if case_id is not None:
            yield case_id, row.get("result")


def last_results(results: dict[str, Any] | None, reruns: dict[str, Any] | None) -> dict[str, Any]:
    """Each case's last result: the factory's final one, overridden by every later review rerun in order."""
    last: dict[str, Any] = dict(_case_rows((results or {}).get("cases")))
    for rerun in (reruns or {}).get("reruns") or []:
        if isinstance(rerun, dict):
            last.update(_case_rows(rerun.get("cases")))
    return last


def _sources(reports_path: Path | None, run_dir: Path, name: str) -> list[Path]:
    # A reports copy wins; the mirror stands in when the run dir is gone or its copy is unreadable.
    return ([reports_path / name] if reports_path is not None else []) + [run_dir / name]


def manual_cases(*candidates: Path) -> set[str]:
    """The case ids of the first readable ``e2e.md``, so runs without test results can still waive cases."""
    for path in candidates:
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            continue
        return {case for case in map(canonical_case_id, _CASE_HEADING_RE.findall(text)) if case is not None}
    return set()


def _invalid(message: str, **details: Any) -> ValidationError:
    return ValidationError(f"{VERB}: {message}", details=details)


def read_waivers(waivers_file: str | None) -> list[dict[str, str]]:
    """The waivers file (``-`` is stdin) as ``[{case, note}]`` with canonical case ids."""
    if waivers_file is None:
        return []
    try:
        if waivers_file == "-":
            text = click.get_text_stream("stdin").read()
        else:
            text = Path(waivers_file).expanduser().read_text(encoding="utf-8")
        raw = json.loads(text)
    except (OSError, ValueError) as exc:
        raise _invalid(f"cannot read the waivers file: {exc}", waivers_file=waivers_file) from exc
    if not isinstance(raw, list):
        raise _invalid("the waivers file must hold a JSON list of {case, note}", waivers_file=waivers_file)
    waivers: list[dict[str, str]] = []
    for index, item in enumerate(raw):
        case_id = canonical_case_id(item.get("case")) if isinstance(item, dict) else None
        note = item.get("note") if isinstance(item, dict) else None
        if case_id is None:
            raise _invalid(f"waiver {index} has no valid case id (M-<n>)", index=index)
        if not isinstance(note, str) or not note.strip():
            raise _invalid(f"waiver {index} for {case_id} needs a non-empty note", index=index, case=case_id)
        if any(w["case"] == case_id for w in waivers):
            raise _invalid(f"waiver {index} repeats case {case_id}", index=index, case=case_id)
        waivers.append({"case": case_id, "note": note})
    return waivers


def _check_signed_at(signed_at: str | None) -> str:
    if signed_at is None:
        return now_utc()
    try:
        datetime.fromisoformat(signed_at.replace("Z", "+00:00"))
    except ValueError as exc:
        raise _invalid(f"--signed-at '{signed_at}' is not an ISO-8601 timestamp", signed_at=signed_at) from exc
    return signed_at


def _hand_off_text(mirror: MirrorPlan | None, run_dir: Path) -> str | None:
    """The hand-off as the mirror holds it once this call has landed."""
    if mirror is not None and HAND_OFF_FILE in mirror.texts:
        return mirror.texts[HAND_OFF_FILE]
    try:
        return (run_dir / HAND_OFF_FILE).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None


def _check_approval(entry: dict[str, Any], last: dict[str, Any], waivers: list[dict[str, str]],
                    run_waiver: str | None) -> None:
    waived = {w["case"] for w in waivers}
    unwaived = sorted(
        (case for case, result in last.items() if result == "fail" and case not in waived), key=_case_number
    )
    if unwaived:
        raise PreconditionError(
            f"{VERB}: waiver_missing — approved needs a waiver note on every failing case: {', '.join(unwaived)}",
            details={"reason": "waiver_missing", "cases": unwaived},
        )
    if entry.get("test_status") == "not_run" and run_waiver is None:
        raise PreconditionError(
            f"{VERB}: run_waiver_missing — approved on a not_run run needs --run-waiver",
            details={"reason": "run_waiver_missing", "run_id": entry.get("run_id")},
        )


@click.command(VERB)
@click.argument("epic_slug")
@click.argument("feature_slug")
@click.argument("rd_slug")
@click.option("--run-id", "run_id", required=True, help="Factory run UUID.")
@click.option("--outcome", required=True, type=click.Choice(OUTCOMES), help="The reviewer's outcome.")
@click.option(
    "--reports", "reports_dir", default=None,
    help="The run's factory_dir: its review files and evidence are copied into the mirror.",
)
@click.option("--waivers-file", "waivers_file", default=None, help="JSON list of {case, note}; - reads stdin.")
@click.option("--run-waiver", "run_waiver", default=None, help="Why a not_run run is approved anyway.")
@click.option("--note", default=None, help="Free-text sign-off note.")
@click.option("--signed-at", "signed_at", default=None, help="ISO-8601 sign-off timestamp (default: now).")
@click.pass_context
def record_sign_off(
    ctx: click.Context,
    epic_slug: str,
    feature_slug: str,
    rd_slug: str,
    run_id: str,
    outcome: str,
    reports_dir: str | None,
    waivers_file: str | None,
    run_waiver: str | None,
    note: str | None,
    signed_at: str | None,
) -> None:
    """Record a review sign-off on a recorded factory run.

    Preconditions: the feature, the target RD, a plan for that RD and the
    run's ``factory_runs[]`` entry must all exist.
    """
    cfab_dir: Path = ctx.obj.get("cfab_dir", CFAB_DIR)
    refuse_reading_session(VERB, cfab_dir)
    planning_dir = cfab_dir / "planning"
    epic_dir = planning_dir / "epics" / epic_slug
    epic_file = epic_dir / "epic.json"
    feature_dir = epic_dir / "features" / feature_slug
    feature_file = feature_dir / "feature.json"
    epics_file = planning_dir / "epics.json"
    reports_path = Path(reports_dir).expanduser() if reports_dir else None
    run_waiver = run_waiver if run_waiver and run_waiver.strip() else None
    promoted = False

    try:
        check_run_id(run_id, VERB)
        snapshot = read_json_optional(feature_file)
        resolve_run_target(snapshot, epic_file, VERB, epic_slug, feature_slug, rd_slug, None)
        recorded_entry(require_feature(snapshot, epic_file, VERB, epic_slug, feature_slug), run_id, VERB)
        signed_at = _check_signed_at(signed_at)
        waivers = read_waivers(waivers_file)

        run_dir = feature_dir / "factory-runs" / run_id
        last = last_results(
            _read_object(*_sources(reports_path, run_dir, "e2e-results.json")),
            _read_object(*_sources(reports_path, run_dir, "review-reruns.json")),
        )
        known = set(last) | manual_cases(*_sources(reports_path, run_dir, "e2e.md"))
        unknown = [w["case"] for w in waivers if w["case"] not in known]
        if unknown:
            raise _invalid(f"waivers name unknown cases: {', '.join(unknown)}", cases=unknown)

        mirror = plan_mirror(reports_path, run_dir, SIGN_OFF_FILES) if reports_path is not None else None
        sign_off = {
            "outcome": outcome,
            "signed_at": signed_at,
            "waivers": waivers,
            "run_waiver": run_waiver,
            "note": note,
            "by": SIGNED_BY,
        }

        items = SignOffItems.gather(
            cfab_dir, run_id, epic_slug, feature_slug, approved=outcome == "approved",
            folders=[*([reports_path] if reports_path is not None else []), cfab_dir / "factory" / "runs" / run_id, run_dir],
            last_results=last,
        )
        items_copy = plan_mirror(items.source.parent, run_dir, [FILE_NAME], include_evidence=False) if items.source else None

        for attempt in range(MAX_LOCK_RETRIES + 1):
            try:
                with Transaction(cfab_dir, lock_files=[feature_file, epic_file, *items.lock_files()]) as txn:
                    if attempt < MAX_LOCK_RETRIES and items.grew():
                        raise RetryWithFreshFacts(feature_slug)
                    # Read under the lock so a run recorded or signed off meanwhile is never overwritten.
                    feature_data = require_feature(read_json_optional(feature_file), epic_file, VERB, epic_slug, feature_slug)
                    resolved_plan = resolve_run_target(
                        feature_data, epic_file, VERB, epic_slug, feature_slug, rd_slug, None
                    )
                    entry = recorded_entry(feature_data, run_id, VERB)
                    if outcome == "approved":
                        _check_approval(entry, last, waivers, run_waiver)

                    entry["sign_off"] = sign_off
                    entry["sign_off_history"] = [*(entry.get("sign_off_history") or []), dict(sign_off)]
                    mark(entry, state_of(_hand_off_text(mirror, run_dir)), signed_at)
                    now = now_utc()
                    feature_data["updated_at"] = now
                    plan_entry = next(
                        (p for p in feature_data["plans"] if p.get("slug") == entry.get("plan_slug")), resolved_plan
                    )
                    epic_data: dict[str, Any] = read_json_optional(epic_file) or {}
                    registry: dict[str, Any] = read_json_optional(epics_file) or {"version": "1.0", "epics": []}
                    if outcome == "approved":
                        promoted = mark_plan_executed(
                            feature_data, epic_data, registry, plan_entry, feature_slug, epic_slug, now
                        )
                    more_plans = any(plan.get("executed") is not True for plan in feature_data["plans"])
                    backlog, backlog_files = items.apply(txn, more_plans=more_plans, by=SIGNED_BY, now=now)
                    if mirror is not None:
                        mirror.stage(txn)
                    if items_copy is not None:
                        items_copy.stage(txn)
                    txn.write_json(feature_file, feature_data)
                    if promoted:
                        txn.write_json(epic_file, epic_data)
                        txn.write_json(epics_file, registry)
                break
            except RetryWithFreshFacts:
                continue

    except ValidationError as exc:
        env.error(VERB, exc.code, exc.message, exc.details, exit_code=env.EXIT_VALIDATION)
    except LockTimeoutError as exc:
        error_mapping.emit_mapped_error(VERB, exc)
    except Exception as exc:
        env.error(VERB, env.EC_IO, str(exc), exit_code=env.EXIT_IO)

    files_touched = (mirror.files_touched if mirror is not None else []) + [str(feature_file)] + backlog_files
    if promoted:
        files_touched += [str(epic_file), str(epics_file)]

    env.success(
        VERB,
        statuses={feature_slug: feature_data["status"], run_id: outcome},
        files_touched=files_touched,
        extra={
            "extra": {
                "plan_executed": plan_entry.get("executed") is True,
                "promoted": promoted,
                "mirrored": mirror.mirrored if mirror is not None else [],
                "evidence_bytes": mirror.evidence_bytes if mirror is not None else 0,
                "backlog": backlog,
            }
        },
    )
