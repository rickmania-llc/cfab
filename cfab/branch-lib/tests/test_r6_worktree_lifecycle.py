"""Requirement 6 (execution-gateway-surface): branch-lib worktree lifecycle.

Co-located pytest harness for ``cfab_branch`` (RD's Unit Test Plan:
this package had no prior test harness of its own; this is the
prerequisite deliverable, not optional scaffolding). Covers:

- ``switch_branch``: refuses when the ACTIVE branch has a ``running``
  run that is not clearly abandoned (fail-safe: stale/missing/naive
  heartbeats still count as in-flight — CLI runs cannot heartbeat
  mid-phase); permits when the run is terminal or the heartbeat is
  older than the abandonment threshold; ``force=True`` warns and
  proceeds. Abandonment-threshold boundary tested.
- ``delete_branch``: ``git worktree remove`` is invoked for each
  worktree under ``{branch_dir}/trees/`` before rmtree; no dangling
  admin entries remain.
- The pure-logic pieces (``_find_in_flight_runs``, ``_parse_iso``) are
  covered directly against tmp_path structures, no monkeypatched home
  needed since they take an explicit ``branch_dir`` argument.
"""

from __future__ import annotations

import json
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from cfab_branch import operations

from tests.conftest import make_git_worktree


def _write_run_state(runs_dir: Path, run_id: str, status: str, heartbeat: str | None) -> None:
    run_dir = runs_dir / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "run-state.json").write_text(
        json.dumps({
            "run_id": run_id,
            "status": status,
            "last_heartbeat_at": heartbeat,
        }),
        encoding="utf-8",
    )


# ---------------------------------------------------------------------------
# _find_in_flight_runs / _parse_iso — pure logic, no monkeypatched home
# ---------------------------------------------------------------------------


