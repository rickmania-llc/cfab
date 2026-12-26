"""Finding outcomes, escapes and record_outcomes."""

from __future__ import annotations

import copy
import json
import re
from pathlib import Path

import pytest

from tests.findings_fixtures import check, find, good_merged, item, merged, rec, triage_state, well_formed

RUN_ID = "r1"
ISO = re.compile(r"^\d{4}-\d{2}-\d{2}T")
COUNT_KEYS = ["fixed-by-triage", "fixed-in-testing", "accepted", "declined", "deferred", "filed", "dismissed",
              "undecided", "not_routed"]
FIX_AGENTS = [{"agent": f"fix self-check lens {letter}", "kind": "lens", "wave": 1, "reported": 1} for letter in "ABCD"]


@pytest.fixture
def run(bookkeeping_modules, fake_cfab) -> Path:
    bookkeeping_modules.state.write_run_state(
        RUN_ID, status="running", phase="testing", project_name="inventory", project_root="/work/inventory",
        worktree_path="/work/trees/inventory-r1", plan_path="/work/plan.md", base_branch="main",
        dev_branch="dev-batch-import", started_at="2026-01-05T09:00:00+00:00",
    )
    return fake_cfab / "factory" / "runs" / RUN_ID


def _file(tmp_path: Path, payload, name: str) -> Path:
    path = tmp_path / name
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def _cli(mods, capsys, argv: list[str]) -> tuple[int, dict]:
    rc = mods.main.main(argv)
    return rc, json.loads(capsys.readouterr().out.strip().splitlines()[-1])


def _consistent(mods, document: dict) -> dict:
    findings = mods.findings
    qc_items = [entry for entry in document["items"] if entry.get("stage") == "qc"]
    document["qc"]["qc_status"] = findings.derive_qc_status(qc_items, document["qc"]["checks"],
                                                            document["qc"]["traceability"])
    document["triage"]["triage_status"] = findings.derive_triage_status(document["items"])
    assert findings.validate(document) == []
    return document


def _seed(run: Path, document: dict) -> None:
    (run / "findings.json").write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")


def _findings(run: Path) -> dict:
    return json.loads((run / "findings.json").read_text(encoding="utf-8"))


def _metrics(run: Path) -> dict:
    return json.loads((run / "run-metrics.json").read_text(encoding="utf-8"))


def _clone(document: dict, source: str, new_id: str, key: str) -> None:
    entry = copy.deepcopy(find(document, source))
    entry.update(id=new_id, key=key)
    document["items"].append(entry)


def _record(mods, capsys, tmp_path: Path, calls=(), *, escapes=(), by: str = "cfab-review",
            name: str = "calls.json") -> dict:
    payload = {"by": by, "items": [dict(zip(("id", "value"), call)) for call in calls], "escapes": list(escapes)}
    rc, output = _cli(mods, capsys, ["record_outcomes", "--run-id", RUN_ID, "--input",
                                     str(_file(tmp_path, payload, name))])
    assert rc == 0
    return output


def _value(document: dict, item_id: str):
    outcome = find(document, item_id)["outcome"]
    return outcome["value"] if outcome else None


def _metric_value(metrics: dict, item_id: str):
    return next(entry["value"] for entry in metrics["finding_outcomes"]["items"] if entry["id"] == item_id)


def _testing_round(mods, capsys, tmp_path: Path, run: Path) -> None:
    _seed(run, well_formed())
    payload = {"agents": FIX_AGENTS, "merged": [good_merged("M-1", "real", "new", "high")], "checks": []}
    _cli(mods, capsys, ["write_findings", "--run-id", RUN_ID, "--stage", "testing", "--round", "1",
                        "--input", str(_file(tmp_path, payload, "testing.json"))])
    outcomes = {
        "items": [{"id": "F-9", "status": "fixed", "commits": ["f1"], "note": "guard added"}],
        "also_fixed": [{"id": "F-6", "commits": ["f1"], "note": "fixed with the same change"}],
        "cases": [{"case": "M-4", "qc_finding": None, "commits": ["f1"]},
                  {"case": "M-6", "qc_finding": "F-3", "commits": ["f2"]}],
        "unresolved_recommendations": [],
    }
    _, result = _cli(mods, capsys, ["testing_outcomes", "--run-id", RUN_ID, "--round", "1",
                                    "--input", str(_file(tmp_path, outcomes, "outcomes.json"))])
    assert result["ok"] is True, result


