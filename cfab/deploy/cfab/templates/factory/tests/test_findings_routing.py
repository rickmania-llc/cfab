"""Routing rules and verdict derivation over findings items."""

from __future__ import annotations

import copy
import itertools
from collections import Counter

import pytest

ORIGINS = ("new", "pre-existing", "rd-required")
IMPACTS = ("critical", "high", "medium", "low")


def _check(verdict: str, origin: str, impact: str) -> dict:
    return {"verdict": verdict, "origin": origin, "impact": impact, "confidence": "high",
            "evidence": [{"ref": "src/a.py:3", "note": "n"}], "checker": "checker M-1"}


def _finding(verdict: str, origin: str, impact: str, item_id: str = "F-1") -> dict:
    return {"id": item_id, "stage": "qc", "kind": "finding", "check": _check(verdict, origin, impact)}


def _scope(advice: str, touched_by=()) -> dict:
    return {"id": "F-9", "stage": "qc", "kind": "scope", "check": None, "qc_advice": advice, "touched_by": list(touched_by)}


def _routed(findings, item: dict, verdicts=None) -> dict:
    return {**item, **findings.route_item(item, verdicts or {})}


def _qc_status(findings, items=(), checks=(), traceability=()) -> str:
    verdicts = {item["id"]: (item.get("check") or {}).get("verdict") for item in items}
    routed = [_routed(findings, item, verdicts) for item in items]
    return findings.derive_qc_status(routed, list(checks), list(traceability))


def _check_record(name: str, status: str, new_failures=(), base_rerun: str = "not_needed") -> dict:
    return {"check": name, "status": status, "command": "make check", "new_failures": list(new_failures),
            "pre_existing_failures": [], "base_rerun": base_rerun}


MET = [{"requirement": "1", "status": "met", "evidence": "src/a.py:1"}]


@pytest.fixture
def findings(bookkeeping_modules):
    return bookkeeping_modules.findings


class TestCheckerRouting:
    def test_R8_T1_fr27_rejected_findings_go_to_audit_under_r1(self, findings) -> None:
        for origin, impact in itertools.product(ORIGINS, IMPACTS):
            assert findings.route_check(_check("rejected", origin, impact)) == {
                "rule": "R1", "route": "audit", "decision_type": None, "marks": [],
            }

    def test_R8_T2_fr27_real_new_critical_high_medium_go_to_triage_under_r2(self, findings) -> None:
        for impact in ("critical", "high", "medium"):
            assert findings.route_check(_check("real", "new", impact)) == {
                "rule": "R2", "route": "triage", "decision_type": None, "marks": [],
            }

    def test_R8_T3_fr27_real_new_low_goes_to_minor_under_r3(self, findings) -> None:
        assert findings.route_check(_check("real", "new", "low")) == {
            "rule": "R3", "route": "minor", "decision_type": None, "marks": [],
        }

    def test_R8_T4_fr27_r4_routes_preexisting_critical_and_high_to_backlog(self, findings) -> None:
        for impact in ("critical", "high"):
            assert findings.route_check(_check("real", "pre-existing", impact)) == {
                "rule": "R4", "route": "backlog", "decision_type": "backlog", "marks": [],
            }

    def test_R8_T5_fr27_r5_routes_preexisting_medium_and_low_to_minor(self, findings) -> None:
        for impact in ("medium", "low"):
            assert findings.route_check(_check("real", "pre-existing", impact)) == {
                "rule": "R5", "route": "minor", "decision_type": None, "marks": ["pre-existing"],
            }

    def test_R8_T6_fr27_r6_routes_rd_required_critical_high_medium_to_a_decision(self, findings) -> None:
        for impact in ("critical", "high", "medium"):
            assert findings.route_check(_check("real", "rd-required", impact)) == {
                "rule": "R6", "route": "decision", "decision_type": "rd-conflict", "marks": [],
            }

    def test_R8_T7_fr27_r7_routes_rd_required_low_to_audit(self, findings) -> None:
        assert findings.route_check(_check("real", "rd-required", "low")) == {
            "rule": "R7", "route": "audit", "decision_type": None, "marks": ["matches-rd"],
        }

    def test_R8_T8_ac14_every_combination_maps_to_exactly_one_rule(self, findings) -> None:
        rules = [
            findings.route_check(_check(verdict, origin, impact))["rule"]
            for verdict, origin, impact in itertools.product(("real", "rejected"), ORIGINS, IMPACTS)
        ]

        assert len(rules) == 24
        assert Counter(rules) == {"R1": 12, "R2": 3, "R3": 1, "R4": 2, "R5": 2, "R6": 3, "R7": 1}

    def test_R8_T20_fr27_routing_leaves_the_record_unmodified(self, findings) -> None:
        record = _check("real", "new", "high")
        before = copy.deepcopy(record)

        first = findings.route_check(record)
        second = findings.route_check(record)

        assert first == second
        assert record == before


