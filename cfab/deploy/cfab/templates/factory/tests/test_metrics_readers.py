"""The five run-metrics.json paths the review reads resolve for a full run, a not_applicable run and an empty capture.

Renaming any of them breaks /cfab-review, which reads them straight from
the run directory: disputes[].stub_id, disputes[].reason,
contract_gate.missing, contract_gate.hash_ok and contract_gate.result.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

RUN_ID = "run-0001"


def _git(cwd: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)


def _readers(metrics: dict) -> dict:
    gate = metrics["contract_gate"]
    return {
        "disputes[].stub_id": [dispute["stub_id"] for dispute in metrics["disputes"]],
        "disputes[].reason": [dispute["reason"] for dispute in metrics["disputes"]],
        "contract_gate.missing": None if gate is None else gate["missing"],
        "contract_gate.hash_ok": None if gate is None else gate["hash_ok"],
        "contract_gate.result": None if gate is None else gate["result"],
    }


def _assert_reader_shapes(metrics: dict) -> None:
    assert isinstance(metrics["disputes"], list)
    gate = metrics["contract_gate"]
    assert gate is None or isinstance(gate, dict)
    if gate is not None:
        assert isinstance(gate["missing"], list)
        assert gate["hash_ok"] in (True, False, None)
        assert isinstance(gate["result"], str)


def _setup(mods, tmp_path: Path, *, rd_text: str, worktree: Path) -> Path:
    rd = tmp_path / "rd.md"
    rd.write_text(rd_text, encoding="utf-8")
    mods.phases.write_project_json(
        RUN_ID,
        worktree_path=str(worktree),
        project_name="inventory",
        project_root=str(worktree),
        plan_path=str(tmp_path / "plan.md"),
        base_branch="main",
        dev_branch="dev-batch-import",
        phase="executing",
        requirement_count=1,
        rd_path=str(rd),
    )
    mods.state.write_run_state(
        RUN_ID,
        status="running",
        phase="executing",
        project_name="inventory",
        project_root=str(worktree),
        worktree_path=str(worktree),
        plan_path=str(tmp_path / "plan.md"),
        base_branch="main",
        dev_branch="dev-batch-import",
        started_at="2026-01-05T09:00:00+00:00",
    )
    return mods.paths.get_run_dir(RUN_ID)


def _run(main, *argv: str) -> None:
    assert main.main([*argv[:1], "--run-id", RUN_ID, *argv[1:]]) == 0


def _metrics(run_dir: Path) -> dict:
    return json.loads((run_dir / "run-metrics.json").read_text(encoding="utf-8"))


class TestR23MetricsReaderPaths:
    def test_full_run_exposes_disputes_missing_hash_and_result(
        self, fake_cfab: Path, bookkeeping_modules, tmp_path: Path, contract_text
    ) -> None:
        repo = tmp_path / "repo"
        repo.mkdir()
        _git(repo, "init", "-q", "-b", "main")
        for key, value in (("user.email", "t@example.com"), ("user.name", "Test"), ("commit.gpgsign", "false")):
            _git(repo, "config", key, value)
        (repo / "README.md").write_text("inventory\n", encoding="utf-8")
        _git(repo, "add", "-A")
        _git(repo, "commit", "-q", "-m", "base")
        _git(repo, "checkout", "-q", "-b", "dev-batch-import")
        (repo / "import.test.ts").write_text("it('[R1-T1] keeps order', () => {})\n", encoding="utf-8")
        _git(repo, "add", "-A")
        _git(repo, "commit", "-q", "-m", "tests")
        run_dir = _setup(bookkeeping_modules, tmp_path, rd_text="# RD\n\n## Unit Test Plan\n", worktree=repo)
        (run_dir / "test-contract.md").write_text(contract_text({1: ["R1-T1", "R1-T2", "R1-T3"]}), encoding="utf-8")
        (run_dir / "progress.md").write_text(
            "## Requirement 1: A\n\n- **Status**: complete\n- **Dispute**: [R1-T3] the RD allows an empty batch\n",
            encoding="utf-8",
        )
        main = bookkeeping_modules.main
        _run(main, "lock_contract")
        _run(main, "contract_gate")

        _run(main, "fail", "--keep-worktree")

        metrics = _metrics(run_dir)
        _assert_reader_shapes(metrics)
        assert _readers(metrics) == {
            "disputes[].stub_id": ["R1-T3"],
            "disputes[].reason": ["the RD allows an empty batch"],
            "contract_gate.missing": ["R1-T2"],
            "contract_gate.hash_ok": True,
            "contract_gate.result": "missing",
        }

    def test_not_applicable_run_has_a_gate_object_and_no_contract_items(
        self, fake_cfab: Path, bookkeeping_modules, tmp_path: Path
    ) -> None:
        run_dir = _setup(bookkeeping_modules, tmp_path, rd_text="# RD\n\n## Requirements\n", worktree=tmp_path / "wt")
        main = bookkeeping_modules.main
        _run(main, "contract_status")
        _run(main, "contract_gate")

        _run(main, "cancel", "--keep-worktree")

        metrics = _metrics(run_dir)
        _assert_reader_shapes(metrics)
        assert _readers(metrics) == {
            "disputes[].stub_id": [],
            "disputes[].reason": [],
            "contract_gate.missing": [],
            "contract_gate.hash_ok": None,
            "contract_gate.result": "not_applicable",
        }
        assert metrics["test_contract"]["status"] == "not_applicable"

    def test_empty_capture_without_a_gate_has_null_gate_and_empty_disputes(
        self, fake_cfab: Path, bookkeeping_modules, tmp_path: Path
    ) -> None:
        run_dir = _setup(bookkeeping_modules, tmp_path, rd_text="# RD\n", worktree=tmp_path / "wt")

        _run(bookkeeping_modules.main, "fail", "--keep-worktree")

        metrics = _metrics(run_dir)
        _assert_reader_shapes(metrics)
        assert metrics["contract_gate"] is None
        assert metrics["disputes"] == []
        assert metrics["usage"]["status"] == "empty"
