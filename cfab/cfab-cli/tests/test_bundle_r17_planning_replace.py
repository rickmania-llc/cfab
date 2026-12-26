"""The planning phase of import apply, the planning round trip and a full-backup restore."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path

import pytest

from tests.bundle_support import (  # noqa: F401
    apply, build_keyword_index, clean_bundle_env, export_bundle, post_cascade, project_dir, put_text, read_zip,
    search_hits, seed_epics, seed_integration, seed_planning, seed_store, tree_bytes, zip_manifest,
)


@pytest.fixture
def source(tmp_path: Path) -> Path:
    root = tmp_path / "source"
    root.mkdir()
    return root


def _planning_bundle(source: Path, tmp_path: Path, projects=("alpha",)) -> Path:
    seed_store(source, {p: {} for p in projects})
    seed_epics(source, [{"slug": "e1", "name": "E1", "status": "active", "updated_at": "2026-01-01T00:00:00Z"},
                        {"slug": "e2", "name": "E2", "status": "active", "updated_at": "2026-02-01T00:00:00Z"}])
    return export_bundle(source, tmp_path / "b.zip", list(projects) or None, planning=True)


def _recipient(cfab_dir: Path) -> None:
    seed_store(cfab_dir, {"alpha": {}})
    seed_epics(cfab_dir, [{"slug": "e1", "name": "E1", "status": "active"},
                            {"slug": "local-only", "name": "Local", "status": "active"}])


def _sha_walk(root: Path) -> dict:
    return {rel: {"sha256": hashlib.sha256(data).hexdigest(), "size": len(data)} for rel, data in tree_bytes(root).items()}


def test_R20_T1_fr17_replace_leaves_exactly_the_bundle_planning(source, cfab_dir, tmp_path):
    bundle_path = _planning_bundle(source, tmp_path)
    _recipient(cfab_dir)
    cascade = post_cascade(apply(cfab_dir, bundle_path, "--decisions", '{"planning": "replace"}'))
    table = {n[len("planning/"):]: v for n, v in zip_manifest(bundle_path)["files"].items() if n.startswith("planning/")}
    assert _sha_walk(cfab_dir / "planning") == table
    assert not (cfab_dir / "planning" / "epics" / "local-only").exists()
    assert cascade["planning"] == "replaced"


def test_R20_T2_fr17_skip_leaves_planning_identical(source, cfab_dir, tmp_path):
    bundle_path = _planning_bundle(source, tmp_path)
    _recipient(cfab_dir)
    before = tree_bytes(cfab_dir / "planning")
    cascade = post_cascade(apply(cfab_dir, bundle_path, "--decisions", '{"planning": "skip"}'))
    assert tree_bytes(cfab_dir / "planning") == before
    assert cascade["planning"] == "skipped"


def _document_rows(cfab_dir: Path) -> list:
    with sqlite3.connect(cfab_dir / "knowledge.db") as conn:
        return sorted(conn.execute("SELECT * FROM documents").fetchall(), key=repr)


def test_R20_T3_fr17_planning_replace_changes_no_document_row(source, cfab_dir, tmp_path):
    bundle_path = _planning_bundle(source, tmp_path, projects=())
    _recipient(cfab_dir)
    build_keyword_index(cfab_dir)
    before = _document_rows(cfab_dir)
    assert apply(cfab_dir, bundle_path, "--replace-all").exit_code == 0
    assert _document_rows(cfab_dir) == before


def test_R20_T4_fr14_planning_only_apply_advances_generation(source, cfab_dir, tmp_path):
    from cfab_cli import manifest

    bundle_path = _planning_bundle(source, tmp_path, projects=())
    _recipient(cfab_dir)
    generation = (manifest.read_manifest(cfab_dir) or {}).get("generation", 0)
    assert apply(cfab_dir, bundle_path, "--replace-all").exit_code == 0
    assert manifest.read_manifest(cfab_dir)["generation"] > generation


def test_R20_T5_fr15_planning_replace_hints_fts_only_rebuild(source, cfab_dir, tmp_path):
    bundle_path = _planning_bundle(source, tmp_path, projects=())
    _recipient(cfab_dir)
    cascade = post_cascade(apply(cfab_dir, bundle_path, "--replace-all"))
    assert "cfab rebuild --fts-only" in cascade["hint"]
    assert cascade["embeddings_dirty"] == 0 and cascade["unresolved_locally"] == []


def test_R20_T6_fr15_planning_is_null_without_planning(source, cfab_dir, tmp_path):
    seed_store(source, {"alpha": {}})
    seed_store(cfab_dir, {})
    bundle_path = export_bundle(source, tmp_path / "k.zip", ["alpha"])
    assert post_cascade(apply(cfab_dir, bundle_path, "--replace-all"))["planning"] is None


def test_R20_T7_fr17_planning_round_trips_byte_for_byte(source, cfab_dir, tmp_path):
    seed_store(source, {"alpha": {}})
    seed_planning(source)
    seed_store(cfab_dir, {})
    seed_epics(cfab_dir, [{"slug": "other", "name": "Other", "status": "active"}])
    bundle_path = export_bundle(source, tmp_path / "rt.zip", None, planning=True)
    assert apply(cfab_dir, bundle_path, "--decisions", '{"planning": "replace"}').exit_code == 0
    expected = {rel: data for rel, data in tree_bytes(source / "planning").items() if not rel.endswith(".lock")}
    assert tree_bytes(cfab_dir / "planning") == expected


@pytest.fixture
def restored(cfab_dir: Path, tmp_path: Path):
    """Back up a store, change it afterwards, and restore the backup with --replace-all."""
    seed_store(cfab_dir, {"alpha": {"overview": "original-term\n"}, "beta": {}})
    seed_integration(cfab_dir, "alpha-beta", ["alpha", "beta"])
    seed_epics(cfab_dir, [{"slug": "e1", "name": "E1", "status": "active"}])
    backup = tmp_path / "backup.zip"
    from tests.bundle_support import export

    assert export(cfab_dir, backup, "--all-projects", "--include-planning").exit_code == 0
    put_text(project_dir(cfab_dir, "alpha") / "overview.md", "changed-term\n")
    registry_file = cfab_dir / "knowledge" / "projects.json"
    registry = json.loads(registry_file.read_text())
    registry["projects"].append({"id": "zeta", "path": "zeta-repo"})
    registry_file.write_text(json.dumps(registry, indent=2))
    put_text(project_dir(cfab_dir, "zeta") / "overview.md", "# zeta\n")
    seed_integration(cfab_dir, "zeta-alpha", ["zeta", "alpha"])
    epics_file = cfab_dir / "planning" / "epics.json"
    epics = json.loads(epics_file.read_text())
    epics["epics"].append({"slug": "late-epic", "name": "Late", "status": "active"})
    epics_file.write_text(json.dumps(epics, indent=2))
    put_text(cfab_dir / "planning" / "epics" / "late-epic" / "epic.json", '{"slug": "late-epic"}\n')
    build_keyword_index(cfab_dir)
    result = apply(cfab_dir, backup, "--replace-all")
    assert result.exit_code == 0, result.stdout
    return backup, post_cascade(result)


def test_R20_T8_fr17_restore_brings_the_reindexed_project_back(cfab_dir, restored):
    backup, cascade = restored
    prefix = "projects/alpha/knowledge/"
    expected = {n[len(prefix):]: d for n, d in read_zip(backup).items() if n.startswith(prefix)}
    assert tree_bytes(project_dir(cfab_dir, "alpha")) == expected
    assert cascade["statuses"]["alpha"] == "replaced"


def test_R20_T9_fr17_restore_keeps_later_project_and_integration(cfab_dir, restored):
    registry = {p["id"] for p in json.loads((cfab_dir / "knowledge" / "projects.json").read_text())["projects"]}
    assert "zeta" in registry and (project_dir(cfab_dir, "zeta") / "overview.md").exists()
    assert (cfab_dir / "knowledge" / "integrations" / "zeta-alpha.md").exists()
    index = json.loads((cfab_dir / "knowledge" / "integrations" / "index.json").read_text())["integrations"]
    assert "zeta-alpha" in [i["id"] for i in index]


def test_R20_T10_fr17_restore_removes_a_later_epic(cfab_dir, restored):
    assert not (cfab_dir / "planning" / "epics" / "late-epic").exists()
    slugs = [e["slug"] for e in json.loads((cfab_dir / "planning" / "epics.json").read_text())["epics"]]
    assert "late-epic" not in slugs


def test_R20_T11_fr17_restore_reports_untouched_projects_unchanged(cfab_dir, restored):
    assert restored[1]["statuses"]["beta"] == "unchanged"


def test_R20_T12_fr17_search_reflects_the_restored_project(cfab_dir, restored):
    assert [h for h in search_hits(cfab_dir, "original-term") if h["project_id"] == "alpha"]
    # Keyword search ORs the words of a hyphenated query, so the restored "original-term" still matches "term".
    assert search_hits(cfab_dir, "changed") == []