class TestOtherItems:
    def test_R8_T9_fr27_scope_advised_remove_is_a_decision(self, findings) -> None:
        routing = findings.route_item(_scope("remove"), {})
        assert (routing["rule"], routing["route"], routing["decision_type"]) == ("scope-contested", "decision", "scope")

    def test_R8_T10_fr27_kept_scope_touched_by_a_real_finding_is_a_decision(self, findings) -> None:
        routing = findings.route_item(_scope("keep", ["F-1"]), {"F-1": "real"})
        assert (routing["rule"], routing["route"], routing["decision_type"]) == ("scope-contested", "decision", "scope")

    def test_R8_T11_ac18_untouched_kept_scope_is_audit_accepted_automatically(self, findings) -> None:
        assert findings.route_item(_scope("keep"), {}) == {
            "rule": "scope-accepted", "route": "audit", "decision_type": None, "marks": ["accepted-automatically"],
        }

    def test_R8_T12_fr27_untouched_tracked_scope_is_audit_and_keeps_its_advice(self, findings) -> None:
        item = _scope("track")
        routed = _routed(findings, item)

        assert (routed["rule"], routed["route"], routed["marks"]) == ("scope-accepted", "audit", ["accepted-automatically"])
        assert routed["qc_advice"] == "track"

    def test_R8_T13_fr27_a_rejected_touch_does_not_contest(self, findings) -> None:
        routing = findings.route_item(_scope("keep", ["F-2"]), {"F-2": "rejected"})
        assert (routing["rule"], routing["route"]) == ("scope-accepted", "audit")

    def test_R8_T14_fr27_tracked_scope_touched_by_a_real_finding_is_contested(self, findings) -> None:
        routing = findings.route_item(_scope("track", ["F-3"]), {"F-3": "real"})
        assert (routing["rule"], routing["route"], routing["decision_type"]) == ("scope-contested", "decision", "scope")

    def test_R8_T15_fr27_contract_item_is_always_a_contract_decision(self, findings) -> None:
        item = {"id": "F-4", "stage": "contract", "kind": "contract", "check": None,
                "contract_ref": {"type": "dispute", "stub_id": "R2-T3"}}
        routing = findings.route_item(item, {})
        assert (routing["rule"], routing["route"], routing["decision_type"]) == ("contract", "decision", "contract")

    def test_R8_T16_fr27_new_check_failure_goes_to_triage(self, findings) -> None:
        item = {"id": "F-5", "key": "K-1", "stage": "qc", "kind": "check_failure", "check": None}
        routing = findings.route_item(item, {})
        assert (routing["rule"], routing["route"], routing["decision_type"]) == ("check-new", "triage", None)

    def test_R8_T17_fr27_unmet_requirements_go_to_triage(self, findings) -> None:
        for requirement in ("3", "5"):
            item = {"id": f"F-{requirement}", "stage": "qc", "kind": "requirement_gap", "check": None}
            routing = findings.route_item(item, {})
            assert (routing["rule"], routing["route"], routing["decision_type"]) == ("requirement-gap", "triage", None)

    def test_R8_T18_fr27_preexisting_check_failure_routes_by_its_checker(self, findings) -> None:
        def route(impact):
            item = {"id": "F-6", "key": "P-1", "stage": "qc", "kind": "check_failure",
                    "check": _check("real", "pre-existing", impact)}
            return findings.route_item(item, {})

        for impact in ("critical", "high"):
            assert (route(impact)["rule"], route(impact)["route"], route(impact)["decision_type"]) == ("R4", "backlog", "backlog")
        for impact in ("medium", "low"):
            assert (route(impact)["rule"], route(impact)["route"], route(impact)["marks"]) == ("R5", "minor", ["pre-existing"])

    def test_R8_T19_fr27_rejected_preexisting_check_failure_goes_to_audit(self, findings) -> None:
        item = {"id": "F-7", "key": "P-1", "stage": "qc", "kind": "check_failure",
                "check": _check("rejected", "pre-existing", "high")}
        routing = findings.route_item(item, {})
        assert (routing["rule"], routing["route"]) == ("R1", "audit")


