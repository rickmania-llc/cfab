"""The findings.json testing stage: fix self-check writes, testing outcomes and the round's render."""

from __future__ import annotations

import copy
import json
import re
from pathlib import Path

import pytest

from tests.findings_fixtures import find, good_merged, qc_input, rec, well_formed
from tests.git_helpers import git, make_repo

RUN_ID = "run-0001"
ISO = re.compile(r"^\d{4}-\d{2}-\d{2}T")
FIX_AGENTS = [{"agent": f"fix self-check lens {letter}", "kind": "lens", "wave": 1, "reported": 1} for letter in "ABCD"]
CHECK_FAILURE = {"check": "unit_tests", "status": "fail", "command": "pytest", "new_failures": ["tests/test_a.py::test_x"],
                 "base_rerun": "differs", "pre_existing": []}


@pytest.fixture
def run(bookkeeping_modules, fake_cfab) -> Path:
    bookkeeping_modules.state.write_run_state(
        RUN_ID, status="running", phase="testing", project_name="inventory", project_root="/work/inventory",
        worktree_path="/work/trees/inventory-run-0001", plan_path="/work/plan.md", base_branch="main",
        dev_branch="dev-batch-import", started_at="2026-01-05T09:00:00+00:00",
    )
    return fake_cfab / "factory" / "runs" / RUN_ID


def _file(tmp_path: Path, payload: dict, name: str) -> Path:
    path = tmp_path / name
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def _cli(mods, capsys, argv: list[str]) -> tuple[int, dict]:
    rc = mods.main.main(argv)
    return rc, json.loads(capsys.readouterr().out.strip().splitlines()[-1])


def _doc(run: Path) -> dict:
    return json.loads((run / "findings.json").read_text(encoding="utf-8"))


def _seed(run: Path, document: dict) -> None:
    (run / "findings.json").write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")


def _well_formed_without_audit() -> dict:
    document = well_formed()
    document["items"] = [entry for entry in document["items"] if entry["id"] != "F-8"]
    return document


def _testing_input(*, merged=(), checks=(), agents=None) -> dict:
    return {"agents": FIX_AGENTS if agents is None else agents, "merged": list(merged), "checks": list(checks)}


def _write_testing(mods, capsys, tmp_path, round_number: int | None, payload: dict, name: str = "testing.json"):
    argv = ["write_findings", "--run-id", RUN_ID, "--stage", "testing", "--input", str(_file(tmp_path, payload, name))]
    if round_number is not None:
        argv += ["--round", str(round_number)]
    return _cli(mods, capsys, argv)[1]


def _outcomes(mods, capsys, tmp_path, round_number: int, *, items=(), also_fixed=(), cases=(), recommendations=()):
    payload = {"items": list(items), "also_fixed": list(also_fixed), "cases": list(cases),
               "unresolved_recommendations": list(recommendations)}
    return _cli(mods, capsys, ["testing_outcomes", "--run-id", RUN_ID, "--round", str(round_number),
                               "--input", str(_file(tmp_path, payload, f"outcomes-{round_number}.json"))])[1]


def _status(item_id: str, status: str, note: str = "", commits=()) -> dict:
    return {"id": item_id, "status": status, "commits": list(commits), "note": note}


def _by_key(document: dict, key: str, *, stage: str = "testing", round_number: int | None = None) -> dict:
    return next(entry for entry in document["items"] if entry["key"] == key and entry["stage"] == stage
                and (round_number is None or entry.get("round") == round_number))


def _qc_and_triage_clean(mods, capsys, tmp_path) -> None:
    qc = qc_input(merged_items=[good_merged("M-1", "real", "new", "high")])
    _cli(mods, capsys, ["write_findings", "--run-id", RUN_ID, "--stage", "qc", "--input", str(_file(tmp_path, qc, "qc.json"))])
    _cli(mods, capsys, ["triage_outcomes", "--run-id", RUN_ID, "--input",
                        str(_file(tmp_path, {"items": [_status("F-1", "fixed", commits=["abc1234"])]}, "tri.json"))])


def _unresolved_rec(by: str) -> dict:
    return rec("unresolved", "defer", "unresolved-checker", by=by)


