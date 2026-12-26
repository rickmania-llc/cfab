"""Tracks: which runs hold one (tracks_in_use) and how bootstrap records the launch choice."""

from __future__ import annotations

import builtins
import importlib.util
import io
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from tests.git_helpers import make_repo

TEMPLATES_FACTORY_DIR = Path(__file__).resolve().parent.parent
DESIGN_RULES = TEMPLATES_FACTORY_DIR.parents[2] / "tests" / "test_design_rules.py"
TRACK_2 = {"id": "2", "label": "Track 2 (qa2 · 192.0.2.12)", "values": {"build": "qa2", "host": "192.0.2.12"}}
TRACKS = [
    {"id": "1", "label": "Track 1", "values": {"build": "qa1", "host": "192.0.2.11"}},
    TRACK_2,
    {"id": "3", "label": "Track 3", "values": {"build": "qa3", "host": "192.0.2.13"}},
]


def _runs(cfab: Path) -> Path:
    return cfab / "factory" / "runs"


def _seed_run(cfab: Path, run_id: str, *, project: str = "atlas", status: str = "running",
              phase: str = "executing", **fields) -> None:
    run_dir = _runs(cfab) / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    data = {"run_id": run_id, "status": status, "phase": phase, "project_name": project, **fields}
    (run_dir / "run-state.json").write_text(json.dumps(data), encoding="utf-8")


def _testing_input(tmp_path: Path, payload: dict | None = None) -> Path:
    path = tmp_path / "testing-input.json"
    path.write_text(json.dumps({"version": 1, "tracks": TRACKS} if payload is None else payload), encoding="utf-8")
    return path


def _held(mods, capsys, *extra: str) -> dict:
    rc = mods.main.main(["tracks_in_use", "--project-name", "atlas", *extra])
    assert rc == 0
    payload = json.loads(capsys.readouterr().out.strip())
    assert payload["ok"] is True
    assert payload["command"] == "tracks_in_use"
    return payload


def _argv(repo: Path, tmp_path: Path, run_id: str, *extra: str, dev: str | None = None) -> list[str]:
    return [
        "bootstrap",
        "--run-id", run_id,
        "--project-name", "atlas",
        "--project-root", str(repo),
        "--plan-path", str(tmp_path / "plan.md"),
        "--base-branch", "main",
        "--dev-branch", dev or f"dev-{run_id}",
        *extra,
    ]


def _bootstrap(mods, capsys, argv: list[str]) -> tuple[int, dict]:
    rc = mods.main.main(argv)
    return rc, json.loads(capsys.readouterr().out.strip().splitlines()[-1])


def _state(cfab: Path, run_id: str) -> dict:
    return json.loads((_runs(cfab) / run_id / "run-state.json").read_text(encoding="utf-8"))


def _no_side_effects(cfab: Path, run_id: str) -> None:
    assert not (_runs(cfab) / run_id).exists()
    assert not (cfab / "trees" / f"atlas-{run_id[:8]}").exists()


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    return make_repo(tmp_path / "repo")


