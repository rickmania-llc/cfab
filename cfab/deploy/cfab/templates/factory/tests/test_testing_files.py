"""testing_plan renders the track into the instructions, test_files places and removes the listed files, and
review_worktree checks the dev branch out for review reruns."""

from __future__ import annotations

import argparse
import builtins
import io
import json
import logging
import os
import subprocess
import sys
from pathlib import Path

import pytest

from tests.git_helpers import commit_file, git, make_repo

TEMPLATES_FACTORY_DIR = Path(__file__).resolve().parent.parent
RUN_ID = "r1"
SENTINEL = "SENTINEL-7f3a"
TRACK_2 = {"id": "2", "label": "Track 2", "values": {"build": "qa2", "host": "192.0.2.12"}}


def _config(*, deploy: str = "", e2e: str = "check", deploy_enabled: bool = True, e2e_enabled: bool = True,
            tracks: list | None = None, files: list | None = None) -> dict:
    config = {"version": 1}
    for key in ("lint", "type_check", "unit_tests", "smoke_test", "manual"):
        config[key] = {"enabled": False, "instructions": ""}
    config["deploy"] = {"enabled": deploy_enabled, "instructions": deploy}
    config["e2e"] = {"enabled": e2e_enabled, "instructions": e2e}
    config["tracks"] = [TRACK_2] if tracks is None else tracks
    config["files"] = files or []
    return config


def _write_input(tmp_path: Path, config: dict) -> Path:
    path = tmp_path / "testing-input.json"
    path.write_text(json.dumps(config), encoding="utf-8")
    return path


def _run_dir(cfab: Path) -> Path:
    return cfab / "factory" / "runs" / RUN_ID


def _seed_run(cfab: Path, *, worktree: Path | None = None, project_root: Path | None = None,
              track: dict | None = TRACK_2, **fields) -> Path:
    run_dir = _run_dir(cfab)
    run_dir.mkdir(parents=True, exist_ok=True)
    data = {
        "run_id": RUN_ID,
        "status": "running",
        "phase": "testing",
        "project_name": "demo",
        "project_root": str(project_root or cfab / "proj"),
        "worktree_path": str(worktree or cfab / "trees" / "demo-r1"),
        **fields,
    }
    if track is not None:
        data["test_track"] = track
    (run_dir / "run-state.json").write_text(json.dumps(data), encoding="utf-8")
    return run_dir


def _state(cfab: Path) -> dict:
    return json.loads((_run_dir(cfab) / "run-state.json").read_text(encoding="utf-8"))


def _call(mods, capsys, *argv: str) -> dict:
    rc = mods.main.main(list(argv))
    assert rc == 0
    return json.loads(capsys.readouterr().out.strip().splitlines()[-1])


def _plan(mods, capsys, config_path: Path, *extra: str) -> dict:
    return _call(mods, capsys, "testing_plan", "--run-id", RUN_ID, "--test-config-file", str(config_path), *extra)


def _place(mods, capsys, config_path: Path, *extra: str) -> dict:
    return _call(mods, capsys, "test_files", "--run-id", RUN_ID, "--place", "--test-config-file", str(config_path), *extra)


def _remove(mods, capsys, *extra: str) -> dict:
    return _call(mods, capsys, "test_files", "--run-id", RUN_ID, "--remove", *extra)


def _written_plan(output: dict) -> dict:
    return json.loads(Path(output["plan_path"]).read_text(encoding="utf-8"))


@pytest.fixture
def tmp_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "tmproot"
    monkeypatch.setenv("CFAB_FACTORY_TMP_ROOT", str(root))
    return root


@pytest.fixture
def worktree(tmp_path: Path) -> Path:
    return make_repo(tmp_path / "trees" / "demo-r1", files={".gitignore": "secrets.json\nref\nnotes.txt\n"})


@pytest.fixture
def keys(tmp_path: Path) -> Path:
    folder = tmp_path / "keepers"
    folder.mkdir()
    (folder / "secrets.json").write_text(SENTINEL, encoding="utf-8")
    return folder


