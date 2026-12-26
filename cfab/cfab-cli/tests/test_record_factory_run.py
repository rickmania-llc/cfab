"""Requirement 1 (execution-gateway-surface): record-factory-run verb tests.

Tests for:
- Happy path: mirrors written, 12-key factory_runs[] entry + source,
  plans[].executed, updated_at advanced, files_touched correct.
- Missing report file(s): skipped, no error; corresponding *_report_path null.
- Verdict / manual-test-count parsing (both allowed-value sets, the
  **Overall status:** fallback, flag overrides).
- Resume-replace: same run_id replaces; different run_id appends.
- Preconditions: unknown feature / RD / plan -> structured PreconditionError
  with available_* details; no partial writes.
- Plan matching by rd_slug / --plan-slug (the legacy path-endswith fallback
  is deliberately absent — suffix-collision regression covered).
- run_id traversal guard (identifier-only; UUIDs/slugs accepted).
"""

from __future__ import annotations

import json
import os
import stat
from pathlib import Path

import pytest
from click.testing import CliRunner

from cfab_cli.cli import cli

from tests.conftest import make_epic, make_feature


def invoke(cfab_dir: Path, args: list[str]) -> dict:
    runner = CliRunner()
    result = runner.invoke(
        cli, args, catch_exceptions=False, obj={"human": False, "cfab_dir": cfab_dir}
    )
    return json.loads(result.output)


def _feature_json(cfab_dir: Path, epic: str, feature: str) -> dict:
    return json.loads(
        (cfab_dir / "planning" / "epics" / epic / "features" / feature / "feature.json").read_text()
    )


def _write_reports(reports_dir: Path, **files: str) -> None:
    reports_dir.mkdir(parents=True, exist_ok=True)
    for name, content in files.items():
        (reports_dir / name).write_text(content, encoding="utf-8")


def _seed_feature_with_plan(cfab_dir: Path, epic="e", feature="f", rd_slug="1-backend", plan_slug=None):
    plan_slug = plan_slug or f"{rd_slug}-plan"
    make_epic(cfab_dir, epic)
    make_feature(
        cfab_dir, epic, feature, status="complete",
        rds=[{"slug": rd_slug, "name": "N", "scope": "s", "status": "complete",
              "path": f"rds/{rd_slug}.md", "created_at": "2026-01-01T00:00:00Z", "updated_at": "2026-01-01T00:00:00Z"}],
        plans=[{"slug": plan_slug, "name": "N", "rd_slug": rd_slug, "status": "complete",
                "path": f"plans/{plan_slug}.md", "created_at": "2026-01-01T00:00:00Z",
                "updated_at": "2026-01-01T00:00:00Z", "executed": False}],
    )
    return plan_slug


class TestHappyPath:
    def test_mirrors_written_and_entry_shape(self, cfab_dir: Path, tmp_path: Path) -> None:
        plan_slug = _seed_feature_with_plan(cfab_dir)
        reports_dir = tmp_path / "factory_dir"
        _write_reports(
            reports_dir,
            **{
                "qc-report.md": "# QC\n\n## Verdict: clean\n",
                "triage-report.md": "# Triage\n\n## Verdict: clean\n",
                "e2e.md": "### Test Case M-1: Login\n\n### Test Case M-2: Logout\n",
                "DIFF.md": "diff --git a b\n",
            },
        )
        data = invoke(cfab_dir, [
            "record-factory-run", "e", "f", "1-backend",
            "--run-id", "run-1", "--reports", str(reports_dir),
            "--source", "cli", "--started-at", "2026-01-01T00:00:00Z",
            "--completed-at", "2026-01-01T01:00:00Z",
        ])
        assert data["ok"] is True

        feature_run_dir = cfab_dir / "planning" / "epics" / "e" / "features" / "f" / "factory-runs" / "run-1"
        assert (feature_run_dir / "qc-report.md").exists()
        assert (feature_run_dir / "triage-report.md").exists()
        assert (feature_run_dir / "e2e.md").exists()
        assert (feature_run_dir / "DIFF.md").exists()

        feature = _feature_json(cfab_dir, "e", "f")
        assert len(feature["factory_runs"]) == 1
        entry = feature["factory_runs"][0]
        expected_keys = {
            "run_id", "plan_slug", "started_at", "completed_at", "status",
            "qc_status", "triage_status", "qc_report_path", "triage_report_path",
            "manual_test_suite_path", "manual_test_count", "diff_path", "source",
        }
        assert set(entry.keys()) == expected_keys
        assert entry["run_id"] == "run-1"
        assert entry["plan_slug"] == plan_slug
        assert entry["qc_status"] == "clean"
        assert entry["triage_status"] == "clean"
        assert entry["manual_test_count"] == 2
        assert entry["source"] == "cli"
        assert entry["qc_report_path"] == "factory-runs/run-1/qc-report.md"
        assert entry["diff_path"] == "factory-runs/run-1/DIFF.md"

        plan = next(p for p in feature["plans"] if p["slug"] == plan_slug)
        assert plan["executed"] is True

        assert "updated_at" in feature

    def test_files_touched_includes_mirrors_and_feature_json(
        self, cfab_dir: Path, tmp_path: Path
    ) -> None:
        _seed_feature_with_plan(cfab_dir)
        reports_dir = tmp_path / "factory_dir"
        _write_reports(reports_dir, **{"qc-report.md": "## Verdict: clean\n"})
        data = invoke(cfab_dir, [
            "record-factory-run", "e", "f", "1-backend",
            "--run-id", "run-1", "--reports", str(reports_dir),
        ])
        touched = data["post_cascade"]["files_touched"]
        assert any(p.endswith("feature.json") for p in touched)
        assert any(p.endswith("qc-report.md") for p in touched)