class TestTracksInUse:
    def test_R13_T1_fr4_lists_a_running_runs_held_track(self, fake_cfab, capsys, bookkeeping_modules) -> None:
        _seed_run(fake_cfab, "aaa", test_track={"id": "2", "label": "T2", "values": {}})

        payload = _held(bookkeeping_modules, capsys)

        assert payload["held"] == [
            {"track_id": "2", "run_id": "aaa", "status": "running", "phase": "executing", "paused": False}
        ]

    def test_R13_T2_fr4_a_paused_run_is_listed_paused(self, fake_cfab, capsys, bookkeeping_modules) -> None:
        _seed_run(fake_cfab, "bbb", phase="testing", test_track={"id": "3"}, testing_pause={"step": "deploy"})

        payload = _held(bookkeeping_modules, capsys)

        assert {"track_id": "3", "run_id": "bbb", "status": "running", "phase": "testing", "paused": True} in payload["held"]

    def test_R13_T3_fr4_terminal_other_project_and_trackless_runs_are_skipped(
        self, fake_cfab, capsys, bookkeeping_modules
    ) -> None:
        for number, status in enumerate(("completed", "failed", "cancelled"), start=1):
            _seed_run(fake_cfab, f"done-{status}", status=status, test_track={"id": str(number)})
        _seed_run(fake_cfab, "other", project="other", test_track={"id": "1"})
        _seed_run(fake_cfab, "plain")

        assert _held(bookkeeping_modules, capsys)["held"] == []

    def test_R13_T4_fr4_exclude_run_omits_that_run(self, fake_cfab, capsys, bookkeeping_modules) -> None:
        _seed_run(fake_cfab, "aaa", test_track={"id": "2"})
        _seed_run(fake_cfab, "ccc", test_track={"id": "1"})

        payload = _held(bookkeeping_modules, capsys, "--exclude-run", "aaa")

        assert [entry["run_id"] for entry in payload["held"]] == ["ccc"]

    def test_R13_T5_fr4_reads_only_run_state_and_ignores_non_runs(
        self, fake_cfab, capsys, bookkeeping_modules
    ) -> None:
        project_only = _runs(fake_cfab) / "project-only"
        project_only.mkdir(parents=True)
        (project_only / "project.json").write_text(json.dumps({"projectName": "atlas"}), encoding="utf-8")
        broken = _runs(fake_cfab) / "broken"
        broken.mkdir()
        (broken / "run-state.json").write_text("{broken", encoding="utf-8")
        (_runs(fake_cfab) / ".tracks.lock").write_text("", encoding="utf-8")

        payload = _held(bookkeeping_modules, capsys)

        assert payload["held"] == []

    def test_fr4_no_runs_dir_holds_nothing(self, fake_cfab, bookkeeping_modules) -> None:
        assert bookkeeping_modules.testing.tracks_in_use("atlas") == []

    def test_fr4_command_survives_an_unexpected_error(self, fake_cfab, capsys, bookkeeping_modules, monkeypatch) -> None:
        def boom(*_args, **_kwargs):
            raise RuntimeError("boom")

        monkeypatch.setattr(bookkeeping_modules.testing, "tracks_in_use", boom)

        rc = bookkeeping_modules.main.main(["tracks_in_use", "--project-name", "atlas"])
        payload = json.loads(capsys.readouterr().out.strip())

        assert rc == 0
        assert payload["ok"] is False
        assert payload["held"] == []
        assert payload["error"] == "RuntimeError"