class TestTestingPlan:
    def test_R14_T1_fr3_renders_track_placeholders_into_deploy_and_e2e(self, tmp_path, fake_cfab, tmp_root) -> None:
        _seed_run(fake_cfab)
        config_path = _write_input(tmp_path, _config(
            deploy="yarn build {build} then ssh {host}", e2e="open https://{host}/login",
        ))
        env = {**os.environ, "PYTHONPATH": str(TEMPLATES_FACTORY_DIR)}

        proc = subprocess.run(
            [sys.executable, "-m", "factory_bookkeeping", "testing_plan",
             "--run-id", RUN_ID, "--test-config-file", str(config_path)],
            cwd=str(tmp_path), env=env, capture_output=True, text=True, timeout=120,
        )

        assert proc.returncode == 0, proc.stderr
        output = json.loads(proc.stdout.strip().splitlines()[-1])
        plan = _written_plan(output)
        assert plan["deploy"]["instructions"] == "yarn build qa2 then ssh 192.0.2.12"
        assert plan["e2e"]["instructions"] == "open https://192.0.2.12/login"
        assert output["plan_path"].endswith("/testing/plan.json")
        assert Path(output["plan_path"]) == tmp_root / f"factory-{RUN_ID}" / "testing" / "plan.json"

    @pytest.mark.parametrize("existing_mode", [None, 0o775])
    def test_the_runs_tmp_folder_is_open_to_its_owner_only(self, tmp_path, fake_cfab, tmp_root, capsys,
                                                           bookkeeping_modules, existing_mode) -> None:
        _seed_run(fake_cfab)
        folder = tmp_root / f"factory-{RUN_ID}"
        if existing_mode is not None:
            folder.mkdir(parents=True)
            folder.chmod(existing_mode)

        output = _plan(bookkeeping_modules, capsys, _write_input(tmp_path, _config()))

        assert output["ok"] is True
        assert folder.stat().st_mode & 0o777 == 0o700

    def test_R14_T2_fr3_shell_style_braces_are_never_placeholders(self, tmp_path, fake_cfab, tmp_root,
                                                                   capsys, bookkeeping_modules) -> None:
        _seed_run(fake_cfab, track={"id": "2", "label": "T2", "values": {"host": "h1"}})
        config = _config(deploy="export H=${host}; echo {host}",
                         tracks=[{"id": "2", "label": "T2", "values": {"host": "h1"}}])

        output = _plan(bookkeeping_modules, capsys, _write_input(tmp_path, config))

        assert _written_plan(output)["deploy"]["instructions"] == "export H=${host}; echo h1"

    def test_R14_T3_fr3_a_name_absent_from_the_track_values_is_left(self, tmp_path, fake_cfab, tmp_root,
                                                                     capsys, bookkeeping_modules) -> None:
        _seed_run(fake_cfab, track={"id": "2", "label": "T2", "values": {"host": "h1"}})
        config = _config(e2e="use {unknown} on {host}", tracks=[{"id": "2", "label": "T2", "values": {"host": "h1"}}])

        output = _plan(bookkeeping_modules, capsys, _write_input(tmp_path, config))

        assert _written_plan(output)["e2e"]["instructions"] == "use {unknown} on h1"

    def test_R14_T4_fr3_unmatched_braces_are_left_as_written(self, tmp_path, fake_cfab, tmp_root,
                                                             capsys, bookkeeping_modules) -> None:
        _seed_run(fake_cfab, track={"id": "2", "label": "T2", "values": {"host": "h1"}})
        config = _config(e2e="a {host b host} c {", tracks=[{"id": "2", "label": "T2", "values": {"host": "h1"}}])

        output = _plan(bookkeeping_modules, capsys, _write_input(tmp_path, config))

        assert _written_plan(output)["e2e"]["instructions"] == "a {host b host} c {"

    def test_R14_T5_fr3_output_reports_deploy_e2e_and_track(self, tmp_path, fake_cfab, tmp_root,
                                                            capsys, bookkeeping_modules) -> None:
        _seed_run(fake_cfab)
        config = _config(deploy="", deploy_enabled=False, e2e="check")

        output = _plan(bookkeeping_modules, capsys, _write_input(tmp_path, config))

        assert output["ok"] is True
        assert output["deploy_enabled"] is False
        assert output["has_e2e_instructions"] is True
        assert output["track"]["id"] == "2"

    def test_R14_T6_fr66_listed_file_sources_resolve_three_ways(self, tmp_path, fake_cfab, tmp_root, monkeypatch,
                                                                capsys, bookkeeping_modules) -> None:
        home = tmp_path / "home"
        proj = tmp_path / "proj"
        absolute = tmp_path / "abs" / "keys" / "a"
        for path in (absolute, home / "keys" / "b", proj / "keys" / "c"):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("x", encoding="utf-8")
        monkeypatch.setenv("HOME", str(home))
        _seed_run(fake_cfab, project_root=proj)
        config = _config(files=[
            {"source": str(absolute), "dest": "a"},
            {"source": "~/keys/b", "dest": "b"},
            {"source": "keys/c", "dest": "c"},
            {"source": "keys/none", "dest": "d"},
        ])

        output = _plan(bookkeeping_modules, capsys, _write_input(tmp_path, config))

        assert output["files"] == [
            {"dest": "a", "source_found": True},
            {"dest": "b", "source_found": True},
            {"dest": "c", "source_found": True},
            {"dest": "d", "source_found": False},
        ]

    def test_R14_T7_fr66_testing_plan_never_opens_a_listed_file(self, tmp_path, fake_cfab, tmp_root, monkeypatch,
                                                                capsys, bookkeeping_modules) -> None:
        home = tmp_path / "home"
        proj = tmp_path / "proj"
        sources = [tmp_path / "abs" / "keys" / "a", home / "keys" / "b", proj / "keys" / "c"]
        for path in sources:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(SENTINEL, encoding="utf-8")
        monkeypatch.setenv("HOME", str(home))
        _seed_run(fake_cfab, project_root=proj)
        config_path = _write_input(tmp_path, _config(files=[
            {"source": str(sources[0]), "dest": "a"},
            {"source": "~/keys/b", "dest": "b"},
            {"source": "keys/c", "dest": "c"},
        ]))
        opened: list[str] = []
        real_open, real_os_open = builtins.open, os.open

        def spy_open(file, *args, **kwargs):
            opened.append(os.fspath(file) if isinstance(file, (str, os.PathLike)) else repr(file))
            return real_open(file, *args, **kwargs)

        def spy_os_open(path, *args, **kwargs):
            opened.append(os.fspath(path))
            return real_os_open(path, *args, **kwargs)

        monkeypatch.setattr(builtins, "open", spy_open)
        monkeypatch.setattr(io, "open", spy_open)
        monkeypatch.setattr(os, "open", spy_os_open)

        output = _plan(bookkeeping_modules, capsys, config_path)

        assert output["ok"] is True
        resolved = {str(path.resolve()) for path in sources} | {str(path) for path in sources}
        assert not [path for path in opened if path in resolved or str(Path(path).resolve()) in resolved]

    def test_R14_T8_fr3_a_recorded_track_missing_from_the_config_is_not_configured(
        self, tmp_path, fake_cfab, tmp_root, capsys, bookkeeping_modules
    ) -> None:
        _seed_run(fake_cfab)
        config = _config(tracks=[{"id": "1", "label": "T1", "values": {"host": "h1"}}])

        output = _plan(bookkeeping_modules, capsys, _write_input(tmp_path, config))

        assert output["ok"] is False
        assert output["error"] == "track_not_configured"
        assert not (tmp_root / f"factory-{RUN_ID}" / "testing" / "plan.json").exists()

    def test_R14_T9_fr3_corrected_track_values_take_effect_and_are_reported(
        self, tmp_path, fake_cfab, tmp_root, capsys, bookkeeping_modules
    ) -> None:
        _seed_run(fake_cfab, track={"id": "2", "label": "T2", "values": {"host": "192.0.2.12"}})
        config = _config(e2e="open https://{host}",
                         tracks=[{"id": "2", "label": "T2", "values": {"host": "192.0.2.14"}}])

        output = _plan(bookkeeping_modules, capsys, _write_input(tmp_path, config))

        assert _written_plan(output)["e2e"]["instructions"] == "open https://192.0.2.14"
        assert output["values_changed"] is True

    def test_R14_T10_fr3_unchanged_track_values_report_no_change(self, tmp_path, fake_cfab, tmp_root,
                                                                 capsys, bookkeeping_modules) -> None:
        _seed_run(fake_cfab)

        output = _plan(bookkeeping_modules, capsys, _write_input(tmp_path, _config()))

        assert output["ok"] is True
        assert output.get("values_changed") is not True

    def test_R14_T11_fr3_track_flag_renders_with_the_named_track(self, tmp_path, fake_cfab, tmp_root,
                                                                 capsys, bookkeeping_modules) -> None:
        _seed_run(fake_cfab, track={"id": "2", "label": "T2", "values": {"host": "h2"}})
        config = _config(e2e="on {host}", tracks=[
            {"id": "1", "label": "T1", "values": {"host": "h1"}},
            {"id": "2", "label": "T2", "values": {"host": "h2"}},
        ])

        output = _plan(bookkeeping_modules, capsys, _write_input(tmp_path, config), "--track", "1")

        assert _written_plan(output)["e2e"]["instructions"] == "on h1"
        assert output["track"]["id"] == "1"

    def test_fr3_a_run_without_a_track_renders_with_no_values(self, tmp_path, fake_cfab, tmp_root,
                                                          capsys, bookkeeping_modules) -> None:
        _seed_run(fake_cfab, track=None)
        config = _config(e2e="open {host}", tracks=[])

        output = _plan(bookkeeping_modules, capsys, _write_input(tmp_path, config))

        assert output["ok"] is True
        assert output["track"] is None
        assert output["values_changed"] is False
        assert _written_plan(output)["e2e"]["instructions"] == "open {host}"

    def test_fr3_an_unreadable_config_or_missing_run_answers_not_ok(self, tmp_path, fake_cfab, tmp_root,
                                                                capsys, bookkeeping_modules) -> None:
        missing_run = _plan(bookkeeping_modules, capsys, _write_input(tmp_path, _config()))
        assert missing_run == {**missing_run, "ok": False, "error": "run_state_missing"}

        _seed_run(fake_cfab)
        broken = tmp_path / "broken.json"
        broken.write_text("{nope", encoding="utf-8")
        unreadable = _plan(bookkeeping_modules, capsys, broken)
        assert unreadable["ok"] is False
        assert unreadable["error"] == "test_config_unreadable"

    def test_fr3_non_text_instructions_render_empty(self, bookkeeping_modules) -> None:
        assert bookkeeping_modules.testing.render_instructions(None, {"host": "h1"}) == ""

    def test_fr3_disabled_e2e_or_blank_instructions_has_no_e2e_instructions(self, tmp_path, fake_cfab, tmp_root,
                                                                        capsys, bookkeeping_modules) -> None:
        _seed_run(fake_cfab)

        disabled = _plan(bookkeeping_modules, capsys, _write_input(tmp_path, _config(e2e="x", e2e_enabled=False)))
        blank = _plan(bookkeeping_modules, capsys, _write_input(tmp_path, _config(e2e="   ")))

        assert disabled["has_e2e_instructions"] is False
        assert blank["has_e2e_instructions"] is False

    def test_fr66_the_plan_names_the_worktree_and_carries_no_source_path(self, tmp_path, fake_cfab, tmp_root, keys,
                                                                     capsys, bookkeeping_modules) -> None:
        _seed_run(fake_cfab)
        config = _config(files=[{"source": str(keys / "secrets.json"), "dest": "secrets.json"}])
        review = tmp_path / "trees" / "demo-r1-review"

        output = _plan(bookkeeping_modules, capsys, _write_input(tmp_path, config), "--worktree", str(review))

        text = Path(output["plan_path"]).read_text(encoding="utf-8")
        assert json.loads(text)["worktree"] == str(review)
        assert str(keys) not in text


