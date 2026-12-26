"""Testing-phase results: the validator, write_test_results and rerun_set."""

from __future__ import annotations

import copy
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from tests.git_helpers import commit_file, git, make_repo

TEMPLATES_FACTORY_DIR = Path(__file__).resolve().parent.parent
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 24


def _rec(action: str = "fix", *, actions=("fix", "amend", "defer"), by_role: str = "dispute-checker",
         confidence: str = "high", **overrides) -> dict:
    recommendation = {
        "action": action,
        "confidence": confidence,
        "why": "spec says 3 rows",
        "alternatives": [{"action": other, "means": f"{other} instead"} for other in actions if other != action],
        "would_change": "a screenshot of 4 rows",
        "evidence": [{"path": "evidence/M-4/p1-01-grid.png"}],
        "by": "test checker dispute M-4",
        "by_role": by_role,
        "source": "factory",
    }
    recommendation.update(overrides)
    return recommendation


def _failing_rec(action: str = "waive", **overrides) -> dict:
    fields = {"by_role": "failing-case-checker", "by": "test checker failing M-2", **overrides}
    return _rec(action, actions=("fix", "waive", "defer"), **fields)


def _case(case_id: str, result: str, evidence=(), **fields) -> dict:
    case = {
        "id": case_id, "title": f"case {case_id}", "requirements": ["3"], "priority": "P1",
        "human_only": None, "obsolete": False, "result": result, "failure_class": None,
        "fixed_in_round": None, "observed": "as expected", "evidence": list(evidence), "deferred": None,
        "test_repair": None, "item": None, "history": [],
    }
    case.update(fields)
    return case


def _results(cases, items=()) -> dict:
    return {
        "schema_version": 1,
        "run_id": "r1",
        "written_at": "2026-10-23T10:00:00+00:00",
        "track": {"id": "2", "label": "Track 2", "values": {"host": "192.0.2.2"}},
        "status": None,
        "status_reason": None,
        "lock": {"sha256": "ab" * 32, "intact": True, "violations": []},
        "test_paths": ["ui/e2e/"],
        "passes": [],
        "rounds": [],
        "cases": list(cases),
        "items": list(items),
        "counts": {"pass": 0, "fixed": 0, "fail": 0, "flaky": 0, "deferred": 0, "human_only": 0, "obsolete": 0},
    }


def _evidence(factory_dir: Path, rel: str, data: bytes = PNG) -> str:
    target = factory_dir / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)
    return rel


def _valid_document(factory_dir: Path) -> dict:
    login = _evidence(factory_dir, "evidence/M-1/p1-01-login.png")
    return _results([
        _case("M-1", "pass", [login]),
        _case("M-2", "deferred", deferred={"reason": "needs SMS", "human_action": "enter code"}),
    ])


def _write_doc(factory_dir: Path, document: dict, name: str = "e2e-results.json") -> Path:
    path = factory_dir / name
    path.write_text(json.dumps(document, indent=2), encoding="utf-8")
    return path


def _validate(mods, capsys, path: Path) -> tuple[int, dict]:
    rc = mods.main.main(["validate_test_results", "--path", str(path)])
    return rc, json.loads(capsys.readouterr().out.strip().splitlines()[-1])


def _fields(output: dict, case_id: str) -> list[str]:
    return [entry["field"] for entry in output["errors"] if entry["id"] == case_id]


@pytest.fixture
def factory_dir(tmp_path: Path) -> Path:
    folder = tmp_path / "run"
    folder.mkdir()
    return folder


def _dispute_item(recommendation, item_id: str = "T-1") -> dict:
    return {"id": item_id, "kind": "expectation-dispute", "case": "M-4", "title": "t", "description": "d",
            "recommendation": recommendation, "outcome": None}


def _failing_item(recommendation, item_id: str = "T-2") -> dict:
    return {"id": item_id, "kind": "failing-case", "case": "M-2", "title": "t", "description": "d",
            "recommendation": recommendation, "outcome": None}


def _with_item(factory_dir: Path, item: dict) -> dict:
    document = _valid_document(factory_dir)
    grid = _evidence(factory_dir, "evidence/M-4/p1-01-grid.png")
    document["cases"].append(_case("M-4", "fail", [grid], failure_class="disputed-expectation", item=item["id"]))
    document["items"].append(item)
    return document


class TestValidateTestResults:
    def test_R16_T1_fr24_valid_results_file_passes_with_exit_0(self, bookkeeping_modules, capsys, factory_dir) -> None:
        path = _write_doc(factory_dir, _valid_document(factory_dir))

        rc, output = _validate(bookkeeping_modules, capsys, path)

        assert rc == 0
        assert output == {"ok": True, "errors": []}

    def test_R16_T2_fr24_invalid_file_exits_1_naming_id_and_field(self, bookkeeping_modules, capsys, factory_dir) -> None:
        document = _valid_document(factory_dir)
        document["cases"][0]["result"] = "passed"
        path = _write_doc(factory_dir, document)

        rc, output = _validate(bookkeeping_modules, capsys, path)

        assert rc == 1
        assert output["ok"] is False
        assert "result" in _fields(output, "M-1")

    def test_R16_T3_ac36_passed_case_without_screenshot_is_rejected(self, bookkeeping_modules, capsys, factory_dir) -> None:
        note = _evidence(factory_dir, "evidence/M-1/p1-01-observation.txt", b"saw it")
        document = _results([_case("M-1", "pass", [note])])

        rc, output = _validate(bookkeeping_modules, capsys, _write_doc(factory_dir, document))

        assert rc == 1
        assert "evidence" in _fields(output, "M-1")

    def test_R16_T4_ac36_failed_and_flaky_cases_also_need_a_screenshot(self, bookkeeping_modules, capsys,
                                                                       factory_dir) -> None:
        note_2 = _evidence(factory_dir, "evidence/M-2/p1-01-observation.txt", b"500")
        note_3 = _evidence(factory_dir, "evidence/M-3/p1-01-observation.txt", b"slow")
        document = _results([
            _case("M-2", "fail", [note_2], failure_class="product-bug"),
            _case("M-3", "flaky", [note_3], failure_class="flaky"),
        ])

        rc, output = _validate(bookkeeping_modules, capsys, _write_doc(factory_dir, document))

        assert rc == 1
        assert "evidence" in _fields(output, "M-2")
        assert "evidence" in _fields(output, "M-3")

    def test_R16_T5_fr54_cases_that_did_not_run_need_no_screenshot(self, bookkeeping_modules, capsys, factory_dir) -> None:
        document = _results([
            _case("M-1", "deferred", deferred={"reason": "needs SMS", "human_action": "enter code"}),
            _case("M-2", "human-only", human_only="needs a hardware key"),
            _case("M-3", "obsolete", obsolete=True),
            _case("M-4", "not-run"),
        ])

        rc, output = _validate(bookkeeping_modules, capsys, _write_doc(factory_dir, document))

        assert (rc, output) == (0, {"ok": True, "errors": []})

    @pytest.mark.parametrize("evidence", ["evidence/../run-state.json", "notes/x.png"])
    def test_R16_T6_fr54_evidence_path_outside_evidence_folder_is_rejected(self, bookkeeping_modules, capsys,
                                                                           factory_dir, evidence) -> None:
        _evidence(factory_dir, "run-state.json", b"{}")
        _evidence(factory_dir, "notes/x.png")
        document = _results([_case("M-1", "pass", [evidence])])

        rc, output = _validate(bookkeeping_modules, capsys, _write_doc(factory_dir, document))

        assert rc == 1
        assert "evidence" in _fields(output, "M-1")

    def test_R16_T7_fr54_absolute_evidence_path_is_rejected(self, bookkeeping_modules, capsys, factory_dir,
                                                            tmp_path) -> None:
        outside = tmp_path / "x.png"
        outside.write_bytes(PNG)
        document = _results([_case("M-1", "pass", [str(outside)])])

        rc, output = _validate(bookkeeping_modules, capsys, _write_doc(factory_dir, document))

        assert rc == 1
        assert "evidence" in _fields(output, "M-1")

    def test_R16_T8_fr54_evidence_path_that_does_not_exist_is_rejected(self, bookkeeping_modules, capsys,
                                                                       factory_dir) -> None:
        document = _results([_case("M-1", "pass", ["evidence/M-1/p1-09-gone.png"])])

        rc, output = _validate(bookkeeping_modules, capsys, _write_doc(factory_dir, document))

        assert rc == 1
        assert "evidence" in _fields(output, "M-1")

    def test_R16_T9_fr24_dispute_without_recommendation_is_rejected(self, bookkeeping_modules, capsys,
                                                                    factory_dir) -> None:
        document = _with_item(factory_dir, _dispute_item(None))

        rc, output = _validate(bookkeeping_modules, capsys, _write_doc(factory_dir, document))

        assert rc == 1
        assert "recommendation" in _fields(output, "T-1")

    def test_R16_T10_fr24_failing_case_without_recommendation_is_rejected(self, bookkeeping_modules, capsys,
                                                                          factory_dir) -> None:
        document = _with_item(factory_dir, _failing_item(None))

        rc, output = _validate(bookkeeping_modules, capsys, _write_doc(factory_dir, document))

        assert rc == 1
        assert "recommendation" in _fields(output, "T-2")

    def test_R16_T11_fr24_valid_dispute_recommendation_is_accepted(self, bookkeeping_modules, capsys,
                                                                   factory_dir) -> None:
        document = _with_item(factory_dir, _dispute_item(_rec()))

        rc, output = _validate(bookkeeping_modules, capsys, _write_doc(factory_dir, document))

        assert (rc, output) == (0, {"ok": True, "errors": []})

    def test_R16_T12_fr24_dispute_recommended_by_the_tester_is_rejected(self, bookkeeping_modules, capsys,
                                                                        factory_dir) -> None:
        document = _with_item(factory_dir, _dispute_item(_rec(by_role="tester")))

        rc, output = _validate(bookkeeping_modules, capsys, _write_doc(factory_dir, document))

        assert rc == 1
        assert "recommendation.by_role" in _fields(output, "T-1")

    def test_R16_T13_fr24_dispute_action_outside_its_set_is_rejected(self, bookkeeping_modules, capsys,
                                                                     factory_dir) -> None:
        recommendation = _rec(alternatives=[{"action": a, "means": "m"} for a in ("fix", "amend", "defer")])
        recommendation["action"] = "waive"
        document = _with_item(factory_dir, _dispute_item(recommendation))

        rc, output = _validate(bookkeeping_modules, capsys, _write_doc(factory_dir, document))

        assert rc == 1
        assert "recommendation.action" in _fields(output, "T-1")

    def test_R16_T14_fr24_alternatives_missing_an_action_are_rejected(self, bookkeeping_modules, capsys,
                                                                      factory_dir) -> None:
        recommendation = _rec(alternatives=[{"action": "amend", "means": "amend the case"}])
        document = _with_item(factory_dir, _dispute_item(recommendation))

        rc, output = _validate(bookkeeping_modules, capsys, _write_doc(factory_dir, document))

        assert rc == 1
        assert "recommendation.alternatives" in _fields(output, "T-1")

    def test_R16_T15_fr24_low_confidence_without_missing_information_is_rejected(self, bookkeeping_modules, capsys,
                                                                                 factory_dir) -> None:
        recommendation = _rec(confidence="low")
        del recommendation["would_change"]
        document = _with_item(factory_dir, _dispute_item(recommendation))

        rc, output = _validate(bookkeeping_modules, capsys, _write_doc(factory_dir, document))

        assert rc == 1
        assert "recommendation.missing_information" in _fields(output, "T-1")

    def test_R16_T16_fr24_failing_case_waive_by_failing_case_checker_is_valid(self, bookkeeping_modules, capsys,
                                                                              factory_dir) -> None:
        document = _with_item(factory_dir, _failing_item(_failing_rec("waive")))
        failing = _evidence(factory_dir, "evidence/M-2/p1-01-error.png")
        document["cases"][1] = _case("M-2", "fail", [failing], failure_class="product-bug", item="T-2")

        rc, output = _validate(bookkeeping_modules, capsys, _write_doc(factory_dir, document))

        assert (rc, output) == (0, {"ok": True, "errors": []})

    def test_R16_T17_fr24_failing_case_recommended_by_another_role_is_rejected(self, bookkeeping_modules, capsys,
                                                                               factory_dir) -> None:
        document = _with_item(factory_dir, _failing_item(_failing_rec("waive", by_role="dispute-checker")))

        rc, output = _validate(bookkeeping_modules, capsys, _write_doc(factory_dir, document))

        assert rc == 1
        assert "recommendation.by_role" in _fields(output, "T-2")

    def test_R16_T18_fr24_failing_case_action_outside_its_set_is_rejected(self, bookkeeping_modules, capsys,
                                                                          factory_dir) -> None:
        recommendation = _failing_rec("waive", alternatives=[
            {"action": a, "means": "m"} for a in ("fix", "waive", "defer")])
        recommendation["action"] = "amend"
        document = _with_item(factory_dir, _failing_item(recommendation))

        rc, output = _validate(bookkeeping_modules, capsys, _write_doc(factory_dir, document))

        assert rc == 1
        assert "recommendation.action" in _fields(output, "T-2")

    def test_R16_T19_fr24_review_generated_source_is_rejected_on_a_test_item(self, bookkeeping_modules, capsys,
                                                                             factory_dir) -> None:
        document = _with_item(factory_dir, _dispute_item(_rec(source="review-generated")))

        rc, output = _validate(bookkeeping_modules, capsys, _write_doc(factory_dir, document))

        assert rc == 1
        assert "recommendation.source" in _fields(output, "T-1")

    def test_R16_T20_fr12_environment_is_never_a_case_failure_class(self, bookkeeping_modules, capsys,
                                                                    factory_dir) -> None:
        shot = _evidence(factory_dir, "evidence/M-2/p1-01-error.png")
        document = _results([_case("M-2", "fail", [shot], failure_class="environment")])

        rc, output = _validate(bookkeeping_modules, capsys, _write_doc(factory_dir, document))

        assert rc == 1
        assert "failure_class" in _fields(output, "M-2")

    @pytest.mark.parametrize("deferred", [None, {"reason": "x"}])
    def test_R16_T21_fr12_deferred_case_needs_reason_and_human_action(self, bookkeeping_modules, capsys,
                                                                      factory_dir, deferred) -> None:
        document = _results([_case("M-3", "deferred", deferred=deferred)])

        rc, output = _validate(bookkeeping_modules, capsys, _write_doc(factory_dir, document))

        assert rc == 1
        assert "deferred" in _fields(output, "M-3")

    def test_R16_T22_fr13_test_repair_verdict_must_be_confirmed_or_rejected(self, bookkeeping_modules, capsys,
                                                                            factory_dir) -> None:
        shot = _evidence(factory_dir, "evidence/M-2/p1-01-error.png")
        repair = {"note": "fixed selector", "commits": ["abc"],
                  "check": {"verdict": "maybe", "by": "test checker repair M-2", "why": "w"}}
        document = _results([_case("M-2", "fail", [shot], failure_class="test-problem", test_repair=repair)])

        rc, output = _validate(bookkeeping_modules, capsys, _write_doc(factory_dir, document))

        assert rc == 1
        assert any(field.startswith("test_repair") for field in _fields(output, "M-2"))

    @pytest.mark.parametrize("content", [None, "{broken"])
    def test_R16_T23_fr24_missing_or_malformed_results_file_exits_1(self, bookkeeping_modules, capsys, factory_dir,
                                                                    content) -> None:
        path = factory_dir / "e2e-results.json"
        if content is not None:
            path.write_text(content, encoding="utf-8")

        rc, output = _validate(bookkeeping_modules, capsys, path)

        assert rc == 1
        assert output["ok"] is False
        assert output["errors"]

    def test_R16_T24_fr23_testing_schema_doc_names_every_documented_key(self) -> None:
        text = (TEMPLATES_FACTORY_DIR / "testing-schema.md").read_text(encoding="utf-8")

        for key in ("schema_version", "run_id", "written_at", "track", "status", "status_reason", "lock",
                    "test_paths", "passes", "rounds", "cases", "items", "counts", "outside_cases"):
            assert f"`{key}`" in text, key
        for name in ("review-reruns.json", "evidence/index.json", "finding_outcomes", "escapes"):
            assert name in text, name
        for verdict in ("pass", "fixed", "failing", "not_run", "n/a"):
            assert f"`{verdict}`" in text, verdict


