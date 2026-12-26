"""Run-state stays additive: the phase and status vocabularies are unchanged and a full run keeps every baseline key."""

from __future__ import annotations

import json
from pathlib import Path

from tests.git_helpers import make_repo

BASELINE_KEYS = [
    "run_id", "status", "phase", "model", "project_name", "project_root", "worktree_path", "plan_path",
    "base_branch", "dev_branch", "started_at", "completed_at", "total_cost_usd", "qc_status", "triage_status",
    "phase_timings", "pid", "last_seq", "source", "last_heartbeat_at", "requirements", "usage",
]
RUN_ID = "abcdef12-0000-0000-0000-000000000002"


def test_R28_T1_ac23_phases_and_terminal_statuses_are_unchanged(bookkeeping_modules) -> None:
    assert bookkeeping_modules.phases.PHASES == ["initialized", "executing", "qc", "triaging", "testing", "complete"]
    assert bookkeeping_modules.state.TERMINAL_STATUSES == {"completed", "failed", "cancelled"}


def test_R28_T6_ac23_a_full_run_keeps_every_baseline_key_and_shape(bookkeeping_modules, fake_cfab, tmp_path, capsys) -> None:
    repo = make_repo(tmp_path / "repo")
    config = tmp_path / "config.json"
    config.write_text(json.dumps({"model_tiers": {"lens": "opus"}}), encoding="utf-8")
    main = bookkeeping_modules.main
    common = ["--project-name", "inventory", "--project-root", str(repo), "--plan-path", str(tmp_path / "plan.md"),
              "--base-branch", "main", "--dev-branch", "dev-batch-import"]

    assert main.main(["bootstrap", "--run-id", RUN_ID, *common, "--client", "claude-code", "--config", str(config)]) == 0
    worktree = bookkeeping_modules.paths.get_worktree_path("inventory", RUN_ID)
    assert main.main(["post_triage", "--run-id", RUN_ID, *common, "--worktree-path", str(worktree),
                      "--plan-slug", "1-plan", "--started-at", "2026-01-05T09:00:00+00:00",
                      "--client", "claude-code", "--config", str(config)]) == 0
    capsys.readouterr()

    data = json.loads((fake_cfab / "factory/runs" / RUN_ID / "run-state.json").read_text(encoding="utf-8"))
    assert set(BASELINE_KEYS) <= set(data)
    assert isinstance(data["requirements"], list) and isinstance(data["phase_timings"], dict)
    assert isinstance(data["total_cost_usd"], (int, float)) and not isinstance(data["total_cost_usd"], bool)
    assert isinstance(data["usage"], dict) and data["status"] == "completed"


TESTING_PHASES = ["initialized", "executing", "qc", "triaging", "testing", "complete"]
CFAB_ROOT = Path(__file__).resolve().parents[6]
PHASE_RUN = "r1"


def _triaging_run(mods, tmp_path: Path) -> Path:
    mods.phases.write_project_json(
        PHASE_RUN, worktree_path=str(tmp_path / "wt"), project_name="inventory", project_root=str(tmp_path / "repo"),
        plan_path=str(tmp_path / "plan.md"), base_branch="main", dev_branch="dev-batch-import", phase="triaging",
    )
    mods.state.write_run_state(
        PHASE_RUN, status="running", phase="triaging", project_name="inventory", project_root=str(tmp_path / "repo"),
        worktree_path=str(tmp_path / "wt"), plan_path=str(tmp_path / "plan.md"), base_branch="main",
        dev_branch="dev-batch-import", started_at="2026-01-05T09:00:00+00:00",
    )
    return mods.paths.get_run_dir(PHASE_RUN)


def _advance(main, capsys, phase: str) -> tuple[int, dict]:
    rc = main.main(["advance_phase", "--run-id", PHASE_RUN, "--phase", phase])
    return rc, json.loads(capsys.readouterr().out.strip().splitlines()[-1])


def test_R8_T1_fr9_phases_gain_testing_between_triaging_and_complete(bookkeeping_modules) -> None:
    assert bookkeeping_modules.phases.PHASES == TESTING_PHASES


def test_R8_T3_fr9_advance_phase_to_testing_updates_project_json_and_run_state(
    bookkeeping_modules, fake_cfab, tmp_path, capsys
) -> None:
    run_dir = _triaging_run(bookkeeping_modules, tmp_path)

    rc, payload = _advance(bookkeeping_modules.main, capsys, "testing")

    assert rc == 0
    assert payload["ok"] is True and payload["phase"] == "testing"
    assert json.loads((run_dir / "project.json").read_text(encoding="utf-8"))["phase"] == "testing"
    assert json.loads((run_dir / "run-state.json").read_text(encoding="utf-8"))["phase"] == "testing"


def test_R8_T4_fr9_unknown_phase_exits_2_and_changes_nothing(bookkeeping_modules, fake_cfab, tmp_path, capsys) -> None:
    run_dir = _triaging_run(bookkeeping_modules, tmp_path)

    rc, payload = _advance(bookkeeping_modules.main, capsys, "testingx")

    assert rc == 2
    assert payload["ok"] is False
    assert json.loads((run_dir / "project.json").read_text(encoding="utf-8"))["phase"] == "triaging"


def test_R8_T5_fr9_run_status_vocabulary_is_unchanged(bookkeeping_modules, fake_cfab, tmp_path, capsys) -> None:
    run_dir = _triaging_run(bookkeeping_modules, tmp_path)

    rc, _ = _advance(bookkeeping_modules.main, capsys, "testing")

    assert rc == 0
    assert bookkeeping_modules.state.TERMINAL_STATUSES == {"completed", "failed", "cancelled"}
    assert json.loads((run_dir / "run-state.json").read_text(encoding="utf-8"))["status"] == "running"


def test_R8_T6_fr9_project_json_contract_doc_lists_six_phases_in_order() -> None:
    doc = (Path(__file__).resolve().parents[1] / "project-json-contract.md").read_text(encoding="utf-8")
    section = doc.split("## PHASES whitelist", 1)[1].split("\n---", 1)[0]
    listed = json.loads(section.split("```", 2)[1].strip())

    assert listed == TESTING_PHASES
    rows = [line.split("`")[1] for line in section.splitlines() if line.startswith("| `")]
    assert rows == TESTING_PHASES
    assert "Drift callout" in doc and "factory_bookkeeping/phases.py" in doc