class TestBootstrapTrack:
    def test_R13_T6_fr4_test_track_records_id_label_and_values(
        self, fake_cfab, capsys, bookkeeping_modules, repo, tmp_path
    ) -> None:
        config = _testing_input(tmp_path)

        rc, payload = _bootstrap(bookkeeping_modules, capsys, _argv(
            repo, tmp_path, "r1", "--test-track", "2", "--test-config-file", str(config)))

        assert rc == 0
        assert payload["ok"] is True
        assert _state(fake_cfab, "r1")["test_track"] == TRACK_2

    def test_R13_T7_fr4_unknown_track_exits_2_with_no_side_effect(
        self, fake_cfab, capsys, bookkeeping_modules, repo, tmp_path
    ) -> None:
        config = _testing_input(tmp_path, {"tracks": TRACKS[:2]})

        rc, payload = _bootstrap(bookkeeping_modules, capsys, _argv(
            repo, tmp_path, "r9", "--test-track", "9", "--test-config-file", str(config)))

        assert rc == 2
        assert payload["ok"] is False
        assert payload["error"] == "unknown_track"
        _no_side_effects(fake_cfab, "r9")

    def test_R13_T8_fr4_a_held_track_exits_2_naming_the_holder(
        self, fake_cfab, capsys, bookkeeping_modules, repo, tmp_path
    ) -> None:
        _seed_run(fake_cfab, "aaa", test_track={"id": "2", "label": "T2", "values": {}})

        rc, payload = _bootstrap(bookkeeping_modules, capsys, _argv(
            repo, tmp_path, "r9", "--test-track", "2", "--test-config-file", str(_testing_input(tmp_path))))

        assert rc == 2
        assert payload["error"] == "track_taken"
        assert payload["holder"]["run_id"] == "aaa"
        assert "aaa" in payload["message"]
        _no_side_effects(fake_cfab, "r9")

    def test_R13_T9_fr4_allow_taken_track_accepts_a_held_track(
        self, fake_cfab, capsys, bookkeeping_modules, repo, tmp_path
    ) -> None:
        _seed_run(fake_cfab, "aaa", test_track={"id": "2", "label": "T2", "values": {}})

        rc, _ = _bootstrap(bookkeeping_modules, capsys, _argv(
            repo, tmp_path, "r1", "--test-track", "2", "--test-config-file", str(_testing_input(tmp_path)),
            "--allow-taken-track"))

        assert rc == 0
        assert _state(fake_cfab, "r1")["test_track"]["id"] == "2"

    def test_R13_T10_fr4_a_paused_runs_track_counts_as_taken(
        self, fake_cfab, capsys, bookkeeping_modules, repo, tmp_path
    ) -> None:
        _seed_run(fake_cfab, "bbb", phase="testing", test_track={"id": "3"}, testing_pause={"step": "reach"})

        rc, payload = _bootstrap(bookkeeping_modules, capsys, _argv(
            repo, tmp_path, "r9", "--test-track", "3", "--test-config-file", str(_testing_input(tmp_path))))

        assert rc == 2
        assert payload["error"] == "track_taken"
        assert payload["holder"]["run_id"] == "bbb"

    def test_R13_T11_fr4_a_terminal_runs_track_is_free(
        self, fake_cfab, capsys, bookkeeping_modules, repo, tmp_path
    ) -> None:
        _seed_run(fake_cfab, "ddd", status="completed", test_track={"id": "2"})

        rc, _ = _bootstrap(bookkeeping_modules, capsys, _argv(
            repo, tmp_path, "r1", "--test-track", "2", "--test-config-file", str(_testing_input(tmp_path))))

        assert rc == 0

    def test_R13_T18_fr4_an_unreadable_test_config_exits_2_with_no_side_effect(
        self, fake_cfab, capsys, bookkeeping_modules, repo, tmp_path
    ) -> None:
        broken = tmp_path / "broken" / "testing-input.json"
        broken.parent.mkdir()
        broken.write_text("{broken", encoding="utf-8")

        missing_rc, missing = _bootstrap(bookkeeping_modules, capsys, _argv(
            repo, tmp_path, "r9", "--test-track", "2", "--test-config-file", str(tmp_path / "absent.json")))
        broken_rc, unparseable = _bootstrap(bookkeeping_modules, capsys, _argv(
            repo, tmp_path, "r9", "--test-track", "2", "--test-config-file", str(broken)))

        assert missing_rc == 2 and missing["error"] == "test_config_unreadable"
        assert broken_rc == 2 and unparseable["error"] == "test_config_unreadable"
        _no_side_effects(fake_cfab, "r9")

    def test_R13_T19_fr4_a_config_without_tracks_makes_every_id_unknown(
        self, fake_cfab, capsys, bookkeeping_modules, repo, tmp_path
    ) -> None:
        config = _testing_input(tmp_path, {"version": 1, "e2e": {"enabled": True, "instructions": "x"}})

        rc, payload = _bootstrap(bookkeeping_modules, capsys, _argv(
            repo, tmp_path, "r9", "--test-track", "1", "--test-config-file", str(config)))

        assert rc == 2
        assert payload["error"] == "unknown_track"
        assert payload["available"] == []

    def test_R13_T20_fr4_two_racing_bootstraps_give_exactly_one_winner(self, fake_cfab, repo, tmp_path) -> None:
        config = _testing_input(tmp_path)
        env = {**os.environ, "PYTHONPATH": str(TEMPLATES_FACTORY_DIR), "CFAB_DIR": str(fake_cfab)}
        procs = [
            subprocess.Popen(
                [sys.executable, "-m", "factory_bookkeeping",
                 *_argv(repo, tmp_path, run_id, "--test-track", "2", "--test-config-file", str(config))],
                env=env, cwd=str(TEMPLATES_FACTORY_DIR), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            )
            for run_id in ("race-aa1", "race-bb2")
        ]
        results = []
        for run_id, proc in zip(("race-aa1", "race-bb2"), procs):
            out, _ = proc.communicate(timeout=120)
            results.append((proc.returncode, json.loads(out.strip().splitlines()[-1]), run_id))

        assert sorted(rc for rc, _, _ in results) == [0, 2]
        winner = next(run_id for rc, _, run_id in results if rc == 0)
        loser = next(payload for rc, payload, _ in results if rc == 2)
        assert _state(fake_cfab, winner)["test_track"]["id"] == "2"
        assert loser["error"] == "track_taken"
        assert loser["holder"]["run_id"] == winner

    def test_R13_T21_fr4_a_failure_inside_the_hold_records_nothing_and_frees_the_lock(
        self, fake_cfab, capsys, bookkeeping_modules, repo, tmp_path, monkeypatch
    ) -> None:
        config = _testing_input(tmp_path)

        def explode(*_args, **_kwargs):
            raise RuntimeError("worktree creation failed")

        # A scoped patch: monkeypatch.undo() would also drop the temp CFAB_DIR and send the next bootstrap to the real store.
        with monkeypatch.context() as patch:
            patch.setattr(bookkeeping_modules.main, "_ensure_worktree", explode)
            with pytest.raises(RuntimeError):
                bookkeeping_modules.main.main(_argv(repo, tmp_path, "r9", "--test-track", "2", "--test-config-file", str(config)))
        capsys.readouterr()

        started = time.monotonic()
        rc, _ = _bootstrap(bookkeeping_modules, capsys, _argv(
            repo, tmp_path, "r2", "--test-track", "2", "--test-config-file", str(config)))

        assert not (_runs(fake_cfab) / "r9" / "run-state.json").exists()
        assert rc == 0
        assert (_runs(fake_cfab) / "r2" / "run-state.json").is_file()
        assert time.monotonic() - started < 10

    def test_fr4_lock_timeout_refuses_without_side_effects(
        self, fake_cfab, capsys, bookkeeping_modules, repo, tmp_path, monkeypatch
    ) -> None:
        import contextlib

        @contextlib.contextmanager
        def never(*_args, **_kwargs):
            yield False

        monkeypatch.setattr(bookkeeping_modules.testing, "tracks_lock", never)

        rc, payload = _bootstrap(bookkeeping_modules, capsys, _argv(
            repo, tmp_path, "r9", "--test-track", "2", "--test-config-file", str(_testing_input(tmp_path))))

        assert rc == 2
        assert payload["error"] == "tracks_lock_timeout"
        _no_side_effects(fake_cfab, "r9")

    def test_fr4_the_tracks_lock_lives_beside_the_run_dirs(self, fake_cfab, bookkeeping_modules) -> None:
        with bookkeeping_modules.testing.tracks_lock() as acquired:
            assert acquired is True
        assert bookkeeping_modules.paths.get_tracks_lock_path() == _runs(fake_cfab) / ".tracks.lock"
        assert (_runs(fake_cfab) / ".tracks.lock").is_file()