class TestValidatorExtras:
    def test_fr24_valid_review_reruns_file_passes(self, bookkeeping_modules, capsys, factory_dir) -> None:
        shot = _evidence(factory_dir, "evidence/M-4/r1-01-after.png")
        document = {"schema_version": 1, "run_id": "r1", "reruns": [
            {"rerun": 1, "at": "2026-10-23T10:00:00+00:00", "track": {"id": "1", "label": "Track 1"}, "head": "h2",
             "cases": [{"id": "M-4", "result": "pass", "failure_class": None, "observed": "ok", "evidence": [shot]}]},
        ]}

        rc, output = _validate(bookkeeping_modules, capsys, _write_doc(factory_dir, document, "review-reruns.json"))

        assert (rc, output) == (0, {"ok": True, "errors": []})

    def test_fr24_review_rerun_rejects_a_phase_only_result(self, bookkeeping_modules, capsys, factory_dir) -> None:
        document = {"schema_version": 1, "run_id": "r1", "reruns": [
            {"rerun": 1, "at": "2026-10-23T10:00:00+00:00", "track": None, "head": None,
             "cases": [{"id": "M-4", "result": "human-only", "failure_class": None, "observed": None,
                        "evidence": []}]},
        ]}

        rc, output = _validate(bookkeeping_modules, capsys, _write_doc(factory_dir, document, "review-reruns.json"))

        assert rc == 1
        assert "result" in _fields(output, "M-4")

    def test_fr24_document_level_problems_are_reported(self, bookkeeping_modules, capsys, factory_dir) -> None:
        document = _valid_document(factory_dir)
        document.update(schema_version=2, status="green", lock="intact", counts={"pass": "one"}, rounds=[{"round": 7}])
        del document["test_paths"]
        document["cases"].append(copy.deepcopy(document["cases"][0]))

        rc, output = _validate(bookkeeping_modules, capsys, _write_doc(factory_dir, document))

        assert rc == 1
        fields = {entry["field"] for entry in output["errors"]}
        assert {"schema_version", "status", "lock", "counts", "test_paths", "rounds", "id"} <= fields

    def test_fr24_non_canonical_case_and_item_ids_are_rejected(self, bookkeeping_modules, capsys, factory_dir) -> None:
        document = _with_item(factory_dir, _dispute_item(_rec(), item_id="X-1"))
        document["cases"][0]["id"] = "M-001"

        rc, output = _validate(bookkeeping_modules, capsys, _write_doc(factory_dir, document))

        assert rc == 1
        assert "id" in _fields(output, "M-001")
        assert "id" in _fields(output, "X-1")

    def test_fr24_a_non_object_document_is_invalid(self, bookkeeping_modules, capsys, factory_dir) -> None:
        rc, output = _validate(bookkeeping_modules, capsys, _write_doc(factory_dir, ["not", "an", "object"]))

        assert rc == 1
        assert output["ok"] is False

    def test_fr54_symlinked_evidence_escaping_the_folder_is_rejected(self, bookkeeping_modules, factory_dir,
                                                                tmp_path) -> None:
        outside = tmp_path / "secret.png"
        outside.write_bytes(PNG)
        (factory_dir / "evidence" / "M-1").mkdir(parents=True)
        (factory_dir / "evidence" / "M-1" / "p1-01-link.png").symlink_to(outside)

        problem = bookkeeping_modules.testing.evidence_problem("evidence/M-1/p1-01-link.png", factory_dir)

        assert problem is not None and "outside" in problem

    @pytest.mark.parametrize(("change", "case_id", "field"), [
        ({"evidence": "evidence/M-1/p1-01-login.png"}, "M-1", "evidence"),
        ({"evidence": [7]}, "M-1", "evidence"),
        ({"test_repair": "fixed"}, "M-1", "test_repair"),
        ({"test_repair": {"note": 1, "commits": "abc", "check": {"verdict": "confirmed", "by": "c", "why": "w"}}},
         "M-1", "test_repair.note"),
        ({"test_repair": {"note": "n", "commits": "abc", "check": {"verdict": "confirmed", "by": "c", "why": "w"}}},
         "M-1", "test_repair.commits"),
        ({"test_repair": {"note": "n", "commits": [], "check": None}}, "M-1", "test_repair.check"),
        ({"test_repair": {"note": "n", "commits": [], "check": {"verdict": "confirmed", "by": " ", "why": "w"}}},
         "M-1", "test_repair.check.by"),
        ({"test_repair": {"note": "n", "commits": [], "check": {"verdict": "confirmed", "by": "c", "why": 3}}},
         "M-1", "test_repair.check.why"),
        ({"observed": 5}, "M-1", "observed"),
        ({"requirements": "3"}, "M-1", "requirements"),
        ({"human_only": True}, "M-1", "human_only"),
        ({"obsolete": "no"}, "M-1", "obsolete"),
        ({"fixed_in_round": 4}, "M-1", "fixed_in_round"),
        ({"item": "F-1"}, "M-1", "item"),
        ({"history": {}}, "M-1", "history"),
    ])
    def test_fr24_malformed_case_fields_are_named(self, bookkeeping_modules, factory_dir, change, case_id, field) -> None:
        document = _valid_document(factory_dir)
        document["cases"][0].update(change)

        errors = bookkeeping_modules.testing.validate_results(document, factory_dir)

        assert field in [entry["field"] for entry in errors if entry["id"] == case_id]

    @pytest.mark.parametrize(("change", "field"), [
        ({"status_reason": 3}, "status_reason"),
        ({"track": "2"}, "track"),
        ({"test_paths": "ui/e2e/"}, "test_paths"),
        ({"passes": [{"pass": "1", "stage": "initial"}]}, "passes"),
        ({"cases": {"M-1": {}}}, "cases"),
        ({"cases": ["M-1"]}, "cases"),
        ({"items": [5]}, "items"),
        ({"run_id": ""}, "run_id"),
    ])
    def test_fr24_malformed_document_fields_are_named(self, bookkeeping_modules, factory_dir, change, field) -> None:
        document = _valid_document(factory_dir)
        document.update(change)

        errors = bookkeeping_modules.testing.validate_results(document, factory_dir)

        assert field in [entry["field"] for entry in errors]

    def test_fr24_malformed_items_are_named(self, bookkeeping_modules, factory_dir) -> None:
        bad_kind = _dispute_item(_rec(), item_id="T-1") | {"kind": "question"}
        bad_case = _dispute_item(_rec(), item_id="T-2") | {"case": "case four", "title": 7, "outcome": 1}
        document = _with_item(factory_dir, bad_kind)
        document["items"] += [bad_case, copy.deepcopy(bad_case)]

        errors = bookkeeping_modules.testing.validate_results(document, factory_dir)

        pairs = {(entry["id"], entry["field"]) for entry in errors}
        assert {("T-1", "kind"), ("T-2", "case"), ("T-2", "title"), ("T-2", "outcome"), ("T-2", "id")} <= pairs

    def test_fr24_malformed_reruns_are_named(self, bookkeeping_modules, factory_dir) -> None:
        document = {"schema_version": 1, "run_id": "r1", "reruns": [
            "rerun one", {"rerun": 2, "track": "1", "cases": []},
        ]}

        errors = bookkeeping_modules.testing.validate_results(document, factory_dir)

        assert {"reruns", "reruns.track"} <= {entry["field"] for entry in errors}


RUN_ID = "r1"
SIX_CASES = (
    (1, "P0", "#3", "new", None),
    (2, "P1", "#3, #5", "new", None),
    (3, "P1", "#5", "new", None),
    (4, "P2", "#7", "new", "needs a hardware key"),
    (5, "P2", "#7", "obsolete", None),
    (6, "P2", "#8", "new", None),
)


