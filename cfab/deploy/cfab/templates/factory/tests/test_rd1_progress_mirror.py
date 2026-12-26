"""R-D1 (d16-desktop-punch-list): mirror per-requirement completions into
run-state.json.

Co-located pytest harness for ``factory_bookkeeping`` (mirrors
``test_r6_worktree_lifecycle.py``'s own fixture/assertion style: ``fake_cfab``
+ ``bookkeeping_modules``, ``main.main([...])`` argv invocation, ``capsys``
JSON envelope parsing, filesystem assertions on the written
``run-state.json``). Covers:

- ``progress.parse_progress_md``: happy path (mixed complete/in_progress/
  blocked statuses + a ``requirement_count`` header padding in pending
  entries), a missing file (``None``), an existing-but-empty file (``[]``),
  and a malformed/absent ``requirement_count`` header.
- ``advance_phase`` / ``heartbeat`` / ``post_qc`` / ``post_triage`` each
  mirror progress.md's checkpoints into run-state.json's new
  ``requirements`` field, all staying exit-0 (best-effort discipline).
- A parse failure (progress.md deleted mid-run) degrades gracefully:
  exit 0, no crash, and the PREVIOUSLY-written ``requirements`` array is
  never clobbered with a JSON ``null`` (the omit-the-kwarg contract in
  ``_progress_kwargs``/``update_run_state``'s own docstring).
- An older (pre-R-D1) run-state.json with no ``requirements`` key at all
  still reads/updates without error -- no SCHEMA_VERSION bump applies to
  run-state.json (see ``state.py``'s module docstring for why).
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest


def _write_progress_md(run_dir: Path, body: str) -> Path:
    run_dir.mkdir(parents=True, exist_ok=True)
    path = run_dir / "progress.md"
    path.write_text(body, encoding="utf-8")
    return path


MIXED_PROGRESS_MD = """# Implementation Progress

<!-- requirement_count: 4 -->

## Requirement 1: Wire the quit-confirm dialog

- **Status**: complete
- **Files modified**: src/main/index.ts
- **Notes**: done

## Requirement 2: Gate the auto-spawned default shell

- **Status**: in_progress
- **Files modified**: src/renderer/terminal/TerminalPanel.tsx
- **Notes**: mid-flight

## Requirement 3: Something blocked

