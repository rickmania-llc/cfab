"""Tests for the executed predicate, the cleanup decision and the mark-executed gate."""

from __future__ import annotations

import copy
import importlib
import json
from pathlib import Path
from typing import Any

import pytest
from click.testing import CliRunner

from tests.conftest import make_epic, make_feature


@pytest.fixture
def ex():
    return importlib.import_module("cfab_cli.engine.executed")


def _run(run_id: str, plan_slug: str = "p1", **fields: Any) -> dict[str, Any]:
    return {"run_id": run_id, "plan_slug": plan_slug, **fields}


def _feature_with_runs(*runs: dict[str, Any], plans: list[str] | None = None) -> dict[str, Any]:
    plan_slugs = plans if plans is not None else sorted({r["plan_slug"] for r in runs})
    return {
        "slug": "f",
        "status": "complete",
        "plans": [{"slug": slug} for slug in plan_slugs],
        "factory_runs": list(runs),
    }


def test_R3_T1_fr58_latest_sign_off_prefers_sign_off_key(ex) -> None:
    entry = {
        "sign_off": {"outcome": "approved"},
        "sign_off_history": [{"outcome": "changes-requested"}, {"outcome": "approved"}],
    }

    assert ex.latest_sign_off(entry) is entry["sign_off"]


def test_R3_T2_fr58_latest_sign_off_falls_back_to_last_history_element(ex) -> None:
    entry = {"sign_off_history": [{"outcome": "changes-requested"}, {"outcome": "blocked"}]}

    assert ex.latest_sign_off(entry) == {"outcome": "blocked"}


def test_R3_T3_fr58_latest_sign_off_none_without_sign_off_or_history(ex) -> None:
    assert ex.latest_sign_off({}) is None
    assert ex.latest_sign_off({"sign_off_history": []}) is None


def test_R3_T4_fr28_latest_run_for_plan_picks_greatest_completed_at(ex) -> None:
    feature = _feature_with_runs(
        _run("a", "p1", completed_at="2026-10-02T00:00:00Z"),
        _run("b", "p1", completed_at="2026-10-01T00:00:00Z"),
        _run("c", "p2", completed_at="2026-10-09T00:00:00Z"),
    )

    assert ex.latest_run_for_plan(feature, "p1")["run_id"] == "a"


def test_R3_T5_fr28_missing_completed_at_sorts_before_any_timestamp(ex) -> None:
    feature = _feature_with_runs(
        _run("a", "p1", completed_at="2026-10-01T00:00:00Z"),
        _run("b", "p1", completed_at=None),
    )

    assert ex.latest_run_for_plan(feature, "p1")["run_id"] == "a"


def test_R3_T6_fr28_completed_at_tie_goes_to_later_position(ex) -> None:
    tied = _feature_with_runs(
        _run("a", "p1", completed_at="2026-10-01T00:00:00Z"),
        _run("b", "p1", completed_at="2026-10-01T00:00:00Z"),
    )
    untimed = _feature_with_runs(_run("x", "p1"), _run("y", "p1"))

    assert ex.latest_run_for_plan(tied, "p1")["run_id"] == "b"
    assert ex.latest_run_for_plan(untimed, "p1")["run_id"] == "y"


def test_R3_T7_fr28_latest_run_for_plan_none_when_plan_has_no_run(ex) -> None:
    feature = _feature_with_runs(_run("c", "p2", completed_at="2026-10-09T00:00:00Z"))

    assert ex.latest_run_for_plan(feature, "p1") is None


def test_R3_T8_fr27_non_gating_verdicts_and_no_verdict_allow_executed(ex) -> None:
    entries = [_run("a", test_status=s) for s in ("pass", "fixed", "n/a")] + [_run("d")]

    assert [ex.run_allows_executed(e) for e in entries] == [True, True, True, True]


def test_R3_T9_fr27_failing_and_not_run_without_sign_off_withhold(ex) -> None:
    entries = [_run("a", test_status="failing"), _run("b", test_status="not_run")]

    assert [ex.run_allows_executed(e) for e in entries] == [False, False]


