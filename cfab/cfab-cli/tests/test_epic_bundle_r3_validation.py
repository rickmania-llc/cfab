"""open_bundle on an epic bundle: one tampered copy per rejection rule, and valid bundles still open."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.bundle_support import (  # noqa: F401
    apply, clean_bundle_env, envelope, file_item, make_bundle, make_epic_bundle, preview, read_zip,
    seed_epic_source, tamper, tree_bytes,
)

FEATURE_JSON = "epic/features/f/feature.json"
QUEST_JSON = "epic/quests/q1/quest.json"
EPIC_JSON = "epic/epic.json"


@pytest.fixture
def source(cfab_dir: Path, tmp_path: Path) -> Path:
    root = tmp_path / "source"
    root.mkdir()
    seed_epic_source(root)
    return root


@pytest.fixture
def valid(source: Path, tmp_path: Path) -> Path:
    return make_epic_bundle(source, tmp_path / "valid.zip")


@pytest.fixture
def bad(tmp_path: Path) -> Path:
    return tmp_path / "bad.zip"


def _open(path: Path):
    from cfab_cli.engine import bundle

    return bundle.open_bundle(path)


def _rejected(path: Path, rule: str):
    from cfab_cli.validation.errors import ValidationError

    with pytest.raises(ValidationError) as info:
        _open(path)
    assert info.value.code == "VALIDATION_ERROR"
    assert info.value.details["rule"] == rule, info.value.details
    return info.value


def _json(valid: Path, name: str):
    return json.loads(read_zip(valid)[name])


def _rewritten(valid: Path, bad: Path, name: str, data, manifest=None) -> Path:
    """Replace one entry's bytes and keep the files table consistent with them."""
    raw = data if isinstance(data, bytes) else (json.dumps(data, indent=2) + "\n").encode()

    def edit(m):
        m["files"][name] = file_item(raw)
        if manifest is not None:
            manifest(m)

    return tamper(valid, bad, replace={name: raw}, manifest=edit)


def _edit_entry(valid: Path, bad: Path, name: str, change, manifest=None) -> Path:
    data = _json(valid, name)
    change(data)
    return _rewritten(valid, bad, name, data, manifest)


def _drop(valid: Path, bad: Path, name: str, item_kind: str, slug: str) -> Path:
    size = len(read_zip(valid)[name])

    def edit(m):
        del m["files"][name]
        row = next(i for i in m["epic"][item_kind] if i["slug"] == slug)
        row["file_count"] -= 1
        row["bytes"] -= size

    return tamper(valid, bad, drop=[name], manifest=edit)


def _feature_row(m) -> dict:
    return m["epic"]["features"][0]


def _quest_row(m, slug: str = "q1") -> dict:
    return next(q for q in m["epic"]["quests"] if q["slug"] == slug)


def test_R3_T1_fr3_valid_epic_bundle_opens(valid: Path):
    vb = _open(valid)
    assert vb.manifest.content == ["epic"] and vb.manifest.epic.slug == "E"


def test_R3_T2_fr3_quest_only_epic_bundle_opens(source: Path, tmp_path: Path):
    vb = _open(make_epic_bundle(source, tmp_path / "q.zip", "--quests", "q3"))
    assert vb.manifest.epic.features == []


def test_R3_T3_fr3_knowledge_and_planning_bundles_open_as_before(cfab_dir: Path, tmp_path: Path):
    assert _open(make_bundle(cfab_dir, tmp_path / "k.zip")).manifest.epic is None


def test_R3_T4_fr3_unsafe_epic_slug_is_unsafe_id(valid: Path, bad: Path):
    _rejected(tamper(valid, bad, manifest=lambda m: m["epic"].update(slug="../E")), "unsafe_id")


def test_R3_T5_fr3_unsafe_feature_slug_is_unsafe_id(valid: Path, bad: Path):
    _rejected(tamper(valid, bad, manifest=lambda m: _feature_row(m).update(slug="f/x")), "unsafe_id")


