"""Test-contract format parsing and the deterministic Unit Test Plan applicability check."""

from __future__ import annotations

import textwrap
from pathlib import Path

import pytest

MARKER = "<!-- test_contract_complete: stub_count=3 -->"

WELL_FORMED = textwrap.dedent(
    """\
    # Test Contract

    ## Requirement 1: Import a batch of inventory items

    ### R1-T1: accepts a well-formed batch and preserves input order

    - **Category**: happy_path

    ```pseudo
    given  a batch of three items with ids 1, 2, 3 and quantities 5, 0, 12
    when   the batch is imported
    then   the result lists ids [1, 2, 3] in that order
    ```

    ### R1-T2: rejects a batch that is not a list

    - **Category**: error_path

    ```pseudo
    given  the batch value is the string "1,2,3"
    when   the batch is imported
    then   the operation fails with a validation error naming the field "batch"
    ```

    **Omitted categories**: must_not_happen — the import has no side effect that could fire wrongly; edge — the batch shapes are covered above.

    ## Requirement 2: Reconcile stock after a partial shipment

    ### R2-T1: keeps the unshipped remainder on the order line

    - **Category**: edge

    ```pseudo
    given  an order line of 10 units and a shipment of 4 units
    when   stock is reconciled
    then   the order line shows 6 units outstanding
    ```

    **Omitted categories**: none

    """
) + MARKER + "\n"


def _parse(bookkeeping_modules, text):
    return bookkeeping_modules.contract.parse_contract(text)


class TestR1ParseContract:
    def test_well_formed_contract(self, bookkeeping_modules) -> None:
        result = _parse(bookkeeping_modules, WELL_FORMED)

        assert result["stub_ids"] == ["R1-T1", "R1-T2", "R2-T1"]
        assert result["stub_count"] == 3
        assert result["marker_stub_count"] == 3
        assert result["complete"] is True
        assert result["category_counts"] == {
            "happy_path": 1,
            "edge": 1,
            "error_path": 1,
            "must_not_happen": 0,
        }
        assert result["duplicate_ids"] == []
        assert result["requirement_numbers"] == [1, 2]

    def test_marker_absent_is_incomplete(self, bookkeeping_modules) -> None:
        result = _parse(bookkeeping_modules, WELL_FORMED.replace(MARKER, ""))

        assert result["complete"] is False
        assert result["marker_stub_count"] is None
        assert result["stub_count"] == 3

    def test_marker_followed_by_content_is_incomplete(self, bookkeeping_modules) -> None:
        result = _parse(bookkeeping_modules, WELL_FORMED + "\n## Requirement 3: Late section\n")

        assert result["complete"] is False

    def test_marker_followed_only_by_whitespace_is_complete(self, bookkeeping_modules) -> None:
        result = _parse(bookkeeping_modules, WELL_FORMED + "\n\n   \t\n")

        assert result["complete"] is True

    def test_marker_count_differing_from_parsed_count_is_reported_not_blocking(
        self, bookkeeping_modules
    ) -> None:
        text = WELL_FORMED.replace("stub_count=3", "stub_count=5")

        result = _parse(bookkeeping_modules, text)

        assert result["complete"] is True
        assert result["marker_stub_count"] == 5
        assert result["stub_count"] == 3

    def test_duplicate_stub_id_listed_once_and_reported(self, bookkeeping_modules) -> None:
        text = WELL_FORMED.replace(
            "### R2-T1: keeps the unshipped remainder", "### R1-T2: keeps the unshipped remainder"
        )

        result = _parse(bookkeeping_modules, text)

        assert result["stub_ids"] == ["R1-T1", "R1-T2"]
        assert result["stub_count"] == 2
        assert result["duplicate_ids"] == ["R1-T2"]

    @pytest.mark.parametrize("bad_id", ["R0-T1", "R1-T0", "R01-T1", "r1-t1", "R1-T01", "R1T1"])
    def test_malformed_ids_are_not_stubs(self, bookkeeping_modules, bad_id: str) -> None:
        text = f"## Requirement 1: X\n\n### {bad_id}: something\n\n- **Category**: edge\n\n{MARKER}\n"

        result = _parse(bookkeeping_modules, text)

        assert result["stub_ids"] == []
        assert result["category_counts"]["edge"] == 0

    def test_heading_inside_fenced_block_does_not_break_later_stubs(
        self, bookkeeping_modules
    ) -> None:
        text = textwrap.dedent(
            """\
            ## Requirement 1: Export the monthly invoice summary

            ### R1-T1: renders the heading verbatim

            - **Category**: happy_path

            ```pseudo
            given  a summary whose body contains the line
            ### R9-T9: not a stub
            then   the line is kept verbatim
            ```

            ### R1-T2: rejects an empty month

            - **Category**: error_path

            ~~~pseudo
            ## Requirement 7: also not a heading
            ~~~

            """
        ) + MARKER

        result = _parse(bookkeeping_modules, text)

        assert result["stub_ids"] == ["R1-T1", "R1-T2"]
        assert result["requirement_numbers"] == [1]
        assert result["category_counts"]["error_path"] == 1

    @pytest.mark.parametrize("text", ["", "\x00\xff\xfe binary \x01\x02", "   \n\n"])
    def test_empty_or_binary_text_yields_empty_result(self, bookkeeping_modules, text: str) -> None:
        result = _parse(bookkeeping_modules, text)

        assert result["stub_ids"] == []
        assert result["stub_count"] == 0
        assert result["complete"] is False

    @pytest.mark.parametrize("value", [None, b"### R1-T1: bytes", 42])
    def test_non_string_input_yields_empty_result(self, bookkeeping_modules, value) -> None:
        result = _parse(bookkeeping_modules, value)

        assert result["stub_ids"] == []
        assert result["complete"] is False

    def test_parse_failure_is_swallowed(self, bookkeeping_modules, monkeypatch) -> None:
        contract = bookkeeping_modules.contract

        def boom(_text):
            raise RuntimeError("synthetic failure")

        monkeypatch.setattr(contract, "strip_fenced_blocks", boom)

        result = contract.parse_contract(WELL_FORMED)

        assert result["stub_ids"] == []
        assert result["complete"] is False