def _e2e_text(cases=SIX_CASES, *, edited: int | None = None) -> str:
    blocks = ["# Manual Test Suite\n\n## Summary\n\n- **Total cases:** 6\n\n---\n"]
    for number, priority, requirements, status, human_only in cases:
        step = "Open /edited" if number == edited else f"Open /page-{number}"
        block = (f"### Test Case M-{number:03d}: Case {number}\n\n- **Priority:** {priority}\n"
                 f"- **Requirement(s):** {requirements}\n- **Status from QC:** {status}\n"
                 f"- **Steps:**\n  1. {step}\n- **Expected Result:** Page {number} shows\n")
        if human_only:
            block += f"- **Human-only:** yes ({human_only})\n"
        blocks.append(block)
    return "\n".join(blocks)


def _run_dir(cfab: Path) -> Path:
    return cfab / "factory" / "runs" / RUN_ID


def _seed_run(mods, cfab: Path, *, worktree: str = "/nonexistent/worktree", lock: bool = True,
              cases=SIX_CASES) -> Path:
    mods.state.write_run_state(
        RUN_ID, status="running", phase="testing", project_name="demo", project_root="/work/demo",
        worktree_path=worktree, plan_path="/work/plan.md", base_branch="main", dev_branch="dev",
        started_at="2026-10-23T09:00:00+00:00",
    )
    mods.state.update_run_state(RUN_ID, test_track={"id": "2", "label": "Track 2", "values": {"host": "192.0.2.2"}})
    run_dir = _run_dir(cfab)
    (run_dir / "e2e.md").write_text(_e2e_text(cases), encoding="utf-8")
    if lock:
        assert mods.e2e.lock_e2e(RUN_ID)["locked"] is True
    return run_dir


def _shot(run_dir: Path, case_id: str, name: str = "p1-01-expected.png") -> str:
    return _evidence(run_dir, f"evidence/{case_id}/{name}")


def _result(run_dir: Path, case_id: str, result: str, *, shot: str = "p1-01-expected.png", **fields) -> dict:
    entry = {"id": case_id, "result": result, "failure_class": None, "observed": f"{case_id} {result}",
             "evidence": [_shot(run_dir, case_id, shot)] if result in ("pass", "fail", "flaky") else [],
             "deferred": None, "test_repair": None}
    entry.update(fields)
    return entry


def _bug(run_dir: Path, case_id: str, **fields) -> dict:
    return _result(run_dir, case_id, "fail", failure_class="product-bug", **fields)


def _input(cases, *, items=(), head: str = "abc123", **extra) -> dict:
    return {"head": head, "deployed": True, "test_paths": [], "cases": list(cases), "items": list(items), **extra}


def _write(mods, capsys, tmp_path: Path, stage: str, payload: dict, *, review: bool = False,
           name: str = "in.json") -> dict:
    path = tmp_path / name
    path.write_text(json.dumps(payload), encoding="utf-8")
    argv = ["write_test_results", "--run-id", RUN_ID, "--stage", stage, "--input", str(path)]
    if review:
        argv.append("--review")
    assert mods.main.main(argv) == 0
    return json.loads(capsys.readouterr().out.strip().splitlines()[-1])


def _results_doc(run_dir: Path) -> dict:
    return json.loads((run_dir / "e2e-results.json").read_text(encoding="utf-8"))


def _case_of(run_dir: Path, case_id: str) -> dict:
    return next(case for case in _results_doc(run_dir)["cases"] if case["id"] == case_id)


def _six_results(run_dir: Path) -> list[dict]:
    return [
        _result(run_dir, "M-1", "pass"),
        _bug(run_dir, "M-2"),
        _result(run_dir, "M-3", "deferred", deferred={"reason": "needs SMS", "human_action": "enter code"}),
        _result(run_dir, "M-4", "human-only", observed=None),
        _result(run_dir, "M-5", "obsolete", observed=None),
        _result(run_dir, "M-6", "flaky", failure_class="flaky"),
    ]


def _add_round_fix(run_dir: Path, round_number: int = 1, commits=("f1",)) -> None:
    document = _results_doc(run_dir)
    document["rounds"] = [{"round": round_number, "fix_commits": list(commits), "targeted": [], "progress": None,
                           "case_findings": {}, "commit_violations": []}]
    (run_dir / "e2e-results.json").write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")


def _repair(verdict: str) -> dict:
    return {"note": "selector fixed", "commits": ["d1"],
            "check": {"verdict": verdict, "by": "test checker repair M-2", "why": "spec unchanged"}}


def _scope_repo(tmp_path: Path) -> Path:
    repo = make_repo(tmp_path / "repo", files={"src/app.ts": "1\n", "ui/e2e/login.spec.ts": "1\n"})
    commit_file(repo, "src/app.ts", "old\n", "test(e2e): M-9 old")
    git(repo, "checkout", "-q", "-b", "dev")
    return repo