class TestMissingReports:
    def test_missing_files_skipped_not_errors(self, cfab_dir: Path, tmp_path: Path) -> None:
        _seed_feature_with_plan(cfab_dir)
        reports_dir = tmp_path / "factory_dir"
        reports_dir.mkdir(parents=True)
        # No report files at all.
        data = invoke(cfab_dir, [
            "record-factory-run", "e", "f", "1-backend",
            "--run-id", "run-1", "--reports", str(reports_dir),
        ])
        assert data["ok"] is True
        feature = _feature_json(cfab_dir, "e", "f")
        entry = feature["factory_runs"][0]
        assert entry["qc_report_path"] is None
        assert entry["triage_report_path"] is None
        assert entry["manual_test_suite_path"] is None
        assert entry["diff_path"] is None
        assert entry["qc_status"] is None
        assert entry["triage_status"] is None
        assert entry["manual_test_count"] == 0

    def test_reports_dir_itself_missing(self, cfab_dir: Path, tmp_path: Path) -> None:
        _seed_feature_with_plan(cfab_dir)
        data = invoke(cfab_dir, [
            "record-factory-run", "e", "f", "1-backend",
            "--run-id", "run-1", "--reports", str(tmp_path / "does-not-exist"),
        ])
        assert data["ok"] is True
        feature = _feature_json(cfab_dir, "e", "f")
        assert feature["factory_runs"][0]["manual_test_count"] == 0