class TestTestingWrite:
    def test_R11_T1_fr16_assigns_ids_above_the_high_water_mark_and_stamps_the_stage(
        self, bookkeeping_modules, capsys, tmp_path, run
    ) -> None:
        _seed(run, _well_formed_without_audit())

        result = _write_testing(bookkeeping_modules, capsys, tmp_path, 1, _testing_input(merged=[
            good_merged("M-1", "real", "new", "high"), good_merged("M-2", "real", "new", "high"),
        ]))

        assert result["ok"] is True, result
        document = _doc(run)
        new = [entry for entry in document["items"] if entry["stage"] == "testing"]
        assert [entry["id"] for entry in new] == ["F-8", "F-9"]
        assert all(entry["round"] == 1 for entry in new)
        assert ISO.match(document["stages"]["testing"])

    def test_R11_T2_fr16_testing_items_are_routed_like_triage(self, bookkeeping_modules, capsys, tmp_path, run) -> None:
        _seed(run, _well_formed_without_audit())

        _write_testing(bookkeeping_modules, capsys, tmp_path, 1, _testing_input(merged=[
            good_merged("M-1", "real", "new", "high"),
            good_merged("M-2", "real", "pre-existing", "high"),
            good_merged("M-3", "rejected", "new", "medium"),
        ]))

        document = _doc(run)
        routes = [(_by_key(document, key)["rule"], _by_key(document, key)["route"]) for key in ("M-1", "M-2", "M-3")]
        assert routes == [("R2", "triage"), ("R4", "backlog"), ("R1", "audit")]

    def test_R11_T3_fr16_finding_every_lens_guessed_low_is_unchecked_low(
        self, bookkeeping_modules, capsys, tmp_path, run
    ) -> None:
        _seed(run, _well_formed_without_audit())
        low = {"key": "M-1", "title": "Low finding", "location": {"path": "src/a.py", "line": 3}, "description": "d",
               "found_by": ["fix self-check lens A"], "lens_impact_guess": "low", "check": None}

        result = _write_testing(bookkeeping_modules, capsys, tmp_path, 1, _testing_input(merged=[low]))

        assert result["ok"] is True, result
        item = _by_key(_doc(run), "M-1")
        assert (item["rule"], item["route"]) == ("unchecked-low", "minor")

    def test_R11_T4_fr16_rewriting_round_1_replaces_only_round_1_testing_items(
        self, bookkeeping_modules, capsys, tmp_path, run
    ) -> None:
        _seed(run, _well_formed_without_audit())
        mods = bookkeeping_modules
        _write_testing(mods, capsys, tmp_path, 1, _testing_input(merged=[
            good_merged("M-1", "real", "new", "high"), good_merged("M-2", "real", "new", "medium"),
        ]), "r1.json")
        _write_testing(mods, capsys, tmp_path, 2, _testing_input(merged=[good_merged("M-1", "real", "new", "high")]), "r2.json")
        before = {entry["id"]: json.dumps(entry) for entry in _doc(run)["items"] if entry.get("round") != 1}

        result = _write_testing(mods, capsys, tmp_path, 1, _testing_input(merged=[good_merged("M-7", "real", "new", "high")]),
                                "r1b.json")

        assert result["ok"] is True, result
        document = _doc(run)
        round_one = [entry for entry in document["items"] if entry.get("round") == 1]
        assert [entry["key"] for entry in round_one] == ["M-7"]
        after = {entry["id"]: json.dumps(entry) for entry in document["items"] if entry.get("round") != 1}
        assert after == before

    def test_R11_T5_fr16_testing_items_routed_to_triage_leave_triage_status_alone(
        self, bookkeeping_modules, capsys, tmp_path, run
    ) -> None:
        mods = bookkeeping_modules
        _qc_and_triage_clean(mods, capsys, tmp_path)
        assert _doc(run)["triage"]["triage_status"] == "clean"

        result = _write_testing(mods, capsys, tmp_path, 1, _testing_input(merged=[good_merged("M-1", "real", "new", "high")]))

        assert result["ok"] is True, result
        assert _doc(run)["triage"]["triage_status"] == "clean"
        rc, validated = _cli(mods, capsys, ["validate_findings", "--path", str(run / "findings.json")])
        assert rc == 0 and validated["ok"] is True

    def test_R11_T8_fr16_testing_write_without_a_round_writes_nothing(
        self, bookkeeping_modules, capsys, tmp_path, run
    ) -> None:
        _seed(run, _well_formed_without_audit())
        before = (run / "findings.json").read_bytes()

        result = _write_testing(bookkeeping_modules, capsys, tmp_path, None,
                                _testing_input(merged=[good_merged("M-1", "real", "new", "high")]))

        assert result["ok"] is False
        assert (run / "findings.json").read_bytes() == before

    def test_R11_T20_fr16_round_self_check_is_recorded_on_the_top_level_testing_object(
        self, bookkeeping_modules, capsys, tmp_path, run
    ) -> None:
        _seed(run, _well_formed_without_audit())

        _write_testing(bookkeeping_modules, capsys, tmp_path, 1, _testing_input(merged=[
            good_merged("M-1", "real", "new", "high", found_by=("fix self-check lens A",)),
        ]))

        self_checks = _doc(run)["testing"]["self_checks"]
        assert len(self_checks) == 1
        assert self_checks[0]["round"] == 1 and self_checks[0]["ran"] is True
        assert [agent["agent"] for agent in self_checks[0]["agents"]] == [agent["agent"] for agent in FIX_AGENTS]

    def test_fr16_round_flag_on_another_stage_writes_nothing(self, bookkeeping_modules, capsys, tmp_path, run) -> None:
        _seed(run, _well_formed_without_audit())
        before = (run / "findings.json").read_bytes()

        _, result = _cli(bookkeeping_modules, capsys, [
            "write_findings", "--run-id", RUN_ID, "--stage", "triage", "--round", "1",
            "--input", str(_file(tmp_path, _testing_input(), "t.json")),
        ])

        assert result["ok"] is False
        assert (run / "findings.json").read_bytes() == before

    def test_fr16_round_outside_one_to_three_writes_nothing(self, bookkeeping_modules, capsys, tmp_path, run) -> None:
        _seed(run, _well_formed_without_audit())

        result = _write_testing(bookkeeping_modules, capsys, tmp_path, 4, _testing_input())

        assert result["ok"] is False
        assert [error["field"] for error in result["errors"]] == ["round"]

    def test_fr16_testing_write_needs_an_existing_findings_file(self, bookkeeping_modules, capsys, tmp_path, run) -> None:
        result = _write_testing(bookkeeping_modules, capsys, tmp_path, 1, _testing_input())

        assert result["ok"] is False

    def test_fr16_unreadable_testing_input_writes_nothing(self, bookkeeping_modules, capsys, tmp_path, run) -> None:
        _seed(run, _well_formed_without_audit())
        before = (run / "findings.json").read_bytes()
        bad = tmp_path / "bad.json"
        bad.write_text("not json", encoding="utf-8")

        _, result = _cli(bookkeeping_modules, capsys, ["write_findings", "--run-id", RUN_ID, "--stage", "testing",
                                                        "--round", "1", "--input", str(bad)])

        assert result["ok"] is False
        assert (run / "findings.json").read_bytes() == before

    def test_fr16_check_failures_become_testing_items_of_the_round(self, bookkeeping_modules, capsys, tmp_path, run) -> None:
        _seed(run, _well_formed_without_audit())

        _write_testing(bookkeeping_modules, capsys, tmp_path, 2, _testing_input(checks=[CHECK_FAILURE]))

        item = _by_key(_doc(run), "K-1")
        assert (item["round"], item["kind"], item["rule"], item["route"]) == (2, "check_failure", "check-new", "triage")