class TestWriteTestResults:
    def test_R17_T1_fr12_initial_pass_writes_every_result_kind(self, bookkeeping_modules, capsys, tmp_path,
                                                               fake_cfab) -> None:
        run_dir = _seed_run(bookkeeping_modules, fake_cfab)

        output = _write(bookkeeping_modules, capsys, tmp_path, "initial", _input(_six_results(run_dir)))

        assert output["ok"] is True, output
        assert output["product_bugs"] == ["M-2"]
        document = _results_doc(run_dir)
        assert {case["id"]: case["result"] for case in document["cases"]} == {
            "M-1": "pass", "M-2": "fail", "M-3": "deferred", "M-4": "human-only", "M-5": "obsolete", "M-6": "flaky"}
        assert document["counts"] == {"pass": 1, "fixed": 0, "fail": 1, "flaky": 1, "deferred": 1, "human_only": 1,
                                      "obsolete": 1}

    def test_R17_T2_fr54_each_write_appends_a_pass_record(self, bookkeeping_modules, capsys, tmp_path,
                                                          fake_cfab) -> None:
        run_dir = _seed_run(bookkeeping_modules, fake_cfab)

        _write(bookkeeping_modules, capsys, tmp_path, "initial", _input(_six_results(run_dir), head="abc123"))

        passes = _results_doc(run_dir)["passes"]
        assert len(passes) == 1
        record = passes[0]
        assert {key: record[key] for key in ("pass", "stage", "kind", "cases", "head", "deployed")} == {
            "pass": 1, "stage": "initial", "kind": "full", "cases": ["M-1", "M-2", "M-3", "M-4", "M-5", "M-6"],
            "head": "abc123", "deployed": True}
        assert record["started_at"] and record["ended_at"]

    def test_R17_T3_fr24_invalid_input_is_refused_and_the_file_is_unchanged(self, bookkeeping_modules, capsys,
                                                                            tmp_path, fake_cfab) -> None:
        run_dir = _seed_run(bookkeeping_modules, fake_cfab)
        _write(bookkeeping_modules, capsys, tmp_path, "initial", _input(_six_results(run_dir)))
        before = (run_dir / "e2e-results.json").read_bytes()
        note = _evidence(run_dir, "evidence/M-1/p2-01-note.txt", b"seen")
        bad = _result(run_dir, "M-1", "pass", evidence=[note])

        output = _write(bookkeeping_modules, capsys, tmp_path, "final", _input([bad]))

        assert output["ok"] is False
        assert any(entry["id"] == "M-1" and entry["field"] == "evidence" for entry in output["errors"])
        assert (run_dir / "e2e-results.json").read_bytes() == before

    def test_R17_T4_fr13_pass_after_fail_without_fix_or_repair_is_unjustified(self, bookkeeping_modules, capsys,
                                                                              tmp_path, fake_cfab) -> None:
        run_dir = _seed_run(bookkeeping_modules, fake_cfab)
        _write(bookkeeping_modules, capsys, tmp_path, "initial", _input(_six_results(run_dir)))
        before = (run_dir / "e2e-results.json").read_bytes()

        output = _write(bookkeeping_modules, capsys, tmp_path, "final",
                        _input([_result(run_dir, "M-2", "pass", shot="p2-01-expected.png")]))

        assert output["ok"] is False
        assert any(entry["id"] == "M-2" and "unjustified_close" in entry["message"] for entry in output["errors"])
        assert (run_dir / "e2e-results.json").read_bytes() == before

    def test_R17_T5_fr13_pass_after_fail_with_confirmed_repair_is_accepted(self, bookkeeping_modules, capsys,
                                                                           tmp_path, fake_cfab) -> None:
        run_dir = _seed_run(bookkeeping_modules, fake_cfab)
        _write(bookkeeping_modules, capsys, tmp_path, "initial", _input(_six_results(run_dir)))

        output = _write(bookkeeping_modules, capsys, tmp_path, "final", _input([
            _result(run_dir, "M-2", "pass", shot="p2-01-expected.png", test_repair=_repair("confirmed"))]))

        assert output["ok"] is True, output
        assert _case_of(run_dir, "M-2")["result"] == "pass"

    def test_R17_T6_fr13_pass_after_fail_with_rejected_repair_is_refused(self, bookkeeping_modules, capsys,
                                                                         tmp_path, fake_cfab) -> None:
        run_dir = _seed_run(bookkeeping_modules, fake_cfab)
        _write(bookkeeping_modules, capsys, tmp_path, "initial", _input(_six_results(run_dir)))

        output = _write(bookkeeping_modules, capsys, tmp_path, "final", _input([
            _result(run_dir, "M-2", "pass", shot="p2-01-expected.png", test_repair=_repair("rejected"))]))

        assert output["ok"] is False
        assert any(entry["id"] == "M-2" and "unjustified_close" in entry["message"] for entry in output["errors"])

    def test_R17_T7_fr13_pass_after_round_fix_is_accepted_and_marks_the_round(self, bookkeeping_modules, capsys,
                                                                              tmp_path, fake_cfab) -> None:
        run_dir = _seed_run(bookkeeping_modules, fake_cfab)
        _write(bookkeeping_modules, capsys, tmp_path, "initial", _input(_six_results(run_dir)))
        _add_round_fix(run_dir)

        output = _write(bookkeeping_modules, capsys, tmp_path, "round-1",
                        _input([_result(run_dir, "M-2", "pass", shot="p2-01-expected.png")]))

        assert output["ok"] is True, output
        case = _case_of(run_dir, "M-2")
        assert (case["result"], case["fixed_in_round"]) == ("pass", 1)
        assert _results_doc(run_dir)["counts"]["fixed"] == 1

    def test_R17_T8_ac7_changed_lock_hash_forces_fail_with_the_violation(self, bookkeeping_modules, capsys,
                                                                         tmp_path, fake_cfab) -> None:
        run_dir = _seed_run(bookkeeping_modules, fake_cfab)
        e2e_path = run_dir / "e2e.md"
        os.chmod(e2e_path, 0o644)
        e2e_path.write_text(_e2e_text(edited=2), encoding="utf-8")

        output = _write(bookkeeping_modules, capsys, tmp_path, "initial", _input([_result(run_dir, "M-2", "pass")]))

        assert output["ok"] is True, output
        document = _results_doc(run_dir)
        assert _case_of(run_dir, "M-2")["result"] == "fail"
        assert document["lock"]["intact"] is False
        assert any(violation["case"] == "M-2" for violation in document["lock"]["violations"])

    def test_R17_T9_fr13_each_new_result_pushes_the_previous_into_history(self, bookkeeping_modules, capsys,
                                                                          tmp_path, fake_cfab) -> None:
        run_dir = _seed_run(bookkeeping_modules, fake_cfab)
        first = _bug(run_dir, "M-2", observed="500 on save")
        _write(bookkeeping_modules, capsys, tmp_path, "initial", _input([first]))
        _add_round_fix(run_dir)

        _write(bookkeeping_modules, capsys, tmp_path, "round-1",
               _input([_result(run_dir, "M-2", "pass", shot="p2-01-expected.png")]))

        assert {"pass": 1, "result": "fail", "failure_class": "product-bug", "observed": "500 on save",
                "evidence": first["evidence"], "method": "manual"} in _case_of(run_dir, "M-2")["history"]

    def test_R17_T10_fr24_item_ids_are_assigned_in_write_order_and_kept(self, bookkeeping_modules, capsys,
                                                                        tmp_path, fake_cfab) -> None:
        run_dir = _seed_run(bookkeeping_modules, fake_cfab)
        dispute = {"kind": "expectation-dispute", "case": "M-1", "title": "grid rows", "description": "d",
                   "recommendation": _rec()}
        disputed = _result(run_dir, "M-1", "fail", failure_class="disputed-expectation")
        _write(bookkeeping_modules, capsys, tmp_path, "initial",
               _input([disputed, _bug(run_dir, "M-2")], items=[dispute]))
        first_item = copy.deepcopy(_results_doc(run_dir)["items"][0])
        failing = {"kind": "failing-case", "case": "M-2", "title": "still failing", "description": "d",
                   "recommendation": _failing_rec("waive")}

        output = _write(bookkeeping_modules, capsys, tmp_path, "end", _input([], items=[failing]))

        assert output["ok"] is True, output
        items = _results_doc(run_dir)["items"]
        assert [(item["id"], item["kind"], item["case"]) for item in items] == [
            ("T-1", "expectation-dispute", "M-1"), ("T-2", "failing-case", "M-2")]
        assert (_case_of(run_dir, "M-1")["item"], _case_of(run_dir, "M-2")["item"]) == ("T-1", "T-2")
        assert items[0] == first_item

    def test_R17_T11_fr23_evidence_index_is_rebuilt_on_every_write(self, bookkeeping_modules, capsys, tmp_path,
                                                                   fake_cfab) -> None:
        run_dir = _seed_run(bookkeeping_modules, fake_cfab)
        login = _evidence(run_dir, "evidence/M-1/p1-01-login.png")
        note = _evidence(run_dir, "evidence/M-1/p1-02-note.txt", b"dashboard shown")

        _write(bookkeeping_modules, capsys, tmp_path, "initial",
               _input([_result(run_dir, "M-1", "pass", evidence=[login, note])]))

        index = json.loads((run_dir / "evidence" / "index.json").read_text(encoding="utf-8"))
        assert (index["schema_version"], index["run_id"]) == (1, RUN_ID)
        by_path = {entry["path"]: entry for entry in index["entries"]}
        png = by_path[login]
        assert (png["kind"], png["pass"], png["source"], png["case"]) == ("screenshot", 1, "factory", "M-1")
        assert png["bytes"] == len(PNG)
        assert png["sha256"] == hashlib.sha256(PNG).hexdigest()
        assert by_path[note]["kind"] in ("observation", "log")

    def test_R17_T12_ac9_tester_commit_outside_test_paths_is_recorded(self, bookkeeping_modules, capsys, tmp_path,
                                                                      fake_cfab) -> None:
        repo = _scope_repo(tmp_path)
        (repo / "ui" / "e2e" / "login.spec.ts").write_text("2\n", encoding="utf-8")
        (repo / "src" / "app.ts").write_text("2\n", encoding="utf-8")
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "--no-verify", "-m", "test(e2e): M-2 fix selector")
        sha = git(repo, "rev-parse", "HEAD")
        run_dir = _seed_run(bookkeeping_modules, fake_cfab, worktree=str(repo))

        output = _write(bookkeeping_modules, capsys, tmp_path, "initial",
                        _input([_result(run_dir, "M-1", "pass")], test_paths=["ui/e2e/"]))

        assert output["ok"] is True, output
        violations = _results_doc(run_dir)["commit_violations"]
        assert [(entry["commit"], entry["paths"]) for entry in violations] == [(sha, ["src/app.ts"])]

    def test_R17_T13_ac9_tester_commit_inside_test_paths_records_nothing(self, bookkeeping_modules, capsys,
                                                                         tmp_path, fake_cfab) -> None:
        repo = _scope_repo(tmp_path)
        commit_file(repo, "ui/e2e/login.spec.ts", "2\n", "test(e2e): M-2 fix selector")
        run_dir = _seed_run(bookkeeping_modules, fake_cfab, worktree=str(repo))

        output = _write(bookkeeping_modules, capsys, tmp_path, "initial",
                        _input([_result(run_dir, "M-1", "pass")], test_paths=["ui/e2e/"]))

        assert output["ok"] is True, output
        assert _results_doc(run_dir)["commit_violations"] == []

    def test_R17_T14_ac9_commits_before_the_merge_base_are_not_inspected(self, bookkeeping_modules, capsys,
                                                                         tmp_path, fake_cfab) -> None:
        repo = _scope_repo(tmp_path)
        old = git(repo, "log", "-1", "--format=%H", "main")
        commit_file(repo, "ui/e2e/login.spec.ts", "2\n", "test(e2e): M-2 fix selector")
        run_dir = _seed_run(bookkeeping_modules, fake_cfab, worktree=str(repo))

        _write(bookkeeping_modules, capsys, tmp_path, "initial",
               _input([_result(run_dir, "M-1", "pass")], test_paths=["ui/e2e/"]))

        assert all(entry["commit"] != old for entry in _results_doc(run_dir)["commit_violations"])

    def test_R17_T15_fr45_review_appends_a_rerun_and_leaves_results_untouched(self, bookkeeping_modules, capsys,
                                                                              tmp_path, fake_cfab) -> None:
        run_dir = _seed_run(bookkeeping_modules, fake_cfab)
        _write(bookkeeping_modules, capsys, tmp_path, "initial", _input(_six_results(run_dir)))
        before = (run_dir / "e2e-results.json").read_bytes()
        after = _evidence(run_dir, "evidence/M-1/r1-01-after.png")

        output = _write(bookkeeping_modules, capsys, tmp_path, "final", {
            "head": "h2", "track": {"id": "1", "label": "Track 1"},
            "cases": [_result(run_dir, "M-1", "pass", evidence=[after])]}, review=True)

        assert output["ok"] is True, output
        reruns = json.loads((run_dir / "review-reruns.json").read_text(encoding="utf-8"))["reruns"]
        assert len(reruns) == 1
        assert (reruns[0]["rerun"], reruns[0]["track"], reruns[0]["head"]) == (1, {"id": "1", "label": "Track 1"}, "h2")
        assert [(case["id"], case["result"]) for case in reruns[0]["cases"]] == [("M-1", "pass")]
        assert (run_dir / "e2e-results.json").read_bytes() == before

    def test_R17_T16_fr45_second_review_rerun_is_numbered_2(self, bookkeeping_modules, capsys, tmp_path,
                                                            fake_cfab) -> None:
        run_dir = _seed_run(bookkeeping_modules, fake_cfab)
        _write(bookkeeping_modules, capsys, tmp_path, "initial", _input(_six_results(run_dir)))
        rerun = {"head": "h2", "track": {"id": "1", "label": "Track 1"},
                 "cases": [_result(run_dir, "M-1", "pass", shot="r1-01-after.png")]}
        _write(bookkeeping_modules, capsys, tmp_path, "final", rerun, review=True)

        _write(bookkeeping_modules, capsys, tmp_path, "final", rerun, review=True)

        reruns = json.loads((run_dir / "review-reruns.json").read_text(encoding="utf-8"))["reruns"]
        assert [entry["rerun"] for entry in reruns] == [1, 2]

    def test_R17_T17_fr13_review_pass_at_the_same_head_is_an_unjustified_close(self, bookkeeping_modules, capsys,
                                                                               tmp_path, fake_cfab) -> None:
        run_dir = _seed_run(bookkeeping_modules, fake_cfab)
        _write(bookkeeping_modules, capsys, tmp_path, "initial", _input([_bug(run_dir, "M-4")], head="h1"))

        output = _write(bookkeeping_modules, capsys, tmp_path, "final", {
            "head": "h1", "track": {"id": "1", "label": "Track 1"},
            "cases": [_result(run_dir, "M-4", "pass", shot="r1-01-after.png")]}, review=True)

        assert output["ok"] is False
        assert any(entry["id"] == "M-4" and "unjustified_close" in entry["message"] for entry in output["errors"])
        assert not (run_dir / "review-reruns.json").exists()

    @pytest.mark.parametrize(("head", "repair"), [("h2", None), ("h1", "confirmed")])
    def test_R17_T18_fr13_review_pass_at_newer_head_or_with_confirmed_repair_is_accepted(
        self, bookkeeping_modules, capsys, tmp_path, fake_cfab, head, repair
    ) -> None:
        run_dir = _seed_run(bookkeeping_modules, fake_cfab)
        _write(bookkeeping_modules, capsys, tmp_path, "initial", _input([_bug(run_dir, "M-4")], head="h1"))
        case = _result(run_dir, "M-4", "pass", shot="r1-01-after.png",
                       test_repair=_repair(repair) if repair else None)

        output = _write(bookkeeping_modules, capsys, tmp_path, "final",
                        {"head": head, "track": {"id": "1", "label": "Track 1"}, "cases": [case]}, review=True)

        assert output["ok"] is True, output

    def test_R17_T19_fr12_concurrent_writes_are_serialised_under_the_lock(self, bookkeeping_modules, fake_cfab,
                                                                          tmp_path) -> None:
        run_dir = _seed_run(bookkeeping_modules, fake_cfab)
        env = {**os.environ, "PYTHONPATH": str(TEMPLATES_FACTORY_DIR), "CFAB_DIR": str(fake_cfab)}
        procs = []
        for case_id in ("M-1", "M-3"):
            path = tmp_path / f"in-{case_id}.json"
            path.write_text(json.dumps(_input([_result(run_dir, case_id, "pass")])), encoding="utf-8")
            procs.append(subprocess.Popen(
                [sys.executable, "-m", "factory_bookkeeping", "write_test_results", "--run-id", RUN_ID,
                 "--stage", "initial", "--input", str(path)],
                env=env, cwd=str(TEMPLATES_FACTORY_DIR), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            ))
        outputs = [json.loads(proc.communicate(timeout=120)[0].strip().splitlines()[-1]) for proc in procs]

        assert all(output["ok"] for output in outputs), outputs
        assert {case["id"] for case in _results_doc(run_dir)["cases"]} == {"M-1", "M-3"}
        check = subprocess.run(
            [sys.executable, "-m", "factory_bookkeeping", "validate_test_results", "--path",
             str(run_dir / "e2e-results.json")],
            env=env, cwd=str(TEMPLATES_FACTORY_DIR), capture_output=True, text=True, timeout=120,
        )
        assert check.returncode == 0, check.stdout

    def test_R17_T20_fr18_round_makes_progress_when_a_product_bug_case_passes(self, bookkeeping_modules, capsys,
                                                                              tmp_path, fake_cfab) -> None:
        run_dir = _seed_run(bookkeeping_modules, fake_cfab)
        _write(bookkeeping_modules, capsys, tmp_path, "initial", _input(_six_results(run_dir)))
        _add_round_fix(run_dir)

        output = _write(bookkeeping_modules, capsys, tmp_path, "round-1",
                        _input([_result(run_dir, "M-2", "pass", shot="p2-01-expected.png")]))

        assert output["progress"] is True
        assert _results_doc(run_dir)["rounds"][0]["progress"] is True

    def test_R17_T21_fr18_round_without_a_product_bug_case_passing_makes_no_progress(
        self, bookkeeping_modules, capsys, tmp_path, fake_cfab
    ) -> None:
        run_dir = _seed_run(bookkeeping_modules, fake_cfab)
        _write(bookkeeping_modules, capsys, tmp_path, "initial", _input(_six_results(run_dir)))
        _add_round_fix(run_dir)

        output = _write(bookkeeping_modules, capsys, tmp_path, "round-1", _input([
            _bug(run_dir, "M-2", shot="p2-01-expected.png"), _result(run_dir, "M-1", "pass", shot="p2-01-expected.png"),
        ]))

        assert output["progress"] is False
        assert _results_doc(run_dir)["rounds"][0]["progress"] is False

    def test_R17_T22_fr19_round_write_records_the_targeted_cases(self, bookkeeping_modules, capsys, tmp_path,
                                                                 fake_cfab) -> None:
        run_dir = _seed_run(bookkeeping_modules, fake_cfab)
        _write(bookkeeping_modules, capsys, tmp_path, "initial", _input(_six_results(run_dir)))

        _write(bookkeeping_modules, capsys, tmp_path, "round-1", _input([
            _result(run_dir, "M-1", "pass", shot="p2-01-expected.png"),
            _bug(run_dir, "M-2", shot="p2-01-expected.png"),
            _result(run_dir, "M-4", "human-only", observed=None),
        ]))

        round_record = _results_doc(run_dir)["rounds"][0]
        assert (round_record["round"], round_record["targeted"]) == (1, ["M-1", "M-2", "M-4"])

    def test_R17_T27_fr19_case_ids_in_inputs_are_normalised(self, bookkeeping_modules, capsys, tmp_path,
                                                            fake_cfab) -> None:
        run_dir = _seed_run(bookkeeping_modules, fake_cfab)
        entry = _result(run_dir, "M-4", "human-only", observed=None)
        entry["id"] = "M-004"

        output = _write(bookkeeping_modules, capsys, tmp_path, "initial", _input([entry]))

        assert output["ok"] is True, output
        assert [case["id"] for case in _results_doc(run_dir)["cases"]] == ["M-4"]
        assert _rerun_set(bookkeeping_modules, capsys, "M-004")["fixed"] == ["M-4"]

    def test_R17_T28_fr20_write_test_results_never_sets_the_verdict(self, bookkeeping_modules, capsys, tmp_path,
                                                                    fake_cfab) -> None:
        run_dir = _seed_run(bookkeeping_modules, fake_cfab)
        _write(bookkeeping_modules, capsys, tmp_path, "initial", _input(_six_results(run_dir)))
        _add_round_fix(run_dir)
        _write(bookkeeping_modules, capsys, tmp_path, "round-1",
               _input([_result(run_dir, "M-2", "pass", shot="p2-01-expected.png")]))
        _write(bookkeeping_modules, capsys, tmp_path, "final",
               _input([_result(run_dir, "M-1", "pass", shot="p3-01-expected.png")]))
        _write(bookkeeping_modules, capsys, tmp_path, "final", {
            "head": "h9", "track": None, "cases": [_result(run_dir, "M-1", "pass", shot="r1-01-after.png")]},
            review=True)

        document = _results_doc(run_dir)
        assert (document["status"], document["status_reason"]) == (None, None)

    def test_R17_T29_fr11_unknown_stage_is_refused(self, bookkeeping_modules, capsys, tmp_path, fake_cfab) -> None:
        run_dir = _seed_run(bookkeeping_modules, fake_cfab)
        _write(bookkeeping_modules, capsys, tmp_path, "initial", _input(_six_results(run_dir)))
        before = (run_dir / "e2e-results.json").read_bytes()
        path = tmp_path / "late.json"
        path.write_text(json.dumps(_input([_result(run_dir, "M-1", "pass")])), encoding="utf-8")

        with pytest.raises(SystemExit) as exit_info:
            bookkeeping_modules.main.main(["write_test_results", "--run-id", RUN_ID, "--stage", "round-4",
                                           "--input", str(path)])

        assert exit_info.value.code == 2
        assert (run_dir / "e2e-results.json").read_bytes() == before


