"""R8 (an RD-required defect the checker says to fix goes to triage), unchecked low findings and traceability gaps."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from tests.findings_fixtures import find, good_merged, item, merged, qc_input, rec, well_formed

RUN_ID = "run-0001"


@pytest.fixture
def findings(bookkeeping_modules):
    return bookkeeping_modules.findings


@pytest.fixture
def run(bookkeeping_modules, fake_cfab) -> Path:
    bookkeeping_modules.state.write_run_state(
        RUN_ID, status="running", phase="qc", project_name="inventory", project_root="/work/inventory",
        worktree_path="/work/trees/inventory-run-0001", plan_path="/work/plan.md", base_branch="main",
        dev_branch="dev-batch-import", started_at="2026-01-05T09:00:00+00:00",
    )
    return fake_cfab / "factory" / "runs" / RUN_ID


def _cli(mods, capsys, tmp_path: Path, argv: list[str], payload: dict | None = None) -> dict:
    if payload is not None:
        path = tmp_path / f"{argv[0]}.json"
        path.write_text(json.dumps(payload), encoding="utf-8")
        argv = [*argv, "--input", str(path)]
    mods.main.main(argv)
    return json.loads(capsys.readouterr().out.strip().splitlines()[-1])


def _write_qc(mods, capsys, tmp_path, payload: dict) -> dict:
    return _cli(mods, capsys, tmp_path, ["write_findings", "--run-id", RUN_ID, "--stage", "qc"], payload)


def _outcomes(mods, capsys, tmp_path, items: list[dict]) -> dict:
    return _cli(mods, capsys, tmp_path, ["triage_outcomes", "--run-id", RUN_ID],
                {"items": items, "unresolved_recommendations": []})


def _render(mods, capsys, section: str) -> str:
    assert mods.main.main(["render_findings", "--run-id", RUN_ID, "--section", section]) == 0
    return capsys.readouterr().out


def _doc(run: Path) -> dict:
    return json.loads((run / "findings.json").read_text(encoding="utf-8"))


def _check(origin: str, impact: str) -> dict:
    return {"verdict": "real", "origin": origin, "impact": impact, "confidence": "high",
            "evidence": [{"ref": "src/a.py:3", "note": "n"}], "checker": "checker M-1"}


def _rd_finding(impact: str, action: str = "fix", confidence: str = "high", key: str = "M-1") -> dict:
    advice = rec("rd-conflict", action, "checker", by=f"checker {key}", confidence=confidence)
    advice["why"] = "Padded coupon codes skip the usage limit; rejecting them keeps every stated rule."
    return merged(key, "real", "rd-required", impact, recommendation=advice)


def _low(key: str = "M-2", **overrides) -> dict:
    entry = merged(key, "real", "new", "low")
    entry.update({"check": None, "lens_impact_guess": "low", **overrides})
    return entry


class TestR8Routing:
    @pytest.mark.parametrize("impact", ["critical", "high"])
    def test_severe_rd_required_finding_advised_fix_at_high_confidence_goes_to_triage(self, findings, impact) -> None:
        advice = {"action": "fix", "confidence": "high"}

        assert findings.route_check(_check("rd-required", impact), advice) == {
            "rule": "R8", "route": "triage", "decision_type": None, "marks": ["rd-amendment"],
        }

    @pytest.mark.parametrize("advice", [
        None, {"action": "fix", "confidence": "medium"}, {"action": "accept", "confidence": "high"},
        {"action": "defer", "confidence": "high"},
    ])
    def test_any_other_advice_stays_an_rd_conflict_decision(self, findings, advice) -> None:
        assert findings.route_check(_check("rd-required", "critical"), advice)["rule"] == "R6"

    def test_medium_rd_required_finding_stays_a_decision_even_when_fix_is_advised(self, findings) -> None:
        assert findings.route_check(_check("rd-required", "medium"), {"action": "fix", "confidence": "high"})["rule"] == "R6"

    def test_advice_never_moves_a_new_or_pre_existing_finding(self, findings) -> None:
        advice = {"action": "fix", "confidence": "high"}

        assert findings.route_check(_check("new", "high"), advice)["rule"] == "R2"
        assert findings.route_check(_check("pre-existing", "high"), advice)["rule"] == "R4"


class TestR8Write:
    def test_the_checkers_recommendation_becomes_if_unfixed(self, bookkeeping_modules, run, tmp_path, capsys) -> None:
        payload = _write_qc(bookkeeping_modules, capsys, tmp_path, qc_input(merged_items=[_rd_finding("critical")]))

        assert payload["ok"] is True, payload
        stored = _doc(run)["items"][0]
        assert (stored["id"], stored["rule"], stored["route"], stored["decision_type"]) == ("F-1", "R8", "triage", None)
        assert stored["marks"] == ["rd-amendment"]
        assert stored["recommendation"] is None
        assert stored["if_unfixed"]["action"] == "fix" and stored["if_unfixed"]["by_role"] == "checker"

    def test_a_critical_r8_finding_is_a_blocker_and_a_high_one_a_warning(self, bookkeeping_modules, run, tmp_path,
                                                                          capsys) -> None:
        critical = _write_qc(bookkeeping_modules, capsys, tmp_path, qc_input(merged_items=[_rd_finding("critical")]))
        high = _write_qc(bookkeeping_modules, capsys, tmp_path, qc_input(merged_items=[_rd_finding("high")]))

        assert critical["qc_status"] == "blockers"
        assert high["qc_status"] == "warnings"
        assert high["counts_by_route"]["triage"] == 1 and high["counts_by_route"]["decision"] == 0

    def test_accept_advice_still_reaches_the_user(self, bookkeeping_modules, run, tmp_path, capsys) -> None:
        payload = _write_qc(bookkeeping_modules, capsys, tmp_path,
                            qc_input(merged_items=[_rd_finding("critical", action="accept")]))

        stored = _doc(run)["items"][0]
        assert payload["ok"] is True
        assert (stored["rule"], stored["decision_type"], stored["if_unfixed"]) == ("R6", "rd-conflict", None)

    def test_an_input_that_claims_r6_for_an_r8_record_is_refused(self, bookkeeping_modules, run, tmp_path,
                                                                  capsys) -> None:
        entry = _rd_finding("high")
        entry["rule"] = "R6"

        payload = _write_qc(bookkeeping_modules, capsys, tmp_path, qc_input(merged_items=[entry]))

        assert payload["ok"] is False
        assert any(error["field"] == "rule" and "'R8'" in error["message"] for error in payload["errors"])

    def test_a_stored_r6_item_whose_advice_is_fix_at_high_confidence_is_invalid(self, findings) -> None:
        document = copy.deepcopy(well_formed())
        find(document, "F-3")["recommendation"]["action"] = "fix"

        errors = findings.validate(document)

        assert any(error["id"] == "F-3" and error["field"] == "rule" and "'R8'" in error["message"] for error in errors)


class TestR8AfterTriage:
    def _qc(self, mods, capsys, tmp_path) -> None:
        assert _write_qc(mods, capsys, tmp_path, qc_input(merged_items=[_rd_finding("critical")]))["ok"] is True

    def test_a_fixed_r8_item_asks_the_user_to_approve_the_rd_amendment(self, bookkeeping_modules, run, tmp_path,
                                                                         capsys) -> None:
        self._qc(bookkeeping_modules, capsys, tmp_path)
        result = _outcomes(bookkeeping_modules, capsys, tmp_path, [
            {"id": "F-1", "status": "fixed", "commits": ["abc1234def"], "note": "Departs from RD D2: codes must be canonical."},
        ])

        assert result["ok"] is True and result["triage_status"] == "clean"
        decisions = _render(bookkeeping_modules, capsys, "triage-decisions")
        assert decisions.startswith("- **Finding M-1** — rd-amendment · F-1 · `src/import.py:42` · impact critical — "
                                    "Triage fixed it (abc1234) against the RD's text. Recommendation: **accept** the fix "
                                    "and amend the RD (high): Padded coupon codes skip")
        assert "Triage's note: Departs from RD D2" in decisions
        actions = _render(bookkeeping_modules, capsys, "triage-actions")
        assert actions.strip() == "- [ ] Approve the RD amendment for F-1: Finding M-1"

    def test_an_open_r8_item_becomes_an_unresolved_decision_with_the_checkers_advice(self, bookkeeping_modules, run,
                                                                                    tmp_path, capsys) -> None:
        self._qc(bookkeeping_modules, capsys, tmp_path)
        result = _outcomes(bookkeeping_modules, capsys, tmp_path, [
            {"id": "F-1", "status": "attempted_unsuccessful", "commits": [], "note": "the fix broke another test"},
        ])

        stored = _doc(run)["items"][0]
        assert result["ok"] is True and result["unresolved"] == ["F-1"]
        assert (stored["rule"], stored["route"], stored["decision_type"]) == ("R8", "decision", "unresolved")
        assert stored["recommendation"] == stored["if_unfixed"]
        assert _render(bookkeeping_modules, capsys, "triage-decisions").strip() == "- None"


DEPARTURE = "R5.2 says a refused order answers 403; the fix answers 503 while the stock check runs."


class TestTriageRdDepartures:
    def _qc(self, mods, capsys, tmp_path) -> None:
        assert _write_qc(mods, capsys, tmp_path, qc_input(merged_items=[good_merged("M-2", "real", "new", "medium")]))["ok"]

    def test_a_fix_flagged_as_departing_becomes_an_rd_amendment_with_no_recommendation(
            self, bookkeeping_modules, run, tmp_path, capsys) -> None:
        self._qc(bookkeeping_modules, capsys, tmp_path)
        result = _outcomes(bookkeeping_modules, capsys, tmp_path, [
            {"id": "F-1", "status": "fixed", "commits": ["abc1234def"], "note": "waits for the stock check",
             "rd_departure": DEPARTURE},
        ])

        stored = _doc(run)["items"][0]
        assert result["ok"] is True, result
        assert (stored["rule"], stored["route"], stored["marks"]) == ("R2", "triage", ["rd-amendment"])
        assert stored["triage"]["rd_departure"] == DEPARTURE
        assert bookkeeping_modules.findings.validate(_doc(run)) == []
        assert bookkeeping_modules.outcomes.call_category(stored) == "rd-amendment"
        decisions = _render(bookkeeping_modules, capsys, "triage-decisions")
        assert decisions.startswith("- **Finding M-2** — rd-amendment · F-1 · `src/import.py:42` · impact medium — "
                                    "Triage fixed it (abc1234), departing from the RD's text. No recommendation:")
        assert f"Departs from: {DEPARTURE}" in decisions
        assert _render(bookkeeping_modules, capsys, "triage-actions").strip() == \
            "- [ ] Approve the RD amendment for F-1: Finding M-2"
        assert f"Departs from the RD: {DEPARTURE}" in _render(bookkeeping_modules, capsys, "triage-disposition")

    def test_a_fix_that_keeps_to_the_rd_is_not_an_amendment(self, bookkeeping_modules, run, tmp_path, capsys) -> None:
        self._qc(bookkeeping_modules, capsys, tmp_path)
        result = _outcomes(bookkeeping_modules, capsys, tmp_path, [
            {"id": "F-1", "status": "fixed", "commits": ["abc1234def"], "note": "", "rd_departure": "  "},
        ])

        stored = _doc(run)["items"][0]
        assert result["ok"] is True
        assert stored["marks"] == [] and "rd_departure" not in stored["triage"]
        assert _render(bookkeeping_modules, capsys, "triage-decisions").strip() == "- None"

    @pytest.mark.parametrize("entry, message", [
        ({"status": "attempted_unsuccessful", "rd_departure": DEPARTURE}, "only a fixed item can depart from the RD"),
        ({"status": "fixed", "rd_departure": ["R5.2"]}, "must be a string"),
    ])
    def test_a_departure_on_an_open_item_or_of_the_wrong_type_is_refused(
            self, bookkeeping_modules, run, tmp_path, capsys, entry, message) -> None:
        self._qc(bookkeeping_modules, capsys, tmp_path)
        result = _outcomes(bookkeeping_modules, capsys, tmp_path, [{"id": "F-1", "commits": [], "note": "", **entry}])

        assert result["ok"] is False
        assert {"field": "rd_departure", "message": message} in [
            {"field": error["field"], "message": error["message"]} for error in result["errors"]]


class TestUncheckedLowFindings:
    def test_a_finding_every_finder_guessed_low_needs_no_checker(self, bookkeeping_modules, run, tmp_path, capsys) -> None:
        payload = _write_qc(bookkeeping_modules, capsys, tmp_path, qc_input(merged_items=[_low("M-1")]))

        stored = _doc(run)["items"][0]
        assert payload["ok"] is True, payload
        assert (stored["rule"], stored["route"], stored["marks"], stored["check"]) == (
            "unchecked-low", "minor", ["unchecked"], None)
        assert payload["qc_status"] == "clean"

    def test_a_finding_guessed_above_low_still_needs_its_checker(self, bookkeeping_modules, run, tmp_path,
                                                                 capsys) -> None:
        payload = _write_qc(bookkeeping_modules, capsys, tmp_path,
                            qc_input(merged_items=[_low("M-1", lens_impact_guess="medium")]))

        assert payload["ok"] is False
        assert any(error["id"] == "M-1" and error["field"] == "check" for error in payload["errors"])

    def test_a_checked_low_finding_routes_by_its_checker(self, bookkeeping_modules, run, tmp_path, capsys) -> None:
        entry = merged("M-1", "real", "rd-required", "low")
        entry["lens_impact_guess"] = "low"

        _write_qc(bookkeeping_modules, capsys, tmp_path, qc_input(merged_items=[entry]))

        assert _doc(run)["items"][0]["rule"] == "R7"

    def test_the_qc_section_names_unchecked_findings(self, bookkeeping_modules, run, tmp_path, capsys) -> None:
        agents = [{"agent": "lens-A", "kind": "lens", "wave": 1, "reported": 2}]
        _write_qc(bookkeeping_modules, capsys, tmp_path,
                  qc_input(merged_items=[_low("M-1"), merged("M-2", "rejected", "new", "low")], agents=agents))

        out = _render(bookkeeping_modules, capsys, "qc")

        assert out.splitlines()[0].endswith("Every merged finding was checked by its own checker except 1 that every "
                                            "finder guessed low, listed as minor and unchecked.")
        assert "- **F-1** · unchecked · lens guess low · found by lens-A — Finding M-1" in out
        assert "| lens-A | 1 | 2 | 2 | 0 | 1 |" in out

    def test_a_stored_unchecked_item_validates(self, findings) -> None:
        document = copy.deepcopy(well_formed())
        unchecked = item("F-9", "M-9", rule="unchecked-low", route="minor", marks=["unchecked"])
        unchecked["lens_impact_guess"] = "low"
        document["items"].append(unchecked)

        assert findings.validate(document) == []

    def test_the_triage_self_check_takes_unchecked_low_findings_too(self, bookkeeping_modules, run, tmp_path,
                                                                    capsys) -> None:
        assert _write_qc(bookkeeping_modules, capsys, tmp_path, qc_input())["ok"] is True
        payload = _cli(bookkeeping_modules, capsys, tmp_path, ["write_findings", "--run-id", RUN_ID, "--stage", "triage"],
                       {"agents": [], "merged": [_low("M-1")]})

        assert payload["ok"] is True, payload
        assert payload["counts_by_route"]["minor"] == 1


class TestTraceabilityGaps:
    def test_gaps_reach_the_requirement_gap_item(self, bookkeeping_modules, run, tmp_path, capsys) -> None:
        trace = [{"requirement": "D7", "status": "partially_met", "evidence": "src/list.tsx:88",
                  "gaps": ["pinned items are listed in added order, not list order"]}]

        payload = _write_qc(bookkeeping_modules, capsys, tmp_path, qc_input(traceability=trace))

        gap = _doc(run)["items"][0]
        assert payload["ok"] is True and payload["qc_status"] == "blockers"
        assert (gap["key"], gap["route"]) == ("G-1", "triage")
        assert gap["description"] == ("Traceability found requirement D7 partially met: pinned items are listed in "
                                      "added order, not list order")
        assert _doc(run)["qc"]["traceability"][0]["gaps"] == trace[0]["gaps"]

    def test_a_met_requirement_that_names_a_gap_is_refused(self, bookkeeping_modules, run, tmp_path, capsys) -> None:
        trace = [{"requirement": "R4", "status": "met", "evidence": "docs/pricing.md:40",
                  "gaps": ["names POST /api/priceRules; the router is mounted at /price-rules"]}]

        payload = _write_qc(bookkeeping_modules, capsys, tmp_path, qc_input(traceability=trace))

        assert payload["ok"] is False
        assert any("partially_met, not met" in error["message"] for error in payload["errors"])

    def test_an_unmet_requirement_without_gaps_is_refused(self, bookkeeping_modules, run, tmp_path, capsys) -> None:
        trace = [{"requirement": "R4", "status": "not_addressed", "evidence": None}]

        payload = _write_qc(bookkeeping_modules, capsys, tmp_path, qc_input(traceability=trace))

        assert payload["ok"] is False
        assert any(error["field"] == "traceability[0].gaps" for error in payload["errors"])

    def test_a_met_requirement_needs_no_gaps(self, bookkeeping_modules, run, tmp_path, capsys) -> None:
        payload = _write_qc(bookkeeping_modules, capsys, tmp_path, qc_input())

        assert payload["ok"] is True
        assert _doc(run)["qc"]["traceability"][0]["gaps"] == []