RD_WITH_PLAN = "# RD\n\n## Requirements\n\ntext\n\n## Unit Test Plan\n\n### 1. Context\n"


def _write(tmp_path: Path, text: str, name: str = "rd.md") -> Path:
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return path


class TestR1UnitTestPlanApplicability:
    def test_heading_present(self, bookkeeping_modules, tmp_path: Path) -> None:
        contract = bookkeeping_modules.contract
        assert contract.rd_has_unit_test_plan(_write(tmp_path, RD_WITH_PLAN)) == (True, None)

    def test_heading_absent(self, bookkeeping_modules, tmp_path: Path) -> None:
        contract = bookkeeping_modules.contract
        rd = _write(tmp_path, "# RD\n\n## Requirements\n\nUnit Test Plan is mentioned in prose.\n")
        assert contract.rd_has_unit_test_plan(rd) == (False, "no_unit_test_plan")

    @pytest.mark.parametrize(
        "fenced",
        [
            "```markdown\n## Unit Test Plan\n```\n",
            "````markdown\n```\n## Unit Test Plan\n```\n````\n",
            "~~~\n## Unit Test Plan\n~~~\n",
        ],
    )
    def test_heading_only_inside_fence_does_not_count(
        self, bookkeeping_modules, tmp_path: Path, fenced: str
    ) -> None:
        contract = bookkeeping_modules.contract
        rd = _write(tmp_path, "# RD\n\nAn example RD section:\n\n" + fenced + "\nMore text.\n")
        assert contract.rd_has_unit_test_plan(rd) == (False, "no_unit_test_plan")

    def test_heading_after_a_closed_fence_counts(self, bookkeeping_modules, tmp_path: Path) -> None:
        contract = bookkeeping_modules.contract
        rd = _write(tmp_path, "````\n```\nquoted\n```\n````\n\n## Unit Test Plan\n")
        assert contract.rd_has_unit_test_plan(rd) == (True, None)

    def test_wrong_heading_level_does_not_count(self, bookkeeping_modules, tmp_path: Path) -> None:
        contract = bookkeeping_modules.contract
        rd = _write(tmp_path, "# RD\n\n### Unit Test Plan\n")
        assert contract.rd_has_unit_test_plan(rd) == (False, "no_unit_test_plan")

    @pytest.mark.parametrize("heading", ["## unit test plan", "## UNIT TEST PLAN", "##   Unit Test Plan   "])
    def test_case_variants_count(self, bookkeeping_modules, tmp_path: Path, heading: str) -> None:
        contract = bookkeeping_modules.contract
        rd = _write(tmp_path, f"# RD\n\n{heading}\n\nbody\n")
        assert contract.rd_has_unit_test_plan(rd) == (True, None)

    def test_unreadable_inputs(self, bookkeeping_modules, tmp_path: Path) -> None:
        contract = bookkeeping_modules.contract
        assert contract.rd_has_unit_test_plan(None) == (False, "rd_unreadable")
        assert contract.rd_has_unit_test_plan("") == (False, "rd_unreadable")
        assert contract.rd_has_unit_test_plan(tmp_path / "missing.md") == (False, "rd_unreadable")
        assert contract.rd_has_unit_test_plan(tmp_path) == (False, "rd_unreadable")
        assert contract.rd_has_unit_test_plan(_write(tmp_path, "  \n")) == (False, "rd_unreadable")


class TestR1PathHelpers:
    def test_contract_and_metrics_paths_live_in_the_run_dir(
        self, fake_cfab: Path, bookkeeping_modules
    ) -> None:
        paths = bookkeeping_modules.paths
        run_dir = fake_cfab / "factory" / "runs" / "run-0001"

        assert paths.get_test_contract_path("run-0001") == run_dir / "test-contract.md"
        assert paths.get_run_metrics_path("run-0001") == run_dir / "run-metrics.json"
        assert paths.TEST_CONTRACT_FILENAME == "test-contract.md"
        assert paths.RUN_METRICS_FILENAME == "run-metrics.json"

    def test_cfab_dir_override(self, bookkeeping_modules, tmp_path: Path) -> None:
        paths = bookkeeping_modules.paths
        expected = tmp_path / "factory" / "runs" / "run-0002" / "test-contract.md"
        assert paths.get_test_contract_path("run-0002", cfab_dir=tmp_path) == expected