class TestTestingValidation:
    def test_R11_T6_fr16_round_on_a_non_testing_item_is_invalid(self, bookkeeping_modules, capsys, run) -> None:
        document = well_formed()
        find(document, "F-1")["round"] = 1
        _seed(run, document)

        rc, result = _cli(bookkeeping_modules, capsys, ["validate_findings", "--path", str(run / "findings.json")])

        assert rc == 1
        assert {"F-1"} == {error["id"] for error in result["errors"] if error["field"] == "round"}

    @pytest.mark.parametrize("value, valid", [(0, False), (4, False), ("missing", False), (3, True), (True, False)])
    def test_R11_T7_fr16_testing_item_round_must_be_one_to_three(
        self, bookkeeping_modules, capsys, tmp_path, run, value, valid
    ) -> None:
        _seed(run, _well_formed_without_audit())
        _write_testing(bookkeeping_modules, capsys, tmp_path, 1, _testing_input(merged=[good_merged("M-1", "real", "new", "high")]))
        document = _doc(run)
        item = _by_key(document, "M-1")
        if value == "missing":
            del item["round"]
        else:
            item["round"] = value

        errors = bookkeeping_modules.findings.validate(document)

        assert (not errors) is valid
        if not valid:
            assert "round" in [error["field"] for error in errors]

    def test_R11_T17_fr16_routed_from_testing_on_a_non_testing_item_is_invalid(self, bookkeeping_modules) -> None:
        document = well_formed()
        find(document, "F-6")["routed_from"] = "testing"

        errors = bookkeeping_modules.findings.validate(document)

        assert "routed_from" in [error["field"] for error in errors]

    def test_R11_T18_fr35_fixed_in_testing_is_an_accepted_outcome(self, bookkeeping_modules) -> None:
        good, bad = well_formed(), well_formed()
        outcome = {"at": "2026-10-19T10:00:00+00:00", "by": "cfab-review", "note": ""}
        find(good, "F-1")["outcome"] = {"value": "fixed-in-testing", **outcome}
        find(bad, "F-1")["outcome"] = {"value": "fixed-in-review", **outcome}

        assert bookkeeping_modules.findings.validate(good) == []
        assert [error["field"] for error in bookkeeping_modules.findings.validate(bad)] == ["outcome.value"]

    def test_R11_T19_fr35_source_vocabulary_stays_factory_only(self, bookkeeping_modules) -> None:
        document = well_formed()
        find(document, "F-3")["recommendation"]["source"] = "review-generated"

        errors = bookkeeping_modules.findings.validate(document)

        assert "recommendation.source" in [error["field"] for error in errors]

    def test_R11_T22_fr16_existing_recommendation_validator_keeps_its_behaviour(self, bookkeeping_modules) -> None:
        findings = bookkeeping_modules.findings
        errors = findings._Errors()

        findings.validate_recommendation(errors, "F-3", "recommendation", rec("rd-conflict", "fix", "scope-checker"),
                                         "rd-conflict", "finding")

        assert errors.entries == [{
            "id": "F-3", "field": "recommendation.by_role",
            "message": "only checker recommends on a rd-conflict item, not 'scope-checker'",
        }]

    def test_fr16_routed_from_triage_on_a_testing_item_is_invalid(self, bookkeeping_modules, capsys, tmp_path, run) -> None:
        _seed(run, _well_formed_without_audit())
        _write_testing(bookkeeping_modules, capsys, tmp_path, 1, _testing_input(merged=[good_merged("M-1", "real", "new", "high")]))
        document = _doc(run)
        item = _by_key(document, "M-1")
        item.update(route="decision", decision_type="unresolved", routed_from="triage",
                    recommendation=item["if_unfixed"])

        assert "routed_from" in [error["field"] for error in bookkeeping_modules.findings.validate(document)]

    @pytest.mark.parametrize("testing", ["fixed", {"status": "done", "commits": [], "note": "", "round": 1},
                                         {"status": "fixed", "commits": "abc", "note": "", "round": 1},
                                         {"status": "fixed", "commits": [], "note": "", "round": 9}])
    def test_fr16_a_malformed_testing_field_is_invalid(self, bookkeeping_modules, testing) -> None:
        document = well_formed()
        find(document, "F-1")["testing"] = testing

        assert "testing" in [error["field"] for error in bookkeeping_modules.findings.validate(document)]

    @pytest.mark.parametrize("top", ["x", {"self_checks": "x", "rounds": []},
                                     {"self_checks": [{"round": 1, "ran": "yes", "reason": None, "agents": []}], "rounds": []},
                                     {"self_checks": [], "rounds": [{"round": 5, "cases": []}]},
                                     {"self_checks": [], "rounds": [{"round": 1, "cases": [{"case": "", "qc_finding": None,
                                                                                            "commits": []}]}]}])
    def test_fr16_a_malformed_top_level_testing_record_is_invalid(self, bookkeeping_modules, top) -> None:
        document = well_formed()
        document["testing"] = top

        assert "testing" in [error["field"] for error in bookkeeping_modules.findings.validate(document)]

    def test_fr16_shared_recommendation_rule_accepts_one_of_several_roles(self, bookkeeping_modules) -> None:
        findings = bookkeeping_modules.findings
        good = rec("unresolved", "fix", "dispute-checker")
        bad = rec("unresolved", "fix", "tester")

        assert findings.recommendation_problems(good, ("fix", "accept", "defer"), ("dispute-checker", "x"), "dispute") == []
        problems = findings.recommendation_problems(bad, ("fix", "accept", "defer"), ("dispute-checker", "x"), "dispute")
        assert problems == [{"id": None, "field": "recommendation.by_role",
                             "message": "only dispute-checker or x recommends on a dispute item, not 'tester'"}]