class TestBootstrapStatusAndFlags:
    def test_R13_T12_fr4_test_status_not_run_records_status_and_reason(
        self, fake_cfab, capsys, bookkeeping_modules, repo, tmp_path
    ) -> None:
        rc, _ = _bootstrap(bookkeeping_modules, capsys, _argv(
            repo, tmp_path, "r1", "--test-status", "not_run", "--test-reason", "skipped at launch"))

        data = _state(fake_cfab, "r1")
        assert rc == 0
        assert data["test_status"] == "not_run"
        assert data["test_status_reason"] == "skipped at launch"
        assert "test_track" not in data

    def test_R13_T13_fr4_test_status_na_records_status_and_reason(
        self, fake_cfab, capsys, bookkeeping_modules, repo, tmp_path
    ) -> None:
        rc, _ = _bootstrap(bookkeeping_modules, capsys, _argv(
            repo, tmp_path, "r1", "--test-status", "n/a", "--test-reason", "not configured"))

        data = _state(fake_cfab, "r1")
        assert rc == 0
        assert data["test_status"] == "n/a"
        assert data["test_status_reason"] == "not configured"

    def test_R13_T14_fr4_neither_flag_records_no_test_field(
        self, fake_cfab, capsys, bookkeeping_modules, repo, tmp_path
    ) -> None:
        rc, _ = _bootstrap(bookkeeping_modules, capsys, _argv(repo, tmp_path, "r1"))

        data = _state(fake_cfab, "r1")
        assert rc == 0
        assert not {"test_track", "test_status", "test_status_reason"} & set(data)

    def test_R13_T15_fr4_both_flag_groups_are_an_argparse_error(
        self, fake_cfab, capsys, bookkeeping_modules, repo, tmp_path
    ) -> None:
        with pytest.raises(SystemExit) as exc:
            bookkeeping_modules.main.main(_argv(
                repo, tmp_path, "r9", "--test-track", "2", "--test-config-file", str(_testing_input(tmp_path)),
                "--test-status", "not_run", "--test-reason", "x"))

        assert exc.value.code == 2
        assert "not allowed with argument" in capsys.readouterr().err
        _no_side_effects(fake_cfab, "r9")

    def test_R13_T16_fr4_test_track_without_a_config_file_exits_2(
        self, fake_cfab, capsys, bookkeeping_modules, repo, tmp_path
    ) -> None:
        rc, payload = _bootstrap(bookkeeping_modules, capsys, _argv(repo, tmp_path, "r9", "--test-track", "2"))

        assert rc == 2
        assert payload["error"] == "test_config_file_required"
        _no_side_effects(fake_cfab, "r9")

    def test_R13_T17_fr4_test_status_accepts_only_not_run_and_na(
        self, fake_cfab, capsys, bookkeeping_modules, repo, tmp_path
    ) -> None:
        with pytest.raises(SystemExit) as exc:
            bookkeeping_modules.main.main(_argv(repo, tmp_path, "r9", "--test-status", "pass", "--test-reason", "x"))

        assert exc.value.code == 2
        assert "invalid choice: 'pass'" in capsys.readouterr().err
        _no_side_effects(fake_cfab, "r9")

    @pytest.mark.parametrize("extra", [
        ("--test-reason", "x"),
        ("--allow-taken-track",),
        ("--test-config-file", "testing-input.json"),
        ("--test-status", "n/a", "--allow-taken-track"),
        ("--test-status", "n/a", "--test-config-file", "testing-input.json"),
    ])
    def test_fr4_orphan_test_flags_exit_2_with_no_side_effect(
        self, fake_cfab, capsys, bookkeeping_modules, repo, tmp_path, extra
    ) -> None:
        rc, payload = _bootstrap(bookkeeping_modules, capsys, _argv(repo, tmp_path, "r9", *extra))

        assert rc == 2
        assert payload["error"] == "invalid_test_flags"
        _no_side_effects(fake_cfab, "r9")

    @pytest.mark.parametrize(("extra", "error"), [
        (("--test-track", "2", "--test-config-file", "testing-input.json", "--test-reason", "x"), "invalid_test_flags"),
        (("--test-status", "not_run"), "test_reason_required"),
        (("--test-status", "n/a", "--test-reason", " "), "test_reason_required"),
    ])
    def test_fr4_test_reason_goes_only_and_always_with_test_status(
        self, fake_cfab, capsys, bookkeeping_modules, repo, tmp_path, extra, error
    ) -> None:
        _testing_input(tmp_path)
        argv = [str(tmp_path / value) if value == "testing-input.json" else value for value in extra]

        rc, payload = _bootstrap(bookkeeping_modules, capsys, _argv(repo, tmp_path, "r9", *argv))

        assert rc == 2
        assert payload["error"] == error
        _no_side_effects(fake_cfab, "r9")

    def test_R13_T23_fr4_bookkeeping_never_opens_a_test_config_json(
        self, fake_cfab, capsys, bookkeeping_modules, repo, tmp_path, monkeypatch
    ) -> None:
        opened: list[str] = []
        real_open = builtins.open
        real_io_open = io.open

        def spy(file, *args, **kwargs):
            opened.append(str(file))
            return real_open(file, *args, **kwargs)

        def io_spy(file, *args, **kwargs):
            opened.append(str(file))
            return real_io_open(file, *args, **kwargs)

        with monkeypatch.context() as patch:
            patch.setattr(builtins, "open", spy)
            patch.setattr(io, "open", io_spy)
            rc, _ = _bootstrap(bookkeeping_modules, capsys, _argv(
                repo, tmp_path, "r1", "--test-track", "2", "--test-config-file", str(_testing_input(tmp_path))))

        assert rc == 0
        assert any(path.endswith("testing-input.json") for path in opened)
        assert not [path for path in opened if path.endswith("test-config.json")]
        spec = importlib.util.spec_from_file_location("f1_design_rules", DESIGN_RULES)
        rules = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(rules)
        package = TEMPLATES_FACTORY_DIR / "factory_bookkeeping"
        for name in ("testing.py", "e2e.py", "__main__.py", "paths.py", "state.py"):
            assert rules.test_config_writes((package / name).read_text(encoding="utf-8")) == [], name