class TestPlaceFiles:
    def test_R14_T12_fr66_place_copies_each_source_and_records_destinations(
        self, tmp_path, fake_cfab, worktree, keys, capsys, bookkeeping_modules
    ) -> None:
        _seed_run(fake_cfab, worktree=worktree)
        config = _config(files=[{"source": str(keys / "secrets.json"), "dest": "secrets.json"}])

        output = _place(bookkeeping_modules, capsys, _write_input(tmp_path, config))

        assert (worktree / "secrets.json").read_text(encoding="utf-8") == SENTINEL
        assert {key: output[key] for key in ("ok", "placed", "removed", "problems")} == {
            "ok": True, "placed": ["secrets.json"], "removed": [], "problems": [],
        }
        assert _state(fake_cfab)["testing"]["placed_files"] == ["secrets.json"]

    def test_R14_T13_fr66_a_nested_destination_gets_its_parent_directories(
        self, tmp_path, fake_cfab, worktree, capsys, bookkeeping_modules
    ) -> None:
        source = tmp_path / "k" / "creds.env"
        source.parent.mkdir()
        source.write_bytes(b"A=1\n\x00B=2\n")
        _seed_run(fake_cfab, worktree=worktree)
        config = _config(files=[{"source": str(source), "dest": "ref/review/credentials.env"}])

        output = _place(bookkeeping_modules, capsys, _write_input(tmp_path, config))

        assert output["placed"] == ["ref/review/credentials.env"]
        assert (worktree / "ref" / "review" / "credentials.env").read_bytes() == b"A=1\n\x00B=2\n"

    def test_R14_T14_fr66_a_missing_source_is_named_by_destination(
        self, tmp_path, fake_cfab, worktree, capsys, bookkeeping_modules
    ) -> None:
        _seed_run(fake_cfab, worktree=worktree)
        config = _config(files=[{"source": "/nowhere/secrets.json", "dest": "secrets.json"}])

        rc = bookkeeping_modules.main.main(
            ["test_files", "--run-id", RUN_ID, "--place", "--test-config-file", str(_write_input(tmp_path, config))]
        )
        text = capsys.readouterr().out
        output = json.loads(text.strip().splitlines()[-1])

        assert rc == 0
        assert output["problems"] == [{"dest": "secrets.json", "problem": "missing_source"}]
        assert output["placed"] == []
        assert "/nowhere/" not in text

    def test_R14_T15_fr66_a_destination_git_does_not_ignore_is_removed_again(
        self, tmp_path, fake_cfab, worktree, keys, capsys, bookkeeping_modules
    ) -> None:
        _seed_run(fake_cfab, worktree=worktree)
        config = _config(files=[{"source": str(keys / "secrets.json"), "dest": "config.local"}])

        output = _place(bookkeeping_modules, capsys, _write_input(tmp_path, config))

        assert output["problems"] == [{"dest": "config.local", "problem": "not_ignored"}]
        assert not (worktree / "config.local").exists()
        assert "config.local" not in _state(fake_cfab).get("testing", {}).get("placed_files", [])

    def test_R14_T16_fr66_a_failed_copy_is_copy_failed(self, tmp_path, fake_cfab, worktree, keys, monkeypatch,
                                                       capsys, bookkeeping_modules) -> None:
        _seed_run(fake_cfab, worktree=worktree)
        config = _config(files=[{"source": str(keys / "secrets.json"), "dest": "secrets.json"}])
        real_copy = bookkeeping_modules.testing.shutil.copyfile

        def failing_copy(src, dst, *args, **kwargs):
            if Path(dst).name == "secrets.json":
                raise OSError("disk full")
            return real_copy(src, dst, *args, **kwargs)

        monkeypatch.setattr(bookkeeping_modules.testing.shutil, "copyfile", failing_copy)

        output = _place(bookkeeping_modules, capsys, _write_input(tmp_path, config))

        assert output["problems"] == [{"dest": "secrets.json", "problem": "copy_failed"}]
        assert output["placed"] == []
        assert not (worktree / "secrets.json").exists()

    def test_R14_T17_fr66_a_partial_failure_records_only_the_good_files(
        self, tmp_path, fake_cfab, worktree, keys, capsys, bookkeeping_modules
    ) -> None:
        _seed_run(fake_cfab, worktree=worktree)
        config = _config(files=[
            {"source": str(keys / "secrets.json"), "dest": "secrets.json"},
            {"source": str(keys / "absent.env"), "dest": "creds.env"},
        ])

        output = _place(bookkeeping_modules, capsys, _write_input(tmp_path, config))

        assert output["placed"] == ["secrets.json"]
        assert output["problems"] == [{"dest": "creds.env", "problem": "missing_source"}]
        assert _state(fake_cfab)["testing"]["placed_files"] == ["secrets.json"]

    def test_R14_T24_fr66_worktree_flag_targets_a_review_worktree(self, tmp_path, fake_cfab, worktree, keys,
                                                                  capsys, bookkeeping_modules) -> None:
        review = make_repo(tmp_path / "trees" / "demo-r1-review", files={".gitignore": "secrets.json\n"})
        _seed_run(fake_cfab, worktree=worktree)
        config = _config(files=[{"source": str(keys / "secrets.json"), "dest": "secrets.json"}])

        output = _place(bookkeeping_modules, capsys, _write_input(tmp_path, config), "--worktree", str(review))

        assert output["placed"] == ["secrets.json"]
        assert (review / "secrets.json").exists()
        assert not (worktree / "secrets.json").exists()

    def test_fr66_placing_again_keeps_earlier_destinations_once(self, tmp_path, fake_cfab, worktree, keys,
                                                           capsys, bookkeeping_modules) -> None:
        _seed_run(fake_cfab, worktree=worktree, testing={"placed_files": ["notes.txt"]})
        config_path = _write_input(tmp_path, _config(files=[
            {"source": str(keys / "secrets.json"), "dest": "secrets.json"},
        ]))

        _place(bookkeeping_modules, capsys, config_path)
        _place(bookkeeping_modules, capsys, config_path)

        assert _state(fake_cfab)["testing"]["placed_files"] == ["notes.txt", "secrets.json"]

    @pytest.mark.parametrize("dest", ["/etc/x", "../x", "a/../../x", ".git/config", "~/x", ""])
    def test_fr66_an_unsafe_destination_is_never_written(self, tmp_path, fake_cfab, worktree, keys, dest,
                                                    capsys, bookkeeping_modules) -> None:
        _seed_run(fake_cfab, worktree=worktree)
        config = _config(files=[{"source": str(keys / "secrets.json"), "dest": dest}])

        output = _place(bookkeeping_modules, capsys, _write_input(tmp_path, config))

        assert output["placed"] == []
        assert output["problems"] == [{"dest": dest, "problem": "copy_failed"}]
        assert not (tmp_path / "x").exists()

    def test_fr66_a_nested_destination_not_ignored_leaves_no_new_directories(
        self, tmp_path, fake_cfab, worktree, keys, capsys, bookkeeping_modules
    ) -> None:
        _seed_run(fake_cfab, worktree=worktree)
        config = _config(files=[{"source": str(keys / "secrets.json"), "dest": "conf/local/x.env"}])

        output = _place(bookkeeping_modules, capsys, _write_input(tmp_path, config))

        assert output["problems"] == [{"dest": "conf/local/x.env", "problem": "not_ignored"}]
        assert not (worktree / "conf").exists()

    def test_fr66_a_failing_ignore_check_counts_as_not_ignored(self, tmp_path, fake_cfab, worktree, keys, monkeypatch,
                                                          capsys, bookkeeping_modules) -> None:
        _seed_run(fake_cfab, worktree=worktree)
        config_path = _write_input(tmp_path, _config(files=[
            {"source": str(keys / "secrets.json"), "dest": "secrets.json"},
        ]))

        def no_git(*args, **kwargs):
            raise OSError("git missing")

        monkeypatch.setattr(bookkeeping_modules.testing.subprocess, "run", no_git)

        output = _place(bookkeeping_modules, capsys, config_path)

        assert output["problems"] == [{"dest": "secrets.json", "problem": "not_ignored"}]
        assert not (worktree / "secrets.json").exists()

    def test_fr66_a_tracked_file_at_the_destination_is_left_untouched(
        self, tmp_path, fake_cfab, worktree, keys, capsys, bookkeeping_modules
    ) -> None:
        commit_file(worktree, "config/app.json", "TRACKED")
        _seed_run(fake_cfab, worktree=worktree)
        config = _config(files=[{"source": str(keys / "secrets.json"), "dest": "config/app.json"}])

        output = _place(bookkeeping_modules, capsys, _write_input(tmp_path, config))

        assert output["problems"] == [{"dest": "config/app.json", "problem": "not_ignored", "reason": "destination_exists"}]
        assert (worktree / "config" / "app.json").read_text(encoding="utf-8") == "TRACKED"
        assert git(worktree, "status", "--porcelain").strip() == ""

    def test_fr66_an_ignored_file_already_at_the_destination_is_never_overwritten_or_removed(
        self, tmp_path, fake_cfab, worktree, keys, capsys, bookkeeping_modules
    ) -> None:
        (worktree / "secrets.json").write_text("LOCAL", encoding="utf-8")
        _seed_run(fake_cfab, worktree=worktree)
        config = _config(files=[{"source": str(keys / "secrets.json"), "dest": "secrets.json"}])

        output = _place(bookkeeping_modules, capsys, _write_input(tmp_path, config))
        _remove(bookkeeping_modules, capsys)

        assert output["problems"] == [{"dest": "secrets.json", "problem": "copy_failed", "reason": "destination_exists"}]
        assert output["placed"] == []
        assert (worktree / "secrets.json").read_text(encoding="utf-8") == "LOCAL"

    @pytest.mark.parametrize("dest", ["secrets.json", "ref/credentials.env"])
    def test_fr66_a_symlink_at_or_above_the_destination_is_never_followed(
        self, tmp_path, fake_cfab, worktree, keys, dest, capsys, bookkeeping_modules
    ) -> None:
        outside = tmp_path / "outside"
        outside.mkdir()
        (outside / "secrets.json").write_text("THEIRS", encoding="utf-8")
        (worktree / "secrets.json").symlink_to(outside / "secrets.json")
        (worktree / "ref").symlink_to(outside, target_is_directory=True)
        _seed_run(fake_cfab, worktree=worktree)
        config = _config(files=[{"source": str(keys / "secrets.json"), "dest": dest}])

        output = _place(bookkeeping_modules, capsys, _write_input(tmp_path, config))

        assert output["problems"] == [{"dest": dest, "problem": "copy_failed"}]
        assert sorted(path.name for path in outside.iterdir()) == ["secrets.json"]
        assert (outside / "secrets.json").read_text(encoding="utf-8") == "THEIRS"
        assert SENTINEL not in "".join(path.read_text(encoding="utf-8") for path in outside.iterdir())

    def test_fr66_remove_never_deletes_through_a_symlinked_folder(
        self, tmp_path, fake_cfab, worktree, capsys, bookkeeping_modules
    ) -> None:
        outside = tmp_path / "outside"
        outside.mkdir()
        (outside / "credentials.env").write_text("THEIRS", encoding="utf-8")
        (worktree / "ref").symlink_to(outside, target_is_directory=True)
        _seed_run(fake_cfab, worktree=worktree, testing={"placed_files": ["ref/credentials.env"]})

        output = _remove(bookkeeping_modules, capsys)

        assert output["removed"] == []
        assert (outside / "credentials.env").read_text(encoding="utf-8") == "THEIRS"

    def test_fr66_the_placed_copy_keeps_the_source_mode(
        self, tmp_path, fake_cfab, worktree, keys, capsys, bookkeeping_modules
    ) -> None:
        (keys / "secrets.json").chmod(0o600)
        _seed_run(fake_cfab, worktree=worktree)
        config = _config(files=[{"source": str(keys / "secrets.json"), "dest": "secrets.json"}])

        _place(bookkeeping_modules, capsys, _write_input(tmp_path, config))

        assert (worktree / "secrets.json").stat().st_mode & 0o777 == 0o600

    def test_fr66_placing_again_over_a_read_only_source_copy_still_works(
        self, tmp_path, fake_cfab, worktree, keys, capsys, bookkeeping_modules
    ) -> None:
        (keys / "secrets.json").chmod(0o400)
        _seed_run(fake_cfab, worktree=worktree)
        config_path = _write_input(tmp_path, _config(files=[
            {"source": str(keys / "secrets.json"), "dest": "secrets.json"},
        ]))

        _place(bookkeeping_modules, capsys, config_path)
        again = _place(bookkeeping_modules, capsys, config_path)

        assert again["placed"] == ["secrets.json"]
        assert (worktree / "secrets.json").stat().st_mode & 0o777 == 0o600

    def test_fr66_a_copy_cut_short_is_still_recorded_and_removed(
        self, tmp_path, fake_cfab, worktree, keys, monkeypatch, capsys, bookkeeping_modules
    ) -> None:
        _seed_run(fake_cfab, worktree=worktree)
        config_path = _write_input(tmp_path, _config(files=[
            {"source": str(keys / "secrets.json"), "dest": "secrets.json"},
        ]))
        real_copy = bookkeeping_modules.testing.shutil.copyfile

        class Killed(BaseException):
            pass

        def killed_copy(src, dst, *args, **kwargs):
            real_copy(src, dst, *args, **kwargs)
            raise Killed()

        monkeypatch.setattr(bookkeeping_modules.testing.shutil, "copyfile", killed_copy)
        with pytest.raises(Killed):
            bookkeeping_modules.testing.place_files(RUN_ID, config_path)
        monkeypatch.setattr(bookkeeping_modules.testing.shutil, "copyfile", real_copy)

        again = _place(bookkeeping_modules, capsys, config_path)
        _remove(bookkeeping_modules, capsys)

        assert again["placed"] == ["secrets.json"]
        assert not (worktree / "secrets.json").exists()

    def test_fr66_a_placed_copy_is_owner_only_while_written_and_never_setuid_or_group_writable(
        self, tmp_path, fake_cfab, worktree, keys, monkeypatch, capsys, bookkeeping_modules
    ) -> None:
        (keys / "secrets.json").chmod(0o4776)
        _seed_run(fake_cfab, worktree=worktree)
        seen: list[int] = []
        real_copy = bookkeeping_modules.testing.shutil.copyfile

        def watching_copy(src, dst, *args, **kwargs):
            seen.append(Path(dst).stat().st_mode & 0o7777)
            return real_copy(src, dst, *args, **kwargs)

        monkeypatch.setattr(bookkeeping_modules.testing.shutil, "copyfile", watching_copy)
        config = _config(files=[{"source": str(keys / "secrets.json"), "dest": "secrets.json"}])

        _place(bookkeeping_modules, capsys, _write_input(tmp_path, config))

        assert seen == [0o600]
        assert (worktree / "secrets.json").stat().st_mode & 0o7777 == 0o754

    def test_fr66_malformed_file_entries_are_skipped(self, tmp_path, fake_cfab, worktree, keys,
                                                capsys, bookkeeping_modules) -> None:
        _seed_run(fake_cfab, worktree=worktree)
        config = _config(files=[{"source": str(keys / "secrets.json"), "dest": "secrets.json"}])
        config["files"] = ["junk", {"dest": "x"}] + config["files"]

        output = _place(bookkeeping_modules, capsys, _write_input(tmp_path, config))

        assert output["placed"] == ["secrets.json"]
        assert output["problems"] == [{"dest": "x", "problem": "missing_source"}]

    def test_fr66_place_without_a_config_or_worktree_answers_not_ok(self, tmp_path, fake_cfab, keys,
                                                               capsys, bookkeeping_modules) -> None:
        no_run = _place(bookkeeping_modules, capsys, _write_input(tmp_path, _config()))
        assert no_run["ok"] is False
        assert no_run["error"] == "run_state_missing"

        _seed_run(fake_cfab, worktree=tmp_path / "gone")
        no_config = _call(bookkeeping_modules, capsys, "test_files", "--run-id", RUN_ID, "--place")
        assert no_config["ok"] is False
        assert no_config["error"] == "test_config_file_required"

        broken = tmp_path / "broken.json"
        broken.write_text("[]", encoding="utf-8")
        unreadable = _place(bookkeeping_modules, capsys, broken)
        assert unreadable["error"] == "test_config_unreadable"

        missing_worktree = _place(bookkeeping_modules, capsys, _write_input(tmp_path, _config()))
        assert missing_worktree["ok"] is False
        assert missing_worktree["error"] == "worktree_missing"