class TestVerdictParsing:
    @pytest.mark.parametrize("verdict", ["clean", "warnings", "blockers"])
    def test_qc_verdicts(self, cfab_dir: Path, tmp_path: Path, verdict: str) -> None:
        _seed_feature_with_plan(cfab_dir)
        reports_dir = tmp_path / "factory_dir"
        _write_reports(reports_dir, **{"qc-report.md": f"## Verdict: {verdict}\n"})
        invoke(cfab_dir, [
            "record-factory-run", "e", "f", "1-backend",
            "--run-id", "run-1", "--reports", str(reports_dir),
        ])
        feature = _feature_json(cfab_dir, "e", "f")
        assert feature["factory_runs"][0]["qc_status"] == verdict

    @pytest.mark.parametrize("verdict", ["clean", "partial", "unresolved"])
    def test_triage_verdicts(self, cfab_dir: Path, tmp_path: Path, verdict: str) -> None:
        _seed_feature_with_plan(cfab_dir)
        reports_dir = tmp_path / "factory_dir"
        _write_reports(reports_dir, **{"triage-report.md": f"## Verdict: {verdict}\n"})
        invoke(cfab_dir, [
            "record-factory-run", "e", "f", "1-backend",
            "--run-id", "run-1", "--reports", str(reports_dir),
        ])
        feature = _feature_json(cfab_dir, "e", "f")
        assert feature["factory_runs"][0]["triage_status"] == verdict

    def test_overall_status_fallback(self, cfab_dir: Path, tmp_path: Path) -> None:
        _seed_feature_with_plan(cfab_dir)
        reports_dir = tmp_path / "factory_dir"
        _write_reports(reports_dir, **{"qc-report.md": "**Overall status:** blockers\n"})
        invoke(cfab_dir, [
            "record-factory-run", "e", "f", "1-backend",
            "--run-id", "run-1", "--reports", str(reports_dir),
        ])
        feature = _feature_json(cfab_dir, "e", "f")
        assert feature["factory_runs"][0]["qc_status"] == "blockers"

    def test_report_present_but_no_verdict_heading_yields_none(
        self, cfab_dir: Path, tmp_path: Path
    ) -> None:
        """qc/triage reports that exist but carry no recognizable verdict
        heading must land qc_status/triage_status as None (exercises
        parse_verdict_heading's no-match return path)."""
        _seed_feature_with_plan(cfab_dir)
        reports_dir = tmp_path / "factory_dir"
        _write_reports(reports_dir, **{
            "qc-report.md": "# QC Report\n\nSome prose but no verdict line.\n",
            "triage-report.md": "# Triage Report\n\nNo status heading here either.\n",
        })
        invoke(cfab_dir, [
            "record-factory-run", "e", "f", "1-backend",
            "--run-id", "run-1", "--reports", str(reports_dir),
        ])
        entry = _feature_json(cfab_dir, "e", "f")["factory_runs"][0]
        assert entry["qc_status"] is None
        assert entry["triage_status"] is None
        # The reports were still mirrored (paths recorded), proving the
        # files existed and the parser was actually invoked.
        assert entry["qc_report_path"] is not None
        assert entry["triage_report_path"] is not None

    def test_test_case_heading_count(self, cfab_dir: Path, tmp_path: Path) -> None:
        _seed_feature_with_plan(cfab_dir)
        reports_dir = tmp_path / "factory_dir"
        _write_reports(reports_dir, **{
            "e2e.md": "### Test Case M-1\n\n### Test Case M-2\n\n### Test Case M-003\n",
        })
        invoke(cfab_dir, [
            "record-factory-run", "e", "f", "1-backend",
            "--run-id", "run-1", "--reports", str(reports_dir),
        ])
        feature = _feature_json(cfab_dir, "e", "f")
        assert feature["factory_runs"][0]["manual_test_count"] == 3

    def test_flags_override_parsed_values(self, cfab_dir: Path, tmp_path: Path) -> None:
        _seed_feature_with_plan(cfab_dir)
        reports_dir = tmp_path / "factory_dir"
        _write_reports(reports_dir, **{
            "qc-report.md": "## Verdict: clean\n",
            "triage-report.md": "## Verdict: clean\n",
            "e2e.md": "### Test Case M-1\n",
        })
        invoke(cfab_dir, [
            "record-factory-run", "e", "f", "1-backend",
            "--run-id", "run-1", "--reports", str(reports_dir),
            "--qc-status", "blockers", "--triage-status", "unresolved",
            "--manual-test-count", "99",
        ])
        feature = _feature_json(cfab_dir, "e", "f")
        entry = feature["factory_runs"][0]
        assert entry["qc_status"] == "blockers"
        assert entry["triage_status"] == "unresolved"
        assert entry["manual_test_count"] == 99


class TestResumeReplace:
    def test_same_run_id_replaces(self, cfab_dir: Path, tmp_path: Path) -> None:
        _seed_feature_with_plan(cfab_dir)
        reports_dir = tmp_path / "factory_dir"
        _write_reports(reports_dir, **{"qc-report.md": "## Verdict: warnings\n"})
        invoke(cfab_dir, [
            "record-factory-run", "e", "f", "1-backend",
            "--run-id", "run-1", "--reports", str(reports_dir),
        ])
        _write_reports(reports_dir, **{"qc-report.md": "## Verdict: clean\n"})
        invoke(cfab_dir, [
            "record-factory-run", "e", "f", "1-backend",
            "--run-id", "run-1", "--reports", str(reports_dir),
        ])
        feature = _feature_json(cfab_dir, "e", "f")
        assert len(feature["factory_runs"]) == 1
        assert feature["factory_runs"][0]["qc_status"] == "clean"

    def test_different_run_id_appends(self, cfab_dir: Path, tmp_path: Path) -> None:
        _seed_feature_with_plan(cfab_dir)
        reports_dir = tmp_path / "factory_dir"
        _write_reports(reports_dir, **{"qc-report.md": "## Verdict: clean\n"})
        invoke(cfab_dir, [
            "record-factory-run", "e", "f", "1-backend",
            "--run-id", "run-1", "--reports", str(reports_dir),
        ])
        invoke(cfab_dir, [
            "record-factory-run", "e", "f", "1-backend",
            "--run-id", "run-2", "--reports", str(reports_dir),
        ])
        feature = _feature_json(cfab_dir, "e", "f")
        assert len(feature["factory_runs"]) == 2
        assert {r["run_id"] for r in feature["factory_runs"]} == {"run-1", "run-2"}


