"""The export verb: argument validation, output handling and the data envelope."""

from __future__ import annotations

import json
import re
import zipfile
from pathlib import Path

import pytest

from tests.bundle_support import (  # noqa: F401
    clean_bundle_env, envelope, export, invoke, project_dir, put_text, read_zip, seed_export_store,
    set_lock_timeout, tree_bytes, write_registry, zip_manifest,
)


@pytest.fixture
def store(cfab_dir: Path) -> Path:
    seed_export_store(cfab_dir)
    return cfab_dir


@pytest.fixture
def out(tmp_path: Path) -> Path:
    (tmp_path / "out").mkdir()
    return tmp_path / "out" / "b.zip"


def _assert_validation_error(result):
    assert result.exit_code == 1, result.stdout
    assert envelope(result)["error"]["code"] == "VALIDATION_ERROR"


def test_R8_T1_fr6_exporting_one_project_writes_bundle_and_data_envelope(store: Path, out: Path):
    result = export(store, out, "--projects", "alpha")
    assert result.exit_code == 0, result.stdout
    env = json.loads(result.stdout)
    assert env["ok"] is True and env["verb"] == "export" and "data" in env and "post_cascade" not in env
    names = set(read_zip(out))
    assert {"manifest.json", "projects/alpha/project.json", "projects/alpha/knowledge/overview.md",
            "projects/alpha/knowledge/index.json", "projects/alpha/knowledge/code-map/index.md"} <= names
    assert not [n for n in names if n.startswith("projects/beta/")]


def test_R8_T2_fr6_success_envelope_carries_every_field(store: Path, out: Path):
    data = envelope(export(store, out, "--projects", "alpha"))["data"]
    assert data["out"] == str(out)
    assert data["content"] == ["knowledge"]
    assert data["planning"] is None
    assert len(data["projects"]) == 1
    item = data["projects"][0]
    assert item["id"] == "alpha" and item["files"] == 3 and item["rewrites"] == 0
    assert re.fullmatch(r"sha256:[0-9a-f]{64}", item["content_hash"])
    for key in ("integrations_included", "integrations_excluded", "residue", "warnings"):
        assert data[key] == []
    assert data["rewrites_total"] == 0
    assert isinstance(data["skipped_files"], list)
    assert isinstance(data["bytes_uncompressed"], int) and data["bytes_uncompressed"] > 0
    assert data["encrypted"] is False and data["password"] is None


def test_R8_T3_fr6_data_envelope_helper(capsys):
    from cfab_cli import envelope as env

    with pytest.raises(SystemExit) as info:
        env.data("export", {"x": 1})
    assert info.value.code == 0
    assert json.loads(capsys.readouterr().out) == {"ok": True, "verb": "export", "data": {"x": 1}}


def test_R8_T4_fr6_export_leaves_store_byte_identical(store: Path, out: Path):
    before = tree_bytes(store)
    assert export(store, out, "--projects", "alpha").exit_code == 0
    assert tree_bytes(store) == before
    assert not list(store.rglob("*.lock"))
    assert not (store / ".import-staging").exists()


def test_R8_T5_fr6_nothing_selected_is_validation_error(store: Path, out: Path):
    _assert_validation_error(export(store, out))
    assert not out.exists() and list(out.parent.iterdir()) == []


def test_R8_T6_fr6_empty_projects_value_counts_as_nothing(store: Path, out: Path):
    _assert_validation_error(export(store, out, "--projects", ""))
    assert not out.exists()


def test_R8_T7_fr6_projects_with_all_projects_is_validation_error(store: Path, out: Path):
    _assert_validation_error(export(store, out, "--projects", "alpha", "--all-projects"))
    assert not out.exists()


def test_R8_T8_fr6_unknown_project_lists_available(store: Path, out: Path):
    result = export(store, out, "--projects", "alpha,ghost")
    _assert_validation_error(result)
    assert envelope(result)["error"]["details"]["available_projects"] == ["alpha", "beta"]
    assert not out.exists()


def test_R8_T9_fr6_unsafe_project_id_is_validation_error(store: Path, out: Path):
    _assert_validation_error(export(store, out, "--projects", "../evil"))
    assert not out.exists()


def test_R8_T10_fr6_unsafe_registry_id_fails_all_projects(store: Path, out: Path):
    registry = json.loads((store / "knowledge" / "projects.json").read_text())
    registry["projects"].append({"id": "bad/id", "path": "bad"})
    (store / "knowledge" / "projects.json").write_text(json.dumps(registry))
    result = export(store, out, "--all-projects")
    _assert_validation_error(result)
    assert "bad/id" in envelope(result)["error"]["message"]
    assert not out.exists()


def test_R8_T11_fr6_existing_out_without_force_is_refused(store: Path, out: Path):
    out.write_bytes(b"OLD")
    _assert_validation_error(export(store, out, "--projects", "alpha"))
    assert out.read_bytes() == b"OLD"


