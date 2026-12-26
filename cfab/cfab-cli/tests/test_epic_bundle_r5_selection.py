"""cfab export --epic: the selection closure, quests_added, required_by and depends_on notes."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.bundle_support import (  # noqa: F401
    clean_bundle_env, edit_json, epic_path, export_epic, ok, read_zip, seed_epic_source, zip_manifest,
)


@pytest.fixture
def source(cfab_dir: Path, tmp_path: Path) -> Path:
    root = tmp_path / "source"
    root.mkdir()
    seed_epic_source(root)
    return root


def _data(source: Path, tmp_path: Path, *flags, name: str = "x.zip") -> dict:
    return ok(export_epic(source, tmp_path / name, *flags))["data"]


def _depends_on(source: Path, value) -> None:
    edit_json(epic_path(source) / "features" / "f" / "feature.json", lambda d: d.update(depends_on=value))


def _slugs(rows) -> list:
    return [row["slug"] for row in rows]


def test_R2_T3_fr5_required_quests_are_reported_in_quests_added(source: Path, tmp_path: Path):
    data = _data(source, tmp_path, "--features", "f")
    assert data["quests_added"] == ["q1", "q2"]
    assert _slugs(data["quests"]) == ["q1", "q2"]


def test_R2_T4_fr5_quests_named_in_quests_are_not_reported_as_added(source: Path, tmp_path: Path):
    data = _data(source, tmp_path, "--features", "f", "--quests", "q1,q3")
    assert data["quests_added"] == ["q2"]
    assert _slugs(data["quests"]) == ["q1", "q2", "q3"]


def test_R2_T5_fr5_quest_only_export_holds_one_quest_and_no_features(source: Path, tmp_path: Path):
    data = _data(source, tmp_path, "--quests", "q3")
    assert data["features"] == []
    assert [(q["slug"], q["required_by"]) for q in data["quests"]] == [("q3", [])]
    assert data["quests_added"] == []
    assert not [n for n in read_zip(tmp_path / "x.zip") if n.startswith("epic/features/")]


def test_R2_T6_fr5_required_by_lists_every_selecting_feature(source: Path, tmp_path: Path):
    data = _data(source, tmp_path, "--features", "f,g")
    by_slug = {q["slug"]: q["required_by"] for q in data["quests"]}
    assert by_slug == {"q1": ["f", "g"], "q2": ["f"]}
    manifest = zip_manifest(tmp_path / "x.zip")
    assert {q["slug"]: q["required_by"] for q in manifest["epic"]["quests"]} == by_slug


def test_R2_T7_fr5_features_follow_epic_json_order(source: Path, tmp_path: Path):
    data = _data(source, tmp_path, "--features", "g,f")
    assert _slugs(data["features"]) == ["f", "g"]
    assert _slugs(zip_manifest(tmp_path / "x.zip")["epic"]["features"]) == ["f", "g"]


def test_R2_T8_fr5_repeated_feature_is_selected_once(source: Path, tmp_path: Path):
    data = _data(source, tmp_path, "--features", "f,f")
    assert _slugs(data["features"]) == ["f"]
    assert len(zip_manifest(tmp_path / "x.zip")["epic"]["features"]) == 1


def test_R2_T9_fr5_unselected_depends_on_is_reported_and_not_followed(source: Path, tmp_path: Path):
    _depends_on(source, ["g"])
    data = _data(source, tmp_path, "--features", "f")
    assert data["depends_on_not_selected"] == [{"feature": "f", "depends_on": ["g"]}]
    assert not [n for n in read_zip(tmp_path / "x.zip") if n.startswith("epic/features/g/")]


def test_R2_T10_fr5_depends_on_naming_an_absent_feature_is_reported(source: Path, tmp_path: Path):
    _depends_on(source, ["zz"])
    assert _data(source, tmp_path, "--features", "f")["depends_on_not_selected"] == [
        {"feature": "f", "depends_on": ["zz"]}]


def test_R2_T11_fr5_depends_on_with_every_target_selected_gives_no_entry(source: Path, tmp_path: Path):
    _depends_on(source, ["g"])
    assert _data(source, tmp_path, "--features", "f,g")["depends_on_not_selected"] == []


@pytest.mark.parametrize("value", ["g", {"g": True}, ["g", 3]], ids=["string", "object", "mixed_list"])
def test_R2_T12_fr5_malformed_depends_on_reads_as_empty(source: Path, tmp_path: Path, value):
    _depends_on(source, value)
    assert _data(source, tmp_path, "--features", "f")["depends_on_not_selected"] == []