class TestRemoveFiles:
    def test_R14_T18_fr66_remove_deletes_exactly_the_placed_files(self, tmp_path, fake_cfab, worktree, keys,
                                                                  capsys, bookkeeping_modules) -> None:
        creds = tmp_path / "k" / "creds.env"
        creds.parent.mkdir()
        creds.write_text("A=1", encoding="utf-8")
        _seed_run(fake_cfab, worktree=worktree)
        _place(bookkeeping_modules, capsys, _write_input(tmp_path, _config(files=[
            {"source": str(keys / "secrets.json"), "dest": "secrets.json"},
            {"source": str(creds), "dest": "ref/review/credentials.env"},
        ])))
        (worktree / "notes.txt").write_text("keep", encoding="utf-8")

        output = _remove(bookkeeping_modules, capsys)

        assert sorted(output["removed"]) == ["ref/review/credentials.env", "secrets.json"]
        assert not (worktree / "secrets.json").exists()
        assert not (worktree / "ref" / "review" / "credentials.env").exists()
        assert (worktree / "notes.txt").exists()
        assert _state(fake_cfab)["testing"]["placed_files"] == []

    def test_R14_T19_fr66_remove_tolerates_an_already_missing_file(self, tmp_path, fake_cfab, worktree,
                                                                   capsys, bookkeeping_modules) -> None:
        _seed_run(fake_cfab, worktree=worktree, testing={"placed_files": ["secrets.json"]})

        output = _remove(bookkeeping_modules, capsys)

        assert output["ok"] is True
        assert output["problems"] == []
        assert _state(fake_cfab)["testing"]["placed_files"] == []

    def test_fr66_a_file_that_cannot_be_deleted_is_not_reported_removed(self, tmp_path, fake_cfab, worktree, monkeypatch,
                                                                    capsys, bookkeeping_modules) -> None:
        (worktree / "secrets.json").write_text("x", encoding="utf-8")
        _seed_run(fake_cfab, worktree=worktree, testing={"placed_files": ["secrets.json"]})

        def stuck(self, *args, **kwargs):
            raise OSError("busy")

        monkeypatch.setattr(Path, "unlink", stuck)

        output = _remove(bookkeeping_modules, capsys)

        assert output["ok"] is True
        assert output["removed"] == []

    def test_fr66_remove_targets_the_named_worktree_and_answers_missing_run(self, tmp_path, fake_cfab, worktree,
                                                                       capsys, bookkeeping_modules) -> None:
        assert _remove(bookkeeping_modules, capsys)["error"] == "run_state_missing"

        review = make_repo(tmp_path / "trees" / "demo-r1-review", files={".gitignore": "secrets.json\n"})
        (review / "secrets.json").write_text("x", encoding="utf-8")
        (worktree / "secrets.json").write_text("x", encoding="utf-8")
        _seed_run(fake_cfab, worktree=worktree, testing={"placed_files": ["secrets.json", "../escape"]})

        output = _remove(bookkeeping_modules, capsys, "--worktree", str(review))

        assert output["removed"] == ["secrets.json"]
        assert not (review / "secrets.json").exists()
        assert (worktree / "secrets.json").exists()