class TestPreconditions:
    def test_unknown_feature(self, cfab_dir: Path, tmp_path: Path) -> None:
        make_epic(cfab_dir, "e")
        data = invoke(cfab_dir, [
            "record-factory-run", "e", "no-such-feature", "1-backend",
            "--run-id", "run-1", "--reports", str(tmp_path),
        ])
        assert data["ok"] is False
        assert "available_features" in data["error"]["details"]

    def test_unknown_rd(self, cfab_dir: Path, tmp_path: Path) -> None:
        make_epic(cfab_dir, "e")
        make_feature(cfab_dir, "e", "f", status="complete")
        data = invoke(cfab_dir, [
            "record-factory-run", "e", "f", "no-such-rd",
            "--run-id", "run-1", "--reports", str(tmp_path),
        ])
        assert data["ok"] is False
        assert "available_rds" in data["error"]["details"]

    def test_unknown_plan(self, cfab_dir: Path, tmp_path: Path) -> None:
        make_epic(cfab_dir, "e")
        make_feature(
            cfab_dir, "e", "f", status="complete",
            rds=[{"slug": "1-backend", "name": "N", "status": "complete", "path": "rds/1-backend.md"}],
        )
        data = invoke(cfab_dir, [
            "record-factory-run", "e", "f", "1-backend",
            "--run-id", "run-1", "--reports", str(tmp_path),
        ])
        assert data["ok"] is False
        assert "available_plans" in data["error"]["details"]

    def test_no_partial_writes_on_precondition_failure(self, cfab_dir: Path, tmp_path: Path) -> None:
        make_epic(cfab_dir, "e")
        make_feature(cfab_dir, "e", "f", status="complete")
        feature_file = cfab_dir / "planning" / "epics" / "e" / "features" / "f" / "feature.json"
        before = feature_file.read_text()
        invoke(cfab_dir, [
            "record-factory-run", "e", "f", "no-such-rd",
            "--run-id", "run-1", "--reports", str(tmp_path),
        ])
        assert feature_file.read_text() == before


