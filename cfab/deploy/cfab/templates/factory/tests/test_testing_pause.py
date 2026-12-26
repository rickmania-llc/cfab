"""The environment pause (test_pause) and testing-phase progress (testing_state)."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

RUN_ID = "r1"
PAUSE = {
    "step": "deploy",
    "stage": "initial",
    "reason": "deploy failed twice",
    "error": "exit 1",
    "tried": "retried once",
    "check": "is host 192.0.2.12 up",
}


def _run_dir(cfab: Path) -> Path:
    return cfab / "factory" / "runs" / RUN_ID


def _seed_run(cfab: Path, **fields) -> None:
    run_dir = _run_dir(cfab)
    run_dir.mkdir(parents=True, exist_ok=True)
    data = {
        "run_id": RUN_ID,
        "status": "running",
        "phase": "testing",
        "project_name": "demo",
        "test_track": {"id": "2", "label": "Track 2", "values": {"host": "192.0.2.12"}},
        **fields,
    }
    (run_dir / "run-state.json").write_text(json.dumps(data), encoding="utf-8")


def _state(cfab: Path) -> dict:
    return json.loads((_run_dir(cfab) / "run-state.json").read_text(encoding="utf-8"))


def _call(mods, capsys, *argv: str) -> dict:
    rc = mods.main.main(list(argv))
    assert rc == 0
    return json.loads(capsys.readouterr().out.strip().splitlines()[-1])


def _pause_file(tmp_path: Path, record: dict, name: str = "pause.json") -> Path:
    path = tmp_path / name
    path.write_text(json.dumps(record), encoding="utf-8")
    return path


def _set(mods, capsys, tmp_path: Path, record: dict = PAUSE) -> dict:
    return _call(mods, capsys, "test_pause", "--run-id", RUN_ID, "--set", str(_pause_file(tmp_path, record)))


def _clear(mods, capsys, action: str) -> dict:
    return _call(mods, capsys, "test_pause", "--run-id", RUN_ID, "--clear", action)


def _progress(mods, capsys, *extra: str) -> dict:
    return _call(mods, capsys, "testing_state", "--run-id", RUN_ID, *extra)


def _is_iso(value: str) -> bool:
    return datetime.fromisoformat(value).tzinfo is not None


class TestSetPause:
    def test_R15_T1_fr83_set_records_the_pause_with_a_timestamp(self, tmp_path, fake_cfab, capsys,
                                                                bookkeeping_modules) -> None:
        _seed_run(fake_cfab)

        output = _set(bookkeeping_modules, capsys, tmp_path)

        recorded = _state(fake_cfab)["testing_pause"]
        assert output["ok"] is True
        assert {key: recorded[key] for key in PAUSE} == PAUSE
        assert set(recorded) == set(PAUSE) | {"paused_at"}
        assert _is_iso(recorded["paused_at"])

    def test_R15_T2_fr83_setting_a_pause_leaves_status_phase_and_track(self, tmp_path, fake_cfab, capsys,
                                                                        bookkeeping_modules) -> None:
        _seed_run(fake_cfab)
        before = _state(fake_cfab)

        _set(bookkeeping_modules, capsys, tmp_path)

        after = _state(fake_cfab)
        assert after["status"] == "running"
        assert after["phase"] == "testing"
        assert after["test_track"] == before["test_track"]

    @pytest.mark.parametrize("step", ["lint", "cases"])
    def test_R15_T3_fr82_a_step_outside_the_environment_steps_is_rejected(
        self, tmp_path, fake_cfab, capsys, bookkeeping_modules, step
    ) -> None:
        _seed_run(fake_cfab, testing_pause=None)

        output = _set(bookkeeping_modules, capsys, tmp_path, {**PAUSE, "step": step})

        assert output["ok"] is False
        assert _state(fake_cfab)["testing_pause"] is None

    def test_R15_T4_fr82_every_environment_step_is_accepted(self, tmp_path, fake_cfab, capsys,
                                                            bookkeeping_modules) -> None:
        _seed_run(fake_cfab)

        for step in ("files", "build", "deploy", "readiness", "reach"):
            assert _set(bookkeeping_modules, capsys, tmp_path, {**PAUSE, "step": step})["ok"] is True
            assert _clear(bookkeeping_modules, capsys, "resume")["ok"] is True

        assert [entry["step"] for entry in _state(fake_cfab)["testing"]["pauses"]] == [
            "files", "build", "deploy", "readiness", "reach",
        ]

    def test_fr83_an_unknown_stage_or_bad_field_is_rejected(self, tmp_path, fake_cfab, capsys,
                                                       bookkeeping_modules) -> None:
        _seed_run(fake_cfab)

        bad_stage = _set(bookkeeping_modules, capsys, tmp_path, {**PAUSE, "stage": "round-4"})
        bad_field = _set(bookkeeping_modules, capsys, tmp_path, {**PAUSE, "error": ["x"]})
        not_object = _set(bookkeeping_modules, capsys, tmp_path, ["deploy"])

        assert [bad_stage["ok"], bad_field["ok"], not_object["ok"]] == [False, False, False]
        assert "testing_pause" not in _state(fake_cfab)

    def test_fr83_an_unreadable_pause_file_or_missing_run_is_not_ok(self, tmp_path, fake_cfab, capsys,
                                                               bookkeeping_modules) -> None:
        assert _set(bookkeeping_modules, capsys, tmp_path)["error"] == "run_state_missing"
        assert _clear(bookkeeping_modules, capsys, "resume")["error"] == "run_state_missing"

        _seed_run(fake_cfab)
        broken = tmp_path / "broken.json"
        broken.write_text("{", encoding="utf-8")

        output = _call(bookkeeping_modules, capsys, "test_pause", "--run-id", RUN_ID, "--set", str(broken))

        assert output == {**output, "ok": False, "error": "pause_unreadable"}

    def test_fr84_set_and_clear_are_mutually_exclusive(self, tmp_path, fake_cfab, capsys, bookkeeping_modules) -> None:
        _seed_run(fake_cfab)

        with pytest.raises(SystemExit) as exc:
            bookkeeping_modules.main.main(
                ["test_pause", "--run-id", RUN_ID, "--set", str(_pause_file(tmp_path, PAUSE)), "--clear", "skip"]
            )

        assert exc.value.code == 2
        assert "not allowed with argument" in capsys.readouterr().err


class TestClearPause:
    def test_R15_T5_fr84_clear_resume_moves_the_record_into_pauses(self, tmp_path, fake_cfab, capsys,
                                                                    bookkeeping_modules) -> None:
        _seed_run(fake_cfab)
        _set(bookkeeping_modules, capsys, tmp_path)
        paused = _state(fake_cfab)["testing_pause"]

        output = _clear(bookkeeping_modules, capsys, "resume")

        data = _state(fake_cfab)
        last = data["testing"]["pauses"][-1]
        assert output["ok"] is True
        assert data["testing_pause"] is None
        assert {key: last[key] for key in paused} == paused
        assert last["action"] == "resume"
        assert _is_iso(last["cleared_at"])
        assert "test_status" not in data

    def test_R15_T6_fr84_clear_skip_records_not_run(self, tmp_path, fake_cfab, capsys, bookkeeping_modules) -> None:
        _seed_run(fake_cfab)
        _set(bookkeeping_modules, capsys, tmp_path)

        output = _clear(bookkeeping_modules, capsys, "skip")

        data = _state(fake_cfab)
        assert data["testing_pause"] is None
        assert data["testing"]["pauses"][-1]["action"] == "skip"
        assert data["test_status"] == "not_run"
        assert data["test_status_reason"] == "skipped at an environment pause"
        assert output["test_status"] == "not_run"

    def test_R15_T7_fr84_clear_cancel_records_the_action_and_no_verdict(self, tmp_path, fake_cfab, capsys,
                                                                         bookkeeping_modules) -> None:
        _seed_run(fake_cfab)
        _set(bookkeeping_modules, capsys, tmp_path)

        _clear(bookkeeping_modules, capsys, "cancel")

        data = _state(fake_cfab)
        assert data["testing"]["pauses"][-1]["action"] == "cancel"
        assert data["testing_pause"] is None
        assert "test_status" not in data

    def test_R15_T8_fr84_clearing_with_no_pause_is_an_ok_no_op(self, fake_cfab, capsys,
                                                               bookkeeping_modules) -> None:
        earlier = {**PAUSE, "paused_at": "2026-10-01T00:00:00+00:00", "cleared_at": "2026-10-01T01:00:00+00:00",
                   "action": "resume"}
        _seed_run(fake_cfab, testing_pause=None, testing={"pauses": [earlier]})

        output = _clear(bookkeeping_modules, capsys, "resume")

        assert output["ok"] is True
        assert output["cleared"] is False
        assert _state(fake_cfab)["testing"]["pauses"] == [earlier]

    def test_R15_T9_fr84_successive_pauses_are_kept_in_order(self, tmp_path, fake_cfab, capsys,
                                                             bookkeeping_modules) -> None:
        _seed_run(fake_cfab)

        _set(bookkeeping_modules, capsys, tmp_path, {**PAUSE, "step": "deploy"})
        _clear(bookkeeping_modules, capsys, "resume")
        _set(bookkeeping_modules, capsys, tmp_path, {**PAUSE, "step": "reach"})
        _clear(bookkeeping_modules, capsys, "skip")

        pauses = _state(fake_cfab)["testing"]["pauses"]
        assert [(entry["step"], entry["action"]) for entry in pauses] == [("deploy", "resume"), ("reach", "skip")]

    def test_R15_T10_ac61_a_paused_run_stays_paused_however_old_its_heartbeat(
        self, tmp_path, fake_cfab, capsys, bookkeeping_modules
    ) -> None:
        stale = (datetime.now(timezone.utc) - timedelta(hours=72)).isoformat()
        _seed_run(fake_cfab, last_heartbeat_at=stale)
        _set(bookkeeping_modules, capsys, tmp_path)

        for _ in range(2):
            read = bookkeeping_modules.state.read_run_state(RUN_ID)
            status = _call(bookkeeping_modules, capsys, "status", "--run-id", RUN_ID)
            held = _call(bookkeeping_modules, capsys, "tracks_in_use", "--project-name", "demo")
            assert read["status"] == "running" and read["testing_pause"] is not None
            assert status["state"]["status"] == "running" and status["state"]["testing_pause"] is not None
            assert held["held"][0]["paused"] is True
            assert _state(fake_cfab)["testing_pause"] is not None

        assert _state(fake_cfab)["last_heartbeat_at"] == stale


class TestTestingState:
    def test_R15_T11_fr83_records_stage_and_step_and_refreshes_the_heartbeat(self, fake_cfab, capsys,
                                                                             bookkeeping_modules) -> None:
        _seed_run(fake_cfab, last_heartbeat_at="2026-10-01T00:00:00+00:00")

        output = _progress(bookkeeping_modules, capsys, "--stage", "initial", "--step", "deploy")

        data = _state(fake_cfab)
        assert output["ok"] is True
        assert data["testing"]["stage"] == "initial"
        assert data["testing"]["step"] == "deploy"
        assert datetime.fromisoformat(data["last_heartbeat_at"]) > datetime(2026, 10, 1, tzinfo=timezone.utc)

    def test_R15_T12_fr83_records_the_phase_status(self, fake_cfab, capsys, bookkeeping_modules) -> None:
        _seed_run(fake_cfab)

        _progress(bookkeeping_modules, capsys, "--stage", "end", "--step", "done", "--status", "done")

        testing = _state(fake_cfab)["testing"]
        assert testing["status"] == "done"
        assert _is_iso(testing["ended_at"])

    @pytest.mark.parametrize("argv,bad", [
        (["--stage", "round-4", "--step", "deploy"], "--stage: invalid choice: 'round-4'"),
        (["--stage", "initial", "--step", "bake"], "--step: invalid choice: 'bake'"),
    ])
    def test_R15_T13_fr83_an_unknown_stage_or_step_writes_nothing(self, fake_cfab, capsys, bookkeeping_modules,
                                                                  argv, bad) -> None:
        _seed_run(fake_cfab, testing={"stage": "initial", "step": "deploy"})

        with pytest.raises(SystemExit) as exc:
            bookkeeping_modules.main.main(["testing_state", "--run-id", RUN_ID, *argv])

        assert exc.value.code == 2
        assert bad in capsys.readouterr().err
        testing = _state(fake_cfab)["testing"]
        assert (testing["stage"], testing["step"]) == ("initial", "deploy")

    def test_R15_T14_fr83_keeps_the_other_testing_fields(self, fake_cfab, capsys, bookkeeping_modules) -> None:
        kept = {
            "status": "running",
            "rounds_used": 1,
            "placed_files": ["secrets.json"],
            "e2e_lock": {"sha256": "abc"},
            "pauses": [{**PAUSE, "action": "resume"}],
        }
        _seed_run(fake_cfab, testing=dict(kept))

        _progress(bookkeeping_modules, capsys, "--stage", "round-2", "--step", "deploy")

        testing = _state(fake_cfab)["testing"]
        assert {key: testing[key] for key in ("rounds_used", "placed_files", "e2e_lock", "pauses")} == {
            key: kept[key] for key in ("rounds_used", "placed_files", "e2e_lock", "pauses")
        }
        assert testing["status"] == "running"

    def test_R15_T15_fr83_records_not_run_with_its_reason(self, fake_cfab, capsys, bookkeeping_modules) -> None:
        _seed_run(fake_cfab)

        output = _progress(bookkeeping_modules, capsys, "--stage", "initial", "--step", "lock",
                           "--test-status", "not_run", "--test-reason", "e2e.md missing")

        data = _state(fake_cfab)
        assert output["ok"] is True
        assert data["test_status"] == "not_run"
        assert data["test_status_reason"] == "e2e.md missing"

    def test_R15_T16_fr83_an_agent_failure_reason_is_stored_verbatim(self, fake_cfab, capsys,
                                                                     bookkeeping_modules) -> None:
        _seed_run(fake_cfab)
        reason = "test agent failed at round-1: tool crashed"

        _progress(bookkeeping_modules, capsys, "--stage", "round-1", "--step", "cases",
                  "--test-status", "not_run", "--test-reason", reason)

        assert _state(fake_cfab)["test_status_reason"] == reason

    def test_R15_T17_fr83_any_other_test_status_is_refused(self, fake_cfab, capsys, bookkeeping_modules) -> None:
        _seed_run(fake_cfab)

        with pytest.raises(SystemExit) as exc:
            bookkeeping_modules.main.main(["testing_state", "--run-id", RUN_ID, "--stage", "initial", "--step", "lock",
                                           "--test-status", "pass", "--test-reason", "x"])

        assert exc.value.code == 2
        assert "--test-status: invalid choice: 'pass'" in capsys.readouterr().err
        assert "test_status" not in _state(fake_cfab)

    def test_R15_T18_fr83_a_test_status_without_a_reason_is_refused(self, fake_cfab, capsys,
                                                                    bookkeeping_modules) -> None:
        _seed_run(fake_cfab)

        output = _progress(bookkeeping_modules, capsys, "--stage", "initial", "--step", "lock",
                           "--test-status", "not_run")

        assert output["ok"] is False
        assert output["error"] == "test_reason_required"
        assert "test_status" not in _state(fake_cfab)

    @pytest.mark.parametrize("kwargs,error", [
        ({"stage": "round-4", "step": "deploy"}, "invalid_progress"),
        ({"stage": "initial", "step": "deploy", "status": "paused"}, "invalid_status"),
        ({"stage": "initial", "step": "deploy", "test_status": "pass", "test_reason": "x"}, "invalid_test_status"),
    ])
    def test_fr83_direct_callers_get_the_same_refusals(self, fake_cfab, bookkeeping_modules, kwargs, error) -> None:
        _seed_run(fake_cfab)
        stage, step = kwargs.pop("stage"), kwargs.pop("step")

        result = bookkeeping_modules.testing.record_progress(RUN_ID, stage, step, **kwargs)

        assert result == {"ok": False, "error": error}
        assert "testing" not in _state(fake_cfab)

    def test_fr11_a_reason_without_a_status_is_refused(self, fake_cfab, capsys, bookkeeping_modules) -> None:
        _seed_run(fake_cfab)

        output = _progress(bookkeeping_modules, capsys, "--stage", "initial", "--step", "lock",
                           "--test-reason", "e2e.md missing")

        assert output["error"] == "test_status_required"
        assert "testing" not in _state(fake_cfab)

    def test_fr11_running_records_the_start_once_and_a_missing_run_is_not_ok(self, fake_cfab, capsys,
                                                                        bookkeeping_modules) -> None:
        assert _progress(bookkeeping_modules, capsys, "--stage", "initial", "--step", "lock")["error"] == \
            "run_state_missing"
        _seed_run(fake_cfab)

        _progress(bookkeeping_modules, capsys, "--stage", "initial", "--step", "lock", "--status", "running")
        started = _state(fake_cfab)["testing"]["started_at"]
        _progress(bookkeeping_modules, capsys, "--stage", "initial", "--step", "files", "--status", "running")

        assert _state(fake_cfab)["testing"]["started_at"] == started
        assert _is_iso(started)


class TestUnknownKeys:
    def test_R15_T19_fr83_pause_and_progress_writes_keep_unknown_keys(self, tmp_path, fake_cfab, capsys,
                                                                      bookkeeping_modules) -> None:
        _seed_run(fake_cfab, x_custom={"a": 1})

        _set(bookkeeping_modules, capsys, tmp_path)
        assert _state(fake_cfab)["x_custom"] == {"a": 1}
        _clear(bookkeeping_modules, capsys, "resume")
        assert _state(fake_cfab)["x_custom"] == {"a": 1}
        _progress(bookkeeping_modules, capsys, "--stage", "initial", "--step", "deploy")
        assert _state(fake_cfab)["x_custom"] == {"a": 1}
