"""Checkpoints carrying the additive Tests and Dispute bullets parse exactly like checkpoints without them.

The fixtures under ``fixtures/progress-parity/`` are also read by the
desktop harness ``cfab-desktop/scripts/run-progress-parity.ts`` so both
parsers are pinned to one ``expected.json``.
"""

from __future__ import annotations

import json
import re
import shutil
from pathlib import Path

import pytest

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "progress-parity"
CHECKPOINT_HEADER = re.compile(r"^##\s*Requirement\s+\d+\s*:", re.MULTILINE)


def _parse_fixture(progress, tmp_path: Path, name: str):
    run_dir = tmp_path / name.replace(".", "-")
    run_dir.mkdir()
    shutil.copyfile(FIXTURES / name, run_dir / "progress.md")
    return progress.parse_progress_md(run_dir)


def _write_progress(tmp_path: Path, body: str) -> Path:
    run_dir = tmp_path / "run"
    run_dir.mkdir(exist_ok=True)
    (run_dir / "progress.md").write_text(body, encoding="utf-8")
    return run_dir


def _checkpoint_bodies(text: str) -> list[str]:
    starts = [m.start() for m in CHECKPOINT_HEADER.finditer(text)]
    return [text[start:end] for start, end in zip(starts, starts[1:] + [len(text)])]


class TestR4ProgressParity:
    @pytest.mark.parametrize("name", ["without-bullets.md", "with-bullets.md"])
    def test_fixture_parses_to_expected(self, bookkeeping_modules, tmp_path: Path, name: str) -> None:
        expected = json.loads((FIXTURES / "expected.json").read_text(encoding="utf-8"))

        assert _parse_fixture(bookkeeping_modules.progress, tmp_path, name) == expected

    def test_bullets_do_not_change_the_parse(self, bookkeeping_modules, tmp_path: Path) -> None:
        progress = bookkeeping_modules.progress

        with_bullets = _parse_fixture(progress, tmp_path, "with-bullets.md")
        without_bullets = _parse_fixture(progress, tmp_path, "without-bullets.md")

        assert with_bullets == without_bullets

    def test_fixture_exercises_timeout_duplicate_header_and_disputes(self) -> None:
        text = (FIXTURES / "with-bullets.md").read_text(encoding="utf-8")

        assert "green=crashed: timeout" in text
        assert "- **Dispute**: [" in text
        headers = CHECKPOINT_HEADER.findall(text)
        assert len(headers) > len(set(re.findall(r"^##\s*Requirement\s+(\d+)", text, re.MULTILINE)))

    @pytest.mark.parametrize("name", ["without-bullets.md", "with-bullets.md"])
    def test_status_text_appears_only_in_the_leading_bullet(self, name: str) -> None:
        text = (FIXTURES / name).read_text(encoding="utf-8")

        for body in _checkpoint_bodies(text):
            bullets = [line for line in body.splitlines() if line.startswith("- ")]
            assert bullets[0].startswith("- **Status**:")
            assert all("**Status**" not in line for line in bullets[1:])

    def test_crashed_timeout_tests_bullet_does_not_change_status(
        self, bookkeeping_modules, tmp_path: Path
    ) -> None:
        run_dir = _write_progress(
            tmp_path,
            "## Requirement 1: Export the monthly invoice summary\n\n"
            "- **Status**: complete\n"
            "- **Files modified**: src/invoices/summary.ts\n"
            "- **Notes**: done\n"
            "- **Tests**: red=confirmed; green=crashed: timeout; attempts=1/3\n",
        )

        result = bookkeeping_modules.progress.parse_progress_md(run_dir)

        assert result == [{"id": 1, "title": "Export the monthly invoice summary", "status": "complete"}]


class TestR4ParseDisputes:
    def test_fixture_disputes_in_file_order_including_superseded_checkpoint(
        self, bookkeeping_modules, tmp_path: Path
    ) -> None:
        run_dir = tmp_path / "run"
        run_dir.mkdir()
        shutil.copyfile(FIXTURES / "with-bullets.md", run_dir / "progress.md")

        disputes = bookkeeping_modules.progress.parse_disputes(run_dir)

        assert disputes == [
            {
                "stub_id": "R2-T3",
                "reason": "pins a rounded total of 10.4 but the RD specifies rounding half up to 10.5",
            },
            {"stub_id": "R2-T4", "reason": "expects an error code the RD never defines"},
        ]

    def test_single_dispute(self, bookkeeping_modules, tmp_path: Path) -> None:
        run_dir = _write_progress(tmp_path, "- **Dispute**: [R1-T1] the RD allows an empty batch\n")

        assert bookkeeping_modules.progress.parse_disputes(run_dir) == [
            {"stub_id": "R1-T1", "reason": "the RD allows an empty batch"}
        ]

    def test_no_disputes(self, bookkeeping_modules, tmp_path: Path) -> None:
        run_dir = _write_progress(tmp_path, "## Requirement 1: X\n\n- **Status**: complete\n")

        assert bookkeeping_modules.progress.parse_disputes(run_dir) == []

    @pytest.mark.parametrize(
        "line",
        [
            "- **Dispute**: R1-T1 has no brackets",
            "- **Dispute**: [R0-T1] bad id",
            "- **Dispute**: [r1-t1] lower case",
            "- **Dispute**: [R1-T1]",
            "- **Dispute**: [R1-T1]    ",
            "  - **Dispute**: [R1-T1] indented bullet",
            "- **Disputed**: [R1-T1] wrong label",
        ],
    )
    def test_malformed_bullets_are_ignored(self, bookkeeping_modules, tmp_path: Path, line: str) -> None:
        run_dir = _write_progress(tmp_path, line + "\n")

        assert bookkeeping_modules.progress.parse_disputes(run_dir) == []

    def test_empty_reason_does_not_borrow_the_next_line(
        self, bookkeeping_modules, tmp_path: Path
    ) -> None:
        run_dir = _write_progress(tmp_path, "- **Dispute**: [R1-T1]\n- **Notes**: unrelated\n")

        assert bookkeeping_modules.progress.parse_disputes(run_dir) == []

    def test_trailing_whitespace_is_trimmed(self, bookkeeping_modules, tmp_path: Path) -> None:
        run_dir = _write_progress(tmp_path, "- **Dispute**: [R3-T2] wrong unit   \n")

        assert bookkeeping_modules.progress.parse_disputes(run_dir) == [
            {"stub_id": "R3-T2", "reason": "wrong unit"}
        ]

    def test_identical_bullet_repeated_counts_once(self, bookkeeping_modules, tmp_path: Path) -> None:
        bullet = "- **Dispute**: [R3-T2] wrong unit\n"
        run_dir = _write_progress(tmp_path, bullet + "\n" + bullet + "- **Dispute**: [R3-T2] another reason\n")

        assert bookkeeping_modules.progress.parse_disputes(run_dir) == [
            {"stub_id": "R3-T2", "reason": "wrong unit"},
            {"stub_id": "R3-T2", "reason": "another reason"},
        ]

    def test_missing_file_returns_empty_list(self, bookkeeping_modules, tmp_path: Path) -> None:
        assert bookkeeping_modules.progress.parse_disputes(tmp_path / "absent") == []

    def test_unreadable_path_returns_empty_list(self, bookkeeping_modules, tmp_path: Path) -> None:
        run_dir = tmp_path / "run"
        (run_dir / "progress.md").mkdir(parents=True)

        assert bookkeeping_modules.progress.parse_disputes(run_dir) == []
