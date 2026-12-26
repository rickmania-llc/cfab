"""Requirement 6 (execution-gateway-surface): worktree lifecycle fixes.

Co-located pytest harness for ``factory_bookkeeping`` (RD's Unit Test
Plan: this package had no prior test harness of its own; this is the
prerequisite deliverable, not optional scaffolding). Covers:

- ``_remove_worktree``: prune only fires once the target path is
  verified gone; no blanket prune while the path still exists; path
  canonicalization (symlink dereference before comparing/removing).
- ``fail`` / ``cancel`` / ``cleanup``: remove the run worktree by
  default; ``--keep-worktree`` retains it; removal is best-effort
  (a git failure still returns exit 0); ``cleanup`` recovers
  ``worktree_path``/``project_root`` from ``run-state.json``.
"""

from __future__ import annotations

import argparse
import json
import subprocess
from pathlib import Path

import pytest


def _git_repo_with_worktree(tmp_path: Path) -> tuple[Path, Path]:
    """Create a real git repo + a real linked worktree via `git worktree add`."""
    repo = tmp_path / "repo"
    repo.mkdir()
    env_cfg = [
        ["git", "init", "-q"],
        ["git", "config", "user.email", "t@example.com"],
        ["git", "config", "user.name", "Test"],
        ["git", "config", "commit.gpgsign", "false"],
    ]
    for cmd in env_cfg:
        subprocess.run(cmd, cwd=repo, check=True, capture_output=True)
    (repo / "a.txt").write_text("1", encoding="utf-8")
    subprocess.run(["git", "add", "a.txt"], cwd=repo, check=True, capture_output=True)
    subprocess.run(
        ["git", "commit", "-q", "-m", "init"], cwd=repo, check=True, capture_output=True
    )
    wt = tmp_path / "wt"
    subprocess.run(
        ["git", "worktree", "add", "-B", "dev", str(wt)],
        cwd=repo, check=True, capture_output=True,
    )
    return repo, wt


# ---------------------------------------------------------------------------
# _remove_worktree — prune guard + canonicalization
# ---------------------------------------------------------------------------


