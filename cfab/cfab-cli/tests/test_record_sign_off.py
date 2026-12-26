"""Tests for the record-sign-off verb."""

from __future__ import annotations

import json
import os
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pytest
from click.testing import CliRunner

from tests.conftest import make_epic, make_feature

PNG = b"\x89PNG\r\n\x1a\n" + bytes(range(256)) * 3


def _plan(slug: str, rd_slug: str, executed: bool = False) -> dict[str, Any]:
    plan = {"slug": slug, "name": slug, "rd_slug": rd_slug, "status": "complete", "path": f"plans/{slug}.md"}
    if executed:
        plan["executed"] = True
    return plan


def _seed(
    cfab_dir: Path,
    runs: list[dict[str, Any]] | None = None,
    plans: list[dict[str, Any]] | None = None,
    status: str = "complete",
) -> dict[str, Path]:
    epic_dir = make_epic(cfab_dir, "e", features=[{"slug": "f", "status": status}])
    feature_dir = make_feature(
        cfab_dir,
        "e",
        "f",
        status=status,
        rds=[
            {"slug": "1-r", "name": "R", "status": "complete", "path": "rds/1-r.md"},
            {"slug": "2-r", "name": "R2", "status": "complete", "path": "rds/2-r.md"},
        ],
        plans=plans if plans is not None else [_plan("p1", "1-r")],
    )
    feature_file = feature_dir / "feature.json"
    feature = json.loads(feature_file.read_text())
    feature["factory_runs"] = runs or []
    feature_file.write_text(json.dumps(feature, indent=2))
    return {
        "feature": feature_file,
        "epic": epic_dir / "epic.json",
        "epics": cfab_dir / "planning" / "epics.json",
        "run_dir": feature_dir / "factory-runs" / "r1",
    }


def _run(run_id: str = "r1", plan_slug: str = "p1", **fields: Any) -> dict[str, Any]:
    return {"run_id": run_id, "plan_slug": plan_slug, "status": "completed", **fields}


def _results(**cases: str) -> dict[str, Any]:
    return {"schema_version": 1, "cases": [{"id": cid.replace("_", "-"), "result": res} for cid, res in cases.items()]}


def _reruns(*reruns: dict[str, str]) -> dict[str, Any]:
    return {
        "schema_version": 1,
        "reruns": [
            {"rerun": n, "cases": [{"id": cid.replace("_", "-"), "result": res} for cid, res in cases.items()]}
            for n, cases in enumerate(reruns, start=1)
        ],
    }


def _reports(
    tmp_path: Path,
    e2e: dict[str, Any] | None = None,
    reruns: dict[str, Any] | None = None,
    texts: dict[str, str] | None = None,
    evidence: dict[str, bytes] | None = None,
    listed: list[str] | None = None,
    name: str = "factory_dir",
) -> Path:
    reports = tmp_path / name
    reports.mkdir(parents=True, exist_ok=True)
    if e2e is not None:
        (reports / "e2e-results.json").write_text(json.dumps(e2e), encoding="utf-8")
    if reruns is not None:
        (reports / "review-reruns.json").write_text(json.dumps(reruns), encoding="utf-8")
    for rel, content in (texts or {}).items():
        (reports / rel).write_text(content, encoding="utf-8")
    for rel, data in (evidence or {}).items():
        target = reports / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    if evidence is not None or listed is not None:
        paths = listed if listed is not None else list(evidence or {})
        index = {"schema_version": 1, "run_id": "r1", "entries": [{"path": p} for p in paths]}
        (reports / "evidence").mkdir(parents=True, exist_ok=True)
        (reports / "evidence" / "index.json").write_text(json.dumps(index), encoding="utf-8")
    return reports


def _waivers(tmp_path: Path, waivers: Any, name: str = "w.json") -> Path:
    path = tmp_path / name
    path.write_text(json.dumps(waivers), encoding="utf-8")
    return path


def _invoke(cfab_dir: Path, args: list[str], stdin: str | None = None) -> tuple[int, dict | None]:
    from cfab_cli.cli import cli

    result = CliRunner().invoke(
        cli, args, input=stdin, catch_exceptions=False, obj={"human": False, "cfab_dir": cfab_dir}
    )
    try:
        return result.exit_code, json.loads(result.output)
    except ValueError:
        return result.exit_code, None


