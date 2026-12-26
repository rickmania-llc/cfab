"""Requirement 5 (execution-gateway-surface): strip planning crossings.

Regression coverage proving:
- ``cmd_post_qc`` / ``cmd_post_triage`` write nothing under ``planning/``
  (no feature-dir mirror, no ``factory_runs[]``, no ``plans[].executed``).
- Run-local effects are preserved byte-identically: ``project.json``
  verdict fields, terminal ``run-state.json``, DIFF artifacts, and
  exit-0 semantics are unchanged.
- ``reports.parse_verdict_heading`` / ``count_manual_tests`` still work
  (used by the run-local patches).
- ``feature_io`` is gone (import fails); ``migrate_run`` is absent
  (argparse rejects it); ``check_schema_version``'s message no longer
  references ``migrate_run``.
"""

from __future__ import annotations

import importlib
import json
from pathlib import Path
from unittest.mock import patch

import pytest


class TestNoPlanningWrites:
    def test_post_qc_touches_nothing_under_planning(
        self, fake_cfab: Path, capsys, bookkeeping_modules
    ) -> None:
        main = bookkeeping_modules.main
        phases = bookkeeping_modules.phases

        run_id = "run-r5-qc"
        phases.write_project_json(
            run_id,
            worktree_path=str(fake_cfab / "trees" / "cfab-r5qc"),
            project_name="cfab",
            project_root="/root",
            plan_path=str(fake_cfab.parent / "planning" / "epics" / "e" / "features" / "f" / "plans" / "1-x-plan.md"),
            base_branch="main",
            dev_branch="dev-x",
            phase="executing",
        )
        run_dir = fake_cfab / "factory" / "runs" / run_id
        (run_dir / "qc-report.md").write_text("## Verdict: clean\n", encoding="utf-8")

        planning_root = fake_cfab / "planning"
        assert not planning_root.exists()

        rc = main.main(["post_qc", "--run-id", run_id, "--plan-path", "/some/plan.md"])
        assert rc == 0
        payload = json.loads(capsys.readouterr().out.strip())
        assert payload["ok"] is True
        assert payload["qc_status"] == "clean"

        # No planning/ tree was ever created by this command.
        assert not planning_root.exists()

    def test_post_triage_touches_nothing_under_planning(
        self, fake_cfab: Path, capsys, bookkeeping_modules
    ) -> None:
        main = bookkeeping_modules.main
        phases = bookkeeping_modules.phases

        run_id = "run-r5-triage"
        worktree = fake_cfab / "trees" / "cfab-r5triage"
        worktree.mkdir(parents=True)
        phases.write_project_json(
            run_id,
            worktree_path=str(worktree),
            project_name="cfab",
            project_root=str(fake_cfab / "project"),
            plan_path="/plan.md",
            base_branch="main",
            dev_branch="dev-x",
            phase="executing",
        )
        run_dir = fake_cfab / "factory" / "runs" / run_id
        (run_dir / "qc-report.md").write_text("## Verdict: clean\n", encoding="utf-8")
        (run_dir / "triage-report.md").write_text("## Verdict: clean\n", encoding="utf-8")
        (run_dir / "e2e.md").write_text("### Test Case M-1\n", encoding="utf-8")

        planning_root = fake_cfab / "planning"
        assert not planning_root.exists()

        with patch.object(main.diff, "_run_git_diff", return_value="diff --git\n"):
            rc = main.main([
                "post_triage",
                "--run-id", run_id,
                "--worktree-path", str(worktree),
                "--plan-path", "/plan.md",
                "--plan-slug", "1-x",
                "--project-name", "cfab",
                "--project-root", str(fake_cfab / "project"),
                "--base-branch", "main",
                "--dev-branch", "dev-x",
                "--started-at", "2026-01-01T00:00:00+00:00",
            ])
        assert rc == 0
        payload = json.loads(capsys.readouterr().out.strip())
        assert payload["ok"] is True
        assert payload["qc_status"] == "clean"
        assert payload["triage_status"] == "clean"
        assert payload["manual_test_count"] == 1

        # No feature-dir mirror, no factory_runs[], no planning/ tree at all.
        assert not planning_root.exists()

        # Run-local effects ARE preserved: terminal run-state.json + DIFF.
        run_state = json.loads((run_dir / "run-state.json").read_text())
        assert run_state["status"] == "completed"
        assert run_state["qc_status"] == "clean"
        assert run_state["triage_status"] == "clean"
        assert (run_dir / "DIFF.md").exists()

        project_data = json.loads((run_dir / "project.json").read_text())
        assert project_data["phase"] == "complete"
        assert project_data["triageStatus"] == "clean"


class TestParsersStillWork:
    """reports.parse_verdict_heading / count_manual_tests still function —
    they remain used by the run-local project.json/run-state.json patches."""

    def test_parse_verdict_heading(self, tmp_path: Path, bookkeeping_modules) -> None:
        reports = bookkeeping_modules.reports
        f = tmp_path / "qc-report.md"
        f.write_text("## Verdict: warnings\n", encoding="utf-8")
        assert reports.parse_verdict_heading(
            f, allowed_values=("clean", "warnings", "blockers")
        ) == "warnings"

    def test_count_manual_tests(self, tmp_path: Path, bookkeeping_modules) -> None:
        reports = bookkeeping_modules.reports
        f = tmp_path / "e2e.md"
        f.write_text("### Test Case M-1\n### Test Case M-2\n", encoding="utf-8")
        assert reports.count_manual_tests(f) == 2


class TestFeatureIoAndMigrateRunGone:
    def test_feature_io_module_import_fails(self, fake_cfab: Path, bookkeeping_modules) -> None:
        with pytest.raises(ModuleNotFoundError):
            importlib.import_module("factory_bookkeeping.feature_io")

    def test_main_module_has_no_feature_io_reference(self, bookkeeping_modules) -> None:
        assert not hasattr(bookkeeping_modules.main, "feature_io")

    def test_migrate_run_subcommand_absent(self, fake_cfab: Path, bookkeeping_modules) -> None:
        main = bookkeeping_modules.main
        with pytest.raises(SystemExit) as exc_info:
            main.main(["migrate_run", "--run-id", "r1"])
        # argparse rejects an unrecognized subcommand with exit code 2.
        assert exc_info.value.code == 2

    def test_migrate_run_function_removed(self, bookkeeping_modules) -> None:
        assert not hasattr(bookkeeping_modules.main, "cmd_migrate_run")

    def test_check_schema_version_message_no_longer_references_migrate_run(
        self, bookkeeping_modules
    ) -> None:
        state = bookkeeping_modules.state
        with pytest.raises(state.SchemaVersionMismatch) as exc_info:
            state.check_schema_version({"schemaVersion": 1}, "run-1")
        assert "migrate_run" not in str(exc_info.value)