class TestPlanMatching:
    def test_match_by_explicit_plan_slug(self, cfab_dir: Path, tmp_path: Path) -> None:
        _seed_feature_with_plan(cfab_dir, plan_slug="custom-plan-slug")
        data = invoke(cfab_dir, [
            "record-factory-run", "e", "f", "1-backend",
            "--run-id", "run-1", "--reports", str(tmp_path),
            "--plan-slug", "custom-plan-slug",
        ])
        assert data["ok"] is True
        feature = _feature_json(cfab_dir, "e", "f")
        assert feature["plans"][0]["executed"] is True

    def test_plan_resolved_by_rd_slug_regardless_of_slug_convention(
        self, cfab_dir: Path, tmp_path: Path
    ) -> None:
        # plans[] entry's slug follows no naming convention — the plan is
        # resolved by rd_slug and marked directly (the legacy path-endswith
        # fallback was removed: it could mark the wrong plan on suffix
        # collisions).
        make_epic(cfab_dir, "e")
        make_feature(
            cfab_dir, "e", "f", status="complete",
            rds=[{"slug": "1-backend", "name": "N", "status": "complete", "path": "rds/1-backend.md"}],
            plans=[{"slug": "1-backend-plan", "name": "N", "rd_slug": "1-backend",
                    "status": "complete", "path": "plans/1-backend-plan.md", "executed": False}],
        )
        data = invoke(cfab_dir, [
            "record-factory-run", "e", "f", "1-backend",
            "--run-id", "run-1", "--reports", str(tmp_path),
        ])
        assert data["ok"] is True
        feature = _feature_json(cfab_dir, "e", "f")
        assert feature["plans"][0]["executed"] is True

    def test_suffix_collision_marks_only_the_target_plan(
        self, cfab_dir: Path, tmp_path: Path
    ) -> None:
        """Regression: with plans '11-x' and '1-x', recording against RD
        '1-x' must mark '1-x' executed — never '11-x' (whose path also
        endswith '1-x-plan.md')."""
        make_epic(cfab_dir, "e")
        make_feature(
            cfab_dir, "e", "f", status="complete",
            rds=[
                {"slug": "11-x", "name": "N11", "status": "complete", "path": "rds/11-x.md"},
                {"slug": "1-x", "name": "N1", "status": "complete", "path": "rds/1-x.md"},
            ],
            plans=[
                {"slug": "11-x", "name": "P11", "rd_slug": "11-x",
                 "status": "complete", "path": "plans/11-x-plan.md", "executed": False},
                {"slug": "1-x", "name": "P1", "rd_slug": "1-x",
                 "status": "complete", "path": "plans/1-x-plan.md", "executed": False},
            ],
        )
        data = invoke(cfab_dir, [
            "record-factory-run", "e", "f", "1-x",
            "--run-id", "run-1", "--reports", str(tmp_path),
        ])
        assert data["ok"] is True
        feature = _feature_json(cfab_dir, "e", "f")
        by_slug = {p["slug"]: p for p in feature["plans"]}
        assert by_slug["1-x"]["executed"] is True
        assert by_slug["11-x"]["executed"] is False
        assert feature["factory_runs"][0]["plan_slug"] == "1-x"

    def test_run_id_traversal_rejected(self, cfab_dir: Path, tmp_path: Path) -> None:
        """Traversal guard: a run_id that isn't a plain identifier must be
        rejected with VALIDATION_ERROR before any path is built."""
        _seed_feature_with_plan(cfab_dir)
        for bad in ("../../../evil", "a/b", "", "..", ".hidden"):
            data = invoke(cfab_dir, [
                "record-factory-run", "e", "f", "1-backend",
                "--run-id", bad, "--reports", str(tmp_path),
            ])
            assert data["ok"] is False, f"run_id {bad!r} was accepted"
            assert data["error"]["code"] == "VALIDATION_ERROR"
        # Nothing was written anywhere near the feature dir.
        feature_dir = cfab_dir / "planning" / "epics" / "e" / "features" / "f"
        assert not (feature_dir / "factory-runs").exists()

    def test_uuid_run_id_accepted(self, cfab_dir: Path, tmp_path: Path) -> None:
        _seed_feature_with_plan(cfab_dir)
        data = invoke(cfab_dir, [
            "record-factory-run", "e", "f", "1-backend",
            "--run-id", "6b7c8d9e-2f3a-4b4c-9d5e-6f7a8b9c0d1e", "--reports", str(tmp_path),
        ])
        assert data["ok"] is True


# ---------------------------------------------------------------------------
# R2 — promote-only mark-executed escalation
# ---------------------------------------------------------------------------


def _epic_json(cfab_dir: Path, epic: str) -> dict:
    return json.loads((cfab_dir / "planning" / "epics" / epic / "epic.json").read_text())


def _epics_registry(cfab_dir: Path) -> dict:
    return json.loads((cfab_dir / "planning" / "epics.json").read_text())