def test_R3_T10_fr56_approved_sign_off_lifts_the_gate(ex) -> None:
    entries = [
        _run("a", test_status="failing", sign_off={"outcome": "approved"}),
        _run("b", test_status="not_run", sign_off={"outcome": "approved"}),
    ]

    assert [ex.run_allows_executed(e) for e in entries] == [True, True]


def test_R3_T11_fr56_fr58_non_approved_latest_sign_off_keeps_gate_closed(ex) -> None:
    entries = [
        _run("a", test_status="failing", sign_off={"outcome": "changes-requested"}),
        _run("b", test_status="failing", sign_off={"outcome": "blocked"}),
        _run(
            "c",
            test_status="failing",
            sign_off_history=[{"outcome": "approved"}, {"outcome": "blocked"}],
        ),
    ]

    assert [ex.run_allows_executed(e) for e in entries] == [False, False, False]


def test_R3_T12_fr27_non_gating_verdict_ignores_sign_off(ex) -> None:
    entry = _run("a", test_status="pass", sign_off={"outcome": "blocked"})

    assert ex.run_allows_executed(entry) is True


def test_R3_T13_fr28_blocking_runs_returns_each_plans_latest_blocked_run(ex) -> None:
    r1 = _run("r1", "p1", test_status="failing", completed_at="2026-10-01T00:00:00Z")
    r2 = _run("r2", "p2", test_status="pass", completed_at="2026-10-01T00:00:00Z")
    feature = _feature_with_runs(r1, r2)

    assert ex.blocking_runs(feature) == [r1]


def test_R3_T14_fr28_blocking_runs_ignores_planless_and_superseded_runs(ex) -> None:
    feature = _feature_with_runs(
        _run("old", "p1", test_status="failing", completed_at="2026-10-01T00:00:00Z"),
        _run("new", "p1", test_status="pass", completed_at="2026-10-02T00:00:00Z"),
        plans=["p1", "p2"],
    )

    assert ex.blocking_runs(feature) == []


NOW = "2026-10-23T12:00:00Z"
OLD = "2020-01-01T00:00:00Z"


def _dicts(status: str = "complete", plans: list[dict[str, Any]] | None = None):
    feature = {
        "slug": "f",
        "status": status,
        "plans": plans if plans is not None else [{"slug": "p1"}],
    }
    epic = {"slug": "e", "updated_at": OLD, "features": [{"slug": "f", "status": status}]}
    registry = {"version": "1.0", "epics": [{"slug": "e", "updated_at": OLD}]}
    return feature, epic, registry


def test_R3_T15_fr27_mark_plan_executed_marks_last_plan_and_promotes(ex) -> None:
    feature, epic, registry = _dicts(plans=[{"slug": "p1", "executed": True}, {"slug": "p2"}])

    promoted = ex.mark_plan_executed(feature, epic, registry, feature["plans"][1], "f", "e", NOW)

    assert promoted is True
    assert feature["plans"][1]["executed"] is True
    assert feature["status"] == "executed"
    assert feature["executed_at"] == NOW
    assert epic["features"][0]["status"] == "executed"
    assert epic["updated_at"] == NOW
    assert registry["epics"][0]["updated_at"] == NOW


def test_R3_T16_fr27_mark_plan_executed_without_promotion_while_plan_unexecuted(ex) -> None:
    feature, epic, registry = _dicts(plans=[{"slug": "p1"}, {"slug": "p2"}])
    epic_before, registry_before = copy.deepcopy(epic), copy.deepcopy(registry)

    promoted = ex.mark_plan_executed(feature, epic, registry, feature["plans"][1], "f", "e", NOW)

    assert promoted is False
    assert feature["plans"][1]["executed"] is True
    assert feature["plans"][0].get("executed") is not True
    assert feature["status"] == "complete"
    assert epic == epic_before
    assert registry == registry_before


def test_R3_T17_fr27_mark_plan_executed_does_not_promote_incomplete_feature(ex) -> None:
    feature, epic, registry = _dicts(status="planning")

    ex.mark_plan_executed(feature, epic, registry, feature["plans"][0], "f", "e", NOW)

    assert feature["plans"][0]["executed"] is True
    assert feature["status"] == "planning"


