"""Planning export: the whole planning tree, verbatim."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from tests.bundle_support import (  # noqa: F401
    SHARD_TOKEN, clean_bundle_env, envelope, export, read_zip, seed_export_store, seed_integration,
    seed_planning, tree_bytes, write_json_file, zip_manifest,
)


@pytest.fixture
def store(cfab_dir: Path) -> Path:
    seed_export_store(cfab_dir)
    seed_planning(cfab_dir)
    return cfab_dir


@pytest.fixture
def out(tmp_path: Path) -> Path:
    (tmp_path / "out").mkdir()
    return tmp_path / "out" / "b.zip"


def _planning_entries(out: Path) -> dict:
    return {n: b for n, b in read_zip(out).items() if n.startswith("planning/")}


def test_R9_T1_fr10_planning_files_are_byte_identical(store: Path, out: Path):
    from cfab_cli.engine import bundle

    assert export(store, out, "--projects", "alpha", "--include-planning").exit_code == 0
    entries = read_zip(out)
    files, _ = bundle.walk_planning(store / "planning")
    assert files
    for rel in files:
        assert entries[f"planning/{rel}"] == (store / "planning" / rel).read_bytes()


def test_R9_T2_fr10_archived_epics_are_included(store: Path, out: Path):
    export(store, out, "--projects", "alpha", "--include-planning")
    assert "planning/epics/old/epic.json" in read_zip(out)


def test_R9_T3_fr10_factory_run_reports_are_included(store: Path, out: Path):
    export(store, out, "--projects", "alpha", "--include-planning")
    rel = "epics/e1/features/f1/factory-runs/run1/qc-report.md"
    assert read_zip(out)[f"planning/{rel}"] == (store / "planning" / rel).read_bytes()


def test_R9_T4_fr10_planning_absolute_path_is_never_rewritten(store: Path, out: Path):
    export(store, out, "--projects", "alpha", "--include-planning")
    rel = "epics/e1/quests/q1/shards/s1.md"
    data = read_zip(out)[f"planning/{rel}"]
    assert SHARD_TOKEN.encode() in data
    assert data == (store / "planning" / rel).read_bytes()


def test_R9_T5_fr10_manifest_planning_block(store: Path, out: Path):
    export(store, out, "--projects", "alpha", "--include-planning")
    planning = zip_manifest(out)["planning"]
    entries = _planning_entries(out)
    assert planning["epic_count"] == 2
    assert planning["latest_updated_at"] == "2026-03-01T00:00:00Z"
    assert planning["file_count"] == len(entries)
    assert planning["bytes"] == sum(len(b) for b in entries.values())


def test_R9_T6_fr10_every_planning_file_is_in_files_table(store: Path, out: Path):
    export(store, out, "--projects", "alpha", "--include-planning")
    files = zip_manifest(out)["files"]
    entries = _planning_entries(out)
    assert entries
    for name, data in entries.items():
        assert files[name] == {"sha256": hashlib.sha256(data).hexdigest(), "size": len(data)}


def test_R9_T7_fr10_planning_only_export(store: Path, out: Path):
    result = export(store, out, "--include-planning")
    assert result.exit_code == 0, result.stdout
    manifest = zip_manifest(out)
    assert manifest["content"] == ["planning"] and manifest["projects"] == []
    assert not [n for n in read_zip(out) if n.startswith("projects/")]
    entries = _planning_entries(out)
    assert envelope(result)["data"]["planning"] == {
        "epic_count": 2, "file_count": len(entries), "bytes": sum(len(b) for b in entries.values()),
    }


def test_R9_T8_fr10_knowledge_plus_planning_content(store: Path, out: Path):
    export(store, out, "--projects", "alpha", "--include-planning")
    assert zip_manifest(out)["content"] == ["knowledge", "planning"]


def test_R9_T9_fr10_planning_never_changes_projects_or_integrations(store: Path, out: Path):
    seed_integration(store, "alpha-beta", ["alpha", "beta"])
    without = envelope(export(store, out, "--projects", "alpha"))["data"]
    with_planning = envelope(export(store, out.with_name("c.zip"), "--projects", "alpha", "--include-planning"))["data"]
    assert [p["id"] for p in without["projects"]] == [p["id"] for p in with_planning["projects"]]
    assert without["integrations_included"] == with_planning["integrations_included"]


def test_R9_T10_fr10_export_with_planning_leaves_store_identical(store: Path, out: Path):
    before = tree_bytes(store)
    assert export(store, out, "--projects", "alpha", "--include-planning").exit_code == 0
    assert tree_bytes(store) == before


def test_R9_T11_fr10_planning_runtime_artifacts_are_skipped(store: Path, out: Path):
    result = export(store, out, "--include-planning")
    assert not [n for n in read_zip(out) if n.endswith(".lock")]
    assert {"path": "planning/epics/e1/features/f1/feature.json.lock", "reason": "runtime_artifact"} in \
        envelope(result)["data"]["skipped_files"]


def test_R9_T12_fr10_empty_epics_json_reports_zero_and_null(cfab_dir: Path, out: Path):
    write_json_file(cfab_dir / "planning" / "epics.json", {"version": "1.0", "epics": []})
    assert export(cfab_dir, out, "--include-planning").exit_code == 0
    planning = zip_manifest(out)["planning"]
    assert planning["epic_count"] == 0 and planning["latest_updated_at"] is None


def test_fr6_store_fingerprint_unchanged_with_all_projects_and_planning(store: Path, out: Path):
    before = tree_bytes(store)
    assert export(store, out, "--all-projects", "--include-planning").exit_code == 0
    assert tree_bytes(store) == before


def test_R9_T13_fr10_unsafe_slug_import_would_refuse_is_refused(store: Path, out: Path):
    write_json_file(store / "planning/epics/e1/features/f1/notes/feature.json", {"slug": "../x"})
    error = envelope(export(store, out, "--projects", "alpha", "--include-planning"))["error"]
    assert error["code"] == "VALIDATION_ERROR"
    assert error["details"] == {
        "path": "planning/epics/e1/features/f1/notes/feature.json", "slug": "../x", "rule": "unsafe_slug"}
    assert list(out.parent.iterdir()) == []
