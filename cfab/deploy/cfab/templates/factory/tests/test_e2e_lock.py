"""e2e.md: the case parse, the lock lock_e2e records and the status e2e_lock_status reports."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import stat
from pathlib import Path

import pytest

RUN_ID = "run-e2e-0001"

M1 = """### Test Case M-001: Login

- **Priority:** P0
- **Requirement(s):** #3
- **Status from QC:** new
- **Preconditions:** the admin user exists
- **Steps:**
  1. Open /login
  2. Enter the admin user
     then press Enter
- **Expected Result:** Dashboard shows
"""

M2 = """### Test Case M-002: Logout

- **Priority:** P1
- **Requirement(s):** #3, #5
- **Status from QC:** carried_over
- **Steps:**
  1. Click Logout
- **Expected Result:** The login screen shows
"""

M3 = """### Test Case M-003: Reset

- **Priority:** P2
- **Requirement(s):** 7
- **Status from QC:** obsolete
- **Steps:**
  1. Open /reset
- **Expected Result:** The reset form shows
- **Human-only:** yes (needs a hardware key)
"""

HEADER = """# Manual Test Suite

**Feature:** Sessions
**Run ID:** run-e2e-0001

---

## Summary

- **Total cases:** 3
- **Priority breakdown:** P0: 1, P1: 1, P2: 1

---

"""

NOTES = """
## Notes