class TestTerminalRemoval:
    def _placed(self, tmp_path, fake_cfab, worktree, keys, capsys, mods) -> None:
        _seed_run(fake_cfab, worktree=worktree, project_root=worktree)
        _place(mods, capsys, _write_input(tmp_path, _config(files=[
            {"source": str(keys / "secrets.json"), "dest": "secrets.json"},
        ])))
        assert (worktree / "secrets.json").exists()

    def test_R14_T22_fr66_cancel_with_a_kept_worktree_removes_placed_files(
        self, tmp_path, fake_cfab, worktree, keys, capsys, bookkeeping_modules
    ) -> None:
        self._placed(tmp_path, fake_cfab, worktree, keys, capsys, bookkeeping_modules)

        output = _call(bookkeeping_modules, capsys, "cancel", "--run-id", RUN_ID, "--keep-worktree")

        assert output["ok"] is True
        assert not (worktree / "secrets.json").exists()
        assert worktree.is_dir()
        assert _state(fake_cfab)["testing"]["placed_files"] == []

    def test_R14_T23_fr66_fail_with_a_kept_worktree_removes_placed_files(
        self, tmp_path, fake_cfab, worktree, keys, capsys, bookkeeping_modules
    ) -> None:
        self._placed(tmp_path, fake_cfab, worktree, keys, capsys, bookkeeping_modules)

        _call(bookkeeping_modules, capsys, "fail", "--run-id", RUN_ID, "--keep-worktree")

        assert not (worktree / "secrets.json").exists()
        assert _state(fake_cfab)["status"] == "failed"

    def test_fr66_cfab_run_cancels_fixed_namespace_still_works(self, tmp_path, fake_cfab, worktree, keys,
                                                            capsys, bookkeeping_modules) -> None:
        import argparse

        self._placed(tmp_path, fake_cfab, worktree, keys, capsys, bookkeeping_modules)
        namespace = argparse.Namespace(
            run_id=RUN_ID, worktree_path=None, plan_path=None, project_name=None, project_root=None,
            base_branch=None, dev_branch=None, started_at=None, phase=None, model=None, pid=None,
            keep_worktree=True,
        )

        assert bookkeeping_modules.main.cmd_cancel(namespace) == 0

        assert not (worktree / "secrets.json").exists()


