"""The bundle's registry entry and index.json carry no machine-local path."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.bundle_support import (  # noqa: F401
    clean_bundle_env, export, project_dir, put_text, read_zip, write_json_file, write_registry,
)

ENTRY = {"id": "alpha", "display_name": "Alpha", "path": "/home/dev/src/alpha-repo",
         "indexed_at": "2026-05-01T10:00:00Z", "git_commit": "abc123", "branch": "main",
         "git_remote": "git@example.com:o/alpha.git", "status": "active"}
INDEX = {"path": "/home/dev/src/alpha-repo", "files": [{"path": "src/main.py"}], "components": []}


def _seed(cfab_dir: Path, path: str = ENTRY["path"]) -> None:
    write_registry(cfab_dir, [{**ENTRY, "path": path}])
    write_json_file(project_dir(cfab_dir, "alpha") / "index.json", INDEX)
    put_text(project_dir(cfab_dir, "alpha") / "overview.md", "# Alpha\n")


def _export(cfab_dir: Path, tmp_path: Path) -> dict:
    out = tmp_path / "b.zip"
    result = export(cfab_dir, out, "--projects", "alpha")
    assert result.exit_code == 0, result.stdout
    return read_zip(out)


def test_R10_T1_fr7_bundle_project_json_holds_folder_name(cfab_dir: Path, tmp_path: Path):
    _seed(cfab_dir)
    assert json.loads(_export(cfab_dir, tmp_path)["projects/alpha/project.json"])["path"] == "alpha-repo"


def test_R10_T2_fr7_every_other_registry_field_is_kept(cfab_dir: Path, tmp_path: Path):
    _seed(cfab_dir)
    entry = json.loads(_export(cfab_dir, tmp_path)["projects/alpha/project.json"])
    assert entry == {**ENTRY, "path": "alpha-repo"}


def test_R10_T3_fr7_bundle_index_json_has_no_top_level_path(cfab_dir: Path, tmp_path: Path):
    _seed(cfab_dir)
    index = json.loads(_export(cfab_dir, tmp_path)["projects/alpha/knowledge/index.json"])
    assert "path" not in index
    assert list(index) == ["files", "components"]


def test_R10_T4_fr7_nested_path_key_is_kept(cfab_dir: Path, tmp_path: Path):
    _seed(cfab_dir)
    index = json.loads(_export(cfab_dir, tmp_path)["projects/alpha/knowledge/index.json"])
    assert index["files"][0] == {"path": "src/main.py"}


@pytest.mark.parametrize("stored", ["alpha-repo", "~/src/alpha-repo"])
def test_R10_T5_fr7_portable_or_tilde_path_becomes_folder_name(cfab_dir: Path, tmp_path: Path, stored: str):
    _seed(cfab_dir, stored)
    assert json.loads(_export(cfab_dir, tmp_path)["projects/alpha/project.json"])["path"] == "alpha-repo"


def test_R10_T6_fr7_unchanged_json_is_copied_byte_for_byte(cfab_dir: Path, tmp_path: Path):
    _seed(cfab_dir)
    raw = b'{"files":[],"components":[]}'
    (project_dir(cfab_dir, "alpha") / "index.json").write_bytes(raw)
    assert _export(cfab_dir, tmp_path)["projects/alpha/knowledge/index.json"] == raw


def test_R10_T7_fr7_changed_json_is_indented_with_trailing_newline(cfab_dir: Path, tmp_path: Path):
    _seed(cfab_dir)
    expected = {k: v for k, v in INDEX.items() if k != "path"}
    assert _export(cfab_dir, tmp_path)["projects/alpha/knowledge/index.json"] == \
        (json.dumps(expected, indent=2) + "\n").encode("utf-8")


def test_R10_T8_fr7_store_registry_and_index_are_unchanged(cfab_dir: Path, tmp_path: Path):
    _seed(cfab_dir)
    registry = cfab_dir / "knowledge" / "projects.json"
    index = project_dir(cfab_dir, "alpha") / "index.json"
    before = (registry.read_bytes(), index.read_bytes())
    _export(cfab_dir, tmp_path)
    assert (registry.read_bytes(), index.read_bytes()) == before
    assert b"/home/dev/src/alpha-repo" in registry.read_bytes()