class TestTestingOutcomes:
    def _round_one(self, mods, capsys, tmp_path, run, merged=None, checks=()) -> dict:
        _seed(run, _well_formed_without_audit())
        merged = merged if merged is not None else [good_merged("M-1", "real", "new", "high"),
                                                    good_merged("M-2", "real", "new", "high")]
        result = _write_testing(mods, capsys, tmp_path, 1, _testing_input(merged=merged, checks=checks), "r1.json")
        assert result["ok"] is True, result
        return _doc(run)

    def test_R11_T9_fr16_fixed_testing_item_keeps_its_route_and_records_its_outcome(
        self, bookkeeping_modules, capsys, tmp_path, run
    ) -> None:
        self._round_one(bookkeeping_modules, capsys, tmp_path, run)

        result = _outcomes(bookkeeping_modules, capsys, tmp_path, 1, items=[
            _status("F-8", "fixed", "null check added", ["abc123"]), _status("F-9", "fixed"),
        ])

        assert result["ok"] is True, result
        item = find(_doc(run), "F-8")
        assert item["route"] == "triage"
        assert item["testing"] == {"status": "fixed", "commits": ["abc123"], "note": "null check added", "round": 1}

    def test_R11_T10_fr16_open_testing_finding_becomes_unresolved_routed_from_testing(
        self, bookkeeping_modules, capsys, tmp_path, run
    ) -> None:
        self._round_one(bookkeeping_modules, capsys, tmp_path, run)

        result = _outcomes(bookkeeping_modules, capsys, tmp_path, 1, items=[
            _status("F-8", "fixed"), _status("F-9", "attempted_unsuccessful", "still fails"),
        ])

        assert result["ok"] is True, result
        item = find(_doc(run), "F-9")
        assert (item["route"], item["decision_type"], item["routed_from"]) == ("decision", "unresolved", "testing")
        assert item["recommendation"] == item["if_unfixed"]
        assert result["unresolved"] == ["F-9"]

    def test_R11_T11_fr16_open_check_failure_without_an_unresolved_checker_is_refused(
        self, bookkeeping_modules, capsys, tmp_path, run
    ) -> None:
        document = self._round_one(bookkeeping_modules, capsys, tmp_path, run, merged=[], checks=[CHECK_FAILURE])
        failure = _by_key(document, "K-1")
        before = (run / "findings.json").read_bytes()

        result = _outcomes(bookkeeping_modules, capsys, tmp_path, 1, items=[_status(failure["id"], "attempted_unsuccessful")])

        assert result["ok"] is False
        assert (failure["id"], "recommendation") in [(error["id"], error["field"]) for error in result["errors"]]
        assert (run / "findings.json").read_bytes() == before

    def test_R11_T12_fr16_open_check_failure_with_an_unresolved_checker_becomes_unresolved(
        self, bookkeeping_modules, capsys, tmp_path, run
    ) -> None:
        document = self._round_one(bookkeeping_modules, capsys, tmp_path, run, merged=[], checks=[CHECK_FAILURE])
        failure_id = _by_key(document, "K-1")["id"]
        recommendation = _unresolved_rec(f"fix unresolved checker {failure_id}")

        result = _outcomes(bookkeeping_modules, capsys, tmp_path, 1, items=[_status(failure_id, "attempted_unsuccessful")],
                           recommendations=[{"id": failure_id, "recommendation": recommendation}])

        assert result["ok"] is True, result
        item = find(_doc(run), failure_id)
        assert (item["decision_type"], item["routed_from"]) == ("unresolved", "testing")
        assert item["recommendation"] == recommendation

    def test_R11_T13_fr16_also_fixed_sets_testing_on_an_earlier_item_without_rerouting_it(
        self, bookkeeping_modules, capsys, tmp_path, run
    ) -> None:
        mods = bookkeeping_modules
        qc = qc_input(merged_items=[good_merged("M-1", "real", "new", "high"), good_merged("M-2", "rejected", "new", "low")])
        _cli(mods, capsys, ["write_findings", "--run-id", RUN_ID, "--stage", "qc", "--input", str(_file(tmp_path, qc, "qc.json"))])
        triage = {"agents": [], "merged": [good_merged("M-1", "real", "new", "high")], "checks": []}
        _cli(mods, capsys, ["write_findings", "--run-id", RUN_ID, "--stage", "triage",
                            "--input", str(_file(tmp_path, triage, "tri-in.json"))])
        _cli(mods, capsys, ["triage_outcomes", "--run-id", RUN_ID, "--input", str(_file(tmp_path, {"items": [
            _status("F-1", "fixed"), _status("F-3", "attempted_unsuccessful")]}, "tri.json"))])
        earlier = find(_doc(run), "F-3")
        assert (earlier["stage"], earlier["decision_type"], earlier["routed_from"]) == ("triage", "unresolved", "triage")

        result = _outcomes(mods, capsys, tmp_path, 1, also_fixed=[{"id": "F-3", "commits": ["def456"], "note": "fixed with M-4"}])

        assert result["ok"] is True, result
        item = find(_doc(run), "F-3")
        assert item["testing"] == {"status": "fixed", "commits": ["def456"], "note": "fixed with M-4", "round": 1}
        assert {key: item[key] for key in ("route", "decision_type", "recommendation")} == {
            key: earlier[key] for key in ("route", "decision_type", "recommendation")
        }

    def test_R11_T14_fr15_cases_record_their_qc_finding_on_the_round(self, bookkeeping_modules, capsys, tmp_path, run) -> None:
        self._round_one(bookkeeping_modules, capsys, tmp_path, run)
        cases = [{"case": "M-4", "qc_finding": "F-3", "commits": ["abc"]}, {"case": "M-6", "qc_finding": None, "commits": ["def"]}]

        result = _outcomes(bookkeeping_modules, capsys, tmp_path, 1,
                           items=[_status("F-8", "fixed"), _status("F-9", "fixed")], cases=cases)

        assert result["ok"] is True, result
        rounds = _doc(run)["testing"]["rounds"]
        assert [entry for entry in rounds if entry["round"] == 1] == [{"round": 1, "cases": cases}]

    def test_R11_T15_fr16_round_2_outcome_leaves_round_1_items_alone(self, bookkeeping_modules, capsys, tmp_path, run) -> None:
        mods = bookkeeping_modules
        self._round_one(mods, capsys, tmp_path, run)
        _outcomes(mods, capsys, tmp_path, 1, items=[_status("F-8", "fixed", commits=["a1"]), _status("F-9", "fixed")])
        _write_testing(mods, capsys, tmp_path, 2, _testing_input(merged=[good_merged("M-5", "real", "new", "high")]), "r2.json")
        before = copy.deepcopy(find(_doc(run), "F-8"))

        result = _outcomes(mods, capsys, tmp_path, 2, items=[_status("F-10", "fixed")])

        assert result["ok"] is True, result
        after = find(_doc(run), "F-8")
        assert (after["testing"], after["route"]) == (before["testing"], before["route"])
        assert find(_doc(run), "F-10")["testing"]["round"] == 2

    def test_R11_T16_fr16_unknown_id_in_testing_outcomes_writes_nothing(self, bookkeeping_modules, capsys, tmp_path, run) -> None:
        self._round_one(bookkeeping_modules, capsys, tmp_path, run)
        before = (run / "findings.json").read_bytes()

        result = _outcomes(bookkeeping_modules, capsys, tmp_path, 1, items=[_status("F-99", "fixed")])

        assert result["ok"] is False
        assert "F-99" in [error["id"] for error in result["errors"]]
        assert (run / "findings.json").read_bytes() == before

    def test_fr16_unreported_testing_item_needs_a_decision(self, bookkeeping_modules, capsys, tmp_path, run) -> None:
        self._round_one(bookkeeping_modules, capsys, tmp_path, run)

        result = _outcomes(bookkeeping_modules, capsys, tmp_path, 1, items=[_status("F-8", "fixed")])

        assert result["ok"] is True, result
        item = find(_doc(run), "F-9")
        assert item["testing"]["status"] == "needs_decision" and item["routed_from"] == "testing"

    @pytest.mark.parametrize("entry, field", [
        ({"id": "F-1", "status": "fixed", "commits": [], "note": ""}, "id"),
        ({"id": "F-8", "status": "done", "commits": [], "note": ""}, "status"),
        ({"id": "F-8", "status": "fixed", "commits": "abc", "note": ""}, "commits"),
        ({"id": "F-8", "status": "fixed", "commits": [], "note": 3}, "note"),
        ("F-8", "items[0]"),
    ])
    def test_fr16_malformed_outcome_entries_are_refused(self, bookkeeping_modules, capsys, tmp_path, run, entry, field) -> None:
        self._round_one(bookkeeping_modules, capsys, tmp_path, run)

        result = _outcomes(bookkeeping_modules, capsys, tmp_path, 1, items=[entry])

        assert result["ok"] is False
        assert field in [error["field"] for error in result["errors"]]

    def test_fr16_item_reported_twice_or_from_another_round_is_refused(self, bookkeeping_modules, capsys, tmp_path, run) -> None:
        self._round_one(bookkeeping_modules, capsys, tmp_path, run)

        twice = _outcomes(bookkeeping_modules, capsys, tmp_path, 1, items=[_status("F-8", "fixed"), _status("F-8", "fixed")])
        other_round = _outcomes(bookkeeping_modules, capsys, tmp_path, 2, items=[_status("F-8", "fixed")])

        assert twice["ok"] is False and other_round["ok"] is False

    @pytest.mark.parametrize("also_fixed", [
        [{"id": "F-8", "commits": [], "note": ""}],
        [{"id": "F-77", "commits": [], "note": ""}],
        [{"id": "F-1", "commits": "x", "note": ""}],
        [{"id": "F-1", "commits": [], "note": 4}],
        ["F-1"],
    ])
    def test_fr16_malformed_also_fixed_entries_are_refused(self, bookkeeping_modules, capsys, tmp_path, run, also_fixed) -> None:
        self._round_one(bookkeeping_modules, capsys, tmp_path, run)

        result = _outcomes(bookkeeping_modules, capsys, tmp_path, 1, items=[_status("F-8", "fixed"), _status("F-9", "fixed")],
                           also_fixed=also_fixed)

        assert result["ok"] is False

    @pytest.mark.parametrize("cases", [
        [{"case": "", "qc_finding": None, "commits": []}],
        [{"case": "M-4", "qc_finding": "F-77", "commits": []}],
        [{"case": "M-4", "qc_finding": None, "commits": "abc"}],
        ["M-4"],
    ])
    def test_fr16_malformed_cases_are_refused(self, bookkeeping_modules, capsys, tmp_path, run, cases) -> None:
        self._round_one(bookkeeping_modules, capsys, tmp_path, run)

        result = _outcomes(bookkeeping_modules, capsys, tmp_path, 1, items=[_status("F-8", "fixed"), _status("F-9", "fixed")],
                           cases=cases)

        assert result["ok"] is False

    def test_fr16_case_ids_are_recorded_in_canonical_form(self, bookkeeping_modules, capsys, tmp_path, run) -> None:
        self._round_one(bookkeeping_modules, capsys, tmp_path, run)

        _outcomes(bookkeeping_modules, capsys, tmp_path, 1, items=[_status("F-8", "fixed"), _status("F-9", "fixed")],
                  cases=[{"case": "M-004", "qc_finding": None, "commits": []}])

        assert _doc(run)["testing"]["rounds"][0]["cases"][0]["case"] == "M-4"

    def test_fr16_outcomes_without_a_self_check_record_it_as_not_run(self, bookkeeping_modules, capsys, tmp_path, run) -> None:
        _seed(run, _well_formed_without_audit())

        result = _outcomes(bookkeeping_modules, capsys, tmp_path, 2, also_fixed=[{"id": "F-1", "commits": [], "note": "n"}])

        assert result["ok"] is True, result
        assert _doc(run)["testing"]["self_checks"] == [
            {"round": 2, "ran": False, "reason": "no self-check findings were written", "agents": []},
        ]

    def test_fr16_outcomes_need_a_findings_file_and_a_valid_round(self, bookkeeping_modules, capsys, tmp_path, run) -> None:
        assert _outcomes(bookkeeping_modules, capsys, tmp_path, 1)["ok"] is False
        _seed(run, _well_formed_without_audit())
        assert _outcomes(bookkeeping_modules, capsys, tmp_path, 0)["ok"] is False

    def test_fr16_malformed_outcomes_input_is_refused(self, bookkeeping_modules, capsys, tmp_path, run) -> None:
        _seed(run, _well_formed_without_audit())
        bad = tmp_path / "bad.json"
        bad.write_text("[1]", encoding="utf-8")

        _, result = _cli(bookkeeping_modules, capsys, ["testing_outcomes", "--run-id", RUN_ID, "--round", "1",
                                                        "--input", str(bad)])

        assert result["ok"] is False