def test_R3_T18_fr27_mark_plan_executed_never_demotes_or_restamps(ex) -> None:
    feature, epic, registry = _dicts(status="executed", plans=[{"slug": "p1", "executed": True}])
    feature["executed_at"] = "2026-10-01T00:00:00Z"

    promoted = ex.mark_plan_executed(feature, epic, registry, feature["plans"][0], "f", "e", NOW)

    assert promoted is False
    assert feature["plans"][0]["executed"] is True
    assert feature["status"] == "executed"
    assert feature["executed_at"] == "2026-10-01T00:00:00Z"
    assert all(p.get("executed") is not False for p in feature["plans"])


def test_R3_T19_fr27_factory_promotion_matches_manual_mark_executed(
    ex, cfab_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    paths = _seed_store(cfab_dir, plans=[{"slug": "p1", "rd_slug": "1-r"}])
    feature = json.loads(paths["feature"].read_text())
    epic = json.loads(paths["epic"].read_text())
    registry = json.loads(paths["epics"].read_text())

    ex.mark_plan_executed(feature, epic, registry, feature["plans"][0], "f", "e", NOW)

    verb_module = importlib.import_module("cfab_cli.verbs.planning.executed")
    monkeypatch.setattr(verb_module, "now_utc", lambda: NOW)
    code, _ = _mark_executed(cfab_dir)
    assert code == 0
    manual_feature = json.loads(paths["feature"].read_text())
    manual_epic = json.loads(paths["epic"].read_text())
    manual_registry = json.loads(paths["epics"].read_text())

    assert (feature["status"], feature["executed_at"]) == (
        manual_feature["status"],
        manual_feature["executed_at"],
    )
    assert epic["features"] == manual_epic["features"]
    assert epic["updated_at"] == manual_epic["updated_at"]
    assert registry["epics"][0]["updated_at"] == manual_registry["epics"][0]["updated_at"]


def test_R3_T20_fr56_cleanup_allows_any_signed_off_run_before_status(ex) -> None:
    decisions = [
        ex.cleanup_decision({"status": status}, {"sign_off": {"outcome": outcome}})[0]
        for status in ("completed", "failed")
        for outcome in ("approved", "changes-requested", "blocked")
    ]

    assert decisions == ["allowed"] * 6


def test_R3_T21_fr56_cleanup_needs_confirm_for_failed_and_cancelled(ex) -> None:
    decisions = [
        ex.cleanup_decision({"status": status}, {"run_id": "r"})[0]
        for status in ("failed", "cancelled")
    ]

    assert decisions == ["needs_confirm", "needs_confirm"]


def test_R3_T22_fr56_cleanup_needs_force_for_completed_unreviewed(ex) -> None:
    state = {"status": "completed"}

    assert ex.cleanup_decision(state, {"run_id": "r"}) == ("needs_force", "not_reviewed")
    assert ex.cleanup_decision(state, None) == ("needs_force", "not_reviewed")


def test_R3_T23_fr56_cleanup_needs_force_for_running_and_paused(ex) -> None:
    running = {"status": "running"}
    paused = {"status": "running", "testing_pause": {"step": "deploy"}}

    assert ex.cleanup_decision(running, None) == ("needs_force", "run_active")
    assert ex.cleanup_decision(paused, None) == ("needs_force", "run_active")


def test_R3_T24_fr56_cleanup_needs_force_for_unknown_status_and_missing_state(ex) -> None:
    assert ex.cleanup_decision({"status": "weird"}, None)[0] == "needs_force"
    assert ex.cleanup_decision(None, None) == ("needs_force", "run_state_unreadable")


def test_fr56_cleanup_decision_reasons_name_the_status(ex) -> None:
    assert ex.cleanup_decision({"status": "failed"}, None) == ("needs_confirm", "run_failed")
    assert ex.cleanup_decision({"status": "cancelled"}, None) == ("needs_confirm", "run_cancelled")
    assert ex.cleanup_decision({}, {"sign_off": {"outcome": "approved"}}) == ("allowed", "signed_off")
    assert ex.cleanup_decision(["not", "a", "dict"], None) == ("needs_force", "run_state_unreadable")


def test_fr58_latest_sign_off_tolerates_non_dict_values(ex) -> None:
    assert ex.latest_sign_off({"sign_off": None, "sign_off_history": "x"}) is None
    assert ex.latest_sign_off({"sign_off_history": [{"outcome": "approved"}, "junk"]}) is None


def test_fr28_blocking_runs_tolerates_missing_lists(ex) -> None:
    assert ex.blocking_runs({}) == []
    assert ex.blocking_runs({"plans": [{"slug": "p1"}, "junk"], "factory_runs": None}) == []


def _seed_store(
    cfab_dir: Path,
    status: str = "complete",
    feature_type: str = "standard",
    plans: list[dict[str, Any]] | None = None,
    runs: list[dict[str, Any]] | None = None,
) -> dict[str, Path]:
    make_epic(cfab_dir, "e", features=[{"slug": "f", "status": status}])
    feature_dir = make_feature(
        cfab_dir,
        "e",
        "f",
        status=status,
        feature_type=feature_type,
        plans=plans if plans is not None else [{"slug": "p1", "rd_slug": "1-r"}],
    )
    paths = {
        "feature": feature_dir / "feature.json",
        "epic": cfab_dir / "planning" / "epics" / "e" / "epic.json",
        "epics": cfab_dir / "planning" / "epics.json",
    }
    epic = json.loads(paths["epic"].read_text())
    epic["updated_at"] = OLD
    paths["epic"].write_text(json.dumps(epic, indent=2))
    registry = json.loads(paths["epics"].read_text())
    for entry in registry["epics"]:
        entry["updated_at"] = OLD
    paths["epics"].write_text(json.dumps(registry, indent=2))
    if runs is not None:
        feature = json.loads(paths["feature"].read_text())
        feature["factory_runs"] = runs
        paths["feature"].write_text(json.dumps(feature, indent=2))
    return paths


def _mark_executed(cfab_dir: Path) -> tuple[int, dict]:
    from cfab_cli.cli import cli

    result = CliRunner().invoke(
        cli,
        ["mark-executed", "e", "f"],
        catch_exceptions=False,
        obj={"human": False, "cfab_dir": cfab_dir},
    )
    return result.exit_code, json.loads(result.output)


def _status(paths: dict[str, Path]) -> str:
    return json.loads(paths["feature"].read_text())["status"]


def test_R3_T25_fr28_ac18_mark_executed_refused_for_unsigned_failing_run(cfab_dir: Path) -> None:
    paths = _seed_store(cfab_dir, runs=[_run("r1", "p1", test_status="failing")])

    code, data = _mark_executed(cfab_dir)

    assert code == 1
    assert data["error"]["code"] == "PRECONDITION_ERROR"
    assert "r1" in data["error"]["message"]
    assert "failing" in data["error"]["message"]
    assert data["error"]["details"]["blocking_runs"] == [
        {"run_id": "r1", "plan_slug": "p1", "test_status": "failing", "sign_off_outcome": None}
    ]
    assert _status(paths) == "complete"


def test_R3_T26_fr28_ac18_mark_executed_refused_for_unsigned_not_run(cfab_dir: Path) -> None:
    _seed_store(cfab_dir, runs=[_run("r2", "p1", test_status="not_run")])

    code, data = _mark_executed(cfab_dir)

    assert code == 1
    assert data["error"]["details"]["blocking_runs"][0]["test_status"] == "not_run"


def test_R3_T27_fr28_fr56_refused_after_changes_requested_allowed_after_approved(
    cfab_dir: Path,
) -> None:
    run = _run("r1", "p1", test_status="failing", sign_off={"outcome": "changes-requested"})
    paths = _seed_store(cfab_dir, runs=[run])

    code, data = _mark_executed(cfab_dir)
    assert code == 1
    assert data["error"]["details"]["blocking_runs"][0]["sign_off_outcome"] == "changes-requested"

    feature = json.loads(paths["feature"].read_text())
    feature["factory_runs"][0]["sign_off"] = {"outcome": "approved"}
    paths["feature"].write_text(json.dumps(feature, indent=2))
    code, data = _mark_executed(cfab_dir)

    assert code == 0
    assert _status(paths) == "executed"


def test_R3_T28_fr28_ac18_plan_without_run_and_run_without_verdict_allowed(
    cfab_dir: Path,
) -> None:
    paths = _seed_store(
        cfab_dir,
        plans=[{"slug": "p1", "rd_slug": "1-r"}, {"slug": "p2", "rd_slug": "2-r"}],
        runs=[_run("r2", "p2")],
    )

    code, _ = _mark_executed(cfab_dir)

    assert code == 0
    assert _status(paths) == "executed"


def test_R3_T29_fr28_ac18_two_plans_only_blocking_run_named(cfab_dir: Path) -> None:
    _seed_store(
        cfab_dir,
        plans=[{"slug": "p1", "rd_slug": "1-r"}, {"slug": "p2", "rd_slug": "2-r"}],
        runs=[_run("ok1", "p1", test_status="pass"), _run("bad2", "p2", test_status="failing")],
    )

    code, data = _mark_executed(cfab_dir)

    assert code == 1
    assert [r["run_id"] for r in data["error"]["details"]["blocking_runs"]] == ["bad2"]


def test_R3_T30_fr28_every_blocking_run_listed_message_names_first(cfab_dir: Path) -> None:
    _seed_store(
        cfab_dir,
        plans=[{"slug": "p1", "rd_slug": "1-r"}, {"slug": "p2", "rd_slug": "2-r"}],
        runs=[_run("b1", "p1", test_status="failing"), _run("b2", "p2", test_status="not_run")],
    )

    code, data = _mark_executed(cfab_dir)

    assert code == 1
    assert [r["run_id"] for r in data["error"]["details"]["blocking_runs"]] == ["b1", "b2"]
    assert "b1" in data["error"]["message"]


def test_R3_T31_fr28_older_failing_run_superseded_by_newer_pass_allowed(
    cfab_dir: Path,
) -> None:
    _seed_store(
        cfab_dir,
        runs=[
            _run("old", "p1", test_status="failing", completed_at="2026-10-01T00:00:00Z"),
            _run("new", "p1", test_status="pass", completed_at="2026-10-02T00:00:00Z"),
        ],
    )

    code, _ = _mark_executed(cfab_dir)

    assert code == 0


def test_R3_T32_fr28_ac18_qc_and_triage_verdicts_never_gate(cfab_dir: Path) -> None:
    paths = _seed_store(
        cfab_dir,
        runs=[_run("r1", "p1", qc_status="blockers", triage_status="unresolved", test_status="pass")],
    )

    code, _ = _mark_executed(cfab_dir)

    assert code == 0
    assert _status(paths) == "executed"


def test_R3_T33_fr28_ac65_dev_frd_with_failing_run_marked_without_sign_off(
    cfab_dir: Path,
) -> None:
    paths = _seed_store(
        cfab_dir,
        status="draft",
        feature_type="dev_frd",
        runs=[_run("r1", "p1", test_status="failing")],
    )

    code, _ = _mark_executed(cfab_dir)

    assert code == 0
    assert _status(paths) == "executed"


def test_R3_T34_fr28_status_precondition_checked_before_gate(cfab_dir: Path) -> None:
    _seed_store(cfab_dir, status="planning", runs=[_run("r1", "p1", test_status="failing")])

    code, data = _mark_executed(cfab_dir)

    assert code == 1
    assert "complete" in data["error"]["message"]
    assert "blocking_runs" not in data["error"]["details"]


def test_R3_T35_fr28_refusal_writes_nothing(cfab_dir: Path) -> None:
    paths = _seed_store(cfab_dir, runs=[_run("r1", "p1", test_status="failing")])
    before = {name: path.read_bytes() for name, path in paths.items()}

    code, _ = _mark_executed(cfab_dir)

    assert code == 1
    assert {name: path.read_bytes() for name, path in paths.items()} == before


def _seed_recordable(cfab_dir: Path, status: str = "complete", plan_executed: bool = False,
                     runs: list[dict[str, Any]] | None = None) -> dict[str, Path]:
    plan = {"slug": "p1", "rd_slug": "1-r", "status": "complete", "path": "plans/p1.md"}
    if plan_executed:
        plan["executed"] = True
    paths = _seed_store(cfab_dir, status=status, plans=[plan], runs=runs)
    feature = json.loads(paths["feature"].read_text())
    feature["rds"] = [{"slug": "1-r", "name": "R", "status": "complete", "path": "rds/1-r.md"}]
    paths["feature"].write_text(json.dumps(feature, indent=2))
    return paths


def _reports_dir(tmp_path: Path, run_state: Any = None, e2e_results: Any = None, name: str = "factory_dir") -> Path:
    reports = tmp_path / name
    reports.mkdir(parents=True, exist_ok=True)
    if run_state is not None:
        text = run_state if isinstance(run_state, str) else json.dumps(run_state)
        (reports / "run-state.json").write_text(text, encoding="utf-8")
    if e2e_results is not None:
        (reports / "e2e-results.json").write_text(json.dumps(e2e_results), encoding="utf-8")
    return reports


def _record(cfab_dir: Path, reports: Path, *extra: str, run_id: str = "r1") -> tuple[int, dict | None]:
    from cfab_cli.cli import cli

    result = CliRunner().invoke(
        cli,
        ["record-factory-run", "e", "f", "1-r", "--run-id", run_id, "--reports", str(reports), *extra],
        catch_exceptions=False,
        obj={"human": False, "cfab_dir": cfab_dir},
    )
    try:
        return result.exit_code, json.loads(result.output)
    except ValueError:
        return result.exit_code, None


def _feature(paths: dict[str, Path]) -> dict[str, Any]:
    return json.loads(paths["feature"].read_text())


def _entry(paths: dict[str, Path], run_id: str = "r1") -> dict[str, Any]:
    return next(r for r in _feature(paths)["factory_runs"] if r["run_id"] == run_id)


def _plan_executed(paths: dict[str, Path]) -> bool:
    return _feature(paths)["plans"][0].get("executed") is True


def test_R5_T1_fr26_ac17_pass_verdict_marks_and_promotes(cfab_dir: Path, tmp_path: Path) -> None:
    paths = _seed_recordable(cfab_dir)

    code, _ = _record(cfab_dir, _reports_dir(tmp_path, {"test_status": "pass"}))

    assert code == 0
    assert _entry(paths)["test_status"] == "pass"
    assert _plan_executed(paths)
    assert _status(paths) == "executed"


@pytest.mark.parametrize("verdict", ["fixed", "n/a"])
def test_R5_T2_fr26_ac17_fixed_and_na_mark_and_promote(cfab_dir: Path, tmp_path: Path, verdict: str) -> None:
    paths = _seed_recordable(cfab_dir)

    code, _ = _record(cfab_dir, _reports_dir(tmp_path, {"test_status": verdict}))

    assert code == 0
    assert _plan_executed(paths)
    assert _status(paths) == "executed"


def test_R5_T3_fr26_ac17_no_verdict_behaves_as_today(cfab_dir: Path, tmp_path: Path) -> None:
    paths = _seed_recordable(cfab_dir)

    code, data = _record(cfab_dir, _reports_dir(tmp_path, {"status": "completed"}))

    assert code == 0
    assert _plan_executed(paths)
    new_keys = {"test_status", "test_status_reason", "test_track", "findings_path",
                "e2e_results_path", "test_report_path", "evidence_index_path"}
    assert not new_keys & set(_entry(paths))
    assert data["post_cascade"]["extra"]["executed_withheld"] is False


def test_R5_T4_fr26_ac17_failing_verdict_withholds_executed(cfab_dir: Path, tmp_path: Path) -> None:
    paths = _seed_recordable(cfab_dir)

    code, data = _record(cfab_dir, _reports_dir(tmp_path, {"test_status": "failing"}))

    assert code == 0
    assert _entry(paths)["test_status"] == "failing"
    assert not _plan_executed(paths)
    assert _status(paths) == "complete"
    extra = data["post_cascade"]["extra"]
    assert {k: extra[k] for k in ("test_status", "executed_withheld")} == {
        "test_status": "failing",
        "executed_withheld": True,
    }


def test_R5_T5_fr26_ac17_not_run_verdict_withholds_executed(cfab_dir: Path, tmp_path: Path) -> None:
    paths = _seed_recordable(cfab_dir)
    reports = _reports_dir(tmp_path, {"test_status": "not_run", "test_status_reason": "skipped at launch"})

    _, data = _record(cfab_dir, reports)

    assert not _plan_executed(paths)
    entry = _entry(paths)
    assert (entry["test_status"], entry["test_status_reason"]) == ("not_run", "skipped at launch")
    assert data["post_cascade"]["extra"]["executed_withheld"] is True


def test_R5_T6_fr26_test_status_flag_overrides_both_ways(cfab_dir: Path, tmp_path: Path) -> None:
    paths = _seed_recordable(cfab_dir)

    _record(cfab_dir, _reports_dir(tmp_path, {"test_status": "failing"}), "--test-status", "pass")

    assert _entry(paths)["test_status"] == "pass"
    assert _plan_executed(paths)

    second_store = tmp_path / "second"
    second_store.mkdir()
    second = _seed_recordable(second_store)
    _, data = _record(second_store, _reports_dir(tmp_path, {"test_status": "pass"}, name="fd2"),
                      "--test-status", "failing")

    assert not _plan_executed(second)
    assert data["post_cascade"]["extra"]["executed_withheld"] is True


def test_R5_T7_fr26_parse_falls_back_to_e2e_results_status(cfab_dir: Path, tmp_path: Path) -> None:
    paths = _seed_recordable(cfab_dir)

    _record(cfab_dir, _reports_dir(tmp_path, {"status": "completed"}, {"status": "fixed"}))

    assert _entry(paths)["test_status"] == "fixed"
    assert _plan_executed(paths)


def test_R5_T8_fr26_unreadable_run_state_falls_back_to_e2e_results(cfab_dir: Path, tmp_path: Path) -> None:
    paths = _seed_recordable(cfab_dir)

    _, data = _record(cfab_dir, _reports_dir(tmp_path, "{broken", {"status": "failing"}))

    assert _entry(paths)["test_status"] == "failing"
    assert data["post_cascade"]["extra"]["executed_withheld"] is True


def test_fr26_invalid_test_status_is_a_usage_error_and_writes_nothing(cfab_dir: Path, tmp_path: Path) -> None:
    paths = _seed_recordable(cfab_dir)
    before = paths["feature"].read_bytes()

    code, data = _record(cfab_dir, _reports_dir(tmp_path), "--test-status", "passed")

    assert code == 5
    assert data["error"]["code"] == "USAGE_ERROR"
    assert paths["feature"].read_bytes() == before


def test_R5_T10_fr26_already_executed_plan_never_unmarked(cfab_dir: Path, tmp_path: Path) -> None:
    paths = _seed_recordable(cfab_dir, status="executed", plan_executed=True)

    _record(cfab_dir, _reports_dir(tmp_path, {"test_status": "failing"}), run_id="r2")

    assert _plan_executed(paths)
    assert _status(paths) == "executed"


def test_R5_T14_fr26_test_track_recorded_without_values(cfab_dir: Path, tmp_path: Path) -> None:
    paths = _seed_recordable(cfab_dir)
    track = {"id": "2", "label": "Track 2", "values": {"host": "192.0.2.2"}}

    _record(cfab_dir, _reports_dir(tmp_path, {"test_status": "pass", "test_track": track}))

    assert _entry(paths)["test_track"] == {"id": "2", "label": "Track 2"}


def test_R5_T15_fr58_re_recording_keeps_sign_off_and_history(cfab_dir: Path, tmp_path: Path) -> None:
    sign_off = {"outcome": "changes-requested", "signed_at": "2026-10-20T00:00:00Z"}
    paths = _seed_recordable(cfab_dir, runs=[_run("r1", "p1", sign_off=sign_off, sign_off_history=[sign_off])])

    _record(cfab_dir, _reports_dir(tmp_path, {"test_status": "pass"}))

    runs = [r for r in _feature(paths)["factory_runs"] if r["run_id"] == "r1"]
    assert len(runs) == 1
    assert runs[0]["sign_off"] == sign_off
    assert runs[0]["sign_off_history"] == [sign_off]


def test_R5_T16_fr26_re_record_after_approved_sign_off_keeps_plan_executed(
    cfab_dir: Path, tmp_path: Path
) -> None:
    approved = {"outcome": "approved"}
    paths = _seed_recordable(
        cfab_dir,
        plan_executed=True,
        runs=[_run("r1", "p1", test_status="failing", sign_off=approved, sign_off_history=[approved])],
    )

    _, data = _record(cfab_dir, _reports_dir(tmp_path, {"test_status": "failing"}))

    assert _plan_executed(paths)
    assert data["post_cascade"]["extra"]["executed_withheld"] is not True


def test_R5_T17_fr26_epic_files_untouched_when_withheld(cfab_dir: Path, tmp_path: Path) -> None:
    paths = _seed_recordable(cfab_dir)
    before = {name: paths[name].read_bytes() for name in ("epic", "epics")}

    _record(cfab_dir, _reports_dir(tmp_path, {"test_status": "failing"}))

    assert {name: paths[name].read_bytes() for name in ("epic", "epics")} == before


def test_R5_T18_fr51_pinned_parse_definitions_unchanged() -> None:
    record_run = importlib.import_module("cfab_cli.verbs.planning.record_run")

    assert record_run.QC_ALLOWED_VALUES == ("clean", "warnings", "blockers")
    assert record_run.TRIAGE_ALLOWED_VALUES == ("clean", "partial", "unresolved")
    assert record_run.REPORT_FILES == (
        "triage-report.md", "e2e.md", "qc-report.md", "DIFF.md", "test-contract.md", "run-metrics.json",
    )
    parse = record_run.parse_verdict_heading
    assert parse("## Verdict: warnings", record_run.QC_ALLOWED_VALUES) == "warnings"
    assert parse("**Overall status:** partial", record_run.TRIAGE_ALLOWED_VALUES) == "partial"
    assert parse("nothing here", record_run.QC_ALLOWED_VALUES) is None


def test_fr26_record_ignores_an_unknown_parsed_verdict_and_a_trackless_value(cfab_dir: Path, tmp_path: Path) -> None:
    paths = _seed_recordable(cfab_dir)

    _record(cfab_dir, _reports_dir(tmp_path, {"test_status": "weird", "test_track": "2"}, ["not", "a", "dict"]))

    entry = _entry(paths)
    assert "test_status" not in entry and "test_track" not in entry
    assert _plan_executed(paths)


def test_fr28_mark_executed_rechecks_the_gate_under_the_feature_lock(
    cfab_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import cfab_cli.verbs.planning.executed as verb

    paths = _seed_store(cfab_dir, runs=[_run("r1", "p1", test_status="pass")])
    real = verb.Transaction

    class Racing(real):  # type: ignore[misc, valid-type]
        def __enter__(self):
            feature = json.loads(paths["feature"].read_text())
            feature["factory_runs"].append(_run("r2", "p1", test_status="failing", completed_at="2999-01-01T00:00:00Z"))
            paths["feature"].write_text(json.dumps(feature, indent=2))
            assert paths["feature"] in self._lock_files
            return super().__enter__()

    monkeypatch.setattr(verb, "Transaction", Racing)

    code, data = _mark_executed(cfab_dir)

    assert code == 1
    assert [r["run_id"] for r in data["error"]["details"]["blocking_runs"]] == ["r2"]
    assert _status(paths) == "complete"


def test_fr26_fr58_rerecord_keeps_a_sign_off_written_while_it_ran(
    cfab_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import cfab_cli.verbs.planning.record_run as verb

    paths = _seed_recordable(cfab_dir, runs=[_run("r1", "p1", test_status="failing")])
    real = verb.Transaction

    class Racing(real):  # type: ignore[misc, valid-type]
        def __enter__(self):
            feature = json.loads(paths["feature"].read_text())
            feature["factory_runs"][0]["sign_off"] = {"outcome": "approved"}
            feature["factory_runs"].append(_run("r9", "p1"))
            paths["feature"].write_text(json.dumps(feature, indent=2))
            return super().__enter__()

    monkeypatch.setattr(verb, "Transaction", Racing)

    code, _ = _record(cfab_dir, _reports_dir(tmp_path, {"test_status": "failing"}))

    assert code == 0
    assert _entry(paths)["sign_off"] == {"outcome": "approved"}
    assert [r["run_id"] for r in _feature(paths)["factory_runs"]] == ["r1", "r9"]
    assert _plan_executed(paths)