def _errors_named(output: dict, word: str) -> list:
    return sorted(entry["id"] for entry in output["errors"] if word in entry["message"])


class TestClosingAndCoverage:
    def test_fr12_full_pass_missing_a_locked_case_is_refused(self, bookkeeping_modules, capsys, tmp_path,
                                                            fake_cfab) -> None:
        run_dir = _seed_run(bookkeeping_modules, fake_cfab)
        partial = [entry for entry in _six_results(run_dir) if entry["id"] in ("M-1", "M-2", "M-3")]

        output = _write(bookkeeping_modules, capsys, tmp_path, "initial", _input(partial, kind="full"))

        assert output["ok"] is False
        assert _errors_named(output, "incomplete_pass") == ["M-4", "M-6"]
        assert not (run_dir / "e2e-results.json").exists()

    def test_fr12_full_pass_may_leave_out_only_obsolete_cases(self, bookkeeping_modules, capsys, tmp_path,
                                                             fake_cfab) -> None:
        run_dir = _seed_run(bookkeeping_modules, fake_cfab)
        without_obsolete = [entry for entry in _six_results(run_dir) if entry["id"] != "M-5"]

        output = _write(bookkeeping_modules, capsys, tmp_path, "final", _input(without_obsolete, kind="full"))

        assert output["ok"] is True, output

    def test_fr20_finalize_lists_a_locked_case_never_reported_as_not_run(self, bookkeeping_modules, capsys,
                                                                        tmp_path, fake_cfab) -> None:
        run_dir = _seed_run(bookkeeping_modules, fake_cfab)
        _write(bookkeeping_modules, capsys, tmp_path, "initial", _input([_result(run_dir, "M-1", "pass")]))

        settled = bookkeeping_modules.testing.finalize_results(RUN_ID)

        cases = {case["id"]: case for case in _results_doc(run_dir)["cases"]}
        assert sorted(cases) == ["M-1", "M-2", "M-3", "M-4", "M-6"]
        assert {cases[case_id]["result"] for case_id in ("M-2", "M-3", "M-4", "M-6")} == {"not-run"}
        assert cases["M-2"]["observed"] == "never reported by the tester"
        assert "**M-2** Case 2" in (run_dir / "test-report.md").read_text(encoding="utf-8")
        assert (settled["test_status"], settled["test_status_reason"]) == (
            "not_run", "locked cases not run at initial: M-2, M-3, M-4, M-6")

    def test_fr20_a_final_pass_that_skips_a_locked_case_cannot_end_pass(self, bookkeeping_modules, capsys,
                                                                        tmp_path, fake_cfab) -> None:
        run_dir = _seed_run(bookkeeping_modules, fake_cfab)
        _write(bookkeeping_modules, capsys, tmp_path, "initial", _input(_six_results(run_dir), kind="full"))
        _add_round_fix(run_dir)
        _write(bookkeeping_modules, capsys, tmp_path, "round-1",
               _input([_result(run_dir, "M-2", "pass", shot="p2-01-expected.png")]))
        partial = [_result(run_dir, case_id, "pass", shot="p3-01-expected.png") for case_id in ("M-1", "M-2")]

        output = _write(bookkeeping_modules, capsys, tmp_path, "final", _input(partial))
        settled = bookkeeping_modules.testing.finalize_results(RUN_ID)

        assert output["ok"] is True, output
        assert _results_doc(run_dir)["passes"][-1]["kind"] == "targeted"
        assert (settled["test_status"], settled["test_status_reason"]) == (
            "not_run", "locked cases not run at final: M-3, M-4, M-6")

    def test_fr20_a_final_pass_covering_every_locked_case_keeps_its_verdict(self, bookkeeping_modules, capsys,
                                                                           tmp_path, fake_cfab) -> None:
        run_dir = _seed_run(bookkeeping_modules, fake_cfab)
        _write(bookkeeping_modules, capsys, tmp_path, "initial", _input(_six_results(run_dir), kind="full"))
        _add_round_fix(run_dir)
        final = [_result(run_dir, "M-2", "pass", shot="p2-01-expected.png")] + [
            entry for entry in _six_results(run_dir) if entry["id"] not in ("M-2", "M-5")]

        _write(bookkeeping_modules, capsys, tmp_path, "final", _input(final))
        settled = bookkeeping_modules.testing.finalize_results(RUN_ID)

        assert _results_doc(run_dir)["passes"][-1]["kind"] == "full"
        assert settled["test_status"] == "fixed"

    @pytest.mark.parametrize("result", ["not-run", "deferred", "flaky", "human-only", "obsolete"])
    def test_fr13_a_failing_case_cannot_be_relabelled_without_a_fix(self, bookkeeping_modules, capsys, tmp_path,
                                                                   fake_cfab, result) -> None:
        run_dir = _seed_run(bookkeeping_modules, fake_cfab)
        _write(bookkeeping_modules, capsys, tmp_path, "initial", _input([_bug(run_dir, "M-2")]))
        before = (run_dir / "e2e-results.json").read_bytes()
        relabelled = _result(run_dir, "M-2", result, shot="p2-01-expected.png", failure_class=None,
                             deferred={"reason": "r", "human_action": "h"} if result == "deferred" else None)

        output = _write(bookkeeping_modules, capsys, tmp_path, "final", _input([relabelled]))

        assert output["ok"] is False
        assert "M-2" in _errors_named(output, "unjustified_close")
        assert (run_dir / "e2e-results.json").read_bytes() == before

    def test_fr13_a_failing_case_may_become_flaky_after_a_fix_round(self, bookkeeping_modules, capsys, tmp_path,
                                                                   fake_cfab) -> None:
        run_dir = _seed_run(bookkeeping_modules, fake_cfab)
        _write(bookkeeping_modules, capsys, tmp_path, "initial", _input([_bug(run_dir, "M-2")]))
        _add_round_fix(run_dir)

        output = _write(bookkeeping_modules, capsys, tmp_path, "round-1", _input([
            _result(run_dir, "M-2", "flaky", shot="p2-01-expected.png", failure_class="flaky")]))

        assert output["ok"] is True, output
        assert _case_of(run_dir, "M-2")["fixed_in_round"] is None

    @pytest.mark.parametrize(("case_id", "result"), [("M-1", "obsolete"), ("M-2", "human-only")])
    def test_fr55_obsolete_and_human_only_results_must_match_the_lock(self, bookkeeping_modules, capsys, tmp_path,
                                                                     fake_cfab, case_id, result) -> None:
        run_dir = _seed_run(bookkeeping_modules, fake_cfab)

        output = _write(bookkeeping_modules, capsys, tmp_path, "initial",
                        _input([_result(run_dir, case_id, result, observed=None)]))

        assert output["ok"] is False
        assert _errors_named(output, "flag_mismatch") == [case_id]

    def test_fr12_a_case_id_outside_e2e_md_is_refused(self, bookkeeping_modules, capsys, tmp_path,
                                                      fake_cfab) -> None:
        run_dir = _seed_run(bookkeeping_modules, fake_cfab)
        item = {"kind": "expectation-dispute", "case": "M-41", "title": "t", "description": "d",
                "recommendation": _rec(by="test checker dispute M-41")}

        output = _write(bookkeeping_modules, capsys, tmp_path, "initial",
                        _input([_result(run_dir, "M-14", "pass")], items=[item]))
        review = _write(bookkeeping_modules, capsys, tmp_path, "final",
                        {"head": "h2", "cases": [_result(run_dir, "M-14", "pass", shot="r1-01-after.png")]},
                        review=True)

        assert output["ok"] is False
        assert _errors_named(output, "unknown_case") == ["M-14", "M-41"]
        assert not (run_dir / "e2e-results.json").exists()
        assert review["ok"] is False
        assert _errors_named(review, "unknown_case") == ["M-14"]

    def test_fr13_review_pass_after_a_fail_with_no_recorded_head_is_unjustified(
        self, bookkeeping_modules, capsys, tmp_path, fake_cfab
    ) -> None:
        run_dir = _seed_run(bookkeeping_modules, fake_cfab)
        _write(bookkeeping_modules, capsys, tmp_path, "initial", _input([_bug(run_dir, "M-4")], head=None))

        output = _write(bookkeeping_modules, capsys, tmp_path, "final", {
            "head": "h9", "cases": [_result(run_dir, "M-4", "pass", shot="r1-01-after.png")]}, review=True)

        assert output["ok"] is False
        assert _errors_named(output, "unjustified_close") == ["M-4"]

    def test_fr13_review_pass_needs_a_dev_branch_commit_not_the_rerun_testers_own(
        self, bookkeeping_modules, capsys, tmp_path, fake_cfab
    ) -> None:
        repo = make_repo(tmp_path / "repo", files={"src/app.ts": "1\n"})
        git(repo, "checkout", "-q", "-b", "dev")
        failed_at = commit_file(repo, "src/app.ts", "2\n", "feat: the change under test")
        review = tmp_path / "review"
        git(repo, "worktree", "add", "-q", "--detach", str(review), "dev")
        tester_head = commit_file(review, "ui/e2e/login.spec.ts", "spec\n", "test(e2e): M-4 repair the spec")
        run_dir = _seed_run(bookkeeping_modules, fake_cfab)
        bookkeeping_modules.state.update_run_state(RUN_ID, project_root=str(repo), dev_branch="dev")
        _write(bookkeeping_modules, capsys, tmp_path, "initial", _input([_bug(run_dir, "M-4")], head=failed_at))
        rerun = {"head": tester_head, "cases": [_result(run_dir, "M-4", "pass", shot="r1-01-after.png")]}

        refused = _write(bookkeeping_modules, capsys, tmp_path, "final", rerun, review=True)
        commit_file(repo, "src/app.ts", "3\n", "fix: the bug the case found")
        accepted = _write(bookkeeping_modules, capsys, tmp_path, "final", rerun, review=True)

        assert refused["ok"] is False
        assert _errors_named(refused, "unjustified_close") == ["M-4"]
        assert accepted["ok"] is True, accepted

    @pytest.mark.parametrize("failed_head", ["HEAD", "dev", "--all"])
    def test_fr13_a_failing_head_that_is_not_a_commit_id_never_counts_as_fixed(
        self, bookkeeping_modules, tmp_path, failed_head
    ) -> None:
        repo = make_repo(tmp_path / "repo", files={"src/app.ts": "1\n"})
        git(repo, "checkout", "-q", "-b", "dev")
        commit_file(repo, "src/app.ts", "2\n", "feat: the change under test")
        run_state = {"project_root": str(repo), "dev_branch": "dev"}

        assert bookkeeping_modules.testing._dev_commit_since(run_state, failed_head, "h9") is False