class TestFindInFlightRuns:
    def test_fresh_running_run_detected(self, tmp_path: Path) -> None:
        runs_dir = tmp_path / "branch" / "factory" / "runs"
        now = datetime.now(timezone.utc).isoformat()
        _write_run_state(runs_dir, "run-1", "running", now)
        found = operations._find_in_flight_runs(tmp_path / "branch")
        assert found == ["run-1"]

    def test_stale_but_recent_heartbeat_still_in_flight(self, tmp_path: Path) -> None:
        """CLI runs cannot heartbeat mid-phase — a merely-stale heartbeat
        (minutes/hours) on a running run must NOT release the guard."""
        runs_dir = tmp_path / "branch" / "factory" / "runs"
        stale = (datetime.now(timezone.utc) - timedelta(seconds=300)).isoformat()
        _write_run_state(runs_dir, "run-1", "running", stale)
        found = operations._find_in_flight_runs(tmp_path / "branch")
        assert found == ["run-1"]

    def test_abandoned_heartbeat_releases_guard(self, tmp_path: Path) -> None:
        runs_dir = tmp_path / "branch" / "factory" / "runs"
        abandoned = (
            datetime.now(timezone.utc)
            - timedelta(seconds=operations.ABANDONED_RUN_THRESHOLD_SECONDS + 60)
        ).isoformat()
        _write_run_state(runs_dir, "run-1", "running", abandoned)
        found = operations._find_in_flight_runs(tmp_path / "branch")
        assert found == []

    def test_fr83_a_run_paused_in_testing_stays_in_flight_past_the_threshold(self, tmp_path: Path) -> None:
        runs_dir = tmp_path / "branch" / "factory" / "runs"
        long_ago = (
            datetime.now(timezone.utc)
            - timedelta(seconds=operations.ABANDONED_RUN_THRESHOLD_SECONDS + 3600)
        ).isoformat()
        _write_run_state(runs_dir, "run-1", "running", long_ago)
        state_file = runs_dir / "run-1" / "run-state.json"
        data = json.loads(state_file.read_text(encoding="utf-8"))
        data["testing_pause"] = {"step": "deploy", "stage": "initial", "reason": "deploy failed twice"}
        state_file.write_text(json.dumps(data), encoding="utf-8")

        found = operations._find_in_flight_runs(tmp_path / "branch")

        assert found == ["run-1"]

    def test_fr83_a_testing_pause_that_is_not_a_record_does_not_hold_the_run(self, tmp_path: Path) -> None:
        runs_dir = tmp_path / "branch" / "factory" / "runs"
        long_ago = (
            datetime.now(timezone.utc)
            - timedelta(seconds=operations.ABANDONED_RUN_THRESHOLD_SECONDS + 3600)
        ).isoformat()
        _write_run_state(runs_dir, "run-1", "running", long_ago)
        state_file = runs_dir / "run-1" / "run-state.json"
        data = json.loads(state_file.read_text(encoding="utf-8"))
        data["testing_pause"] = "leftover"
        state_file.write_text(json.dumps(data), encoding="utf-8")

        assert operations._find_in_flight_runs(tmp_path / "branch") == []

    def test_missing_heartbeat_counts_in_flight(self, tmp_path: Path) -> None:
        """Fail-safe: a running run with no heartbeat at all is in-flight."""
        runs_dir = tmp_path / "branch" / "factory" / "runs"
        _write_run_state(runs_dir, "run-1", "running", "")
        found = operations._find_in_flight_runs(tmp_path / "branch")
        assert found == ["run-1"]

    def test_tz_naive_heartbeat_does_not_crash(self, tmp_path: Path) -> None:
        """A hand-edited tz-naive timestamp must not brick the guard —
        it is treated as UTC (recent naive → in-flight)."""
        runs_dir = tmp_path / "branch" / "factory" / "runs"
        naive_recent = datetime.now().isoformat()  # no tzinfo (local clock;
        # interpreted as UTC by the guard — any skew is far below the
        # 24h abandonment threshold, so it stays in-flight either way)
        _write_run_state(runs_dir, "run-1", "running", naive_recent)
        found = operations._find_in_flight_runs(tmp_path / "branch")
        assert found == ["run-1"]

    def test_terminal_status_not_detected(self, tmp_path: Path) -> None:
        runs_dir = tmp_path / "branch" / "factory" / "runs"
        now = datetime.now(timezone.utc).isoformat()
        _write_run_state(runs_dir, "run-1", "completed", now)
        found = operations._find_in_flight_runs(tmp_path / "branch")
        assert found == []

    def test_missing_run_state_skipped(self, tmp_path: Path) -> None:
        runs_dir = tmp_path / "branch" / "factory" / "runs" / "run-ghost"
        runs_dir.mkdir(parents=True)
        found = operations._find_in_flight_runs(tmp_path / "branch")
        assert found == []

    def test_malformed_run_state_skipped(self, tmp_path: Path) -> None:
        run_dir = tmp_path / "branch" / "factory" / "runs" / "run-bad"
        run_dir.mkdir(parents=True)
        (run_dir / "run-state.json").write_text("{not json", encoding="utf-8")
        found = operations._find_in_flight_runs(tmp_path / "branch")
        assert found == []

    def test_no_factory_dir_returns_empty(self, tmp_path: Path) -> None:
        found = operations._find_in_flight_runs(tmp_path / "no-such-branch")
        assert found == []

    def test_abandonment_threshold_boundary(self, tmp_path: Path) -> None:
        runs_dir = tmp_path / "branch" / "factory" / "runs"
        just_inside = (
            datetime.now(timezone.utc)
            - timedelta(seconds=operations.ABANDONED_RUN_THRESHOLD_SECONDS - 60)
        ).isoformat()
        _write_run_state(runs_dir, "run-live", "running", just_inside)
        just_outside = (
            datetime.now(timezone.utc)
            - timedelta(seconds=operations.ABANDONED_RUN_THRESHOLD_SECONDS + 60)
        ).isoformat()
        _write_run_state(runs_dir, "run-abandoned", "running", just_outside)
        found = operations._find_in_flight_runs(tmp_path / "branch")
        assert found == ["run-live"]


class TestParseIso:
    def test_parses_z_suffix(self) -> None:
        result = operations._parse_iso("2026-01-01T00:00:00Z")
        assert result is not None
        assert result.tzinfo is not None

    def test_parses_offset_suffix(self) -> None:
        result = operations._parse_iso("2026-01-01T00:00:00+00:00")
        assert result is not None

    def test_none_on_empty(self) -> None:
        assert operations._parse_iso("") is None

    def test_none_on_malformed(self) -> None:
        assert operations._parse_iso("not-a-timestamp") is None


# ---------------------------------------------------------------------------
# switch_branch — in-flight-run guard (integration, monkeypatched $HOME)
# ---------------------------------------------------------------------------


