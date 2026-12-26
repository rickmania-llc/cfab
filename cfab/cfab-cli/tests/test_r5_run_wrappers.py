"""Requirement 5 (RD Req #5): `cfab run resume|cancel|cleanup` wrappers.

`factory_bookkeeping` resolves its paths via the same $CFAB_DIR env var
the rest of the gateway uses (see factory_bookkeeping/paths.py::
get_cfab_dir), so it IS safely exercisable against the `cfab_dir`
fixture's temp store — unlike cfab_branch (see test_r3_branch_verbs.py).
"""

from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest
from click.testing import CliRunner


def invoke(cfab_dir: Path, args: list[str]) -> dict:
    from cfab_cli.cli import cli

    runner = CliRunner()
    result = runner.invoke(
        cli, args, catch_exceptions=False, obj={"human": False, "cfab_dir": cfab_dir}
    )
    return json.loads(result.output)


def invoke_raw(cfab_dir: Path, args: list[str]):
    from cfab_cli.cli import cli

    runner = CliRunner()
    return runner.invoke(cli, args, obj={"human": False, "cfab_dir": cfab_dir})


def _seed_run_state(cfab_dir: Path, run_id: str = "run-0142", **overrides) -> Path:
    run_dir = cfab_dir / "factory" / "runs" / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    now = datetime.now(timezone.utc).isoformat()
    state = {
        "run_id": run_id,
        "status": "running",
        "phase": "executing",
        "project_name": "cfab",
        "project_root": "",
        "worktree_path": "",
        "plan_path": "",
        "base_branch": "main",
        "dev_branch": "dev-x",
        "started_at": now,
        "completed_at": None,
        "model": "test",
        "pid": 1,
        "last_seq": 0,
        "source": "cli",
        "last_heartbeat_at": now,
    }
    state.update(overrides)
    (run_dir / "run-state.json").write_text(json.dumps(state, indent=2), encoding="utf-8")
    return run_dir


class TestRunGroupRegistered:
    def test_run_is_not_unknown_verb(self, cfab_dir: Path) -> None:
        """The R5 prerequisite: 'run' removed from _EXCLUDED_VERBS."""
        result = invoke_raw(cfab_dir, ["run"])
        assert result.exit_code != 3

    def test_run_not_in_excluded_verbs(self) -> None:
        from cfab_cli.cli import _EXCLUDED_VERBS

        assert "run" not in _EXCLUDED_VERBS


class TestRunResume:
    def test_resume_bumps_pid_and_heartbeat(self, cfab_dir: Path) -> None:
        run_dir = _seed_run_state(cfab_dir, pid=1)
        data = invoke(cfab_dir, ["run", "resume", "run-0142", "--pid", "999"])
        assert data["ok"] is True
        assert data["post_cascade"]["factory_bookkeeping_result"]["ok"] is True

        state = json.loads((run_dir / "run-state.json").read_text())
        assert state["pid"] == 999

    def test_resume_exits_0_on_missing_run(self, cfab_dir: Path) -> None:
        result = invoke_raw(cfab_dir, ["run", "resume", "ghost-run"])
        assert result.exit_code == 0
        data = json.loads(result.output)
        assert data["ok"] is True

    def test_resume_envelope_shape(self, cfab_dir: Path) -> None:
        _seed_run_state(cfab_dir)
        data = invoke(cfab_dir, ["run", "resume", "run-0142"])
        assert data["verb"] == "run resume"
        assert "post_cascade" in data


