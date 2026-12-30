"""The findings.json validator and the validate_findings command."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from tests.findings_fixtures import copy_of, find, well_formed

TEMPLATES_FACTORY_DIR = Path(__file__).resolve().parent.parent
OUTCOMES = ("fixed-by-triage", "accepted", "declined", "deferred", "filed", "dismissed", "auto-decided")


@pytest.fixture
def findings(bookkeeping_modules):
    return bookkeeping_modules.findings


def _errors_for(errors: list, item_id: str) -> list:
    return [error for error in errors if error["id"] == item_id]


def _has_field(errors: list, item_id: str, word: str) -> bool:
    return any(word in (error["field"] or "") for error in _errors_for(errors, item_id))


def _broken(mutate) -> dict:
    document = copy_of(well_formed())
    mutate(document)
    return document


def _rd_conflict(document: dict) -> dict:
    return find(document, "F-3")


class TestAccepts:
    def test_R9_T1_fr30_accepts_one_item_per_route_and_decision_type(self, findings) -> None:
        assert findings.validate(well_formed()) == []

    def test_R9_T7_fr31_low_confidence_needs_missing_information_instead(self, findings) -> None:
        def mutate(document):
            recommendation = _rd_conflict(document)["recommendation"]
            recommendation["confidence"] = "low"
            del recommendation["would_change"]
            recommendation["missing_information"] = "Whether the RD's batch limit is a hard cap"

        assert findings.validate(_broken(mutate)) == []

    @pytest.mark.parametrize("value", OUTCOMES)
    def test_R9_T21_ac15_accepts_every_listed_outcome(self, findings, value) -> None:
        def mutate(document):
            _rd_conflict(document)["outcome"] = {"value": value, "at": "2026-10-19T09:00:00+00:00", "by": "user", "note": "ok"}

        assert findings.validate(_broken(mutate)) == []

    def test_R9_T25_fr30_accepts_a_file_with_no_items(self, findings) -> None:
        document = well_formed()
        document["items"] = []
        document["triage"] = None
        document["qc"]["checks"] = []
        document["qc"]["qc_status"] = "clean"

        assert findings.validate(document) == []


class TestRecommendationRules:
    def test_R9_T2_ac15_human_routed_item_needs_a_recommendation(self, findings) -> None:
        errors = findings.validate(_broken(lambda d: _rd_conflict(d).update(recommendation=None)))

        assert errors and _has_field(errors, "F-3", "recommendation")

    @pytest.mark.parametrize("field", ["why", "alternatives", "evidence"])
    def test_R9_T3_R9_T4_R9_T5_fr31_recommendation_needs_why_alternatives_and_evidence(self, findings, field) -> None:
        errors = findings.validate(_broken(lambda d: _rd_conflict(d)["recommendation"].pop(field)))

        assert _has_field(errors, "F-3", field)

    def test_R9_T6_fr31_high_confidence_needs_would_change(self, findings) -> None:
        errors = findings.validate(_broken(lambda d: _rd_conflict(d)["recommendation"].pop("would_change")))

        assert _has_field(errors, "F-3", "would_change")

    def test_R9_T8_fr31_low_confidence_without_missing_information_is_rejected(self, findings) -> None:
        def mutate(document):
            recommendation = _rd_conflict(document)["recommendation"]
            recommendation["confidence"] = "low"
            del recommendation["would_change"]

        assert _has_field(findings.validate(_broken(mutate)), "F-3", "missing_information")

    def test_R9_T9_fr31_action_outside_the_type_set_is_rejected(self, findings) -> None:
        errors = findings.validate(_broken(lambda d: find(d, "F-4")["recommendation"].update(action="fix")))

        assert _has_field(errors, "F-4", "action")

    def test_R9_T10_fr31_alternatives_must_cover_the_other_actions(self, findings) -> None:
        def mutate(document):
            recommendation = _rd_conflict(document)["recommendation"]
            recommendation["action"] = "fix"
            recommendation["alternatives"] = [{"action": "accept", "means": "ship as is"}]

        errors = findings.validate(_broken(mutate))

        assert any("alternatives" in error["field"] and "defer" in error["message"] for error in _errors_for(errors, "F-3"))

    def test_R9_T11_fr31_backlog_recommendation_needs_priority(self, findings) -> None:
        errors = findings.validate(_broken(lambda d: find(d, "B-1")["recommendation"].pop("priority")))

        assert _has_field(errors, "B-1", "priority")

    def test_R9_T12_fr32_triage_never_recommends(self, findings) -> None:
        errors = findings.validate(_broken(lambda d: _rd_conflict(d)["recommendation"].update(by_role="triage")))

        assert _has_field(errors, "F-3", "by_role")

    def test_R9_T13_fr32_checker_cannot_recommend_on_a_contract_item(self, findings) -> None:
        errors = findings.validate(_broken(lambda d: find(d, "F-5")["recommendation"].update(by_role="checker")))

        assert _has_field(errors, "F-5", "by_role")

    def test_R9_T14_fr32_checker_cannot_recommend_on_a_scope_item(self, findings) -> None:
        errors = findings.validate(_broken(lambda d: find(d, "F-4")["recommendation"].update(by_role="checker")))

        assert _has_field(errors, "F-4", "by_role")

    def test_R9_T15_fr32_unresolved_check_failure_needs_the_unresolved_checker(self, findings) -> None:
        errors = findings.validate(_broken(lambda d: find(d, "F-7")["recommendation"].update(by_role="checker")))

        assert _has_field(errors, "F-7", "by_role")

    def test_fr32_recommendation_on_an_item_nobody_decides_is_rejected(self, findings) -> None:
        errors = findings.validate(_broken(lambda d: find(d, "F-2").update(
            recommendation=find(d, "F-3")["recommendation"])))

        assert _has_field(errors, "F-2", "recommendation")

    def test_fr35_r2_item_needs_if_unfixed(self, findings) -> None:
        errors = findings.validate(_broken(lambda d: find(d, "F-1").update(if_unfixed=None)))

        assert _has_field(errors, "F-1", "if_unfixed")

    def test_fr35_if_unfixed_only_on_r2_items(self, findings) -> None:
        errors = findings.validate(_broken(lambda d: find(d, "F-2").update(if_unfixed=find(d, "F-1")["if_unfixed"])))

        assert _has_field(errors, "F-2", "if_unfixed")

    def test_fr31_priority_only_on_backlog(self, findings) -> None:
        errors = findings.validate(_broken(lambda d: _rd_conflict(d)["recommendation"].update(priority="P1")))

        assert _has_field(errors, "F-3", "priority")

    @pytest.mark.parametrize(
        "mutation,field",
        [
            (lambda r: r.update(confidence="sure"), "confidence"),
            (lambda r: r.update(by=""), "by"),
            (lambda r: r.update(source="elsewhere"), "source"),
            (lambda r: r.update(evidence=[]), "evidence"),
            (lambda r: r.update(alternatives=[{"action": "accept", "means": "x"}, {"action": "defer", "means": "x"},
                                              {"action": "remove", "means": "x"}]), "alternatives"),
            (lambda r: r.update(alternatives="none"), "alternatives"),
            (lambda r: r.update(missing_information=5), "missing_information"),
            (lambda r: r.update(priority="P9"), "priority"),
        ],
    )
    def test_fr31_malformed_recommendation_fields_are_named(self, findings, mutation, field) -> None:
        errors = findings.validate(_broken(lambda d: mutation(_rd_conflict(d)["recommendation"])))

        assert _has_field(errors, "F-3", field)

    def test_fr31_recommendation_that_is_not_an_object_is_rejected(self, findings) -> None:
        errors = findings.validate(_broken(lambda d: _rd_conflict(d).update(recommendation="fix it")))

        assert _has_field(errors, "F-3", "recommendation")


class TestRoutesIdsAndEnums:
    def test_R9_T16_fr33_route_disagreeing_with_the_rules_is_rejected(self, findings) -> None:
        errors = findings.validate(_broken(lambda d: find(d, "F-1").update(route="minor")))

        assert _has_field(errors, "F-1", "route")

    def test_R9_T17_fr33_decision_type_disagreeing_with_the_rules_is_rejected(self, findings) -> None:
        errors = findings.validate(_broken(lambda d: _rd_conflict(d).update(decision_type="scope")))

        assert any("decision_type" in error["field"] or "decision_type" in error["message"]
                   for error in _errors_for(errors, "F-3"))

    def test_R9_T18_fr33_duplicate_id_is_rejected(self, findings) -> None:
        def mutate(document):
            duplicate = copy_of(find(document, "F-2"))
            duplicate["id"] = "F-1"
            document["items"].append(duplicate)

        errors = findings.validate(_broken(mutate))

        assert any(error["id"] == "F-1" and "duplicate" in error["message"].lower() for error in errors)

    @pytest.mark.parametrize(
        "mutation,word",
        [
            (lambda d: find(d, "F-2")["check"].update(impact="severe"), "impact"),
            (lambda d: find(d, "F-2").update(route="elsewhere"), "route"),
            (lambda d: find(d, "F-2").update(stage="review"), "stage"),
        ],
    )
    def test_R9_T19_fr33_unknown_enum_values_are_rejected(self, findings, mutation, word) -> None:
        errors = findings.validate(_broken(mutation))

        assert _has_field(errors, "F-2", word)

    def test_R9_T20_ac13_finding_without_a_check_record_is_rejected(self, findings) -> None:
        errors = findings.validate(_broken(lambda d: find(d, "F-1").update(check=None)))

        assert _has_field(errors, "F-1", "check")

    def test_R9_T22_ac15_unknown_outcome_value_is_rejected(self, findings) -> None:
        errors = findings.validate(_broken(lambda d: _rd_conflict(d).update(outcome={"value": "maybe"})))

        assert _has_field(errors, "F-3", "outcome")

    def test_R9_T23_fr33_every_problem_is_reported_in_one_pass(self, findings) -> None:
        def mutate(document):
            duplicate = copy_of(find(document, "F-8"))
            duplicate["id"] = "F-1"
            document["items"].append(duplicate)
            find(document, "F-2")["check"]["impact"] = "severe"

        errors = findings.validate(_broken(mutate))

        assert len(errors) >= 2
        assert any("duplicate" in error["message"].lower() for error in errors)
        assert any("impact" in (error["field"] or "") for error in errors)

    def test_R9_T24_fr33_items_that_are_not_a_list_are_rejected(self, findings) -> None:
        document = well_formed()
        document["items"] = {"F-1": {}}

        errors = findings.validate(document)

        assert any("items" in (error["field"] or "") for error in errors)

    @pytest.mark.parametrize(
        "mutation,word",
        [
            (lambda d: d.update(schema_version=3), "schema_version"),
            (lambda d: d.update(run_id=None), "run_id"),
            (lambda d: d.update(stages={"qc": None}), "stages"),
            (lambda d: d.update(qc=None), "qc"),
            (lambda d: d["qc"].update(qc_status="fine"), "qc_status"),
            (lambda d: d["qc"].update(qc_status="clean"), "qc_status"),
            (lambda d: d["qc"].update(lens_waves=3), "lens_waves"),
            (lambda d: d["qc"].update(sweep={"ran": "no"}), "sweep"),
            (lambda d: d["qc"].update(agents=[{"agent": "lens-A", "kind": "skeptic", "wave": 1}]), "agents"),
            (lambda d: d["qc"].update(checks=[{"check": "lint", "status": "odd", "base_rerun": "x"}]), "checks"),
            (lambda d: d["qc"].update(traceability=[{"requirement": "1", "status": "done"}]), "traceability"),
            (lambda d: d.update(triage={"triage_status": "great"}), "triage"),
            (lambda d: d["triage"].update(triage_status="clean"), "triage_status"),
            (lambda d: find(d, "F-2").update(id="X-9"), "id"),
            (lambda d: find(d, "F-2").update(id="B-7"), "id"),
            (lambda d: find(d, "F-2").update(kind="musing"), "kind"),
            (lambda d: find(d, "F-2").update(title=""), "title"),
            (lambda d: find(d, "F-2").update(location="here"), "location"),
            (lambda d: find(d, "F-2").update(found_by="lens-A"), "found_by"),
            (lambda d: find(d, "F-2").update(lens_impact_guess="huge"), "lens_impact_guess"),
            (lambda d: find(d, "F-2").update(marks=["shiny"]), "marks"),
            (lambda d: find(d, "F-2").update(routed_from="qc"), "routed_from"),
            (lambda d: find(d, "F-2").update(rule="R4"), "rule"),
            (lambda d: find(d, "F-2").update(marks=["pre-existing"]), "marks"),
            (lambda d: find(d, "F-2")["check"].update(verdict="maybe"), "verdict"),
            (lambda d: find(d, "F-2")["check"].update(evidence="none"), "evidence"),
            (lambda d: find(d, "F-2").update(triage={"status": "done"}), "triage"),
            (lambda d: find(d, "F-2").update(qc_advice="keep"), "qc_advice"),
            (lambda d: find(d, "F-4").update(qc_advice="drop"), "qc_advice"),
            (lambda d: find(d, "F-4").update(touched_by="F-1"), "touched_by"),
            (lambda d: find(d, "F-4").update(check=find(d, "F-2")["check"]), "check"),
            (lambda d: find(d, "F-5").update(contract_ref={"type": "rumour", "stub_id": None}), "contract_ref"),
            (lambda d: find(d, "F-5").update(stage="qc"), "stage"),
            (lambda d: find(d, "F-6").update(routed_from=None), "routed_from"),
            (lambda d: find(d, "F-2").update(outcome="done"), "outcome"),
            (lambda d: d["items"].append("not an item"), "items"),
            (lambda d: find(d, "F-2")["check"].update(checker=""), "checker"),
            (lambda d: find(d, "F-2")["location"].update(path=5), "location.path"),
            (lambda d: find(d, "F-2")["location"].update(line="x"), "location.line"),
            (lambda d: find(d, "F-2").update(description=None), "description"),
            (lambda d: find(d, "F-2").update(contract_ref={"type": "hash", "stub_id": None}), "contract_ref"),
            (lambda d: find(d, "F-2").update(key=5), "key"),
            (lambda d: d.update(written_at=None), "written_at"),
            (lambda d: d["qc"].update(agents=[None]), "agents"),
            (lambda d: d["qc"].update(checks=["lint"]), "checks"),
            (lambda d: d["qc"]["checks"][0].update(new_failures="x"), "new_failures"),
            (lambda d: d["qc"].update(traceability=["x"]), "traceability"),
        ],
    )
    def test_fr33_shape_problems_are_named(self, findings, mutation, word) -> None:
        errors = findings.validate(_broken(mutation))

        assert any(word in (error["field"] or "") for error in errors), errors

    def test_fr33_rerouted_item_must_have_been_on_the_triage_route(self, findings) -> None:
        def mutate(document):
            item = find(document, "F-8")
            item.update(route="decision", decision_type="unresolved", routed_from="triage",
                        recommendation=find(document, "F-6")["recommendation"])

        assert _has_field(findings.validate(_broken(mutate)), "F-8", "routed_from")

    def test_fr33_document_that_is_not_an_object_is_rejected(self, findings) -> None:
        assert findings.validate([1, 2])[0]["field"] == ""


class TestValidateFile:
    def test_fr33_missing_file_is_invalid(self, findings, tmp_path) -> None:
        result = findings.validate_file(tmp_path / "absent.json")

        assert result["ok"] is False and "cannot read" in result["errors"][0]["message"]

    def test_fr33_malformed_file_is_invalid(self, findings, tmp_path) -> None:
        path = tmp_path / "findings.json"
        path.write_text("{", encoding="utf-8")

        result = findings.validate_file(path)

        assert result["ok"] is False and "not valid JSON" in result["errors"][0]["message"]


class TestValidateFindingsCommand:
    def _run(self, path: Path) -> subprocess.CompletedProcess:
        env = {"PYTHONPATH": str(TEMPLATES_FACTORY_DIR), "PATH": "/usr/bin:/bin"}
        return subprocess.run([sys.executable, "-m", "factory_bookkeeping", "validate_findings", "--path", str(path)],
                              env=env, capture_output=True, text=True, timeout=60)

    def test_R9_T26_fr33_valid_file_exits_0(self, bookkeeping_modules, tmp_path, capsys) -> None:
        path = tmp_path / "findings.json"
        path.write_text(json.dumps(well_formed()), encoding="utf-8")

        rc = bookkeeping_modules.main.main(["validate_findings", "--path", str(path)])

        assert rc == 0
        lines = capsys.readouterr().out.strip().splitlines()
        assert len(lines) == 1 and json.loads(lines[0]) == {"ok": True, "errors": []}

    def test_R9_T27_fr33_invalid_file_exits_1_with_id_field_and_message(self, bookkeeping_modules, tmp_path, capsys) -> None:
        path = tmp_path / "findings.json"
        path.write_text(json.dumps(_broken(lambda d: _rd_conflict(d).update(recommendation=None))), encoding="utf-8")

        rc = bookkeeping_modules.main.main(["validate_findings", "--path", str(path)])

        assert rc == 1
        payload = json.loads(capsys.readouterr().out.strip())
        assert payload["ok"] is False
        assert all({"id", "field", "message"} <= set(error) for error in payload["errors"])

    @pytest.mark.parametrize("text", [None, "{"])
    def test_R9_T28_fr33_missing_or_malformed_file_exits_1_without_a_traceback(self, tmp_path, text) -> None:
        path = tmp_path / "findings.json"
        if text is not None:
            path.write_text(text, encoding="utf-8")

        proc = self._run(path)

        assert proc.returncode == 1
        payload = json.loads(proc.stdout.strip())
        assert payload["ok"] is False and payload["errors"]
        assert "Traceback" not in proc.stderr

    def test_R9_T29_fr33_validation_never_changes_the_file(self, bookkeeping_modules, tmp_path, capsys) -> None:
        path = tmp_path / "findings.json"
        path.write_text(json.dumps(_broken(lambda d: _rd_conflict(d).update(recommendation=None))), encoding="utf-8")
        before = path.read_bytes()

        bookkeeping_modules.main.main(["validate_findings", "--path", str(path)])

        assert path.read_bytes() == before


class TestSchemaDoc:
    def test_R9_T30_fr30_schema_doc_names_every_key_field_and_rule(self) -> None:
        text = (TEMPLATES_FACTORY_DIR / "findings-schema.md").read_text(encoding="utf-8")
        top = ["schema_version", "run_id", "written_at", "stages", "qc", "triage", "items"]
        fields = ["id", "key", "stage", "kind", "title", "location", "description", "found_by", "lens_impact_guess",
                  "check", "rule", "route", "decision_type", "routed_from", "marks", "qc_advice", "touched_by",
                  "contract_ref", "recommendation", "if_unfixed", "triage", "outcome"]
        for name in top + fields:
            assert f"`{name}`" in text, name
        for rule in range(1, 8):
            assert f"R{rule}" in text
