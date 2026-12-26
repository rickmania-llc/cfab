"""Requirement 4 (execution-gateway-surface): run read-views.

Tests for:
- list runs — enumerates run dirs with valid run-state.json; a run dir
  with no run-state.json is skipped, not an error; --status filters;
  empty factory/runs/ yields an empty list.
- show run <id> — full run-state.json + project.json projection;
  unknown run_id -> structured not-found, not a crash.
- Read-only invariant.
"""

from __future__ import annotations

import json
from pathlib import Path

from click.testing import CliRunner

from tests.conftest import write_json


def invoke(cfab_dir: Path, args: list[str]) -> dict:
    from cfab_cli.cli import cli
    runner = CliRunner()
    result = runner.invoke(cli, args, obj={"cfab_dir": cfab_dir})
    assert result.exit_code in (0, 1), f"exit {result.exit_code}: {result.output}"
    return json.loads(result.output)


def store_fingerprint(root: Path) -> dict[str, float]:
    return {str(p): p.stat().st_mtime for p in root.rglob("*") if p.is_file()}


def _make_run(cfab_dir: Path, run_id: str, **fields) -> Path:
    run_dir = cfab_dir / "factory" / "runs" / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    state = {
        "run_id": run_id,
        "status": "running",
        "phase": "executing",
        "project_name": "cfab",
        "plan_path": "/plan.md",
        "started_at": "2026-01-01T00:00:00+00:00",
        "completed_at": None,
        "last_heartbeat_at": "2026-01-01T00:05:00+00:00",
        "source": "cli",
    }
    state.update(fields)
    write_json(run_dir / "run-state.json", state)
    return run_dir


class TestListRuns:
    def test_empty_store_returns_empty_list(self, cfab_dir: Path) -> None:
        data = invoke(cfab_dir, ["list", "runs"])
        assert data["ok"] is True
        assert data["data"] == []

    def test_lists_runs_with_valid_state(self, cfab_dir: Path) -> None:
        _make_run(cfab_dir, "run-1", status="completed")
        _make_run(cfab_dir, "run-2", status="failed")
        data = invoke(cfab_dir, ["list", "runs"])
        assert data["ok"] is True
        run_ids = {r["run_id"] for r in data["data"]}
        assert run_ids == {"run-1", "run-2"}
        summary = next(r for r in data["data"] if r["run_id"] == "run-1")
        assert summary["status"] == "completed"
        assert summary["phase"] == "executing"
        assert summary["project_name"] == "cfab"
        assert summary["source"] == "cli"

    def test_run_dir_without_run_state_is_skipped(self, cfab_dir: Path) -> None:
        _make_run(cfab_dir, "run-1", status="completed")
        ghost_dir = cfab_dir / "factory" / "runs" / "run-ghost"
        ghost_dir.mkdir(parents=True)
        (ghost_dir / "progress.md").write_text("# Progress\n")
        data = invoke(cfab_dir, ["list", "runs"])
        assert data["ok"] is True
        run_ids = {r["run_id"] for r in data["data"]}
        assert run_ids == {"run-1"}

    def test_run_dir_with_malformed_run_state_is_skipped(self, cfab_dir: Path) -> None:
        _make_run(cfab_dir, "run-1", status="completed")
        bad_dir = cfab_dir / "factory" / "runs" / "run-bad"
        bad_dir.mkdir(parents=True)
        (bad_dir / "run-state.json").write_text("{not json", encoding="utf-8")
        data = invoke(cfab_dir, ["list", "runs"])
        run_ids = {r["run_id"] for r in data["data"]}
        assert run_ids == {"run-1"}

    def test_stray_non_directory_entry_is_skipped(self, cfab_dir: Path) -> None:
        """A stray file directly under factory/runs/ is skipped, not a
        crash (exercises the run_dir.is_dir() guard)."""
        _make_run(cfab_dir, "run-1", status="completed")
        stray = cfab_dir / "factory" / "runs" / "NOTES.txt"
        stray.write_text("not a run dir\n", encoding="utf-8")
        data = invoke(cfab_dir, ["list", "runs"])
        assert data["ok"] is True
        run_ids = {r["run_id"] for r in data["data"]}
        assert run_ids == {"run-1"}

    def test_R13_T22_fr4_tracks_lock_file_is_skipped_by_list_runs(self, cfab_dir: Path) -> None:
        _make_run(cfab_dir, "run-1", status="running", test_track={"id": "2", "label": "T2", "values": {}})
        (cfab_dir / "factory" / "runs" / ".tracks.lock").write_text("", encoding="utf-8")
        data = invoke(cfab_dir, ["list", "runs"])
        assert data["ok"] is True
        assert [r["run_id"] for r in data["data"]] == ["run-1"]
        assert ".tracks.lock" not in json.dumps(data)

    def test_status_filter(self, cfab_dir: Path) -> None:
        _make_run(cfab_dir, "run-1", status="running")
        _make_run(cfab_dir, "run-2", status="completed")
        _make_run(cfab_dir, "run-3", status="failed")
        data = invoke(cfab_dir, ["list", "runs", "--status", "completed"])
        run_ids = {r["run_id"] for r in data["data"]}
        assert run_ids == {"run-2"}

    def test_read_only_invariant(self, cfab_dir: Path) -> None:
        _make_run(cfab_dir, "run-1", status="completed")
        before = store_fingerprint(cfab_dir)
        invoke(cfab_dir, ["list", "runs"])
        after = store_fingerprint(cfab_dir)
        assert before == after


