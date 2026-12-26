"""The run-state artifacts map and the run-state lock."""

from __future__ import annotations

import contextlib
import json
import logging
import os
import subprocess
import sys
import textwrap
import time
from pathlib import Path

import pytest

RUN_ID = "run-0001"
STARTED = "2026-01-05T09:00:00+00:00"
TEMPLATES_FACTORY_DIR = Path(__file__).resolve().parent.parent

FIXED_KEYS = [
    "run_id", "status", "phase", "model", "project_name", "project_root", "worktree_path",
    "plan_path", "base_branch", "dev_branch", "started_at", "completed_at", "total_cost_usd",
    "qc_status", "triage_status", "phase_timings", "pid", "last_seq", "source", "last_heartbeat_at",
]

ALL_RUN_FILES = [
    ("run-state.json", "run_state"),
    ("project.json", "project"),
    ("progress.md", "progress"),
    ("test-contract.md", "test_contract"),
    ("qc-report.md", "qc_report"),
    ("findings.json", "findings"),
    ("triage-report.md", "triage_report"),
    ("triage-state.md", "triage_state"),
    ("e2e.md", "manual_tests"),
    ("DIFF.md", "diff_markdown"),
    ("diff.html", "diff_html"),
    ("run-metrics.json", "run_metrics"),
]


def _run_dir(cfab: Path, run_id: str = RUN_ID) -> Path:
    return cfab / "factory" / "runs" / run_id


def _path(cfab: Path, run_id: str = RUN_ID) -> Path:
    return _run_dir(cfab, run_id) / "run-state.json"


def _read(cfab: Path, run_id: str = RUN_ID) -> dict:
    return json.loads(_path(cfab, run_id).read_text(encoding="utf-8"))


def _write(state, run_id: str = RUN_ID, **extra) -> None:
    state.write_run_state(
        run_id,
        status="running",
        phase="initialized",
        project_name="inventory",
        project_root="/work/inventory",
        worktree_path="/work/trees/inventory-run-0001",
        plan_path="/work/plans/1-batch-import-plan.md",
        base_branch="main",
        dev_branch="dev-batch-import",
        started_at=STARTED,
        last_heartbeat_at=STARTED,
        **extra,
    )


def _touch(run_dir: Path, *names: str) -> None:
    for name in names:
        (run_dir / name).write_text("x", encoding="utf-8")