def test_R3_T6_fr3_unsafe_quest_slug_is_unsafe_id(valid: Path, bad: Path):
    _rejected(tamper(valid, bad, manifest=lambda m: m["epic"]["quests"][0].update(slug="..")), "unsafe_id")


def test_R3_T7_fr3_feature_listed_twice_is_duplicate_id(valid: Path, bad: Path):
    _rejected(tamper(valid, bad, manifest=lambda m: m["epic"]["features"].append(dict(_feature_row(m)))),
              "duplicate_id")


def test_R3_T8_fr3_quest_listed_twice_is_duplicate_id(valid: Path, bad: Path):
    _rejected(tamper(valid, bad, manifest=lambda m: m["epic"]["quests"].append(dict(_quest_row(m)))), "duplicate_id")


def test_R3_T9_fr3_runtime_artifact_under_epic_is_rejected(valid: Path, bad: Path):
    _rejected(tamper(valid, bad, add=[("epic/features/f/feature.json.lock", b"")]), "runtime_artifact")


def test_R3_T10_fr3_epic_entry_outside_the_known_files_is_layout(valid: Path, bad: Path):
    _rejected(tamper(valid, bad, add=[("epic/notes.md", b"# notes\n")]), "layout")


def test_R3_T11_fr3_entry_in_an_unlisted_feature_is_layout(valid: Path, bad: Path):
    _rejected(tamper(valid, bad, add=[("epic/features/zz/feature.json", b'{"slug": "zz"}\n')]), "layout")


def test_R3_T12_fr3_epic_entry_in_a_bundle_without_epic_section_is_content(cfab_dir: Path, tmp_path: Path,
                                                                           bad: Path):
    knowledge = make_bundle(cfab_dir, tmp_path / "k.zip")
    _rejected(tamper(knowledge, bad, add=[(EPIC_JSON, b'{"slug": "E"}\n')]), "content")


def test_R3_T13_fr3_missing_epic_json_is_layout(valid: Path, bad: Path):
    _rejected(tamper(valid, bad, drop=[EPIC_JSON], manifest=lambda m: m["files"].pop(EPIC_JSON) and None), "layout")


def test_R3_T14_fr3_listed_feature_without_feature_json_is_layout(valid: Path, bad: Path):
    _rejected(_drop(valid, bad, FEATURE_JSON, "features", "f"), "layout")


def test_R3_T15_fr3_listed_quest_without_quest_json_is_layout(valid: Path, bad: Path):
    _rejected(_drop(valid, bad, QUEST_JSON, "quests", "q1"), "layout")


def test_R3_T16_fr3_feature_slug_differing_from_its_folder_is_epic_entry(valid: Path, bad: Path):
    _rejected(_edit_entry(valid, bad, FEATURE_JSON, lambda d: d.update(slug="other")), "epic_entry")


def test_R3_T17_fr3_quest_slug_differing_from_its_folder_is_epic_entry(valid: Path, bad: Path):
    _rejected(_edit_entry(valid, bad, QUEST_JSON, lambda d: d.update(slug="other")), "epic_entry")


def test_R3_T18_fr3_epic_json_slug_differing_from_the_manifest_is_epic_entry(valid: Path, bad: Path):
    _rejected(_edit_entry(valid, bad, EPIC_JSON, lambda d: d.update(slug="F")), "epic_entry")


def test_R3_T19_fr3_epic_json_name_differing_from_the_manifest_is_epic_entry(valid: Path, bad: Path):
    _rejected(_edit_entry(valid, bad, EPIC_JSON, lambda d: d.update(name="Renamed")), "epic_entry")


def test_R3_T20_fr3_manifest_item_name_differing_from_its_json_is_manifest_entry(valid: Path, bad: Path):
    _rejected(tamper(valid, bad, manifest=lambda m: _feature_row(m).update(name="Not F")), "manifest_entry")