class TestSecrets:
    def test_R14_T20_ac48_a_placed_value_appears_in_no_written_artifact(
        self, tmp_path, fake_cfab, tmp_root, worktree, keys, caplog, capsys, bookkeeping_modules
    ) -> None:
        caplog.set_level(logging.DEBUG)
        _seed_run(fake_cfab, worktree=worktree)
        config_path = _write_input(tmp_path, _config(files=[
            {"source": str(keys / "secrets.json"), "dest": "secrets.json"},
            {"source": str(keys / "missing.env"), "dest": "ref/creds.env"},
        ]))

        outputs = []
        for argv in (
            ["testing_plan", "--run-id", RUN_ID, "--test-config-file", str(config_path)],
            ["test_files", "--run-id", RUN_ID, "--place", "--test-config-file", str(config_path)],
            ["test_files", "--run-id", RUN_ID, "--remove"],
        ):
            assert bookkeeping_modules.main.main(argv) == 0
            outputs.append(capsys.readouterr().out)

        written = [p for root in (_run_dir(fake_cfab), tmp_root / f"factory-{RUN_ID}") for p in root.rglob("*")
                   if p.is_file()]
        assert written
        for path in written:
            assert SENTINEL not in path.read_text(encoding="utf-8", errors="replace"), path
        assert all(SENTINEL not in out for out in outputs)
        assert all(SENTINEL not in record.getMessage() for record in caplog.records)

    def test_R14_T21_ac48_source_paths_never_appear_in_run_state_or_output(
        self, tmp_path, fake_cfab, worktree, monkeypatch, capsys, bookkeeping_modules
    ) -> None:
        home = tmp_path / "home" / "u"
        keepers = home / "keepers"
        keepers.mkdir(parents=True)
        (keepers / "secrets.json").write_text(SENTINEL, encoding="utf-8")
        monkeypatch.setenv("HOME", str(home))
        _seed_run(fake_cfab, worktree=worktree)
        config_path = _write_input(tmp_path, _config(files=[{"source": "~/keepers/secrets.json", "dest": "secrets.json"}]))

        assert bookkeeping_modules.main.main(
            ["test_files", "--run-id", RUN_ID, "--place", "--test-config-file", str(config_path)]
        ) == 0
        first = capsys.readouterr().out
        (keepers / "secrets.json").unlink()
        assert bookkeeping_modules.main.main(
            ["test_files", "--run-id", RUN_ID, "--place", "--test-config-file", str(config_path)]
        ) == 0
        second = capsys.readouterr().out

        run_state_text = (_run_dir(fake_cfab) / "run-state.json").read_text(encoding="utf-8")
        for text in (run_state_text, first, second):
            assert str(keepers) not in text
            assert "home/u/keepers" not in text
        assert json.loads(second.strip())["problems"] == [{"dest": "secrets.json", "problem": "missing_source"}]