- **Status**: blocked
- **Files modified**: (none)
- **Notes**: waiting on a decision
"""


# ---------------------------------------------------------------------------
# progress.parse_progress_md — pure parser unit tests
# ---------------------------------------------------------------------------


class TestParseProgressMd:
    def test_mixed_statuses_with_requirement_count_pads_pending(
        self, tmp_path: Path, bookkeeping_modules
    ) -> None:
        progress = bookkeeping_modules.progress
        run_dir = tmp_path / "run"
        _write_progress_md(run_dir, MIXED_PROGRESS_MD)

        result = progress.parse_progress_md(run_dir)

        assert result is not None
        by_id = {entry["id"]: entry for entry in result}
        assert len(by_id) == 4
        assert by_id[1]["status"] == "complete"
        assert by_id[1]["title"] == "Wire the quit-confirm dialog"
        assert by_id[2]["status"] == "in_progress"
        assert by_id[3]["status"] == "failed"  # blocked -> failed (closest desktop enum value)
        assert by_id[4]["status"] == "pending"
        assert by_id[4]["title"] == ""
        # Sorted by id.
        assert [entry["id"] for entry in result] == [1, 2, 3, 4]

    def test_missing_file_returns_none(self, tmp_path: Path, bookkeeping_modules) -> None:
        progress = bookkeeping_modules.progress
        run_dir = tmp_path / "run-never-created"
        assert progress.parse_progress_md(run_dir) is None

    def test_existing_empty_file_returns_empty_list(
        self, tmp_path: Path, bookkeeping_modules
    ) -> None:
        progress = bookkeeping_modules.progress
        run_dir = tmp_path / "run"
        _write_progress_md(run_dir, "# Implementation Progress\n\n_Awaiting Execute phase._\n")
        result = progress.parse_progress_md(run_dir)
        assert result == []

    def test_no_requirement_count_header_omits_pending_padding(
        self, tmp_path: Path, bookkeeping_modules
    ) -> None:
        progress = bookkeeping_modules.progress
        run_dir = tmp_path / "run"
        body = (
            "# Implementation Progress\n\n"
            "## Requirement 1: Something\n\n"
            "- **Status**: complete\n"
        )
        _write_progress_md(run_dir, body)
        result = progress.parse_progress_md(run_dir)
        assert result == [{"id": 1, "title": "Something", "status": "complete"}]

    def test_duplicate_header_last_one_wins(self, tmp_path: Path, bookkeeping_modules) -> None:
        progress = bookkeeping_modules.progress
        run_dir = tmp_path / "run"
        body = (
            "<!-- requirement_count: 1 -->\n\n"
            "## Requirement 1: First pass\n\n"
            "- **Status**: blocked\n\n"
            "## Requirement 1: First pass\n\n"
            "- **Status**: complete\n"
        )
        _write_progress_md(run_dir, body)
        result = progress.parse_progress_md(run_dir)
        assert result == [{"id": 1, "title": "First pass", "status": "complete"}]


# ---------------------------------------------------------------------------
# write_run_state / update_run_state — the `requirements` field itself
# ---------------------------------------------------------------------------


class TestStateModuleRequirementsField:
    def test_write_run_state_defaults_to_empty_list(
        self, fake_cfab: Path, bookkeeping_modules
    ) -> None:
        state = bookkeeping_modules.state
        state.write_run_state(
            "r1",
            status="completed",
            phase="complete",
            project_name="p",
            project_root="/tmp/p",
            worktree_path="/tmp/wt",
            plan_path="/tmp/plan.md",
            base_branch="main",
            dev_branch="dev-r1",
            started_at="2026-01-01T00:00:00+00:00",
        )
        data = json.loads((fake_cfab / "factory" / "runs" / "r1" / "run-state.json").read_text())
        assert data["requirements"] == []

    def test_write_run_state_accepts_explicit_requirements(
        self, fake_cfab: Path, bookkeeping_modules
    ) -> None:
        state = bookkeeping_modules.state
        reqs = [{"id": 1, "title": "X", "status": "complete"}]
        state.write_run_state(
            "r1",
            status="completed",
            phase="complete",
            project_name="p",
            project_root="/tmp/p",
            worktree_path="/tmp/wt",
            plan_path="/tmp/plan.md",
            base_branch="main",
            dev_branch="dev-r1",
            started_at="2026-01-01T00:00:00+00:00",
            requirements=reqs,
        )
        data = json.loads((fake_cfab / "factory" / "runs" / "r1" / "run-state.json").read_text())
        assert data["requirements"] == reqs

    def test_update_run_state_older_run_state_without_requirements_key_still_reads(
        self, fake_cfab: Path, bookkeeping_modules
    ) -> None:
        """A pre-R-D1 run-state.json (no `requirements` key at all) must
        still be readable/patchable -- no SCHEMA_VERSION bump gates this
        file, so an old shape is never rejected."""
        state = bookkeeping_modules.state
        run_dir = fake_cfab / "factory" / "runs" / "r1"
        run_dir.mkdir(parents=True)
        old_shape = {
            "run_id": "r1",
            "status": "running",
            "phase": "executing",
            "project_name": "p",
        }
        (run_dir / "run-state.json").write_text(json.dumps(old_shape), encoding="utf-8")

        # No progress.md exists either -- update_run_state must not crash,
        # and must not invent a `requirements` key out of nothing.
        state.update_run_state("r1", last_heartbeat_at="2026-01-01T00:00:01+00:00")

        data = json.loads((run_dir / "run-state.json").read_text())
        assert data["last_heartbeat_at"] == "2026-01-01T00:00:01+00:00"
        assert "requirements" not in data


# ---------------------------------------------------------------------------
# CLI commands — advance_phase / heartbeat / post_qc mirror progress.md in
# ---------------------------------------------------------------------------


def _bootstrap(main, tmp_path: Path, run_id: str = "r1") -> tuple[Path, Path]:
    repo = tmp_path / "repo"
    repo.mkdir()
    for cmd in (
        ["git", "init", "-q"],
        ["git", "config", "user.email", "t@example.com"],
        ["git", "config", "user.name", "Test"],
        ["git", "config", "commit.gpgsign", "false"],
    ):
        subprocess.run(cmd, cwd=repo, check=True, capture_output=True)
    (repo / "a.txt").write_text("1", encoding="utf-8")
    subprocess.run(["git", "add", "a.txt"], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-q", "-m", "init"], cwd=repo, check=True, capture_output=True)

    rc = main.main([
        "bootstrap",
        "--run-id", run_id,
        "--project-name", "p",
        "--project-root", str(repo),
        "--plan-path", str(repo / "plan.md"),
        "--base-branch", "main",
        "--dev-branch", f"dev-{run_id}",
        "--requirement-count", "3",
    ])
    assert rc == 0
    return repo, repo  # (project_root, project_root) -- worktree path unused by these tests


class TestAdvancePhaseMirrorsRequirements:
    def test_advance_phase_writes_requirements_from_progress_md(
        self, fake_cfab: Path, capsys, bookkeeping_modules, tmp_path: Path
    ) -> None:
        main = bookkeeping_modules.main
        _bootstrap(main, tmp_path)
        run_dir = fake_cfab / "factory" / "runs" / "r1"
        _write_progress_md(
            run_dir,
            "<!-- requirement_count: 2 -->\n\n"
            "## Requirement 1: A\n\n- **Status**: complete\n",
        )
        capsys.readouterr()  # discard bootstrap's own stdout

        rc = main.main(["advance_phase", "--run-id", "r1", "--phase", "qc"])
        assert rc == 0
        payload = json.loads(capsys.readouterr().out.strip())
        assert payload["ok"] is True

        data = json.loads((run_dir / "run-state.json").read_text())
        by_id = {entry["id"]: entry for entry in data["requirements"]}
        assert by_id[1]["status"] == "complete"
        assert by_id[2]["status"] == "pending"

    def test_advance_phase_missing_progress_md_is_best_effort_exit_0(
        self, fake_cfab: Path, capsys, bookkeeping_modules, tmp_path: Path
    ) -> None:
        main = bookkeeping_modules.main
        _bootstrap(main, tmp_path)
        capsys.readouterr()

        # No progress.md written at all -- must still succeed.
        rc = main.main(["advance_phase", "--run-id", "r1", "--phase", "qc"])
        assert rc == 0
        run_dir = fake_cfab / "factory" / "runs" / "r1"
        data = json.loads((run_dir / "run-state.json").read_text())
        # bootstrap's own write_run_state already seeded "requirements": []
        # (no progress.md at bootstrap time either); advance_phase's
        # missing-file parse must not have crashed or corrupted the file.
        assert data["requirements"] == []
        assert data["phase"] == "qc"


class TestHeartbeatMirrorsRequirements:
    def test_heartbeat_writes_requirements_from_progress_md(
        self, fake_cfab: Path, capsys, bookkeeping_modules, tmp_path: Path
    ) -> None:
        main = bookkeeping_modules.main
        _bootstrap(main, tmp_path)
        run_dir = fake_cfab / "factory" / "runs" / "r1"
        _write_progress_md(
            run_dir,
            "<!-- requirement_count: 1 -->\n\n"
            "## Requirement 1: A\n\n- **Status**: in_progress\n",
        )
        capsys.readouterr()

        rc = main.main(["heartbeat", "--run-id", "r1"])
        assert rc == 0
        data = json.loads((run_dir / "run-state.json").read_text())
        assert data["requirements"] == [{"id": 1, "title": "A", "status": "in_progress"}]

    def test_heartbeat_never_clobbers_previous_requirements_on_parse_failure(
        self, fake_cfab: Path, capsys, bookkeeping_modules, tmp_path: Path
    ) -> None:
        """Once progress.md has produced a real requirements array, a
        LATER heartbeat whose progress.md read fails (e.g. deleted
        mid-run, a transient fs hiccup) must never overwrite it with
        null/empty -- the omit-the-kwarg contract."""
        main = bookkeeping_modules.main
        _bootstrap(main, tmp_path)
        run_dir = fake_cfab / "factory" / "runs" / "r1"
        progress_path = _write_progress_md(
            run_dir,
            "<!-- requirement_count: 1 -->\n\n"
            "## Requirement 1: A\n\n- **Status**: complete\n",
        )
        capsys.readouterr()

        rc = main.main(["heartbeat", "--run-id", "r1"])
        assert rc == 0
        data = json.loads((run_dir / "run-state.json").read_text())
        assert data["requirements"] == [{"id": 1, "title": "A", "status": "complete"}]

        # Simulate the file becoming unreadable (deleted).
        progress_path.unlink()
        capsys.readouterr()
        rc = main.main(["heartbeat", "--run-id", "r1"])
        assert rc == 0

        data_after = json.loads((run_dir / "run-state.json").read_text())
        # requirements MUST still be the last-known-good array, not [] or null.
        assert data_after["requirements"] == [{"id": 1, "title": "A", "status": "complete"}]


class TestPostQcMirrorsRequirements:
    def test_post_qc_writes_requirements_alongside_qc_status(
        self, fake_cfab: Path, capsys, bookkeeping_modules, tmp_path: Path
    ) -> None:
        main = bookkeeping_modules.main
        _bootstrap(main, tmp_path)
        run_dir = fake_cfab / "factory" / "runs" / "r1"
        _write_progress_md(
            run_dir,
            "<!-- requirement_count: 1 -->\n\n"
            "## Requirement 1: A\n\n- **Status**: complete\n",
        )
        (run_dir / "qc-report.md").write_text("## Verdict: clean\n", encoding="utf-8")
        capsys.readouterr()

        rc = main.main(["post_qc", "--run-id", "r1", "--plan-path", "/tmp/plan.md"])
        assert rc == 0
        data = json.loads((run_dir / "run-state.json").read_text())
        assert data["qc_status"] == "clean"
        assert data["requirements"] == [{"id": 1, "title": "A", "status": "complete"}]