Remember to clean up
"""


def _doc(*cases: str, tail: str = "") -> str:
    return HEADER + "\n".join(cases) + tail


THREE = _doc(M1, M2, M3)


def _norm(text: str) -> str:
    return " ".join(text.split())


def _run_dir(cfab: Path) -> Path:
    return cfab / "factory" / "runs" / RUN_ID


def _e2e_path(cfab: Path) -> Path:
    return _run_dir(cfab) / "e2e.md"


def _run_state(cfab: Path) -> dict:
    return json.loads((_run_dir(cfab) / "run-state.json").read_text(encoding="utf-8"))


def _setup(mods, tmp_path: Path, text: str | None = THREE) -> Path:
    mods.state.write_run_state(
        RUN_ID,
        status="running",
        phase="testing",
        project_name="sessions",
        project_root=str(tmp_path / "repo"),
        worktree_path=str(tmp_path / "wt"),
        plan_path=str(tmp_path / "plan.md"),
        base_branch="main",
        dev_branch="dev-sessions",
        started_at="2026-01-05T09:00:00+00:00",
    )
    path = _e2e_path(Path(os.environ["CFAB_DIR"]))
    if text is not None:
        path.write_text(text, encoding="utf-8")
    return path


def _rewrite(path: Path, text: str) -> None:
    os.chmod(path, 0o644)
    path.write_text(text, encoding="utf-8")


def _cli(main, capsys, command: str) -> dict:
    rc = main.main([command, "--run-id", RUN_ID])
    assert rc == 0
    payload = json.loads(capsys.readouterr().out.strip())
    assert payload["ok"] is True
    assert payload["command"] == command
    return payload


def _by_id(cases: list[dict]) -> dict[str, dict]:
    return {case["id"]: case for case in cases}


class TestParse:
    def test_R12_T1_fr55_triage_format_parses_canonical_cases(self, bookkeeping_modules) -> None:
        cases = bookkeeping_modules.e2e.parse_cases(THREE)

        assert [case["id"] for case in cases] == ["M-1", "M-2", "M-3"]
        assert cases[0]["priority"] == "P0"
        assert cases[0]["requirements"] == ["3"]

    def test_R12_T2_fr55_padded_and_plain_headings_both_parse_to_m1(self, bookkeeping_modules) -> None:
        padded = bookkeeping_modules.e2e.parse_cases("### Test Case M-001: A\n\n- **Priority:** P1\n")
        plain = bookkeeping_modules.e2e.parse_cases("### Test Case M-1: A\n\n- **Priority:** P1\n")

        assert [case["id"] for case in padded] == ["M-1"]
        assert [case["id"] for case in plain] == ["M-1"]

    def test_R12_T3_fr55_bulleted_bold_human_only_gives_its_reason(self, bookkeeping_modules) -> None:
        case = _by_id(bookkeeping_modules.e2e.parse_cases(THREE))["M-3"]

        assert case["human_only"] == "needs a hardware key"

    def test_R12_T4_fr55_plain_human_only_line_parses_the_same(self, bookkeeping_modules) -> None:
        text = M2.replace(
            "- **Expected Result:** The login screen shows\n",
            "- **Expected Result:** The login screen shows\nHuman-only: yes (needs a phone)\n",
        )

        case = bookkeeping_modules.e2e.parse_cases(text)[0]

        assert case["human_only"] == "needs a phone"
        assert "Human-only" not in case["expected"]

    def test_R12_T5_fr55_case_without_human_only_line_is_null(self, bookkeeping_modules) -> None:
        case = _by_id(bookkeeping_modules.e2e.parse_cases(THREE))["M-1"]

        assert case["human_only"] is None

    def test_R12_T6_fr55_status_obsolete_marks_the_case_obsolete(self, bookkeeping_modules) -> None:
        cases = _by_id(bookkeeping_modules.e2e.parse_cases(THREE))

        assert cases["M-3"]["obsolete"] is True
        assert cases["M-2"]["obsolete"] is False

    def test_R12_T7_fr55_multi_line_steps_run_to_the_next_bold_bullet(self, bookkeeping_modules) -> None:
        case = _by_id(bookkeeping_modules.e2e.parse_cases(THREE))["M-1"]

        assert "1. Open /login" in case["steps"]
        assert "2. Enter the admin user" in case["steps"]
        assert "then press Enter" in case["steps"]
        assert "Dashboard shows" not in case["steps"]

    def test_R12_T8_fr55_requirement_lists_parse_every_number(self, bookkeeping_modules) -> None:
        cases = _by_id(bookkeeping_modules.e2e.parse_cases(THREE))

        assert cases["M-2"]["requirements"] == ["3", "5"]
        assert cases["M-3"]["requirements"] == ["7"]

    def test_R12_T9_fr55_a_case_ends_at_the_next_heading(self, bookkeeping_modules) -> None:
        case = _by_id(bookkeeping_modules.e2e.parse_cases(_doc(M1, M2, M3, tail=NOTES)))["M-3"]

        assert "Remember to clean up" not in case["expected"]
        assert "Remember to clean up" not in case["steps"]

    def test_fr11_bold_colon_outside_the_markers_and_missing_fields_parse(self, bookkeeping_modules) -> None:
        text = "### Test Case M-7\n\n- **Priority**: p1\n- **Human-only:** no\n"

        case = bookkeeping_modules.e2e.parse_cases(text)[0]

        assert case["id"] == "M-7"
        assert case["title"] == ""
        assert case["priority"] == "P1"
        assert case["requirements"] == []
        assert case["steps"] == ""
        assert case["expected"] == ""
        assert case["obsolete"] is False
        assert case["human_only"] is None

    def test_fr55_odd_human_only_values_and_duplicate_or_zero_ids(self, bookkeeping_modules) -> None:
        text = (
            "### Test Case M-1: First\n\n- **Human-only:** yes\n\n"
            "### Test Case M-01: Duplicate\n\n- **Priority:** P0\n\n"
            "### Test Case M-0: Zero\n\n"
            "### Test Case M-2: Second\n\n- **Priority:** urgent\n- **Human-only:** yes - needs a badge\n"
        )

        cases = bookkeeping_modules.e2e.parse_cases(text)

        assert [case["id"] for case in cases] == ["M-1", "M-2"]
        assert cases[0]["human_only"] == "yes"
        assert cases[0]["title"] == "First"
        assert cases[1]["priority"] == "urgent"
        assert cases[1]["human_only"] == "needs a badge"

    def test_the_plan_sections_and_safety_bullets_change_no_parsed_field_or_hash(self, bookkeeping_modules) -> None:
        environment = "## Test Environment\n\n- **Environments:** the demo VM; never production\n\n"
        coverage = "\n## Coverage\n\n| Acceptance criterion | Cases | Not covered because |\n|---|---|---|\n| AC-1 | M-3 | |\n"
        extended = M3.replace(
            "- **Steps:**",
            "- **Covers:** AC-1\n- **Environment:** the demo VM\n"
            "- **Destructive:** resets the password — restore by setting it back\n- **Steps:**",
        ) + "- **Cleanup:** delete the factory- users\n"
        e2e = bookkeeping_modules.e2e

        plain = _by_id(e2e.parse_cases(_doc(M1, M2, M3)))
        rich = _by_id(e2e.parse_cases(HEADER + environment + "\n".join((M1, M2, extended)) + coverage))

        assert rich == plain
        assert e2e.case_hash(rich["M-3"]) == e2e.case_hash(plain["M-3"])


class TestLock:
    def test_R12_T10_fr11_lock_e2e_records_the_lock_and_prints_the_cases(
        self, fake_cfab: Path, capsys, bookkeeping_modules, tmp_path: Path
    ) -> None:
        path = _setup(bookkeeping_modules, tmp_path)

        payload = _cli(bookkeeping_modules.main, capsys, "lock_e2e")

        assert payload["locked"] is True
        assert payload["reason"] is None
        assert payload["cases"] == [
            {"id": "M-1", "priority": "P0", "requirements": ["3"], "human_only": None, "obsolete": False, "isolation": "exclusive"},
            {"id": "M-2", "priority": "P1", "requirements": ["3", "5"], "human_only": None, "obsolete": False, "isolation": "exclusive"},
            {"id": "M-3", "priority": "P2", "requirements": ["7"], "human_only": "needs a hardware key", "obsolete": True,
             "isolation": "exclusive"},
        ]
        lock = _run_state(fake_cfab)["testing"]["e2e_lock"]
        assert lock["sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
        assert re.match(r"^\d{4}-\d{2}-\d{2}T", lock["locked_at"])
        assert list(lock["cases"]) == ["M-1", "M-2", "M-3"]

    def test_R12_T11_fr11_each_case_hash_follows_the_formula(
        self, fake_cfab: Path, capsys, bookkeeping_modules, tmp_path: Path
    ) -> None:
        _setup(bookkeeping_modules, tmp_path)
        steps = "1. Open /reset"
        expected = "The reset form shows"
        human_only_line = "- **Human-only:** yes (needs a hardware key)"

        _cli(bookkeeping_modules.main, capsys, "lock_e2e")

        want = hashlib.sha256(
            (_norm(steps) + "\n--\n" + _norm(expected) + "\n--\n" + _norm(human_only_line)).encode("utf-8")
        ).hexdigest()
        assert _run_state(fake_cfab)["testing"]["e2e_lock"]["cases"]["M-3"]["hash"] == want

    def test_R12_T12_fr11_the_locked_file_is_read_only(
        self, fake_cfab: Path, capsys, bookkeeping_modules, tmp_path: Path
    ) -> None:
        path = _setup(bookkeeping_modules, tmp_path)

        _cli(bookkeeping_modules.main, capsys, "lock_e2e")

        assert stat.S_IMODE(path.stat().st_mode) == 0o444

    def test_R12_T13_fr11_the_lock_is_recorded_before_the_chmod(
        self, fake_cfab: Path, capsys, bookkeeping_modules, tmp_path: Path, monkeypatch
    ) -> None:
        path = _setup(bookkeeping_modules, tmp_path)

        def refuse(*_args, **_kwargs):
            raise OSError("read-only file system")

        monkeypatch.setattr(bookkeeping_modules.e2e.os, "chmod", refuse)

        payload = _cli(bookkeeping_modules.main, capsys, "lock_e2e")

        assert payload["locked"] is True
        lock = _run_state(fake_cfab)["testing"]["e2e_lock"]
        assert lock["sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()

    def test_R12_T14_fr13_a_second_lock_returns_the_recorded_lock(
        self, fake_cfab: Path, capsys, bookkeeping_modules, tmp_path: Path
    ) -> None:
        path = _setup(bookkeeping_modules, tmp_path)
        _cli(bookkeeping_modules.main, capsys, "lock_e2e")
        first = _run_state(fake_cfab)["testing"]["e2e_lock"]
        _rewrite(path, THREE.replace("Click Logout", "Click Sign out"))

        payload = _cli(bookkeeping_modules.main, capsys, "lock_e2e")

        assert payload["locked"] is True
        second = _run_state(fake_cfab)["testing"]["e2e_lock"]
        assert second["sha256"] == first["sha256"]
        assert second["cases"]["M-2"]["hash"] == first["cases"]["M-2"]["hash"]
        assert second["locked_at"] == first["locked_at"]

    def test_R12_T15_fr11_a_missing_e2e_md_cannot_lock(
        self, fake_cfab: Path, capsys, bookkeeping_modules, tmp_path: Path
    ) -> None:
        _setup(bookkeeping_modules, tmp_path, text=None)

        payload = _cli(bookkeeping_modules.main, capsys, "lock_e2e")

        assert payload["locked"] is False
        assert payload["reason"] == "e2e_missing"
        assert "e2e_lock" not in (_run_state(fake_cfab).get("testing") or {})

    def test_R12_T16_fr11_an_e2e_md_without_cases_cannot_lock(
        self, fake_cfab: Path, capsys, bookkeeping_modules, tmp_path: Path
    ) -> None:
        _setup(bookkeeping_modules, tmp_path, text=HEADER + "No cases were written.\n")

        payload = _cli(bookkeeping_modules.main, capsys, "lock_e2e")

        assert payload["locked"] is False
        assert payload["reason"] == "no_cases"
        assert "e2e_lock" not in (_run_state(fake_cfab).get("testing") or {})

    def test_fr11_lock_keeps_other_testing_keys_and_needs_a_run_state(
        self, fake_cfab: Path, capsys, bookkeeping_modules, tmp_path: Path
    ) -> None:
        assert bookkeeping_modules.e2e.lock_e2e(RUN_ID)["reason"] == "run_state_missing"
        assert not _run_dir(fake_cfab).exists()
        _setup(bookkeeping_modules, tmp_path)
        bookkeeping_modules.state.update_run_state(RUN_ID, testing={"status": "running", "stage": "initial"})

        _cli(bookkeeping_modules.main, capsys, "lock_e2e")

        testing = _run_state(fake_cfab)["testing"]
        assert testing["status"] == "running"
        assert testing["stage"] == "initial"
        assert "e2e_lock" in testing

    def test_fr13_lock_race_keeps_the_first_recorded_lock(
        self, fake_cfab: Path, capsys, bookkeeping_modules, tmp_path: Path, monkeypatch
    ) -> None:
        _setup(bookkeeping_modules, tmp_path)
        e2e = bookkeeping_modules.e2e
        original_read = e2e.state.read_run_state
        winner = {"sha256": "a" * 64, "locked_at": "2026-01-05T09:00:00+00:00", "cases": {"M-9": {
            "hash": "h", "priority": "P0", "requirements": [], "human_only": None, "obsolete": False}}}

        def read_then_lose_the_race(run_id, **kwargs):
            data = original_read(run_id, **kwargs)
            bookkeeping_modules.state.update_run_state(RUN_ID, testing={"e2e_lock": winner})
            return data

        monkeypatch.setattr(e2e.state, "read_run_state", read_then_lose_the_race)

        result = e2e.lock_e2e(RUN_ID)

        assert result["locked"] is True
        assert [case["id"] for case in result["cases"]] == ["M-9"]
        assert _run_state(fake_cfab)["testing"]["e2e_lock"]["sha256"] == "a" * 64

    def test_fr11_failed_recording_reports_unlocked_and_leaves_the_file_writable(
        self, fake_cfab: Path, capsys, bookkeeping_modules, tmp_path: Path, monkeypatch
    ) -> None:
        path = _setup(bookkeeping_modules, tmp_path)

        def fail(*_args, **_kwargs):
            raise OSError("disk full")

        monkeypatch.setattr(bookkeeping_modules.e2e.state, "update_run_state", fail)

        payload = _cli(bookkeeping_modules.main, capsys, "lock_e2e")

        assert payload["locked"] is False
        assert payload["reason"] == "OSError"
        assert stat.S_IMODE(path.stat().st_mode) & 0o200

    def test_fr11_command_survives_an_unexpected_error(
        self, fake_cfab: Path, capsys, bookkeeping_modules, tmp_path: Path, monkeypatch
    ) -> None:
        def boom(*_args, **_kwargs):
            raise RuntimeError("boom")

        monkeypatch.setattr(bookkeeping_modules.e2e, "lock_e2e", boom)
        monkeypatch.setattr(bookkeeping_modules.e2e, "e2e_lock_status", boom)

        locked = _cli(bookkeeping_modules.main, capsys, "lock_e2e")
        status = _cli(bookkeeping_modules.main, capsys, "e2e_lock_status")

        assert locked["locked"] is False and locked["reason"] == "RuntimeError"
        assert status["intact"] is None and status["reason"] == "RuntimeError"


class TestLockStatus:
    def _locked(self, mods, capsys, tmp_path: Path, text: str = THREE) -> Path:
        path = _setup(mods, tmp_path, text=text)
        _cli(mods.main, capsys, "lock_e2e")
        return path

    def test_R12_T17_fr13_an_untouched_locked_file_is_intact(
        self, fake_cfab: Path, capsys, bookkeeping_modules, tmp_path: Path
    ) -> None:
        self._locked(bookkeeping_modules, capsys, tmp_path)

        payload = _cli(bookkeeping_modules.main, capsys, "e2e_lock_status")

        assert payload["intact"] is True
        assert payload["changed"] == []
        assert payload["added"] == []
        assert payload["removed"] == []

    def test_R12_T18_fr13_an_edited_step_is_changed(
        self, fake_cfab: Path, capsys, bookkeeping_modules, tmp_path: Path
    ) -> None:
        path = self._locked(bookkeeping_modules, capsys, tmp_path)
        _rewrite(path, THREE.replace("Click Logout", "Click Sign out"))

        payload = _cli(bookkeeping_modules.main, capsys, "e2e_lock_status")

        assert payload["intact"] is False
        assert payload["changed"] == ["M-2"]

    def test_R12_T19_fr13_an_edited_expected_result_is_changed(
        self, fake_cfab: Path, capsys, bookkeeping_modules, tmp_path: Path
    ) -> None:
        path = self._locked(bookkeeping_modules, capsys, tmp_path)
        _rewrite(path, THREE.replace("Dashboard shows", "Dashboard shows the inbox"))

        payload = _cli(bookkeeping_modules.main, capsys, "e2e_lock_status")

        assert payload["changed"] == ["M-1"]

    def test_R12_T20_fr13_adding_or_removing_a_human_only_line_is_changed(
        self, fake_cfab: Path, capsys, bookkeeping_modules, tmp_path: Path, monkeypatch
    ) -> None:
        path = self._locked(bookkeeping_modules, capsys, tmp_path)
        _rewrite(path, _doc(M1.replace(
            "- **Expected Result:** Dashboard shows\n",
            "- **Expected Result:** Dashboard shows\n- **Human-only:** yes (x)\n",
        ), M2, M3))
        gained = _cli(bookkeeping_modules.main, capsys, "e2e_lock_status")

        second = tmp_path / "second"
        second.mkdir()
        monkeypatch.setenv("CFAB_DIR", str(second))
        path = self._locked(bookkeeping_modules, capsys, tmp_path)
        _rewrite(path, _doc(M1, M2, M3.replace("- **Human-only:** yes (needs a hardware key)\n", "")))
        lost = _cli(bookkeeping_modules.main, capsys, "e2e_lock_status")

        assert gained["changed"] == ["M-1"]
        assert lost["changed"] == ["M-3"]

    def test_R12_T21_fr13_added_and_deleted_cases_are_reported(
        self, fake_cfab: Path, capsys, bookkeeping_modules, tmp_path: Path
    ) -> None:
        path = self._locked(bookkeeping_modules, capsys, tmp_path)
        m4 = "### Test Case M-4: New\n\n- **Priority:** P2\n- **Steps:**\n  1. Open /new\n"
        _rewrite(path, _doc(M1, M2, m4))

        payload = _cli(bookkeeping_modules.main, capsys, "e2e_lock_status")

        assert payload["added"] == ["M-4"]
        assert payload["removed"] == ["M-3"]
        assert payload["intact"] is False

    def test_R12_T22_fr13_whitespace_only_edits_stay_intact(
        self, fake_cfab: Path, capsys, bookkeeping_modules, tmp_path: Path
    ) -> None:
        path = self._locked(bookkeeping_modules, capsys, tmp_path)
        _rewrite(path, THREE.replace("  1. Click Logout\n", "  1.  Click   Logout\n\n"))

        payload = _cli(bookkeeping_modules.main, capsys, "e2e_lock_status")

        assert payload["intact"] is True
        assert payload["changed"] == []

    def test_R12_T23_fr13_a_priority_edit_is_not_a_hash_change(
        self, fake_cfab: Path, capsys, bookkeeping_modules, tmp_path: Path
    ) -> None:
        path = self._locked(bookkeeping_modules, capsys, tmp_path)
        _rewrite(path, THREE.replace("- **Priority:** P1", "- **Priority:** P0"))

        payload = _cli(bookkeeping_modules.main, capsys, "e2e_lock_status")

        assert "M-2" not in payload["changed"]

    def test_fr13_status_without_a_lock_or_file(
        self, fake_cfab: Path, capsys, bookkeeping_modules, tmp_path: Path
    ) -> None:
        assert bookkeeping_modules.e2e.e2e_lock_status(RUN_ID)["reason"] == "run_state_missing"
        path = _setup(bookkeeping_modules, tmp_path)

        unlocked = _cli(bookkeeping_modules.main, capsys, "e2e_lock_status")
        _cli(bookkeeping_modules.main, capsys, "lock_e2e")
        os.chmod(path, 0o644)
        path.unlink()
        vanished = _cli(bookkeeping_modules.main, capsys, "e2e_lock_status")

        assert unlocked["intact"] is None
        assert unlocked["reason"] == "not_locked"
        assert vanished["intact"] is False
        assert vanished["removed"] == ["M-1", "M-2", "M-3"]


class TestCountAndCleanup:
    def test_R12_T24_fr55_the_human_only_line_leaves_the_manual_count_unchanged(
        self, bookkeeping_modules, tmp_path: Path
    ) -> None:
        with_line = tmp_path / "with.md"
        without_line = tmp_path / "without.md"
        with_line.write_text(THREE, encoding="utf-8")
        without_line.write_text(_doc(M1, M2, M3.replace("- **Human-only:** yes (needs a hardware key)\n", "")))

        assert bookkeeping_modules.reports.count_manual_tests(with_line) == 3
        assert bookkeeping_modules.reports.count_manual_tests(without_line) == 3

    def test_R12_T25_fr11_cleanup_removes_a_run_dir_holding_a_read_only_e2e_md(
        self, fake_cfab: Path, capsys, bookkeeping_modules, tmp_path: Path
    ) -> None:
        _setup(bookkeeping_modules, tmp_path)
        _cli(bookkeeping_modules.main, capsys, "lock_e2e")

        rc = bookkeeping_modules.main.cmd_cleanup(argparse.Namespace(run_id=RUN_ID, keep_worktree=True))

        assert rc == 0
        payload = json.loads(capsys.readouterr().out.strip())
        assert payload["removed"] is True
        assert not _run_dir(fake_cfab).exists()

    def test_fr11_cleanup_makes_the_locked_e2e_md_writable_before_removal(
        self, fake_cfab: Path, capsys, bookkeeping_modules, tmp_path: Path, monkeypatch
    ) -> None:
        path = _setup(bookkeeping_modules, tmp_path)
        _cli(bookkeeping_modules.main, capsys, "lock_e2e")
        seen: list[int] = []
        real_rmtree = bookkeeping_modules.main.shutil.rmtree

        def watch(target, *args, **kwargs):
            seen.append(stat.S_IMODE(path.stat().st_mode))
            return real_rmtree(target, *args, **kwargs)

        monkeypatch.setattr(bookkeeping_modules.main.shutil, "rmtree", watch)

        bookkeeping_modules.main.cmd_cleanup(argparse.Namespace(run_id=RUN_ID, keep_worktree=True))

        assert seen and seen[0] & 0o200


HASHED = """### Test Case M-1: Login