DEV = "dev-r1"


@pytest.fixture
def dev_repo(fake_cfab: Path) -> tuple[Path, Path, str]:
    root = make_repo(fake_cfab / "proj", files={"src/app.py": "value = 1\n"})
    run_tree = fake_cfab / "trees" / "demo-r1"
    git(root, "worktree", "add", "-q", "-b", DEV, str(run_tree), "main")
    head = commit_file(run_tree, "src/app.py", "value = 2\n", "feat: change the value")
    _seed_run(fake_cfab, worktree=run_tree, project_root=root, dev_branch=DEV, base_branch="main")
    return root, run_tree, head


def _review(mods, capsys, *extra: str, run_id: str = RUN_ID) -> dict:
    return _call(mods, capsys, "review_worktree", "--run-id", run_id, *extra)


class TestReviewWorktree:
    def test_R21_T1_fr45_review_worktree_is_detached_at_the_dev_branch_tip(
        self, fake_cfab, dev_repo, capsys, bookkeeping_modules
    ) -> None:
        _root, _run_tree, head = dev_repo

        output = _review(bookkeeping_modules, capsys)

        review = fake_cfab / "trees" / "demo-r1-review"
        assert (output["ok"], output["path"], output["head"]) == (True, str(review), head)
        assert git(review, "rev-parse", "HEAD") == head
        assert git(review, "rev-parse", "--abbrev-ref", "HEAD") == "HEAD"

    def test_R21_T2_fr45_review_worktree_works_on_a_terminal_run_without_its_worktree(
        self, fake_cfab, dev_repo, capsys, bookkeeping_modules
    ) -> None:
        root, run_tree, head = dev_repo
        git(root, "worktree", "remove", "--force", str(run_tree))
        _seed_run(fake_cfab, worktree=run_tree, project_root=root, dev_branch=DEV, status="completed",
                  phase="complete")

        output = _review(bookkeeping_modules, capsys)

        assert output["ok"] is True
        assert git(Path(output["path"]), "rev-parse", "HEAD") == head

    def test_R21_T3_fr45_the_run_worktree_and_the_dev_branch_are_unaffected(
        self, fake_cfab, dev_repo, capsys, bookkeeping_modules
    ) -> None:
        root, run_tree, head = dev_repo

        _review(bookkeeping_modules, capsys)
        _review(bookkeeping_modules, capsys, "--remove")

        assert (run_tree / "src" / "app.py").read_text(encoding="utf-8") == "value = 2\n"
        assert git(run_tree, "status", "--porcelain") == ""
        assert git(root, "rev-parse", f"refs/heads/{DEV}") == head

    def test_R21_T4_fr45_remove_removes_the_review_worktree(
        self, fake_cfab, dev_repo, capsys, bookkeeping_modules
    ) -> None:
        root, _run_tree, _head = dev_repo
        path = _review(bookkeeping_modules, capsys)["path"]

        output = _review(bookkeeping_modules, capsys, "--remove")

        assert output["ok"] is True
        assert not Path(path).exists()
        assert path not in git(root, "worktree", "list", "--porcelain")

    def test_R21_T5_fr45_remove_never_prunes_other_worktrees(
        self, fake_cfab, tmp_path, dev_repo, capsys, bookkeeping_modules
    ) -> None:
        root, _run_tree, _head = dev_repo
        stale = tmp_path / "elsewhere" / "stale-tree"
        git(root, "worktree", "add", "-q", "-b", "stale", str(stale), "main")
        subprocess.run(["rm", "-rf", str(stale)], check=True)
        _review(bookkeeping_modules, capsys)

        _review(bookkeeping_modules, capsys, "--remove")

        assert f"worktree {stale}" in git(root, "worktree", "list", "--porcelain")

    def test_R21_T6_fr45_an_unknown_run_creates_nothing(self, fake_cfab, capsys, bookkeeping_modules) -> None:
        output = _review(bookkeeping_modules, capsys, run_id="ghost")

        assert output["ok"] is False
        assert list(fake_cfab.glob("trees/*-review")) == []

    def test_fr45_an_existing_review_worktree_moves_to_the_new_tip(
        self, fake_cfab, dev_repo, capsys, bookkeeping_modules
    ) -> None:
        _root, run_tree, _head = dev_repo
        _review(bookkeeping_modules, capsys)
        newer = commit_file(run_tree, "src/fix.py", "fixed = True\n", "fix(review): guard the value")

        output = _review(bookkeeping_modules, capsys)

        assert output["head"] == newer
        assert git(Path(output["path"]), "rev-parse", "HEAD") == newer

    def test_fr45_a_missing_dev_branch_answers_not_ok_and_creates_nothing(
        self, fake_cfab, dev_repo, capsys, bookkeeping_modules
    ) -> None:
        root, run_tree, _head = dev_repo
        _seed_run(fake_cfab, worktree=run_tree, project_root=root, dev_branch="dev-gone")

        output = _review(bookkeeping_modules, capsys)

        assert output["ok"] is False
        assert "dev-gone" in output["error"]
        assert list(fake_cfab.glob("trees/*-review")) == []

    def test_fr45_remove_without_a_review_worktree_is_ok(self, fake_cfab, dev_repo, capsys, bookkeeping_modules) -> None:
        output = _review(bookkeeping_modules, capsys, "--remove")

        assert (output["ok"], output["removed"]) == (True, False)

    def test_fr45_a_failed_removal_answers_not_ok(self, fake_cfab, dev_repo, capsys, bookkeeping_modules,
                                             monkeypatch) -> None:
        _review(bookkeeping_modules, capsys)
        monkeypatch.setattr(bookkeeping_modules.main, "_remove_worktree", lambda *a, **k: (False, "still there"))

        output = _review(bookkeeping_modules, capsys, "--remove")

        assert (output["ok"], output["removed"], output["error"]) == (False, False, "still there")