class TestRunStateProgress:
    def test_sc3_fr82_a_deployed_pass_records_last_deploy_head_and_rounds_used(self, bookkeeping_modules, capsys,
                                                                              tmp_path, fake_cfab) -> None:
        run_dir = _seed_run(bookkeeping_modules, fake_cfab)
        _write(bookkeeping_modules, capsys, tmp_path, "initial", _input([_bug(run_dir, "M-2")], head="d1"))
        _write(bookkeeping_modules, capsys, tmp_path, "round-1",
               _input([_bug(run_dir, "M-2", shot="p2-01-expected.png")], head="d2", deployed=False))

        testing = bookkeeping_modules.state.read_run_state(RUN_ID)["testing"]

        assert testing["last_deploy_head"] == "d1"
        assert testing["rounds_used"] == 1
        assert testing["e2e_lock"]["cases"]

    def test_sc3_fr18_recording_a_fix_round_updates_rounds_used(self, bookkeeping_modules, capsys, tmp_path,
                                                               fake_cfab) -> None:
        run_dir = _seed_run(bookkeeping_modules, fake_cfab)
        _write(bookkeeping_modules, capsys, tmp_path, "initial", _input([_bug(run_dir, "M-2")]))
        outcomes = tmp_path / "round.json"
        outcomes.write_text(json.dumps({"items": [], "cases": [{"case": "M-2", "commits": ["f1"]}]}), encoding="utf-8")

        bookkeeping_modules.testing.record_round_outcomes(RUN_ID, 1, outcomes)
        bookkeeping_modules.testing.record_round_outcomes(RUN_ID, 2, outcomes)

        assert bookkeeping_modules.state.read_run_state(RUN_ID)["testing"]["rounds_used"] == 2


def _outside(run_dir: Path, *, title: str = "Stale total after a discount", description: str = "The cart shows the old total",
             case: str | None = "M-002", shot: str = "evidence/M-2/p1-07-outside-stale-total.png") -> dict:
    return {"title": title, "description": description, "case": case, "evidence": [_evidence(run_dir, shot)]}


class TestOutsideCases:
    def test_a_problem_seen_outside_the_cases_is_recorded_and_reported(self, bookkeeping_modules, capsys, tmp_path,
                                                                       fake_cfab) -> None:
        run_dir = _seed_run(bookkeeping_modules, fake_cfab)

        output = _write(bookkeeping_modules, capsys, tmp_path, "initial",
                        _input(_six_results(run_dir), outside_cases=[_outside(run_dir)]))

        assert output["ok"] is True, output
        assert output["outside_cases"] == ["Stale total after a discount"]
        assert _results_doc(run_dir)["outside_cases"] == [{
            "title": "Stale total after a discount", "description": "The cart shows the old total", "case": "M-2",
            "evidence": ["evidence/M-2/p1-07-outside-stale-total.png"], "stage": "initial"}]
        report = bookkeeping_modules.testing.render_test_report(_results_doc(run_dir))
        assert ("## Seen outside the cases\n\n- **Stale total after a discount** (stage initial, while running M-2)\n"
                "  - The cart shows the old total\n  - Evidence: `evidence/M-2/p1-07-outside-stale-total.png`\n") in report

    def test_reporting_a_problem_again_updates_it_and_keeps_the_stage_it_was_first_seen_at(
            self, bookkeeping_modules, capsys, tmp_path, fake_cfab) -> None:
        run_dir = _seed_run(bookkeeping_modules, fake_cfab)
        _write(bookkeeping_modules, capsys, tmp_path, "initial",
               _input(_six_results(run_dir), outside_cases=[_outside(run_dir)]))

        again = _outside(run_dir, description="Only a reload clears it", case=None,
                         shot="evidence/M-1/p2-01-outside-stale-total.png")
        output = _write(bookkeeping_modules, capsys, tmp_path, "end", _input([], outside_cases=[again]))

        assert output["ok"] is True, output
        [entry] = _results_doc(run_dir)["outside_cases"]
        assert (entry["stage"], entry["case"], entry["description"]) == ("initial", "M-2", "Only a reload clears it")
        assert entry["evidence"] == ["evidence/M-2/p1-07-outside-stale-total.png", "evidence/M-1/p2-01-outside-stale-total.png"]

    def test_evidence_outside_a_case_folder_is_refused_because_recording_would_drop_it(
            self, bookkeeping_modules, capsys, tmp_path, fake_cfab) -> None:
        run_dir = _seed_run(bookkeeping_modules, fake_cfab)

        output = _write(bookkeeping_modules, capsys, tmp_path, "initial", _input(
            _six_results(run_dir), outside_cases=[_outside(run_dir, shot="evidence/outside/p1-01-tab.png")]))

        assert output["ok"] is False
        assert [(error["field"], error["message"]) for error in output["errors"]] == [
            ("outside_cases[0].evidence", "evidence/outside/p1-01-tab.png is not in a case's evidence folder, "
                                          "so it would not be kept")]
        assert not (run_dir / "e2e-results.json").exists()

    def test_an_entry_without_a_title_or_description_is_refused(self, bookkeeping_modules, capsys, tmp_path,
                                                                fake_cfab) -> None:
        run_dir = _seed_run(bookkeeping_modules, fake_cfab)

        output = _write(bookkeeping_modules, capsys, tmp_path, "initial",
                        _input(_six_results(run_dir), outside_cases=[{"title": " ", "evidence": []}]))

        assert output["ok"] is False
        assert {error["field"] for error in output["errors"]} == {"outside_cases[0].title",
                                                                  "outside_cases[0].description"}

    def test_a_review_rerun_carries_no_outside_cases(self, bookkeeping_modules, capsys, tmp_path, fake_cfab) -> None:
        run_dir = _seed_run(bookkeeping_modules, fake_cfab)

        output = _write(bookkeeping_modules, capsys, tmp_path, "final",
                        _input([_result(run_dir, "M-1", "pass")], outside_cases=[_outside(run_dir)]), review=True)

        assert output["ok"] is False
        assert [error["field"] for error in output["errors"]] == ["outside_cases"]


def _rerun_set(mods, capsys, fixed: str) -> dict:
    assert mods.main.main(["rerun_set", "--run-id", RUN_ID, "--fixed", fixed]) == 0
    return json.loads(capsys.readouterr().out.strip().splitlines()[-1])


def _seed_rerun_cases(run_dir: Path) -> None:
    def case(case_id, priority, requirement, result, **fields):
        evidence = [_shot(run_dir, case_id)] if result in ("pass", "fail") else []
        failure = "product-bug" if result == "fail" else None
        return _case(case_id, result, evidence, priority=priority, requirements=[requirement], failure_class=failure,
                     **fields)

    document = _results([
        case("M-1", "P0", "9", "pass"),
        case("M-2", "P2", "5", "fail"),
        case("M-4", "P1", "3", "fail"),
        case("M-7", "P2", "3", "pass"),
        case("M-8", "P1", "8", "pass"),
        case("M-5", "P0", "1", "human-only", human_only="needs a hardware key"),
        case("M-6", "P1", "3", "obsolete", obsolete=True),
    ])
    document["run_id"] = RUN_ID
    (run_dir / "e2e-results.json").write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")


class TestRerunSet:
    def test_R17_T25_ac11_rerun_set_returns_failing_sharing_and_p0_cases_in_order(self, bookkeeping_modules, capsys,
                                                                                  fake_cfab) -> None:
        run_dir = _seed_run(bookkeeping_modules, fake_cfab, lock=False)
        _seed_rerun_cases(run_dir)

        output = _rerun_set(bookkeeping_modules, capsys, "M-4")

        assert output["ok"] is True
        assert output["cases"] == ["M-1", "M-4", "M-2", "M-7"]

    def test_R17_T26_ac11_rerun_set_writes_nothing(self, bookkeeping_modules, capsys, fake_cfab) -> None:
        run_dir = _seed_run(bookkeeping_modules, fake_cfab, lock=False)
        _seed_rerun_cases(run_dir)
        before = {path: (path.read_bytes(), path.stat().st_mtime_ns) for path in run_dir.rglob("*") if path.is_file()}

        _rerun_set(bookkeeping_modules, capsys, "M-4")

        after = {path: (path.read_bytes(), path.stat().st_mtime_ns) for path in run_dir.rglob("*") if path.is_file()}
        assert after == before


