"""The single project path resolver."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from tests.conftest import write_json


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    home_dir = tmp_path / "home"
    home_dir.mkdir()
    monkeypatch.setenv("HOME", str(home_dir))
    return home_dir


def _cfg(roots: list[str] | None = None, overrides: dict[str, str] | None = None):
    from cfab_cli.local_config import LocalConfig

    return LocalConfig(project_roots=roots or [], overrides=overrides or {})


def _resolve(project_id: str, entry: dict, cfg) -> dict:
    from cfab_cli.project_resolver import resolve

    return resolve(project_id, entry, cfg)


def _mkdirs(*paths: Path) -> None:
    for p in paths:
        p.mkdir(parents=True, exist_ok=True)


def _write_local_config(tmp_path: Path, roots: list[str], overrides: dict[str, str] | None = None) -> None:
    write_json(tmp_path / "xdg" / "cfab" / "local.json", {
        "version": 1, "project_roots": roots, "overrides": overrides or {},
    })


class TestResolutionOrder:
    def test_R3_T1_override_beats_legacy_absolute(self, tmp_path: Path) -> None:
        _mkdirs(tmp_path / "legacy" / "p1", tmp_path / "ov" / "p1")
        result = _resolve(
            "p1",
            {"id": "p1", "path": str(tmp_path / "legacy" / "p1")},
            _cfg([], {"p1": str(tmp_path / "ov" / "p1")}),
        )
        assert result["path"] == str(tmp_path / "ov" / "p1")
        assert result["source"] == "override"
        assert result["exists"] is True

    def test_R3_T2_legacy_absolute_beats_roots(self, tmp_path: Path) -> None:
        _mkdirs(tmp_path / "legacy" / "p1", tmp_path / "rootA" / "p1")
        result = _resolve(
            "p1",
            {"id": "p1", "path": str(tmp_path / "legacy" / "p1")},
            _cfg([str(tmp_path / "rootA")]),
        )
        assert result["path"] == str(tmp_path / "legacy" / "p1")
        assert result["source"] == "legacy_absolute"
        assert result["exists"] is True

    def test_R3_T3_first_root_containing_folder_wins(self, tmp_path: Path) -> None:
        _mkdirs(tmp_path / "a" / "p1", tmp_path / "b" / "p1")
        result = _resolve(
            "p1", {"id": "p1", "path": "p1"}, _cfg([str(tmp_path / "a"), str(tmp_path / "b")])
        )
        assert result["path"] == str(tmp_path / "a" / "p1")
        assert result["source"] == f"root:{tmp_path / 'a'}"
        assert result["exists"] is True

    def test_R3_T4_root_lacking_folder_is_skipped(self, tmp_path: Path) -> None:
        _mkdirs(tmp_path / "a", tmp_path / "b" / "p1")
        result = _resolve(
            "p1", {"id": "p1", "path": "p1"}, _cfg([str(tmp_path / "a"), str(tmp_path / "b")])
        )
        assert result["path"] == str(tmp_path / "b" / "p1")
        assert result["source"] == f"root:{tmp_path / 'b'}"

    def test_R3_T5_root_match_reports_root_as_written(self, home: Path) -> None:
        _mkdirs(home / "src" / "p1")
        result = _resolve("p1", {"id": "p1", "path": "p1"}, _cfg(["~/src"]))
        assert result["path"] == str(home / "src" / "p1")
        assert result["source"] == "root:~/src"

    def test_R3_T6_tilde_stored_value_is_legacy_and_expanded(self, home: Path) -> None:
        _mkdirs(home / "legacy" / "p1")
        result = _resolve("p1", {"id": "p1", "path": "~/legacy/p1"}, _cfg([]))
        assert result["path"] == str(home / "legacy" / "p1")
        assert result["source"] == "legacy_absolute"
        assert result["folder"] == "p1"
        assert result["exists"] is True


class TestUnresolvedAndEdges:
    def test_R3_T7_folder_absent_from_every_root_is_unresolved(self, tmp_path: Path) -> None:
        _mkdirs(tmp_path / "a", tmp_path / "b")
        result = _resolve(
            "ghost", {"id": "ghost", "path": "ghost"}, _cfg([str(tmp_path / "a"), str(tmp_path / "b")])
        )
        assert result["path"] is None
        assert result["exists"] is False
        assert result["source"] == "unresolved"
        assert result["folder"] == "ghost"

    def test_R3_T8_regular_file_with_folder_name_is_not_a_match(self, tmp_path: Path) -> None:
        _mkdirs(tmp_path / "a")
        (tmp_path / "a" / "p1").write_text("not a dir")
        result = _resolve("p1", {"id": "p1", "path": "p1"}, _cfg([str(tmp_path / "a")]))
        assert result["path"] is None
        assert result["exists"] is False
        assert result["source"] == "unresolved"

    def test_R3_T9_override_to_missing_dir_still_reports_override(self, tmp_path: Path) -> None:
        _mkdirs(tmp_path / "a" / "p1")
        result = _resolve(
            "p1",
            {"id": "p1", "path": "p1"},
            _cfg([str(tmp_path / "a")], {"p1": str(tmp_path / "missing" / "p1")}),
        )
        assert result["path"] == str(tmp_path / "missing" / "p1")
        assert result["source"] == "override"
        assert result["exists"] is False

    def test_R3_T10_missing_legacy_path_does_not_fall_through_to_roots(self, tmp_path: Path) -> None:
        _mkdirs(tmp_path / "a" / "p1")
        result = _resolve(
            "p1", {"id": "p1", "path": str(tmp_path / "gone" / "p1")}, _cfg([str(tmp_path / "a")])
        )
        assert result["path"] == str(tmp_path / "gone" / "p1")
        assert result["source"] == "legacy_absolute"
        assert result["exists"] is False

    def test_R3_T11_empty_or_absent_stored_path_never_resolves_to_bare_root(self, tmp_path: Path) -> None:
        _mkdirs(tmp_path / "a")
        cfg = _cfg([str(tmp_path / "a")])
        for entry in ({"id": "p1", "path": ""}, {"id": "p1"}):
            result = _resolve("p1", entry, cfg)
            assert result["path"] is None
            assert result["exists"] is False
            assert result["source"] == "unresolved"
            assert result["path"] != str(tmp_path / "a")

    def test_dot_segments_never_escape_a_root(self, tmp_path: Path) -> None:
        _mkdirs(tmp_path / "a" / "x")
        cfg = _cfg([str(tmp_path / "a" / "x")])
        for stored in ("..", ".", "x/.."):
            assert _resolve("p1", {"id": "p1", "path": stored}, cfg)["source"] == "unresolved"

    def test_R3_T12_folder_is_stored_name_or_legacy_basename(self) -> None:
        cfg = _cfg([])
        assert _resolve("p1", {"id": "p1", "path": "p1"}, cfg)["folder"] == "p1"
        assert _resolve("p1", {"id": "p1", "path": "/srv/x/y/p1"}, cfg)["folder"] == "p1"

    def test_R3_T13_trailing_slash_legacy_value_still_yields_basename(self) -> None:
        result = _resolve("p1", {"id": "p1", "path": "/srv/x/y/p1/"}, _cfg([]))
        assert result["folder"] == "p1"
        assert result["source"] == "legacy_absolute"

    def test_R3_T14_branch_passes_through_and_defaults_to_main(self, tmp_path: Path) -> None:
        cfg = _cfg([str(tmp_path)])
        assert _resolve("p1", {"id": "p1", "path": "p1", "branch": "dev"}, cfg)["branch"] == "dev"
        assert _resolve("p2", {"id": "p2", "path": "p2"}, cfg)["branch"] == "main"

    def test_R3_T15_result_has_exactly_six_keys(self, tmp_path: Path) -> None:
        _mkdirs(tmp_path / "a" / "p1")
        result = _resolve("p1", {"id": "p1", "path": "p1"}, _cfg([str(tmp_path / "a")]))
        assert set(result) == {"project_id", "path", "branch", "exists", "folder", "source"}
        assert result["project_id"] == "p1"

    def test_R3_T16_resolution_never_creates_a_directory(self, tmp_path: Path) -> None:
        _mkdirs(tmp_path / "a")
        _resolve("ghost", {"id": "ghost", "path": "ghost"}, _cfg([str(tmp_path / "a")]))
        assert not (tmp_path / "a" / "ghost").exists()
        assert list((tmp_path / "a").iterdir()) == []

    def test_R3_T17_empty_project_roots_falls_back_to_home(self, home: Path) -> None:
        _mkdirs(home / "p1")
        result = _resolve("p1", {"id": "p1", "path": "p1"}, _cfg([]))
        assert result["path"] == str(home / "p1")
        assert result["exists"] is True
        assert result["source"].startswith("root:")


class TestResolveFromStore:
    def test_R3_T18_resolves_from_projects_json_and_local_config(
        self, cfab_dir: Path, tmp_path: Path
    ) -> None:
        from cfab_cli.project_resolver import resolve_from_store

        write_json(cfab_dir / "knowledge" / "projects.json", {
            "projects": [{"id": "p1", "path": "p1", "branch": "main"}],
        })
        _write_local_config(tmp_path, [str(tmp_path / "a")])
        _mkdirs(tmp_path / "a" / "p1")

        result = resolve_from_store(cfab_dir / "knowledge", "p1")

        assert result["path"] == str(tmp_path / "a" / "p1")
        assert result["source"] == f"root:{tmp_path / 'a'}"

    def test_R3_T19_unknown_id_from_store_returns_none(self, cfab_dir: Path) -> None:
        from cfab_cli.project_resolver import resolve_from_store

        write_json(cfab_dir / "knowledge" / "projects.json", {
            "projects": [{"id": "p1", "path": "p1"}],
        })

        assert resolve_from_store(cfab_dir / "knowledge", "nope") is None

    def test_non_list_projects_value_returns_none(self, cfab_dir: Path) -> None:
        from cfab_cli.project_resolver import resolve_from_store

        write_json(cfab_dir / "knowledge" / "projects.json", {"projects": {"p1": {}}})

        assert resolve_from_store(cfab_dir / "knowledge", "p1") is None


def _readers(cfab_dir: Path):
    from cfab_cli.search.reader import KnowledgeReader as SearchReader
    from cfab_cli.views.knowledge_reader import KnowledgeReader as ViewsReader

    root = cfab_dir / "knowledge"
    return ViewsReader(knowledge_root=root), SearchReader(knowledge_root=root)


class TestReaderDelegation:
    def test_R3_T20_views_and_search_readers_resolve_identically(
        self, cfab_dir: Path, tmp_path: Path
    ) -> None:
        _mkdirs(tmp_path / "legacy" / "p1", tmp_path / "a" / "p2", tmp_path / "ov" / "p4")
        write_json(cfab_dir / "knowledge" / "projects.json", {"projects": [
            {"id": "p1", "path": str(tmp_path / "legacy" / "p1")},
            {"id": "p2", "path": "p2"},
            {"id": "p3", "path": "p3"},
            {"id": "p4", "path": "p4"},
        ]})
        _write_local_config(tmp_path, [str(tmp_path / "a")], {"p4": str(tmp_path / "ov" / "p4")})
        views, search = _readers(cfab_dir)

        sources = []
        for pid in ("p1", "p2", "p3", "p4"):
            from_views = views.get_project_path(pid)
            assert from_views == search.get_project_path(pid)
            sources.append(from_views["source"])

        assert sources == ["legacy_absolute", f"root:{tmp_path / 'a'}", "unresolved", "override"]

    def test_R3_T21_unknown_project_returns_none_from_both_readers(self, cfab_dir: Path) -> None:
        write_json(cfab_dir / "knowledge" / "projects.json", {"projects": [{"id": "p1", "path": "p1"}]})
        views, search = _readers(cfab_dir)

        assert views.get_project_path("nope") is None
        assert search.get_project_path("nope") is None

    def test_R3_T22_missing_projects_json_returns_none_from_both_readers(self, cfab_dir: Path) -> None:
        (cfab_dir / "knowledge").mkdir()
        views, search = _readers(cfab_dir)

        assert views.get_project_path("p1") is None
        assert search.get_project_path("p1") is None

    def test_R3_T23_malformed_projects_json_returns_none_from_both_readers(self, cfab_dir: Path) -> None:
        (cfab_dir / "knowledge").mkdir()
        (cfab_dir / "knowledge" / "projects.json").write_text("{not json")
        views, search = _readers(cfab_dir)

        assert views.get_project_path("p1") is None
        assert search.get_project_path("p1") is None

    def test_search_reader_loads_local_config_once_per_instance(
        self, cfab_dir: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from cfab_cli import local_config

        write_json(cfab_dir / "knowledge" / "projects.json", {"projects": [{"id": "p1", "path": "p1"}]})
        calls = []
        real_load = local_config.load
        monkeypatch.setattr(local_config, "load", lambda: calls.append(1) or real_load())
        _, search = _readers(cfab_dir)

        for _ in range(3):
            search.get_project_path("p1")

        assert len(calls) == 1


_FORBIDDEN_IMPORT = re.compile(r"^(click|rich)(\.|$)|^(mcp|cfab_mcp)")


def _imported_modules(source: str) -> list[str]:
    modules = []
    for line in source.splitlines():
        stripped = line.strip()
        if stripped.startswith("from "):
            modules.append(stripped.split()[1])
        elif stripped.startswith("import "):
            for part in stripped[len("import "):].split(","):
                modules.append(part.strip().split()[0])
    return modules


def test_R3_T24_resolver_config_and_search_reader_import_no_click_rich_or_mcp() -> None:
    package = Path(__file__).resolve().parent.parent / "cfab_cli"
    for rel in ("project_resolver.py", "local_config.py", "search/reader.py"):
        modules = _imported_modules((package / rel).read_text(encoding="utf-8"))
        assert modules, rel
        offending = [m for m in modules if _FORBIDDEN_IMPORT.search(m)]
        assert offending == [], f"{rel} imports {offending}"
