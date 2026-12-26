"""The machine-local config module (local_config.py)."""

from __future__ import annotations

import dataclasses
import fcntl
import json
import os
import threading
import time
from pathlib import Path

import pytest


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    home_dir = tmp_path / "home"
    home_dir.mkdir()
    monkeypatch.setenv("HOME", str(home_dir))
    return home_dir


@pytest.fixture
def xdg(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    xdg_dir = tmp_path / "xdg"
    monkeypatch.setenv("XDG_CONFIG_HOME", str(xdg_dir))
    return xdg_dir


def _write_local(xdg_dir: Path, text: str) -> Path:
    path = xdg_dir / "cfab" / "local.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


class TestConfigPath:
    def test_R2_T1_cfab_dir_fixture_isolates_xdg_config(self, cfab_dir: Path, tmp_path: Path) -> None:
        from cfab_cli import local_config

        assert local_config.config_path() == tmp_path / "xdg" / "cfab" / "local.json"
        assert os.environ["XDG_CONFIG_HOME"] == str(tmp_path / "xdg")

    def test_R2_T2_config_path_honours_xdg_config_home(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from cfab_cli import local_config

        monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))

        assert local_config.config_path() == tmp_path / "cfg" / "cfab" / "local.json"

    def test_R2_T3_config_path_falls_back_to_dot_config(
        self, home: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from cfab_cli import local_config

        monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)

        assert local_config.config_path() == home / ".config" / "cfab" / "local.json"

    def test_R2_T4_empty_xdg_config_home_is_treated_as_unset(
        self, home: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from cfab_cli import local_config

        monkeypatch.setenv("XDG_CONFIG_HOME", "")

        assert local_config.config_path() == home / ".config" / "cfab" / "local.json"

    def test_R2_T5_config_path_computed_at_call_time(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "first"))
        from cfab_cli import local_config

        monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "second"))

        assert local_config.config_path() == tmp_path / "second" / "cfab" / "local.json"

    def test_R2_T6_cfab_dir_never_influences_config_path(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from cfab_cli import local_config

        monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
        monkeypatch.setenv("CFAB_DIR", str(tmp_path / "storeA"))
        first = local_config.config_path()
        monkeypatch.setenv("CFAB_DIR", str(tmp_path / "storeB"))
        second = local_config.config_path()

        expected = tmp_path / "cfg" / "cfab" / "local.json"
        assert first == expected and second == expected
        for store in (tmp_path / "storeA", tmp_path / "storeB"):
            assert not first.is_relative_to(store)
            assert not second.is_relative_to(store)


class TestLoad:
    def test_R2_T7_missing_file_loads_defaults_without_warnings(self, home: Path, xdg: Path) -> None:
        from cfab_cli import local_config

        cfg = local_config.load()

        assert cfg.project_roots == []
        assert cfg.overrides == {}
        assert cfg.warnings == []
        assert local_config.effective_roots(cfg) == [home]

    def test_R2_T8_load_never_creates_file_or_directory(self, xdg: Path) -> None:
        from cfab_cli import local_config

        local_config.load()

        assert not (xdg / "cfab").exists()

    def test_R2_T9_malformed_json_loads_defaults_plus_one_warning(self, xdg: Path) -> None:
        from cfab_cli import local_config

        _write_local(xdg, '{"project_roots": [')
        cfg = local_config.load()

        assert cfg.project_roots == []
        assert cfg.overrides == {}
        assert len(cfg.warnings) == 1 and cfg.warnings[0].strip()

    def test_R2_T10_non_list_project_roots_degrades_only_that_field(self, xdg: Path) -> None:
        from cfab_cli import local_config

        _write_local(xdg, json.dumps(
            {"version": 1, "project_roots": "~/Work", "overrides": {"p1": "/abs/p1"}}
        ))
        cfg = local_config.load()

        assert cfg.project_roots == []
        assert cfg.overrides == {"p1": "/abs/p1"}
        assert len(cfg.warnings) == 1 and "project_roots" in cfg.warnings[0]

    def test_R2_T11_non_string_root_entries_degrade_the_whole_field(self, xdg: Path) -> None:
        from cfab_cli import local_config

        _write_local(xdg, json.dumps(
            {"version": 1, "project_roots": ["~/Work", 42, None], "overrides": {"p1": "/abs/p1"}}
        ))
        cfg = local_config.load()

        assert cfg.project_roots == []
        assert cfg.overrides == {"p1": "/abs/p1"}
        assert len(cfg.warnings) == 1 and "project_roots" in cfg.warnings[0]

    def test_R2_T12_non_object_overrides_degrades_only_that_field(self, xdg: Path) -> None:
        from cfab_cli import local_config

        _write_local(xdg, json.dumps(
            {"version": 1, "project_roots": ["~/Work"], "overrides": ["p1", "/abs/p1"]}
        ))
        cfg = local_config.load()

        assert cfg.overrides == {}
        assert cfg.project_roots == ["~/Work"]
        assert len(cfg.warnings) == 1 and "overrides" in cfg.warnings[0]

    def test_R2_T13_non_string_override_value_degrades_the_whole_field(self, xdg: Path) -> None:
        from cfab_cli import local_config

        _write_local(xdg, json.dumps(
            {"version": 1, "project_roots": ["~/Work"], "overrides": {"p1": 5, "p2": "/abs/p2"}}
        ))
        cfg = local_config.load()

        assert cfg.overrides == {}
        assert cfg.project_roots == ["~/Work"]
        assert len(cfg.warnings) == 1 and "overrides" in cfg.warnings[0]

    def test_R2_T14_non_object_top_level_loads_defaults_plus_warning(self, xdg: Path) -> None:
        from cfab_cli import local_config

        _write_local(xdg, json.dumps(["~/Work"]))
        cfg = local_config.load()

        assert cfg.project_roots == []
        assert cfg.overrides == {}
        assert len(cfg.warnings) == 1

    def test_R2_T15_directory_at_config_path_loads_defaults_plus_warning(self, xdg: Path) -> None:
        from cfab_cli import local_config

        (xdg / "cfab" / "local.json").mkdir(parents=True)
        cfg = local_config.load()

        assert cfg.project_roots == []
        assert cfg.overrides == {}
        assert len(cfg.warnings) == 1

    def test_R2_T16_empty_object_loads_defaults_without_warnings(self, xdg: Path) -> None:
        from cfab_cli import local_config

        _write_local(xdg, "{}")
        cfg = local_config.load()

        assert cfg.project_roots == []
        assert cfg.overrides == {}
        assert cfg.warnings == []

    def test_R2_T17_effective_roots_expand_tilde_but_stored_form_is_kept(
        self, home: Path, xdg: Path
    ) -> None:
        from cfab_cli import local_config

        _write_local(xdg, json.dumps(
            {"version": 1, "project_roots": ["~/Work", "/opt/src"], "overrides": {}}
        ))
        cfg = local_config.load()

        assert local_config.effective_roots(cfg) == [home / "Work", Path("/opt/src")]
        assert cfg.project_roots == ["~/Work", "/opt/src"]

    def test_R2_T18_loaded_config_is_immutable(self, xdg: Path) -> None:
        from cfab_cli import local_config

        _write_local(xdg, json.dumps({"version": 1, "project_roots": ["~/a"], "overrides": {}}))
        cfg = local_config.load()

        with pytest.raises(dataclasses.FrozenInstanceError):
            cfg.project_roots = ["~/b"]  # type: ignore[misc]
        assert cfg.project_roots == ["~/a"]

    def test_bad_utf8_loads_defaults_plus_warning(self, xdg: Path) -> None:
        from cfab_cli import local_config

        path = xdg / "cfab" / "local.json"
        path.parent.mkdir(parents=True)
        path.write_bytes(b"\xff\xfe{")
        cfg = local_config.load()

        assert cfg.project_roots == [] and len(cfg.warnings) == 1


class TestSave:
    def test_R2_T19_save_creates_parent_and_writes_on_disk_shape(self, xdg: Path) -> None:
        from cfab_cli import local_config

        cfg = local_config.LocalConfig(
            project_roots=["~/a"], overrides={"p1": "/abs/p1"}, warnings=["old warning"]
        )
        local_config.save(cfg)

        path = xdg / "cfab" / "local.json"
        assert path.exists()
        assert json.loads(path.read_text()) == {
            "version": 1,
            "project_roots": ["~/a"],
            "overrides": {"p1": "/abs/p1"},
        }

    def test_R2_T20_save_leaves_no_temporary_file(self, xdg: Path) -> None:
        from cfab_cli import local_config

        local_config.save(local_config.LocalConfig(project_roots=["~/a"], overrides={}))

        assert {p.name for p in (xdg / "cfab").iterdir()} == {"local.json", "local.json.lock"}

    def test_R2_T21_save_then_load_round_trips(self, xdg: Path) -> None:
        from cfab_cli import local_config

        local_config.save(local_config.LocalConfig(
            project_roots=["~/b", "/abs/a"], overrides={"p2": "/x/p2", "p1": "/x/p1"}
        ))
        cfg = local_config.load()

        assert cfg.project_roots == ["~/b", "/abs/a"]
        assert cfg.overrides == {"p2": "/x/p2", "p1": "/x/p1"}
        assert list(cfg.overrides) == ["p2", "p1"]
        assert cfg.warnings == []

    def test_R2_T22_failed_rename_keeps_previous_file_and_removes_tmp(
        self, xdg: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from cfab_cli import local_config

        path = _write_local(xdg, json.dumps({"version": 1, "project_roots": ["~/old"], "overrides": {}}))
        before = path.read_bytes()

        def _boom(*_args, **_kwargs):
            raise OSError("simulated rename failure")

        monkeypatch.setattr(local_config.os, "replace", _boom)
        try:
            local_config.save(local_config.LocalConfig(project_roots=["~/new"]))
        except OSError:
            pass
        monkeypatch.undo()

        assert path.read_bytes() == before
        assert {p.name for p in (xdg / "cfab").iterdir()} == {"local.json", "local.json.lock"}

    def test_R2_T23_save_waits_for_the_advisory_lock(self, xdg: Path) -> None:
        from cfab_cli import local_config

        lock_path = xdg / "cfab" / "local.json.lock"
        lock_path.parent.mkdir(parents=True)
        holder = open(lock_path, "w", encoding="utf-8")
        fcntl.flock(holder.fileno(), fcntl.LOCK_EX)
        try:
            worker = threading.Thread(
                target=local_config.save,
                args=(local_config.LocalConfig(project_roots=["~/a"]),),
            )
            worker.start()
            time.sleep(0.3)
            assert not (xdg / "cfab" / "local.json").exists()
        finally:
            fcntl.flock(holder.fileno(), fcntl.LOCK_UN)
            holder.close()

        worker.join(timeout=2)
        assert not worker.is_alive()
        saved = json.loads((xdg / "cfab" / "local.json").read_text())
        assert saved["project_roots"] == ["~/a"]
