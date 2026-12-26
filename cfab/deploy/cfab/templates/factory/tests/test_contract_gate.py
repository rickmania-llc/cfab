"""contract_gate: stub-id coverage over lines added on the dev branch, the hash check, and the one re-dispatch."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import pytest

RUN_ID = "run-0001"
RD_WITH_PLAN = "# RD\n\n## Unit Test Plan\n\n### 3. Scenarios\n"
RD_WITHOUT_PLAN = "# RD\n\n## Requirements\n"
STUBS = {1: ["R1-T1", "R1-T2"], 2: ["R2-T1"]}


def _git(cwd: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)


def _commit(worktree: Path, name: str, content: str) -> None:
    path = worktree / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    _git(worktree, "add", name)
    _git(worktree, "commit", "-q", "-m", f"add {name}")


@pytest.fixture
def worktree(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    for key, value in (("user.email", "t@example.com"), ("user.name", "Test"), ("commit.gpgsign", "false")):
        _git(repo, "config", key, value)
    (repo / ".gitignore").write_text("ignored/\n", encoding="utf-8")
    (repo / "inventory_test.py").write_text(
        "def test_R1_T1_from_an_earlier_run():\n    pass\n\n# [R1-T2] from an earlier run\n",
        encoding="utf-8",
    )
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "base")
    wt = tmp_path / "wt"
    _git(repo, "worktree", "add", "-q", "-b", "dev-batch-import", str(wt), "main")
    return wt


def _run_dir(cfab: Path) -> Path:
    return cfab / "factory" / "runs" / RUN_ID


def _run_state(cfab: Path) -> dict:
    return json.loads((_run_dir(cfab) / "run-state.json").read_text(encoding="utf-8"))


def _cli(main, capsys, command: str = "contract_gate", *extra: str) -> dict:
    rc = main.main([command, "--run-id", RUN_ID, *extra])
    assert rc == 0
    payload = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert payload["ok"] is True
    return payload


def _setup(mods, tmp_path: Path, worktree: Path | None, *, rd_text: str = RD_WITH_PLAN, base: str = "main") -> None:
    rd = tmp_path / "rd.md"
    rd.write_text(rd_text, encoding="utf-8")
    wt = str(worktree) if worktree else str(tmp_path / "gone")
    mods.phases.write_project_json(
        RUN_ID,
        worktree_path=wt,
        project_name="inventory",
        project_root=str(tmp_path / "repo"),
        plan_path=str(tmp_path / "plan.md"),
        base_branch=base,
        dev_branch="dev-batch-import",
        phase="executing",
        requirement_count=2,
        rd_path=str(rd),
    )
    mods.state.write_run_state(
        RUN_ID,
        status="running",
        phase="executing",
        project_name="inventory",
        project_root=str(tmp_path / "repo"),
        worktree_path=wt,
        plan_path=str(tmp_path / "plan.md"),
        base_branch=base,
        dev_branch="dev-batch-import",
        started_at="2026-01-05T09:00:00+00:00",
    )


def _lock(mods, capsys, cfab: Path, contract_text, stubs=STUBS) -> Path:
    path = _run_dir(cfab) / "test-contract.md"
    path.write_text(contract_text(stubs), encoding="utf-8")
    assert _cli(mods.main, capsys, "lock_contract")["locked"] is True
    return path


def _progress(cfab: Path, body: str) -> None:
    (_run_dir(cfab) / "progress.md").write_text(body, encoding="utf-8")


class TestR3FindTags:
    @pytest.mark.parametrize(
        "text,expected",
        [
            ("it('[R3-T4] rejects a batch', () => {})", {"R3-T4"}),
            ("def test_R3_T4_rejects_batch():", {"R3-T4"}),
            ("func TestR3_T4Rejects(t *testing.T)", {"R3-T4"}),
            ("def testR1_T1():", {"R1-T1"}),
            ("R12_T3", {"R12-T3"}),
            ("XR1_T1", set()),
            ("R1_T10", {"R1-T10"}),
            ("[R0-T1] [R1-T0] R01_T1", set()),
            ("[r1-t1] r1_t1", set()),
        ],
    )
    def test_tag_forms(self, bookkeeping_modules, text: str, expected: set) -> None:
        assert bookkeeping_modules.contract.find_tags(text) == expected

    def test_identifier_tag_does_not_satisfy_a_different_id(self, bookkeeping_modules) -> None:
        found = bookkeeping_modules.contract.find_tags("def test_R12_T3_totals():")

        assert "R1-T3" not in found
        assert "R12-T30" not in found


class TestR3ContractGate:
    def test_bracket_tags_on_the_dev_branch_pass(
        self, fake_cfab: Path, capsys, bookkeeping_modules, tmp_path: Path, worktree: Path, contract_text
    ) -> None:
        _setup(bookkeeping_modules, tmp_path, worktree)
        _lock(bookkeeping_modules, capsys, fake_cfab, contract_text)
        _commit(worktree, "import.test.ts", "it('[R1-T1] a', () => {})\nit('[R1-T2] b', () => {})\nit('[R2-T1] c', () => {})\n")

        payload = _cli(bookkeeping_modules.main, capsys)

        assert payload == {
            "ok": True, "command": "contract_gate", "run_id": RUN_ID,
            "result": "pass", "hash_ok": True, "missing": [], "redispatch": False,
        }
        gate = _run_state(fake_cfab)["contract_gate"]
        assert gate["covered"] == ["R1-T1", "R1-T2", "R2-T1"]
        assert gate["scan_scope"] == "added_lines"
        assert gate["attempt"] == 1
        assert gate["redispatched"] is False

    def test_identifier_tags_and_a_mix_pass(
        self, fake_cfab: Path, capsys, bookkeeping_modules, tmp_path: Path, worktree: Path, contract_text
    ) -> None:
        _setup(bookkeeping_modules, tmp_path, worktree)
        _lock(bookkeeping_modules, capsys, fake_cfab, contract_text)
        _commit(worktree, "tests/test_import.py", "def test_R1_T1_order():\n    pass\n\ndef test_R1_T2_shape():\n    pass\n")
        _commit(worktree, "reconcile.test.ts", "it('[R2-T1] remainder', () => {})\n")

        payload = _cli(bookkeeping_modules.main, capsys)

        assert payload["result"] == "pass"

    def test_disputed_ids_are_not_missing_and_may_also_be_covered(
        self, fake_cfab: Path, capsys, bookkeeping_modules, tmp_path: Path, worktree: Path, contract_text
    ) -> None:
        _setup(bookkeeping_modules, tmp_path, worktree)
        _lock(bookkeeping_modules, capsys, fake_cfab, contract_text)
        _commit(worktree, "import.test.ts", "it('[R1-T1] a', () => {})\n")
        _progress(
            fake_cfab,
            "## Requirement 1: A\n\n- **Status**: complete\n"
            "- **Dispute**: [R1-T1] the RD allows reordering\n"
            "- **Dispute**: [R1-T2] the pinned value contradicts the RD\n"
            "- **Dispute**: [R2-T1] unsatisfiable as written\n",
        )

        payload = _cli(bookkeeping_modules.main, capsys)

        assert payload["result"] == "pass"
        gate = _run_state(fake_cfab)["contract_gate"]
        assert gate["covered"] == ["R1-T1"]
        assert gate["disputed"] == ["R1-T1", "R1-T2", "R2-T1"]
        assert gate["missing"] == []

    def test_missing_ids_redispatch_exactly_once(
        self, fake_cfab: Path, capsys, bookkeeping_modules, tmp_path: Path, worktree: Path, contract_text
    ) -> None:
        _setup(bookkeeping_modules, tmp_path, worktree)
        _lock(bookkeeping_modules, capsys, fake_cfab, contract_text)
        _commit(worktree, "reconcile.test.ts", "it('[R2-T1] remainder', () => {})\n")
        main = bookkeeping_modules.main

        first = _cli(main, capsys)

        assert first["result"] == "missing"
        assert first["missing"] == ["R1-T1", "R1-T2"]
        assert first["redispatch"] is True
        gate = _run_state(fake_cfab)["contract_gate"]
        assert gate["attempt"] == 1
        assert gate["redispatched"] is True
        first_checked = gate["first_checked_at"]

        second = _cli(main, capsys)

        assert second["redispatch"] is False
        assert second["missing"] == ["R1-T1", "R1-T2"]
        gate = _run_state(fake_cfab)["contract_gate"]
        assert gate["attempt"] == 2
        assert gate["redispatched"] is True
        assert gate["first_checked_at"] == first_checked

        third = _cli(main, capsys)

        assert third["redispatch"] is False

    def test_tags_committed_before_the_branch_point_do_not_count(
        self, fake_cfab: Path, capsys, bookkeeping_modules, tmp_path: Path, worktree: Path, contract_text
    ) -> None:
        _setup(bookkeeping_modules, tmp_path, worktree)
        _lock(bookkeeping_modules, capsys, fake_cfab, contract_text)

        payload = _cli(bookkeeping_modules.main, capsys)

        assert payload["missing"] == ["R1-T1", "R1-T2", "R2-T1"]

    def test_unstaged_edits_and_untracked_files_count(
        self, fake_cfab: Path, capsys, bookkeeping_modules, tmp_path: Path, worktree: Path, contract_text
    ) -> None:
        _setup(bookkeeping_modules, tmp_path, worktree)
        _lock(bookkeeping_modules, capsys, fake_cfab, contract_text)
        with open(worktree / "inventory_test.py", "a", encoding="utf-8") as fh:
            fh.write("\ndef test_R1_T1_now_on_the_branch():\n    pass\n")
        (worktree / "new.test.ts").write_text("it('[R1-T2] untracked', () => {})\n", encoding="utf-8")
        (worktree / "staged.test.ts").write_text("it('[R2-T1] staged', () => {})\n", encoding="utf-8")
        _git(worktree, "add", "staged.test.ts")

        payload = _cli(bookkeeping_modules.main, capsys)

        assert payload["result"] == "pass"

    def test_plus_prefixed_added_line_still_counts(
        self, fake_cfab: Path, capsys, bookkeeping_modules, tmp_path: Path, worktree: Path, contract_text
    ) -> None:
        _setup(bookkeeping_modules, tmp_path, worktree)
        _lock(bookkeeping_modules, capsys, fake_cfab, contract_text, stubs={1: ["R1-T1"]})
        _commit(worktree, "counter.c", "++ [R1-T1] increments before use\n")

        assert _cli(bookkeeping_modules.main, capsys)["result"] == "pass"

    def test_oversized_and_ignored_untracked_files_are_skipped(
        self, fake_cfab: Path, capsys, bookkeeping_modules, tmp_path: Path, worktree: Path, contract_text
    ) -> None:
        _setup(bookkeeping_modules, tmp_path, worktree)
        _lock(bookkeeping_modules, capsys, fake_cfab, contract_text)
        (worktree / "big.test.ts").write_text("it('[R1-T1] big', () => {})\n" + "x" * (1024 * 1024 + 10), encoding="utf-8")
        (worktree / "ignored").mkdir()
        (worktree / "ignored" / "hidden.test.ts").write_text("it('[R1-T2] ignored', () => {})\n", encoding="utf-8")

        payload = _cli(bookkeeping_modules.main, capsys)

        assert payload["missing"] == ["R1-T1", "R1-T2", "R2-T1"]

    @pytest.mark.skipif(os.geteuid() == 0, reason="root can read a mode-000 file")
    def test_unreadable_untracked_file_is_skipped(
        self, fake_cfab: Path, capsys, bookkeeping_modules, tmp_path: Path, worktree: Path, contract_text
    ) -> None:
        _setup(bookkeeping_modules, tmp_path, worktree)
        _lock(bookkeeping_modules, capsys, fake_cfab, contract_text)
        _commit(worktree, "a.test.ts", "it('[R1-T1] a', () => {})\n")
        unreadable = worktree / "b.test.ts"
        unreadable.write_text("it('[R1-T2] b', () => {})\n", encoding="utf-8")
        os.chmod(unreadable, 0)
        try:
            payload = _cli(bookkeeping_modules.main, capsys)
        finally:
            os.chmod(unreadable, 0o644)

        assert payload["result"] == "missing"
        assert payload["missing"] == ["R1-T2", "R2-T1"]
        assert _run_state(fake_cfab)["contract_gate"]["scan_scope"] == "added_lines"

    def test_uppercase_prefixed_identifier_does_not_count(
        self, fake_cfab: Path, capsys, bookkeeping_modules, tmp_path: Path, worktree: Path, contract_text
    ) -> None:
        _setup(bookkeeping_modules, tmp_path, worktree)
        _lock(bookkeeping_modules, capsys, fake_cfab, contract_text, stubs={1: ["R1-T1"], 12: ["R12-T3"]})
        _commit(worktree, "t.py", "XR1_T1 = 1\ndef test_R12_T30():\n    pass\n")

        payload = _cli(bookkeeping_modules.main, capsys)

        assert payload["missing"] == ["R1-T1", "R12-T3"]

    def test_modified_contract_is_a_violation_but_still_scanned(
        self, fake_cfab: Path, capsys, bookkeeping_modules, tmp_path: Path, worktree: Path, contract_text
    ) -> None:
        _setup(bookkeeping_modules, tmp_path, worktree)
        path = _lock(bookkeeping_modules, capsys, fake_cfab, contract_text)
        os.chmod(path, 0o644)
        path.write_text(contract_text({1: ["R1-T1"]}), encoding="utf-8")
        _commit(worktree, "a.test.ts", "it('[R1-T1] a', () => {})\n")

        payload = _cli(bookkeeping_modules.main, capsys)

        assert payload["result"] == "violation"
        assert payload["hash_ok"] is False
        assert payload["missing"] == ["R1-T2", "R2-T1"]
        assert payload["redispatch"] is True

    def test_deleted_contract_is_a_violation_without_redispatch(
        self, fake_cfab: Path, capsys, bookkeeping_modules, tmp_path: Path, worktree: Path, contract_text
    ) -> None:
        _setup(bookkeeping_modules, tmp_path, worktree)
        path = _lock(bookkeeping_modules, capsys, fake_cfab, contract_text)
        os.chmod(path, 0o644)
        path.unlink()

        payload = _cli(bookkeeping_modules.main, capsys)

        assert payload["result"] == "violation"
        assert payload["hash_ok"] is False
        assert payload["missing"] == ["R1-T1", "R1-T2", "R2-T1"]
        assert payload["redispatch"] is False

    @pytest.mark.parametrize(
        "recorded,expected",
        [
            ({"status": "not_applicable", "reason": "no_unit_test_plan"}, "not_applicable"),
            ({"status": "unavailable", "reason": "no_marker"}, "skipped"),
            ({"status": None, "reason": "no_marker", "author_attempts": 1}, "skipped"),
        ],
    )
    def test_no_locked_contract_means_no_scan(
        self,
        fake_cfab: Path,
        capsys,
        bookkeeping_modules,
        tmp_path: Path,
        worktree: Path,
        monkeypatch: pytest.MonkeyPatch,
        recorded: dict,
        expected: str,
    ) -> None:
        _setup(bookkeeping_modules, tmp_path, worktree)
        bookkeeping_modules.state.update_run_state(RUN_ID, test_contract=recorded)

        def no_scan(*_a, **_k):
            raise AssertionError("the gate must not scan without a locked contract")

        monkeypatch.setattr(bookkeeping_modules.contract, "scan_tags", no_scan)

        payload = _cli(bookkeeping_modules.main, capsys)

        assert payload["result"] == expected
        assert payload["hash_ok"] is None
        assert payload["redispatch"] is False
        gate = _run_state(fake_cfab)["contract_gate"]
        assert gate["scan_scope"] == "none"
        if expected == "skipped":
            assert gate["reason"] == "contract_unavailable"

    @pytest.mark.parametrize("rd_text,expected", [(RD_WITHOUT_PLAN, "not_applicable"), (RD_WITH_PLAN, "skipped")])
    def test_no_test_contract_key_follows_the_rd(
        self, fake_cfab: Path, capsys, bookkeeping_modules, tmp_path: Path, worktree: Path, rd_text: str, expected: str
    ) -> None:
        _setup(bookkeeping_modules, tmp_path, worktree, rd_text=rd_text)

        payload = _cli(bookkeeping_modules.main, capsys)

        assert payload["result"] == expected
        assert "test_contract" not in _run_state(fake_cfab)

    def test_merge_base_failure_falls_back_to_a_worktree_scan(
        self, fake_cfab: Path, capsys, bookkeeping_modules, tmp_path: Path, worktree: Path, contract_text
    ) -> None:
        _setup(bookkeeping_modules, tmp_path, worktree, base="no-such-branch")
        _lock(bookkeeping_modules, capsys, fake_cfab, contract_text)
        (worktree / "late.test.ts").write_text("it('[R2-T1] untracked', () => {})\n", encoding="utf-8")

        payload = _cli(bookkeeping_modules.main, capsys)

        gate = _run_state(fake_cfab)["contract_gate"]
        assert gate["scan_scope"] == "worktree"
        assert payload["result"] == "pass"

    def test_missing_worktree_is_an_error_and_exit_0(
        self, fake_cfab: Path, capsys, bookkeeping_modules, tmp_path: Path, contract_text
    ) -> None:
        _setup(bookkeeping_modules, tmp_path, None)
        _lock(bookkeeping_modules, capsys, fake_cfab, contract_text)

        payload = _cli(bookkeeping_modules.main, capsys)

        assert payload["result"] == "error"
        assert payload["redispatch"] is False
        gate = _run_state(fake_cfab)["contract_gate"]
        assert gate["reason"] == "worktree_missing"
        assert gate["hash_ok"] is True

    def test_subprocess_raising_is_an_error_and_exit_0(
        self,
        fake_cfab: Path,
        capsys,
        bookkeeping_modules,
        tmp_path: Path,
        worktree: Path,
        contract_text,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        _setup(bookkeeping_modules, tmp_path, worktree)
        _lock(bookkeeping_modules, capsys, fake_cfab, contract_text)

        def explode(*_a, **_k):
            raise RuntimeError("synthetic")

        monkeypatch.setattr(bookkeeping_modules.contract.subprocess, "run", explode)

        payload = _cli(bookkeeping_modules.main, capsys)

        assert payload["result"] == "error"
        assert payload["redispatch"] is False
        assert _run_state(fake_cfab)["contract_gate"]["reason"] == "RuntimeError"

    def test_every_git_failure_including_the_fallback_is_an_error(
        self,
        fake_cfab: Path,
        capsys,
        bookkeeping_modules,
        tmp_path: Path,
        worktree: Path,
        contract_text,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        _setup(bookkeeping_modules, tmp_path, worktree)
        _lock(bookkeeping_modules, capsys, fake_cfab, contract_text)

        def git_fails(cmd, **_k):
            raise subprocess.CalledProcessError(128, cmd)

        monkeypatch.setattr(bookkeeping_modules.contract.subprocess, "run", git_fails)

        payload = _cli(bookkeeping_modules.main, capsys)

        assert payload["result"] == "error"
        assert _run_state(fake_cfab)["contract_gate"]["reason"] == "CalledProcessError"

    @pytest.mark.parametrize("tamper,hash_ok", [(False, True), (True, False)])
    def test_failed_scans_keep_the_hash_verdict(
        self,
        fake_cfab: Path,
        capsys,
        bookkeeping_modules,
        tmp_path: Path,
        worktree: Path,
        contract_text,
        monkeypatch: pytest.MonkeyPatch,
        tamper: bool,
        hash_ok: bool,
    ) -> None:
        _setup(bookkeeping_modules, tmp_path, worktree)
        path = _lock(bookkeeping_modules, capsys, fake_cfab, contract_text)
        if tamper:
            os.chmod(path, 0o644)
            path.write_text(contract_text({1: ["R1-T1"]}), encoding="utf-8")

        def git_fails(cmd, **_k):
            raise subprocess.CalledProcessError(128, cmd)

        monkeypatch.setattr(bookkeeping_modules.contract.subprocess, "run", git_fails)

        payload = _cli(bookkeeping_modules.main, capsys)

        assert payload["result"] == "error"
        assert payload["hash_ok"] is hash_ok
        assert payload["redispatch"] is False
        gate = _run_state(fake_cfab)["contract_gate"]
        assert gate["hash_ok"] is hash_ok
        assert gate["reason"] == "CalledProcessError"

    def test_dispute_read_failure_keeps_the_hash_verdict(
        self,
        fake_cfab: Path,
        capsys,
        bookkeeping_modules,
        tmp_path: Path,
        worktree: Path,
        contract_text,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        _setup(bookkeeping_modules, tmp_path, worktree)
        _lock(bookkeeping_modules, capsys, fake_cfab, contract_text)

        def boom(*_a, **_k):
            raise RuntimeError("synthetic")

        monkeypatch.setattr(bookkeeping_modules.progress, "parse_disputes", boom)

        payload = _cli(bookkeeping_modules.main, capsys)

        assert payload["result"] == "error"
        assert payload["hash_ok"] is True
        assert payload["redispatch"] is False
        assert _run_state(fake_cfab)["contract_gate"]["reason"] == "RuntimeError"

    def test_unexpected_evaluation_failure_is_an_error_and_exit_0(
        self,
        fake_cfab: Path,
        capsys,
        bookkeeping_modules,
        tmp_path: Path,
        worktree: Path,
        contract_text,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        _setup(bookkeeping_modules, tmp_path, worktree)
        _lock(bookkeeping_modules, capsys, fake_cfab, contract_text)

        def boom(*_a, **_k):
            raise RuntimeError("synthetic")

        monkeypatch.setattr(bookkeeping_modules.contract, "_evaluate_gate", boom)

        payload = _cli(bookkeeping_modules.main, capsys)

        assert payload["result"] == "error"
        assert payload["redispatch"] is False
        assert _run_state(fake_cfab)["contract_gate"]["reason"] == "RuntimeError"

    def test_grep_exit_code_above_one_is_a_failure(
        self, bookkeeping_modules, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        contract = bookkeeping_modules.contract
        monkeypatch.setattr(
            contract.subprocess, "run",
            lambda cmd, **_k: subprocess.CompletedProcess(cmd, 2, b"", b"fatal"),
        )

        with pytest.raises(subprocess.CalledProcessError):
            contract._grep_worktree(tmp_path)

    def test_grep_without_matches_is_an_empty_set(
        self, bookkeeping_modules, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        contract = bookkeeping_modules.contract
        monkeypatch.setattr(
            contract.subprocess, "run",
            lambda cmd, **_k: subprocess.CompletedProcess(cmd, 1, b"", b""),
        )

        assert contract._grep_worktree(tmp_path) == set()

    def test_run_state_missing_is_an_error_and_exit_0(self, fake_cfab: Path, capsys, bookkeeping_modules) -> None:
        payload = _cli(bookkeeping_modules.main, capsys)

        assert payload["result"] == "error"
        assert payload["redispatch"] is False

    def test_unrecorded_authorisation_is_withheld(
        self,
        fake_cfab: Path,
        capsys,
        bookkeeping_modules,
        tmp_path: Path,
        worktree: Path,
        contract_text,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        _setup(bookkeeping_modules, tmp_path, worktree)
        _lock(bookkeeping_modules, capsys, fake_cfab, contract_text)

        def refuse(*_a, **_k):
            raise OSError("disk full")

        monkeypatch.setattr(bookkeeping_modules.state, "update_run_state", refuse)

        payload = _cli(bookkeeping_modules.main, capsys)

        assert payload["result"] == "missing"
        assert payload["redispatch"] is False

    def test_unexpected_failure_in_the_command_still_exits_0(
        self, fake_cfab: Path, capsys, bookkeeping_modules, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def boom(*_a, **_k):
            raise KeyError("synthetic")

        monkeypatch.setattr(bookkeeping_modules.contract, "run_gate", boom)

        payload = _cli(bookkeeping_modules.main, capsys)

        assert payload["result"] == "error"
        assert payload["redispatch"] is False

    def test_record_keys_are_in_schema_order(
        self, fake_cfab: Path, capsys, bookkeeping_modules, tmp_path: Path, worktree: Path, contract_text
    ) -> None:
        _setup(bookkeeping_modules, tmp_path, worktree)
        _lock(bookkeeping_modules, capsys, fake_cfab, contract_text)

        _cli(bookkeeping_modules.main, capsys)

        assert list(_run_state(fake_cfab)["contract_gate"].keys()) == [
            "result", "reason", "hash_ok", "covered", "disputed", "missing", "scan_scope",
            "attempt", "redispatched", "first_checked_at", "checked_at",
        ]

    def test_gate_result_survives_heartbeat_and_advance_phase(
        self, fake_cfab: Path, capsys, bookkeeping_modules, tmp_path: Path, worktree: Path, contract_text
    ) -> None:
        _setup(bookkeeping_modules, tmp_path, worktree)
        _lock(bookkeeping_modules, capsys, fake_cfab, contract_text)
        _cli(bookkeeping_modules.main, capsys)
        gate = _run_state(fake_cfab)["contract_gate"]

        _cli(bookkeeping_modules.main, capsys, "heartbeat")
        _cli(bookkeeping_modules.main, capsys, "advance_phase", "--phase", "qc")

        assert _run_state(fake_cfab)["contract_gate"] == gate
