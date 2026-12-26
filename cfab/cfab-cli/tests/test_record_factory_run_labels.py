"""record-factory-run mirrors the run's pipeline_version and deploy_commit from run-state.json."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.test_record_factory_run import _feature_json, _seed_feature_with_plan, _write_reports, invoke

BASE_KEYS = [
    "run_id", "plan_slug", "started_at", "completed_at", "status", "qc_status", "triage_status",
    "qc_report_path", "triage_report_path", "manual_test_suite_path", "manual_test_count", "diff_path",
]
REPORTS = {"qc-report.md": "# QC\n\n## Verdict: clean\n", "triage-report.md": "# Triage\n\n## Verdict: clean\n"}


def _record(cfab_dir: Path, reports_dir: Path, *extra: str) -> dict:
    return invoke(cfab_dir, [
        "record-factory-run", "e", "f", "1-backend", "--run-id", "run-0001", "--reports", str(reports_dir), *extra,
    ])


def _reports(tmp_path: Path, run_state, name: str = "factory_dir") -> Path:
    reports_dir = tmp_path / name
    _write_reports(reports_dir, **REPORTS)
    if run_state is not None:
        text = run_state if isinstance(run_state, str) else json.dumps(run_state)
        (reports_dir / "run-state.json").write_text(text, encoding="utf-8")
    return reports_dir


def _entry(cfab_dir: Path) -> dict:
    runs = _feature_json(cfab_dir, "e", "f")["factory_runs"]
    assert len(runs) == 1
    return runs[0]


class TestLabelMirror:
    def test_R7_T1_fr44_mirrors_both_labels_after_the_existing_keys(self, cfab_dir: Path, tmp_path: Path) -> None:
        _seed_feature_with_plan(cfab_dir)
        reports_dir = _reports(tmp_path, {"pipeline_version": "v2", "deploy_commit": "0123abc-dirty"})

        assert _record(cfab_dir, reports_dir, "--source", "cli")["ok"] is True

        entry = _entry(cfab_dir)
        assert list(entry)[-3:] == ["source", "pipeline_version", "deploy_commit"]
        assert entry["pipeline_version"] == "v2" and entry["deploy_commit"] == "0123abc-dirty"

    def test_R7_T2_fr44_missing_run_state_leaves_todays_entry(self, cfab_dir: Path, tmp_path: Path) -> None:
        _seed_feature_with_plan(cfab_dir)

        assert _record(cfab_dir, _reports(tmp_path, None))["ok"] is True

        assert list(_entry(cfab_dir)) == BASE_KEYS

    @pytest.mark.parametrize("text", ["{", "[1]"])
    def test_R7_T3_fr44_unusable_run_state_is_skipped(self, cfab_dir: Path, tmp_path: Path, text: str) -> None:
        _seed_feature_with_plan(cfab_dir)

        assert _record(cfab_dir, _reports(tmp_path, text))["ok"] is True

        entry = _entry(cfab_dir)
        assert "pipeline_version" not in entry and "deploy_commit" not in entry

    def test_R7_T4_fr44_non_string_values_are_skipped(self, cfab_dir: Path, tmp_path: Path) -> None:
        _seed_feature_with_plan(cfab_dir)

        _record(cfab_dir, _reports(tmp_path, {"pipeline_version": 2, "deploy_commit": 5}))

        entry = _entry(cfab_dir)
        assert "pipeline_version" not in entry and "deploy_commit" not in entry

    def test_R7_T5_fr44_each_label_is_copied_on_its_own(self, cfab_dir: Path, tmp_path: Path) -> None:
        _seed_feature_with_plan(cfab_dir)

        _record(cfab_dir, _reports(tmp_path, {"pipeline_version": "v2", "deploy_commit": None}))

        entry = _entry(cfab_dir)
        assert entry["pipeline_version"] == "v2"
        assert "deploy_commit" not in entry

    def test_the_dev_branch_is_recorded(self, cfab_dir: Path, tmp_path: Path) -> None:
        _seed_feature_with_plan(cfab_dir)

        _record(cfab_dir, _reports(tmp_path, {"pipeline_version": "v2", "dev_branch": "dev-example"}))

        assert _entry(cfab_dir)["dev_branch"] == "dev-example"

    def test_an_empty_label_is_skipped(self, cfab_dir: Path, tmp_path: Path) -> None:
        _seed_feature_with_plan(cfab_dir)

        _record(cfab_dir, _reports(tmp_path, {"pipeline_version": "v2", "dev_branch": ""}))

        assert "dev_branch" not in _entry(cfab_dir)

    def test_R7_T6_fr44_copies_only_the_known_labels(self, cfab_dir: Path, tmp_path: Path) -> None:
        _seed_feature_with_plan(cfab_dir)
        run_state = {"pipeline_version": "v2", "deploy_commit": "abc", "models": {"client": "x"},
                     "epic_slug": "e", "artifacts": {}}

        _record(cfab_dir, _reports(tmp_path, run_state))

        entry = _entry(cfab_dir)
        for key in ("models", "epic_slug", "artifacts"):
            assert key not in entry

    def test_R7_T7_fr44_rerun_keeps_one_entry_with_the_labels(self, cfab_dir: Path, tmp_path: Path) -> None:
        _seed_feature_with_plan(cfab_dir)
        reports_dir = _reports(tmp_path, {"pipeline_version": "v2", "deploy_commit": "0123abc-dirty"})

        _record(cfab_dir, reports_dir, "--source", "cli")
        _record(cfab_dir, reports_dir, "--source", "cli")

        entry = _entry(cfab_dir)
        assert entry["run_id"] == "run-0001"
        assert entry["pipeline_version"] == "v2" and entry["deploy_commit"] == "0123abc-dirty"

    def test_R7_T8_fr44_findings_json_mirrors_as_a_run_record_not_a_report(
        self, cfab_dir: Path, tmp_path: Path
    ) -> None:
        from cfab_cli.verbs.planning.record_run import REPORT_FILES

        _seed_feature_with_plan(cfab_dir)
        reports_dir = _reports(tmp_path, {"pipeline_version": "v2"})
        (reports_dir / "findings.json").write_text("{}", encoding="utf-8")

        _record(cfab_dir, reports_dir)

        run_dir = cfab_dir / "planning" / "epics" / "e" / "features" / "f" / "factory-runs" / "run-0001"
        assert "findings.json" not in REPORT_FILES
        assert (run_dir / "findings.json").read_text(encoding="utf-8") == "{}"
        assert _entry(cfab_dir)["findings_path"] == "factory-runs/run-0001/findings.json"


def test_a_run_id_with_a_trailing_newline_is_refused(cfab_dir: Path, tmp_path: Path) -> None:
    _seed_feature_with_plan(cfab_dir)
    result = invoke(cfab_dir, [
        "record-factory-run", "e", "f", "1-backend", "--run-id", "abc\n", "--reports", str(_reports(tmp_path, None)),
    ])
    assert result["ok"] is False and result["error"]["code"] == "VALIDATION_ERROR"
    assert not _feature_json(cfab_dir, "e", "f").get("factory_runs")
