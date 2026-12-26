"""Format version 2: epic bundles say 2, knowledge and planning bundles still say 1."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.bundle_support import (  # noqa: F401
    apply, bad_bundle_variants, clean_bundle_env, envelope, export_bundle, make_bundle, manifest_dict, preview,
    seed_store, tamper, zip_manifest,
)


def _bundle():
    from cfab_cli.engine import bundle

    return bundle


def _open_rejected(path: Path):
    from cfab_cli.validation.errors import ValidationError

    with pytest.raises(ValidationError) as info:
        _bundle().open_bundle(path)
    return info.value


@pytest.fixture
def knowledge(cfab_dir: Path, tmp_path: Path) -> Path:
    source = tmp_path / "source"
    source.mkdir()
    seed_store(source, {"alpha": {"indexed_at": "2026-06-01T00:00:00Z", "overview": "alpha\n"}})
    return export_bundle(source, tmp_path / "k.zip", ["alpha"])


def test_R1_T19_fr2_knowledge_export_carries_format_version_1(knowledge: Path):
    manifest = zip_manifest(knowledge)
    assert manifest["format_version"] == 1
    assert manifest["content"] == ["knowledge"]


def test_R1_T20_fr2_v1_knowledge_bundle_still_previews_and_imports(cfab_dir: Path, knowledge: Path):
    assert envelope(preview(cfab_dir, knowledge))["ok"] is True
    result = apply(cfab_dir, knowledge, "--replace-all")
    assert envelope(result)["ok"] is True, result.stdout
    registry = json.loads((cfab_dir / "knowledge" / "projects.json").read_text())
    assert "alpha" in [p["id"] for p in registry["projects"]]


def test_R1_T21_fr2_manifest_stamped_newer_than_supported_names_both_versions(knowledge: Path, tmp_path: Path):
    newer = _bundle().FORMAT_VERSION + 1
    bad = tamper(knowledge, tmp_path / "newer.zip", manifest=lambda m: m.update(format_version=newer))
    error = _open_rejected(bad)
    assert error.details["rule"] == "version"
    assert "3" in error.message and "2" in error.message


def test_R1_T22_fr2_bad_bundle_format_version_variant_reads_the_reloaded_constant(cfab_dir: Path, tmp_path: Path):
    valid = make_bundle(cfab_dir, tmp_path / "valid.zip")
    bad = bad_bundle_variants()["format_version"](valid, tmp_path / "bad.zip")
    assert zip_manifest(bad)["format_version"] == _bundle().FORMAT_VERSION + 1 == 3
    assert _open_rejected(bad).details["rule"] == "version"


def test_R2_T2_fr2_epic_export_manifest_says_epic_and_format_version_2(cfab_dir: Path, tmp_path: Path):
    from tests.bundle_support import make_epic_bundle, seed_epic_source

    source = tmp_path / "epic-source"
    source.mkdir()
    seed_epic_source(source)
    manifest = zip_manifest(make_epic_bundle(source, tmp_path / "x.zip"))
    assert manifest["content"] == ["epic"]
    assert manifest["format_version"] == 2
    assert (manifest["projects"], manifest["integrations"], manifest["planning"]) == ([], [], None)


@pytest.fixture
def epic_bundle(cfab_dir: Path, tmp_path: Path) -> Path:
    from tests.bundle_support import make_epic_bundle, seed_epic_source

    source = tmp_path / "epic-source"
    source.mkdir()
    seed_epic_source(source)
    return make_epic_bundle(source, tmp_path / "v.zip")


def test_R3_T34_fr2_cli_with_format_version_1_refuses_an_epic_bundle(epic_bundle: Path, monkeypatch):
    monkeypatch.setattr(_bundle(), "FORMAT_VERSION", 1)
    error = _open_rejected(epic_bundle)
    assert error.details["rule"] == "version"
    assert "2" in error.message and "1" in error.message
    assert "update cfab on this machine" in error.message.lower()


def test_R3_T35_fr2_epic_manifest_stamped_1_is_rejected(epic_bundle: Path, tmp_path: Path):
    error = _open_rejected(tamper(epic_bundle, tmp_path / "one.zip", manifest=lambda m: m.update(format_version=1)))
    assert error.details["rule"] == "version"
    assert "An epic bundle needs format version 2 or later" in error.message


def test_R1_T1_fr2_format_constants():
    b = _bundle()
    assert (b.FORMAT_VERSION, b.EPIC_FORMAT_VERSION, b.BASE_FORMAT_VERSION) == (2, 2, 1)


def test_R1_T18_fr2_knowledge_manifest_is_stamped_1():
    data = manifest_dict()
    built = _bundle().build_manifest(projects=data["projects"], integrations=[], planning=None, files=data["files"])
    assert built.format_version == 1