class TestQcStatus:
    def test_R8_T21_ac14_backlog_proposal_alone_is_clean(self, findings) -> None:
        status = _qc_status(findings, [_finding("real", "pre-existing", "high")],
                            [_check_record("lint", "pass")], MET)
        assert status == "clean"

    def test_R8_T22_ac14_base_identical_failure_alone_is_clean(self, findings) -> None:
        p_item = {"id": "F-1", "key": "P-1", "stage": "qc", "kind": "check_failure",
                  "check": _check("real", "pre-existing", "medium")}
        status = _qc_status(findings, [p_item], [_check_record("unit_tests", "fail", base_rerun="identical")], MET)
        assert status == "clean"

    def test_R8_T23_ac14_rd_conflict_alone_is_warnings(self, findings) -> None:
        assert _qc_status(findings, [_finding("real", "rd-required", "high")]) == "warnings"

    def test_R8_T24_fr28_contested_scope_alone_is_warnings(self, findings) -> None:
        assert _qc_status(findings, [_scope("remove")]) == "warnings"

    def test_R8_T25_fr28_new_medium_finding_is_warnings(self, findings) -> None:
        assert _qc_status(findings, [_finding("real", "new", "medium")]) == "warnings"

    def test_R8_T26_fr28_new_high_finding_is_warnings(self, findings) -> None:
        assert _qc_status(findings, [_finding("real", "new", "high")]) == "warnings"

    def test_R8_T27_fr28_new_critical_finding_is_blockers(self, findings) -> None:
        assert _qc_status(findings, [_finding("real", "new", "critical")]) == "blockers"

    @pytest.mark.parametrize("status", ["partially_met", "not_addressed"])
    def test_R8_T28_fr28_unmet_requirement_is_blockers(self, findings, status) -> None:
        trace = [{"requirement": "3", "status": status, "evidence": "src/a.py:1"}]
        assert _qc_status(findings, traceability=trace) == "blockers"

    def test_R8_T29_fr28_check_with_new_failures_is_blockers(self, findings) -> None:
        checks = [_check_record("lint", "fail", ["src/a.py: E501 line too long"], "differs")]
        assert _qc_status(findings, checks=checks) == "blockers"

    def test_R8_T30_fr28_crash_with_identical_base_crash_is_clean(self, findings) -> None:
        assert _qc_status(findings, checks=[_check_record("type_check", "crashed", base_rerun="identical")]) == "clean"

    @pytest.mark.parametrize("base_rerun", ["differs", "crashed", "not_run"])
    def test_R8_T31_fr28_crash_without_identical_base_crash_is_blockers(self, findings, base_rerun) -> None:
        assert _qc_status(findings, checks=[_check_record("type_check", "crashed", base_rerun=base_rerun)]) == "blockers"

    def test_R8_T32_fr28_minor_and_audit_items_alone_are_clean(self, findings) -> None:
        items = [_finding("real", "new", "low", "F-1"), _finding("real", "pre-existing", "low", "F-2"),
                 _finding("real", "rd-required", "low", "F-3")]
        assert _qc_status(findings, items) == "clean"

    def test_R8_T33_fr28_rejected_critical_alone_is_clean(self, findings) -> None:
        assert _qc_status(findings, [_finding("rejected", "new", "critical")]) == "clean"

    def test_R8_T34_fr28_preexisting_critical_alone_is_clean(self, findings) -> None:
        assert _qc_status(findings, [_finding("real", "pre-existing", "critical")]) == "clean"

    def test_R8_T35_fr28_rd_required_critical_is_warnings(self, findings) -> None:
        assert _qc_status(findings, [_finding("real", "rd-required", "critical")]) == "warnings"

    def test_R8_T36_fr28_contract_decision_alone_is_clean(self, findings) -> None:
        item = {"id": "F-1", "stage": "contract", "kind": "contract", "check": None,
                "contract_ref": {"type": "hash", "stub_id": None}}
        assert _qc_status(findings, [item]) == "clean"

    def test_R8_T37_fr28_blockers_win_over_warnings(self, findings) -> None:
        items = [_finding("real", "new", "critical", "F-1"), _finding("real", "rd-required", "high", "F-2")]
        assert _qc_status(findings, items) == "blockers"

    def test_R8_T38_fr28_nothing_found_is_clean(self, findings) -> None:
        assert _qc_status(findings, [], [_check_record("lint", "pass")], MET) == "clean"


class TestTriageStatus:
    @staticmethod
    def _triaged(*states):
        return [{"id": f"F-{n}", "route": "triage", "triage": {"status": state, "commits": [], "note": ""}}
                for n, state in enumerate(states, 1)]

    def test_R8_T39_fr35_empty_triage_set_is_clean(self, findings) -> None:
        assert findings.derive_triage_status([{"id": "F-1", "route": "minor", "triage": None}]) == "clean"

    def test_R8_T40_fr35_all_fixed_is_clean(self, findings) -> None:
        assert findings.derive_triage_status(self._triaged("fixed", "fixed", "fixed")) == "clean"

    def test_R8_T41_fr35_none_fixed_is_unresolved(self, findings) -> None:
        assert findings.derive_triage_status(self._triaged("attempted_unsuccessful", "needs_decision")) == "unresolved"

    def test_R8_T42_fr35_mixed_is_partial(self, findings) -> None:
        assert findings.derive_triage_status(self._triaged("fixed", "attempted_unsuccessful")) == "partial"

    def test_fr35_rerouted_items_still_count_as_triage_items(self, findings) -> None:
        items = [
            {"id": "F-1", "route": "decision", "routed_from": "triage",
             "triage": {"status": "attempted_unsuccessful", "commits": [], "note": ""}},
            {"id": "F-2", "route": "triage", "triage": {"status": "fixed", "commits": [], "note": ""}},
            {"id": "F-3", "route": "triage", "triage": None},
        ]
        assert findings.derive_triage_status(items) == "partial"