def _results_items(run: Path, items, cases=()) -> None:
    document = {"schema_version": 1, "run_id": RUN_ID, "cases": list(cases), "items": list(items)}
    (run / "e2e-results.json").write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")


def _t_item(item_id: str, kind: str, case: str) -> dict:
    return {"id": item_id, "kind": kind, "case": case, "title": f"{kind} on {case}", "description": "d",
            "recommendation": None, "outcome": None}


def _amendment(item_id: str, key: str) -> dict:
    entry = item(item_id, key, chk=check("real", "rd-required", "high", f"checker {key}"), rule="R8", route="triage",
                 marks=["rd-amendment"], if_unfixed=rec("unresolved", "fix", "checker", by=f"checker {key}"),
                 triage=triage_state("fixed"))
    entry["outcome"] = {"value": "fixed-by-triage", "at": "2026-10-23T10:00:00+00:00", "by": "factory", "note": None}
    return entry


class TestFactoryOutcomes:
    def test_R19_T1_fr35_triage_fixed_items_become_fixed_by_triage(self, bookkeeping_modules, run) -> None:
        _seed(run, well_formed())

        result = bookkeeping_modules.outcomes.write_factory_outcomes(RUN_ID)

        assert result["ok"] is True, result
        assert _value(_findings(run), "F-1") == "fixed-by-triage"
        assert _metrics(run)["finding_outcomes"]["counts"]["fixed-by-triage"] == 1

    def test_R19_T2_fr35_items_the_fixer_fixed_become_fixed_in_testing(self, bookkeeping_modules, capsys, tmp_path,
                                                                       run) -> None:
        _testing_round(bookkeeping_modules, capsys, tmp_path, run)

        bookkeeping_modules.outcomes.write_factory_outcomes(RUN_ID)

        document = _findings(run)
        assert (find(document, "F-9")["stage"], _value(document, "F-9")) == ("testing", "fixed-in-testing")
        assert (find(document, "F-6")["stage"], _value(document, "F-6")) == ("qc", "fixed-in-testing")
        assert find(document, "F-6")["route"] == "decision"

    def test_R19_T3_ac22_minor_and_audit_items_stay_null_and_count_not_routed(self, bookkeeping_modules, run) -> None:
        _seed(run, well_formed())

        bookkeeping_modules.outcomes.write_factory_outcomes(RUN_ID)

        document = _findings(run)
        assert (find(document, "F-2")["route"], _value(document, "F-2")) == ("minor", None)
        assert (find(document, "F-8")["route"], _value(document, "F-8")) == ("audit", None)
        assert _metrics(run)["finding_outcomes"]["counts"]["not_routed"] == 2

    def test_R19_T4_fr36_testing_escapes_come_from_cases_with_no_qc_finding(self, bookkeeping_modules, capsys,
                                                                            tmp_path, run) -> None:
        _testing_round(bookkeeping_modules, capsys, tmp_path, run)

        bookkeeping_modules.outcomes.write_factory_outcomes(RUN_ID)

        escapes = _metrics(run)["escapes"]
        assert [(entry["id"], entry["found_in"], entry["case"]) for entry in escapes] == [("E-1", "testing", "M-4")]
        assert escapes[0]["run_id"] == RUN_ID
        assert not any(entry["case"] == "M-6" for entry in escapes)


