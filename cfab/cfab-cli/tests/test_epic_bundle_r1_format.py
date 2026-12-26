"""The epic bundle kind: layout names, manifest section and version stamps."""

from __future__ import annotations

import json

import pytest

from tests.bundle_support import clean_bundle_env, manifest_dict  # noqa: F401

pytestmark = pytest.mark.usefixtures("cfab_dir")

V1_KEYS = {
    "format", "format_version", "store_schema_version", "cfab_version", "exported_at",
    "content", "projects", "integrations", "planning", "files",
}
PLANNING = {"epic_count": 1, "file_count": 2, "bytes": 100, "latest_updated_at": "2026-05-01T00:00:00Z"}
EPIC = {
    "slug": "E", "name": "Epic E",
    "features": [{"slug": "f", "name": "F", "status": "ready", "updated_at": "2026-11-01T10:00:00Z",
                  "file_count": 4, "bytes": 120}],
    "quests": [{"slug": "q1", "name": "Q1", "status": "complete", "updated_at": "2026-11-02T10:00:00Z",
                "file_count": 3, "bytes": 90, "required_by": ["f"]}],
}
FILES = {"epic/epic.json": {"sha256": "a" * 64, "size": 10}}


def _bundle():
    from cfab_cli.engine import bundle

    return bundle


def _epic_manifest(epic=None):
    return _bundle().build_manifest(projects=[], integrations=[], planning=None, files=FILES,
                                    exported_at="2026-11-03T00:00:00Z", epic=epic or EPIC)


def _epic_dict(**overrides):
    data = manifest_dict(content=["epic"], projects=[], files=FILES, epic=EPIC)
    data.update(overrides)
    return data


def _rejected(data):
    from cfab_cli.validation.errors import ValidationError

    with pytest.raises(ValidationError):
        _bundle().parse_manifest(data)


def test_R1_T2_fr1_epic_manifest_round_trips_with_its_epic_section():
    b = _bundle()
    parsed = b.parse_manifest(json.loads(json.dumps(_epic_manifest().to_dict())))
    assert parsed.content == ["epic"]
    assert parsed.format_version == 2
    assert parsed.epic.model_dump() == EPIC
    assert parsed.epic.quests[0].required_by == ["f"]


def test_R1_T3_fr1_epic_item_with_null_updated_at_is_accepted():
    epic = json.loads(json.dumps(EPIC))
    epic["features"][0]["updated_at"] = None
    parsed = _bundle().parse_manifest(json.loads(json.dumps(_epic_manifest(epic).to_dict())))
    assert parsed.epic.features[0].updated_at is None


def test_R1_T4_fr1_parse_entry_name_maps_the_two_epic_files():
    b = _bundle()
    assert b.parse_entry_name("epic/epic.json") == b.EntryRef("epic", "epic_file", None, "epic.json")
    assert b.parse_entry_name("epic/description.md") == b.EntryRef("epic", "epic_file", None, "description.md")


def test_R1_T5_fr1_parse_entry_name_maps_feature_and_quest_entries():
    b = _bundle()
    assert b.parse_entry_name("epic/features/f/rds/x.md") == b.EntryRef("epic", "feature", "f", "rds/x.md")
    assert b.parse_entry_name("epic/quests/q/shards/s.md") == b.EntryRef("epic", "quest", "q", "shards/s.md")
    assert b.epic_feature_entry_name("f", "rds/x.md") == "epic/features/f/rds/x.md"
    assert b.epic_quest_entry_name("q", "shards/s.md") == "epic/quests/q/shards/s.md"


@pytest.mark.parametrize("name", ["epic/other.md", "epic/features/f", "epic/features//x", "epic/quests/q",
                                  "epic/quests/"])
def test_R1_T6_fr1_parse_entry_name_returns_none_for_malformed_epic_names(name):
    assert _bundle().parse_entry_name(name) is None


def test_R1_T7_fr1_v1_knowledge_manifest_without_epic_key_parses():
    data = manifest_dict()
    assert "epic" not in data
    assert _bundle().parse_manifest(data).epic is None


def test_R1_T8_fr1_knowledge_manifest_serialises_the_ten_v1_keys():
    data = manifest_dict()
    built = _bundle().build_manifest(projects=data["projects"], integrations=[], planning=None,
                                     files=data["files"]).to_dict()
    assert set(built) == V1_KEYS
    assert "epic" not in built


def test_R1_T9_fr1_planning_manifest_serialises_without_epic_key():
    built = _bundle().build_manifest(projects=[], integrations=[], planning=PLANNING, files={}).to_dict()
    assert "epic" not in built
    assert set(built) == V1_KEYS


def test_R1_T10_fr1_epic_manifest_serialises_eleven_keys():
    assert set(_epic_manifest().to_dict()) == V1_KEYS | {"epic"}


def test_R1_T11_fr1_epic_with_knowledge_content_is_rejected():
    _rejected(_epic_dict(content=["epic", "knowledge"]))


def test_R1_T12_fr1_epic_section_with_knowledge_content_is_rejected():
    _rejected(manifest_dict(epic=EPIC))


def test_R1_T13_fr1_epic_content_without_epic_section_is_rejected():
    data = _epic_dict()
    del data["epic"]
    _rejected(data)


def test_R1_T14_fr1_epic_manifest_with_projects_is_rejected():
    _rejected(_epic_dict(projects=manifest_dict()["projects"]))


def test_R1_T15_fr1_epic_manifest_with_integrations_is_rejected():
    _rejected(_epic_dict(integrations=[{"id": "a-b", "projects": ["a", "b"], "updated_at": None,
                                        "documented_at": None, "content_hash": "sha256:" + "a" * 64}]))


def test_R1_T16_fr1_epic_manifest_with_planning_is_rejected():
    _rejected(_epic_dict(planning=PLANNING))


def test_R1_T17_fr1_build_manifest_with_epic_and_projects_fails():
    from cfab_cli.validation.errors import ValidationError

    with pytest.raises(ValidationError):
        _bundle().build_manifest(projects=manifest_dict()["projects"], integrations=[], planning=None,
                                 files=FILES, epic=EPIC)