class TestRunCancel:
    def test_cancel_writes_terminal_status(self, cfab_dir: Path) -> None:
        run_dir = _seed_run_state(cfab_dir)
        data = invoke(cfab_dir, ["run", "cancel", "run-0142"])
        assert data["ok"] is True

        state = json.loads((run_dir / "run-state.json").read_text())
        assert state["status"] == "cancelled"

    def test_cancel_removes_worktree_when_present(self, cfab_dir: Path, tmp_path: Path) -> None:
        """cancel delegates to factory_bookkeeping.cmd_cancel, which already
        tears down the worktree internally (verified against the source)."""
        project_root = tmp_path / "project"
        project_root.mkdir()
        # A plain (non-git-worktree) directory: _remove_worktree's git command
        # fails, then falls back to shutil.rmtree.
        worktree_path = tmp_path / "worktree"
        worktree_path.mkdir()
        (worktree_path / "marker.txt").write_text("x", encoding="utf-8")

        _seed_run_state(
            cfab_dir,
            project_root=str(project_root),
            worktree_path=str(worktree_path),
        )
        data = invoke(cfab_dir, ["run", "cancel", "run-0142"])
        assert data["ok"] is True
        assert data["post_cascade"]["factory_bookkeeping_result"]["worktree_removed"] is True
        assert not worktree_path.exists()

    def test_cancel_keep_worktree_flag_skips_removal(self, cfab_dir: Path, tmp_path: Path) -> None:
        project_root = tmp_path / "project"
        project_root.mkdir()
        worktree_path = tmp_path / "worktree"
        worktree_path.mkdir()

        _seed_run_state(
            cfab_dir,
            project_root=str(project_root),
            worktree_path=str(worktree_path),
        )
        invoke(cfab_dir, ["run", "cancel", "run-0142", "--keep-worktree"])
        assert worktree_path.exists()

    def test_cancel_exits_0_on_missing_run_best_effort(self, cfab_dir: Path) -> None:
        result = invoke_raw(cfab_dir, ["run", "cancel", "ghost-run"])
        assert result.exit_code == 0
        data = json.loads(result.output)
        assert data["ok"] is True

    def test_cancel_never_routes_through_transaction(self, cfab_dir: Path) -> None:
        """No manifest.json is created by `run cancel` — confirms it never
        touches engine/transaction.py (R5's deliberately-inverted gating)."""
        _seed_run_state(cfab_dir)
        invoke(cfab_dir, ["run", "cancel", "run-0142"])
        assert not (cfab_dir / "manifest.json").exists()


class TestRunCleanup:
    def test_cleanup_removes_run_dir(self, cfab_dir: Path) -> None:
        run_dir = _seed_run_state(cfab_dir)
        data = invoke(cfab_dir, ["run", "cleanup", "run-0142", "--force"])
        assert data["ok"] is True
        assert not run_dir.exists()

    def test_fr33_cleanup_refuses_a_running_run_without_force(self, cfab_dir: Path) -> None:
        run_dir = _seed_run_state(cfab_dir)
        result = invoke_raw(cfab_dir, ["run", "cleanup", "run-0142"])
        assert result.exit_code == 1
        data = json.loads(result.output)
        assert data["error"]["code"] == "PRECONDITION_ERROR"
        assert data["error"]["details"]["needs"] == "--force"
        assert run_dir.exists()

    def test_fr34_cleanup_refuses_a_run_id_that_is_not_one_path_segment(self, cfab_dir: Path,
                                                                         tmp_path: Path) -> None:
        _seed_run_state(cfab_dir)
        victim = cfab_dir / "victim"
        victim.mkdir()

        results = [invoke_raw(cfab_dir, ["run", "cleanup", run_id, "--force"])
                   for run_id in ("run-0142/../../../victim", "..", ".")]

        assert [result.exit_code for result in results] == [1, 1, 1]
        assert {json.loads(result.output)["error"]["code"] for result in results} == {"VALIDATION_ERROR"}
        assert victim.is_dir()
        assert (cfab_dir / "factory" / "runs" / "run-0142").is_dir()

    def test_cleanup_removes_worktree(self, cfab_dir: Path, tmp_path: Path) -> None:
        project_root = tmp_path / "project"
        project_root.mkdir()
        worktree_path = tmp_path / "worktree"
        worktree_path.mkdir()

        _seed_run_state(
            cfab_dir,
            project_root=str(project_root),
            worktree_path=str(worktree_path),
        )
        data = invoke(cfab_dir, ["run", "cleanup", "run-0142", "--force"])
        assert data["ok"] is True
        assert not worktree_path.exists()

    def test_cleanup_exits_0_on_missing_run(self, cfab_dir: Path) -> None:
        result = invoke_raw(cfab_dir, ["run", "cleanup", "ghost-run"])
        assert result.exit_code == 0