class TestWriterEdges:
    @pytest.mark.parametrize(("payload", "field"), [
        (["not", "an", "object"], "input"),
        ({"cases": "M-1"}, "cases"),
        ({"cases": [], "items": "T-1"}, "items"),
        ({"cases": [], "test_paths": "ui/e2e/"}, "test_paths"),
        ({"cases": [], "head": 7}, "head"),
        ({"cases": [], "deployed": "yes"}, "deployed"),
        ({"cases": [], "kind": "partial"}, "kind"),
    ])
    def test_fr12_malformed_tester_input_is_refused(self, bookkeeping_modules, capsys, tmp_path, fake_cfab,
                                               payload, field) -> None:
        _seed_run(bookkeeping_modules, fake_cfab)

        output = _write(bookkeeping_modules, capsys, tmp_path, "initial", payload)

        assert output["ok"] is False
        assert field in [entry["field"] for entry in output["errors"]]
        assert not (_run_dir(fake_cfab) / "e2e-results.json").exists()

    @pytest.mark.parametrize(("payload", "field"), [
        ({"cases": [], "items": [{"kind": "failing-case"}]}, "items"),
        ({"cases": [], "track": "1"}, "track"),
    ])
    def test_fr12_malformed_review_input_is_refused(self, bookkeeping_modules, capsys, tmp_path, fake_cfab,
                                               payload, field) -> None:
        _seed_run(bookkeeping_modules, fake_cfab)

        output = _write(bookkeeping_modules, capsys, tmp_path, "final", payload, review=True)

        assert output["ok"] is False
        assert field in [entry["field"] for entry in output["errors"]]

    def test_fr12_function_level_refusals(self, bookkeeping_modules, fake_cfab, tmp_path) -> None:
        testing = bookkeeping_modules.testing
        _seed_run(bookkeeping_modules, fake_cfab)
        missing = tmp_path / "missing.json"

        assert testing.write_test_results(RUN_ID, "round-4", missing)["errors"][0]["field"] == "stage"
        assert testing.write_test_results("no-such-run", "initial", missing)["errors"][0]["field"] == "run_id"
        assert testing.write_test_results(RUN_ID, "initial", missing)["errors"][0]["field"] == "input"

    def test_fr12_unreadable_results_file_refuses_the_write(self, bookkeeping_modules, capsys, tmp_path,
                                                       fake_cfab) -> None:
        run_dir = _seed_run(bookkeeping_modules, fake_cfab)
        (run_dir / "e2e-results.json").write_text("{broken", encoding="utf-8")

        output = _write(bookkeeping_modules, capsys, tmp_path, "initial", _input([_result(run_dir, "M-1", "pass")]))

        assert output["ok"] is False
        assert output["errors"][0]["field"] == "e2e-results.json"
        assert _rerun_set(bookkeeping_modules, capsys, "M-1")["ok"] is False

    def test_fr45_unreadable_reruns_file_refuses_the_review_write(self, bookkeeping_modules, capsys, tmp_path,
                                                             fake_cfab) -> None:
        run_dir = _seed_run(bookkeeping_modules, fake_cfab)
        (run_dir / "review-reruns.json").write_text("{broken", encoding="utf-8")

        output = _write(bookkeeping_modules, capsys, tmp_path, "final",
                        {"head": "h2", "cases": [_result(run_dir, "M-1", "pass", shot="r1-01-after.png")]},
                        review=True)

        assert output["ok"] is False
        assert output["errors"][0]["field"] == "review-reruns.json"

    def test_fr12_lock_timeout_refuses_the_write(self, bookkeeping_modules, capsys, tmp_path, fake_cfab,
                                            monkeypatch) -> None:
        import contextlib

        run_dir = _seed_run(bookkeeping_modules, fake_cfab)
        monkeypatch.setattr(bookkeeping_modules.testing, "acquire_advisory_lock",
                            lambda target: contextlib.nullcontext(False))

        output = _write(bookkeeping_modules, capsys, tmp_path, "initial", _input([_result(run_dir, "M-1", "pass")]))

        assert output["ok"] is False
        assert "timed out" in output["errors"][0]["message"]

    def test_fr45_a_review_write_holds_the_review_reruns_lock(self, bookkeeping_modules, capsys, tmp_path, fake_cfab,
                                                         monkeypatch) -> None:
        import contextlib

        run_dir = _seed_run(bookkeeping_modules, fake_cfab)
        locked: list[str] = []
        real = bookkeeping_modules.testing.acquire_advisory_lock

        @contextlib.contextmanager
        def watch(target):
            locked.append(Path(target).name)
            with real(target) as acquired:
                yield acquired

        monkeypatch.setattr(bookkeeping_modules.testing, "acquire_advisory_lock", watch)

        output = _write(bookkeeping_modules, capsys, tmp_path, "final",
                        {"head": "h2", "cases": [_result(run_dir, "M-1", "pass", shot="r1-01-after.png")]},
                        review=True)

        assert output["ok"] is True, output
        assert locked == ["e2e-results.json", "review-reruns.json"]

    def test_fr13_review_rerun_of_a_changed_case_is_stored_as_fail(self, bookkeeping_modules, capsys, tmp_path,
                                                              fake_cfab) -> None:
        run_dir = _seed_run(bookkeeping_modules, fake_cfab)
        os.chmod(run_dir / "e2e.md", 0o644)
        (run_dir / "e2e.md").write_text(_e2e_text(edited=1), encoding="utf-8")

        output = _write(bookkeeping_modules, capsys, tmp_path, "final", {
            "head": "h2", "cases": [_result(run_dir, "M-1", "pass", shot="r1-01-after.png", observed=None)]},
            review=True)

        assert output["ok"] is True, output
        case = json.loads((run_dir / "review-reruns.json").read_text(encoding="utf-8"))["reruns"][0]["cases"][0]
        assert case["result"] == "fail" and "lock violation" in case["observed"]
        assert output["failing"] == ["M-1"]

    def test_fr13_unlocked_run_without_e2e_records_no_lock(self, bookkeeping_modules, capsys, tmp_path,
                                                      fake_cfab) -> None:
        run_dir = _seed_run(bookkeeping_modules, fake_cfab, lock=False)
        (run_dir / "e2e.md").unlink()

        output = _write(bookkeeping_modules, capsys, tmp_path, "initial", _input([_result(run_dir, "M-1", "pass")]))

        assert output["ok"] is True, output
        document = _results_doc(run_dir)
        assert document["lock"] == {"sha256": None, "intact": None, "violations": []}
        assert _case_of(run_dir, "M-1")["title"] == ""

    def test_fr23_index_skips_symlinks_non_case_folders_and_reads_unpatterned_names(self, bookkeeping_modules,
                                                                               tmp_path) -> None:
        factory_dir = tmp_path / "run"
        _evidence(factory_dir, "evidence/M-002/screen.png")
        _evidence(factory_dir, "evidence/M-002/r2-01-server-log.txt", b"log line")
        _evidence(factory_dir, "evidence/gallery/x.png")
        (factory_dir / "evidence" / "M-002" / "sub").mkdir()
        (factory_dir / "evidence" / "M-002" / "link.png").symlink_to(factory_dir / "evidence" / "gallery" / "x.png")

        index = bookkeeping_modules.testing.build_evidence_index(RUN_ID, factory_dir)

        assert [(entry["case"], entry["path"], entry["kind"], entry["source"], entry.get("rerun"), entry.get("pass"))
                for entry in index["entries"]] == [
            ("M-2", "evidence/M-002/r2-01-server-log.txt", "log", "review", 2, None),
            ("M-2", "evidence/M-002/screen.png", "screenshot", "factory", None, None),
        ]

    def test_ac9_git_failures_mean_no_commit_violations(self, bookkeeping_modules, tmp_path, monkeypatch) -> None:
        testing = bookkeeping_modules.testing
        not_a_repo = tmp_path / "plain"
        not_a_repo.mkdir()
        run_state = {"worktree_path": str(not_a_repo), "base_branch": "main"}

        assert testing.scoped_commits(run_state, testing.TESTER_PREFIX) == []

        def boom(*args, **kwargs):
            raise OSError("git is missing")

        monkeypatch.setattr(testing.subprocess, "run", boom)
        assert testing.scoped_commits(run_state, testing.TESTER_PREFIX) == []
        assert testing.scoped_commits({}, testing.TESTER_PREFIX) == []

    def test_fr13_a_case_with_no_pass_on_record_still_closes_by_its_first_round(self, bookkeeping_modules) -> None:
        document = {"passes": [], "rounds": [{"round": 1, "fix_commits": ["f1"]}]}

        assert bookkeeping_modules.testing._last_pass(document, "M-1") is None
        assert bookkeeping_modules.testing._fix_round_after(document, None, "round-1") == 1


class TestRoundRecordEdges:
    def _outcomes_file(self, tmp_path: Path, payload) -> Path:
        path = tmp_path / "outcomes.json"
        path.write_text(json.dumps(payload), encoding="utf-8")
        return path

    def test_fr17_round_record_refusals(self, bookkeeping_modules, fake_cfab, tmp_path, monkeypatch) -> None:
        import contextlib

        testing = bookkeeping_modules.testing
        run_dir = _seed_run(bookkeeping_modules, fake_cfab)
        good = self._outcomes_file(tmp_path, {"items": [], "cases": []})

        assert testing.record_round_outcomes(RUN_ID, 4, good)["ok"] is False
        assert testing.record_round_outcomes(RUN_ID, 1, good)["recorded"] is False
        (run_dir / "e2e-results.json").write_text("{broken", encoding="utf-8")
        assert testing.record_round_outcomes(RUN_ID, 1, tmp_path / "missing.json")["ok"] is False
        assert testing.record_round_outcomes(RUN_ID, 1, good)["errors"][0]["field"] == "e2e-results.json"
        document = _results([_case("M-1", "pass", ["evidence/M-1/p1-01-gone.png"])])
        (run_dir / "e2e-results.json").write_text(json.dumps(document), encoding="utf-8")
        assert testing.record_round_outcomes(RUN_ID, 1, good)["errors"][0]["field"] == "evidence"
        monkeypatch.setattr(testing, "acquire_advisory_lock", lambda target: contextlib.nullcontext(False))
        assert "timed out" in testing.record_round_outcomes(RUN_ID, 1, good)["errors"][0]["message"]

    def test_fr17_round_record_failure_leaves_findings_untouched(self, bookkeeping_modules, capsys, fake_cfab,
                                                            tmp_path) -> None:
        run_dir = _seed_run(bookkeeping_modules, fake_cfab)
        (run_dir / "e2e-results.json").write_text("{broken", encoding="utf-8")
        (run_dir / "findings.json").write_text("{}", encoding="utf-8")
        path = self._outcomes_file(tmp_path, {"items": [], "cases": []})

        rc = bookkeeping_modules.main.main(["testing_outcomes", "--run-id", RUN_ID, "--round", "1",
                                            "--input", str(path)])

        output = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
        assert (rc, output["ok"]) == (0, False)
        assert (run_dir / "findings.json").read_text(encoding="utf-8") == "{}"


QC_VERDICTS = ("clean", "warnings", "blockers")
TRIAGE_VERDICTS = ("clean", "partial", "unresolved")
VERDICTS = {"pass", "fixed", "failing", "not_run", "n/a"}


def _round(number: int, commits=(), **fields) -> dict:
    record = {"round": number, "fix_commits": list(commits), "targeted": [], "progress": None, "case_findings": {},
              "commit_violations": []}
    record.update(fields)
    return record


def _derive(mods, cases=(), *, rounds=(), skip=None, reason=None, lock_violations=()) -> tuple:
    run_state = {"status": "running", "phase": "testing"}
    if skip is not None:
        run_state.update(test_status=skip, test_status_reason=reason)
    results = _results(cases)
    results["rounds"] = list(rounds)
    results["lock"]["violations"] = list(lock_violations)
    return mods.testing.derive_test_status(run_state, results)


def _self_check_findings() -> dict:
    return {
        "schema_version": 1, "run_id": RUN_ID, "items": [],
        "testing": {
            "self_checks": [
                {"round": 1, "ran": True, "reason": None, "agents": [{"agent": "fix self-check lens A"}]},
                {"round": 2, "ran": False, "reason": "no findings in the round's delta", "agents": []},
            ],
            "rounds": [],
        },
    }


def _report_results() -> dict:
    results = _results([
        _case("M-1", "pass", ["evidence/M-1/p1-01-ok.png"], observed="list shows"),
        _case("M-2", "fail", ["evidence/M-2/p3-01-save.png"], failure_class="product-bug",
              observed="still 500 on save", item="T-2",
              history=[{"pass": 1, "result": "fail", "failure_class": "product-bug", "observed": "500 on save",
                        "evidence": []},
                       {"pass": 2, "result": "fail", "failure_class": "product-bug", "observed": "timeout on save",
                        "evidence": []}]),
        _case("M-3", "pass", ["evidence/M-3/p2-01-ok.png"], fixed_in_round=1, observed="saved",
              history=[{"pass": 1, "result": "fail", "failure_class": "product-bug", "observed": "crash",
                        "evidence": []}]),
        _case("M-4", "flaky", ["evidence/M-4/p1-01.png"], failure_class="flaky", observed="passed 1 of 3"),
        _case("M-5", "deferred", deferred={"reason": "needs SMS", "human_action": "enter the code"}),
        _case("M-6", "human-only", human_only="judge the colour", observed=None),
        _case("M-7", "fail", ["evidence/M-7/p1-01.png"], failure_class="disputed-expectation", item="T-1"),
    ], items=[
        {"id": "T-1", "kind": "expectation-dispute", "case": "M-7", "title": "three rows or four",
         "description": "d", "recommendation": _rec("amend"), "outcome": None},
        {"id": "T-2", "kind": "failing-case", "case": "M-2", "title": "save still fails", "description": "d",
         "recommendation": _failing_rec("fix"), "outcome": None},
    ])
    results["status"] = "failing"
    results["rounds"] = [_round(1, ["f1"]), _round(2, ["f2", "f3"])]
    return results


