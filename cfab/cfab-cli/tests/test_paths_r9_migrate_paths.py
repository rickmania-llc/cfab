"""`cfab migrate-paths` dry run (the default)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.paths_support import (
    PROSE_HOME,
    MERIDIAN_TOKEN,
    envelope,
    feature_dir,
    invoke,
    marker_file,
    put,
    seed_prose_base,
    seed_prose_fixture,
    tree_bytes,
    write_projects,
)


@pytest.fixture
def prose_store(cfab_dir: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("HOME", PROSE_HOME)
    seed_prose_base(cfab_dir)
    return cfab_dir


@pytest.fixture
def prose_fixture(prose_store: Path) -> Path:
    seed_prose_fixture(prose_store)
    return prose_store


def _frd(store: Path, text: str) -> Path:
    return put(feature_dir(store) / "frd.md", text)


def _dry_run(store: Path, *extra: str, auto_migrate: bool | None = None) -> dict:
    result = invoke(store, ["migrate-paths", *extra], auto_migrate=auto_migrate)
    assert result.exit_code == 0, result.output
    payload = envelope(result)
    assert payload["ok"] is True
    return payload["data"]


class TestCounts:
    def test_R9_T1_counts_mappable_tokens_per_project(self, prose_fixture: Path) -> None:
        assert _dry_run(prose_fixture)["by_project"] == {"meridian-sync": 7, "atlas-portal": 4}

    def test_R9_T2_counts_mappable_tokens_per_file_type(self, prose_fixture: Path) -> None:
        assert _dry_run(prose_fixture)["by_file_type"] == {
            "shard": 1, "grail": 1, "frd": 1, "goal": 1, "description": 2,
            "rd": 1, "plan": 1, "feature_json": 1, "quest_json": 1, "knowledge_md": 1,
        }

    def test_R9_T3_reports_mode_and_totals(self, prose_fixture: Path) -> None:
        result = invoke(prose_fixture, ["migrate-paths"])
        payload = envelope(result)
        assert result.exit_code == 0 and payload["ok"] is True
        data = payload["data"]
        assert data["mode"] == "dry_run"
        assert data["files_scanned"] == 12
        assert data["files_with_matches"] == 11
        assert data["rewrites_total"] == 11
        assert data["residue_count"] == 0
        assert "store_branch" in data

    def test_R9_T4_dry_run_writes_nothing(self, prose_fixture: Path, tmp_path: Path) -> None:
        xdg = tmp_path / "xdg"
        store_before, xdg_before = tree_bytes(prose_fixture), tree_bytes(xdg)

        _dry_run(prose_fixture)

        assert tree_bytes(prose_fixture) == store_before
        assert tree_bytes(xdg) == xdg_before


class TestMapping:
    def test_R9_T5_root_only_matches_at_a_path_boundary(self, prose_store: Path) -> None:
        _frd(prose_store, "/home/jdoe/Work/atlas-portal-2/x.py\n")
        data = _dry_run(prose_store)
        assert data["rewrites_total"] == 0
        assert data["by_project"].get("atlas-portal", 0) == 0
        assert data["residue_count"] == 1
        assert "/home/jdoe/Work/atlas-portal-2/x.py" in data["residue"][0]["text"]

    def test_R9_T6_longest_nested_root_wins(self, cfab_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("HOME", PROSE_HOME)
        seed_prose_base(cfab_dir, {
            "mono": "/home/jdoe/src/mono",
            "mono-pkg": "/home/jdoe/src/mono/packages/pkg",
        })
        _frd(cfab_dir, "/home/jdoe/src/mono/packages/pkg/index.ts\n")
        data = _dry_run(cfab_dir)
        assert data["by_project"].get("mono-pkg") == 1
        assert data["by_project"].get("mono", 0) == 0

    def test_R9_T7_tilde_spelling_of_a_root_maps(self, prose_store: Path) -> None:
        _frd(prose_store, "~/Work/meridian-sync/src/a.py\n")
        data = _dry_run(prose_store)
        assert data["by_project"] == {"meridian-sync": 1}
        assert data["residue_count"] == 0

    def test_R9_T13_unmigrated_store_maps_through_live_paths(
        self, cfab_dir: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("HOME", PROSE_HOME)
        projects_file = write_projects(cfab_dir, [{"id": "meridian-sync", "path": "/home/jdoe/Work/meridian-sync"}])
        _frd(cfab_dir, f"{MERIDIAN_TOKEN}\n")
        before = projects_file.read_bytes()

        data = _dry_run(cfab_dir, auto_migrate=False)

        assert data["by_project"] == {"meridian-sync": 1}
        assert projects_file.read_bytes() == before
        assert not marker_file(cfab_dir).exists()

    def test_unmigrated_store_is_migrated_before_mapping(
        self, cfab_dir: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from cfab_cli.engine import path_migration

        monkeypatch.setenv("HOME", PROSE_HOME)
        write_projects(cfab_dir, [{"id": "meridian-sync", "path": "/home/jdoe/Work/meridian-sync"}])
        _frd(cfab_dir, f"{MERIDIAN_TOKEN}\n")
        monkeypatch.setattr("cfab_cli.cli._ensure_paths_migrated", lambda _dir: None)

        data = _dry_run(cfab_dir)

        assert marker_file(cfab_dir).exists()
        assert path_migration.MARKER_NAME == marker_file(cfab_dir).name
        assert data["by_project"] == {"meridian-sync": 1}

    def test_R9_T14_portable_citations_are_not_tokens(self, prose_store: Path) -> None:
        _frd(prose_store, "meridian-sync:src/a.py:42\natlas-portal:.\n")
        data = _dry_run(prose_store)
        assert data["rewrites_total"] == 0
        assert data["residue_count"] == 0

    def test_R9_T15_url_path_segments_are_not_tokens(self, prose_store: Path) -> None:
        _frd(prose_store, "https://example.com/home/jdoe/x\nfile:///home/jdoe/Work/meridian-sync/a.py\n")
        data = _dry_run(prose_store)
        assert data["rewrites_total"] == 0
        assert data["residue_count"] == 0

    def test_R9_T16_two_tokens_on_one_line_count_separately(self, prose_store: Path) -> None:
        _frd(prose_store, "/home/jdoe/Work/meridian-sync/a.py and /home/jdoe/Work/atlas-portal/b.ts\n")
        data = _dry_run(prose_store)
        assert data["by_project"] == {"meridian-sync": 1, "atlas-portal": 1}
        assert data["rewrites_total"] == 2
        assert data["files_with_matches"] == 1

    def test_R9_T17_empty_store_reports_zeros(self, cfab_dir: Path) -> None:
        result = invoke(cfab_dir, ["migrate-paths"])
        payload = envelope(result)
        assert result.exit_code == 0 and payload["ok"] is True
        data = payload["data"]
        assert data["files_scanned"] == 0
        assert data["rewrites_total"] == 0
        assert data["residue_count"] == 0
        assert data["by_project"] == {}


class TestResidue:
    def test_R9_T8_residue_lists_file_line_and_text(self, prose_store: Path) -> None:
        _frd(prose_store, "# FRD\n\n~/Downloads/a.md\n~/.claude/x\n/home/jdoe/other-repo/x.py\n")
        data = _dry_run(prose_store)
        assert data["residue_count"] == 3
        assert data["rewrites_total"] == 0
        entries = data["residue"]
        assert len(entries) == 3
        assert all(e["file"].endswith("features/f1/frd.md") for e in entries)
        assert [e["line"] for e in entries] == [3, 4, 5]
        expected = ["~/Downloads/a.md", "~/.claude/x", "/home/jdoe/other-repo/x.py"]
        for entry, text in zip(entries, expected):
            assert text in entry["text"]

    @staticmethod
    def _residue_frd(store: Path, count: int) -> None:
        _frd(store, "".join(f"/home/jdoe/other/f{i}.py\n" for i in range(1, count + 1)))

    def test_R9_T9_residue_past_the_cap_is_truncated(self, prose_store: Path) -> None:
        self._residue_frd(prose_store, 501)
        data = _dry_run(prose_store)
        assert data["residue_count"] == 501
        assert len(data["residue"]) == 500
        assert data["residue_truncated"] is True

    def test_R9_T10_residue_at_the_cap_is_not_truncated(self, prose_store: Path) -> None:
        self._residue_frd(prose_store, 500)
        data = _dry_run(prose_store)
        assert data["residue_count"] == 500
        assert len(data["residue"]) == 500
        assert data.get("residue_truncated") is not True

    def test_R9_T11_residue_file_holds_the_full_list(self, prose_store: Path, tmp_path: Path) -> None:
        self._residue_frd(prose_store, 501)
        before = tree_bytes(prose_store)
        out = tmp_path / "out" / "residue.json"

        _dry_run(prose_store, "--residue-file", str(out))

        written = json.loads(out.read_text())
        assert len(written["residue"]) == 501
        assert all({"file", "line", "text"} <= set(e) for e in written["residue"])
        assert tree_bytes(prose_store) == before

    def test_R9_T12_residue_file_inside_the_store_is_rejected(self, prose_store: Path) -> None:
        self._residue_frd(prose_store, 501)
        target = prose_store / "residue.json"

        result = invoke(prose_store, ["migrate-paths", "--residue-file", str(target)])
        payload = envelope(result)

        assert result.exit_code == 1
        assert payload["ok"] is False
        assert payload["error"]["code"] == "VALIDATION_ERROR"
        assert not target.exists()


def _path_map(roots: dict[str, str], home: str = PROSE_HOME):
    from cfab_cli.engine.prose_paths import PathMap

    return PathMap(roots, Path(home))


class TestPathMapUnit:
    def test_root_token_maps_to_dot(self) -> None:
        assert _path_map({"v": "/home/q/v"}).map_token("/home/q/v") == ("v", "v:.")

    def test_trailing_slash_and_line_on_root(self) -> None:
        path_map = _path_map({"v": "/home/q/v"})
        assert path_map.map_token("/home/q/v/") == ("v", "v:.")
        assert path_map.map_token("/home/q/v:12") == ("v", "v:.:12")

    def test_root_outside_home_dir_is_tokenized(self) -> None:
        tokens = _path_map({"mono": "/opt/src/mono"}).scan("see /opt/src/mono/a.ts and /opt/src/other")
        assert [(t.text, t.replacement) for t in tokens] == [("/opt/src/mono/a.ts", "mono:a.ts")]

    def test_home_outside_slash_home_expands_tilde(self) -> None:
        path_map = _path_map({"v": "/Users/q/src/v"}, home="/Users/q")
        tokens = path_map.scan("~/src/v/a.py /Users/q/notes.md")
        assert [(t.text, t.project_id) for t in tokens] == [("~/src/v/a.py", "v"), ("/Users/q/notes.md", None)]

    def test_bare_prefixes_are_not_tokens(self) -> None:
        assert _path_map({}).scan("~/. and /home/.") == []

    def test_rewrite_replaces_only_mappable_tokens(self) -> None:
        text, tokens = _path_map({"v": "/home/q/v"}).rewrite("a /home/q/v/x.py, b ~/Downloads/y; c")
        assert text == "a v:x.py, b ~/Downloads/y; c"
        assert [t.project_id for t in tokens] == ["v", None]

    def test_json_scan_and_rewrite_walk_lists_and_nested_values_only(self) -> None:
        import json as _json

        from cfab_cli.engine.prose_paths import rewrite_json_value, scan_json

        path_map = _path_map({"v": "/home/q/v"})
        doc = {"/home/q/v/k": ["/home/q/v/a.py", {"n": "/home/q/v/b.py"}], "count": 2}
        hits = scan_json(path_map, _json.dumps(doc, indent=2))
        assert [h.token.text for h in hits] == ["/home/q/v/a.py", "/home/q/v/b.py"]
        assert rewrite_json_value(path_map, doc) == {"/home/q/v/k": ["v:a.py", {"n": "v:b.py"}], "count": 2}


class TestVerbEdges:
    def test_malformed_marker_falls_back_to_live_paths(self, cfab_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("HOME", PROSE_HOME)
        write_projects(cfab_dir, [{"id": "meridian-sync", "path": "/home/jdoe/Work/meridian-sync"}])
        marker_file(cfab_dir).write_text("{bad")
        _frd(cfab_dir, f"{MERIDIAN_TOKEN}\n")
        assert _dry_run(cfab_dir)["by_project"] == {"meridian-sync": 1}

    def test_unreadable_and_malformed_files_are_skipped(self, prose_store: Path) -> None:
        (feature_dir(prose_store) / "frd.md").parent.mkdir(parents=True)
        (feature_dir(prose_store) / "frd.md").write_bytes(b"\xff\xfe bad utf-8")
        put(feature_dir(prose_store) / "feature.json", "{not json")
        put(feature_dir(prose_store) / "description.md", f"{MERIDIAN_TOKEN}\n")

        data = _dry_run(prose_store)

        assert data["files_scanned"] == 1
        assert data["by_project"] == {"meridian-sync": 1}

    def test_store_branch_comes_from_the_manifest(self, prose_store: Path) -> None:
        from tests.conftest import write_json

        write_json(prose_store / "manifest.json", {"active_branch": "feature-x", "generation": 3})
        assert _dry_run(prose_store)["store_branch"] == "feature-x"

    def test_store_branch_falls_back_to_the_branches_dir_name(self, tmp_path: Path) -> None:
        from cfab_cli.verbs.migrate_paths import store_branch

        branch_dir = tmp_path / ".cfab-branches" / "main"
        branch_dir.mkdir(parents=True)
        (tmp_path / "link").symlink_to(branch_dir)
        assert store_branch(tmp_path / "link") == "main"
        assert store_branch(tmp_path) is None