class TestTestingRender:
    def test_R11_T21_fr16_render_prints_one_rounds_self_check(self, bookkeeping_modules, capsys, tmp_path, run) -> None:
        mods = bookkeeping_modules
        _seed(run, _well_formed_without_audit())
        agents_two = [{"agent": "fix self-check lens Z", "kind": "lens", "wave": 1, "reported": 1}]
        _write_testing(mods, capsys, tmp_path, 1, _testing_input(merged=[
            good_merged("M-1", "real", "new", "high"), good_merged("M-2", "rejected", "new", "low"),
        ]), "r1.json")
        _write_testing(mods, capsys, tmp_path, 2, _testing_input(merged=[good_merged("M-3", "real", "new", "high")],
                                                                agents=agents_two), "r2.json")

        mods.main.main(["render_findings", "--run-id", RUN_ID, "--section", "testing-self-check", "--round", "1"])
        text = capsys.readouterr().out

        assert "fix self-check lens A" in text and "fix self-check lens D" in text
        assert "F-8" in text and "F-9" in text
        assert "F-10" not in text and "fix self-check lens Z" not in text

    def test_fr16_render_without_a_round_prints_every_round(self, bookkeeping_modules, capsys, tmp_path, run) -> None:
        mods = bookkeeping_modules
        _seed(run, _well_formed_without_audit())
        _write_testing(mods, capsys, tmp_path, 1, _testing_input(merged=[good_merged("M-1", "real", "new", "high")]), "r1.json")
        _outcomes(mods, capsys, tmp_path, 1, items=[_status("F-8", "fixed", "guarded")])

        mods.main.main(["render_findings", "--run-id", RUN_ID, "--section", "testing-self-check"])
        text = capsys.readouterr().out

        assert "Round 1" in text and "F-8" in text and "fixed: guarded" in text

    def test_fr16_render_of_a_round_with_no_self_check(self, bookkeeping_modules) -> None:
        text = bookkeeping_modules.findings.render(well_formed(), "testing-self-check", round_number=2)

        assert "skipped" in text and "- None" in text
        assert bookkeeping_modules.findings.render(well_formed(), "testing-self-check") == "- No fix self-check was recorded"


