"""Tests for the run cleanup gate: who may delete a run dir, and how the run's entry is found."""

from __future__ import annotations

import json
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from click.testing import CliRunner

from tests.conftest import make_epic, make_feature


def _seed_run(cfab_dir: Path, run_id: str, raw: str | None = None, **state: Any) -> Path:
    run_dir = cfab_dir / "factory" / "runs" / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    now = datetime.now(timezone.utc).isoformat()
    payload = {
        "run_id": run_id,
        "status": "completed",
        "phase": "complete",
        "project_name": "cfab",
        "project_root": "",
        "worktree_path": "",
        "plan_path": "",
        "started_at": now,
        "last_heartbeat_at": now,
        **state,
    }
    text = raw if raw is not None else json.dumps(payload, indent=2)
    (run_dir / "run-state.json").write_text(text, encoding="utf-8")
    return run_dir


def _slugs(epic: str = "e1", feature: str = "f1", rd: str = "1-x") -> dict[str, str]:
    return {"epic_slug": epic, "feature_slug": feature, "rd_slug": rd}


def _seed_entries(cfab_dir: Path, *entries: dict[str, Any], epic: str = "e1", feature: str = "f1") -> Path:
    if not (cfab_dir / "planning" / "epics" / epic / "epic.json").exists():
        make_epic(cfab_dir, epic)
    feature_dir = make_feature(cfab_dir, epic, feature, status="complete")
    feature_file = feature_dir / "feature.json"
    data = json.loads(feature_file.read_text())
    data["factory_runs"] = list(entries)
    feature_file.write_text(json.dumps(data, indent=2))
    return feature_file


def _entry(run_id: str, **fields: Any) -> dict[str, Any]:
    return {"run_id": run_id, "plan_slug": "1-x-plan", "status": "completed", **fields}


def _signed(run_id: str, outcome: str = "approved", **fields: Any) -> dict[str, Any]:
    return _entry(run_id, sign_off={"outcome": outcome, "signed_at": "2026-10-23T10:00:00Z"}, **fields)


def _cleanup(cfab_dir: Path, run_id: str, *flags: str) -> tuple[int, dict]:
    from cfab_cli.cli import cli

    result = CliRunner().invoke(
        cli, ["run", "cleanup", run_id, *flags], obj={"human": False, "cfab_dir": cfab_dir}
    )
    return result.exit_code, json.loads(result.output)


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", "-c", "user.name=T", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false", *args],
        cwd=repo, capture_output=True, text=True, check=True,
    )


def _repo_with_worktree(tmp_path: Path) -> tuple[Path, Path]:
    project = tmp_path / "project"
    project.mkdir()
    _git(project, "init", "-q", "-b", "main")
    (project / "a.txt").write_text("1\n", encoding="utf-8")
    _git(project, "add", "-A")
    _git(project, "commit", "-q", "--no-verify", "-m", "init")
    worktree = tmp_path / "trees" / "proj-r1"
    _git(project, "worktree", "add", "-q", "-b", "dev-x", str(worktree))
    return project, worktree


def test_R7_T1_fr33_signed_off_completed_run_removed_without_flags(cfab_dir: Path) -> None:
    run_dir = _seed_run(cfab_dir, "r1", **_slugs())
    _seed_entries(cfab_dir, _signed("r1"))

    code, data = _cleanup(cfab_dir, "r1")

    assert code == 0
    assert not run_dir.exists()
    assert data["post_cascade"]["factory_bookkeeping_result"]["removed"] is True


def test_R7_T2_fr56_changes_requested_and_blocked_also_allow_cleanup(cfab_dir: Path) -> None:
    dirs = [_seed_run(cfab_dir, run_id, **_slugs()) for run_id in ("ra", "rb")]
    _seed_entries(cfab_dir, _signed("ra", "changes-requested"), _signed("rb", "blocked"))

    codes = [_cleanup(cfab_dir, run_id)[0] for run_id in ("ra", "rb")]

    assert codes == [0, 0]
    assert not any(d.exists() for d in dirs)