class TestDeriveTestStatus:
    def test_R18_T1_fr20_recorded_na_stands(self, bookkeeping_modules) -> None:
        assert _derive(bookkeeping_modules, skip="n/a", reason="not configured") == ("n/a", "not configured")

    def test_R18_T2_fr20_recorded_not_run_stands_over_a_failing_case(self, bookkeeping_modules) -> None:
        verdict = _derive(bookkeeping_modules, [_case("M-2", "fail", failure_class="product-bug")],
                          skip="not_run", reason="skipped at an environment pause")

        assert verdict == ("not_run", "skipped at an environment pause")

    def test_R18_T3_fr20_only_human_only_and_deferred_is_no_runnable_case(self, bookkeeping_modules) -> None:
        cases = [_case("M-1", "human-only", human_only="colour"),
                 _case("M-2", "deferred", deferred={"reason": "sms", "human_action": "code"})]

        assert _derive(bookkeeping_modules, cases) == ("not_run", "no runnable case")

    def test_R18_T4_fr20_only_obsolete_flaky_and_not_run_is_no_runnable_case(self, bookkeeping_modules) -> None:
        cases = [_case("M-1", "obsolete", obsolete=True), _case("M-2", "flaky", failure_class="flaky"),
                 _case("M-3", "not-run")]

        assert _derive(bookkeeping_modules, cases) == ("not_run", "no runnable case")

    def test_R18_T5_ac14_any_final_fail_is_failing(self, bookkeeping_modules) -> None:
        cases = [_case("M-1", "pass"), _case("M-2", "fail", failure_class="product-bug")]

        assert _derive(bookkeeping_modules, cases)[0] == "failing"

    def test_R18_T6_ac14_a_disputed_expectation_alone_is_failing(self, bookkeeping_modules) -> None:
        cases = [_case("M-1", "pass"), _case("M-3", "fail", failure_class="disputed-expectation")]

        assert _derive(bookkeeping_modules, cases)[0] == "failing"

    def test_R18_T7_ac14_a_lock_violation_case_is_failing(self, bookkeeping_modules) -> None:
        note = bookkeeping_modules.testing.LOCK_VIOLATION_NOTE
        cases = [_case("M-1", "pass"), _case("M-2", "fail", observed=f"ok ({note})"), _case("M-3", "pass")]

        verdict = _derive(bookkeeping_modules, cases, lock_violations=[{"case": "M-2", "change": "changed"}])

        assert verdict[0] == "failing"

    def test_R18_T8_ac14_fix_commits_with_every_runnable_case_passing_is_fixed(self, bookkeeping_modules) -> None:
        cases = [_case("M-1", "pass"), _case("M-2", "pass", fixed_in_round=1)]

        assert _derive(bookkeeping_modules, cases, rounds=[_round(1, ["f1"])]) == ("fixed", None)

    def test_R18_T9_ac14_all_passing_with_no_fix_is_pass(self, bookkeeping_modules) -> None:
        cases = [_case("M-1", "pass"), _case("M-2", "pass")]

        assert _derive(bookkeeping_modules, cases, rounds=[_round(1, [])]) == ("pass", None)

    def test_R18_T10_ac14_flaky_deferred_and_human_only_beside_passes_stay_pass(self, bookkeeping_modules) -> None:
        cases = [_case("M-1", "pass"), _case("M-2", "flaky", failure_class="flaky"),
                 _case("M-3", "deferred", deferred={"reason": "sms", "human_action": "code"}),
                 _case("M-4", "human-only", human_only="colour")]

        assert _derive(bookkeeping_modules, cases) == ("pass", None)

    def test_R18_T11_ac14_a_still_failing_case_beats_committed_fixes(self, bookkeeping_modules) -> None:
        cases = [_case("M-1", "pass", fixed_in_round=1), _case("M-2", "fail", failure_class="product-bug")]

        verdict = _derive(bookkeeping_modules, cases, rounds=[_round(1, ["f1"]), _round(2, ["f2"])])

        assert verdict[0] == "failing"

    def test_R18_T12_ac14_the_verdict_set_is_exactly_five_values(self, bookkeeping_modules) -> None:
        mods = bookkeeping_modules
        combos = [
            _derive(mods, skip="n/a", reason="not configured"),
            _derive(mods, [_case("M-2", "fail")], skip="not_run", reason="skipped at launch"),
            _derive(mods, [_case("M-1", "human-only", human_only="x")]),
            _derive(mods, [_case("M-1", "obsolete"), _case("M-2", "flaky"), _case("M-3", "not-run")]),
            _derive(mods, [_case("M-1", "pass"), _case("M-2", "fail")]),
            _derive(mods, [_case("M-1", "fail", failure_class="disputed-expectation")]),
            _derive(mods, [_case("M-1", "pass", fixed_in_round=1)], rounds=[_round(1, ["f1"])]),
            _derive(mods, [_case("M-1", "pass")]),
            _derive(mods, [_case("M-1", "pass"), _case("M-2", "flaky")]),
            _derive(mods, [_case("M-2", "fail")], rounds=[_round(1, ["f1", "f2"])]),
            _derive(mods),
        ]

        assert {verdict for verdict, _ in combos} <= VERDICTS
        assert set(mods.testing.TEST_STATUSES) == VERDICTS
        assert len(mods.testing.TEST_STATUSES) == 5


class TestTestReport:
    def test_R18_T13_fr20_report_opens_with_title_verdict_reason_track_and_rounds(self, bookkeeping_modules) -> None:
        results = _results([_case("M-1", "pass", fixed_in_round=1)])
        results.update(status="fixed", status_reason=None, rounds=[_round(1, ["f1"])])

        report = bookkeeping_modules.testing.render_test_report(results)

        lines = report.splitlines()
        assert lines[0].startswith("# ")
        verdict = lines.index("**Test verdict:** fixed")
        track = next(i for i, line in enumerate(lines) if "Track 2" in line)
        rounds = next(i for i, line in enumerate(lines) if "Rounds used" in line)
        assert 0 < verdict < track < rounds
        assert lines[rounds].endswith("1")
        assert any("Reason" in line for line in lines[verdict:rounds])

    def test_R18_T14_fr20_report_sections_follow_the_documented_order(self, bookkeeping_modules) -> None:
        report = bookkeeping_modules.testing.render_test_report(_report_results(), _self_check_findings())

        headings = ["## Failing cases", "## Fixed cases", "## Passed cases", "## Flaky cases",
                    "## Deferred and human-only cases", "## Disputed expectations", "## Fix rounds"]
        lines = report.splitlines()
        positions = [lines.index(heading) for heading in headings]
        table = next(i for i, line in enumerate(lines) if line.startswith("|"))
        assert positions == sorted(positions)
        assert table < positions[0]

    def test_R18_T15_fr20_report_carries_no_qc_or_triage_verdict_marker(self, bookkeeping_modules,
                                                                        tmp_path) -> None:
        report = bookkeeping_modules.testing.render_test_report(_report_results(), _self_check_findings())
        path = tmp_path / "test-report.md"
        path.write_text(report, encoding="utf-8")

        assert not any(line.startswith("## Verdict:") for line in report.splitlines())
        assert not any(line.startswith("**Overall status:**") for line in report.splitlines())
        reports = bookkeeping_modules.reports
        assert reports.parse_verdict_heading(path, allowed_values=QC_VERDICTS) is None
        assert reports.parse_verdict_heading(path, allowed_values=TRIAGE_VERDICTS) is None

    def test_R18_T16_fr20_fix_rounds_list_commits_and_each_rounds_self_check(self, bookkeeping_modules, capsys,
                                                                             fake_cfab) -> None:
        mods = bookkeeping_modules
        findings_doc = _self_check_findings()
        run_dir = fake_cfab / "factory" / "runs" / RUN_ID
        run_dir.mkdir(parents=True, exist_ok=True)
        (run_dir / "findings.json").write_text(json.dumps(findings_doc), encoding="utf-8")
        printed = {}
        for number in (1, 2):
            assert mods.main.main(["render_findings", "--run-id", RUN_ID, "--section", "testing-self-check",
                                   "--round", str(number)]) == 0
            printed[number] = capsys.readouterr().out.rstrip("\n")

        report = mods.testing.render_test_report(_report_results(), findings_doc)

        rounds = report[report.index("## Fix rounds"):]
        first, second = rounds.split("### Round 2")
        assert "f1" in first and "f2" not in first
        assert "f2" in second and "f3" in second
        assert printed[1] in first
        assert printed[2] in second

    def test_R18_T17_fr20_a_failing_case_lists_what_each_round_tried(self, bookkeeping_modules) -> None:
        report = bookkeeping_modules.testing.render_test_report(_report_results(), _self_check_findings())

        failing = report[report.index("## Failing cases"):report.index("## Fixed cases")]
        entry = failing[failing.index("M-2"):]
        assert "500 on save" in entry
        assert "timeout on save" in entry


class TestTestReportExtras:
    def test_fr20_empty_results_render_none_lines_and_no_round(self, bookkeeping_modules) -> None:
        report = bookkeeping_modules.testing.render_test_report(_results([]))

        assert "- No fix round ran" in report
        assert report.count("- None") == 7
        assert "**Test verdict:** —" in report

    def test_fr20_track_less_run_and_missing_findings_are_reported_plainly(self, bookkeeping_modules) -> None:
        results = _results([_case("M-1", "pass")])
        results.update(track=None, status="pass", rounds=[_round(1, [])])

        report = bookkeeping_modules.testing.render_test_report(results)

        assert "- **Track:** none" in report
        assert "- **Commits:** none" in report
        assert "no findings.json" in report

    def test_fr20_entries_show_fixed_before_and_after_and_dispute_recommendations(self, bookkeeping_modules) -> None:
        report = bookkeeping_modules.testing.render_test_report(_report_results(), _self_check_findings())

        fixed = report[report.index("## Fixed cases"):report.index("## Passed cases")]
        assert "crash" in fixed and "saved" in fixed and "round 1" in fixed
        deferred = report[report.index("## Deferred and human-only cases"):report.index("## Disputed expectations")]
        assert "needs SMS" in deferred and "enter the code" in deferred and "judge the colour" in deferred
        disputes = report[report.index("## Disputed expectations"):report.index("## Fix rounds")]
        assert "T-1" in disputes and "**amend**" in disputes
        failing = report[report.index("## Failing cases"):report.index("## Fixed cases")]
        assert "T-2" in failing and "**fix**" in failing

    def test_fr20_write_test_report_reads_the_run_files(self, bookkeeping_modules, fake_cfab) -> None:
        mods = bookkeeping_modules
        run_dir = fake_cfab / "factory" / "runs" / RUN_ID
        run_dir.mkdir(parents=True, exist_ok=True)
        (run_dir / "e2e-results.json").write_text(json.dumps(_report_results()), encoding="utf-8")
        (run_dir / "findings.json").write_text(json.dumps(_self_check_findings()), encoding="utf-8")

        path = mods.testing.write_test_report(RUN_ID)

        assert path == run_dir / "test-report.md"
        assert "**Test verdict:** failing" in path.read_text(encoding="utf-8")
        (run_dir / "findings.json").write_text("{broken", encoding="utf-8")
        assert "no findings.json" in mods.testing.write_test_report(RUN_ID).read_text(encoding="utf-8")
        (run_dir / "e2e-results.json").unlink()
        assert mods.testing.write_test_report(RUN_ID) is None

    def test_fr20_failing_case_without_item_and_obsolete_case_render(self, bookkeeping_modules) -> None:
        results = _results([_case("M-1", "fail", failure_class="product-bug", observed="boom"),
                            _case("M-2", "obsolete", obsolete=True)])

        report = bookkeeping_modules.testing.render_test_report(results)

        failing = report[report.index("## Failing cases"):report.index("## Fixed cases")]
        assert "boom" in failing and "recommendation" not in failing
        assert "  - obsolete" in report