def _results_seed(run: Path, rounds: list, test_paths=()) -> None:
    document = {
        "schema_version": 1, "run_id": RUN_ID, "written_at": "2026-10-23T10:00:00+00:00", "track": None,
        "status": None, "status_reason": None, "lock": {"sha256": None, "intact": None, "violations": []},
        "test_paths": list(test_paths), "passes": [], "rounds": rounds, "cases": [], "items": [],
        "counts": {"pass": 0, "fixed": 0, "fail": 0, "flaky": 0, "deferred": 0, "human_only": 0, "obsolete": 0},
    }
    (run / "e2e-results.json").write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")


def _results_rounds(run: Path) -> list:
    return json.loads((run / "e2e-results.json").read_text(encoding="utf-8"))["rounds"]


class TestRoundRecord:
    def _five_items(self, mods, capsys, tmp_path, run) -> None:
        _seed(run, _well_formed_without_audit())
        merged = [good_merged(f"M-{n}", "real", "new", "high") for n in range(1, 6)]
        assert _write_testing(mods, capsys, tmp_path, 1, _testing_input(merged=merged), "r1.json")["ok"] is True

    def test_R17_T23_fr18_testing_outcomes_upserts_the_round_record(self, bookkeeping_modules, capsys, tmp_path,
                                                                    run) -> None:
        mods = bookkeeping_modules
        self._five_items(mods, capsys, tmp_path, run)
        _results_seed(run, [{"round": 1, "targeted": ["M-4"]}])

        result = _outcomes(mods, capsys, tmp_path, 1,
                           items=[_status(f"F-{n}", "fixed", commits=["f1"]) for n in range(8, 13)],
                           cases=[{"case": "M-4", "qc_finding": "F-12", "commits": ["f1"]}])

        assert result["ok"] is True, result
        record = _results_rounds(run)[0]
        assert record["fix_commits"] == ["f1"]
        assert record["case_findings"] == {"M-4": "F-12"}
        assert record["targeted"] == ["M-4"]

    def test_R17_T24_ac9_fixer_commit_touching_a_test_path_is_recorded_on_the_round(
        self, bookkeeping_modules, capsys, tmp_path, run
    ) -> None:
        mods = bookkeeping_modules
        repo = make_repo(tmp_path / "repo", files={"src/a.ts": "1\n", "ui/e2e/login.spec.ts": "1\n"})
        git(repo, "checkout", "-q", "-b", "dev")
        (repo / "src" / "a.ts").write_text("2\n", encoding="utf-8")
        (repo / "ui" / "e2e" / "login.spec.ts").write_text("2\n", encoding="utf-8")
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "--no-verify", "-m", "fix(e2e): M-4 handle null")
        sha = git(repo, "rev-parse", "HEAD")
        mods.state.update_run_state(RUN_ID, worktree_path=str(repo))
        self._five_items(mods, capsys, tmp_path, run)
        _results_seed(run, [{"round": 1, "targeted": ["M-4"]}], test_paths=["ui/e2e/"])

        result = _outcomes(mods, capsys, tmp_path, 1,
                           items=[_status(f"F-{n}", "fixed", commits=[sha]) for n in range(8, 13)],
                           cases=[{"case": "M-4", "qc_finding": None, "commits": [sha]}])

        assert result["ok"] is True, result
        violations = _results_rounds(run)[0]["commit_violations"]
        assert [(entry["commit"], entry["paths"]) for entry in violations] == [(sha, ["ui/e2e/login.spec.ts"])]