class TestRemoveWorktree:
    def test_happy_path_via_real_git(self, tmp_path: Path, bookkeeping_modules) -> None:
        main = bookkeeping_modules.main
        repo, wt = _git_repo_with_worktree(tmp_path)
        ok, msg = main._remove_worktree(repo, wt)
        assert ok is True
        assert "worktree removed" in msg
        assert not wt.exists()
        result = subprocess.run(
            ["git", "worktree", "list", "--porcelain"],
            cwd=repo, capture_output=True, text=True, check=True,
        )
        assert str(wt) not in result.stdout

    def test_prune_only_fires_once_path_verified_gone(
        self, tmp_path: Path, bookkeeping_modules, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """After a failed `git worktree remove`, rmtree succeeds, path is
        gone -> prune IS invoked."""
        main = bookkeeping_modules.main
        project_root = tmp_path / "repo"
        project_root.mkdir()
        worktree_path = tmp_path / "wt"
        worktree_path.mkdir()
        (worktree_path / "marker").touch()

        calls: list[str] = []

        def fake_run(cmd, **kwargs):
            if "remove" in cmd:
                raise subprocess.CalledProcessError(1, cmd)
            if "prune" in cmd:
                calls.append("prune")
                return subprocess.CompletedProcess(cmd, 0)
            raise AssertionError(f"unexpected git command: {cmd}")

        monkeypatch.setattr(main.subprocess, "run", fake_run)
        ok, msg = main._remove_worktree(project_root, worktree_path)
        assert ok is True
        assert not worktree_path.exists()
        assert calls == ["prune"]

    def test_no_blanket_prune_when_path_still_exists(
        self, tmp_path: Path, bookkeeping_modules, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """If the target is still on disk after the rmtree attempt, prune
        must NEVER be issued (it could drop other live registrations)."""
        main = bookkeeping_modules.main
        project_root = tmp_path / "repo"
        project_root.mkdir()
        worktree_path = tmp_path / "wt"
        worktree_path.mkdir()

        def fake_run(cmd, **kwargs):
            if "remove" in cmd:
                raise subprocess.CalledProcessError(1, cmd)
            raise AssertionError(f"prune must not be called: {cmd}")

        monkeypatch.setattr(main.subprocess, "run", fake_run)
        # Simulate rmtree silently not removing the path (e.g. permission
        # quirk) — the guard must still refuse to prune.
        monkeypatch.setattr(main.shutil, "rmtree", lambda p: None)
        ok, msg = main._remove_worktree(project_root, worktree_path)
        assert ok is False
        assert "still exists" in msg
        assert worktree_path.exists()

    def test_canonicalizes_symlinked_path(self, tmp_path: Path, bookkeeping_modules) -> None:
        """A symlink-indirected worktree path resolves to its real target
        before any git operation — matching the ~/.cfab symlink form
        run-state.json records worktree paths in."""
        main = bookkeeping_modules.main
        real_dir = tmp_path / "real_wt"
        real_dir.mkdir()
        (real_dir / "marker").touch()
        alias_parent = tmp_path / "alias_parent"
        alias_parent.mkdir()
        alias = alias_parent / "wt_link"
        alias.symlink_to(real_dir)

        project_root = tmp_path / "repo"
        project_root.mkdir()

        ok, msg = main._remove_worktree(project_root, alias)
        assert ok is True
        assert not real_dir.exists()


# ---------------------------------------------------------------------------
# fail / cancel — worktree removal + --keep-worktree
# ---------------------------------------------------------------------------


class TestFailCancelWorktreeRemoval:
    def test_fail_removes_worktree_by_default(
        self, fake_cfab: Path, capsys, bookkeeping_modules, tmp_path: Path
    ) -> None:
        main = bookkeeping_modules.main
        repo, wt = _git_repo_with_worktree(tmp_path)
        rc = main.main([
            "fail", "--run-id", "r1",
            "--project-root", str(repo), "--worktree-path", str(wt),
        ])
        assert rc == 0
        payload = json.loads(capsys.readouterr().out.strip())
        assert payload["ok"] is True
        assert payload["worktree_removed"] is True
        assert not wt.exists()

    def test_fail_keep_worktree_retains(
        self, fake_cfab: Path, capsys, bookkeeping_modules, tmp_path: Path
    ) -> None:
        main = bookkeeping_modules.main
        repo, wt = _git_repo_with_worktree(tmp_path)
        rc = main.main([
            "fail", "--run-id", "r1",
            "--project-root", str(repo), "--worktree-path", str(wt),
            "--keep-worktree",
        ])
        assert rc == 0
        payload = json.loads(capsys.readouterr().out.strip())
        assert payload["worktree_removed"] is False
        assert wt.exists()

    def test_cancel_removes_worktree(
        self, fake_cfab: Path, capsys, bookkeeping_modules, tmp_path: Path
    ) -> None:
        main = bookkeeping_modules.main
        repo, wt = _git_repo_with_worktree(tmp_path)
        rc = main.main([
            "cancel", "--run-id", "r1",
            "--project-root", str(repo), "--worktree-path", str(wt),
        ])
        assert rc == 0
        assert not wt.exists()

    def test_fail_best_effort_with_empty_paths(
        self, fake_cfab: Path, capsys, bookkeeping_modules
    ) -> None:
        """No worktree/project-root given AND no run-state to recover from
        -> best-effort no-op, still exit 0."""
        main = bookkeeping_modules.main
        rc = main.main(["fail", "--run-id", "r1"])
        assert rc == 0
        payload = json.loads(capsys.readouterr().out.strip())
        assert payload["ok"] is True
        assert payload["worktree_removed"] is False

    def test_fail_recovers_worktree_path_from_run_state(
        self, fake_cfab: Path, capsys, bookkeeping_modules, tmp_path: Path
    ) -> None:
        """The deployed orchestrator's fail/cancel calls pass --project-root
        but NOT --worktree-path — the missing path must be recovered from
        the run's existing run-state.json so the worktree still gets removed."""
        main = bookkeeping_modules.main
        state = bookkeeping_modules.state
        repo, wt = _git_repo_with_worktree(tmp_path)
        state.write_run_state(
            "r1",
            status="running",
            phase="executing",
            project_name="proj",
            project_root=str(repo),
            worktree_path=str(wt),
            plan_path="",
            base_branch="main",
            dev_branch="dev",
            started_at="2026-07-06T00:00:00Z",
            completed_at=None,
            model=None,
            pid=None,
            last_seq=0,
            source="cli",
            last_heartbeat_at="2026-07-06T00:00:00Z",
        )
        rc = main.main(["fail", "--run-id", "r1", "--project-root", str(repo)])
        assert rc == 0
        payload = json.loads(capsys.readouterr().out.strip())
        assert payload["worktree_removed"] is True
        assert not wt.exists()

    def test_cancel_recovers_both_paths_from_run_state(
        self, fake_cfab: Path, capsys, bookkeeping_modules, tmp_path: Path
    ) -> None:
        """Even with NEITHER path flag passed, cancel recovers both from
        run-state.json (same pattern cleanup already uses)."""
        main = bookkeeping_modules.main
        state = bookkeeping_modules.state
        repo, wt = _git_repo_with_worktree(tmp_path)
        state.write_run_state(
            "r1",
            status="running",
            phase="executing",
            project_name="proj",
            project_root=str(repo),
            worktree_path=str(wt),
            plan_path="",
            base_branch="main",
            dev_branch="dev",
            started_at="2026-07-06T00:00:00Z",
            completed_at=None,
            model=None,
            pid=None,
            last_seq=0,
            source="cli",
            last_heartbeat_at="2026-07-06T00:00:00Z",
        )
        rc = main.main(["cancel", "--run-id", "r1"])
        assert rc == 0
        payload = json.loads(capsys.readouterr().out.strip())
        assert payload["worktree_removed"] is True
        assert not wt.exists()

    def test_fail_best_effort_on_git_failure(
        self, fake_cfab: Path, capsys, bookkeeping_modules, tmp_path: Path
    ) -> None:
        """A git failure during removal never fails the command (exit 0)."""
        main = bookkeeping_modules.main
        bogus_root = tmp_path / "not-a-repo"
        bogus_root.mkdir()
        bogus_wt = tmp_path / "not-a-worktree"
        bogus_wt.mkdir()
        rc = main.main([
            "fail", "--run-id", "r1",
            "--project-root", str(bogus_root), "--worktree-path", str(bogus_wt),
        ])
        assert rc == 0
        payload = json.loads(capsys.readouterr().out.strip())
        assert payload["ok"] is True


# ---------------------------------------------------------------------------
# cleanup — worktree recovery from run-state.json + --keep-worktree
# ---------------------------------------------------------------------------


class TestCleanupWorktreeRecovery:
    def test_cleanup_recovers_and_removes_worktree(
        self, fake_cfab: Path, capsys, bookkeeping_modules, tmp_path: Path
    ) -> None:
        main = bookkeeping_modules.main
        state = bookkeeping_modules.state
        repo, wt = _git_repo_with_worktree(tmp_path)

        state.write_run_state(
            "r1",
            status="completed",
            phase="complete",
            project_name="cfab",
            project_root=str(repo),
            worktree_path=str(wt),
            plan_path="/plan.md",
            base_branch="main",
            dev_branch="dev",
            started_at="2026-01-01T00:00:00+00:00",
            completed_at="2026-01-01T00:10:00+00:00",
        )

        rc = main.cmd_cleanup(argparse.Namespace(run_id="r1", keep_worktree=False))
        assert rc == 0
        payload = json.loads(capsys.readouterr().out.strip())
        assert payload["removed"] is True
        assert payload["worktree_removed"] is True
        assert not wt.exists()

    def test_cleanup_keep_worktree_retains(
        self, fake_cfab: Path, capsys, bookkeeping_modules, tmp_path: Path
    ) -> None:
        main = bookkeeping_modules.main
        state = bookkeeping_modules.state
        repo, wt = _git_repo_with_worktree(tmp_path)

        state.write_run_state(
            "r1",
            status="completed",
            phase="complete",
            project_name="cfab",
            project_root=str(repo),
            worktree_path=str(wt),
            plan_path="/plan.md",
            base_branch="main",
            dev_branch="dev",
            started_at="2026-01-01T00:00:00+00:00",
            completed_at="2026-01-01T00:10:00+00:00",
        )

        rc = main.cmd_cleanup(argparse.Namespace(run_id="r1", keep_worktree=True))
        assert rc == 0
        payload = json.loads(capsys.readouterr().out.strip())
        assert payload["worktree_removed"] is False
        assert wt.exists()

    def test_cleanup_without_run_state_is_best_effort(
        self, fake_cfab: Path, capsys, bookkeeping_modules
    ) -> None:
        """No run-state.json to recover paths from -> still exit 0, removed=False."""
        main = bookkeeping_modules.main
        rc = main.cmd_cleanup(argparse.Namespace(run_id="ghost", keep_worktree=False))
        assert rc == 0
        payload = json.loads(capsys.readouterr().out.strip())
        assert payload["ok"] is True
        assert payload["removed"] is False
        assert payload["worktree_removed"] is False