def _sign(cfab_dir: Path, outcome: str, *extra: str, run_id: str = "r1", stdin: str | None = None):
    args = ["record-sign-off", "e", "f", "1-r", "--run-id", run_id, "--outcome", outcome, *extra]
    return _invoke(cfab_dir, args, stdin=stdin)


def _feature(paths: dict[str, Path]) -> dict[str, Any]:
    return json.loads(paths["feature"].read_text())


def _entry(paths: dict[str, Path], run_id: str = "r1") -> dict[str, Any]:
    return next(r for r in _feature(paths)["factory_runs"] if r["run_id"] == run_id)


def _plan_executed(paths: dict[str, Path], index: int = 0) -> bool:
    return _feature(paths)["plans"][index].get("executed") is True


def _snapshot(root: Path) -> dict[str, bytes]:
    return {str(p.relative_to(root)): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


SIGN_OFF_TEXTS = {
    "review-checklist.md": "# Review checklist\n\n## Sign-off\n",
    "review-reruns.json": json.dumps(_reruns({"M_4": "pass"})),
    "backlog-handoff.md": "# Backlog hand-off\n",
    "findings.json": json.dumps({"schema_version": 1, "items": []}),
    "run-metrics.json": json.dumps({"finding_outcomes": {"counts": {}}}),
}


def test_R6_T1_fr29_fr31_approved_with_every_failing_case_waived_marks_and_promotes(
    cfab_dir: Path, tmp_path: Path
) -> None:
    paths = _seed(cfab_dir, runs=[_run(test_status="failing")])
    reports = _reports(tmp_path, e2e=_results(M_2="fail", M_4="fail", M_1="pass"))
    waivers = [{"case": "M-2", "note": "known flake on CI box"}, {"case": "M-4", "note": "fixed upstream"}]

    code, data = _sign(
        cfab_dir, "approved", "--reports", str(reports), "--waivers-file", str(_waivers(tmp_path, waivers)),
        "--note", "ok", "--signed-at", "2026-10-23T10:00:00Z",
    )

    assert code == 0
    assert _entry(paths)["sign_off"] == {
        "outcome": "approved",
        "signed_at": "2026-10-23T10:00:00Z",
        "waivers": waivers,
        "run_waiver": None,
        "note": "ok",
        "by": "cfab-review",
    }
    assert _plan_executed(paths)
    assert _feature(paths)["status"] == "executed"
    assert data["post_cascade"]["extra"]["plan_executed"] is True
    assert data["post_cascade"]["extra"]["promoted"] is True


def test_R6_T2_fr30_approved_with_unwaived_failing_case_refused(cfab_dir: Path, tmp_path: Path) -> None:
    _seed(cfab_dir, runs=[_run(test_status="failing")])
    reports = _reports(tmp_path, e2e=_results(M_2="fail", M_4="fail"))

    code, data = _sign(
        cfab_dir, "approved", "--reports", str(reports),
        "--waivers-file", str(_waivers(tmp_path, [{"case": "M-2", "note": "n"}])),
    )

    assert code == 1
    assert data["error"]["code"] == "PRECONDITION_ERROR"
    assert data["error"]["details"]["reason"] == "waiver_missing"
    assert data["error"]["details"]["cases"] == ["M-4"]


def test_R6_T3_fr30_waiver_refusal_writes_nothing(cfab_dir: Path, tmp_path: Path) -> None:
    paths = _seed(cfab_dir, runs=[_run(test_status="failing")])
    reports = _reports(
        tmp_path, e2e=_results(M_2="fail", M_4="fail"), texts={"review-checklist.md": "# checklist\n"}
    )
    before = {name: paths[name].read_bytes() for name in ("feature", "epic")}

    code, _ = _sign(
        cfab_dir, "approved", "--reports", str(reports),
        "--waivers-file", str(_waivers(tmp_path, [{"case": "M-2", "note": "n"}])),
    )

    assert code == 1
    assert {name: paths[name].read_bytes() for name in ("feature", "epic")} == before
    assert "sign_off" not in _entry(paths)
    assert "sign_off_history" not in _entry(paths)
    assert not (paths["run_dir"] / "review-checklist.md").exists()


def test_R6_T4_fr30_failing_case_passed_by_review_rerun_needs_no_waiver(cfab_dir: Path, tmp_path: Path) -> None:
    paths = _seed(cfab_dir, runs=[_run(test_status="failing")])
    reports = _reports(tmp_path, e2e=_results(M_4="fail"), reruns=_reruns({"M_4": "pass"}))

    code, _ = _sign(cfab_dir, "approved", "--reports", str(reports))

    assert code == 0
    assert _plan_executed(paths)


def test_R6_T5_fr30_case_failed_in_later_review_rerun_needs_waiver(cfab_dir: Path, tmp_path: Path) -> None:
    paths = _seed(cfab_dir, runs=[_run(test_status="pass")])
    reports = _reports(tmp_path, e2e=_results(M_1="pass"), reruns=_reruns({"M_1": "fail"}))

    code, data = _sign(cfab_dir, "approved", "--reports", str(reports))

    assert code == 1
    assert data["error"]["details"]["reason"] == "waiver_missing"
    assert data["error"]["details"]["cases"] == ["M-1"]
    assert not _plan_executed(paths)


def test_R6_T6_fr30_last_of_several_reruns_decides_failing(cfab_dir: Path, tmp_path: Path) -> None:
    _seed(cfab_dir, runs=[_run(test_status="failing")])
    reports = _reports(tmp_path, e2e=_results(M_4="fail"), reruns=_reruns({"M_4": "pass"}, {"M_4": "fail"}))

    code, data = _sign(cfab_dir, "approved", "--reports", str(reports))

    assert code == 1
    assert data["error"]["details"]["reason"] == "waiver_missing"
    assert data["error"]["details"]["cases"] == ["M-4"]


def test_R6_T7_fr57_approved_on_not_run_refused_without_run_waiver(cfab_dir: Path, tmp_path: Path) -> None:
    paths = _seed(cfab_dir, runs=[_run(test_status="not_run")])

    results = [_sign(cfab_dir, "approved"), _sign(cfab_dir, "approved", "--run-waiver", "   ")]

    for code, data in results:
        assert code == 1
        assert data["error"]["code"] == "PRECONDITION_ERROR"
        assert data["error"]["details"]["reason"] == "run_waiver_missing"
    assert not _plan_executed(paths)


def test_R6_T8_fr57_approved_on_not_run_with_run_waiver_accepted(cfab_dir: Path, tmp_path: Path) -> None:
    paths = _seed(cfab_dir, runs=[_run(test_status="not_run")])
    reports = _reports(tmp_path)

    code, _ = _sign(
        cfab_dir, "approved", "--reports", str(reports), "--run-waiver", "test servers down all week"
    )

    assert code == 0
    assert _entry(paths)["sign_off"]["run_waiver"] == "test servers down all week"
    assert _plan_executed(paths)


@pytest.mark.parametrize("outcome", ["changes-requested", "blocked"])
def test_R6_T9_fr56_changes_requested_and_blocked_record_but_never_mark(
    cfab_dir: Path, tmp_path: Path, outcome: str
) -> None:
    paths = _seed(cfab_dir, runs=[_run(test_status="failing")])

    code, data = _sign(cfab_dir, outcome)

    assert code == 0
    assert _entry(paths)["sign_off"]["outcome"] == outcome
    assert not _plan_executed(paths)
    assert _feature(paths)["status"] == "complete"
    assert data["post_cascade"]["extra"]["plan_executed"] is False


def test_R6_T10_fr58_every_call_appends_history_and_sign_off_is_latest(cfab_dir: Path, tmp_path: Path) -> None:
    paths = _seed(cfab_dir, runs=[_run(test_status="failing")])
    reports = _reports(tmp_path, e2e=_results(M_4="fail"))
    waivers = str(_waivers(tmp_path, [{"case": "M-4", "note": "accepted risk"}]))

    _sign(cfab_dir, "changes-requested", "--reports", str(reports))
    _sign(cfab_dir, "blocked", "--reports", str(reports))
    code, _ = _sign(cfab_dir, "approved", "--reports", str(reports), "--waivers-file", waivers)

    entry = _entry(paths)
    assert code == 0
    assert [s["outcome"] for s in entry["sign_off_history"]] == ["changes-requested", "blocked", "approved"]
    assert entry["sign_off"] == entry["sign_off_history"][2]


def test_R6_T11_fr58_later_blocked_after_approved_does_not_unmark(cfab_dir: Path, tmp_path: Path) -> None:
    paths = _seed(cfab_dir, runs=[_run(test_status="pass")])
    _sign(cfab_dir, "approved")
    assert _plan_executed(paths) and _feature(paths)["status"] == "executed"

    code, _ = _sign(cfab_dir, "blocked")

    assert code == 0
    assert _plan_executed(paths)
    assert _feature(paths)["status"] == "executed"
    assert _entry(paths)["sign_off"]["outcome"] == "blocked"


def test_R6_T12_ac40_changes_requested_then_approved_counts_as_approved(cfab_dir: Path, tmp_path: Path) -> None:
    from cfab_cli.engine.executed import blocking_runs

    paths = _seed(cfab_dir, runs=[_run(test_status="failing")], plans=[_plan("p1", "1-r"), _plan("p2", "2-r")])
    reports = _reports(tmp_path, e2e=_results(M_4="fail"))
    waivers = str(_waivers(tmp_path, [{"case": "M-4", "note": "accepted"}]))
    _sign(cfab_dir, "changes-requested", "--reports", str(reports))
    _sign(cfab_dir, "approved", "--reports", str(reports), "--waivers-file", waivers)

    assert blocking_runs(_feature(paths)) == []
    code, _ = _invoke(cfab_dir, ["mark-executed", "e", "f"])

    assert code == 0
    assert [s["outcome"] for s in _entry(paths)["sign_off_history"]] == ["changes-requested", "approved"]


def test_R6_T13_fr30_waiver_for_unknown_case_is_validation_error(cfab_dir: Path, tmp_path: Path) -> None:
    paths = _seed(cfab_dir, runs=[_run(test_status="failing")])
    reports = _reports(tmp_path, e2e=_results(M_1="pass", M_2="pass", M_3="pass", M_4="fail"))
    before = paths["feature"].read_bytes()

    code, data = _sign(
        cfab_dir, "approved", "--reports", str(reports),
        "--waivers-file", str(_waivers(tmp_path, [{"case": "M-99", "note": "x"}])),
    )

    assert code == 1
    assert data["error"]["code"] == "VALIDATION_ERROR"
    assert paths["feature"].read_bytes() == before


def test_R6_T14_fr30_waiver_with_empty_note_is_validation_error(cfab_dir: Path, tmp_path: Path) -> None:
    paths = _seed(cfab_dir, runs=[_run(test_status="failing")])
    reports = _reports(tmp_path, e2e=_results(M_4="fail"))
    before = paths["feature"].read_bytes()

    code, data = _sign(
        cfab_dir, "approved", "--reports", str(reports),
        "--waivers-file", str(_waivers(tmp_path, [{"case": "M-4", "note": ""}])),
    )

    assert code == 1
    assert data["error"]["code"] == "VALIDATION_ERROR"
    assert paths["feature"].read_bytes() == before


def test_R6_T15_fr29_run_without_entry_refused_run_not_recorded(cfab_dir: Path, tmp_path: Path) -> None:
    _seed(cfab_dir, runs=[_run("r1")])

    code, data = _sign(cfab_dir, "approved", run_id="r9")

    assert code == 1
    assert data["error"]["code"] == "PRECONDITION_ERROR"
    assert data["error"]["details"]["reason"] == "run_not_recorded"


def test_R6_T16_fr29_missing_feature_rd_or_plan_refused_like_record_factory_run(
    cfab_dir: Path, tmp_path: Path
) -> None:
    _seed(cfab_dir, runs=[_run()], plans=[_plan("p1", "1-r")])
    base = ["--run-id", "r1", "--outcome", "approved"]

    _, no_feature = _invoke(cfab_dir, ["record-sign-off", "e", "nope", "1-r", *base])
    _, no_rd = _invoke(cfab_dir, ["record-sign-off", "e", "f", "9-r", *base])
    _, no_plan = _invoke(cfab_dir, ["record-sign-off", "e", "f", "2-r", *base])

    for data, key in ((no_feature, "available_features"), (no_rd, "available_rds"), (no_plan, "available_plans")):
        assert data["error"]["code"] == "PRECONDITION_ERROR"
        assert key in data["error"]["details"]


def test_R6_T17_fr29_unsafe_run_id_refused_before_any_read(cfab_dir: Path) -> None:
    code, data = _sign(cfab_dir, "approved", run_id="../x")

    assert code == 1
    assert data["error"]["code"] == "VALIDATION_ERROR"
    assert data["error"]["details"]["run_id"] == "../x"


def test_R6_T18_fr30_waiver_case_ids_are_normalised(cfab_dir: Path, tmp_path: Path) -> None:
    paths = _seed(cfab_dir, runs=[_run(test_status="failing")])
    reports = _reports(tmp_path, e2e=_results(M_4="fail"))

    code, _ = _sign(
        cfab_dir, "approved", "--reports", str(reports),
        "--waivers-file", str(_waivers(tmp_path, [{"case": "M-004", "note": "n"}])),
    )

    assert code == 0
    assert _entry(paths)["sign_off"]["waivers"] == [{"case": "M-4", "note": "n"}]


def test_R6_T19_fr30_waivers_file_dash_reads_stdin(cfab_dir: Path, tmp_path: Path) -> None:
    paths = _seed(cfab_dir, runs=[_run(test_status="failing")])
    reports = _reports(tmp_path, e2e=_results(M_4="fail"))

    code, _ = _sign(
        cfab_dir, "approved", "--reports", str(reports), "--waivers-file", "-",
        stdin='[{"case": "M-4", "note": "n"}]',
    )

    assert code == 0
    assert _entry(paths)["sign_off"]["waivers"] == [{"case": "M-4", "note": "n"}]


def test_R6_T20_fr29_signed_at_defaults_to_now(cfab_dir: Path) -> None:
    paths = _seed(cfab_dir, runs=[_run(test_status="failing")])
    t0 = datetime.now(timezone.utc).replace(microsecond=0)

    _sign(cfab_dir, "changes-requested")

    t1 = datetime.now(timezone.utc)
    signed_at = _entry(paths)["sign_off"]["signed_at"]
    parsed = datetime.fromisoformat(signed_at.replace("Z", "+00:00"))
    assert parsed.tzinfo is not None and parsed.utcoffset().total_seconds() == 0
    assert t0 <= parsed <= t1


def test_R6_T21_fr32_reports_sign_off_files_and_new_evidence_are_mirrored(cfab_dir: Path, tmp_path: Path) -> None:
    paths = _seed(cfab_dir, runs=[_run(test_status="failing")])
    reports = _reports(tmp_path, texts=SIGN_OFF_TEXTS, evidence={"evidence/M-4/r1-01-after.png": PNG})

    code, data = _sign(cfab_dir, "changes-requested", "--reports", str(reports))

    assert code == 0
    for rel in [*SIGN_OFF_TEXTS, "evidence/M-4/r1-01-after.png"]:
        assert (paths["run_dir"] / rel).read_bytes() == (reports / rel).read_bytes()
    extra = data["post_cascade"]["extra"]
    assert set(extra["mirrored"]) >= {*SIGN_OFF_TEXTS, "evidence/M-4/r1-01-after.png"}
    assert extra["evidence_bytes"] == len(PNG)


def test_R6_T22_fr32_evidence_mirrored_by_recording_is_not_rewritten(cfab_dir: Path, tmp_path: Path) -> None:
    paths = _seed(cfab_dir, runs=[])
    reports = _reports(tmp_path, evidence={"evidence/M-1/p1-01-login.png": PNG})
    (reports / "run-state.json").write_text(json.dumps({"test_status": "pass"}))
    code, _ = _invoke(
        cfab_dir, ["record-factory-run", "e", "f", "1-r", "--run-id", "r1", "--reports", str(reports)]
    )
    assert code == 0
    mirrored = paths["run_dir"] / "evidence/M-1/p1-01-login.png"
    os.utime(mirrored, ns=(1_000_000_000_000_000_000, 1_000_000_000_000_000_000))

    code, data = _sign(cfab_dir, "changes-requested", "--reports", str(reports))

    assert code == 0
    assert mirrored.stat().st_mtime_ns == 1_000_000_000_000_000_000
    assert data["post_cascade"]["extra"]["evidence_bytes"] == 0


def test_R6_T23_ac20_mirror_holds_every_review_file_after_run_dir_deleted(cfab_dir: Path, tmp_path: Path) -> None:
    paths = _seed(cfab_dir, runs=[_run(test_status="failing")])
    reports = _reports(tmp_path, texts=SIGN_OFF_TEXTS, evidence={"evidence/M-4/r1-01-after.png": PNG})
    _sign(cfab_dir, "changes-requested", "--reports", str(reports))
    copy_before = _snapshot(paths["run_dir"])

    shutil.rmtree(reports)

    after = _snapshot(paths["run_dir"])
    expected = [*SIGN_OFF_TEXTS, "evidence/index.json", "evidence/M-4/r1-01-after.png"]
    for rel in expected:
        assert rel in after
        assert after[rel] == copy_before[rel]


def test_R6_T24_fr30_without_reports_failing_cases_read_from_mirror(cfab_dir: Path, tmp_path: Path) -> None:
    paths = _seed(cfab_dir, runs=[_run(test_status="failing")])
    paths["run_dir"].mkdir(parents=True)
    (paths["run_dir"] / "e2e-results.json").write_text(json.dumps(_results(M_4="fail")))

    code, data = _sign(cfab_dir, "approved")

    assert code == 1
    assert data["error"]["details"]["reason"] == "waiver_missing"
    assert data["error"]["details"]["cases"] == ["M-4"]


@pytest.mark.parametrize("fields", [{"test_status": "pass"}, {}])
def test_R6_T25_fr56_approved_on_pass_or_no_verdict_needs_no_waiver(
    cfab_dir: Path, tmp_path: Path, fields: dict[str, Any]
) -> None:
    paths = _seed(cfab_dir, runs=[_run(**fields)])

    code, _ = _sign(cfab_dir, "approved")

    assert code == 0
    assert _plan_executed(paths)


def test_R6_T26_fr29_post_cascade_carries_feature_status_and_run_outcome(cfab_dir: Path, tmp_path: Path) -> None:
    _seed(cfab_dir, runs=[_run(test_status="failing")])
    reports = _reports(tmp_path, e2e=_results(M_2="fail", M_4="fail", M_1="pass"))
    waivers = [{"case": "M-2", "note": "a"}, {"case": "M-4", "note": "b"}]

    _, data = _sign(
        cfab_dir, "approved", "--reports", str(reports), "--waivers-file", str(_waivers(tmp_path, waivers)),
        "--note", "ok", "--signed-at", "2026-10-23T10:00:00Z",
    )

    assert data["post_cascade"]["statuses"] == {"f": "executed", "r1": "approved"}
    assert {"plan_executed", "promoted", "mirrored", "evidence_bytes"} <= set(data["post_cascade"]["extra"])


def test_R6_T27_fr31_epic_json_written_only_on_promotion(cfab_dir: Path) -> None:
    paths = _seed(cfab_dir, runs=[_run(test_status="failing")])
    before = {name: paths[name].read_bytes() for name in ("epic", "epics")}

    code, _ = _sign(cfab_dir, "changes-requested")

    assert code == 0
    assert {name: paths[name].read_bytes() for name in ("epic", "epics")} == before


def test_fr29_invalid_outcome_is_a_usage_error_and_writes_nothing(cfab_dir: Path) -> None:
    paths = _seed(cfab_dir, runs=[_run(test_status="failing")])
    before = paths["feature"].read_bytes()

    code, data = _sign(cfab_dir, "rejected")

    assert code == 5
    assert data["error"]["code"] == "USAGE_ERROR"
    assert paths["feature"].read_bytes() == before


def test_R6_T29_fr32_traversal_in_evidence_index_refuses_and_records_nothing(cfab_dir: Path, tmp_path: Path) -> None:
    paths = _seed(cfab_dir, runs=[_run(test_status="failing")])
    reports = _reports(tmp_path, texts={"run-state.json": "{}"}, listed=["evidence/../run-state.json"])

    code, data = _sign(cfab_dir, "changes-requested", "--reports", str(reports))

    assert code == 1
    assert data["error"]["code"] == "PRECONDITION_ERROR"
    assert "sign_off" not in _entry(paths)
    assert not paths["run_dir"].exists()


@pytest.mark.parametrize(
    "waivers",
    [
        {"case": "M-4", "note": "n"},
        ["M-4"],
        [{"case": 4, "note": "n"}],
        [{"case": "X-4", "note": "n"}],
        [{"case": "M-4", "note": "  "}],
        [{"case": "M-4", "note": "a"}, {"case": "M-004", "note": "b"}],
    ],
)
def test_fr30_malformed_waivers_are_validation_errors(cfab_dir: Path, tmp_path: Path, waivers: Any) -> None:
    paths = _seed(cfab_dir, runs=[_run(test_status="failing")])
    reports = _reports(tmp_path, e2e=_results(M_4="fail"))
    before = paths["feature"].read_bytes()

    code, data = _sign(
        cfab_dir, "approved", "--reports", str(reports), "--waivers-file", str(_waivers(tmp_path, waivers))
    )

    assert code == 1
    assert data["error"]["code"] == "VALIDATION_ERROR"
    assert paths["feature"].read_bytes() == before


def test_fr30_unreadable_or_unparseable_waivers_file_is_validation_error(cfab_dir: Path, tmp_path: Path) -> None:
    _seed(cfab_dir, runs=[_run(test_status="failing")])
    broken = tmp_path / "broken.json"
    broken.write_text("{not json")

    _, missing = _sign(cfab_dir, "approved", "--waivers-file", str(tmp_path / "absent.json"))
    _, unparseable = _sign(cfab_dir, "approved", "--waivers-file", str(broken))

    assert missing["error"]["code"] == "VALIDATION_ERROR"
    assert unparseable["error"]["code"] == "VALIDATION_ERROR"


def test_fr30_waiver_without_any_test_results_is_unknown(cfab_dir: Path, tmp_path: Path) -> None:
    _seed(cfab_dir, runs=[_run()])

    code, data = _sign(
        cfab_dir, "approved", "--waivers-file", str(_waivers(tmp_path, [{"case": "M-1", "note": "n"}]))
    )

    assert code == 1
    assert data["error"]["code"] == "VALIDATION_ERROR"


def test_fr30_review_reruns_read_from_mirror_and_unparseable_results_ignored(
    cfab_dir: Path, tmp_path: Path
) -> None:
    paths = _seed(cfab_dir, runs=[_run(test_status="failing")])
    paths["run_dir"].mkdir(parents=True)
    (paths["run_dir"] / "e2e-results.json").write_text(json.dumps(_results(M_4="fail")))
    (paths["run_dir"] / "review-reruns.json").write_text(json.dumps(_reruns({"M_4": "pass"})))
    reports = _reports(tmp_path, texts={"e2e-results.json": "{broken"})

    first, _ = _sign(cfab_dir, "approved")
    second, _ = _sign(cfab_dir, "approved", "--reports", str(reports))

    assert (first, second) == (0, 0)


def test_fr30_case_seen_only_in_a_rerun_counts_and_malformed_rows_are_skipped(
    cfab_dir: Path, tmp_path: Path
) -> None:
    _seed(cfab_dir, runs=[_run(test_status="pass")])
    e2e = {"cases": [{"id": "M-1", "result": "pass"}, "junk", {"id": "bogus", "result": "fail"}]}
    reruns = {"reruns": [{"cases": [{"id": "M-7", "result": "fail"}, 3]}, "junk"]}
    reports = _reports(tmp_path, e2e=e2e, reruns=reruns)

    code, data = _sign(cfab_dir, "approved", "--reports", str(reports))

    assert code == 1
    assert data["error"]["details"]["cases"] == ["M-7"]


def test_fr29_invalid_signed_at_is_validation_error(cfab_dir: Path) -> None:
    paths = _seed(cfab_dir, runs=[_run(test_status="failing")])
    before = paths["feature"].read_bytes()

    code, data = _sign(cfab_dir, "changes-requested", "--signed-at", "yesterday")

    assert code == 1
    assert data["error"]["code"] == "VALIDATION_ERROR"
    assert paths["feature"].read_bytes() == before


def test_fr31_approved_marks_the_plan_the_run_was_recorded_against(cfab_dir: Path, tmp_path: Path) -> None:
    plans = [_plan("p1", "1-r"), _plan("p1b", "1-r")]
    paths = _seed(cfab_dir, runs=[_run(plan_slug="p1b", test_status="pass")], plans=plans)

    code, data = _sign(cfab_dir, "approved")

    assert code == 0
    assert [p.get("executed") is True for p in _feature(paths)["plans"]] == [False, True]
    assert data["post_cascade"]["extra"]["promoted"] is False


def test_fr29_sc13_plan_slug_is_not_a_sign_off_option(cfab_dir: Path) -> None:
    _seed(cfab_dir, runs=[_run(test_status="pass")])

    code, data = _sign(cfab_dir, "approved", "--plan-slug", "p1")

    assert code != 0
    assert data["error"]["code"] == "USAGE_ERROR"


def _write_concurrently(monkeypatch: pytest.MonkeyPatch, module: Any, feature_file: Path, change: Any) -> None:
    real = module.Transaction

    class Racing(real):  # type: ignore[misc, valid-type]
        def __enter__(self):
            feature = json.loads(feature_file.read_text())
            change(feature)
            feature_file.write_text(json.dumps(feature, indent=2))
            return super().__enter__()

    monkeypatch.setattr(module, "Transaction", Racing)


def test_fr58_sign_off_keeps_a_run_recorded_while_it_ran(
    cfab_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import cfab_cli.verbs.planning.sign_off as sign_off_module

    paths = _seed(cfab_dir, runs=[_run(test_status="pass")])
    _write_concurrently(monkeypatch, sign_off_module, paths["feature"],
                        lambda feature: feature["factory_runs"].append(_run("r2", test_status="pass")))

    code, _ = _sign(cfab_dir, "changes-requested")

    assert code == 0
    assert [r["run_id"] for r in _feature(paths)["factory_runs"]] == ["r1", "r2"]
    assert _entry(paths)["sign_off"]["outcome"] == "changes-requested"


def test_fr30_approval_rechecks_a_verdict_rerecorded_while_it_ran(
    cfab_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import cfab_cli.verbs.planning.sign_off as sign_off_module

    paths = _seed(cfab_dir, runs=[_run(test_status="pass")])
    _write_concurrently(monkeypatch, sign_off_module, paths["feature"],
                        lambda feature: feature["factory_runs"][0].update(test_status="not_run"))

    code, data = _sign(cfab_dir, "approved")

    assert code == 1
    assert data["error"]["details"]["reason"] == "run_waiver_missing"
    assert "sign_off" not in _entry(paths)


def test_fr30_fr48_waiver_on_a_run_without_results_names_an_e2e_case(cfab_dir: Path, tmp_path: Path) -> None:
    paths = _seed(cfab_dir, runs=[_run()])
    paths["run_dir"].mkdir(parents=True)
    (paths["run_dir"] / "e2e.md").write_text("### Test Case M-001: Login\n\n### Test Case M-002: Logout\n")

    code, _ = _sign(
        cfab_dir, "approved", "--waivers-file", str(_waivers(tmp_path, [{"case": "M-1", "note": "manual"}]))
    )
    bad_code, bad = _sign(
        cfab_dir, "approved", "--waivers-file", str(_waivers(tmp_path, [{"case": "M-9", "note": "n"}], "b.json"))
    )

    assert code == 0
    assert _entry(paths)["sign_off_history"][0]["waivers"] == [{"case": "M-1", "note": "manual"}]
    assert bad_code == 1
    assert bad["error"]["details"]["cases"] == ["M-9"]


def test_fr30_reports_e2e_md_wins_over_the_mirror_for_known_cases(cfab_dir: Path, tmp_path: Path) -> None:
    paths = _seed(cfab_dir, runs=[_run(test_status="n/a")])
    reports = _reports(tmp_path, texts={"e2e.md": "### Test Case M-3: Report\n"})

    code, _ = _sign(
        cfab_dir, "blocked", "--reports", str(reports),
        "--waivers-file", str(_waivers(tmp_path, [{"case": "M-003", "note": "n"}])),
    )

    assert code == 0
    assert _entry(paths)["sign_off"]["waivers"] == [{"case": "M-3", "note": "n"}]


def test_fr29_unexpected_failure_is_an_io_error(cfab_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _seed(cfab_dir, runs=[_run(test_status="pass")])
    import cfab_cli.verbs.planning.sign_off as sign_off_module

    def boom(*args: Any, **kwargs: Any) -> None:
        raise RuntimeError("disk on fire")

    monkeypatch.setattr(sign_off_module, "mark_plan_executed", boom)

    code, data = _sign(cfab_dir, "approved")

    assert code == 2
    assert data["error"]["code"] == "IO_ERROR"
