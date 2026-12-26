"""Triage-stage findings writes and triage_outcomes."""

from __future__ import annotations

import copy
import json
import re
from pathlib import Path

import pytest

from tests.findings_fixtures import good_merged, qc_input, rec

RUN_ID = "run-0001"
ISO = re.compile(r"^\d{4}-\d{2}-\d{2}T")
SELF_CHECK_AGENTS = [{"agent": f"self-check lens {letter}", "kind": "lens", "wave": 1, "reported": 1} for letter in "ABCD"]


@pytest.fixture
def run(bookkeeping_modules, fake_cfab) -> Path:
    bookkeeping_modules.state.write_run_state(
        RUN_ID, status="running", phase="triaging", project_name="inventory", project_root="/work/inventory",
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


def _qc_write(mods, capsys, tmp_path, payload: dict) -> dict:
    _, result = _cli(mods, capsys, ["write_findings", "--run-id", RUN_ID, "--stage", "qc",
                                    "--input", str(_file(tmp_path, payload, "qc-input.json"))])
    assert result["ok"] is True, result
    return result


def _triage_write(mods, capsys, tmp_path, payload: dict) -> dict:
    _, result = _cli(mods, capsys, ["write_findings", "--run-id", RUN_ID, "--stage", "triage",
                                    "--input", str(_file(tmp_path, payload, "triage-input.json"))])
    return result


def _outcomes(mods, capsys, tmp_path, items, recommendations=()) -> tuple[int, dict]:
    payload = {"items": items, "unresolved_recommendations": list(recommendations)}
    return _cli(mods, capsys, ["triage_outcomes", "--run-id", RUN_ID,
                               "--input", str(_file(tmp_path, payload, "outcomes.json"))])


def _doc(run: Path) -> dict:
    return json.loads((run / "findings.json").read_text(encoding="utf-8"))


def _item(document: dict, item_id: str) -> dict:
    return next(entry for entry in document["items"] if entry["id"] == item_id)


def _status(item_id: str, status: str, note: str = "", commits=()) -> dict:
    return {"id": item_id, "status": status, "commits": list(commits), "note": note}


def _add_contract_item(run: Path) -> None:
    document = _doc(run)
    document["items"].append({
        "id": "F-9", "key": "C-1", "stage": "contract", "kind": "contract", "title": "Dispute on R2-T3",
        "location": {"path": None, "line": None, "end_line": None}, "description": "d", "found_by": [],
        "lens_impact_guess": None, "check": None, "rule": "contract", "route": "decision", "decision_type": "contract",
        "routed_from": None, "marks": [], "contract_ref": {"type": "dispute", "stub_id": "R2-T3"},
        "recommendation": rec("contract", "accept", "contract-checker", by="contract checker C-1"),
        "if_unfixed": None, "triage": None, "outcome": None,
    })
    document["stages"]["contract"] = document["written_at"]
    (run / "findings.json").write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")


def _unresolved_rec(item_id: str, action: str) -> dict:
    return {"id": item_id, "recommendation": rec("unresolved", action, "unresolved-checker", by=f"unresolved checker {item_id}")}


QC_THREE = qc_input(merged_items=[
    good_merged("M-1", "real", "new", "high"),
    good_merged("M-2", "real", "new", "low"),
    good_merged("M-3", "real", "pre-existing", "high"),
])
SELF_CHECK = {"agents": SELF_CHECK_AGENTS, "merged": [good_merged("M-1", "real", "new", "high", found_by=("self-check lens A",))]}


class TestTriageStageWrite:
    def test_R12_T1_fr36_triage_write_adds_items_and_keeps_qc_and_contract_items(self, bookkeeping_modules, run, tmp_path, capsys) -> None:
        _qc_write(bookkeeping_modules, capsys, tmp_path, QC_THREE)
        _add_contract_item(run)
        before = copy.deepcopy(_doc(run)["items"])

        result = _triage_write(bookkeeping_modules, capsys, tmp_path, SELF_CHECK)

        assert result["ok"] is True
        document = _doc(run)
        assert document["items"][: len(before)] == before
        new = [item for item in document["items"] if item["stage"] == "triage"]
        assert len(new) == 1 and new[0]["route"] == "triage"
        assert new[0]["id"] not in {item["id"] for item in before}
        assert ISO.match(document["stages"]["triage"])
        assert new[0]["check"]["checker"] == "self-check checker M-1"

    def test_R12_T2_fr36_cumulative_write_replaces_triage_items_and_adds_final_check_failures(self, bookkeeping_modules, run, tmp_path, capsys) -> None:
        _qc_write(bookkeeping_modules, capsys, tmp_path, QC_THREE)
        _add_contract_item(run)
        _triage_write(bookkeeping_modules, capsys, tmp_path, SELF_CHECK)
        kept = [item for item in _doc(run)["items"] if item["stage"] != "triage"]
        first_id = next(item["id"] for item in _doc(run)["items"] if item["stage"] == "triage")

        result = _triage_write(bookkeeping_modules, capsys, tmp_path, {**SELF_CHECK, "checks": [
            {"check": "unit_tests", "status": "fail", "command": "pytest", "base_rerun": "differs",
             "new_failures": ["tests/test_c.py::test_z"]}]})

        assert result["ok"] is True
        document = _doc(run)
        triage_items = [item for item in document["items"] if item["stage"] == "triage"]
        assert sorted((item["kind"], item["rule"], item["route"]) for item in triage_items) == [
            ("check_failure", "check-new", "triage"), ("finding", "R2", "triage"),
        ]
        assert [item for item in document["items"] if item["stage"] != "triage"] == kept
        ids = [item["id"] for item in document["items"]]
        assert len(ids) == len(set(ids))
        assert next(item for item in triage_items if item["key"] == "M-1")["id"] == first_id

    def test_R12_T3_fr36_triage_write_never_changes_qc_status(self, bookkeeping_modules, run, tmp_path, capsys) -> None:
        _qc_write(bookkeeping_modules, capsys, tmp_path, QC_THREE)
        assert _doc(run)["qc"]["qc_status"] == "warnings"

        _triage_write(bookkeeping_modules, capsys, tmp_path,
                      {"agents": SELF_CHECK_AGENTS, "merged": [good_merged("M-1", "real", "new", "critical")]})

        assert _doc(run)["qc"]["qc_status"] == "warnings"

    def test_fr36_triage_write_needs_an_existing_file(self, bookkeeping_modules, run, tmp_path, capsys) -> None:
        result = _triage_write(bookkeeping_modules, capsys, tmp_path, SELF_CHECK)

        assert result["ok"] is False and not (run / "findings.json").exists()

    def test_fr36_triage_write_rejects_bad_input_and_keeps_the_file(self, bookkeeping_modules, run, tmp_path, capsys) -> None:
        _qc_write(bookkeeping_modules, capsys, tmp_path, QC_THREE)
        before = (run / "findings.json").read_bytes()
        broken = good_merged("M-1", "real", "new", "high")
        del broken["check"]

        result = _triage_write(bookkeeping_modules, capsys, tmp_path, {"agents": SELF_CHECK_AGENTS, "merged": [broken]})

        assert result["ok"] is False
        assert (run / "findings.json").read_bytes() == before

    def test_fr36_unreadable_findings_file_is_rejected(self, bookkeeping_modules, run, tmp_path, capsys) -> None:
        (run / "findings.json").write_text("{", encoding="utf-8")

        result = _triage_write(bookkeeping_modules, capsys, tmp_path, SELF_CHECK)

        assert result["ok"] is False
        assert (run / "findings.json").read_text(encoding="utf-8") == "{"


class TestEdgeInputs:
    def test_fr36_a_non_document_findings_file_is_rejected(self, bookkeeping_modules, run, tmp_path, capsys) -> None:
        (run / "findings.json").write_text("[1]", encoding="utf-8")

        assert _triage_write(bookkeeping_modules, capsys, tmp_path, SELF_CHECK)["ok"] is False

    def test_fr36_unreadable_triage_input_is_rejected(self, bookkeeping_modules, run, tmp_path, capsys) -> None:
        _qc_write(bookkeeping_modules, capsys, tmp_path, QC_THREE)

        _, result = _cli(bookkeeping_modules, capsys, ["write_findings", "--run-id", RUN_ID, "--stage", "triage",
                                                       "--input", str(tmp_path / "absent.json")])

        assert result["ok"] is False

    def test_fr35_unreadable_outcomes_input_is_rejected(self, bookkeeping_modules, run, tmp_path, capsys) -> None:
        _qc_write(bookkeeping_modules, capsys, tmp_path, QC_THREE)

        _, result = _cli(bookkeeping_modules, capsys, ["triage_outcomes", "--run-id", RUN_ID,
                                                       "--input", str(tmp_path / "absent.json")])

        assert result["ok"] is False

    def test_fr35_a_command_crash_is_reported_as_ok_false(self, bookkeeping_modules, run, tmp_path, capsys, monkeypatch) -> None:
        def boom(*_a, **_k):
            raise RuntimeError("synthetic")

        monkeypatch.setattr(bookkeeping_modules.findings, "triage_outcomes", boom)
        monkeypatch.setattr(bookkeeping_modules.findings, "write_triage", boom)

        _, outcomes = _outcomes(bookkeeping_modules, capsys, tmp_path, [])
        write = _triage_write(bookkeeping_modules, capsys, tmp_path, SELF_CHECK)

        assert outcomes["ok"] is False and write["ok"] is False


class TestTriageOutcomes:
    def _qc(self, mods, capsys, tmp_path, *entries, checks=(), traceability=None) -> None:
        _qc_write(mods, capsys, tmp_path, qc_input(merged_items=entries, checks=checks, traceability=traceability))

    def test_R12_T4_fr35_open_r2_finding_becomes_unresolved_with_its_if_unfixed(self, bookkeeping_modules, run, tmp_path, capsys) -> None:
        entry = good_merged("M-1", "real", "new", "high")
        entry["check"]["if_unfixed"] = rec("unresolved", "fix", "checker", by="checker M-1", confidence="medium")
        self._qc(bookkeeping_modules, capsys, tmp_path, entry)

        _, result = _outcomes(bookkeeping_modules, capsys, tmp_path,
                              [_status("F-1", "attempted_unsuccessful", "fix broke the importer")])

        assert result["ok"] is True and result["unresolved"] == ["F-1"]
        item = _item(_doc(run), "F-1")
        assert (item["route"], item["decision_type"], item["routed_from"]) == ("decision", "unresolved", "triage")
        assert item["recommendation"] == item["if_unfixed"]
        assert item["triage"]["status"] == "attempted_unsuccessful"

    def test_R12_T5_ac20_open_check_failure_takes_the_supplied_recommendation(self, bookkeeping_modules, run, tmp_path, capsys) -> None:
        checks = [{"check": "unit_tests", "status": "fail", "command": "pytest", "base_rerun": "differs",
                   "new_failures": ["tests/test_a.py::test_x"], "pre_existing": []}]
        self._qc(bookkeeping_modules, capsys, tmp_path, checks=checks)
        supplied = _unresolved_rec("F-1", "defer")

        _, result = _outcomes(bookkeeping_modules, capsys, tmp_path,
                              [_status("F-1", "needs_decision", "needs a schema migration")], [supplied])

        assert result["ok"] is True
        item = _item(_doc(run), "F-1")
        assert item["key"] == "K-1"
        assert (item["route"], item["decision_type"], item["routed_from"]) == ("decision", "unresolved", "triage")
        assert item["recommendation"] == supplied["recommendation"]

    def test_R12_T6_ac20_open_requirement_gap_takes_the_supplied_recommendation(self, bookkeeping_modules, run, tmp_path, capsys) -> None:
        self._qc(bookkeeping_modules, capsys, tmp_path,
                 traceability=[{"requirement": "3", "status": "partially_met", "evidence": "src/a.py:2",
                                "gaps": ["the export skips archived rows"]}])
        supplied = _unresolved_rec("F-1", "fix")

        _outcomes(bookkeeping_modules, capsys, tmp_path, [_status("F-1", "attempted_unsuccessful")], [supplied])

        item = _item(_doc(run), "F-1")
        assert item["key"] == "G-1"
        assert (item["route"], item["decision_type"], item["routed_from"]) == ("decision", "unresolved", "triage")
        assert item["recommendation"] == supplied["recommendation"]

    def test_R12_T7_fr35_missing_unresolved_recommendation_writes_nothing(self, bookkeeping_modules, run, tmp_path, capsys) -> None:
        checks = [{"check": "unit_tests", "status": "fail", "command": "pytest", "base_rerun": "differs",
                   "new_failures": ["tests/test_a.py::test_x"], "pre_existing": []}]
        self._qc(bookkeeping_modules, capsys, tmp_path, checks=checks)
        before = (run / "findings.json").read_bytes()

        _, result = _outcomes(bookkeeping_modules, capsys, tmp_path, [_status("F-1", "needs_decision")])

        assert result["ok"] is False and "F-1" in json.dumps(result["errors"])
        assert (run / "findings.json").read_bytes() == before

    def test_R12_T8_fr35_fixed_items_stay_on_the_triage_route(self, bookkeeping_modules, run, tmp_path, capsys) -> None:
        self._qc(bookkeeping_modules, capsys, tmp_path, good_merged("M-1", "real", "new", "high"))

        _, result = _outcomes(bookkeeping_modules, capsys, tmp_path,
                              [_status("F-1", "fixed", "guarded the empty batch", ["a1b2c3d"])])

        item = _item(_doc(run), "F-1")
        assert (item["route"], item["decision_type"], item["routed_from"]) == ("triage", None, None)
        assert item["triage"] == {"status": "fixed", "commits": ["a1b2c3d"], "note": "guarded the empty batch"}
        assert result["unresolved"] == []

    def test_R12_T9_fr32_a_finding_always_takes_its_own_if_unfixed(self, bookkeeping_modules, run, tmp_path, capsys) -> None:
        self._qc(bookkeeping_modules, capsys, tmp_path, good_merged("M-1", "real", "new", "high"))

        _outcomes(bookkeeping_modules, capsys, tmp_path, [_status("F-1", "attempted_unsuccessful")],
                  [_unresolved_rec("F-1", "accept")])

        item = _item(_doc(run), "F-1")
        assert item["recommendation"] == item["if_unfixed"]
        assert item["recommendation"]["by_role"] == "checker"

    def test_R12_T10_fr36_triage_block_records_status_and_the_self_check(self, bookkeeping_modules, run, tmp_path, capsys) -> None:
        self._qc(bookkeeping_modules, capsys, tmp_path, good_merged("M-1", "real", "new", "low"))
        _triage_write(bookkeeping_modules, capsys, tmp_path, SELF_CHECK)
        triage_ids = [item["id"] for item in _doc(run)["items"] if item["route"] == "triage"]

        _, result = _outcomes(bookkeeping_modules, capsys, tmp_path, [_status(item_id, "fixed") for item_id in triage_ids])

        triage = _doc(run)["triage"]
        assert triage["triage_status"] == result["triage_status"] == "clean"
        assert triage["self_check"]["ran"] is True
        assert [agent["agent"] for agent in triage["self_check"]["agents"]] == [
            "self-check lens A", "self-check lens B", "self-check lens C", "self-check lens D",
        ]

    def test_R12_T11_fr36_self_check_not_run_without_a_triage_write(self, bookkeeping_modules, run, tmp_path, capsys) -> None:
        self._qc(bookkeeping_modules, capsys, tmp_path, good_merged("M-1", "real", "new", "high"))

        _outcomes(bookkeeping_modules, capsys, tmp_path, [_status("F-1", "fixed")])

        assert _doc(run)["triage"]["self_check"]["ran"] is False

    def test_R12_T12_fr35_triage_status_is_derived_before_rerouting(self, bookkeeping_modules, run, tmp_path, capsys) -> None:
        self._qc(bookkeeping_modules, capsys, tmp_path,
                 good_merged("M-1", "real", "new", "high"), good_merged("M-2", "real", "new", "medium"))

        _, result = _outcomes(bookkeeping_modules, capsys, tmp_path,
                              [_status("F-1", "fixed"), _status("F-2", "attempted_unsuccessful")])

        assert result["triage_status"] == "partial"

    def test_R12_T13_fr36_triage_stage_items_count_in_the_triage_set(self, bookkeeping_modules, run, tmp_path, capsys) -> None:
        self._qc(bookkeeping_modules, capsys, tmp_path, good_merged("M-1", "real", "new", "high"))
        _triage_write(bookkeeping_modules, capsys, tmp_path, SELF_CHECK)
        self_check_id = next(item["id"] for item in _doc(run)["items"] if item["stage"] == "triage")

        _, result = _outcomes(bookkeeping_modules, capsys, tmp_path,
                              [_status("F-1", "fixed"), _status(self_check_id, "attempted_unsuccessful")])

        assert result["triage_status"] == "partial" and result["unresolved"] == [self_check_id]

    def test_R12_T14_fr35_outcomes_never_change_qc_status(self, bookkeeping_modules, run, tmp_path, capsys) -> None:
        self._qc(bookkeeping_modules, capsys, tmp_path, good_merged("M-1", "real", "new", "high"))

        _outcomes(bookkeeping_modules, capsys, tmp_path, [_status("F-1", "fixed")])

        assert _doc(run)["qc"]["qc_status"] == "warnings"

    def test_R12_T15_fr35_items_not_routed_to_triage_are_untouched(self, bookkeeping_modules, run, tmp_path, capsys) -> None:
        self._qc(bookkeeping_modules, capsys, tmp_path,
                 good_merged("M-1", "real", "new", "high"), good_merged("M-2", "real", "new", "low"),
                 good_merged("M-3", "real", "pre-existing", "high"), good_merged("M-4", "real", "rd-required", "high"),
                 good_merged("M-5", "rejected", "new", "high"))
        others = [item for item in _doc(run)["items"] if item["route"] != "triage"]
        assert len(others) == 4

        _outcomes(bookkeeping_modules, capsys, tmp_path, [_status("F-1", "attempted_unsuccessful")])

        assert [item for item in _doc(run)["items"] if item["id"] in {o["id"] for o in others}] == others

    def test_R12_T16_fr35_no_triage_items_is_clean(self, bookkeeping_modules, run, tmp_path, capsys) -> None:
        self._qc(bookkeeping_modules, capsys, tmp_path, good_merged("M-1", "real", "new", "low"))

        _, result = _outcomes(bookkeeping_modules, capsys, tmp_path, [])

        assert result["ok"] is True and result["triage_status"] == "clean" and result["unresolved"] == []

    def test_R12_T17_fr35_a_triage_item_missing_from_the_input_is_not_fixed(self, bookkeeping_modules, run, tmp_path, capsys) -> None:
        self._qc(bookkeeping_modules, capsys, tmp_path, good_merged("M-1", "real", "new", "high"))

        _, result = _outcomes(bookkeeping_modules, capsys, tmp_path, [])

        item = _item(_doc(run), "F-1")
        assert (item["route"], item["decision_type"]) == ("decision", "unresolved")
        assert result["triage_status"] == "unresolved" and result["unresolved"] == ["F-1"]

    def test_R12_T18_fr35_unknown_id_is_rejected(self, bookkeeping_modules, run, tmp_path, capsys) -> None:
        self._qc(bookkeeping_modules, capsys, tmp_path, good_merged("M-1", "real", "new", "high"))
        before = (run / "findings.json").read_bytes()

        _, result = _outcomes(bookkeeping_modules, capsys, tmp_path, [_status("F-99", "fixed")])

        assert result["ok"] is False and "F-99" in json.dumps(result["errors"])
        assert (run / "findings.json").read_bytes() == before

    def test_R12_T19_fr35_unknown_status_is_rejected(self, bookkeeping_modules, run, tmp_path, capsys) -> None:
        self._qc(bookkeeping_modules, capsys, tmp_path, good_merged("M-1", "real", "new", "high"))
        before = (run / "findings.json").read_bytes()

        _, result = _outcomes(bookkeeping_modules, capsys, tmp_path, [_status("F-1", "wontfix")])

        assert result["ok"] is False
        assert (run / "findings.json").read_bytes() == before

    def test_R12_T20_fr35_missing_findings_file_is_rejected(self, bookkeeping_modules, run, tmp_path, capsys) -> None:
        rc, result = _outcomes(bookkeeping_modules, capsys, tmp_path, [])

        assert rc == 0 and result["ok"] is False
        assert not (run / "findings.json").exists()

    def test_R12_T21_fr35_a_repeated_call_gives_the_same_answer(self, bookkeeping_modules, run, tmp_path, capsys) -> None:
        self._qc(bookkeeping_modules, capsys, tmp_path,
                 good_merged("M-1", "real", "new", "high"), good_merged("M-2", "real", "new", "medium"))
        statuses = [_status("F-1", "fixed"), _status("F-2", "attempted_unsuccessful")]
        _outcomes(bookkeeping_modules, capsys, tmp_path, statuses)

        _, result = _outcomes(bookkeeping_modules, capsys, tmp_path, statuses)

        assert result["triage_status"] == "partial" and result["unresolved"] == ["F-2"]
        item = _item(_doc(run), "F-2")
        assert (item["route"], item["decision_type"], item["routed_from"]) == ("decision", "unresolved", "triage")

    def test_fr35_a_later_fixed_report_restores_the_triage_route(self, bookkeeping_modules, run, tmp_path, capsys) -> None:
        self._qc(bookkeeping_modules, capsys, tmp_path, good_merged("M-1", "real", "new", "high"))
        _outcomes(bookkeeping_modules, capsys, tmp_path, [_status("F-1", "attempted_unsuccessful")])

        _outcomes(bookkeeping_modules, capsys, tmp_path, [_status("F-1", "fixed")])

        item = _item(_doc(run), "F-1")
        assert (item["route"], item["decision_type"], item["routed_from"], item["recommendation"]) == ("triage", None, None, None)

    @pytest.mark.parametrize(
        "payload",
        [
            {"items": "F-1"},
            {"items": [{"id": "F-1", "status": "fixed", "commits": "abc"}]},
            {"items": [{"id": "F-1", "status": "fixed", "note": 5}]},
            {"items": [], "unresolved_recommendations": "none"},
            {"items": [], "unresolved_recommendations": [{"id": "F-1"}]},
            {"items": [_status("F-1", "fixed"), _status("F-1", "fixed")]},
            {"items": ["F-1"]},
        ],
    )
    def test_fr35_malformed_outcomes_input_is_rejected(self, bookkeeping_modules, run, tmp_path, capsys, payload) -> None:
        self._qc(bookkeeping_modules, capsys, tmp_path, good_merged("M-1", "real", "new", "high"))
        before = (run / "findings.json").read_bytes()

        _, result = _cli(bookkeeping_modules, capsys, ["triage_outcomes", "--run-id", RUN_ID,
                                                       "--input", str(_file(tmp_path, payload, "bad.json"))])

        assert result["ok"] is False
        assert (run / "findings.json").read_bytes() == before

    def test_fr35_an_id_not_routed_to_triage_is_rejected(self, bookkeeping_modules, run, tmp_path, capsys) -> None:
        self._qc(bookkeeping_modules, capsys, tmp_path, good_merged("M-1", "real", "new", "low"))

        _, result = _outcomes(bookkeeping_modules, capsys, tmp_path, [_status("F-1", "fixed")])

        assert result["ok"] is False and "F-1" in json.dumps(result["errors"])

    def test_fr35_supplied_recommendation_is_validated(self, bookkeeping_modules, run, tmp_path, capsys) -> None:
        checks = [{"check": "lint", "status": "fail", "command": "ruff", "base_rerun": "differs",
                   "new_failures": ["src/a.py:1: E1"], "pre_existing": []}]
        self._qc(bookkeeping_modules, capsys, tmp_path, checks=checks)
        bad = _unresolved_rec("F-1", "fix")
        bad["recommendation"]["by_role"] = "triage"

        _, result = _outcomes(bookkeeping_modules, capsys, tmp_path, [_status("F-1", "needs_decision")], [bad])

        assert result["ok"] is False and "by_role" in json.dumps(result["errors"])


CRASH = {"check": "unit_tests", "status": "crashed", "command": "pytest -q", "new_failures": [], "base_rerun": "differs",
         "pre_existing": []}


class TestCrashedChecks:
    def test_fr28_a_qc_crash_cannot_end_triage_clean_without_a_record(self, bookkeeping_modules, run, tmp_path, capsys) -> None:
        _qc_write(bookkeeping_modules, capsys, tmp_path, qc_input(checks=[CRASH]))

        _, refused = _outcomes(bookkeeping_modules, capsys, tmp_path, [])
        _, result = _outcomes(bookkeeping_modules, capsys, tmp_path, [], [_unresolved_rec("F-1", "fix")])

        assert refused["ok"] is False and "F-1" in json.dumps(refused["errors"])
        assert result["ok"] is True and result["triage_status"] == "unresolved" and result["unresolved"] == ["F-1"]
        item = _item(_doc(run), "F-1")
        assert (item["key"], item["route"], item["routed_from"]) == ("K-1", "decision", "triage")

    def test_fr36_a_final_check_crash_is_routed_to_triage(self, bookkeeping_modules, run, tmp_path, capsys) -> None:
        _qc_write(bookkeeping_modules, capsys, tmp_path, QC_THREE)

        result = _triage_write(bookkeeping_modules, capsys, tmp_path,
                               {**SELF_CHECK, "checks": [{**CRASH, "base_rerun": "not_run"}]})

        assert result["ok"] is True
        crash = next(item for item in _doc(run)["items"] if item["stage"] == "triage" and item["kind"] == "check_failure")
        assert (crash["title"], crash["rule"], crash["route"]) == ("unit_tests: crashed", "check-new", "triage")