- **Priority:** P0
- **Requirement(s):** #3
- **Steps:**
  1. Open /login
  2. Sign in as the admin
- **Expected Result:** The dashboard shows
"""


def _marked(mark: str | None, case: str = M1) -> str:
    bullet = "" if mark is None else f"- **Isolation:**{mark and ' ' + mark}\n"
    return case.replace("- **Steps:**", f"{bullet}- **Steps:**")


THREE_MARKED = _doc(_marked("shared"), _marked("exclusive — licence", M2), M3)


class TestIsolation:
    @pytest.mark.parametrize("mark", [
        "shared", "Shared", "  SHARED  ", "shared — reads only", "shared – reads only", "shared: reads only",
        "shared (own records)", "shared(own records)", "shared.", "shared, own records", "shared; own records",
        "shared - reads only",
    ])
    def test_R1_T1_an_accepted_shared_mark_parses_as_shared(self, bookkeeping_modules, mark: str) -> None:
        assert bookkeeping_modules.e2e.parse_cases(_marked(mark))[0]["isolation"] == "shared"

    def test_R1_T2_an_exclusive_mark_parses_as_exclusive(self, bookkeeping_modules) -> None:
        case = bookkeeping_modules.e2e.parse_cases(_marked("exclusive — changes the licence"))[0]

        assert case["isolation"] == "exclusive"

    def test_R1_T3_a_missing_or_empty_bullet_is_exclusive(self, bookkeeping_modules) -> None:
        cases = bookkeeping_modules.e2e.parse_cases(_doc(M1, _marked("", M2)))

        assert "- **Isolation:**\n" in _marked("", M2)
        assert [case["isolation"] for case in cases] == ["exclusive", "exclusive"]

    @pytest.mark.parametrize("mark", [
        "sharedish", "shared device, so alone", "shared-device test, so alone", "shared- reads only", "not shared",
        "unknown", "shared | exclusive",
    ])
    def test_R1_T4_text_that_only_resembles_shared_is_exclusive(self, bookkeeping_modules, mark: str) -> None:
        assert bookkeeping_modules.e2e.parse_cases(_marked(mark))[0]["isolation"] == "exclusive"

    def test_R1_T5_a_shared_bullet_before_a_separator_is_shared(self, bookkeeping_modules) -> None:
        text = M1 + "- **Isolation:** shared\n\n---\n\n" + M2

        assert bookkeeping_modules.e2e.parse_cases(text)[0]["isolation"] == "shared"

    def test_R1_T6_only_the_bullets_first_line_decides(self, bookkeeping_modules) -> None:
        text = _doc(_marked("shared\n  but it restarts a service"), _marked("\n  shared", M2))

        assert [case["isolation"] for case in bookkeeping_modules.e2e.parse_cases(text)] == ["shared", "exclusive"]

    def test_R1_T7_the_mark_never_enters_the_case_hash(self, bookkeeping_modules) -> None:
        e2e = bookkeeping_modules.e2e

        hashes = {e2e.case_hash(e2e.parse_cases(_marked(mark))[0]) for mark in ("shared", "exclusive — licence", None)}

        assert len(hashes) == 1

    def test_R1_T8_the_hash_of_an_existing_case_does_not_move(self, bookkeeping_modules) -> None:
        e2e = bookkeeping_modules.e2e
        human = HASHED + "- **Human-only:** yes (a person has to listen)\n"

        assert e2e.case_hash(e2e.parse_cases(HASHED)[0]) == (
            "0aa3b43941331f33e77fb3c5021a371ee74a49adfecaa4924211bedbe204e669")
        assert e2e.case_hash(e2e.parse_cases(human)[0]) == (
            "b905f256ec2d382079f0ff8a4e90bd0c6928f42f668e532da5102566a575563f")

    def test_R1_T9_locking_stores_each_cases_isolation(
        self, fake_cfab: Path, bookkeeping_modules, tmp_path: Path
    ) -> None:
        _setup(bookkeeping_modules, tmp_path, THREE_MARKED)

        bookkeeping_modules.e2e.lock_e2e(RUN_ID)

        cases = _run_state(fake_cfab)["testing"]["e2e_lock"]["cases"]
        assert {case_id: entry["isolation"] for case_id, entry in cases.items()} == {
            "M-1": "shared", "M-2": "exclusive", "M-3": "exclusive"}

    def test_R1_T10_lock_e2e_returns_isolation_in_every_summary(
        self, fake_cfab: Path, capsys, bookkeeping_modules, tmp_path: Path
    ) -> None:
        _setup(bookkeeping_modules, tmp_path, THREE_MARKED)

        payload = _cli(bookkeeping_modules.main, capsys, "lock_e2e")

        assert payload["cases"] == [
            {"id": "M-1", "priority": "P0", "requirements": ["3"], "human_only": None, "obsolete": False,
             "isolation": "shared"},
            {"id": "M-2", "priority": "P1", "requirements": ["3", "5"], "human_only": None, "obsolete": False,
             "isolation": "exclusive"},
            {"id": "M-3", "priority": "P2", "requirements": ["7"], "human_only": "needs a hardware key",
             "obsolete": True, "isolation": "exclusive"},
        ]

    def test_R1_T11_a_mark_changed_after_the_lock_leaves_the_recorded_value_in_use(
        self, fake_cfab: Path, capsys, bookkeeping_modules, tmp_path: Path
    ) -> None:
        path = _setup(bookkeeping_modules, tmp_path, THREE_MARKED)
        _cli(bookkeeping_modules.main, capsys, "lock_e2e")
        _rewrite(path, THREE_MARKED.replace("**Isolation:** shared", "**Isolation:** exclusive — licence"))

        status = _cli(bookkeeping_modules.main, capsys, "e2e_lock_status")
        again = _cli(bookkeeping_modules.main, capsys, "lock_e2e")

        assert (status["intact"], status["changed"], status["added"], status["removed"]) == (True, [], [], [])
        assert _by_id(again["cases"])["M-1"]["isolation"] == "shared"

    def _older_lock(self, mods, tmp_path: Path) -> dict:
        _setup(mods, tmp_path, THREE_MARKED)
        lock = {"sha256": "a" * 64, "locked_at": "2026-01-05T09:00:00+00:00", "cases": {"M-1": {
            "hash": "h", "priority": "P0", "requirements": ["3"], "human_only": None, "obsolete": False}}}
        mods.state.update_run_state(RUN_ID, testing={"e2e_lock": lock})
        return lock

    def test_R1_T12_a_lock_without_the_key_reads_as_exclusive(
        self, fake_cfab: Path, bookkeeping_modules, tmp_path: Path
    ) -> None:
        self._older_lock(bookkeeping_modules, tmp_path)

        assert bookkeeping_modules.e2e.lock_e2e(RUN_ID)["cases"][0]["isolation"] == "exclusive"

    def test_R1_T13_reading_an_older_lock_never_rewrites_it(
        self, fake_cfab: Path, bookkeeping_modules, tmp_path: Path
    ) -> None:
        lock = self._older_lock(bookkeeping_modules, tmp_path)

        bookkeeping_modules.e2e.lock_e2e(RUN_ID)
        bookkeeping_modules.e2e.lock_e2e(RUN_ID)

        assert _run_state(fake_cfab)["testing"]["e2e_lock"] == lock