def test_R7_T3_fr33_failed_unsigned_run_refused_needing_confirm(cfab_dir: Path) -> None:
    run_dir = _seed_run(cfab_dir, "r2", status="failed", **_slugs())
    _seed_entries(cfab_dir, _entry("r2", status="failed"))

    code, data = _cleanup(cfab_dir, "r2")

    assert code == 1
    assert data["error"]["code"] == "PRECONDITION_ERROR"
    details = data["error"]["details"]
    assert isinstance(details.pop("reason"), str) and details == {
        "run_id": "r2",
        "status": "failed",
        "test_status": None,
        "sign_off_outcome": None,
        "needs": "--confirm",
    }
    assert run_dir.exists()


@pytest.mark.parametrize("status", ["failed", "cancelled"])
def test_R7_T4_fr33_failed_or_cancelled_run_removed_with_confirm(cfab_dir: Path, status: str) -> None:
    run_dir = _seed_run(cfab_dir, "r2", status=status, **_slugs())
    _seed_entries(cfab_dir, _entry("r2", status=status))

    code, _ = _cleanup(cfab_dir, "r2", "--confirm")

    assert code == 0
    assert not run_dir.exists()


def test_R7_T5_fr33_completed_unsigned_run_refused_needing_force(cfab_dir: Path) -> None:
    run_dir = _seed_run(cfab_dir, "r3", **_slugs())
    _seed_entries(cfab_dir, _entry("r3", test_status="pass"))

    results = [_cleanup(cfab_dir, "r3"), _cleanup(cfab_dir, "r3", "--confirm")]

    for code, data in results:
        assert code == 1
        details = data["error"]["details"]
        assert (details["needs"], details["reason"], details["test_status"]) == ("--force", "not_reviewed", "pass")
    assert run_dir.exists()


def test_R7_T6_fr33_completed_run_removed_with_force(cfab_dir: Path) -> None:
    run_dir = _seed_run(cfab_dir, "r3", **_slugs())
    _seed_entries(cfab_dir, _entry("r3", test_status="pass"))

    code, _ = _cleanup(cfab_dir, "r3", "--force")

    assert code == 0
    assert not run_dir.exists()


def test_R7_T7_fr59_completed_never_recorded_run_refused_not_reviewed(cfab_dir: Path) -> None:
    _seed_run(cfab_dir, "r4", **_slugs())
    _seed_entries(cfab_dir, _signed("other"))

    code, data = _cleanup(cfab_dir, "r4")

    assert code == 1
    assert (data["error"]["details"]["needs"], data["error"]["details"]["reason"]) == ("--force", "not_reviewed")


def test_R7_T8_fr33_running_and_paused_runs_refused_run_active_and_forced(cfab_dir: Path) -> None:
    running = _seed_run(cfab_dir, "r5", status="running", phase="qc", **_slugs())
    paused = _seed_run(
        cfab_dir, "r6", status="running", phase="testing", testing_pause={"step": "deploy"}, **_slugs()
    )

    refusals = [_cleanup(cfab_dir, run_id) for run_id in ("r5", "r6")]

    for code, data in refusals:
        assert code == 1
        assert (data["error"]["details"]["needs"], data["error"]["details"]["reason"]) == ("--force", "run_active")
    assert running.exists() and paused.exists()
    assert [_cleanup(cfab_dir, run_id, "--force")[0] for run_id in ("r5", "r6")] == [0, 0]
    assert not running.exists() and not paused.exists()


def test_R7_T9_fr33_unreadable_run_state_refused(cfab_dir: Path) -> None:
    run_dir = _seed_run(cfab_dir, "r7", raw="{broken")

    code, data = _cleanup(cfab_dir, "r7")

    assert code == 1
    assert (data["error"]["details"]["needs"], data["error"]["details"]["reason"]) == (
        "--force",
        "run_state_unreadable",
    )
    assert run_dir.exists()


