"""Terminal writes (post_triage, fail, cancel) merge onto the prior run-state instead of rebuilding it."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

RUN_ID = "run-0001"
PROJECT_ROOT = "/work/inventory"
WORKTREE = "/work/trees/inventory-run-0001"
PLAN = "/work/plans/1-batch-import-plan.md"
STARTED = "2026-01-05T09:00:00+00:00"

SEEDED = {
    "test_contract": {"status": "locked", "sha256": "ab" * 32, "stub_count": 2},
    "contract_gate": {"result": "pass", "missing": [], "redispatched": False},
    "usage": {"adapter": "none", "status": "empty", "reason": "no_client"},
    "phase_timings": {
        "executing": {"started_at": STARTED, "elapsed_ms": 1200, "cost_usd": 0.5},
    },
    "qc_status": "warnings",
    "triage_status": "partial",
    "requirements": [{"id": 1, "title": "Import a batch of inventory items", "status": "complete"}],
    "total_cost_usd": 0.5,
    "unknown_extension": {"kept": True},
}


def _run_state_path(cfab: Path) -> Path:
    return cfab / "factory" / "runs" / RUN_ID / "run-state.json"


def _read(cfab: Path) -> dict:
    return json.loads(_run_state_path(cfab).read_text(encoding="utf-8"))


def _seed(state, **extra) -> None:
    state.write_run_state(
        RUN_ID,
        status="running",
        phase="triaging",
        project_name="inventory",
        project_root=PROJECT_ROOT,
        worktree_path=WORKTREE,
        plan_path=PLAN,
        base_branch="main",
        dev_branch="dev-batch-import",
        started_at=STARTED,
        model="example-model-a",
        pid=4242,
        last_heartbeat_at=STARTED,
    )
    state.update_run_state(RUN_ID, **{**SEEDED, **extra})


def _post_triage_args(*extra: str) -> list[str]:
    return [
        "post_triage",
        "--run-id", RUN_ID,
        "--worktree-path", WORKTREE,
        "--plan-path", PLAN,
        "--plan-slug", "1-batch-import",
        "--project-name", "inventory",
        "--project-root", PROJECT_ROOT,
        "--base-branch", "main",
        "--dev-branch", "dev-batch-import",
        "--started-at", STARTED,
        *extra,
    ]


def _command_args(command: str, *extra: str) -> list[str]:
    if command == "post_triage":
        return _post_triage_args(*extra)
    return [command, "--run-id", RUN_ID, *extra]


@pytest.fixture
def main(bookkeeping_modules, monkeypatch: pytest.MonkeyPatch):
    main = bookkeeping_modules.main
    monkeypatch.setattr(main.diff, "_run_git_diff", lambda *a, **k: "diff --git a/x b/x\n")
    monkeypatch.setattr(main, "_remove_worktree", lambda *a, **k: (True, "removed"))
    return main


class TestR5FinalizeRunState:
    def test_overrides_win_and_unknown_keys_survive(self, fake_cfab: Path, bookkeeping_modules) -> None:
        state = bookkeeping_modules.state
        _seed(state)

        state.finalize_run_state(
            RUN_ID,
            overrides={"status": "completed", "phase": "complete"},
            fallback={},
        )

        data = _read(fake_cfab)
        assert data["status"] == "completed"
        assert data["phase"] == "complete"
        for key, value in SEEDED.items():
            assert data[key] == value
        assert data["model"] == "example-model-a"

    def test_existing_key_order_kept_and_new_keys_appended(
        self, fake_cfab: Path, bookkeeping_modules
    ) -> None:
        state = bookkeeping_modules.state
        _seed(state)
        before = list(_read(fake_cfab).keys())

        state.finalize_run_state(
            RUN_ID,
            overrides={"status": "failed", "brand_new_key": 1, "phase": "qc"},
            fallback={},
        )

        after = list(_read(fake_cfab).keys())
        assert after == before + ["brand_new_key"]

    def test_missing_prior_writes_fallback_then_patches_remaining_overrides(
        self, fake_cfab: Path, bookkeeping_modules
    ) -> None:
        state = bookkeeping_modules.state
        fallback = dict(
            status="failed",
            phase="executing",
            project_name="",
            project_root="",
            worktree_path="",
            plan_path="",
            base_branch="",
            dev_branch="",
            started_at=STARTED,
            completed_at=STARTED,
        )

        state.finalize_run_state(
            RUN_ID,
            overrides={"status": "failed", "extra_field": [1, 2]},
            fallback=fallback,
        )

        data = _read(fake_cfab)
        assert data["status"] == "failed"
        assert data["requirements"] == []
        assert data["extra_field"] == [1, 2]
        assert list(data.keys())[-1] == "extra_field"

    @pytest.mark.parametrize("corrupt", ["{not json", "[1, 2, 3]", ""])
    def test_unusable_prior_falls_back(
        self, fake_cfab: Path, bookkeeping_modules, corrupt: str
    ) -> None:
        state = bookkeeping_modules.state
        path = _run_state_path(fake_cfab)
        path.parent.mkdir(parents=True)
        path.write_text(corrupt, encoding="utf-8")

        state.finalize_run_state(
            RUN_ID,
            overrides={"status": "cancelled"},
            fallback=dict(
                status="cancelled",
                phase="qc",
                project_name="inventory",
                project_root="",
                worktree_path="",
                plan_path="",
                base_branch="",
                dev_branch="",
                started_at=STARTED,
            ),
        )

        data = _read(fake_cfab)
        assert data["status"] == "cancelled"
        assert data["phase"] == "qc"
        assert data["project_name"] == "inventory"

    def test_read_run_state_returns_none_for_missing_and_corrupt(
        self, fake_cfab: Path, bookkeeping_modules
    ) -> None:
        state = bookkeeping_modules.state
        assert state.read_run_state(RUN_ID) is None
        path = _run_state_path(fake_cfab)
        path.parent.mkdir(parents=True)
        path.write_text("{oops", encoding="utf-8")
        assert state.read_run_state(RUN_ID) is None


class TestR5TerminalCommandsPreserveState:
    @pytest.mark.parametrize("command", ["post_triage", "fail", "cancel"])
    def test_seeded_fields_survive(
        self, fake_cfab: Path, capsys, bookkeeping_modules, main, command: str
    ) -> None:
        _seed(bookkeeping_modules.state)

        rc = main.main(_command_args(command))

        assert rc == 0
        payload = json.loads(capsys.readouterr().out.strip())
        assert payload["ok"] is True
        data = _read(fake_cfab)
        # usage is re-captured at every terminal write; everything else carries forward.
        for key, value in SEEDED.items():
            if key != "usage":
                assert data[key] == value, key
        assert data["usage"]["status"] == "empty"
        assert data["usage"]["reason"] == "no_client"
        assert data["model"] == "example-model-a"
        assert data["pid"] == 4242
        assert data["status"] in {"completed", "failed", "cancelled"}
        assert data["completed_at"] == payload["completed_at"]
        assert data["last_heartbeat_at"] == payload["completed_at"]

    @pytest.mark.parametrize("command,status", [("fail", "failed"), ("cancel", "cancelled")])
    def test_fail_and_cancel_without_phase_keep_prior_phase(
        self, fake_cfab: Path, bookkeeping_modules, main, command: str, status: str
    ) -> None:
        _seed(bookkeeping_modules.state)

        assert main.main(_command_args(command)) == 0

        data = _read(fake_cfab)
        assert data["status"] == status
        assert data["phase"] == "triaging"

    def test_fail_with_phase_overrides(self, fake_cfab: Path, bookkeeping_modules, main) -> None:
        _seed(bookkeeping_modules.state)

        assert main.main(_command_args("fail", "--phase", "qc")) == 0

        assert _read(fake_cfab)["phase"] == "qc"

    @pytest.mark.parametrize("command", ["fail", "cancel"])
    def test_omitted_path_args_do_not_blank_stored_paths(
        self, fake_cfab: Path, bookkeeping_modules, main, command: str
    ) -> None:
        _seed(bookkeeping_modules.state)

        assert main.main(_command_args(command)) == 0

        data = _read(fake_cfab)
        assert data["project_root"] == PROJECT_ROOT
        assert data["worktree_path"] == WORKTREE
        assert data["plan_path"] == PLAN
        assert data["base_branch"] == "main"
        assert data["dev_branch"] == "dev-batch-import"
        assert data["project_name"] == "inventory"
        assert data["started_at"] == STARTED

    def test_empty_string_args_do_not_blank_stored_values(
        self, fake_cfab: Path, bookkeeping_modules, main
    ) -> None:
        _seed(bookkeeping_modules.state)

        rc = main.main(_command_args(
            "fail", "--plan-path", "", "--project-name", "", "--base-branch", "", "--model", "",
        ))

        assert rc == 0
        data = _read(fake_cfab)
        assert data["plan_path"] == PLAN
        assert data["project_name"] == "inventory"
        assert data["base_branch"] == "main"
        assert data["model"] == "example-model-a"

    def test_supplied_args_override_stored_values(
        self, fake_cfab: Path, bookkeeping_modules, main
    ) -> None:
        _seed(bookkeeping_modules.state)

        assert main.main(_command_args("cancel", "--dev-branch", "dev-other", "--pid", "77")) == 0

        data = _read(fake_cfab)
        assert data["dev_branch"] == "dev-other"
        assert data["pid"] == 77

    def test_post_triage_unparseable_reports_keep_prior_verdicts(
        self, fake_cfab: Path, bookkeeping_modules, main
    ) -> None:
        _seed(bookkeeping_modules.state)
        run_dir = _run_state_path(fake_cfab).parent
        (run_dir / "qc-report.md").write_text("# QC\n\nno verdict here\n", encoding="utf-8")
        (run_dir / "triage-report.md").write_text("## Verdict: maybe\n", encoding="utf-8")

        assert main.main(_post_triage_args()) == 0

        data = _read(fake_cfab)
        assert data["qc_status"] == "warnings"
        assert data["triage_status"] == "partial"
        assert data["status"] == "completed"
        assert data["phase"] == "complete"

    def test_post_triage_parsed_verdicts_override(
        self, fake_cfab: Path, bookkeeping_modules, main
    ) -> None:
        _seed(bookkeeping_modules.state)
        run_dir = _run_state_path(fake_cfab).parent
        (run_dir / "qc-report.md").write_text("## Verdict: clean\n", encoding="utf-8")
        (run_dir / "triage-report.md").write_text("## Verdict: unresolved\n", encoding="utf-8")

        assert main.main(_post_triage_args()) == 0

        data = _read(fake_cfab)
        assert data["qc_status"] == "clean"
        assert data["triage_status"] == "unresolved"

    @pytest.mark.parametrize("command", ["post_triage", "fail", "cancel"])
    def test_no_prior_file_falls_back_and_exits_0(
        self, fake_cfab: Path, capsys, main, command: str
    ) -> None:
        rc = main.main(_command_args(command))

        assert rc == 0
        assert json.loads(capsys.readouterr().out.strip())["ok"] is True
        data = _read(fake_cfab)
        assert data["run_id"] == RUN_ID
        assert data["requirements"] == []
        assert data["source"] == "cli"

    @pytest.mark.parametrize("command", ["post_triage", "fail", "cancel"])
    def test_corrupt_prior_file_falls_back_and_exits_0(
        self, fake_cfab: Path, capsys, main, command: str
    ) -> None:
        path = _run_state_path(fake_cfab)
        path.parent.mkdir(parents=True)
        path.write_text("{corrupt", encoding="utf-8")

        rc = main.main(_command_args(command))

        assert rc == 0
        data = _read(fake_cfab)
        assert data["run_id"] == RUN_ID
        assert data["status"] in {"completed", "failed", "cancelled"}

    @pytest.mark.parametrize("command", ["post_triage", "fail", "cancel"])
    def test_existing_key_order_is_kept(
        self, fake_cfab: Path, bookkeeping_modules, main, command: str
    ) -> None:
        _seed(bookkeeping_modules.state)
        before = list(_read(fake_cfab).keys())

        assert main.main(_command_args(command)) == 0

        after = list(_read(fake_cfab).keys())
        assert after[: len(before)] == before

    def test_terminal_file_has_no_trailing_newline(
        self, fake_cfab: Path, bookkeeping_modules, main
    ) -> None:
        _seed(bookkeeping_modules.state)

        assert main.main(_command_args("fail")) == 0

        raw = _run_state_path(fake_cfab).read_text(encoding="utf-8")
        assert not raw.endswith("\n")
        json.loads(raw)