class TestPromoteEscalation:
    def test_last_unexecuted_plan_of_complete_feature_promotes(
        self, cfab_dir: Path, tmp_path: Path
    ) -> None:
        make_epic(
            cfab_dir, "e",
            features=[{"slug": "f", "name": "F", "status": "complete"}],
        )
        make_feature(
            cfab_dir, "e", "f", status="complete",
            rds=[{"slug": "1-backend", "name": "N", "status": "complete", "path": "rds/1-backend.md"}],
            plans=[{"slug": "1-backend-plan", "name": "N", "rd_slug": "1-backend",
                    "status": "complete", "path": "plans/1-backend-plan.md", "executed": False}],
        )
        data = invoke(cfab_dir, [
            "record-factory-run", "e", "f", "1-backend",
            "--run-id", "run-1", "--reports", str(tmp_path),
        ])
        assert data["ok"] is True

        feature = _feature_json(cfab_dir, "e", "f")
        assert feature["status"] == "executed"
        assert "executed_at" in feature

        epic = _epic_json(cfab_dir, "e")
        feat_entry = next(f for f in epic["features"] if f["slug"] == "f")
        assert feat_entry["status"] == "executed"

        registry = _epics_registry(cfab_dir)
        entry = next(e for e in registry["epics"] if e["slug"] == "e")
        assert "updated_at" in entry

        touched = data["post_cascade"]["files_touched"]
        assert any(p.endswith("epic.json") for p in touched)
        assert any(p.endswith("epics.json") for p in touched)

    def test_other_plans_unexecuted_no_promotion(
        self, cfab_dir: Path, tmp_path: Path
    ) -> None:
        make_epic(cfab_dir, "e", features=[{"slug": "f", "name": "F", "status": "complete"}])
        make_feature(
            cfab_dir, "e", "f", status="complete",
            rds=[
                {"slug": "1-backend", "name": "N", "status": "complete", "path": "rds/1-backend.md"},
                {"slug": "2-frontend", "name": "N2", "status": "complete", "path": "rds/2-frontend.md"},
            ],
            plans=[
                {"slug": "1-backend-plan", "name": "N", "rd_slug": "1-backend",
                 "status": "complete", "path": "plans/1-backend-plan.md", "executed": False},
                {"slug": "2-frontend-plan", "name": "N2", "rd_slug": "2-frontend",
                 "status": "complete", "path": "plans/2-frontend-plan.md", "executed": False},
            ],
        )
        data = invoke(cfab_dir, [
            "record-factory-run", "e", "f", "1-backend",
            "--run-id", "run-1", "--reports", str(tmp_path),
        ])
        assert data["ok"] is True

        feature = _feature_json(cfab_dir, "e", "f")
        assert feature["status"] == "complete"
        assert "executed_at" not in feature

        touched = data["post_cascade"]["files_touched"]
        assert not any(p.endswith("epic.json") for p in touched)
        assert not any(p.endswith("epics.json") for p in touched)

    def test_feature_not_complete_no_promotion_even_if_all_plans_executed(
        self, cfab_dir: Path, tmp_path: Path
    ) -> None:
        make_epic(cfab_dir, "e")
        make_feature(
            cfab_dir, "e", "f", status="planning",
            rds=[{"slug": "1-backend", "name": "N", "status": "complete", "path": "rds/1-backend.md"}],
            plans=[{"slug": "1-backend-plan", "name": "N", "rd_slug": "1-backend",
                    "status": "complete", "path": "plans/1-backend-plan.md", "executed": False}],
        )
        data = invoke(cfab_dir, [
            "record-factory-run", "e", "f", "1-backend",
            "--run-id", "run-1", "--reports", str(tmp_path),
        ])
        assert data["ok"] is True
        feature = _feature_json(cfab_dir, "e", "f")
        assert feature["status"] == "planning"

    def test_already_executed_feature_idempotent_no_demotion(
        self, cfab_dir: Path, tmp_path: Path
    ) -> None:
        make_epic(cfab_dir, "e", features=[{"slug": "f", "name": "F", "status": "executed"}])
        make_feature(
            cfab_dir, "e", "f", status="executed",
            rds=[{"slug": "1-backend", "name": "N", "status": "complete", "path": "rds/1-backend.md"}],
            plans=[{"slug": "1-backend-plan", "name": "N", "rd_slug": "1-backend",
                    "status": "complete", "path": "plans/1-backend-plan.md", "executed": True}],
        )
        data = invoke(cfab_dir, [
            "record-factory-run", "e", "f", "1-backend",
            "--run-id", "run-2", "--reports", str(tmp_path),
        ])
        assert data["ok"] is True
        feature = _feature_json(cfab_dir, "e", "f")
        assert feature["status"] == "executed"

    def test_shared_helper_parity_with_mark_executed(self, cfab_dir: Path, tmp_path: Path) -> None:
        """mark-executed and record-factory-run's escalation must produce
        identical feature.json/epic.json mutations (modulo timestamps)."""
        # Branch A: via mark-executed directly.
        make_epic(cfab_dir, "e1", features=[{"slug": "f1", "name": "F1", "status": "complete"}])
        make_feature(cfab_dir, "e1", "f1", status="complete")
        invoke(cfab_dir, ["mark-executed", "e1", "f1"])
        feature_a = _feature_json(cfab_dir, "e1", "f1")
        epic_a = _epic_json(cfab_dir, "e1")

        # Branch B: via record-factory-run's escalation.
        make_epic(cfab_dir, "e2", features=[{"slug": "f2", "name": "F2", "status": "complete"}])
        make_feature(
            cfab_dir, "e2", "f2", status="complete",
            rds=[{"slug": "1-backend", "name": "N", "status": "complete", "path": "rds/1-backend.md"}],
            plans=[{"slug": "1-backend-plan", "name": "N", "rd_slug": "1-backend",
                    "status": "complete", "path": "plans/1-backend-plan.md", "executed": False}],
        )
        invoke(cfab_dir, [
            "record-factory-run", "e2", "f2", "1-backend",
            "--run-id", "run-1", "--reports", str(tmp_path),
        ])
        feature_b = _feature_json(cfab_dir, "e2", "f2")
        epic_b = _epic_json(cfab_dir, "e2")

        assert feature_a["status"] == feature_b["status"] == "executed"
        assert "executed_at" in feature_a and "executed_at" in feature_b
        feat_entry_a = next(f for f in epic_a["features"] if f["slug"] == "f1")
        feat_entry_b = next(f for f in epic_b["features"] if f["slug"] == "f2")
        assert feat_entry_a["status"] == feat_entry_b["status"] == "executed"

        # W1 no-drift: BOTH paths must stamp epic.json's own updated_at,
        # and it must match the feature's updated_at (same `now`). Before
        # the fix the escalation left epic_b["updated_at"] stale/absent
        # while mark-executed advanced epic_a["updated_at"].
        assert epic_a["updated_at"] == feature_a["updated_at"]
        assert epic_b["updated_at"] == feature_b["updated_at"]