@pytest.fixture
def bookkeeping_not_on_path(monkeypatch):
    """Simulates a process started outside a login shell: no PYTHONPATH entry and nothing imported yet."""
    def is_bookkeeping(name: str) -> bool:
        return name == "factory_bookkeeping" or name.startswith("factory_bookkeeping.")

    saved = {name: module for name, module in sys.modules.items() if is_bookkeeping(name)}
    for name in saved:
        del sys.modules[name]
    monkeypatch.setattr(sys, "path", [p for p in sys.path if not p.rstrip("/").endswith("templates/factory")])
    yield
    for name in [name for name in sys.modules if is_bookkeeping(name)]:
        del sys.modules[name]
    sys.modules.update(saved)


class TestPackagingSeam:
    def test_import_factory_bookkeeping_resolves(self, tmp_path: Path) -> None:
        from cfab_cli.verbs.run import _import_factory_bookkeeping_main

        fb_main = _import_factory_bookkeeping_main(tmp_path)
        assert hasattr(fb_main, "cmd_cancel")
        assert hasattr(fb_main, "cmd_cleanup")
        assert hasattr(fb_main, "cmd_resume_bootstrap")

    def test_deployed_templates_are_used_without_pythonpath(
        self, cfab_dir: Path, bookkeeping_not_on_path
    ) -> None:
        from cfab_cli.verbs.run import _import_factory_bookkeeping_main

        package = cfab_dir / "templates" / "factory" / "factory_bookkeeping"
        package.mkdir(parents=True)
        (package / "__init__.py").write_text("", encoding="utf-8")
        (package / "__main__.py").write_text("SOURCE = 'deployed'\n", encoding="utf-8")

        assert _import_factory_bookkeeping_main(cfab_dir).SOURCE == "deployed"

    def test_source_tree_is_the_last_fallback(self, cfab_dir: Path, bookkeeping_not_on_path) -> None:
        from cfab_cli.verbs.run import _import_factory_bookkeeping_main

        fb_main = _import_factory_bookkeeping_main(cfab_dir)

        # In a checkout the payload's cfab folder is a link into deploy/, so the resolved file is the source tree's.
        assert Path(fb_main.__file__).resolve().parts[-6:-2] == ("deploy", "cfab", "templates", "factory")

    def test_cli_payload_is_used_when_the_store_has_no_templates(
        self, cfab_dir: Path, tmp_path: Path, bookkeeping_not_on_path, monkeypatch
    ) -> None:
        import cfab_cli.setup.payload as payload_mod
        from cfab_cli.verbs.run import _import_factory_bookkeeping_main

        payload_root = tmp_path / "installed" / "payload"
        package = payload_root / "cfab" / "templates" / "factory" / "factory_bookkeeping"
        package.mkdir(parents=True)
        (package / "__init__.py").write_text("", encoding="utf-8")
        (package / "__main__.py").write_text("SOURCE = 'payload'\n", encoding="utf-8")
        monkeypatch.setattr(payload_mod, "locate", lambda explicit: payload_root)

        assert not (cfab_dir / "templates" / "factory").exists()
        assert _import_factory_bookkeeping_main(cfab_dir).SOURCE == "payload"

    def test_unavailable_factory_bookkeeping_is_an_io_error(
        self, cfab_dir: Path, monkeypatch
    ) -> None:
        import cfab_cli.verbs.run as run_mod

        def _boom(_cfab_dir):
            raise ImportError("simulated: factory_bookkeeping not on PYTHONPATH")

        monkeypatch.setattr(run_mod, "_import_factory_bookkeeping_main", _boom)

        result = invoke_raw(cfab_dir, ["run", "cancel", "run-0142"])
        assert result.exit_code == 2
        data = json.loads(result.output)
        assert data["ok"] is False
        assert data["error"]["code"] == "IO_ERROR"