def test_R8_T12_fr6_force_replaces_existing_out(store: Path, out: Path):
    out.write_bytes(b"OLD")
    result = export(store, out, "--projects", "alpha", "--force")
    assert result.exit_code == 0, result.stdout
    assert [p["id"] for p in zip_manifest(out)["projects"]] == ["alpha"]


def test_R8_T13_fr6_missing_out_directory_is_not_created(store: Path, tmp_path: Path):
    _assert_validation_error(export(store, tmp_path / "nope" / "b.zip", "--projects", "alpha"))
    assert not (tmp_path / "nope").exists()


@pytest.mark.parametrize("inside", ["b.zip", "knowledge/b.zip"])
def test_R8_T14_fr6_out_inside_store_is_validation_error(store: Path, inside: str):
    before = tree_bytes(store)
    _assert_validation_error(export(store, store / inside, "--projects", "alpha"))
    assert tree_bytes(store) == before


def test_R8_T15_fr6_out_resolving_into_store_through_symlink_is_refused(store: Path, tmp_path: Path):
    (tmp_path / "into").symlink_to(store / "knowledge", target_is_directory=True)
    before = tree_bytes(store)
    _assert_validation_error(export(store, tmp_path / "into" / "b.zip", "--projects", "alpha"))
    assert tree_bytes(store) == before


def test_R8_T16_fr6_include_planning_without_epics_json_is_validation_error(store: Path, out: Path):
    _assert_validation_error(export(store, out, "--include-planning"))
    assert not out.exists()


def test_R8_T17_fr6_all_projects_includes_archived(store: Path, out: Path):
    data = envelope(export(store, out, "--all-projects"))["data"]
    assert [p["id"] for p in data["projects"]] == ["alpha", "beta"]
    names = read_zip(out)
    assert "projects/beta/project.json" in names and "projects/beta/knowledge/overview.md" in names


def test_R8_T18_fr6_project_without_knowledge_dir_exports_entry_only(store: Path, out: Path):
    registry = json.loads((store / "knowledge" / "projects.json").read_text())
    registry["projects"].append({"id": "gamma", "path": "gamma-repo"})
    (store / "knowledge" / "projects.json").write_text(json.dumps(registry))
    result = export(store, out, "--projects", "gamma")
    assert result.exit_code == 0, result.stdout
    names = read_zip(out)
    assert "projects/gamma/project.json" in names
    assert not [n for n in names if n.startswith("projects/gamma/knowledge/")]
    item = envelope(result)["data"]["projects"]
    assert len(item) == 1 and item[0]["id"] == "gamma" and item[0]["files"] == 0


def test_R8_T19_fr6_repeated_id_is_exported_once(store: Path, out: Path):
    result = export(store, out, "--projects", "alpha,alpha")
    assert result.exit_code == 0, result.stdout
    assert [p["id"] for p in envelope(result)["data"]["projects"]] == ["alpha"]
    assert [p["id"] for p in zip_manifest(out)["projects"]] == ["alpha"]


def test_R8_T20_fr6_failure_while_writing_leaves_nothing(store: Path, out: Path, monkeypatch):
    from cfab_cli.verbs import bundle_export

    real = bundle_export._write_entry
    calls = []

    def failing(zf, name, data):
        calls.append(name)
        if len(calls) > 1:
            raise OSError("disk full")
        return real(zf, name, data)

    monkeypatch.setattr(bundle_export, "_write_entry", failing)
    result = export(store, out, "--projects", "alpha")
    assert envelope(result)["ok"] is False
    assert not out.exists() and list(out.parent.iterdir()) == []


def test_R8_T21_fr6_skipped_paths_are_store_relative(store: Path, out: Path):
    skipped = envelope(export(store, out, "--projects", "alpha"))["data"]["skipped_files"]
    assert {"path": "knowledge/projects/alpha/systems/CANDIDATES.json", "reason": "not_allow_listed"} in skipped
    assert not [s for s in skipped if Path(s["path"]).is_absolute()]


def test_R8_T22_fr6_gate_released_when_export_ends(store: Path, out: Path):
    from cfab_cli.engine import store_gate

    assert export(store, out, "--projects", "alpha").exit_code == 0
    store_gate.acquire_exclusive(store, blocking=False).release()
    assert export(store, out.with_name("c.zip")).exit_code == 1
    store_gate.acquire_exclusive(store, blocking=False).release()


def test_R8_T23_fr6_export_times_out_on_exclusive_gate(store: Path, out: Path, monkeypatch):
    from cfab_cli.engine import store_gate

    set_lock_timeout(monkeypatch, 0.3)
    holder = store_gate.acquire_exclusive(store)
    try:
        result = export(store, out, "--projects", "alpha")
    finally:
        holder.release()
    assert result.exit_code == 4
    assert envelope(result)["error"]["code"] == "LOCK_TIMEOUT"
    assert not out.exists()


def test_fr6_output_is_a_deflated_zip(store: Path, out: Path):
    export(store, out, "--projects", "alpha")
    with zipfile.ZipFile(out) as zf:
        assert zf.testzip() is None