def test_R7_T10_fr33_missing_run_dir_answers_ok_removed_false(cfab_dir: Path) -> None:
    code, data = _cleanup(cfab_dir, "r8")

    assert code == 0
    assert data["ok"] is True
    assert data["post_cascade"]["factory_bookkeeping_result"]["removed"] is False


def test_R7_T11_fr59_entry_found_through_run_state_slugs(cfab_dir: Path) -> None:
    run_dir = _seed_run(cfab_dir, "r11", epic_slug="e1", feature_slug="f1", rd_slug="1-x")
    _seed_entries(cfab_dir, _signed("r11"), epic="e1", feature="f1")
    _seed_entries(cfab_dir, _entry("r11"), epic="e2", feature="f2")

    code, _ = _cleanup(cfab_dir, "r11")

    assert code == 0
    assert not run_dir.exists()


def test_R7_T12_fr59_entry_found_through_plan_path(cfab_dir: Path) -> None:
    plan_path = cfab_dir / "planning/epics/e1/features/f1/plans/1-x-plan.md"
    run_dir = _seed_run(cfab_dir, "r12", plan_path=str(plan_path))
    _seed_entries(cfab_dir, _signed("r12"), epic="e1", feature="f1")

    code, _ = _cleanup(cfab_dir, "r12")

    assert code == 0
    assert not run_dir.exists()


def test_R7_T13_fr59_entry_found_by_scanning_factory_runs(cfab_dir: Path) -> None:
    run_dir = _seed_run(cfab_dir, "r13", status="completed", phase="complete")
    _seed_entries(cfab_dir, _entry("x1"), epic="e1", feature="f1")
    _seed_entries(cfab_dir, _signed("r13"), epic="e2", feature="f9")

    code, _ = _cleanup(cfab_dir, "r13")

    assert code == 0
    assert not run_dir.exists()


def test_R7_T14_fr59_scan_reads_only_planning_feature_files(cfab_dir: Path) -> None:
    run_dir = _seed_run(cfab_dir, "r14")
    signed = {"factory_runs": [_signed("r14")]}
    for stray in (
        cfab_dir / "planning" / "stray" / "feature.json",
        cfab_dir / "planning" / "epics" / "e2" / "feature.json",
        cfab_dir / "planning" / "epics" / "e2" / "features" / "f9" / "nested" / "feature.json",
    ):
        stray.parent.mkdir(parents=True, exist_ok=True)
        stray.write_text(json.dumps(signed))

    code, data = _cleanup(cfab_dir, "r14")

    assert code == 1
    assert data["error"]["details"]["reason"] == "not_reviewed"
    assert run_dir.exists()


def test_R7_T15_fr58_sign_off_history_without_sign_off_counts_as_signed(cfab_dir: Path) -> None:
    run_dir = _seed_run(cfab_dir, "r15", **_slugs())
    _seed_entries(cfab_dir, _entry("r15", sign_off_history=[{"outcome": "changes-requested"}]))

    code, _ = _cleanup(cfab_dir, "r15")

    assert code == 0
    assert not run_dir.exists()


def test_R7_T16_fr33_force_overrides_needs_confirm(cfab_dir: Path) -> None:
    run_dir = _seed_run(cfab_dir, "r16", status="failed", **_slugs())

    code, _ = _cleanup(cfab_dir, "r16", "--force")

    assert code == 0
    assert not run_dir.exists()


def test_R7_T17_fr33_refusal_leaves_the_worktree_in_place(cfab_dir: Path, tmp_path: Path) -> None:
    project, worktree = _repo_with_worktree(tmp_path)
    _seed_run(cfab_dir, "r17", status="running", project_root=str(project), worktree_path=str(worktree))

    code, _ = _cleanup(cfab_dir, "r17")

    assert code == 1
    assert worktree.is_dir()
    assert str(worktree) in _git(project, "worktree", "list").stdout


