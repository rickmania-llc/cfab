"""Contract surfaces that must not move: the PHASES whitelist and the project.json key set."""

from __future__ import annotations

import json
from pathlib import Path

RUN_ID = "run-0001"
BASELINE_KEYS = [
    "schemaVersion", "runId", "projectName", "projectRoot", "worktreePath", "planPath",
    "baseBranch", "devBranch", "phase", "requirementCount", "rdPath", "qcStatus",
    "triageStatus", "updatedAt",
]


def _write_project_json(phases, tmp_path: Path, **optional) -> Path:
    return phases.write_project_json(
        RUN_ID,
        worktree_path=str(tmp_path / "wt"),
        project_name="inventory",
        project_root=str(tmp_path / "repo"),
        plan_path=str(tmp_path / "plan.md"),
        base_branch="main",
        dev_branch="dev-batch-import",
        phase="executing",
        requirement_count=2,
        **optional,
    )


class TestR17Invariants:
    def test_phases_whitelist_is_unchanged(self, bookkeeping_modules) -> None:
        assert bookkeeping_modules.phases.PHASES == ["initialized", "executing", "qc", "triaging", "testing", "complete"]

    def test_project_json_emits_exactly_the_baseline_keys(
        self, fake_cfab: Path, bookkeeping_modules, tmp_path: Path
    ) -> None:
        path = _write_project_json(
            bookkeeping_modules.phases, tmp_path, rd_path="/rd.md", qc_status="clean", triage_status="clean"
        )

        assert list(json.loads(path.read_text(encoding="utf-8"))) == BASELINE_KEYS

    def test_project_json_without_optional_fields(
        self, fake_cfab: Path, bookkeeping_modules, tmp_path: Path
    ) -> None:
        path = _write_project_json(bookkeeping_modules.phases, tmp_path)

        optional = {"rdPath", "qcStatus", "triageStatus"}
        assert list(json.loads(path.read_text(encoding="utf-8"))) == [k for k in BASELINE_KEYS if k not in optional]

    def test_contract_commands_never_touch_project_json(
        self, fake_cfab: Path, capsys, bookkeeping_modules, tmp_path: Path, contract_text
    ) -> None:
        rd = tmp_path / "rd.md"
        rd.write_text("# RD\n\n## Unit Test Plan\n", encoding="utf-8")
        path = _write_project_json(bookkeeping_modules.phases, tmp_path, rd_path=str(rd))
        bookkeeping_modules.state.write_run_state(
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
        (path.parent / "test-contract.md").write_text(contract_text({1: ["R1-T1"]}), encoding="utf-8")
        before = path.read_bytes()

        for command in ("contract_status", "lock_contract", "contract_gate"):
            assert bookkeeping_modules.main.main([command, "--run-id", RUN_ID]) == 0

        assert path.read_bytes() == before
        run_state = json.loads((path.parent / "run-state.json").read_text(encoding="utf-8"))
        assert run_state["phase"] == "executing"
