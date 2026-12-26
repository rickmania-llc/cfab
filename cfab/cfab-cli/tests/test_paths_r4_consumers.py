"""Every path consumer resolves through the single resolver."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.conftest import write_json
from tests.paths_support import (
    build_keyword_index,
    envelope,
    init_git_repo,
    invoke,
    make_feature_with_project,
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
def roots_store(cfab_dir: Path, tmp_path: Path, home: Path) -> Path:
    write_projects(cfab_dir, [
        {"id": "p1", "path": "p1", "branch": "main"},
        {"id": "ghost", "path": "ghost", "branch": "main"},
    ])
    write_local_config(tmp_path, [str(tmp_path / "a")])
    (tmp_path / "a" / "p1").mkdir(parents=True)
    return cfab_dir


@pytest.fixture
def five_projects_store(cfab_dir: Path, tmp_path: Path) -> Path:
    ids = [f"p{i}" for i in range(1, 6)]
    write_projects(cfab_dir, [{"id": pid, "path": pid} for pid in ids])
    write_local_config(tmp_path, [str(tmp_path / "a")])
    for pid in ids:
        (tmp_path / "a" / pid).mkdir(parents=True)
    return cfab_dir


@pytest.fixture
def count_config_loads(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    from cfab_cli import local_config

    calls: list[int] = []
    real_load = local_config.load

    def _counting_load():
        calls.append(1)
        return real_load()

    monkeypatch.setattr(local_config, "load", _counting_load)
    return calls


def _by_id(entries: list[dict], key: str = "id") -> dict[str, dict]:
    return {e[key]: e for e in entries}


def _index_json(cfab_dir: Path, project_id: str, data: dict) -> None:
    write_json(cfab_dir / "knowledge" / "projects" / project_id / "index.json", data)


class _Recorder:
    def __init__(self, response: dict) -> None:
        self.calls: list[tuple] = []
        self.response = response

    def __call__(self, *args):
        self.calls.append(args)
        return dict(self.response)


class TestListAndShow:
    def test_R4_T1_list_projects_emits_resolved_path_folder_and_source(
        self, roots_store: Path, tmp_path: Path
    ) -> None:
        data = envelope(invoke(roots_store, ["list", "projects"]))["data"]
        p1 = _by_id(data)["p1"]
        assert p1["path"] == str(tmp_path / "a" / "p1")
        assert p1["folder"] == "p1"
        assert p1["path_source"] == f"root:{tmp_path / 'a'}"

    def test_R4_T2_list_projects_emits_null_path_when_unresolved(self, roots_store: Path) -> None:
        ghost = _by_id(envelope(invoke(roots_store, ["list", "projects"]))["data"])["ghost"]
        assert ghost["path"] is None
        assert ghost["folder"] == "ghost"
        assert ghost["path_source"] == "unresolved"

    def test_R4_T3_list_projects_loads_machine_config_once(
        self, five_projects_store: Path, count_config_loads: list[int]
    ) -> None:
        from cfab_cli.views.knowledge_reader import KnowledgeReader

        KnowledgeReader(knowledge_root=five_projects_store / "knowledge").list_projects()

        assert len(count_config_loads) == 1

    def test_R4_T4_index_status_ignores_stale_index_json_path(
        self, roots_store: Path, tmp_path: Path
    ) -> None:
        _index_json(roots_store, "p1", {
            "id": "p1", "name": "P1", "path": "/stale/old/p1", "components": [], "systems": [],
        })
        data = envelope(invoke(roots_store, ["show", "index-status", "p1"]))["data"]
        assert data["path"] == str(tmp_path / "a" / "p1")

    def test_R4_T5_get_project_carries_resolved_path_folder_and_source(
        self, roots_store: Path, tmp_path: Path
    ) -> None:
        from cfab_cli.views.knowledge_reader import KnowledgeReader

        _index_json(roots_store, "p1", {
            "id": "p1", "name": "P1", "path": "/stale/old/p1", "components": [], "systems": [],
        })
        project = KnowledgeReader(knowledge_root=roots_store / "knowledge").get_project("p1")

        assert project.path == str(tmp_path / "a" / "p1")
        assert project.folder == "p1"
        assert project.path_source == f"root:{tmp_path / 'a'}"

    def test_R4_T6_unresolved_index_status_path_is_null_not_stale(self, roots_store: Path) -> None:
        _index_json(roots_store, "ghost", {
            "id": "ghost", "name": "Ghost", "path": "/stale/ghost", "components": [], "systems": [],
        })
        payload = envelope(invoke(roots_store, ["show", "index-status", "ghost"]))
        assert payload["ok"] is True
        assert payload["data"]["path"] is None

    def test_get_project_unregistered_in_projects_json_is_unresolved(self, roots_store: Path) -> None:
        from cfab_cli.views.knowledge_reader import KnowledgeReader

        _index_json(roots_store, "orphan", {"id": "orphan", "name": "O", "path": "/stale/o"})
        project = KnowledgeReader(knowledge_root=roots_store / "knowledge").get_project("orphan")

        assert project.path is None
        assert project.path_source == "unresolved"


class TestProjectPathVerb:
    def test_R4_T7_bare_project_path_emits_resolver_shape(self, roots_store: Path, tmp_path: Path) -> None:
        data = envelope(invoke(roots_store, ["project", "path", "p1"]))["data"]
        assert data == {
            "project_id": "p1",
            "path": str(tmp_path / "a" / "p1"),
            "branch": "main",
            "exists": True,
            "folder": "p1",
            "source": f"root:{tmp_path / 'a'}",
        }

    def test_R4_T8_unresolved_project_path_succeeds_with_null_path(self, roots_store: Path) -> None:
        result = invoke(roots_store, ["project", "path", "ghost"])
        payload = envelope(result)
        assert result.exit_code == 0 and payload["ok"] is True
        data = payload["data"]
        assert data["path"] is None
        assert data["exists"] is False
        assert data["source"] == "unresolved"
        assert data["folder"] == "ghost"

    def test_R4_T9_source_on_unresolved_project_returns_null_path(self, roots_store: Path) -> None:
        result = invoke(roots_store, ["project", "path", "ghost", "--source", "/src/api"])
        payload = envelope(result)
        assert result.exit_code == 0 and payload["ok"] is True
        assert payload["data"]["path"] is None
        assert payload["data"]["exists"] is False
        assert payload["data"]["source_path"] == "src/api"

    def test_R4_T10_source_joins_onto_resolved_root(self, roots_store: Path, tmp_path: Path) -> None:
        (tmp_path / "a" / "p1" / "src" / "api").mkdir(parents=True)
        data = envelope(invoke(roots_store, ["project", "path", "p1", "--source", "src/api"]))["data"]
        assert data["path"] == str(tmp_path / "a" / "p1" / "src" / "api")
        assert data["exists"] is True
        assert data["source_path"] == "src/api"


class TestSearchAndFreshness:
    def test_R4_T11_search_hit_on_unresolved_project_has_null_project_path(self, roots_store: Path) -> None:
        systems = roots_store / "knowledge" / "projects" / "ghost" / "systems"
        systems.mkdir(parents=True)
        (systems / "widgets.md").write_text("# Widgets\nHandles widgetry.")
        build_keyword_index(roots_store)

        results = envelope(invoke(roots_store, ["search", "widgetry"]))["results"]
        ghost_hits = [r for r in results if r["project_id"] == "ghost"]
        assert ghost_hits and all(r["project_path"] is None for r in ghost_hits)

    def test_R4_T12_project_freshness_passes_resolved_path_to_git(
        self, roots_store: Path, tmp_path: Path
    ) -> None:
        from cfab_cli.views.freshness import compute_all_freshness

        write_projects(roots_store, [
            {"id": "p1", "path": "p1", "branch": "main", "git_commit": "abc123"},
            {"id": "ghost", "path": "ghost", "branch": "main"},
        ])
        recorder = _Recorder({"current_commit": "abc123", "commits_behind": 0, "error": None})

        results = _by_id(
            [r.__dict__ for r in compute_all_freshness(roots_store / "knowledge", git_runner=recorder)],
            key="project_id",
        )

        assert recorder.calls == [(str(tmp_path / "a" / "p1"), "abc123")]
        assert results["p1"]["path"] == str(tmp_path / "a" / "p1")
        assert results["p1"]["exists"] is True
        assert results["p1"]["status"] == "up-to-date"

    def test_R4_T13_unresolved_freshness_is_missing_repo_without_git(self, roots_store: Path) -> None:
        from cfab_cli.views.freshness import compute_all_freshness

        write_projects(roots_store, [
            {"id": "p1", "path": "p1", "branch": "main", "git_commit": "abc123"},
            {"id": "ghost", "path": "ghost", "branch": "main", "git_commit": "def456"},
        ])
        recorder = _Recorder({"current_commit": "abc123", "commits_behind": 0, "error": None})

        results = {r.project_id: r for r in compute_all_freshness(roots_store / "knowledge", git_runner=recorder)}

        assert results["ghost"].status == "missing-repo"
        assert results["ghost"].exists is False
        assert len(recorder.calls) == 1
        assert not any(call[0].endswith("ghost") for call in recorder.calls)

    def test_R4_T14_system_staleness_passes_resolved_path_to_git(
        self, roots_store: Path, tmp_path: Path
    ) -> None:
        from cfab_cli.views.freshness import compute_all_system_staleness

        _index_json(roots_store, "p1", {
            "id": "p1", "systems": [{"slug": "auth", "indexed": "abc123", "entry_points": ["src"]}],
        })
        recorder = _Recorder({"changed": [], "error": None})

        results = compute_all_system_staleness(roots_store / "knowledge", diff_runner=recorder)

        assert (str(tmp_path / "a" / "p1"), "abc123", ["src"]) in recorder.calls
        auth = next(r for r in results if (r.project_id, r.slug) == ("p1", "auth"))
        assert auth.status == "fresh"

    def test_R4_T15_unresolved_system_staleness_is_unknown_without_git(self, roots_store: Path) -> None:
        from cfab_cli.views.freshness import compute_all_system_staleness

        _index_json(roots_store, "ghost", {
            "id": "ghost", "systems": [{"slug": "core", "indexed": "def456", "entry_points": ["lib"]}],
        })
        recorder = _Recorder({"changed": [], "error": None})

        results = compute_all_system_staleness(roots_store / "knowledge", diff_runner=recorder)

        core = next(r for r in results if (r.project_id, r.slug) == ("ghost", "core"))
        assert core.status == "unknown"
        assert core.reason == "missing-repo"
        assert not any(call[0].endswith("ghost") for call in recorder.calls)

    def test_R4_T16_project_freshness_loads_machine_config_once(
        self, five_projects_store: Path, count_config_loads: list[int]
    ) -> None:
        from cfab_cli.views.freshness import compute_all_freshness

        recorder = _Recorder({"current_commit": "x", "commits_behind": 0, "error": None})
        compute_all_freshness(five_projects_store / "knowledge", git_runner=recorder)

        assert len(count_config_loads) == 1

    def test_system_staleness_skips_a_malformed_index_json(self, roots_store: Path) -> None:
        from cfab_cli.views.freshness import compute_all_system_staleness

        _index_json(roots_store, "p1", {
            "id": "p1", "systems": [{"slug": "auth", "indexed": "abc123", "entry_points": ["src"]}],
        })
        (roots_store / "knowledge" / "projects" / "ghost").mkdir(parents=True)
        (roots_store / "knowledge" / "projects" / "ghost" / "index.json").write_text("{bad")
        recorder = _Recorder({"changed": [], "error": None})

        results = compute_all_system_staleness(roots_store / "knowledge", diff_runner=recorder)

        assert [(r.project_id, r.slug) for r in results] == [("p1", "auth")]

    def test_freshness_on_missing_or_malformed_registry_is_empty(self, cfab_dir: Path) -> None:
        from cfab_cli.views.freshness import compute_all_freshness, compute_all_system_staleness

        knowledge = cfab_dir / "knowledge"
        assert compute_all_freshness(knowledge) == []
        assert compute_all_system_staleness(knowledge) == []
        knowledge.mkdir()
        (knowledge / "projects.json").write_text("{not json")
        assert compute_all_freshness(knowledge) == []
        assert compute_all_system_staleness(knowledge) == []


@pytest.fixture
def legacy_store(cfab_dir: Path, tmp_path: Path) -> Path:
    legacy = tmp_path / "legacy" / "p1"
    legacy.mkdir(parents=True)
    write_projects(cfab_dir, [{"id": "p1", "path": str(legacy), "branch": "main"}])
    project_dir = cfab_dir / "knowledge" / "projects" / "p1"
    write_json(project_dir / "index.json", {"id": "p1", "name": "P1", "path": str(legacy), "systems": []})
    (project_dir / "systems").mkdir(parents=True)
    (project_dir / "systems" / "auth.md").write_text("# Auth\nHandles authentication.")
    make_feature_with_project(cfab_dir, "p1")
    return cfab_dir


class TestLegacyStoreBeforeMigration:
    def test_R4_T17_project_path(self, legacy_store: Path, tmp_path: Path) -> None:
        data = envelope(invoke(legacy_store, ["project", "path", "p1"], auto_migrate=False))["data"]
        assert data["path"] == str(tmp_path / "legacy" / "p1")
        assert data["source"] == "legacy_absolute"
        assert data["exists"] is True

    def test_R4_T18_list_projects(self, legacy_store: Path, tmp_path: Path) -> None:
        data = envelope(invoke(legacy_store, ["list", "projects"], auto_migrate=False))["data"]
        p1 = _by_id(data)["p1"]
        assert p1["path"] == str(tmp_path / "legacy" / "p1")
        assert p1["folder"] == "p1"
        assert p1["path_source"] == "legacy_absolute"

    def test_R4_T19_show_index_status(self, legacy_store: Path, tmp_path: Path) -> None:
        data = envelope(invoke(legacy_store, ["show", "index-status", "p1"], auto_migrate=False))["data"]
        assert data["path"] == str(tmp_path / "legacy" / "p1")

    def test_R4_T20_search_project_path(self, legacy_store: Path, tmp_path: Path) -> None:
        build_keyword_index(legacy_store)
        results = envelope(invoke(legacy_store, ["search", "authentication"], auto_migrate=False))["results"]
        p1_hits = [r for r in results if r["project_id"] == "p1"]
        assert p1_hits and all(r["project_path"] == str(tmp_path / "legacy" / "p1") for r in p1_hits)

    def test_R4_T21_factory_bundle(self, legacy_store: Path, tmp_path: Path) -> None:
        data = envelope(invoke(
            legacy_store, ["context", "feature", "e1", "f1", "--for", "factory"], auto_migrate=False
        ))["data"]
        assert data["project_path"]["path"] == str(tmp_path / "legacy" / "p1")
        assert data["project_path"]["source"] == "legacy_absolute"

    def test_R4_T22_context_status_freshness(self, legacy_store: Path, tmp_path: Path) -> None:
        data = envelope(invoke(legacy_store, ["context", "status"], auto_migrate=False))["data"]
        p1 = _by_id(data["knowledge"]["projects"], key="project_id")["p1"]
        assert p1["path"] == str(tmp_path / "legacy" / "p1")
        assert p1["exists"] is True
        assert p1["status"] == "no-commit"

    def test_R4_T23_context_overview(self, legacy_store: Path, tmp_path: Path) -> None:
        data = envelope(invoke(legacy_store, ["context", "overview"], auto_migrate=False))["data"]
        p1 = _by_id(data["projects"])["p1"]
        assert p1["path"] == str(tmp_path / "legacy" / "p1")
        assert p1["freshness"]["path"] == str(tmp_path / "legacy" / "p1")


@pytest.fixture
def alt_clone_store(cfab_dir: Path, tmp_path: Path, home: Path) -> Path:
    (home / "p1").mkdir()
    head = init_git_repo(tmp_path / "alt" / "p1", commit=True)
    write_projects(cfab_dir, [{"id": "p1", "path": "p1", "branch": "main", "git_commit": head}])
    write_local_config(tmp_path, [str(tmp_path / "alt")])
    systems = cfab_dir / "knowledge" / "projects" / "p1" / "systems"
    systems.mkdir(parents=True)
    (systems / "auth.md").write_text("# Auth\nHandles authentication.")
    build_keyword_index(cfab_dir)
    make_feature_with_project(cfab_dir, "p1")
    return cfab_dir


class TestAlternateCloneScratchStore:
    def test_R4_T24_project_path(self, alt_clone_store: Path, tmp_path: Path) -> None:
        data = envelope(invoke(alt_clone_store, ["project", "path", "p1"]))["data"]
        assert data["path"] == str(tmp_path / "alt" / "p1")
        assert data["source"] == f"root:{tmp_path / 'alt'}"

    def test_R4_T25_search_project_path(self, alt_clone_store: Path, tmp_path: Path) -> None:
        results = envelope(invoke(alt_clone_store, ["search", "authentication"]))["results"]
        p1_hits = [r for r in results if r["project_id"] == "p1"]
        assert p1_hits and all(r["project_path"] == str(tmp_path / "alt" / "p1") for r in p1_hits)

    def test_R4_T26_factory_bundle(self, alt_clone_store: Path, tmp_path: Path) -> None:
        data = envelope(invoke(alt_clone_store, ["context", "feature", "e1", "f1", "--for", "factory"]))["data"]
        assert data["project_path"]["path"] == str(tmp_path / "alt" / "p1")

    def test_R4_T27_context_status_freshness(self, alt_clone_store: Path, tmp_path: Path) -> None:
        data = envelope(invoke(alt_clone_store, ["context", "status"]))["data"]
        p1 = _by_id(data["knowledge"]["projects"], key="project_id")["p1"]
        assert p1["path"] == str(tmp_path / "alt" / "p1")
        assert p1["exists"] is True
        assert p1["commits_behind"] == 0
        assert p1["status"] == "up-to-date"
