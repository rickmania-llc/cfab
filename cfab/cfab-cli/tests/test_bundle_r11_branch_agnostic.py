"""The finished bundle carries no branch metadata, no store manifest and no absolute path."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from tests.bundle_support import (  # noqa: F401
    clean_bundle_env, envelope, export, invoke, read_zip, seed_export_store, seed_planning, write_json_file,
    zip_manifest,
)

MANIFEST_KEYS = {"format", "format_version", "store_schema_version", "cfab_version", "exported_at",
                 "content", "projects", "integrations", "planning", "files"}


@pytest.fixture
def store(cfab_dir: Path, tmp_path: Path) -> Path:
    seed_export_store(cfab_dir)
    seed_planning(cfab_dir)
    write_json_file(cfab_dir / "manifest.json", {"store_schema_version": 1, "cli_version": "0.1.0",
                                                    "active_branch": "feature-x", "generation": 3})
    write_json_file(tmp_path / "branches" / "metadata.json", {"branches": ["main", "feature-x"]})
    return cfab_dir


@pytest.fixture
def out(store: Path, tmp_path: Path) -> Path:
    path = tmp_path / "out" / "b.zip"
    path.parent.mkdir()
    result = export(store, path, "--projects", "alpha", "--include-planning")
    assert result.exit_code == 0, result.stdout
    return path


def _keys(value):
    if isinstance(value, dict):
        for key, item in value.items():
            yield key
            yield from _keys(item)
    elif isinstance(value, list):
        for item in value:
            yield from _keys(item)


def _strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for key, item in value.items():
            yield key
            yield from _strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from _strings(item)


def test_R13_T1_fr11_bundle_manifest_has_no_active_branch(out: Path):
    assert "active_branch" not in set(_keys(zip_manifest(out)))


def test_R13_T2_fr11_branch_name_occurs_nowhere(out: Path):
    for name, data in read_zip(out).items():
        assert b"feature-x" not in data, name
    assert not [s for s in _strings(zip_manifest(out)) if "feature-x" in s]


def test_R13_T3_fr11_store_manifest_is_never_an_entry(out: Path):
    assert [n for n in read_zip(out) if n.endswith("manifest.json")] == ["manifest.json"]
    assert "manifest.json" not in zip_manifest(out)["files"]


def test_R13_T4_fr11_manifest_holds_exactly_the_ten_keys(out: Path):
    assert set(zip_manifest(out)) == MANIFEST_KEYS


def test_R13_T5_fr11_no_manifest_field_holds_an_absolute_path(store: Path, tmp_path: Path):
    path = tmp_path / "abs" / "b.zip"
    path.parent.mkdir()
    result = export(store, path, "--projects", "alpha", "--include-planning")
    for value in _strings(json.loads(read_zip(path)["manifest.json"])):
        assert not value.startswith(("/", "~")) and not re.match(r"^[A-Za-z]:[\\/]", value), value
    assert str(path) not in read_zip(path)["manifest.json"].decode()
    assert envelope(result)["data"]["out"] == str(path)


def test_R13_T6_fr11_symlinked_root_exports_same_files_table(store: Path, tmp_path: Path):
    link = tmp_path / "link"
    link.symlink_to(store, target_is_directory=True)
    real_out, link_out = tmp_path / "real.zip", tmp_path / "link.zip"
    assert invoke(store, ["export", "--projects", "alpha", "--out", str(real_out)]).exit_code == 0
    assert invoke(link, ["export", "--projects", "alpha", "--out", str(link_out)]).exit_code == 0
    real, linked = zip_manifest(real_out), zip_manifest(link_out)
    assert real["files"] == linked["files"]
    assert [p["content_hash"] for p in real["projects"]] == [p["content_hash"] for p in linked["projects"]]


def test_R13_T7_fr11_export_over_default_caps_adds_warning(cfab_dir: Path, tmp_path: Path, monkeypatch):
    from cfab_cli.engine import bundle

    seed_export_store(cfab_dir)
    plain = envelope(export(cfab_dir, tmp_path / "a.zip", "--projects", "alpha"))["data"]
    assert plain["warnings"] == []
    monkeypatch.setattr(bundle, "DEFAULT_MAX_BUNDLE_ENTRIES", 2)
    result = export(cfab_dir, tmp_path / "b.zip", "--projects", "alpha")
    assert result.exit_code == 0
    warnings = envelope(result)["data"]["warnings"]
    assert warnings and any("entry cap" in w for w in warnings)
