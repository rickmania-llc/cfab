"""migrate-paths scope: the path walker and its hard exclusions."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.conftest import write_json
from tests.paths_support import (
    PROSE_HOME,
    MERIDIAN_TOKEN,
    envelope,
    epic_dir,
    feature_dir,
    invoke,
    knowledge_project_dir,
    marker_file,
    put,
    seed_prose_base,
)


@pytest.fixture
def prose_store(cfab_dir: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("HOME", PROSE_HOME)
    seed_prose_base(cfab_dir)
    return cfab_dir


def _dry_then_apply(store: Path) -> tuple[dict, dict]:
    dry = envelope(invoke(store, ["migrate-paths"]))
    applied = envelope(invoke(store, ["migrate-paths", "--apply"]))
    assert dry["ok"] is True and applied["ok"] is True, (dry, applied)
    return dry["data"], applied["post_cascade"]


def _assert_excluded(store: Path, planted: Path) -> None:
    before = planted.read_bytes()
    dry, applied = _dry_then_apply(store)
    assert dry["rewrites_total"] == 0
    assert dry["residue_count"] == 0
    assert planted.read_bytes() == before
    assert str(planted) not in applied["files_touched"]


class TestHardExclusions:
    def test_R10_T1_factory_runs_files_are_excluded(self, prose_store: Path) -> None:
        planted = put(feature_dir(prose_store) / "factory-runs" / "r1" / "qc-report.md", f"{MERIDIAN_TOKEN}\n")
        _assert_excluded(prose_store, planted)

    def test_R10_T2_store_factory_dir_is_excluded(self, prose_store: Path) -> None:
        planted = put(prose_store / "factory" / "runs" / "r1" / "progress.md", f"{MERIDIAN_TOKEN}\n")
        _assert_excluded(prose_store, planted)

    def test_R10_T3_store_trees_dir_is_excluded(self, prose_store: Path) -> None:
        planted = put(prose_store / "trees" / "meridian-sync-1234" / "README.md", f"{MERIDIAN_TOKEN}\n")
        _assert_excluded(prose_store, planted)

    def test_R10_T4_reindex_journal_is_excluded(self, prose_store: Path) -> None:
        planted = put(prose_store / "reindex-journal" / "m1.json", json.dumps(MERIDIAN_TOKEN))
        _assert_excluded(prose_store, planted)

    def test_R10_T5_projects_json_is_never_rewritten(self, cfab_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("HOME", PROSE_HOME)
        seed_prose_base(cfab_dir)
        projects_file = cfab_dir / "knowledge" / "projects.json"
        data = json.loads(projects_file.read_text())
        data["projects"][0]["note"] = MERIDIAN_TOKEN
        write_json(projects_file, data)
        _assert_excluded(cfab_dir, projects_file)

    def test_R10_T6_project_index_json_is_never_rewritten(self, prose_store: Path) -> None:
        index_file = knowledge_project_dir(prose_store) / "index.json"
        write_json(index_file, {"id": "meridian-sync", "description": f"see {MERIDIAN_TOKEN}"})
        _assert_excluded(prose_store, index_file)

    def test_R10_T7_marker_is_never_rewritten(self, prose_store: Path) -> None:
        _assert_excluded(prose_store, marker_file(prose_store))

    def test_R10_T8_candidates_json_is_untouched(self, prose_store: Path) -> None:
        planted = knowledge_project_dir(prose_store) / "systems" / "CANDIDATES.json"
        write_json(planted, {"candidates": [{"path": MERIDIAN_TOKEN}]})
        _assert_excluded(prose_store, planted)

    def test_R10_T9_candidates_markdown_is_untouched(self, prose_store: Path) -> None:
        planted = put(knowledge_project_dir(prose_store) / "systems" / "CANDIDATES.md", f"{MERIDIAN_TOKEN}\n")
        _assert_excluded(prose_store, planted)

    def test_R10_T10_integrations_index_json_is_never_rewritten(self, prose_store: Path) -> None:
        planted = prose_store / "knowledge" / "integrations" / "index.json"
        write_json(planted, {"integrations": [{"id": "x", "description": MERIDIAN_TOKEN}]})
        _assert_excluded(prose_store, planted)

    def test_R10_T11_epic_json_is_out_of_scope(self, prose_store: Path) -> None:
        planted = epic_dir(prose_store) / "epic.json"
        write_json(planted, {"slug": "e1", "description": MERIDIAN_TOKEN})
        _assert_excluded(prose_store, planted)

    def test_R10_T12_unlisted_planning_markdown_is_out_of_scope(self, prose_store: Path) -> None:
        planted = put(feature_dir(prose_store) / "notes.md", f"{MERIDIAN_TOKEN}\n")
        _assert_excluded(prose_store, planted)

    def test_R10_T13_manifest_json_is_never_rewritten(self, prose_store: Path) -> None:
        manifest = prose_store / "manifest.json"
        write_json(manifest, {
            "store_schema_version": 1, "cli_version": "0.1.0", "active_branch": "main",
            "generation": 1, "note": MERIDIAN_TOKEN,
        })
        payload = envelope(invoke(prose_store, ["migrate-paths", "--apply"]))
        assert payload["post_cascade"]["rewrites_total"] == 0
        assert MERIDIAN_TOKEN in manifest.read_text()


def test_R10_T14_name_merely_containing_factory_runs_is_in_scope(prose_store: Path) -> None:
    frd = put(epic_dir(prose_store) / "features" / "factory-runs-ui" / "frd.md", f"{MERIDIAN_TOKEN}\n")
    dry, _ = _dry_then_apply(prose_store)
    assert dry["rewrites_total"] == 1
    assert dry["by_file_type"] == {"frd": 1}
    assert "meridian-sync:src/a.py" in frd.read_text()


class TestWalkerUnit:
    @pytest.mark.parametrize("rel, excluded", [
        ("", True),
        ("planning/epics/e1/features/f1/factory-runs/r1/x.md", True),
        ("knowledge/factory-runs/x.md", True),
        ("factory/runs/r1/progress.md", True),
        ("trees/meridian-sync-1/README.md", True),
        ("reindex-journal/m1.json", True),
        ("knowledge/reindex-journal/x.md", True),
        ("knowledge.db", True),
        ("embeddings.npz", True),
        ("manifest.json", True),
        ("knowledge/projects.json", True),
        ("knowledge/projects/p/index.json", True),
        ("knowledge/.path-migration.json", True),
        ("knowledge/projects/p/systems/CANDIDATES-old.md", True),
        ("planning/epics/e1/features/factory-runs-ui/frd.md", False),
        ("knowledge/projects/p/systems/auth.md", False),
    ])
    def test_is_hard_excluded(self, rel: str, excluded: bool) -> None:
        from cfab_cli.engine.prose_paths import is_hard_excluded

        assert is_hard_excluded(rel) is excluded

    def test_walker_assigns_entities_and_lock_files(self, cfab_dir: Path) -> None:
        from cfab_cli.engine.prose_paths import iter_scope

        knowledge = cfab_dir / "knowledge"
        put(knowledge / "projects" / "p" / "systems" / "auth.md", "x")
        put(knowledge / "integrations" / "slack.md", "x")
        put(knowledge / "README.md", "x")
        put(knowledge / "factory-runs" / "x.md", "x")
        e = cfab_dir / "planning" / "epics" / "e1"
        put(e / "description.md", "x")
        put(e / "quests" / "q1" / "shards" / "s1.md", "x")
        put(e / "features" / "f1" / "plans" / "p.md", "x")

        scoped = {s.rel: s for s in iter_scope(cfab_dir)}

        assert set(scoped) == {
            "knowledge/projects/p/systems/auth.md",
            "knowledge/integrations/slack.md",
            "knowledge/README.md",
            "planning/epics/e1/description.md",
            "planning/epics/e1/quests/q1/shards/s1.md",
            "planning/epics/e1/features/f1/plans/p.md",
        }
        assert scoped["knowledge/projects/p/systems/auth.md"].lock_files == (knowledge / "projects" / "p" / "index.json",)
        assert scoped["knowledge/integrations/slack.md"].lock_files == (knowledge / "integrations" / "index.json",)
        assert scoped["knowledge/README.md"].lock_files == ()
        assert scoped["planning/epics/e1/description.md"].lock_files == (e / "epic.json",)
        assert scoped["planning/epics/e1/quests/q1/shards/s1.md"].lock_files == (
            e / "epic.json", e / "quests" / "q1" / "quest.json",
        )
        assert scoped["planning/epics/e1/features/f1/plans/p.md"].entity == ("feature", "e1", "f1")