class TestRecordOutcomes:
    def test_R19_T5_fr35_rd_conflict_unresolved_and_contract_calls_map(self, bookkeeping_modules, capsys, tmp_path,
                                                                       run) -> None:
        document = well_formed()
        for source, keys in (("F-3", ("M-11", "M-12")), ("F-6", ("M-13", "M-14")), ("F-5", ("C-2", "C-3"))):
            for offset, key in enumerate(keys, start=1):
                _clone(document, source, f"F-{int(source[2:]) * 10 + offset}", key)
        _seed(run, _consistent(bookkeeping_modules, document))
        calls = [("F-3", "fix"), ("F-31", "accept"), ("F-32", "defer"),
                 ("F-6", "fix"), ("F-61", "accept"), ("F-62", "defer"),
                 ("F-5", "fix"), ("F-51", "accept"), ("F-52", "defer")]

        result = _record(bookkeeping_modules, capsys, tmp_path, calls)

        assert result["ok"] is True, result
        document = _findings(run)
        for ids in (("F-3", "F-31", "F-32"), ("F-6", "F-61", "F-62"), ("F-5", "F-51", "F-52")):
            assert [_value(document, item_id) for item_id in ids] == ["accepted", "declined", "deferred"]

    def test_R19_T6_fr35_scope_calls_map_remove_and_keep(self, bookkeeping_modules, capsys, tmp_path, run) -> None:
        document = well_formed()
        _clone(document, "F-4", "F-40", "S-2")
        _seed(run, _consistent(bookkeeping_modules, document))

        _record(bookkeeping_modules, capsys, tmp_path, [("F-4", "remove"), ("F-40", "keep")])

        document = _findings(run)
        assert [_value(document, "F-4"), _value(document, "F-40")] == ["accepted", "declined"]

    def test_R19_T7_fr35_backlog_calls_map_file_and_dismiss(self, bookkeeping_modules, capsys, tmp_path, run) -> None:
        document = well_formed()
        _clone(document, "B-1", "B-2", "M-20")
        _seed(run, _consistent(bookkeeping_modules, document))

        _record(bookkeeping_modules, capsys, tmp_path, [("B-1", "file"), ("B-2", "dismiss")])

        document = _findings(run)
        assert [_value(document, "B-1"), _value(document, "B-2")] == ["filed", "dismissed"]

    def test_R19_T8_fr35_expectation_dispute_calls_map_fix_amend_and_defer(self, bookkeeping_modules, capsys,
                                                                           tmp_path, run) -> None:
        _seed(run, well_formed())
        _results_items(run, [_t_item(f"T-{n}", "expectation-dispute", f"M-{n}") for n in (1, 2, 3)])

        _record(bookkeeping_modules, capsys, tmp_path, [("T-1", "fix"), ("T-2", "amend"), ("T-3", "defer")])

        metrics = _metrics(run)
        assert [_metric_value(metrics, f"T-{n}") for n in (1, 2, 3)] == ["accepted", "declined", "deferred"]

    def test_R19_T9_fr35_failing_case_calls_map_fix_waive_and_defer(self, bookkeeping_modules, capsys, tmp_path,
                                                                    run) -> None:
        _seed(run, well_formed())
        _results_items(run, [_t_item(f"T-{n}", "failing-case", f"M-{n}") for n in (4, 5, 6)])

        _record(bookkeeping_modules, capsys, tmp_path, [("T-4", "fix"), ("T-5", "waive"), ("T-6", "defer")])

        metrics = _metrics(run)
        assert [_metric_value(metrics, f"T-{n}") for n in (4, 5, 6)] == ["accepted", "declined", "deferred"]

    def test_R19_T10_fr35_rd_amendment_stays_fixed_by_triage_unless_reverted(self, bookkeeping_modules, capsys,
                                                                             tmp_path, run) -> None:
        document = well_formed()
        document["items"] += [_amendment("F-9", "M-30"), _amendment("F-10", "M-31")]
        _seed(run, _consistent(bookkeeping_modules, document))

        result = _record(bookkeeping_modules, capsys, tmp_path, [("F-10", "revert")])

        assert result["ok"] is True, result
        document = _findings(run)
        assert _value(document, "F-9") == "fixed-by-triage"
        assert _value(document, "F-10") == "declined"

    @pytest.mark.parametrize(("call", "value"), [("approve", "fixed-in-testing"), ("revert", "declined"),
                                                 ("fixed-in-testing", "fixed-in-testing")])
    def test_fr35_an_rd_amendment_the_fixer_fixed_can_be_approved_or_reverted(
        self, bookkeeping_modules, capsys, tmp_path, run, call, value
    ) -> None:
        _seed(run, well_formed())
        advice = rec("rd-conflict", "fix", "checker", by="checker M-1", confidence="high")
        r8 = merged("M-1", "real", "rd-required", "high", recommendation=advice)
        payload = {"agents": FIX_AGENTS, "merged": [r8], "checks": []}
        _cli(bookkeeping_modules, capsys, ["write_findings", "--run-id", RUN_ID, "--stage", "testing", "--round", "1",
                                           "--input", str(_file(tmp_path, payload, "testing.json"))])
        outcomes = {"items": [{"id": "F-9", "status": "fixed", "commits": ["f1"], "note": "departs from RD 4.2"}],
                    "also_fixed": [], "cases": [], "unresolved_recommendations": []}
        _cli(bookkeeping_modules, capsys, ["testing_outcomes", "--run-id", RUN_ID, "--round", "1",
                                           "--input", str(_file(tmp_path, outcomes, "outcomes.json"))])
        bookkeeping_modules.outcomes.write_factory_outcomes(RUN_ID)
        document = _findings(run)
        assert find(document, "F-9")["marks"] == ["rd-amendment"]
        assert [item["id"] for item in bookkeeping_modules.findings._amendments(document)] == ["F-9"]

        result = _record(bookkeeping_modules, capsys, tmp_path, [("F-9", call)])

        assert result["ok"] is True, result
        assert _value(_findings(run), "F-9") == value

    def test_R19_T11_ac22_a_routed_item_with_no_call_is_null_and_undecided(self, bookkeeping_modules, capsys,
                                                                          tmp_path, run) -> None:
        _seed(run, well_formed())

        _record(bookkeeping_modules, capsys, tmp_path,
                [("B-1", "file"), ("F-3", "fix"), ("F-4", "remove"), ("F-5", "accept"), ("F-7", "fix")])

        assert _value(_findings(run), "F-6") is None
        assert _metrics(run)["finding_outcomes"]["counts"]["undecided"] == 1

    def test_R19_T12_fr35_f_and_b_outcomes_land_in_findings_json_which_stays_valid(
        self, bookkeeping_modules, capsys, tmp_path, run
    ) -> None:
        _seed(run, well_formed())

        _record(bookkeeping_modules, capsys, tmp_path, [("F-6", "accept"), ("B-1", "file")])

        document = _findings(run)
        assert [_value(document, "F-6"), _value(document, "B-1")] == ["declined", "filed"]
        rc, output = _cli(bookkeeping_modules, capsys, ["validate_findings", "--path", str(run / "findings.json")])
        assert (rc, output["ok"]) == (0, True)

    def test_R19_T13_fr35_t_outcomes_go_to_run_metrics_only(self, bookkeeping_modules, capsys, tmp_path,
                                                            run) -> None:
        _seed(run, well_formed())
        _results_items(run, [_t_item("T-1", "expectation-dispute", "M-1")])
        before = (run / "e2e-results.json").read_bytes()

        _record(bookkeeping_modules, capsys, tmp_path, [("T-1", "fix")])

        assert (run / "e2e-results.json").read_bytes() == before
        assert any(entry["id"] == "T-1" for entry in _metrics(run)["finding_outcomes"]["items"])

    def test_fr36_sc14_a_testing_escape_carries_where_the_fix_landed_and_an_impact(self, bookkeeping_modules,
                                                                                  tmp_path) -> None:
        from tests.git_helpers import commit_file, make_repo

        repo = make_repo(tmp_path / "repo", files={"src/app.py": "a\nb\nc\n", "ui/e2e/m4.spec.ts": "1\n"})
        sha = commit_file(repo, "ui/e2e/m4.spec.ts", "2\n", "fix(e2e): M-4 touch the spec first")
        fix = commit_file(repo, "src/app.py", "a\nb\nC\n", "fix(e2e): M-4 guard the import")
        document = {"testing": {"rounds": [{"round": 1, "cases": [
            {"case": "M-4", "qc_finding": None, "commits": [sha, fix]},
            {"case": "M-7", "qc_finding": None, "commits": []}]}]}}
        cases = {"M-4": {"title": "Import", "priority": "P0", "observed": "500"}, "M-7": {"priority": "P2"}}

        escapes = bookkeeping_modules.outcomes._testing_escapes(document, cases, RUN_ID, str(repo), ["ui/e2e/"])

        assert [(entry["case"], entry["location"], entry["impact"]) for entry in escapes] == [
            ("M-4", {"path": "src/app.py", "line": 3}, "high"), ("M-7", None, "low")]

    def test_fr36_fix_location_survives_odd_diffs_and_never_passes_an_option_to_git(self, bookkeeping_modules,
                                                                                   tmp_path) -> None:
        from tests.git_helpers import git, make_repo

        repo = make_repo(tmp_path / "repo", files={"src/app.py": "a\n"})
        git(repo, "config", "diff.noprefix", "true")
        (repo / "legacy.txt").write_bytes(b"caf\xe9\n")
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "--no-verify", "-m", "fix(e2e): M-4 latin-1 fixture")
        sha = git(repo, "rev-parse", "HEAD")
        victim = tmp_path / "victim.txt"

        location = bookkeeping_modules.outcomes.fix_location(str(repo), [f"--output={victim}", "HEAD", sha], [])

        assert location == {"path": "legacy.txt", "line": 1}
        assert not victim.exists()

    def test_fr36_escape_location_comes_from_a_fix_in_a_later_round(self, bookkeeping_modules, tmp_path) -> None:
        from tests.git_helpers import commit_file, make_repo

        repo = make_repo(tmp_path / "repo", files={"src/app.py": "a\n"})
        fix = commit_file(repo, "src/app.py", "b\n", "fix(e2e): M-4 second try")
        document = {"testing": {"rounds": [
            {"round": 1, "cases": [{"case": "M-4", "qc_finding": None, "commits": []}]},
            {"round": 2, "cases": [{"case": "M-4", "qc_finding": None, "commits": [fix]}]}]}}

        escapes = bookkeeping_modules.outcomes._testing_escapes(document, {}, RUN_ID, str(repo), [])

        assert [(entry["case"], entry["location"]) for entry in escapes] == [("M-4", {"path": "src/app.py", "line": 1})]

    def test_R19_T14_fr36_review_escapes_are_appended_after_testing_escapes(self, bookkeeping_modules, capsys,
                                                                            tmp_path, run) -> None:
        _seed(run, well_formed())
        bookkeeping_modules.metrics.merge_run_metrics(RUN_ID, {"escapes": [
            {"id": "E-1", "found_in": "testing", "case": "M-4", "title": "t", "location": None, "description": "d",
             "impact": None, "run_id": RUN_ID}]})
        escape = {"title": "crash on empty name", "location": {"path": "src/a.ts", "line": 42}, "description": "d",
                  "impact": "high"}

        _record(bookkeeping_modules, capsys, tmp_path, escapes=[escape])

        escapes = _metrics(run)["escapes"]
        assert [entry["id"] for entry in escapes] == ["E-1", "E-2"]
        assert escapes[1]["found_in"] == "review"
        assert escapes[1]["location"] == {"path": "src/a.ts", "line": 42}
        assert escapes[1]["run_id"] == "r1"

    def test_R19_T15_fr35_outcome_items_carry_the_documented_fields(self, bookkeeping_modules, capsys, tmp_path,
                                                                    run) -> None:
        _seed(run, well_formed())

        _record(bookkeeping_modules, capsys, tmp_path, [("F-3", "accept")], by="cfab-review")

        entry = next(entry for entry in _metrics(run)["finding_outcomes"]["items"] if entry["id"] == "F-3")
        assert set(entry) == {"id", "stage", "route", "decision_type", "value", "at", "by"}
        assert {key: entry[key] for key in ("id", "stage", "route", "decision_type", "value", "by")} == {
            "id": "F-3", "stage": "qc", "route": "decision", "decision_type": "rd-conflict", "value": "declined",
            "by": "cfab-review"}
        assert ISO.match(entry["at"])

    def test_R19_T16_ac22_counts_always_carry_all_nine_keys(self, bookkeeping_modules, run) -> None:
        document = well_formed()
        document["items"] = [find(document, "F-1")]
        document["qc"]["checks"] = []
        document["qc"]["traceability"] = []
        _seed(run, _consistent(bookkeeping_modules, document))

        bookkeeping_modules.outcomes.write_factory_outcomes(RUN_ID)

        counts = _metrics(run)["finding_outcomes"]["counts"]
        assert list(counts) == COUNT_KEYS
        assert counts == {key: (1 if key == "fixed-by-triage" else 0) for key in COUNT_KEYS}

    def test_R19_T17_fr35_an_unknown_id_is_refused_and_nothing_is_written(self, bookkeeping_modules, capsys,
                                                                          tmp_path, run) -> None:
        _seed(run, well_formed())
        bookkeeping_modules.metrics.merge_run_metrics(RUN_ID, {"test_status": "pass"})
        findings_before = (run / "findings.json").read_bytes()
        metrics_before = (run / "run-metrics.json").read_bytes()

        result = _record(bookkeeping_modules, capsys, tmp_path, [("F-99", "fix")])

        assert result["ok"] is False
        assert "F-99" in json.dumps(result["errors"])
        assert (run / "findings.json").read_bytes() == findings_before
        assert (run / "run-metrics.json").read_bytes() == metrics_before

    def test_R19_T18_fr35_a_call_outside_the_items_action_set_is_refused(self, bookkeeping_modules, capsys,
                                                                         tmp_path, run) -> None:
        document = well_formed()
        _clone(document, "F-4", "F-10", "S-2")
        _seed(run, _consistent(bookkeeping_modules, document))
        before = (run / "findings.json").read_bytes()

        result = _record(bookkeeping_modules, capsys, tmp_path, [("F-10", "fix")])

        assert result["ok"] is False
        assert "F-10" in json.dumps(result["errors"])
        assert (run / "findings.json").read_bytes() == before

    def test_R19_T19_fr35_recording_outcomes_keeps_earlier_run_metrics_keys(self, bookkeeping_modules, capsys,
                                                                            tmp_path, run) -> None:
        _seed(run, well_formed())
        earlier = {"usage": {"status": "captured", "rows": [{"model": "m", "cost_usd": 1.0}]}, "test_status": "fixed",
                   "testing": {"rounds_used": 1}}
        bookkeeping_modules.metrics.merge_run_metrics(RUN_ID, earlier)

        _record(bookkeeping_modules, capsys, tmp_path, [("F-3", "fix")])

        metrics = _metrics(run)
        assert {key: metrics[key] for key in earlier} == earlier
        assert "finding_outcomes" in metrics

    def test_R19_T20_fr35_a_later_metrics_write_keeps_outcomes_and_escapes(self, bookkeeping_modules, capsys,
                                                                           tmp_path, run) -> None:
        _testing_round(bookkeeping_modules, capsys, tmp_path, run)
        bookkeeping_modules.outcomes.write_factory_outcomes(RUN_ID)
        _record(bookkeeping_modules, capsys, tmp_path, [("F-3", "fix")])
        before = _metrics(run)

        bookkeeping_modules.metrics.write_run_metrics(RUN_ID, status="completed", run_state={}, usage_record=None,
                                                      disputes=[])

        after = _metrics(run)
        assert after["finding_outcomes"] == before["finding_outcomes"]
        assert after["escapes"] == before["escapes"]
        assert after["status"] == "completed"

    def test_R19_T21_fr35_record_outcomes_refreshes_the_artifacts_map(self, bookkeeping_modules, capsys, tmp_path,
                                                                      run) -> None:
        _seed(run, well_formed())
        assert "run-metrics.json" not in bookkeeping_modules.state.read_run_state(RUN_ID)["artifacts"]

        _record(bookkeeping_modules, capsys, tmp_path, [("F-3", "fix")])

        artifacts = bookkeeping_modules.state.read_run_state(RUN_ID)["artifacts"]
        assert artifacts["run-metrics.json"] == {"path": "run-metrics.json", "kind": "run_metrics"}

    def test_R19_T22_fr35_recording_the_same_calls_twice_does_not_duplicate_items(self, bookkeeping_modules,
                                                                                 capsys, tmp_path, run) -> None:
        _seed(run, well_formed())

        _record(bookkeeping_modules, capsys, tmp_path, [("F-6", "accept")])
        _record(bookkeeping_modules, capsys, tmp_path, [("F-6", "accept")])

        items = _metrics(run)["finding_outcomes"]["items"]
        assert [entry["id"] for entry in items].count("F-6") == 1


