"""Both bundle verbs migrate the store's project paths first, whatever auto_migrate says."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.bundle_support import (  # noqa: F401
    clean_bundle_env, envelope, export_bundle, invoke, project_dir, put_text, seed_epics, seed_store, tree_bytes,
    write_json_file,
)

MARKER = ".path-migration.json"


@pytest.fixture
def unmigrated(cfab_dir: Path) -> Path:
    write_json_file(cfab_dir / "knowledge" / "projects.json",
                    {"projects": [{"id": "alpha", "path": "/home/dev/src/alpha-repo"}]})
    put_text(project_dir(cfab_dir, "alpha") / "overview.md", "# Alpha\n")
    return cfab_dir


@pytest.fixture
def bundle_path(tmp_path: Path) -> Path:
    source = tmp_path / "source"
    source.mkdir()
    seed_store(source, {"alpha": {}})
    return export_bundle(source, tmp_path / "b.zip", ["alpha"])


def _fail_migration(monkeypatch, exc: Exception) -> None:
    from cfab_cli.engine import path_migration

    def boom(*args, **kwargs):
        raise exc

    monkeypatch.setattr(path_migration, "ensure_store_migrated", boom)


def _knowledge_and_planning(store: Path) -> dict:
    return {**tree_bytes(store / "knowledge"), **{f"p/{k}": v for k, v in tree_bytes(store / "planning").items()}}


def test_R17_T1_fr19_preview_migrates_unmigrated_store(unmigrated: Path, bundle_path: Path):
    result = invoke(unmigrated, ["import", str(bundle_path), "--preview"], auto_migrate=False)
    assert result.exit_code == 0, result.stdout
    assert (unmigrated / "knowledge" / MARKER).exists()


def test_R17_T2_fr19_export_migrates_unmigrated_store(unmigrated: Path, tmp_path: Path):
    out = tmp_path / "out" / "b.zip"
    out.parent.mkdir()
    result = invoke(unmigrated, ["export", "--projects", "alpha", "--out", str(out)], auto_migrate=False)
    assert result.exit_code == 0, result.stdout
    assert (unmigrated / "knowledge" / MARKER).exists()


def test_R17_T3_fr19_migration_failure_on_import_is_precondition_error(unmigrated, bundle_path, monkeypatch):
    _fail_migration(monkeypatch, RuntimeError("boom"))
    before = _knowledge_and_planning(unmigrated)
    result = invoke(unmigrated, ["import", str(bundle_path), "--preview"], auto_migrate=False)
    assert result.exit_code == 1
    env = json.loads(result.stdout)
    assert env["error"]["code"] == "PRECONDITION_ERROR"
    assert "cfab store migrate" in env["error"]["message"]
    assert "Traceback" not in result.stdout
    assert _knowledge_and_planning(unmigrated) == before


def test_R17_T4_fr19_migration_failure_on_export_writes_nothing(unmigrated, tmp_path, monkeypatch):
    _fail_migration(monkeypatch, RuntimeError("boom"))
    out = tmp_path / "out" / "b.zip"
    out.parent.mkdir()
    result = invoke(unmigrated, ["export", "--projects", "alpha", "--out", str(out)], auto_migrate=False)
    assert result.exit_code == 1
    error = envelope(result)["error"]
    assert error["code"] == "PRECONDITION_ERROR" and "cfab store migrate" in error["message"]
    assert not out.exists()


def test_R17_T5_fr19_any_migration_exception_maps_to_precondition(unmigrated, bundle_path, monkeypatch):
    _fail_migration(monkeypatch, OSError("disk"))
    result = invoke(unmigrated, ["import", str(bundle_path), "--preview"], auto_migrate=False)
    assert result.exit_code == 1
    error = envelope(result)["error"]
    assert error["code"] == "PRECONDITION_ERROR" and "cfab store migrate" in error["message"]


def test_R17_T6_fr19_store_without_projects_json_needs_no_migration(cfab_dir: Path, tmp_path: Path):
    seed_epics(cfab_dir, [{"slug": "e1", "name": "E1", "status": "active"}])
    out = tmp_path / "b.zip"
    result = invoke(cfab_dir, ["export", "--include-planning", "--out", str(out)], auto_migrate=False)
    assert result.exit_code == 0, result.stdout
