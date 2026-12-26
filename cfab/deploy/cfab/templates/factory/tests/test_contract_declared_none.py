"""The stub author is skipped when the RD's Unit Test Plan declares that no unit tests are written."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

RUN_ID = "run-0001"
DECLARATION = "**No unit tests are to be written for this RD.**"


def _rd(tmp_path: Path, plan_body: str, *, tail: str = "") -> Path:
    path = tmp_path / "rd.md"
    path.write_text(f"# RD\n\n## Requirements\n\nThings.\n\n## Unit Test Plan\n\n{plan_body}\n{tail}", encoding="utf-8")
    return path


def _run_state(cfab: Path) -> dict:
    return json.loads((cfab / "factory" / "runs" / RUN_ID / "run-state.json").read_text(encoding="utf-8"))


def _setup_run(mods, tmp_path: Path, rd_path: Path) -> None:
    mods.phases.write_project_json(
        RUN_ID,
        worktree_path=str(tmp_path / "wt"),
        project_name="inventory",
        project_root=str(tmp_path / "repo"),
        plan_path=str(tmp_path / "plan.md"),
        base_branch="main",
        dev_branch="dev-batch-import",
        phase="executing",
        requirement_count=2,
        rd_path=str(rd_path),
    )
    mods.state.write_run_state(
        RUN_ID,
        status="running",
        phase="executing",
        project_name="inventory",
        project_root=str(tmp_path / "repo"),
        worktree_path=str(tmp_path / "wt"),
        plan_path=str(tmp_path / "plan.md"),
        base_branch="main",
        dev_branch="dev-batch-import",
        started_at="2026-01-05T09:00:00+00:00",
    )


def _cli(main, capsys, command: str) -> dict:
    assert main.main([command, "--run-id", RUN_ID]) == 0
    return json.loads(capsys.readouterr().out.strip())


class TestDeclaredNone:
    def test_R2_T1_fr18_detects_the_no_unit_tests_declaration(self, bookkeeping_modules, tmp_path) -> None:
        rd = _rd(tmp_path, DECLARATION)
        assert bookkeeping_modules.contract.rd_has_unit_test_plan(rd) == (False, "no_unit_tests_declared")

    def test_R2_T4_fr18_detects_the_marker_form(self, bookkeeping_modules, tmp_path) -> None:
        rd = _rd(tmp_path, "<!-- unit_tests: none -->")
        assert bookkeeping_modules.contract.rd_has_unit_test_plan(rd) == (False, "no_unit_tests_declared")

    @pytest.mark.parametrize(
        "sentence",
        [
            "No unit tests required for this feature.",
            "no unit tests are needed in this plan",
            "NO UNIT TESTS WILL BE PLANNED FOR THIS RD",
            "No unit tests required for this RD.",
        ],
    )
    def test_R2_T5_fr18_detects_every_accepted_wording(self, bookkeeping_modules, tmp_path, sentence) -> None:
        rd = _rd(tmp_path, sentence)
        assert bookkeeping_modules.contract.rd_has_unit_test_plan(rd) == (False, "no_unit_tests_declared")

    def test_R2_T6_fr18_absent_heading_is_still_no_unit_test_plan(self, bookkeeping_modules, tmp_path) -> None:
        rd = tmp_path / "rd.md"
        rd.write_text("# RD\n\n## Requirements\n\nThings.\n", encoding="utf-8")
        assert bookkeeping_modules.contract.rd_has_unit_test_plan(rd) == (False, "no_unit_test_plan")

    def test_R2_T7_fr18_missing_file_is_still_rd_unreadable(self, bookkeeping_modules, tmp_path) -> None:
        assert bookkeeping_modules.contract.rd_has_unit_test_plan(tmp_path / "absent.md") == (False, "rd_unreadable")

    def test_R2_T14_fr18_reads_through_subheadings_up_to_the_next_section(self, bookkeeping_modules, tmp_path) -> None:
        rd = _rd(tmp_path, f"{DECLARATION}\n\n### Rationale\n\nThe change is documentation only.\n", tail="\n## Notes\n\nNothing.\n")
        assert bookkeeping_modules.contract.rd_has_unit_test_plan(rd) == (False, "no_unit_tests_declared")


class TestRealPlansAreNotSkipped:
    def test_R2_T8_fr18_scenarios_saying_none_for_one_requirement_is_a_plan(self, bookkeeping_modules, tmp_path) -> None:
        rd = _rd(tmp_path, "### Per-Requirement Test Scenarios\n\n- R3: covers import.\n- no unit tests required for R4\n")
        assert bookkeeping_modules.contract.rd_has_unit_test_plan(rd) == (True, None)

    def test_R2_T9_fr18_scenarios_beat_the_full_declaration(self, bookkeeping_modules, tmp_path) -> None:
        rd = _rd(tmp_path, "No unit tests are to be written for this RD.\n\n### Per-Requirement Test Scenarios\n\n- R1: imports a batch.\n")
        assert bookkeeping_modules.contract.rd_has_unit_test_plan(rd) == (True, None)

    def test_R2_T10_fr18_numbered_coverage_policy_is_a_plan(self, bookkeeping_modules, tmp_path) -> None:
        rd = _rd(tmp_path, "### 2. Coverage Policy\n\nNo unit tests are required for this plan's generated fixtures.\n")
        assert bookkeeping_modules.contract.rd_has_unit_test_plan(rd) == (True, None)

    def test_R2_T11_fr18_no_unit_tests_for_generated_files_is_a_plan(self, bookkeeping_modules, tmp_path) -> None:
        rd = _rd(tmp_path, "There are no unit tests for generated files; everything else is covered.")
        assert bookkeeping_modules.contract.rd_has_unit_test_plan(rd) == (True, None)

    def test_R2_T12_fr18_declaration_inside_a_fence_is_ignored(self, bookkeeping_modules, tmp_path) -> None:
        rd = _rd(tmp_path, "```text\nNo unit tests are to be written for this RD.\n<!-- unit_tests: none -->\n```\n")
        assert bookkeeping_modules.contract.rd_has_unit_test_plan(rd) == (True, None)

    def test_R2_T13_fr18_declaration_under_a_later_section_is_ignored(self, bookkeeping_modules, tmp_path) -> None:
        rd = _rd(tmp_path, "### 1. Discovered Context\n\npytest\n", tail="\n## Notes\n\nNo unit tests are to be written for this RD.\n")
        assert bookkeeping_modules.contract.rd_has_unit_test_plan(rd) == (True, None)

    def test_R2_T15_fr18_empty_section_is_a_plan(self, bookkeeping_modules, tmp_path) -> None:
        rd = tmp_path / "rd.md"
        rd.write_text("# RD\n\n## Unit Test Plan\n## Notes\n\nNothing.\n", encoding="utf-8")
        assert bookkeeping_modules.contract.rd_has_unit_test_plan(rd) == (True, None)


class TestContractStatusAndGate:
    def test_R2_T2_fr18_contract_status_answers_execute_for_a_declaring_rd(self, bookkeeping_modules, fake_cfab, tmp_path, capsys) -> None:
        _setup_run(bookkeeping_modules, tmp_path, _rd(tmp_path, DECLARATION))

        payload = _cli(bookkeeping_modules.main, capsys, "contract_status")

        assert payload["applicable"] is False
        assert payload["status"] == "not_applicable"
        assert payload["reason"] == "no_unit_tests_declared"
        assert payload["action"] == "execute"
        record = _run_state(fake_cfab)["test_contract"]
        assert record["status"] == "not_applicable"
        assert record["reason"] == "no_unit_tests_declared"

    def test_R2_T3_fr18_never_authorises_the_stub_author(self, bookkeeping_modules, fake_cfab, tmp_path, capsys) -> None:
        _setup_run(bookkeeping_modules, tmp_path, _rd(tmp_path, DECLARATION))

        answers = [_cli(bookkeeping_modules.main, capsys, "contract_status") for _ in range(2)]

        assert all(answer["action"] != "dispatch_stub_author" for answer in answers)
        assert _run_state(fake_cfab)["test_contract"]["author_attempts"] == 0
        assert not (fake_cfab / "factory" / "runs" / RUN_ID / "test-contract.md").exists()

    def test_R2_T16_fr18_exit_gate_reports_not_applicable_with_the_reason(self, bookkeeping_modules, fake_cfab, tmp_path, capsys) -> None:
        _setup_run(bookkeeping_modules, tmp_path, _rd(tmp_path, DECLARATION))
        _cli(bookkeeping_modules.main, capsys, "contract_status")

        payload = _cli(bookkeeping_modules.main, capsys, "contract_gate")

        assert payload["result"] == "not_applicable"
        assert payload["redispatch"] is False
        gate = _run_state(fake_cfab)["contract_gate"]
        assert gate["result"] == "not_applicable"
        assert gate["reason"] == "no_unit_tests_declared"

    def test_R2_T17_fr18_exit_gate_rederives_the_reason_without_a_record(self, bookkeeping_modules, fake_cfab, tmp_path, capsys) -> None:
        _setup_run(bookkeeping_modules, tmp_path, _rd(tmp_path, DECLARATION))
        assert "test_contract" not in _run_state(fake_cfab)

        _cli(bookkeeping_modules.main, capsys, "contract_gate")

        gate = _run_state(fake_cfab)["contract_gate"]
        assert gate["result"] == "not_applicable"
        assert gate["reason"] == "no_unit_tests_declared"