def _direct(mods, tmp_path: Path, payload, name: str = "direct.json") -> dict:
    return mods.outcomes.record_outcomes(RUN_ID, _file(tmp_path, payload, name))


class TestRecordOutcomesEdges:
    @pytest.mark.parametrize("payload, field", [
        (["not", "an", "object"], "input"),
        ({"by": " ", "items": []}, "by"),
        ({"items": {}}, "items"),
        ({"escapes": "none"}, "escapes"),
        ({"items": [{"value": "fix"}]}, "items"),
        ({"items": [{"id": "F-3", "value": "fix"}, {"id": "F-3", "value": "defer"}]}, "id"),
        ({"escapes": [{"description": "no title"}]}, "escapes[0]"),
        ({"escapes": [{"title": "t", "impact": "severe"}]}, "escapes[0].impact"),
    ])
    def test_fr35_malformed_input_is_refused_and_nothing_is_written(self, bookkeeping_modules, tmp_path, run, payload,
                                                               field) -> None:
        _seed(run, well_formed())
        before = (run / "findings.json").read_bytes()

        result = _direct(bookkeeping_modules, tmp_path, payload)

        assert result["ok"] is False
        assert field in [error["field"] for error in result["errors"]]
        assert (run / "findings.json").read_bytes() == before
        assert not (run / "run-metrics.json").exists()

    def test_fr35_missing_or_unreadable_input_file_is_refused(self, bookkeeping_modules, tmp_path, run) -> None:
        outcomes = bookkeeping_modules.outcomes
        broken = tmp_path / "broken.json"
        broken.write_text("{broken", encoding="utf-8")

        assert "does not exist" in outcomes.record_outcomes(RUN_ID, tmp_path / "nope.json")["errors"][0]["message"]
        assert "cannot read" in outcomes.record_outcomes(RUN_ID, broken)["errors"][0]["message"]

    def test_fr35_unreadable_results_refuse_both_sides(self, bookkeeping_modules, tmp_path, run) -> None:
        _seed(run, well_formed())
        (run / "e2e-results.json").write_text("{broken", encoding="utf-8")

        assert _direct(bookkeeping_modules, tmp_path, {"items": []})["errors"][0]["field"] == "e2e-results.json"
        result = bookkeeping_modules.outcomes.write_factory_outcomes(RUN_ID)
        assert (result["ok"], result["errors"][0]["field"]) == (False, "e2e-results.json")

    def test_fr35_unknown_or_misfit_test_item_calls_are_refused(self, bookkeeping_modules, tmp_path, run) -> None:
        _seed(run, well_formed())
        _results_items(run, [_t_item("T-1", "failing-case", "M-2")])

        result = _direct(bookkeeping_modules, tmp_path, {"items": [{"id": "T-9", "value": "fix"},
                                                                   {"id": "T-1", "value": "amend"}]})

        assert result["ok"] is False
        assert [(error["id"], error["field"]) for error in result["errors"]] == [("T-9", "id"), ("T-1", "value")]
        assert not (run / "run-metrics.json").exists()

    def test_fr36_a_run_without_findings_json_records_test_items_and_escapes(self, bookkeeping_modules, tmp_path,
                                                                        run) -> None:
        outcomes = bookkeeping_modules.outcomes
        _results_items(run, [_t_item("T-1", "expectation-dispute", "M-1")])

        refused = _direct(bookkeeping_modules, tmp_path, {"items": [{"id": "F-1", "value": "fix"}]})
        result = _direct(bookkeeping_modules, tmp_path, {"items": [{"id": "T-1", "value": "defer"}],
                                                         "escapes": [{"title": "t"}]}, "ok.json")

        assert "no findings.json" in refused["errors"][0]["message"]
        assert result["ok"] is True, result
        assert result["counts"]["deferred"] == 1
        assert outcomes.write_factory_outcomes(RUN_ID)["ok"] is True
        assert _metric_value(_metrics(run), "T-1") == "deferred"
        assert [entry["found_in"] for entry in _metrics(run)["escapes"]] == ["review"]

    def test_fr35_calls_on_items_no_one_decides_are_refused(self, bookkeeping_modules, tmp_path, run) -> None:
        _seed(run, well_formed())

        result = _direct(bookkeeping_modules, tmp_path, {"items": [{"id": "F-2", "value": "fix"},
                                                                   {"id": "F-1", "value": "accept"},
                                                                   {"id": "F-3", "value": 3}]})

        assert result["ok"] is False
        assert [error["id"] for error in result["errors"]] == ["F-2", "F-1", "F-3"]
        assert "no decision" in result["errors"][0]["message"]

    def test_fr35_mapped_values_are_taken_as_given_and_approve_keeps_the_amendment(self, bookkeeping_modules, tmp_path,
                                                                             run) -> None:
        document = well_formed()
        document["items"].append(_amendment("F-9", "M-30"))
        _seed(run, _consistent(bookkeeping_modules, document))

        result = _direct(bookkeeping_modules, tmp_path, {"by": "reviewer", "items": [
            {"id": "F-3", "value": "declined", "note": "risk accepted"}, {"id": "F-9", "value": "approve"}]})

        assert result["ok"] is True, result
        document = _findings(run)
        assert find(document, "F-3")["outcome"]["note"] == "risk accepted"
        assert find(document, "F-3")["outcome"]["by"] == "reviewer"
        assert (_value(document, "F-3"), _value(document, "F-9")) == ("declined", "fixed-by-triage")

    def test_fr36_review_escapes_are_normalised_and_never_added_twice(self, bookkeeping_modules, tmp_path, run) -> None:
        _seed(run, well_formed())
        escape = {"title": "crash", "case": "M-004", "location": "src/a.ts:3", "description": "d"}

        first = _direct(bookkeeping_modules, tmp_path, {"escapes": [escape]})
        second = _direct(bookkeeping_modules, tmp_path, {"escapes": [escape]}, "again.json")

        assert (first["escapes"], second["escapes"]) == (["E-1"], [])
        recorded = _metrics(run)["escapes"]
        assert len(recorded) == 1
        assert (recorded[0]["case"], recorded[0]["location"], recorded[0]["impact"]) == ("M-4", None, None)

    def test_fr35_an_invalid_findings_file_refuses_both_sides(self, bookkeeping_modules, tmp_path, run) -> None:
        document = well_formed()
        document["qc"]["qc_status"] = "clean"
        _seed(run, document)

        assert bookkeeping_modules.outcomes.write_factory_outcomes(RUN_ID)["ok"] is False
        assert _direct(bookkeeping_modules, tmp_path, {"items": [{"id": "F-3", "value": "fix"}]})["ok"] is False
        assert not (run / "run-metrics.json").exists()

    def test_fr35_earlier_test_outcomes_and_review_escapes_survive_later_writes(self, bookkeeping_modules, tmp_path,
                                                                          run) -> None:
        _seed(run, well_formed())
        _results_items(run, [_t_item("T-1", "expectation-dispute", "M-1")],
                       cases=[{"id": "M-1", "title": "save", "observed": "500"}])
        _direct(bookkeeping_modules, tmp_path, {"items": [{"id": "T-1", "value": "fix"}],
                                                "escapes": [{"title": "late bug"}]})

        _direct(bookkeeping_modules, tmp_path, {"items": [{"id": "F-3", "value": "fix"}]}, "second.json")
        bookkeeping_modules.outcomes.write_factory_outcomes(RUN_ID)

        metrics = _metrics(run)
        assert _metric_value(metrics, "T-1") == "accepted"
        assert [entry["title"] for entry in metrics["escapes"]] == ["late bug"]

    def test_fr35_a_run_dir_without_run_state_still_records(self, bookkeeping_modules, fake_cfab, tmp_path) -> None:
        run_dir = fake_cfab / "factory" / "runs" / RUN_ID
        run_dir.mkdir(parents=True)
        _seed(run_dir, well_formed())

        result = _direct(bookkeeping_modules, tmp_path, {"items": [{"id": "F-3", "value": "fix"}]})

        assert result["ok"] is True, result
        assert not (run_dir / "run-state.json").exists()

    def test_fr35_cli_reports_an_unexpected_error_as_not_ok(self, bookkeeping_modules, capsys, tmp_path, run,
                                                       monkeypatch) -> None:
        def boom(*_args, **_kwargs):
            raise RuntimeError("disk gone")

        monkeypatch.setattr(bookkeeping_modules.outcomes, "record_outcomes", boom)

        rc, output = _cli(bookkeeping_modules, capsys, ["record_outcomes", "--run-id", RUN_ID, "--input",
                                                        str(_file(tmp_path, {}, "x.json"))])

        assert (rc, output["ok"], output["command"]) == (0, False, "record_outcomes")
        assert output["errors"][0]["message"] == "disk gone"