CONTRACT_MD = (
    "# Test Contract\n\n## Requirement 1: Import a batch of inventory items\n\n"
    "### R1-T1: keeps input order\n\n- **Category**: happy_path\n\n"
    "```pseudo\ngiven  ids 7 and 3\nthen   the result lists [7, 3]\n```\n\n"
    "**Omitted categories**: none\n\n<!-- test_contract_complete: stub_count=1 -->\n"
)
METRICS_JSON = json.dumps(
    {"schema_version": 1, "run_id": "run-1", "status": "completed", "disputes": [], "total_cost_usd": 1.25},
    indent=2,
)


def _feature_run_dir(cfab_dir: Path, run_id: str = "run-1") -> Path:
    return cfab_dir / "planning" / "epics" / "e" / "features" / "f" / "factory-runs" / run_id


class TestContractAndMetricsMirror:
    def test_report_files_include_contract_and_metrics(self) -> None:
        from cfab_cli.verbs.planning.record_run import REPORT_FILES

        assert REPORT_FILES == (
            "triage-report.md", "e2e.md", "qc-report.md", "DIFF.md", "test-contract.md", "run-metrics.json",
        )

    def test_r14_both_files_mirrored_byte_for_byte_and_entry_keys_unchanged(
        self, cfab_dir: Path, tmp_path: Path
    ) -> None:
        _seed_feature_with_plan(cfab_dir)
        reports_dir = tmp_path / "factory_dir"
        _write_reports(reports_dir, **{
            "qc-report.md": "## Verdict: clean\n",
            "test-contract.md": CONTRACT_MD,
            "run-metrics.json": METRICS_JSON,
        })

        data = invoke(cfab_dir, [
            "record-factory-run", "e", "f", "1-backend",
            "--run-id", "run-1", "--reports", str(reports_dir), "--source", "cli",
        ])

        assert data["ok"] is True
        mirror = _feature_run_dir(cfab_dir)
        for name in ("test-contract.md", "run-metrics.json"):
            assert (mirror / name).read_bytes() == (reports_dir / name).read_bytes()
        touched = data["post_cascade"]["files_touched"]
        assert any(p.endswith("test-contract.md") for p in touched)
        assert any(p.endswith("run-metrics.json") for p in touched)
        entry = _feature_json(cfab_dir, "e", "f")["factory_runs"][0]
        assert set(entry) == {
            "run_id", "plan_slug", "started_at", "completed_at", "status",
            "qc_status", "triage_status", "qc_report_path", "triage_report_path",
            "manual_test_suite_path", "manual_test_count", "diff_path", "source",
        }

    def test_r14_absent_files_are_skipped_as_before(self, cfab_dir: Path, tmp_path: Path) -> None:
        _seed_feature_with_plan(cfab_dir)
        reports_dir = tmp_path / "factory_dir"
        _write_reports(reports_dir, **{"qc-report.md": "## Verdict: clean\n"})

        data = invoke(cfab_dir, [
            "record-factory-run", "e", "f", "1-backend",
            "--run-id", "run-1", "--reports", str(reports_dir),
        ])

        assert data["ok"] is True
        mirror = _feature_run_dir(cfab_dir)
        assert not (mirror / "test-contract.md").exists()
        assert not (mirror / "run-metrics.json").exists()
        assert not any(p.endswith(("test-contract.md", "run-metrics.json")) for p in data["post_cascade"]["files_touched"])

    def test_r14_read_only_contract_mirrors_to_a_writable_copy(self, cfab_dir: Path, tmp_path: Path) -> None:
        _seed_feature_with_plan(cfab_dir)
        reports_dir = tmp_path / "factory_dir"
        _write_reports(reports_dir, **{"test-contract.md": CONTRACT_MD})
        os.chmod(reports_dir / "test-contract.md", 0o444)

        data = invoke(cfab_dir, [
            "record-factory-run", "e", "f", "1-backend",
            "--run-id", "run-1", "--reports", str(reports_dir),
        ])

        assert data["ok"] is True
        mirrored = _feature_run_dir(cfab_dir) / "test-contract.md"
        assert mirrored.read_text(encoding="utf-8") == CONTRACT_MD
        assert stat.S_IMODE(mirrored.stat().st_mode) & stat.S_IWUSR

    def test_r14_rerun_with_same_run_id_replaces_mirrored_copies(self, cfab_dir: Path, tmp_path: Path) -> None:
        _seed_feature_with_plan(cfab_dir)
        reports_dir = tmp_path / "factory_dir"
        _write_reports(reports_dir, **{"test-contract.md": CONTRACT_MD, "run-metrics.json": METRICS_JSON})
        invoke(cfab_dir, [
            "record-factory-run", "e", "f", "1-backend",
            "--run-id", "run-1", "--reports", str(reports_dir),
        ])
        updated_metrics = METRICS_JSON.replace("1.25", "2.5")
        _write_reports(reports_dir, **{"run-metrics.json": updated_metrics})

        invoke(cfab_dir, [
            "record-factory-run", "e", "f", "1-backend",
            "--run-id", "run-1", "--reports", str(reports_dir),
        ])

        mirror = _feature_run_dir(cfab_dir)
        assert (mirror / "run-metrics.json").read_text(encoding="utf-8") == updated_metrics
        assert len(_feature_json(cfab_dir, "e", "f")["factory_runs"]) == 1


