"""The `cfab config` verb group."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.paths_support import (
    envelope,
    invoke,
    local_config_file,
    tree_bytes,
    write_local_config,
    write_projects,
)


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    home_dir = tmp_path / "home"
    home_dir.mkdir()
    monkeypatch.setenv("HOME", str(home_dir))
    return home_dir


@pytest.fixture
def store(cfab_dir: Path, tmp_path: Path, home: Path) -> Path:
    write_projects(cfab_dir, [{"id": "p1", "path": "p1"}, {"id": "p2", "path": "p2"}])
    for name in ("a", "b", "c"):
        (tmp_path / name).mkdir()
    return cfab_dir


def _cfg_file(tmp_path: Path) -> Path:
    return local_config_file(tmp_path)


def _saved(tmp_path: Path) -> dict:
    return json.loads(_cfg_file(tmp_path).read_text())


def _run(store: Path, *args: str, auto_migrate: bool | None = None):
    result = invoke(store, ["config", *args], auto_migrate=auto_migrate)
    return result, envelope(result)


def _assert_validation_error(result, payload) -> None:
    assert result.exit_code == 1
    assert payload["ok"] is False
    assert payload["error"]["code"] == "VALIDATION_ERROR"


class TestShow:
    def test_R5_T1_show_reports_defaults_without_local_json(self, store: Path, tmp_path: Path, home: Path) -> None:
        result, payload = _run(store, "show")
        assert result.exit_code == 0 and payload["ok"] is True
        assert payload["data"] == {
            "config_path": str(_cfg_file(tmp_path)),
            "exists": False,
            "project_roots": [],
            "effective_roots": [str(home)],
            "overrides": {},
            "warnings": [],
            "index_excludes": {
                "source": "starter",
                "patterns": [
                    "node_modules", ".git", "__pycache__", ".venv", "venv", ".pytest_cache", ".nyc_output",
                    "coverage", ".next", ".nuxt", ".svelte-kit", ".cache", ".idea", ".vscode", "dist",
                    "build", "target", "vendor", "tmp", "temp", "logs", ".env",
                ],
            },
        }

    def test_R5_T2_show_reports_roots_effective_roots_and_overrides(
        self, store: Path, tmp_path: Path, home: Path
    ) -> None:
        write_local_config(tmp_path, ["~/a"], {"p1": str(tmp_path / "x" / "p1")})
        data = _run(store, "show")[1]["data"]
        assert data["exists"] is True
        assert data["project_roots"] == ["~/a"]
        assert data["effective_roots"] == [str(home / "a")]
        assert data["overrides"] == {"p1": str(tmp_path / "x" / "p1")}

    def test_R5_T3_show_surfaces_load_warnings(self, store: Path, tmp_path: Path) -> None:
        _cfg_file(tmp_path).parent.mkdir(parents=True)
        _cfg_file(tmp_path).write_text("{bad")
        result, payload = _run(store, "show")
        assert result.exit_code == 0 and payload["ok"] is True
        assert payload["data"]["project_roots"] == []
        assert len(payload["data"]["warnings"]) == 1

    def test_R5_T4_show_writes_nothing(self, store: Path, tmp_path: Path) -> None:
        before = tree_bytes(store)
        assert _run(store, "show", auto_migrate=False)[1]["ok"] is True
        xdg = tmp_path / "xdg"
        assert not xdg.exists() or not [p for p in xdg.rglob("*") if p.is_file()]
        assert tree_bytes(store) == before

    def test_R5_T5_config_path_independent_of_addressed_store(
        self, store: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        paths = []
        for name in ("storeA", "storeB"):
            other = tmp_path / name
            other.mkdir()
            monkeypatch.setenv("CFAB_DIR", str(other))
            paths.append(_run(other, "show")[1]["data"]["config_path"])
        assert paths == [str(_cfg_file(tmp_path))] * 2


class TestProjectRoots:
    def test_R5_T6_set_replaces_the_list_in_order(self, store: Path, tmp_path: Path) -> None:
        write_local_config(tmp_path, [str(tmp_path / "c")])
        payload = _run(store, "project-roots", "set", str(tmp_path / "b"), str(tmp_path / "a"))[1]
        expected = [str(tmp_path / "b"), str(tmp_path / "a")]
        assert _saved(tmp_path)["project_roots"] == expected
        assert payload["post_cascade"]["project_roots"] == expected

    def test_R5_T7_mutation_reports_path_roots_overrides_and_files_touched(
        self, store: Path, tmp_path: Path
    ) -> None:
        payload = _run(store, "project-roots", "set", str(tmp_path / "a"))[1]
        cascade = payload["post_cascade"]
        assert payload["ok"] is True
        assert cascade["config_path"] == str(_cfg_file(tmp_path))
        assert cascade["files_touched"] == [str(_cfg_file(tmp_path))]
        assert cascade["project_roots"] == [str(tmp_path / "a")]
        assert cascade["overrides"] == {}

    def test_R5_T8_set_with_missing_dir_fails_and_writes_nothing(self, store: Path, tmp_path: Path) -> None:
        cfg = write_local_config(tmp_path, [str(tmp_path / "c")])
        before = cfg.read_bytes()
        _assert_validation_error(*_run(store, "project-roots", "set", str(tmp_path / "a"), str(tmp_path / "missing")))
        assert cfg.read_bytes() == before

    def test_R5_T9_set_with_regular_file_fails(self, store: Path, tmp_path: Path) -> None:
        (tmp_path / "afile").write_text("x")
        _assert_validation_error(*_run(store, "project-roots", "set", str(tmp_path / "afile")))
        assert not _cfg_file(tmp_path).exists()

    def test_R5_T10_set_keeps_tilde_root_as_written(self, store: Path, tmp_path: Path, home: Path) -> None:
        (home / "src").mkdir()
        _run(store, "project-roots", "set", "~/src")
        assert _saved(tmp_path)["project_roots"] == ["~/src"]
        assert _run(store, "show")[1]["data"]["effective_roots"] == [str(home / "src")]

    def test_R5_T11_set_with_no_dirs_clears_the_list(self, store: Path, tmp_path: Path, home: Path) -> None:
        write_local_config(tmp_path, [str(tmp_path / "a")])
        result, _ = _run(store, "project-roots", "set")
        assert result.exit_code == 0
        assert _saved(tmp_path)["project_roots"] == []
        assert _run(store, "show")[1]["data"]["effective_roots"] == [str(home)]

    def test_R5_T12_add_appends_by_default(self, store: Path, tmp_path: Path) -> None:
        write_local_config(tmp_path, [str(tmp_path / "a")])
        _run(store, "project-roots", "add", str(tmp_path / "b"))
        assert _saved(tmp_path)["project_roots"] == [str(tmp_path / "a"), str(tmp_path / "b")]

    def test_R5_T13_add_at_position_zero_inserts_first(self, store: Path, tmp_path: Path) -> None:
        write_local_config(tmp_path, [str(tmp_path / "a"), str(tmp_path / "b")])
        _run(store, "project-roots", "add", str(tmp_path / "c"), "--position", "0")
        assert _saved(tmp_path)["project_roots"] == [
            str(tmp_path / "c"), str(tmp_path / "a"), str(tmp_path / "b"),
        ]

    def test_R5_T14_add_at_list_length_appends(self, store: Path, tmp_path: Path) -> None:
        write_local_config(tmp_path, [str(tmp_path / "a"), str(tmp_path / "b")])
        _run(store, "project-roots", "add", str(tmp_path / "c"), "--position", "2")
        assert _saved(tmp_path)["project_roots"] == [
            str(tmp_path / "a"), str(tmp_path / "b"), str(tmp_path / "c"),
        ]

    def test_R5_T15_add_missing_dir_fails_and_writes_nothing(self, store: Path, tmp_path: Path) -> None:
        cfg = write_local_config(tmp_path, [str(tmp_path / "a")])
        before = cfg.read_bytes()
        _assert_validation_error(*_run(store, "project-roots", "add", str(tmp_path / "missing")))
        assert cfg.read_bytes() == before

    def test_R5_T16_add_creates_local_json(self, store: Path, tmp_path: Path) -> None:
        _run(store, "project-roots", "add", str(tmp_path / "a"))
        assert _saved(tmp_path) == {"version": 1, "project_roots": [str(tmp_path / "a")], "overrides": {}}

    def test_R5_T17_remove_drops_exactly_one_entry(self, store: Path, tmp_path: Path) -> None:
        write_local_config(tmp_path, [str(tmp_path / n) for n in ("a", "b", "c")])
        _run(store, "project-roots", "remove", str(tmp_path / "b"))
        assert _saved(tmp_path)["project_roots"] == [str(tmp_path / "a"), str(tmp_path / "c")]

    def test_R5_T18_remove_absent_root_fails_and_writes_nothing(self, store: Path, tmp_path: Path) -> None:
        cfg = write_local_config(tmp_path, [str(tmp_path / "a")])
        before = cfg.read_bytes()
        _assert_validation_error(*_run(store, "project-roots", "remove", str(tmp_path / "b")))
        assert cfg.read_bytes() == before

    def test_add_out_of_range_position_fails(self, store: Path, tmp_path: Path) -> None:
        write_local_config(tmp_path, [str(tmp_path / "a")])
        _assert_validation_error(*_run(store, "project-roots", "add", str(tmp_path / "b"), "--position", "5"))
        _assert_validation_error(*_run(store, "project-roots", "add", str(tmp_path / "b"), "--position", "-1"))

    def test_add_duplicate_root_fails(self, store: Path, tmp_path: Path) -> None:
        write_local_config(tmp_path, [str(tmp_path / "a")])
        _assert_validation_error(*_run(store, "project-roots", "add", str(tmp_path / "a")))

    def test_set_duplicate_roots_fails(self, store: Path, tmp_path: Path) -> None:
        _assert_validation_error(*_run(store, "project-roots", "set", str(tmp_path / "a"), str(tmp_path / "a")))
        assert not _cfg_file(tmp_path).exists()

    def test_remove_matches_the_expanded_spelling(self, store: Path, tmp_path: Path, home: Path) -> None:
        (home / "src").mkdir()
        write_local_config(tmp_path, ["~/src", str(tmp_path / "a")])
        _run(store, "project-roots", "remove", str(home / "src"))
        assert _saved(tmp_path)["project_roots"] == [str(tmp_path / "a")]

    def test_relative_root_is_stored_absolute(
        self, store: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.chdir(tmp_path)
        _run(store, "project-roots", "add", "a")
        assert _saved(tmp_path)["project_roots"] == [str(tmp_path / "a")]

    def test_mutation_refuses_to_overwrite_a_malformed_local_json(self, store: Path, tmp_path: Path) -> None:
        _cfg_file(tmp_path).parent.mkdir(parents=True)
        _cfg_file(tmp_path).write_text("{bad")
        result, payload = _run(store, "project-roots", "add", str(tmp_path / "a"))
        _assert_validation_error(result, payload)
        assert payload["error"]["details"]["warnings"]
        assert _cfg_file(tmp_path).read_text() == "{bad"


class TestOverrides:
    def test_R5_T19_override_set_persists_and_resolves(self, store: Path, tmp_path: Path) -> None:
        write_local_config(tmp_path, [str(tmp_path / "a")])
        (tmp_path / "elsewhere" / "p1").mkdir(parents=True)
        _run(store, "override", "set", "p1", str(tmp_path / "elsewhere" / "p1"))
        assert _saved(tmp_path)["overrides"] == {"p1": str(tmp_path / "elsewhere" / "p1")}
        data = envelope(invoke(store, ["project", "path", "p1"]))["data"]
        assert data["path"] == str(tmp_path / "elsewhere" / "p1")
        assert data["source"] == "override"
        assert data["exists"] is True

    def test_R5_T20_override_set_unknown_project_lists_available(self, store: Path, tmp_path: Path) -> None:
        result, payload = _run(store, "override", "set", "nope", str(tmp_path / "a"))
        _assert_validation_error(result, payload)
        assert payload["error"]["details"]["available_projects"] == ["p1", "p2"]
        assert not _cfg_file(tmp_path).exists()

    def test_R5_T21_override_set_missing_path_fails(self, store: Path, tmp_path: Path) -> None:
        _assert_validation_error(*_run(store, "override", "set", "p1", str(tmp_path / "missing")))
        assert not _cfg_file(tmp_path).exists()

    def test_R5_T22_override_set_regular_file_fails(self, store: Path, tmp_path: Path) -> None:
        (tmp_path / "afile").write_text("x")
        _assert_validation_error(*_run(store, "override", "set", "p1", str(tmp_path / "afile")))
        assert not _cfg_file(tmp_path).exists()

    def test_R5_T23_override_set_without_projects_json_fails_with_empty_list(
        self, cfab_dir: Path, tmp_path: Path
    ) -> None:
        (cfab_dir / "knowledge").mkdir()
        (tmp_path / "a").mkdir()
        result, payload = _run(cfab_dir, "override", "set", "p1", str(tmp_path / "a"))
        _assert_validation_error(result, payload)
        assert payload["error"]["details"]["available_projects"] == []

    def test_R5_T24_override_remove_falls_back_to_roots(self, store: Path, tmp_path: Path) -> None:
        (tmp_path / "a" / "p1").mkdir()
        write_local_config(tmp_path, [str(tmp_path / "a")], {
            "p1": str(tmp_path / "x" / "p1"), "p2": str(tmp_path / "x" / "p2"),
        })
        _run(store, "override", "remove", "p1")
        assert _saved(tmp_path)["overrides"] == {"p2": str(tmp_path / "x" / "p2")}
        data = envelope(invoke(store, ["project", "path", "p1"]))["data"]
        assert data["path"] == str(tmp_path / "a" / "p1")
        assert data["source"] == f"root:{tmp_path / 'a'}"

    def test_R5_T25_override_remove_absent_fails_and_writes_nothing(self, store: Path, tmp_path: Path) -> None:
        cfg = write_local_config(tmp_path, [], {})
        before = cfg.read_bytes()
        _assert_validation_error(*_run(store, "override", "remove", "p1"))
        assert cfg.read_bytes() == before


class TestIsolation:
    def test_R5_T26_root_mutations_leave_overrides_untouched(self, store: Path, tmp_path: Path) -> None:
        write_local_config(tmp_path, [str(tmp_path / "a")], {"p1": str(tmp_path / "x" / "p1")})
        assert _run(store, "project-roots", "set", str(tmp_path / "b"))[1]["ok"] is True
        assert _run(store, "project-roots", "add", str(tmp_path / "c"))[1]["ok"] is True
        assert _run(store, "project-roots", "remove", str(tmp_path / "b"))[1]["ok"] is True
        assert _saved(tmp_path)["overrides"] == {"p1": str(tmp_path / "x" / "p1")}

    def test_R5_T27_override_mutations_leave_roots_untouched(self, store: Path, tmp_path: Path) -> None:
        (tmp_path / "x" / "p1").mkdir(parents=True)
        write_local_config(tmp_path, [str(tmp_path / "b"), str(tmp_path / "a")], {})
        assert _run(store, "override", "set", "p1", str(tmp_path / "x" / "p1"))[1]["ok"] is True
        assert _run(store, "override", "remove", "p1")[1]["ok"] is True
        assert _saved(tmp_path)["project_roots"] == [str(tmp_path / "b"), str(tmp_path / "a")]

    def test_R5_T28_no_config_mutation_writes_into_the_store(self, store: Path, tmp_path: Path) -> None:
        (tmp_path / "x" / "p1").mkdir(parents=True)
        for args in (
            ("project-roots", "set", str(tmp_path / "a")),
            ("project-roots", "add", str(tmp_path / "b")),
            ("project-roots", "remove", str(tmp_path / "b")),
            ("override", "set", "p1", str(tmp_path / "x" / "p1")),
            ("override", "remove", "p1"),
        ):
            assert _run(store, *args)[1]["ok"] is True
        assert not (store / "local.json").exists()
        assert not [p for p in store.rglob("*") if p.name.startswith("local.json")]