class TestRunMetricsMerge:
    def test_fr37_merge_creates_the_file_with_its_header(self, bookkeeping_modules, run) -> None:
        bookkeeping_modules.metrics.merge_run_metrics(RUN_ID, {"escapes": []})

        assert _metrics(run) == {"schema_version": 1, "run_id": RUN_ID, "escapes": []}

    def test_fr37_terminal_writer_keeps_its_key_order_and_appends_other_keys(self, bookkeeping_modules, run) -> None:
        metrics = bookkeeping_modules.metrics
        metrics.merge_run_metrics(RUN_ID, {"escapes": [], "status": "stale"})

        metrics.write_run_metrics(RUN_ID, status="completed", run_state={}, usage_record=None, disputes=[])

        data = _metrics(run)
        assert data["status"] == "completed"
        assert list(data)[-1] == "escapes"
        assert list(data)[0] == "schema_version"

    def test_fr37_a_lock_timeout_raises_on_merge_and_is_logged_on_the_terminal_write(self, bookkeeping_modules, run,
                                                                                monkeypatch) -> None:
        import contextlib

        metrics = bookkeeping_modules.metrics
        monkeypatch.setattr(metrics, "acquire_advisory_lock", lambda target: contextlib.nullcontext(False))

        with pytest.raises(TimeoutError):
            metrics.merge_run_metrics(RUN_ID, {"escapes": []})
        assert metrics.write_run_metrics(RUN_ID, status="completed", run_state={}, usage_record=None,
                                         disputes=[]) is None