def test_R7_T18_fr33_allowed_cleanup_with_keep_worktree_keeps_it(cfab_dir: Path, tmp_path: Path) -> None:
    project, worktree = _repo_with_worktree(tmp_path)
    run_dir = _seed_run(
        cfab_dir, "r18", project_root=str(project), worktree_path=str(worktree), **_slugs()
    )
    _seed_entries(cfab_dir, _signed("r18"))

    code, _ = _cleanup(cfab_dir, "r18", "--keep-worktree")

    assert code == 0
    assert not run_dir.exists()
    assert worktree.is_dir()


def test_R7_T19_fr33_refusal_decided_without_importing_bookkeeping(
    cfab_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import cfab_cli.verbs.run as run_mod

    def boom(_cfab_dir):
        raise ImportError("simulated: factory_bookkeeping not on PYTHONPATH")

    monkeypatch.setattr(run_mod, "_import_factory_bookkeeping_main", boom)
    _seed_run(cfab_dir, "r19", status="running")

    code, data = _cleanup(cfab_dir, "r19")

    assert code == 1
    assert data["ok"] is False
    assert data["error"]["code"] == "PRECONDITION_ERROR"
    assert "factory_bookkeeping_result" not in json.dumps(data)


def test_resume_and_cancel_answer_io_error_when_bookkeeping_is_unavailable(
    cfab_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import cfab_cli.verbs.run as run_mod
    from cfab_cli.cli import cli

    def boom(_cfab_dir):
        raise ImportError("simulated: factory_bookkeeping not on PYTHONPATH")

    monkeypatch.setattr(run_mod, "_import_factory_bookkeeping_main", boom)
    _seed_run(cfab_dir, "r1", status="running")

    for verb in ("resume", "cancel"):
        result = CliRunner().invoke(cli, ["run", verb, "r1"], obj={"human": False, "cfab_dir": cfab_dir})
        data = json.loads(result.output)
        assert (result.exit_code, data["ok"], data["error"]["code"]) == (2, False, "IO_ERROR")
        assert "simulated" in data["error"]["message"]


def test_R7_T23_fr33_refused_and_allowed_envelopes_differ_only_where_intended(cfab_dir: Path) -> None:
    _seed_run(cfab_dir, "allowed", **_slugs())
    _seed_run(cfab_dir, "refused", **_slugs())
    _seed_entries(cfab_dir, _signed("allowed"), _entry("refused"))

    allowed_code, allowed = _cleanup(cfab_dir, "allowed")
    refused_code, refused = _cleanup(cfab_dir, "refused")

    assert (allowed_code, allowed["ok"], allowed["verb"]) == (0, True, "run cleanup")
    assert "factory_bookkeeping_result" in allowed["post_cascade"]
    assert (refused_code, refused["ok"], refused["verb"]) == (1, False, "run cleanup")
    assert refused["error"]["code"] == "PRECONDITION_ERROR"
    assert refused["error"]["details"]["needs"] == "--force"


def test_fr59_slugs_that_find_nothing_fall_back_to_plan_path_and_scan(cfab_dir: Path) -> None:
    plan_path = cfab_dir / "planning/epics/e2/features/f9/plans/1-x-plan.md"
    run_dir = _seed_run(cfab_dir, "rfb", plan_path=str(plan_path), **_slugs("e1", "nope"))
    _seed_entries(cfab_dir, _signed("rfb"), epic="e2", feature="f9")

    code, _ = _cleanup(cfab_dir, "rfb")

    assert code == 0
    assert not run_dir.exists()


@pytest.mark.parametrize(
    "state",
    [
        {"epic_slug": "..", "feature_slug": "f1"},
        {"epic_slug": 7, "feature_slug": "f1"},
        {"plan_path": "/elsewhere/plans/1-x-plan.md"},
        {"plan_path": 42},
    ],
)
def test_fr59_unsafe_or_unusable_hints_are_ignored(cfab_dir: Path, state: dict[str, Any]) -> None:
    _seed_run(cfab_dir, "rbad", **state)
    epic_dir = cfab_dir / "planning" / "epics"
    epic_dir.mkdir(parents=True, exist_ok=True)
    (epic_dir / "broken").mkdir()
    (epic_dir / "broken" / "features" / "fx").mkdir(parents=True)
    (epic_dir / "broken" / "features" / "fx" / "feature.json").write_text("{broken")

    code, data = _cleanup(cfab_dir, "rbad")

    assert code == 1
    assert data["error"]["details"]["reason"] == "not_reviewed"


def test_fr33_non_object_run_state_counts_as_unreadable(cfab_dir: Path) -> None:
    _seed_run(cfab_dir, "rlist", raw="[1, 2]")

    code, data = _cleanup(cfab_dir, "rlist")

    assert code == 1
    assert data["error"]["details"]["reason"] == "run_state_unreadable"
    assert data["error"]["details"]["status"] is None


def test_fr33_test_status_falls_back_to_run_state(cfab_dir: Path) -> None:
    _seed_run(cfab_dir, "rts", status="running", test_status="failing")

    _, data = _cleanup(cfab_dir, "rts")

    assert data["error"]["details"]["test_status"] == "failing"


def test_allowed_cleanup_with_bookkeeping_unavailable_is_an_io_error(
    cfab_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import cfab_cli.verbs.run as run_mod

    def boom(_cfab_dir):
        raise ImportError("simulated: factory_bookkeeping not on PYTHONPATH")

    monkeypatch.setattr(run_mod, "_import_factory_bookkeeping_main", boom)
    run_dir = _seed_run(cfab_dir, "rok", **_slugs())
    _seed_entries(cfab_dir, _signed("rok"))

    code, data = _cleanup(cfab_dir, "rok")

    assert (code, data["ok"], data["error"]["code"]) == (2, False, "IO_ERROR")
    assert data["error"]["details"]["run_id"] == "rok"
    assert run_dir.is_dir()


def test_cleanup_that_leaves_the_run_dir_behind_is_an_io_error(
    cfab_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import cfab_cli.verbs.run as run_mod

    # Mirrors bookkeeping after a failed rmtree: it logs, then still answers ok.
    def cmd_cleanup(args):
        print(json.dumps({"ok": True, "command": "cleanup", "run_id": args.run_id, "removed": False}))
        return 0

    monkeypatch.setattr(
        run_mod, "_import_factory_bookkeeping_main", lambda _cfab_dir: SimpleNamespace(cmd_cleanup=cmd_cleanup)
    )
    run_dir = _seed_run(cfab_dir, "rleft", **_slugs())
    _seed_entries(cfab_dir, _signed("rleft"))

    code, data = _cleanup(cfab_dir, "rleft")

    assert (code, data["ok"], data["error"]["code"]) == (2, False, "IO_ERROR")
    assert data["error"]["details"]["factory_bookkeeping_result"]["removed"] is False
    assert run_dir.is_dir()


def test_cancel_whose_bookkeeping_reports_a_failure_is_an_io_error(
    cfab_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import cfab_cli.verbs.run as run_mod
    from cfab_cli.cli import cli

    def cmd_cancel(_args):
        raise OSError("disk full")

    monkeypatch.setattr(
        run_mod, "_import_factory_bookkeeping_main", lambda _cfab_dir: SimpleNamespace(cmd_cancel=cmd_cancel)
    )
    _seed_run(cfab_dir, "rfail", status="running")

    result = CliRunner().invoke(cli, ["run", "cancel", "rfail"], obj={"human": False, "cfab_dir": cfab_dir})
    data = json.loads(result.output)

    assert (result.exit_code, data["ok"], data["error"]["code"]) == (2, False, "IO_ERROR")
    assert "disk full" in data["error"]["message"]
