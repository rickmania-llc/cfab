"""contract_status and lock_contract: when the stub author runs, and how its contract is frozen."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import stat
from pathlib import Path

import pytest

RUN_ID = "run-0001"
RD_WITH_PLAN = "# RD\n\n## Requirements\n\n## Unit Test Plan\n\n### 3. Scenarios\n"
RD_WITHOUT_PLAN = "# RD\n\n## Requirements\n\nNo test plan here.\n"


def _run_dir(cfab: Path) -> Path:
    return cfab / "factory" / "runs" / RUN_ID


def _contract_path(cfab: Path) -> Path:
    return _run_dir(cfab) / "test-contract.md"


def _run_state(cfab: Path) -> dict:
    return json.loads((_run_dir(cfab) / "run-state.json").read_text(encoding="utf-8"))


def _setup(mods, tmp_path: Path, *, rd_text: str | None = RD_WITH_PLAN, test_contract=None, **extra) -> None:
    rd_path = None
    if rd_text is not None:
        rd_path = tmp_path / "rd.md"
        rd_path.write_text(rd_text, encoding="utf-8")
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
        rd_path=str(rd_path) if rd_path else None,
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
    fields = dict(extra)
    if test_contract is not None:
        fields["test_contract"] = test_contract
    if fields:
        mods.state.update_run_state(RUN_ID, **fields)


def _write_contract(cfab: Path, text: str) -> Path:
    path = _contract_path(cfab)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        os.chmod(path, 0o644)
    path.write_text(text, encoding="utf-8")
    return path


def _cli(main, capsys, command: str) -> dict:
    rc = main.main([command, "--run-id", RUN_ID])
    assert rc == 0
    payload = json.loads(capsys.readouterr().out.strip())
    assert payload["ok"] is True
    assert payload["command"] == command
    assert payload["run_id"] == RUN_ID
    return payload


def _has_write_bits(path: Path) -> bool:
    return bool(stat.S_IMODE(path.stat().st_mode) & 0o222)


class TestR2ContractStatus:
    def test_rd_without_unit_test_plan_is_not_applicable(
        self, fake_cfab: Path, capsys, bookkeeping_modules, tmp_path: Path
    ) -> None:
        _setup(bookkeeping_modules, tmp_path, rd_text=RD_WITHOUT_PLAN)

        payload = _cli(bookkeeping_modules.main, capsys, "contract_status")

        assert payload["applicable"] is False
        assert payload["action"] == "execute"
        assert payload["test_contract"] == "none"
        recorded = _run_state(fake_cfab)["test_contract"]
        assert recorded["status"] == "not_applicable"
        assert recorded["reason"] == "no_unit_test_plan"
        assert recorded["sha256"] is None

    def test_missing_rd_path_is_not_applicable_as_unreadable(
        self, fake_cfab: Path, capsys, bookkeeping_modules, tmp_path: Path
    ) -> None:
        _setup(bookkeeping_modules, tmp_path, rd_text=None)

        payload = _cli(bookkeeping_modules.main, capsys, "contract_status")

        assert payload["action"] == "execute"
        assert _run_state(fake_cfab)["test_contract"]["reason"] == "rd_unreadable"

    def test_malformed_project_json_is_not_applicable_as_unreadable(
        self, fake_cfab: Path, capsys, bookkeeping_modules, tmp_path: Path
    ) -> None:
        _setup(bookkeeping_modules, tmp_path)
        bookkeeping_modules.paths.get_project_json_path(RUN_ID).write_text("{broken", encoding="utf-8")

        payload = _cli(bookkeeping_modules.main, capsys, "contract_status")

        assert payload["action"] == "execute"
        assert payload["status"] == "not_applicable"
        assert _run_state(fake_cfab)["test_contract"]["reason"] == "rd_unreadable"

    def test_make_writable_on_a_vanished_file_does_not_raise(self, bookkeeping_modules, tmp_path: Path) -> None:
        bookkeeping_modules.contract.make_writable(tmp_path / "gone.md")

    def test_applicable_without_file_dispatches_stub_author(
        self, fake_cfab: Path, capsys, bookkeeping_modules, tmp_path: Path
    ) -> None:
        _setup(bookkeeping_modules, tmp_path)

        payload = _cli(bookkeeping_modules.main, capsys, "contract_status")

        assert payload["applicable"] is True
        assert payload["action"] == "dispatch_stub_author"
        assert payload["test_contract"] == "none"

    def test_unlocked_leftover_file_dispatches_and_is_made_writable(
        self, fake_cfab: Path, capsys, bookkeeping_modules, tmp_path: Path, contract_text
    ) -> None:
        _setup(bookkeeping_modules, tmp_path)
        path = _write_contract(fake_cfab, contract_text({1: ["R1-T1"]}))
        os.chmod(path, 0o444)

        payload = _cli(bookkeeping_modules.main, capsys, "contract_status")

        assert payload["action"] == "dispatch_stub_author"
        assert _has_write_bits(path)

    def test_locked_contract_present_skips_stub_author(
        self, fake_cfab: Path, capsys, bookkeeping_modules, tmp_path: Path, contract_text
    ) -> None:
        _setup(bookkeeping_modules, tmp_path)
        _write_contract(fake_cfab, contract_text({1: ["R1-T1"]}))
        _cli(bookkeeping_modules.main, capsys, "lock_contract")

        payload = _cli(bookkeeping_modules.main, capsys, "contract_status")

        assert payload["action"] == "execute"
        assert payload["test_contract"] == "locked"
        assert payload["status"] == "locked"

    def test_locked_contract_deleted_goes_to_execute_without_contract(
        self, fake_cfab: Path, capsys, bookkeeping_modules, tmp_path: Path, contract_text
    ) -> None:
        _setup(bookkeeping_modules, tmp_path)
        path = _write_contract(fake_cfab, contract_text({1: ["R1-T1"]}))
        _cli(bookkeeping_modules.main, capsys, "lock_contract")
        recorded_hash = _run_state(fake_cfab)["test_contract"]["sha256"]
        os.chmod(path, 0o644)
        path.unlink()

        payload = _cli(bookkeeping_modules.main, capsys, "contract_status")

        assert payload["action"] == "execute"
        assert payload["test_contract"] == "none"
        assert _run_state(fake_cfab)["test_contract"]["sha256"] == recorded_hash

    def test_unavailable_contract_goes_to_execute(
        self, fake_cfab: Path, capsys, bookkeeping_modules, tmp_path: Path
    ) -> None:
        _setup(
            bookkeeping_modules,
            tmp_path,
            test_contract={"status": "unavailable", "reason": "no_marker", "author_attempts": 2},
        )

        payload = _cli(bookkeeping_modules.main, capsys, "contract_status")

        assert payload["action"] == "execute"
        assert payload["test_contract"] == "none"
        assert payload["reason"] == "no_marker"

    def test_after_one_failed_attempt_resume_dispatches_again(
        self, fake_cfab: Path, capsys, bookkeeping_modules, tmp_path: Path
    ) -> None:
        _setup(bookkeeping_modules, tmp_path)
        _cli(bookkeeping_modules.main, capsys, "lock_contract")

        payload = _cli(bookkeeping_modules.main, capsys, "contract_status")

        assert payload["action"] == "dispatch_stub_author"
        assert payload["reason"] == "missing"

    def test_run_state_missing_is_ok_and_exit_0(
        self, fake_cfab: Path, capsys, bookkeeping_modules
    ) -> None:
        payload = _cli(bookkeeping_modules.main, capsys, "contract_status")

        assert payload["reason"] == "run_state_missing"
        assert payload["action"] == "execute"
        assert payload["test_contract"] == "none"

    def test_unexpected_failure_still_exits_0_and_goes_to_execute(
        self, fake_cfab: Path, capsys, bookkeeping_modules, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def boom(*_a, **_k):
            raise RuntimeError("synthetic")

        monkeypatch.setattr(bookkeeping_modules.contract, "contract_status", boom)

        payload = _cli(bookkeeping_modules.main, capsys, "contract_status")

        assert payload["action"] == "execute"
        assert payload["reason"] == "RuntimeError"


class TestR2LockContract:
    def test_lock_records_hash_ids_and_time_and_freezes_file(
        self, fake_cfab: Path, capsys, bookkeeping_modules, tmp_path: Path, contract_text
    ) -> None:
        _setup(bookkeeping_modules, tmp_path)
        path = _write_contract(fake_cfab, contract_text({1: ["R1-T1", "R1-T2"], 2: ["R2-T1"]}))
        expected_hash = hashlib.sha256(path.read_bytes()).hexdigest()

        payload = _cli(bookkeeping_modules.main, capsys, "lock_contract")

        assert payload["locked"] is True
        assert payload["action"] == "execute"
        assert payload["test_contract"] == "locked"
        assert payload["stub_count"] == 3
        recorded = _run_state(fake_cfab)["test_contract"]
        assert recorded["status"] == "locked"
        assert recorded["reason"] is None
        assert recorded["sha256"] == expected_hash
        assert recorded["stub_count"] == 3
        assert recorded["marker_stub_count"] == 3
        assert recorded["stub_ids"] == ["R1-T1", "R1-T2", "R2-T1"]
        assert recorded["category_counts"]["happy_path"] == 3
        assert recorded["duplicate_ids"] == []
        assert recorded["author_attempts"] == 0
        assert recorded["locked_at"]
        assert not _has_write_bits(path)

    def test_record_keys_are_in_schema_order(
        self, fake_cfab: Path, capsys, bookkeeping_modules, tmp_path: Path, contract_text
    ) -> None:
        _setup(bookkeeping_modules, tmp_path)
        _write_contract(fake_cfab, contract_text({1: ["R1-T1"]}))

        _cli(bookkeeping_modules.main, capsys, "lock_contract")

        assert list(_run_state(fake_cfab)["test_contract"].keys()) == [
            "status", "reason", "sha256", "stub_count", "marker_stub_count", "stub_ids",
            "category_counts", "duplicate_ids", "author_attempts", "locked_at",
        ]

    def test_no_marker_retries_once_then_unavailable(
        self, fake_cfab: Path, capsys, bookkeeping_modules, tmp_path: Path, contract_text
    ) -> None:
        _setup(bookkeeping_modules, tmp_path)
        path = _write_contract(fake_cfab, contract_text({1: ["R1-T1"]}, marker=False))

        first = _cli(bookkeeping_modules.main, capsys, "lock_contract")

        assert first["locked"] is False
        assert first["reason"] == "no_marker"
        assert first["action"] == "dispatch_stub_author"
        recorded = _run_state(fake_cfab)["test_contract"]
        assert recorded["author_attempts"] == 1
        assert recorded["status"] is None
        assert _has_write_bits(path)

        second = _cli(bookkeeping_modules.main, capsys, "lock_contract")

        assert second["locked"] is False
        assert second["action"] == "execute"
        assert second["test_contract"] == "none"
        recorded = _run_state(fake_cfab)["test_contract"]
        assert recorded["status"] == "unavailable"
        assert recorded["reason"] == "no_marker"
        assert recorded["author_attempts"] == 2

    def test_missing_file_counts_as_failed_attempt(
        self, fake_cfab: Path, capsys, bookkeeping_modules, tmp_path: Path
    ) -> None:
        _setup(bookkeeping_modules, tmp_path)

        first = _cli(bookkeeping_modules.main, capsys, "lock_contract")
        second = _cli(bookkeeping_modules.main, capsys, "lock_contract")

        assert first["reason"] == "missing"
        assert first["action"] == "dispatch_stub_author"
        assert second["reason"] == "missing"
        assert second["action"] == "execute"
        assert _run_state(fake_cfab)["test_contract"]["status"] == "unavailable"

    def test_zero_stubs_counts_as_failed_attempt(
        self, fake_cfab: Path, capsys, bookkeeping_modules, tmp_path: Path, contract_text
    ) -> None:
        _setup(bookkeeping_modules, tmp_path)
        _write_contract(fake_cfab, contract_text({1: []}))

        first = _cli(bookkeeping_modules.main, capsys, "lock_contract")

        assert first["locked"] is False
        assert first["reason"] == "no_stubs"
        assert first["action"] == "dispatch_stub_author"

    def test_marker_count_mismatch_and_duplicates_are_recorded_not_blocking(
        self, fake_cfab: Path, capsys, bookkeeping_modules, tmp_path: Path, contract_text
    ) -> None:
        _setup(bookkeeping_modules, tmp_path)
        _write_contract(fake_cfab, contract_text({1: ["R1-T1", "R1-T1"]}, marker_count=9))

        payload = _cli(bookkeeping_modules.main, capsys, "lock_contract")

        assert payload["locked"] is True
        recorded = _run_state(fake_cfab)["test_contract"]
        assert recorded["stub_count"] == 1
        assert recorded["marker_stub_count"] == 9
        assert recorded["duplicate_ids"] == ["R1-T1"]

    def test_relock_after_modification_keeps_recorded_hash(
        self, fake_cfab: Path, capsys, bookkeeping_modules, tmp_path: Path, contract_text
    ) -> None:
        _setup(bookkeeping_modules, tmp_path)
        _write_contract(fake_cfab, contract_text({1: ["R1-T1"]}))
        _cli(bookkeeping_modules.main, capsys, "lock_contract")
        original = _run_state(fake_cfab)["test_contract"]
        _write_contract(fake_cfab, contract_text({1: ["R1-T1", "R1-T2"]}))

        payload = _cli(bookkeeping_modules.main, capsys, "lock_contract")

        assert payload["locked"] is True
        assert payload["stub_count"] == 1
        assert _run_state(fake_cfab)["test_contract"] == original

    @pytest.mark.parametrize("status", ["unavailable", "not_applicable"])
    def test_settled_non_locked_status_is_a_no_op(
        self, fake_cfab: Path, capsys, bookkeeping_modules, tmp_path: Path, contract_text, status: str
    ) -> None:
        _setup(bookkeeping_modules, tmp_path, test_contract={"status": status, "reason": "no_marker"})
        _write_contract(fake_cfab, contract_text({1: ["R1-T1"]}))

        payload = _cli(bookkeeping_modules.main, capsys, "lock_contract")

        assert payload["locked"] is False
        assert payload["action"] == "execute"
        assert _run_state(fake_cfab)["test_contract"]["status"] == status

    def test_unknown_run_state_keys_survive_the_patch(
        self, fake_cfab: Path, capsys, bookkeeping_modules, tmp_path: Path, contract_text
    ) -> None:
        _setup(bookkeeping_modules, tmp_path, unknown_extension={"kept": True})
        _write_contract(fake_cfab, contract_text({1: ["R1-T1"]}))

        _cli(bookkeeping_modules.main, capsys, "lock_contract")

        assert _run_state(fake_cfab)["unknown_extension"] == {"kept": True}

    def test_run_state_missing_is_ok_and_exit_0(
        self, fake_cfab: Path, capsys, bookkeeping_modules
    ) -> None:
        payload = _cli(bookkeeping_modules.main, capsys, "lock_contract")

        assert payload["locked"] is False
        assert payload["reason"] == "run_state_missing"
        assert payload["action"] == "execute"

    def test_failed_record_write_never_leaves_an_unrecorded_read_only_file(
        self,
        fake_cfab: Path,
        capsys,
        bookkeeping_modules,
        tmp_path: Path,
        contract_text,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        _setup(bookkeeping_modules, tmp_path)
        path = _write_contract(fake_cfab, contract_text({1: ["R1-T1"]}))

        def refuse(*_a, **_k):
            raise OSError("disk full")

        monkeypatch.setattr(bookkeeping_modules.state, "update_run_state", refuse)

        payload = _cli(bookkeeping_modules.main, capsys, "lock_contract")

        assert payload["locked"] is False
        assert payload["reason"] == "OSError"
        assert payload["action"] == "execute"
        assert _has_write_bits(path)

    def test_chmod_failure_after_recording_still_counts_as_locked(
        self,
        fake_cfab: Path,
        capsys,
        bookkeeping_modules,
        tmp_path: Path,
        contract_text,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        _setup(bookkeeping_modules, tmp_path)
        path = _write_contract(fake_cfab, contract_text({1: ["R1-T1"]}))

        def refuse(*_a, **_k):
            raise PermissionError("read-only filesystem")

        monkeypatch.setattr(bookkeeping_modules.contract.os, "chmod", refuse)

        payload = _cli(bookkeeping_modules.main, capsys, "lock_contract")

        assert payload["locked"] is True
        assert payload["test_contract"] == "locked"
        recorded = _run_state(fake_cfab)["test_contract"]
        assert recorded["status"] == "locked"
        assert recorded["sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
        assert _has_write_bits(path)

    def test_unrecorded_failed_attempt_does_not_ask_for_another_author_run(
        self, fake_cfab: Path, capsys, bookkeeping_modules, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _setup(bookkeeping_modules, tmp_path)

        def refuse(*_a, **_k):
            raise OSError("disk full")

        monkeypatch.setattr(bookkeeping_modules.state, "update_run_state", refuse)

        payload = _cli(bookkeeping_modules.main, capsys, "lock_contract")

        assert payload["action"] == "execute"

    def test_unexpected_failure_still_exits_0(
        self, fake_cfab: Path, capsys, bookkeeping_modules, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def boom(*_a, **_k):
            raise ValueError("synthetic")

        monkeypatch.setattr(bookkeeping_modules.contract, "lock_contract", boom)

        payload = _cli(bookkeeping_modules.main, capsys, "lock_contract")

        assert payload["locked"] is False
        assert payload["reason"] == "ValueError"
        assert payload["action"] == "execute"


class TestR2LockSurvivesAndCleansUp:
    @pytest.mark.parametrize("command", ["post_triage", "fail", "cancel"])
    def test_locked_record_survives_terminal_writes(
        self,
        fake_cfab: Path,
        capsys,
        bookkeeping_modules,
        tmp_path: Path,
        contract_text,
        monkeypatch: pytest.MonkeyPatch,
        command: str,
    ) -> None:
        main = bookkeeping_modules.main
        monkeypatch.setattr(main.diff, "_run_git_diff", lambda *a, **k: "diff --git a/x b/x\n")
        monkeypatch.setattr(main, "_remove_worktree", lambda *a, **k: (True, "removed"))
        _setup(bookkeeping_modules, tmp_path)
        _write_contract(fake_cfab, contract_text({1: ["R1-T1"]}))
        _cli(main, capsys, "lock_contract")
        locked = _run_state(fake_cfab)["test_contract"]

        argv = [command, "--run-id", RUN_ID]
        if command == "post_triage":
            argv += [
                "--worktree-path", str(tmp_path / "wt"),
                "--plan-path", str(tmp_path / "plan.md"),
                "--plan-slug", "1-batch-import",
                "--project-name", "inventory",
                "--project-root", str(tmp_path / "repo"),
                "--base-branch", "main",
                "--dev-branch", "dev-batch-import",
                "--started-at", "2026-01-05T09:00:00+00:00",
            ]
        assert main.main(argv) == 0

        after = _run_state(fake_cfab)["test_contract"]
        assert after["sha256"] == locked["sha256"]
        assert after["stub_count"] == locked["stub_count"]
        assert after["locked_at"] == locked["locked_at"]

    def test_cleanup_removes_run_dir_holding_read_only_contract(
        self, fake_cfab: Path, capsys, bookkeeping_modules, tmp_path: Path, contract_text
    ) -> None:
        _setup(bookkeeping_modules, tmp_path)
        path = _write_contract(fake_cfab, contract_text({1: ["R1-T1"]}))
        _cli(bookkeeping_modules.main, capsys, "lock_contract")
        assert not _has_write_bits(path)

        rc = bookkeeping_modules.main.cmd_cleanup(argparse.Namespace(run_id=RUN_ID, keep_worktree=True))

        assert rc == 0
        payload = json.loads(capsys.readouterr().out.strip())
        assert payload["removed"] is True
        assert not _run_dir(fake_cfab).exists()