def test_R3_T21_fr3_manifest_item_status_differing_from_its_json_is_manifest_entry(valid: Path, bad: Path):
    assert _json(valid, QUEST_JSON)["status"] != "complete"
    _rejected(tamper(valid, bad, manifest=lambda m: _quest_row(m).update(status="complete")), "manifest_entry")


def test_R3_T22_fr3_manifest_item_updated_at_differing_from_its_json_is_manifest_entry(valid: Path, bad: Path):
    _rejected(tamper(valid, bad, manifest=lambda m: _feature_row(m).update(updated_at="1999-01-01T00:00:00Z")),
              "manifest_entry")


def test_R3_T23_fr3_epic_json_features_holding_an_unbundled_slug_is_epic_entry(valid: Path, bad: Path):
    _rejected(_edit_entry(valid, bad, EPIC_JSON, lambda d: d["features"].append({"slug": "g", "name": "G"})),
              "epic_entry")


def test_R3_T24_fr3_epic_json_quests_missing_a_bundled_slug_is_epic_entry(valid: Path, bad: Path):
    def drop_q2(d):
        d["quests"] = [q for q in d["quests"] if q["slug"] != "q2"]

    _rejected(_edit_entry(valid, bad, EPIC_JSON, drop_q2), "epic_entry")


def test_R3_T25_fr3_epic_json_list_holding_a_duplicate_is_epic_entry(valid: Path, bad: Path):
    _rejected(_edit_entry(valid, bad, EPIC_JSON, lambda d: d["quests"].append(dict(d["quests"][0]))), "epic_entry")


def _without_q2(valid: Path, bad: Path) -> Path:
    q2_entries = [n for n in read_zip(valid) if n.startswith("epic/quests/q2/")]
    epic_json = _json(valid, EPIC_JSON)
    epic_json["quests"] = [q for q in epic_json["quests"] if q["slug"] != "q2"]
    raw = (json.dumps(epic_json, indent=2) + "\n").encode()

    def edit(m):
        for name in q2_entries:
            del m["files"][name]
        m["epic"]["quests"] = [q for q in m["epic"]["quests"] if q["slug"] != "q2"]
        m["files"][EPIC_JSON] = file_item(raw)

    return tamper(valid, bad, drop=q2_entries, replace={EPIC_JSON: raw}, manifest=edit)


def test_R3_T26_fr3_feature_referencing_a_missing_quest_is_quest_closure(valid: Path, bad: Path):
    error = _rejected(_without_q2(valid, bad), "quest_closure")
    assert error.details["feature"] == "f"
    assert error.details["missing"] == ["q2"]


def test_R3_T27_fr3_feature_file_count_disagreeing_with_entries_is_content(valid: Path, bad: Path):
    def grow(m):
        _feature_row(m)["file_count"] += 1

    _rejected(tamper(valid, bad, manifest=grow), "content")


def test_R3_T28_fr3_quest_bytes_disagreeing_with_entries_is_content(valid: Path, bad: Path):
    _rejected(tamper(valid, bad, manifest=lambda m: _quest_row(m).update(bytes=_quest_row(m)["bytes"] + 1)), "content")


def test_R3_T29_fr3_feature_json_that_does_not_parse_is_epic_entry(valid: Path, bad: Path):
    _rejected(_rewritten(valid, bad, FEATURE_JSON, b"{not json"), "epic_entry")


def test_R3_T30_fr3_feature_json_that_is_not_an_object_is_epic_entry(valid: Path, bad: Path):
    _rejected(_rewritten(valid, bad, FEATURE_JSON, ["f"]), "epic_entry")


def test_R3_T31_fr3_unsafe_slug_stored_in_feature_json_is_unsafe_slug(valid: Path, bad: Path):
    _rejected(_edit_entry(valid, bad, FEATURE_JSON, lambda d: d.update(slug="../x")), "unsafe_slug")