class TestNoCleanupEntryPoint:
    def test_R21_T7_ac21_cleanup_is_no_longer_a_bookkeeping_subcommand(
        self, fake_cfab, capsys, bookkeeping_modules
    ) -> None:
        run_dir = _seed_run(fake_cfab)

        with pytest.raises(SystemExit) as exited:
            bookkeeping_modules.main.main(["cleanup", "--run-id", RUN_ID])

        assert exited.value.code == 2
        assert "invalid choice: 'cleanup'" in capsys.readouterr().err
        assert run_dir.is_dir()

    def test_R21_T8_ac21_cmd_cleanup_stays_importable_and_works_in_process(
        self, fake_cfab, capsys, bookkeeping_modules
    ) -> None:
        run_dir = fake_cfab / "factory" / "runs" / "r3"
        run_dir.mkdir(parents=True)
        (run_dir / "marker").touch()

        rc = bookkeeping_modules.main.cmd_cleanup(argparse.Namespace(run_id="r3", keep_worktree=False))

        assert rc == 0
        assert json.loads(capsys.readouterr().out.strip())["removed"] is True
        assert not run_dir.exists()

    def test_fr34_fr66_cleanup_removes_the_review_worktree_and_the_runs_tmp_folder(
        self, tmp_path, fake_cfab, dev_repo, keys, tmp_root, capsys, bookkeeping_modules
    ) -> None:
        root, run_tree, _head = dev_repo
        review = Path(_review(bookkeeping_modules, capsys)["path"])
        (review / ".gitignore").write_text("secrets.json\n", encoding="utf-8")
        config = _config(files=[{"source": str(keys / "secrets.json"), "dest": "secrets.json"}])
        _place(bookkeeping_modules, capsys, _write_input(tmp_path, config), "--worktree", str(review))
        tmp_dir = bookkeeping_modules.paths.get_factory_tmp_dir(RUN_ID)
        (tmp_dir / "testing").mkdir(parents=True)
        (tmp_dir / "testing-input.json").write_text(SENTINEL, encoding="utf-8")

        rc = bookkeeping_modules.main.cmd_cleanup(argparse.Namespace(run_id=RUN_ID, keep_worktree=False))
        output = json.loads(capsys.readouterr().out.strip())

        assert rc == 0
        assert (output["review_worktree_removed"], output["tmp_removed"], output["removed"]) == (True, True, True)
        assert not review.exists() and not tmp_dir.exists() and not run_tree.exists()
        assert str(review) not in git(root, "worktree", "list")

    def test_fr66_cleanup_keeping_the_worktree_still_removes_its_placed_files(
        self, tmp_path, fake_cfab, worktree, keys, capsys, bookkeeping_modules
    ) -> None:
        _seed_run(fake_cfab, worktree=worktree)
        config = _config(files=[{"source": str(keys / "secrets.json"), "dest": "secrets.json"}])
        _place(bookkeeping_modules, capsys, _write_input(tmp_path, config))

        bookkeeping_modules.main.cmd_cleanup(argparse.Namespace(run_id=RUN_ID, keep_worktree=True))

        assert worktree.is_dir()
        assert not (worktree / "secrets.json").exists()


    def test_fr34_cleanup_refuses_a_run_id_that_is_not_one_path_segment(self, tmp_path, fake_cfab, capsys,
                                                                         bookkeeping_modules) -> None:
        victim = tmp_path / "victim"
        victim.mkdir()
        tmp_dir = bookkeeping_modules.paths.get_factory_tmp_dir("abc")
        tmp_dir.mkdir(parents=True)
        assert (tmp_dir / ".." / ".." / "victim").resolve() == victim.resolve()

        rc = bookkeeping_modules.main.cmd_cleanup(argparse.Namespace(run_id="abc/../../victim", keep_worktree=False))
        output = json.loads(capsys.readouterr().out.strip())

        assert rc == 0
        assert (output["ok"], output["error"]) == (False, "invalid_run_id")
        assert victim.is_dir() and tmp_dir.is_dir()

    def test_fr66_cleanup_removes_placed_files_from_a_worktree_it_could_not_remove(
        self, tmp_path, fake_cfab, worktree, keys, monkeypatch, capsys, bookkeeping_modules
    ) -> None:
        _seed_run(fake_cfab, worktree=worktree)
        config = _config(files=[{"source": str(keys / "secrets.json"), "dest": "secrets.json"}])
        _place(bookkeeping_modules, capsys, _write_input(tmp_path, config))
        monkeypatch.setattr(bookkeeping_modules.main, "_remove_worktree", lambda *a, **k: (False, "still there"))

        bookkeeping_modules.main.cmd_cleanup(argparse.Namespace(run_id=RUN_ID, keep_worktree=False))

        assert worktree.is_dir()
        assert not (worktree / "secrets.json").exists()