class TestSwitchBranchGuard:
    def test_refuses_when_active_branch_has_fresh_running_run(self, branch_env) -> None:
        now = datetime.now(timezone.utc).isoformat()
        _write_run_state(branch_env.main_dir / "factory" / "runs", "run-1", "running", now)

        with pytest.raises(branch_env.operations.RunInFlightError) as exc_info:
            branch_env.operations.switch_branch("other")
        assert "run-1" in str(exc_info.value)
        # Symlink must be untouched.
        assert branch_env.config.CFAB_SYMLINK.resolve() == branch_env.main_dir.resolve()

    def test_force_proceeds_with_warning(self, branch_env) -> None:
        now = datetime.now(timezone.utc).isoformat()
        _write_run_state(branch_env.main_dir / "factory" / "runs", "run-1", "running", now)

        result = branch_env.operations.switch_branch("other", force=True)
        assert result["current"] == "other"
        assert "run-1" in result["in_flight_message"]
        assert branch_env.config.CFAB_SYMLINK.resolve() == branch_env.other_dir.resolve()

    def test_refuses_when_heartbeat_merely_stale(self, branch_env) -> None:
        """A running run with a minutes-old heartbeat is mid-phase, not
        abandoned — switch must refuse without force."""
        stale = (datetime.now(timezone.utc) - timedelta(seconds=300)).isoformat()
        _write_run_state(branch_env.main_dir / "factory" / "runs", "run-1", "running", stale)

        with pytest.raises(branch_env.operations.RunInFlightError):
            branch_env.operations.switch_branch("other")

    def test_permits_when_run_abandoned(self, branch_env) -> None:
        abandoned = (
            datetime.now(timezone.utc)
            - timedelta(seconds=branch_env.operations.ABANDONED_RUN_THRESHOLD_SECONDS + 60)
        ).isoformat()
        _write_run_state(branch_env.main_dir / "factory" / "runs", "run-1", "running", abandoned)

        result = branch_env.operations.switch_branch("other")
        assert result["current"] == "other"
        assert result["in_flight_message"] == ""

    def test_permits_when_run_terminal(self, branch_env) -> None:
        now = datetime.now(timezone.utc).isoformat()
        _write_run_state(branch_env.main_dir / "factory" / "runs", "run-1", "completed", now)

        result = branch_env.operations.switch_branch("other")
        assert result["current"] == "other"

    def test_no_guard_when_switching_to_same_branch(self, branch_env) -> None:
        now = datetime.now(timezone.utc).isoformat()
        _write_run_state(branch_env.main_dir / "factory" / "runs", "run-1", "running", now)

        # Already on "main" — no-op switch must not raise even though
        # main has an in-flight run (no branch change occurs).
        result = branch_env.operations.switch_branch("main")
        assert result["previous"] == result["current"] == "main"

    def test_unknown_branch_still_raises_not_found(self, branch_env) -> None:
        with pytest.raises(branch_env.registry.BranchNotFoundError):
            branch_env.operations.switch_branch("no-such-branch")


# ---------------------------------------------------------------------------
# delete_branch — worktree removal before rmtree (integration)
# ---------------------------------------------------------------------------


class TestDeleteBranchWorktreeRemoval:
    def test_removes_worktrees_before_rmtree(self, branch_env) -> None:
        # Source repo lives OUTSIDE the branch dir so it survives the
        # branch delete; only the linked worktree is under trees/.
        source = branch_env.tmp_path / "source_repo"
        worktree = branch_env.other_dir / "trees" / "proj-abcd1234"
        make_git_worktree(source, worktree)
        assert worktree.exists()

        branch_env.operations.delete_branch("other")

        assert not branch_env.other_dir.exists()
        result = subprocess.run(
            ["git", "worktree", "list", "--porcelain"],
            cwd=source, capture_output=True, text=True, check=True,
        )
        assert str(worktree) not in result.stdout
        assert "abcd1234" not in result.stdout

    def test_delete_without_trees_dir_still_works(self, branch_env) -> None:
        branch_env.operations.delete_branch("other")
        assert not branch_env.other_dir.exists()

    def test_delete_active_branch_refused(self, branch_env) -> None:
        # "main" is both protected AND (by fixture default) active — use a
        # non-protected branch made active to isolate the ActiveBranchError
        # path from ProtectedBranchError.
        branch_env.registry.BranchRegistry().set_active("other")
        with pytest.raises(branch_env.registry.ActiveBranchError):
            branch_env.operations.delete_branch("other")