def test_R3_T32_fr3_unsafe_quest_ref_slug_is_unsafe_slug(valid: Path, bad: Path):
    _rejected(_edit_entry(valid, bad, FEATURE_JSON, lambda d: d["quest_refs"][0].update(slug="../q")), "unsafe_slug")


def test_R3_T33_fr3_rejected_epic_bundle_writes_nothing_to_the_recipient(cfab_dir: Path, valid: Path, bad: Path):
    _without_q2(valid, bad)
    before = tree_bytes(cfab_dir)
    for result in (preview(cfab_dir, bad), apply(cfab_dir, bad, "--replace-all")):
        error = envelope(result)["error"]
        assert error["code"] == "VALIDATION_ERROR" and error["details"]["rule"] == "quest_closure"
    assert tree_bytes(cfab_dir) == before
    assert not (cfab_dir / ".import-staging").exists()


def test_R3_T36_fr3_epic_json_list_that_is_not_a_list_is_epic_entry(valid: Path, bad: Path):
    _rejected(_edit_entry(valid, bad, EPIC_JSON, lambda d: d.update(features={})), "epic_entry")


@pytest.mark.parametrize("key", ["features", "quests"])
@pytest.mark.parametrize("slug", [["f"], {"f": 1}, 42, None])
def test_R3_T41_fr3_epic_json_slug_that_is_not_a_string_is_epic_entry(valid: Path, bad: Path, key: str, slug):
    error = _rejected(_edit_entry(valid, bad, EPIC_JSON, lambda d: d[key][0].update(slug=slug)), "epic_entry")
    assert error.details["key"] == key


def test_R3_T42_fr3_preview_names_the_rule_for_a_slug_that_is_not_a_string(cfab_dir: Path, valid: Path, bad: Path):
    _edit_entry(valid, bad, EPIC_JSON, lambda d: d["features"][0].update(slug=["f"]))
    error = envelope(preview(cfab_dir, bad))["error"]
    assert (error["code"], error["details"]["rule"]) == ("VALIDATION_ERROR", "epic_entry")


def test_R3_T37_fr3_feature_json_without_a_name_is_manifest_entry_even_when_the_manifest_names_the_slug(
        valid: Path, bad: Path):
    _rejected(_edit_entry(valid, bad, FEATURE_JSON, lambda d: d.pop("name"),
                          manifest=lambda m: _feature_row(m).update(name="f")), "manifest_entry")


def test_R3_T38_fr3_quest_json_with_a_non_string_status_is_manifest_entry(valid: Path, bad: Path):
    _rejected(_edit_entry(valid, bad, QUEST_JSON, lambda d: d.update(status={"x": 1}),
                          manifest=lambda m: _quest_row(m).update(status="")), "manifest_entry")


def test_R3_T39_fr3_feature_json_with_a_non_string_updated_at_is_manifest_entry(valid: Path, bad: Path):
    _rejected(_edit_entry(valid, bad, FEATURE_JSON, lambda d: d.update(updated_at=42),
                          manifest=lambda m: _feature_row(m).update(updated_at=None)), "manifest_entry")


def test_R3_T40_fr3_epic_json_without_a_name_is_epic_entry_even_when_the_manifest_names_the_slug(
        valid: Path, bad: Path):
    _rejected(_edit_entry(valid, bad, EPIC_JSON, lambda d: d.pop("name"),
                          manifest=lambda m: m["epic"].update(name="E")), "epic_entry")


def test_R3_T41_fr3_feature_json_without_updated_at_matches_a_null_manifest_updated_at(valid: Path, bad: Path):
    data = _json(valid, FEATURE_JSON)
    del data["updated_at"]
    shrink = len(read_zip(valid)[FEATURE_JSON]) - len((json.dumps(data, indent=2) + "\n").encode())

    def null_updated_at(m):
        _feature_row(m).update(updated_at=None, bytes=_feature_row(m)["bytes"] - shrink)

    _open(_rewritten(valid, bad, FEATURE_JSON, data, manifest=null_updated_at))