def _dump(cfab: Path, data: dict, run_id: str = RUN_ID) -> None:
    path = _path(cfab, run_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")


def _fixed_record() -> dict:
    record = {key: None for key in FIXED_KEYS}
    record.update(run_id=RUN_ID, status="running", phase="initialized", phase_timings={}, last_seq=0)
    return record


@pytest.fixture
def lock_spy(bookkeeping_modules, monkeypatch):
    state = bookkeeping_modules.state
    real = state.acquire_advisory_lock
    calls: list[Path] = []

    @contextlib.contextmanager
    def spy(target, **kwargs):
        calls.append(Path(target))
        with real(target, **kwargs) as acquired:
            yield acquired

    monkeypatch.setattr(state, "acquire_advisory_lock", spy)
    return calls


class TestArtifactsMap:
    def test_R1_T1_fr17_lists_run_state_and_project_after_the_first_write(self, fake_cfab, bookkeeping_modules) -> None:
        run_dir = _run_dir(fake_cfab)
        run_dir.mkdir(parents=True)
        _touch(run_dir, "project.json")

        _write(bookkeeping_modules.state)

        artifacts = _read(fake_cfab)["artifacts"]
        assert len(artifacts) == 2
        assert artifacts["run-state.json"] == {"path": "run-state.json", "kind": "run_state"}
        assert artifacts["project.json"] == {"path": "project.json", "kind": "project"}

    def test_R1_T2_fr17_registers_reports_written_after_the_previous_write(self, fake_cfab, bookkeeping_modules) -> None:
        state = bookkeeping_modules.state
        _write(state)
        _touch(_run_dir(fake_cfab), "project.json", "qc-report.md", "findings.json", "DIFF.md")

        state.update_run_state(RUN_ID, phase="qc")

        artifacts = _read(fake_cfab)["artifacts"]
        assert artifacts["qc-report.md"]["kind"] == "qc_report"
        assert artifacts["findings.json"]["kind"] == "findings"
        assert artifacts["DIFF.md"]["kind"] == "diff_markdown"

    def test_R1_T3_fr17_maps_every_named_run_file_to_its_kind_in_table_order(self, fake_cfab, bookkeeping_modules) -> None:
        state = bookkeeping_modules.state
        _write(state)
        _touch(_run_dir(fake_cfab), *[name for name, _ in reversed(ALL_RUN_FILES) if name != "run-state.json"])

        state.update_run_state(RUN_ID, last_heartbeat_at=STARTED)

        artifacts = _read(fake_cfab)["artifacts"]
        assert list(artifacts) == [name for name, _ in ALL_RUN_FILES]
        assert [entry["kind"] for entry in artifacts.values()] == [kind for _, kind in ALL_RUN_FILES]

    def test_R1_T4_fr17_gives_an_unlisted_file_the_kind_other(self, fake_cfab, bookkeeping_modules) -> None:
        state = bookkeeping_modules.state
        _write(state)
        _touch(_run_dir(fake_cfab), "notes.txt")

        state.update_run_state(RUN_ID, phase="executing")

        assert _read(fake_cfab)["artifacts"]["notes.txt"] == {"path": "notes.txt", "kind": "other"}

    def test_R1_T5_fr17_leaves_temp_lock_files_and_subdirectories_out(self, fake_cfab, bookkeeping_modules) -> None:
        state = bookkeeping_modules.state
        _write(state)
        run_dir = _run_dir(fake_cfab)
        _touch(run_dir, "findings.json.tmp", "run-state.json.lock")
        (run_dir / "logs").mkdir()
        _touch(run_dir / "logs", "shot.png")

        state.update_run_state(RUN_ID, phase="qc")

        artifacts = _read(fake_cfab)["artifacts"]
        assert list(artifacts) == ["run-state.json"]
        for key, entry in artifacts.items():
            for text in (key, entry["path"]):
                assert "logs" not in text and ".tmp" not in text and ".lock" not in text

    def test_R1_T6_fr17_records_each_path_relative_to_the_run_dir(self, fake_cfab, bookkeeping_modules) -> None:
        state = bookkeeping_modules.state
        _write(state)
        _touch(_run_dir(fake_cfab), "project.json", "qc-report.md")

        state.update_run_state(RUN_ID, phase="qc")

        artifacts = _read(fake_cfab)["artifacts"]
        assert len(artifacts) == 3
        for key, entry in artifacts.items():
            assert entry["path"] == key
            assert not entry["path"].startswith("/")
            assert str(_run_dir(fake_cfab)) not in entry["path"]

    def test_R1_T7_fr17_drops_a_file_once_it_has_been_deleted(self, fake_cfab, bookkeeping_modules) -> None:
        state = bookkeeping_modules.state
        _write(state)
        _touch(_run_dir(fake_cfab), "qc-report.md")
        state.update_run_state(RUN_ID, phase="qc")
        assert "qc-report.md" in _read(fake_cfab)["artifacts"]

        (_run_dir(fake_cfab) / "qc-report.md").unlink()
        state.update_run_state(RUN_ID, last_heartbeat_at=STARTED)

        assert "qc-report.md" not in _read(fake_cfab)["artifacts"]

    def test_fr17_unreadable_run_dir_still_lists_run_state(self, tmp_path, bookkeeping_modules) -> None:
        assert bookkeeping_modules.artifacts.build_artifacts(tmp_path / "absent") == {
            "run-state.json": {"path": "run-state.json", "kind": "run_state"},
        }


class TestKeyOrder:
    def test_R1_T8_fr17_keeps_unknown_keys_and_their_positions(self, fake_cfab, bookkeeping_modules) -> None:
        record = {**_fixed_record(), "requirements": [], "custom_note": "keep me", "usage": {"status": "empty"}}
        _dump(fake_cfab, record)
        before = list(record)

        bookkeeping_modules.state.update_run_state(RUN_ID, phase="triaging")

        data = _read(fake_cfab)
        assert data["custom_note"] == "keep me"
        assert [key for key in data if key in before] == before

    def test_R1_T9_fr17_replaces_artifacts_in_place_and_appends_a_missing_one(self, fake_cfab, bookkeeping_modules) -> None:
        _dump(fake_cfab, {**_fixed_record(), "requirements": [], "artifacts": {}, "custom_note": "x"}, "run-a")
        _dump(fake_cfab, {**_fixed_record(), "requirements": [], "custom_note": "x"}, "run-b")
        index_before = list(_read(fake_cfab, "run-a")).index("artifacts")

        bookkeeping_modules.state.update_run_state("run-a", phase="qc")
        bookkeeping_modules.state.update_run_state("run-b", phase="qc")

        keys_a = list(_read(fake_cfab, "run-a"))
        assert keys_a.index("artifacts") == index_before
        assert keys_a[keys_a.index("artifacts") + 1] == "custom_note"
        assert list(_read(fake_cfab, "run-b"))[-1] == "artifacts"

    def test_R1_T10_fr17_places_additive_fields_between_requirements_and_artifacts(self, fake_cfab, bookkeeping_modules) -> None:
        _write(bookkeeping_modules.state, additive_fields={"pipeline_version": "v2", "deploy_commit": None})

        data = _read(fake_cfab)
        keys = list(data)
        assert keys[keys.index("requirements") + 1:] == ["pipeline_version", "deploy_commit", "artifacts"]
        assert "deploy_commit" in data and data["deploy_commit"] is None

    def test_R1_T11_fr17_adds_no_new_field_without_additive_fields(self, fake_cfab, bookkeeping_modules) -> None:
        _write(bookkeeping_modules.state)

        data = _read(fake_cfab)
        assert list(data) == FIXED_KEYS + ["requirements", "artifacts"]
        for key in ("pipeline_version", "deploy_commit", "epic_slug", "models"):
            assert key not in data


class TestRunStateLock:
    def test_R1_T12_fr17_loses_no_key_when_two_processes_update_at_once(self, fake_cfab, bookkeeping_modules) -> None:
        _write(bookkeeping_modules.state)
        script = textwrap.dedent(
            """
            import sys
            from factory_bookkeeping import state
            prefix = sys.argv[1]
            for i in range(20):
                state.update_run_state("run-0001", **{f"{prefix}_{i}": i})
            """
        )
        env = {**os.environ, "PYTHONPATH": str(TEMPLATES_FACTORY_DIR), "CFAB_DIR": str(fake_cfab)}
        procs = [
            subprocess.Popen([sys.executable, "-c", script, prefix], env=env)
            for prefix in ("a", "b")
        ]
        assert [proc.wait(timeout=120) for proc in procs] == [0, 0]

        data = _read(fake_cfab)
        for prefix in ("a", "b"):
            for i in range(20):
                assert data[f"{prefix}_{i}"] == i

    def test_R1_T13_fr17_acquires_the_lock_once_per_update(self, fake_cfab, bookkeeping_modules, lock_spy) -> None:
        _write(bookkeeping_modules.state)
        lock_spy.clear()

        bookkeeping_modules.state.update_run_state(RUN_ID, phase="qc")

        assert lock_spy == [_path(fake_cfab)]

    def test_R1_T14_fr17_acquires_the_lock_once_on_the_finalize_merge_path(self, fake_cfab, bookkeeping_modules, lock_spy) -> None:
        _write(bookkeeping_modules.state)
        lock_spy.clear()

        bookkeeping_modules.state.finalize_run_state(RUN_ID, overrides={"status": "completed"}, fallback={})

        assert len(lock_spy) == 1
        assert _read(fake_cfab)["status"] == "completed"

    def test_R1_T15_fr17_acquires_the_lock_once_on_the_fallback_path(self, fake_cfab, bookkeeping_modules, lock_spy) -> None:
        fallback = dict(
            status="failed", phase="executing", project_name="", project_root="", worktree_path="",
            plan_path="", base_branch="", dev_branch="", started_at=STARTED, completed_at=STARTED,
        )

        start = time.monotonic()
        bookkeeping_modules.state.finalize_run_state(
            RUN_ID, overrides={"qc_status": "clean"}, fallback=fallback,
        )

        assert time.monotonic() - start < 5
        assert len(lock_spy) == 1
        data = _read(fake_cfab)
        assert data["status"] == "failed"
        assert data["qc_status"] == "clean"

    def test_R1_T16_fr17_missing_run_raises_and_creates_no_run_dir(self, fake_cfab, bookkeeping_modules) -> None:
        with pytest.raises(FileNotFoundError):
            bookkeeping_modules.state.update_run_state("run-missing", phase="qc")

        assert not _run_dir(fake_cfab, "run-missing").exists()

    def test_R1_T17_fr17_no_writer_adds_a_trailing_newline(self, fake_cfab, bookkeeping_modules) -> None:
        state = bookkeeping_modules.state
        endings = []
        _write(state)
        endings.append(_path(fake_cfab).read_bytes()[-1:])
        state.update_run_state(RUN_ID, phase="qc")
        endings.append(_path(fake_cfab).read_bytes()[-1:])
        state.finalize_run_state(RUN_ID, overrides={"status": "completed"}, fallback={})
        endings.append(_path(fake_cfab).read_bytes()[-1:])

        assert endings == [b"}", b"}", b"}"]

    def test_R1_T18_fr17_writes_and_warns_when_the_lock_times_out(self, fake_cfab, bookkeeping_modules, monkeypatch, caplog) -> None:
        state = bookkeeping_modules.state
        _write(state)

        @contextlib.contextmanager
        def timed_out(target, **kwargs):
            yield False

        monkeypatch.setattr(state, "acquire_advisory_lock", timed_out)
        with caplog.at_level(logging.WARNING):
            state.update_run_state(RUN_ID, phase="qc")

        assert _read(fake_cfab)["phase"] == "qc"
        assert any(
            record.levelno == logging.WARNING and "lock" in record.getMessage()
            for record in caplog.records
        )


NEW_FIELDS = ("test_track", "test_status", "test_status_reason", "testing", "testing_pause")
LONG_RUN_ID = "7c8d9e0f-3a4b-4c5d-8e6f-7a8b9c0d1e2f"


def _artifacts(mods, run_dir: Path) -> dict:
    return mods.artifacts.build_artifacts(run_dir)


class TestTestingArtifacts:
    def test_R10_T1_fr23_new_run_files_have_their_kinds(self, tmp_path, bookkeeping_modules) -> None:
        names = ["e2e-results.json", "test-report.md", "review-checklist.md", "review-reruns.json", "backlog-handoff.md"]
        _touch(tmp_path, *names)

        artifacts = _artifacts(bookkeeping_modules, tmp_path)

        assert [artifacts[name]["kind"] for name in names] == [
            "e2e_results", "test_report", "review_checklist", "review_reruns", "backlog_handoff",
        ]

    def test_R10_T2_fr23_evidence_directory_adds_the_two_evidence_entries(self, tmp_path, bookkeeping_modules) -> None:
        (tmp_path / "evidence" / "M-1").mkdir(parents=True)
        _touch(tmp_path / "evidence", "index.json")
        _touch(tmp_path / "evidence" / "M-1", "p1-01-login.png")

        artifacts = _artifacts(bookkeeping_modules, tmp_path)

        assert artifacts["evidence/"] == {"path": "evidence/", "kind": "evidence_dir"}
        assert artifacts["evidence/index.json"] == {"path": "evidence/index.json", "kind": "evidence_index"}

    def test_R10_T3_fr23_no_evidence_directory_means_no_evidence_entries(self, tmp_path, bookkeeping_modules) -> None:
        _touch(tmp_path, "findings.json")

        artifacts = _artifacts(bookkeeping_modules, tmp_path)

        assert "evidence/" not in artifacts and "evidence/index.json" not in artifacts

    def test_R10_T4_fr23_individual_evidence_files_never_appear(self, tmp_path, bookkeeping_modules) -> None:
        for case, name in (("M-1", "p1-01-login.png"), ("M-2", "p1-01-note.txt")):
            (tmp_path / "evidence" / case).mkdir(parents=True)
            _touch(tmp_path / "evidence" / case, name)

        artifacts = _artifacts(bookkeeping_modules, tmp_path)

        assert not [key for key in artifacts if "M-1/" in key or "M-2/" in key]

    def test_R10_T5_fr23_both_entries_appear_for_an_empty_evidence_directory(self, tmp_path, bookkeeping_modules) -> None:
        (tmp_path / "evidence").mkdir()

        artifacts = _artifacts(bookkeeping_modules, tmp_path)

        assert "evidence/" in artifacts and "evidence/index.json" in artifacts

    def test_R10_T6_fr23_regular_file_named_evidence_adds_no_evidence_entries(self, tmp_path, bookkeeping_modules) -> None:
        _touch(tmp_path, "evidence")

        artifacts = _artifacts(bookkeeping_modules, tmp_path)

        assert "evidence/" not in artifacts and "evidence/index.json" not in artifacts

    def test_R10_T7_fr23_files_in_other_subdirectories_stay_out(self, tmp_path, bookkeeping_modules) -> None:
        for sub, name in (("logs", "x.txt"), ("testing", "plan.json")):
            (tmp_path / sub).mkdir()
            _touch(tmp_path / sub, name)

        artifacts = _artifacts(bookkeeping_modules, tmp_path)

        assert not [key for key in artifacts if "x.txt" in key or "plan.json" in key]

    def test_fr23_evidence_entries_reach_run_state_on_update(self, fake_cfab, bookkeeping_modules) -> None:
        state = bookkeeping_modules.state
        _write(state)
        (_run_dir(fake_cfab) / "evidence").mkdir()
        _touch(_run_dir(fake_cfab), "e2e-results.json")

        state.update_run_state(RUN_ID, phase="testing")

        assert list(_read(fake_cfab)["artifacts"]) == [
            "run-state.json", "e2e-results.json", "evidence/", "evidence/index.json",
        ]


class TestTestingPaths:
    def test_R10_T8_fr45_review_worktree_path_has_a_review_suffix(self, bookkeeping_modules) -> None:
        path = bookkeeping_modules.paths.get_review_worktree_path("cfab", LONG_RUN_ID, Path("/tmp/cs"))

        assert path == Path("/tmp/cs/trees/cfab-7c8d9e0f-review")

    def test_R10_T9_fr23_evidence_directory_sits_in_the_run_dir(self, bookkeeping_modules) -> None:
        assert bookkeeping_modules.paths.get_evidence_dir("r1", Path("/tmp/cs")) == Path("/tmp/cs/factory/runs/r1/evidence")

    def test_R10_T10_fr23_factory_temp_directory_defaults_to_tmp(self, bookkeeping_modules, monkeypatch) -> None:
        monkeypatch.delenv(bookkeeping_modules.paths.FACTORY_TMP_ROOT_ENV, raising=False)

        assert bookkeeping_modules.paths.get_factory_tmp_dir("r1") == Path("/tmp/factory-r1")

    def test_R10_T11_fr23_factory_temp_directory_can_be_redirected(self, bookkeeping_modules, monkeypatch, tmp_path) -> None:
        monkeypatch.setenv(bookkeeping_modules.paths.FACTORY_TMP_ROOT_ENV, str(tmp_path))

        path = bookkeeping_modules.paths.get_factory_tmp_dir("r1")

        assert path.is_relative_to(tmp_path)
        assert not path.is_relative_to(Path("/tmp/factory-r1"))

    def test_fr23_review_worktree_path_defaults_to_cfab_dir(self, fake_cfab, bookkeeping_modules) -> None:
        assert bookkeeping_modules.paths.get_review_worktree_path("cfab", LONG_RUN_ID) == (
            fake_cfab / "trees" / "cfab-7c8d9e0f-review"
        )


class TestTestingRunStateFields:
    def test_R10_T12_fr23_sc3_readers_tolerate_a_run_state_without_the_new_fields(self, fake_cfab, bookkeeping_modules) -> None:
        state = bookkeeping_modules.state
        _dump(fake_cfab, _fixed_record())

        assert state.read_run_state(RUN_ID)["status"] == "running"
        state.update_run_state(RUN_ID, phase="qc")

        data = _read(fake_cfab)
        assert data["phase"] == "qc"
        assert not [key for key in NEW_FIELDS if key in data]

    def test_R10_T13_fr23_sc3_update_without_the_new_fields_keeps_them(self, fake_cfab, bookkeeping_modules) -> None:
        state = bookkeeping_modules.state
        kept = {"test_track": {"id": "2"}, "testing": {"stage": "initial"}, "testing_pause": {"step": "deploy"}}
        _dump(fake_cfab, {**_fixed_record(), **kept})

        state.update_run_state(RUN_ID, last_heartbeat_at="2026-01-05T09:05:00+00:00")

        data = _read(fake_cfab)
        assert {key: data[key] for key in kept} == kept

    def test_R10_T14_fr23_sc3_run_state_schema_doc_documents_the_new_fields(self) -> None:
        doc = (TEMPLATES_FACTORY_DIR / "run-state-schema.md").read_text(encoding="utf-8")

        for field in NEW_FIELDS:
            assert f"`{field}`" in doc
        stages = ["initial", "round-1", "round-2", "round-3", "final", "end"]
        steps = ["lock", "files", "build", "deploy", "readiness", "reach", "cases", "fix", "remove_files", "finalize", "done"]
        assert " | ".join(f"`{value}`" for value in stages) in doc
        assert " | ".join(f"`{value}`" for value in steps) in doc
