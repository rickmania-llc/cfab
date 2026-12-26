"""Automatic, idempotent, per-store structured migration of project paths."""

from __future__ import annotations

import json
import shutil
import subprocess
from datetime import datetime
from pathlib import Path

import pytest

from tests.conftest import write_json
from tests.paths_support import (
    init_git_repo,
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


def _migrate(cfab_dir: Path):
    from cfab_cli.engine.path_migration import ensure_store_migrated

    return ensure_store_migrated(cfab_dir)


def _resolve(cfab_dir: Path, project_id: str) -> dict:
    from cfab_cli.project_resolver import resolve_from_store

    return resolve_from_store(cfab_dir / "knowledge", project_id)


def _projects(cfab_dir: Path) -> dict[str, dict]:
    data = json.loads((cfab_dir / "knowledge" / "projects.json").read_text())
    return {p["id"]: p for p in data["projects"]}


def _marker_file(cfab_dir: Path) -> Path:
    return cfab_dir / "knowledge" / ".path-migration.json"


def _marker(cfab_dir: Path) -> dict:
    return json.loads(_marker_file(cfab_dir).read_text())


def _local(tmp_path: Path) -> dict:
    return json.loads(local_config_file(tmp_path).read_text())


def _mkdirs(*paths: Path) -> None:
    for p in paths:
        p.mkdir(parents=True, exist_ok=True)


def _stdout_envelope(result) -> dict:
    return json.loads(result.stdout)


@pytest.fixture
def two_project_store(cfab_dir: Path, home: Path) -> Path:
    _mkdirs(home / "a" / "p1", home / "b" / "p2")
    write_projects(cfab_dir, [
        {"id": "p1", "path": str(home / "a" / "p1"), "branch": "main"},
        {"id": "p2", "path": str(home / "b" / "p2"), "branch": "dev"},
    ])
    return cfab_dir


class TestRegistryRewrite:
    def test_R6_T1_legacy_absolute_paths_become_folder_names(self, two_project_store: Path) -> None:
        before = _projects(two_project_store)
        _migrate(two_project_store)
        after = _projects(two_project_store)

        assert after["p1"]["path"] == "p1"
        assert after["p2"]["path"] == "p2"
        for pid in ("p1", "p2"):
            assert {k: v for k, v in after[pid].items() if k != "path"} == {
                k: v for k, v in before[pid].items() if k != "path"
            }

    def test_R6_T2_index_json_path_key_removed_keeping_key_order(
        self, two_project_store: Path, home: Path
    ) -> None:
        index_file = two_project_store / "knowledge" / "projects" / "p1" / "index.json"
        write_json(index_file, {
            "id": "p1", "name": "P1", "path": str(home / "a" / "p1"), "branch": "main", "systems": [],
        })
        _migrate(two_project_store)

        after = json.loads(index_file.read_text())
        assert after == {"id": "p1", "name": "P1", "branch": "main", "systems": []}
        assert list(after) == ["id", "name", "branch", "systems"]

    def test_R6_T3_index_json_without_path_is_byte_identical(self, two_project_store: Path) -> None:
        index_file = two_project_store / "knowledge" / "projects" / "p2" / "index.json"
        index_file.parent.mkdir(parents=True)
        index_file.write_text(json.dumps({"id": "p2", "name": "P2", "systems": []}, indent=4))
        before = index_file.read_bytes()

        _migrate(two_project_store)

        assert index_file.read_bytes() == before

    def test_R6_T4_marker_records_pre_migration_roots(self, two_project_store: Path, home: Path) -> None:
        _migrate(two_project_store)

        marker = _marker(two_project_store)
        assert marker["version"] == 1
        assert marker["legacy_roots"] == {"p1": str(home / "a" / "p1"), "p2": str(home / "b" / "p2")}
        assert isinstance(marker["migrated_at"], str) and marker["migrated_at"]
        datetime.fromisoformat(marker["migrated_at"])

    def test_R6_T5_mixed_store_migrates_only_absolute_entries(self, cfab_dir: Path, home: Path) -> None:
        _mkdirs(home / "a" / "p1")
        write_projects(cfab_dir, [
            {"id": "p1", "path": str(home / "a" / "p1")},
            {"id": "p2", "path": "p2"},
        ])
        _migrate(cfab_dir)

        assert _projects(cfab_dir)["p2"] == {"id": "p2", "path": "p2"}
        assert _marker(cfab_dir)["legacy_roots"] == {"p1": str(home / "a" / "p1")}

    def test_R6_T6_tilde_legacy_value_reduced_and_keeps_resolving(self, cfab_dir: Path, home: Path) -> None:
        _mkdirs(home / "a" / "p3")
        write_projects(cfab_dir, [{"id": "p3", "path": "~/a/p3"}])
        _migrate(cfab_dir)

        assert _projects(cfab_dir)["p3"]["path"] == "p3"
        assert _resolve(cfab_dir, "p3")["path"] == str(home / "a" / "p3")


class TestIdempotence:
    def test_R6_T7_second_run_changes_nothing(
        self, two_project_store: Path, tmp_path: Path, home: Path
    ) -> None:
        write_json(two_project_store / "knowledge" / "projects" / "p1" / "index.json", {
            "id": "p1", "name": "P1", "path": str(home / "a" / "p1"), "branch": "main", "systems": [],
        })
        _migrate(two_project_store)
        store_after_first = tree_bytes(two_project_store)
        local_after_first = local_config_file(tmp_path).read_bytes()

        _migrate(two_project_store)

        assert tree_bytes(two_project_store) == store_after_first
        assert local_config_file(tmp_path).read_bytes() == local_after_first

    def test_R6_T8_present_marker_short_circuits(self, cfab_dir: Path, tmp_path: Path) -> None:
        projects_file = write_projects(cfab_dir, [{"id": "p9", "path": "/opt/legacy/p9"}])
        write_json(_marker_file(cfab_dir), {"version": 1, "legacy_roots": {}})
        before = projects_file.read_bytes()

        _migrate(cfab_dir)

        assert projects_file.read_bytes() == before
        assert not local_config_file(tmp_path).exists()


class TestGitRemote:
    def _store_with_repo(self, cfab_dir: Path, home: Path, origin: str | None) -> Path:
        init_git_repo(home / "a" / "p1", origin=origin)
        write_projects(cfab_dir, [{"id": "p1", "path": str(home / "a" / "p1")}])
        return cfab_dir

    def test_R6_T9_https_userinfo_is_stripped(self, cfab_dir: Path, home: Path) -> None:
        self._store_with_repo(cfab_dir, home, "https://alice:s3cr3tT0ken@host.example/org/x.git")
        _migrate(cfab_dir)
        assert _projects(cfab_dir)["p1"]["git_remote"] == "https://host.example/org/x.git"

    def test_R6_T10_credential_never_persisted(self, cfab_dir: Path, home: Path, tmp_path: Path) -> None:
        self._store_with_repo(cfab_dir, home, "https://alice:s3cr3tT0ken@host.example/org/x.git")
        _migrate(cfab_dir)

        for name, content in tree_bytes(cfab_dir).items():
            assert b"s3cr3tT0ken" not in content, name
        assert "s3cr3tT0ken" not in local_config_file(tmp_path).read_text()

    def test_R6_T11_token_only_userinfo_is_stripped(self, cfab_dir: Path, home: Path) -> None:
        self._store_with_repo(cfab_dir, home, "https://s3cr3tT0ken@host.example/org/y.git")
        _migrate(cfab_dir)
        assert _projects(cfab_dir)["p1"]["git_remote"] == "https://host.example/org/y.git"

    def test_R6_T12_ssh_style_origin_is_unchanged(self, cfab_dir: Path, home: Path) -> None:
        self._store_with_repo(cfab_dir, home, "git@host.example:org/z.git")
        _migrate(cfab_dir)
        assert _projects(cfab_dir)["p1"]["git_remote"] == "git@host.example:org/z.git"

    def test_R6_T13_repo_without_origin_gets_no_git_remote(self, cfab_dir: Path, home: Path) -> None:
        self._store_with_repo(cfab_dir, home, None)
        _migrate(cfab_dir)
        entry = _projects(cfab_dir)["p1"]
        assert "git_remote" not in entry
        assert entry["path"] == "p1"

    def test_R6_T14_plain_directory_gets_no_git_remote(self, cfab_dir: Path, home: Path) -> None:
        _mkdirs(home / "a" / "p1")
        write_projects(cfab_dir, [{"id": "p1", "path": str(home / "a" / "p1")}])
        _migrate(cfab_dir)
        assert "git_remote" not in _projects(cfab_dir)["p1"]
        assert _marker_file(cfab_dir).exists()

    def test_R6_T15_git_timeout_is_tolerated(
        self, cfab_dir: Path, home: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        self._store_with_repo(cfab_dir, home, "https://host.example/org/x.git")
        from cfab_cli.engine import path_migration

        def _timeout(cmd, *args, **kwargs):
            raise subprocess.TimeoutExpired(cmd, kwargs.get("timeout", 5))

        monkeypatch.setattr(path_migration.subprocess, "run", _timeout)
        _migrate(cfab_dir)

        entry = _projects(cfab_dir)["p1"]
        assert "git_remote" not in entry
        assert entry["path"] == "p1"
        assert _marker(cfab_dir)["legacy_roots"] == {"p1": str(home / "a" / "p1")}

    def test_captured_remote_ids_are_recorded_in_the_marker(self, cfab_dir: Path, home: Path) -> None:
        self._store_with_repo(cfab_dir, home, "git@host.example:org/z.git")
        _migrate(cfab_dir)
        assert _marker(cfab_dir)["git_remotes_captured"] == ["p1"]

    @pytest.mark.parametrize("url, expected", [
        ("https://u:p@host:8443/x.git", "https://host:8443/x.git"),
        ("http://tok@host/x", "http://host/x"),
        ("ssh://git@host/x.git", "ssh://git@host/x.git"),
        ("https://host/x.git", "https://host/x.git"),
    ])
    def test_sanitize_remote_url(self, url: str, expected: str) -> None:
        from cfab_cli.engine.path_migration import sanitize_remote_url

        assert sanitize_remote_url(url) == expected


@pytest.fixture
def seeding_store(cfab_dir: Path, home: Path) -> Path:
    _mkdirs(home / "b" / "p1", home / "a" / "p2", home / "a" / "p3", home / "c" / "p4")
    write_projects(cfab_dir, [
        {"id": "p1", "path": str(home / "b" / "p1")},
        {"id": "p2", "path": str(home / "a" / "p2")},
        {"id": "p3", "path": str(home / "a" / "p3")},
        {"id": "p4", "path": str(home / "c" / "p4")},
    ])
    return cfab_dir


class TestReconciliation:
    def test_R6_T16_roots_seeded_by_count_then_first_appearance(
        self, seeding_store: Path, tmp_path: Path
    ) -> None:
        _migrate(seeding_store)
        assert _local(tmp_path)["project_roots"] == ["~/a", "~/b", "~/c"]

    def test_R6_T17_seeded_parent_outside_home_stays_absolute(
        self, cfab_dir: Path, home: Path, tmp_path: Path
    ) -> None:
        _mkdirs(tmp_path / "outside" / "p5")
        write_projects(cfab_dir, [{"id": "p5", "path": str(tmp_path / "outside" / "p5")}])
        _migrate(cfab_dir)
        assert _local(tmp_path)["project_roots"] == [str(tmp_path / "outside")]

    def test_R6_T18_seeding_without_collisions_writes_no_overrides(
        self, seeding_store: Path, tmp_path: Path, home: Path
    ) -> None:
        legacy = {pid: e["path"] for pid, e in _projects(seeding_store).items()}
        _migrate(seeding_store)

        assert _local(tmp_path)["overrides"] == {}
        assert _marker(seeding_store)["overrides_written"] == []
        for pid, path in legacy.items():
            assert _resolve(seeding_store, pid)["path"] == path

    def test_R6_T19_existing_config_missing_a_project_gets_one_override(
        self, cfab_dir: Path, tmp_path: Path
    ) -> None:
        write_local_config(tmp_path, [str(tmp_path / "rootA")])
        _mkdirs(tmp_path / "rootA" / "p1", tmp_path / "elsewhere" / "p2")
        write_projects(cfab_dir, [
            {"id": "p1", "path": str(tmp_path / "rootA" / "p1")},
            {"id": "p2", "path": str(tmp_path / "elsewhere" / "p2")},
        ])
        _migrate(cfab_dir)

        assert _local(tmp_path)["overrides"] == {"p2": str(tmp_path / "elsewhere" / "p2")}
        assert _local(tmp_path)["project_roots"] == [str(tmp_path / "rootA")]

    def test_R6_T20_existing_override_is_never_replaced(self, cfab_dir: Path, tmp_path: Path) -> None:
        write_local_config(tmp_path, [str(tmp_path / "rootA")], {"p1": str(tmp_path / "custom" / "p1")})
        _mkdirs(tmp_path / "custom" / "p1", tmp_path / "elsewhere" / "p1", tmp_path / "rootA")
        write_projects(cfab_dir, [{"id": "p1", "path": str(tmp_path / "elsewhere" / "p1")}])
        assert _resolve(cfab_dir, "p1")["path"] == str(tmp_path / "custom" / "p1")

        _migrate(cfab_dir)

        assert _local(tmp_path)["overrides"]["p1"] == str(tmp_path / "custom" / "p1")
        assert _resolve(cfab_dir, "p1")["path"] == str(tmp_path / "custom" / "p1")

    def test_R6_T21_shadowed_same_named_folder_gets_override(
        self, cfab_dir: Path, home: Path, tmp_path: Path
    ) -> None:
        _mkdirs(home / "a" / "shared", home / "b" / "shared")
        write_projects(cfab_dir, [
            {"id": "p1", "path": str(home / "a" / "shared")},
            {"id": "p2", "path": str(home / "b" / "shared")},
        ])
        _migrate(cfab_dir)

        local = _local(tmp_path)
        assert local["project_roots"] == ["~/a", "~/b"]
        assert local["overrides"] == {"p2": str(home / "b" / "shared")}
        assert _marker(cfab_dir)["overrides_written"] == ["p2"]
        p1, p2 = _resolve(cfab_dir, "p1"), _resolve(cfab_dir, "p2")
        assert (p1["path"], p1["source"]) == (str(home / "a" / "shared"), "root:~/a")
        assert (p2["path"], p2["source"]) == (str(home / "b" / "shared"), "override")

    def test_R6_T22_missing_legacy_path_listed_without_override(
        self, cfab_dir: Path, home: Path, tmp_path: Path
    ) -> None:
        _mkdirs(home / "a" / "p1")
        write_projects(cfab_dir, [
            {"id": "p1", "path": str(home / "a" / "p1")},
            {"id": "p3", "path": str(home / "gone" / "p3")},
        ])
        _migrate(cfab_dir)

        assert _projects(cfab_dir)["p3"]["path"] == "p3"
        assert "p3" not in _local(tmp_path)["overrides"]
        assert _marker(cfab_dir)["missing_locally"] == ["p3"]

    def test_R6_roots_seeded_only_from_legacy_paths_present_here(
        self, cfab_dir: Path, home: Path, tmp_path: Path
    ) -> None:
        _mkdirs(home / "a" / "p1")
        write_projects(cfab_dir, [
            {"id": "p1", "path": str(home / "a" / "p1")},
            {"id": "p2", "path": str(home / "gone" / "p2")},
            {"id": "p3", "path": str(home / "gone" / "p3")},
        ])
        result = _migrate(cfab_dir)

        assert _local(tmp_path)["project_roots"] == ["~/a"]
        assert result.seeded_roots == ["~/a"]

    def test_R6_store_from_another_machine_seeds_no_dead_roots(
        self, cfab_dir: Path, home: Path, tmp_path: Path
    ) -> None:
        _mkdirs(home / "a")
        other_machine = tmp_path / "alice" / "Work"
        write_projects(cfab_dir, [
            {"id": "a", "path": str(other_machine / "a")},
            {"id": "b", "path": str(other_machine / "b")},
        ])
        _migrate(cfab_dir)

        assert not local_config_file(tmp_path).exists()
        a = _resolve(cfab_dir, "a")
        assert (a["path"], a["source"]) == (str(home / "a"), "root:~")
        assert _resolve(cfab_dir, "b")["path"] is None
        roots_set = invoke(cfab_dir, ["config", "project-roots", "set", str(home)])
        assert roots_set.exit_code == 0, roots_set.output

    def test_R6_T23_every_present_project_resolves_as_before(
        self, cfab_dir: Path, home: Path, tmp_path: Path
    ) -> None:
        layout = {
            "p1": home / "a" / "p1",
            "p2": home / "a" / "p2",
            "p3": home / "b" / "p3",
            "p4": tmp_path / "outside" / "p4",
            "p5": home / "b" / "p1",
            "p6": home / "gone" / "p6",
        }
        _mkdirs(*[path for pid, path in layout.items() if pid != "p6"])
        write_projects(cfab_dir, [{"id": pid, "path": str(path)} for pid, path in layout.items()])
        before = {pid: _resolve(cfab_dir, pid)["path"] for pid in layout}

        _migrate(cfab_dir)

        for pid in ("p1", "p2", "p3", "p4", "p5"):
            assert _resolve(cfab_dir, pid)["path"] == before[pid], pid

    def test_R6_T36_seeding_writes_outside_the_store(self, seeding_store: Path, tmp_path: Path) -> None:
        _migrate(seeding_store)
        assert (tmp_path / "xdg" / "cfab" / "local.json").exists()
        assert not (seeding_store / "local.json").exists()

    def test_malformed_local_json_blocks_migration(self, two_project_store: Path, tmp_path: Path) -> None:
        cfg = local_config_file(tmp_path)
        cfg.parent.mkdir(parents=True)
        cfg.write_text("{bad")
        projects_before = (two_project_store / "knowledge" / "projects.json").read_bytes()

        from cfab_cli.engine.path_migration import PathMigrationError

        with pytest.raises(PathMigrationError):
            _migrate(two_project_store)

        assert (two_project_store / "knowledge" / "projects.json").read_bytes() == projects_before
        assert cfg.read_text() == "{bad"
        assert not _marker_file(two_project_store).exists()

    def test_malformed_index_json_is_skipped(self, two_project_store: Path) -> None:
        bad = two_project_store / "knowledge" / "projects" / "p1" / "index.json"
        bad.parent.mkdir(parents=True)
        bad.write_text("{bad")
        _migrate(two_project_store)
        assert bad.read_text() == "{bad"
        assert _marker_file(two_project_store).exists()


class TestNoOpStores:
    def test_R6_T24_store_without_projects_json_is_a_no_op(self, cfab_dir: Path, tmp_path: Path) -> None:
        (cfab_dir / "knowledge").mkdir()
        before = tree_bytes(cfab_dir)

        _migrate(cfab_dir)

        assert not _marker_file(cfab_dir).exists()
        assert not local_config_file(tmp_path).exists()
        assert tree_bytes(cfab_dir) == before

    def test_R6_T25_folder_only_registry_is_marked_without_config(
        self, cfab_dir: Path, tmp_path: Path
    ) -> None:
        projects_file = write_projects(cfab_dir, [{"id": "p1", "path": "p1"}, {"id": "p2", "path": "p2"}])
        before = projects_file.read_bytes()

        _migrate(cfab_dir)

        assert projects_file.read_bytes() == before
        assert _marker(cfab_dir)["legacy_roots"] == {}
        assert not local_config_file(tmp_path).exists()

    def test_R6_T26_unwritable_machine_config_leaves_store_unmigrated(
        self, cfab_dir: Path, home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        xdg_file = tmp_path / "xdg-file"
        xdg_file.write_text("not a directory")
        monkeypatch.setenv("XDG_CONFIG_HOME", str(xdg_file))
        _mkdirs(home / "a" / "p1")
        projects_file = write_projects(cfab_dir, [{"id": "p1", "path": str(home / "a" / "p1")}])
        before = projects_file.read_bytes()

        try:
            _migrate(cfab_dir)
        except Exception:
            pass

        assert projects_file.read_bytes() == before
        assert not _marker_file(cfab_dir).exists()


@pytest.fixture
def cli_store(cfab_dir: Path, home: Path) -> Path:
    _mkdirs(home / "a" / "p1")
    write_projects(cfab_dir, [{"id": "p1", "path": str(home / "a" / "p1")}])
    return cfab_dir


class TestCliWiring:
    def test_R6_T27_default_invocation_migrates_before_the_verb(self, cli_store: Path, home: Path) -> None:
        result = invoke(cli_store, ["list", "projects"])

        assert _projects(cli_store)["p1"]["path"] == "p1"
        assert _marker_file(cli_store).exists()
        p1 = next(p for p in _stdout_envelope(result)["data"] if p["id"] == "p1")
        assert p1["path"] == str(home / "a" / "p1")

    def test_R6_T28_auto_migrate_false_disables_migration(self, cli_store: Path, tmp_path: Path) -> None:
        before = tree_bytes(cli_store)

        invoke(cli_store, ["list", "projects"], auto_migrate=False)

        assert tree_bytes(cli_store) == before
        assert not _marker_file(cli_store).exists()
        assert not local_config_file(tmp_path).exists()

    def test_R6_T29_migration_failure_is_swallowed(self, cfab_dir: Path) -> None:
        (cfab_dir / "knowledge").mkdir()
        (cfab_dir / "knowledge" / "projects.json").write_text("{not json")

        result = invoke(cfab_dir, ["store", "status"])

        assert result.exit_code == 0
        payload = _stdout_envelope(result)
        assert payload["ok"] is True and payload["verb"] == "store status"
        assert not _marker_file(cfab_dir).exists()

    def test_R6_T30_migration_writes_nothing_to_stdout(self, cfab_dir: Path, home: Path) -> None:
        init_git_repo(home / "a" / "p1", origin="https://alice:s3cr3tT0ken@host.example/org/x.git")
        write_projects(cfab_dir, [{"id": "p1", "path": str(home / "a" / "p1")}])

        result = invoke(cfab_dir, ["store", "status"])

        stdout = result.stdout.strip()
        assert stdout.startswith("{") and stdout.endswith("}")
        assert json.loads(stdout)["verb"] == "store status"
        assert _marker_file(cfab_dir).exists()


def _copy_store(source: Path, target: Path) -> Path:
    target.mkdir()
    for part in ("knowledge", "planning"):
        if (source / part).exists():
            shutil.copytree(source / part, target / part)
    return target


class TestBranchCopies:
    def test_R6_T31_copied_migrated_store_resolves_without_migrating(
        self, cfab_dir: Path, home: Path, tmp_path: Path
    ) -> None:
        _mkdirs(home / "a" / "shared", home / "b" / "shared", cfab_dir / "planning")
        write_projects(cfab_dir, [
            {"id": "p1", "path": str(home / "a" / "shared")},
            {"id": "p2", "path": str(home / "b" / "shared")},
        ])
        _migrate(cfab_dir)
        store_b = _copy_store(cfab_dir, tmp_path / "storeB")
        projects_b = (store_b / "knowledge" / "projects.json").read_bytes()
        marker_b = _marker_file(store_b).read_bytes()

        for pid in ("p1", "p2"):
            from_a = _stdout_envelope(invoke(cfab_dir, ["project", "path", pid]))["data"]["path"]
            from_b = _stdout_envelope(invoke(store_b, ["project", "path", pid]))["data"]["path"]
            assert from_a == from_b
        assert _stdout_envelope(invoke(store_b, ["project", "path", "p1"]))["data"]["path"] == str(home / "a" / "shared")
        assert _stdout_envelope(invoke(store_b, ["project", "path", "p2"]))["data"]["path"] == str(home / "b" / "shared")
        assert (store_b / "knowledge" / "projects.json").read_bytes() == projects_b
        assert _marker_file(store_b).read_bytes() == marker_b

    def test_R6_T32_copied_unmigrated_store_uses_legacy_fallback(
        self, cli_store: Path, home: Path, tmp_path: Path
    ) -> None:
        store_b = _copy_store(cli_store, tmp_path / "storeB")
        data = _stdout_envelope(invoke(store_b, ["project", "path", "p1"], auto_migrate=False))["data"]
        assert data["path"] == str(home / "a" / "p1")
        assert data["source"] == "legacy_absolute"

    def test_R6_T33_copied_unmigrated_store_migrates_lazily_on_its_own(
        self, cli_store: Path, home: Path, tmp_path: Path
    ) -> None:
        store_b = _copy_store(cli_store, tmp_path / "storeB")

        data = _stdout_envelope(invoke(store_b, ["project", "path", "p1"]))["data"]

        assert _marker(store_b)["legacy_roots"] == {"p1": str(home / "a" / "p1")}
        assert _projects(cli_store)["p1"]["path"] == str(home / "a" / "p1")
        assert not _marker_file(cli_store).exists()
        assert data["path"] == str(home / "a" / "p1")


class TestStoreMigrateVerb:
    @pytest.fixture
    def verb_store(self, cfab_dir: Path, home: Path) -> Path:
        _mkdirs(home / "a" / "p1")
        write_projects(cfab_dir, [
            {"id": "p1", "path": str(home / "a" / "p1")},
            {"id": "p3", "path": str(home / "gone" / "p3")},
        ])
        return cfab_dir

    def test_R6_T34_store_migrate_emits_result_as_post_cascade(self, verb_store: Path, home: Path) -> None:
        result = invoke(verb_store, ["store", "migrate"], auto_migrate=False)
        payload = _stdout_envelope(result)

        assert result.exit_code == 0 and payload["ok"] is True
        cascade = payload["post_cascade"]
        assert cascade["legacy_roots"] == {"p1": str(home / "a" / "p1"), "p3": str(home / "gone" / "p3")}
        assert cascade["overrides_written"] == []
        assert cascade["missing_locally"] == ["p3"]
        marker = _marker(verb_store)
        for key in ("legacy_roots", "overrides_written", "missing_locally"):
            assert cascade[key] == marker[key]

    def test_R6_T35_store_migrate_on_migrated_store_is_a_no_op(self, verb_store: Path, tmp_path: Path) -> None:
        invoke(verb_store, ["store", "migrate"], auto_migrate=False)
        watched = [
            verb_store / "knowledge" / "projects.json",
            _marker_file(verb_store),
            local_config_file(tmp_path),
        ]
        before = [p.read_bytes() for p in watched]

        result = invoke(verb_store, ["store", "migrate"], auto_migrate=False)

        assert result.exit_code == 0 and _stdout_envelope(result)["ok"] is True
        assert [p.read_bytes() for p in watched] == before

    def test_store_migrate_failure_is_an_error_envelope(self, cfab_dir: Path) -> None:
        (cfab_dir / "knowledge").mkdir()
        (cfab_dir / "knowledge" / "projects.json").write_text("{not json")

        result = invoke(cfab_dir, ["store", "migrate"], auto_migrate=False)

        payload = _stdout_envelope(result)
        assert result.exit_code == 2 and payload["ok"] is False
        assert payload["verb"] == "store migrate"


class TestMigrationEdges:
    def test_project_directly_under_home_seeds_the_home_root(
        self, cfab_dir: Path, home: Path, tmp_path: Path
    ) -> None:
        _mkdirs(home / "p1")
        write_projects(cfab_dir, [{"id": "p1", "path": str(home / "p1")}])
        _migrate(cfab_dir)
        assert _local(tmp_path)["project_roots"] == ["~"]
        assert _resolve(cfab_dir, "p1")["path"] == str(home / "p1")

    def test_unreadable_marker_still_counts_as_migrated(self, cfab_dir: Path) -> None:
        projects_file = write_projects(cfab_dir, [{"id": "p9", "path": "/opt/legacy/p9"}])
        _marker_file(cfab_dir).write_text("{bad")
        before = projects_file.read_bytes()

        result = _migrate(cfab_dir)

        assert result.status == "already_migrated" and result.legacy_roots == {}
        assert projects_file.read_bytes() == before

    def test_existing_config_untouched_when_no_project_is_present(
        self, cfab_dir: Path, home: Path, tmp_path: Path
    ) -> None:
        cfg = write_local_config(tmp_path, [str(tmp_path / "rootA")])
        before = cfg.read_bytes()
        write_projects(cfab_dir, [{"id": "p1", "path": str(home / "gone" / "p1")}])

        _migrate(cfab_dir)

        assert cfg.read_bytes() == before
        assert _marker(cfab_dir)["missing_locally"] == ["p1"]

    def test_registry_without_projects_list_is_refused(self, cfab_dir: Path) -> None:
        from cfab_cli.engine.path_migration import PathMigrationError

        write_json(cfab_dir / "knowledge" / "projects.json", {"projects": {"p1": {}}})
        with pytest.raises(PathMigrationError):
            _migrate(cfab_dir)
        assert not _marker_file(cfab_dir).exists()

    def test_non_object_entries_are_left_alone(self, cfab_dir: Path, home: Path) -> None:
        _mkdirs(home / "a" / "p1")
        write_json(cfab_dir / "knowledge" / "projects.json", {
            "projects": ["stray", {"id": "p1", "path": str(home / "a" / "p1")}],
        })
        _migrate(cfab_dir)
        data = json.loads((cfab_dir / "knowledge" / "projects.json").read_text())
        assert data["projects"][0] == "stray"
        assert data["projects"][1]["path"] == "p1"

    def test_concurrent_migration_seen_under_the_lock_is_not_repeated(
        self, cli_store: Path, home: Path
    ) -> None:
        import threading
        import time

        from cfab_cli.engine.transaction import advisory_lock

        projects_file = cli_store / "knowledge" / "projects.json"
        before = projects_file.read_bytes()
        outcome: list = []
        with advisory_lock(projects_file):
            worker = threading.Thread(target=lambda: outcome.append(_migrate(cli_store)))
            worker.start()
            time.sleep(0.2)
            write_json(_marker_file(cli_store), {"version": 1, "legacy_roots": {"p1": "x"}})
        worker.join(timeout=5)

        assert outcome[0].status == "already_migrated"
        assert outcome[0].legacy_roots == {"p1": "x"}
        assert projects_file.read_bytes() == before