def _triage_report(verdict: str, *, with_heading: bool = True) -> str:
    heading = f"## Verdict: {verdict}\n\n---\n\n" if with_heading else ""
    return (
        "# Triage Report\n\n**Iterations used:** 1/5\n\n---\n\n" + heading
        + f"## 1. Executive Summary\n\n**Overall status:** {verdict}\n\n---\n\n"
        "## 2. Findings Disposition\n\n"
        "| ID | Source (QC section) | Severity | Classification | Outcome | Resolution Notes |\n"
        "|----|---------------------|----------|----------------|---------|------------------|\n"
        "| F-1 | QC §4 | Warning | fix | fixed | guarded the empty batch |\n\n"
        "3 Informational findings not triaged — see QC report §4\n\n---\n\n"
        "## 4. Triage Delta Self-Verification\n\n"
        "### Confirmed findings & resolution\nNone.\n\n"
        "### Refuted (Verified False Positives)\nNone.\n\n"
        "### Informational (not acted on)\n"
        "- Unused helper in the import module — `src/inventory/import.ts:4` — lens\n\n---\n\n"
        "## Action Items\n\n- [ ] Review the batch import change\n"
    )


class TestTriageReportWithInformationalSummary:
    @pytest.mark.parametrize("verdict", ["clean", "partial", "unresolved"])
    def test_r23_summary_line_and_subheading_keep_the_verdict(
        self, cfab_dir: Path, tmp_path: Path, verdict: str
    ) -> None:
        _seed_feature_with_plan(cfab_dir)
        reports_dir = tmp_path / "factory_dir"
        _write_reports(reports_dir, **{"triage-report.md": _triage_report(verdict)})

        invoke(cfab_dir, [
            "record-factory-run", "e", "f", "1-backend",
            "--run-id", "run-1", "--reports", str(reports_dir),
        ])

        assert _feature_json(cfab_dir, "e", "f")["factory_runs"][0]["triage_status"] == verdict

    @pytest.mark.parametrize("verdict", ["clean", "partial", "unresolved"])
    def test_r23_overall_status_fallback_still_parses(
        self, cfab_dir: Path, tmp_path: Path, verdict: str
    ) -> None:
        _seed_feature_with_plan(cfab_dir)
        reports_dir = tmp_path / "factory_dir"
        _write_reports(reports_dir, **{"triage-report.md": _triage_report(verdict, with_heading=False)})

        invoke(cfab_dir, [
            "record-factory-run", "e", "f", "1-backend",
            "--run-id", "run-1", "--reports", str(reports_dir),
        ])

        assert _feature_json(cfab_dir, "e", "f")["factory_runs"][0]["triage_status"] == verdict