class TestShowRun:
    def test_show_run_full_projection(self, cfab_dir: Path) -> None:
        run_dir = _make_run(cfab_dir, "run-1", status="completed")
        write_json(run_dir / "project.json", {
            "schemaVersion": 2,
            "runId": "run-1",
            "projectName": "cfab",
            "phase": "complete",
        })
        data = invoke(cfab_dir, ["show", "run", "run-1"])
        assert data["ok"] is True
        result = data["data"]
        assert result["run_id"] == "run-1"
        assert result["run_state"]["status"] == "completed"
        assert result["project"]["schemaVersion"] == 2
        assert result["project"]["projectName"] == "cfab"

    def test_show_run_missing_project_json(self, cfab_dir: Path) -> None:
        _make_run(cfab_dir, "run-1", status="completed")
        data = invoke(cfab_dir, ["show", "run", "run-1"])
        assert data["ok"] is True
        assert data["data"]["project"] is None

    def test_show_run_unknown_id_structured_not_found(self, cfab_dir: Path) -> None:
        data = invoke(cfab_dir, ["show", "run", "ghost-run"])
        assert data["ok"] is False
        assert "error" in data
        assert data["error"]["details"]["run_id"] == "ghost-run"

    def test_read_only_invariant(self, cfab_dir: Path) -> None:
        _make_run(cfab_dir, "run-1", status="completed")
        before = store_fingerprint(cfab_dir)
        invoke(cfab_dir, ["show", "run", "run-1"])
        after = store_fingerprint(cfab_dir)
        assert before == after


class TestRunIdPathGuard:
    def test_show_run_traversal_id_is_not_found(self, cfab_dir: Path) -> None:
        """A run_id with path separators is never joined into a path —
        it surfaces as a structured not-found, same as an unknown id."""
        # Plant a decoy run-state OUTSIDE runs/ that traversal would reach.
        decoy_dir = cfab_dir / "factory" / "decoy"
        decoy_dir.mkdir(parents=True)
        (decoy_dir / "run-state.json").write_text(
            '{"run_id": "decoy", "status": "completed"}', encoding="utf-8"
        )
        data = invoke(cfab_dir, ["show", "run", "../decoy"])
        assert data["ok"] is False
        assert data["error"]["code"] == "VALIDATION_ERROR"


def test_show_run_refuses_a_run_id_with_a_trailing_newline(cfab_dir: Path) -> None:
    write_json(cfab_dir / "factory" / "runs" / "abc\n" / "run-state.json", {"run_id": "abc\n", "status": "completed"})
    envelope = invoke(cfab_dir, ["show", "run", "abc\n"])
    assert envelope["ok"] is False
