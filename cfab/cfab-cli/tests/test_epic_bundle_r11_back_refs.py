"""An epic import keeps quest back-refs and the fields local features mirror from imported quests consistent."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.bundle_support import (  # noqa: F401
    apply, clean_bundle_env, complete_quest, create_feature, create_quest, edit_json, epic_path, fix_now, invoke,
    make_epic_bundle, ok, post_cascade, put_text, read_json_file, read_zip, seed_epic_source, seeded_epic_source,
    validate_clean,
)

T = "2026-11-18T12:00:00Z"
COMPLETE, PENDING = "### Complete (Grails Available)", "### Pending (Research Needed)"


@pytest.fixture
def source(cfab_dir: Path, tmp_path: Path) -> Path:
    return seeded_epic_source(tmp_path)


def _recipient(root: Path) -> Path:
    ok(invoke(root, ["create-epic", "E", "Local E"]))
    return epic_path(root)


def _import(root: Path, bundle_path: Path) -> dict:
    return post_cascade(apply(root, bundle_path, "--replace-all"))["extra"]


def _feature(root: Path, slug: str) -> dict:
    return read_json_file(epic_path(root) / "features" / slug / "feature.json")


def _quest(root: Path, slug: str) -> dict:
    return read_json_file(epic_path(root) / "quests" / slug / "quest.json")


def _ref(feature: dict, quest: str) -> dict:
    return next(r for r in feature["quest_refs"] if r["slug"] == quest)


def _epic_entry(root: Path, slug: str) -> dict:
    return next(e for e in read_json_file(epic_path(root) / "epic.json")["features"] if e["slug"] == slug)


def _complete_q1_bundle(source: Path, tmp_path: Path) -> Path:
    complete_quest(source, "E", "q1")
    return make_epic_bundle(source, tmp_path / "q1-complete.zip", "--quests", "q1")


def _pending_local_q1_with_h(root: Path) -> None:
    _recipient(root)
    create_quest(root, "E", "q1")
    create_feature(root, "E", "h", "q1")


def _complete_local_q1_with_h(root: Path) -> None:
    _recipient(root)
    create_quest(root, "E", "q1")
    complete_quest(root, "E", "q1")
    create_feature(root, "E", "h", "q1")
    assert _feature(root, "h")["status"] == "ready"


def _shared_q1(source: Path, root: Path, tmp_path: Path) -> Path:
    create_feature(source, "E", "x", "q1")
    bundle_path = make_epic_bundle(source, tmp_path / "shared.zip")
    assert json.loads(read_zip(bundle_path)["epic/quests/q1/quest.json"])["referenced_by_features"] == ["f", "g", "x"]
    _pending_local_q1_with_h(root)
    return bundle_path


def _sections(frd: str) -> tuple[str, str, str]:
    head, rest = frd.split("## Research Dependencies", 1)
    end = rest.find("\n## ")
    return head, rest if end < 0 else rest[:end], "" if end < 0 else rest[end:]


def test_R8_T1_fr11_shared_quest_keeps_local_back_refs_and_drops_absent_features(cfab_dir: Path, source: Path,
                                                                                tmp_path: Path):
    _import(cfab_dir, _shared_q1(source, cfab_dir, tmp_path))
    referenced = _quest(cfab_dir, "q1")["referenced_by_features"]
    assert referenced == ["h", "f"]
    assert "x" not in referenced


def test_R8_T2_fr11_imported_quest_keeps_its_bundled_updated_at(cfab_dir: Path, source: Path, tmp_path: Path,
                                                                monkeypatch):
    bundle_path = _shared_q1(source, cfab_dir, tmp_path)
    bundled = json.loads(read_zip(bundle_path)["epic/quests/q1/quest.json"])["updated_at"]
    fix_now(monkeypatch, T)
    _import(cfab_dir, bundle_path)
    quest = _quest(cfab_dir, "q1")
    assert quest["referenced_by_features"] == ["h", "f"]
    assert quest["updated_at"] == bundled != T


def test_R8_T3_fr11_imported_quest_is_byte_identical_when_its_back_refs_need_no_change(cfab_dir: Path,
                                                                                      source: Path, tmp_path: Path):
    edit_json(epic_path(source) / "quests" / "q1" / "quest.json", lambda d: d.update(referenced_by_features=["f"]))
    bundle_path = make_epic_bundle(source, tmp_path / "only-f.zip")
    _import(cfab_dir, bundle_path)
    assert (epic_path(cfab_dir) / "quests" / "q1" / "quest.json").read_bytes() == \
        read_zip(bundle_path)["epic/quests/q1/quest.json"]


def test_R8_T4_fr11_complete_quest_promotes_a_local_defined_feature(cfab_dir: Path, source: Path, tmp_path: Path):
    bundle_path = _complete_q1_bundle(source, tmp_path)
    _pending_local_q1_with_h(cfab_dir)
    assert _feature(cfab_dir, "h")["status"] == "defined"
    _import(cfab_dir, bundle_path)
    assert _feature(cfab_dir, "h")["status"] == "ready"


def test_R8_T5_fr11_promoted_feature_ref_gets_complete_and_the_grail_path(cfab_dir: Path, source: Path,
                                                                         tmp_path: Path):
    bundle_path = _complete_q1_bundle(source, tmp_path)
    _pending_local_q1_with_h(cfab_dir)
    provides = _ref(_feature(cfab_dir, "h"), "q1")["provides"]
    _import(cfab_dir, bundle_path)
    ref = _ref(_feature(cfab_dir, "h"), "q1")
    assert (ref["status"], ref["grail_path"], ref["provides"]) == ("complete", "../quests/q1/grail.md", provides)


def test_R8_T6_fr11_promoted_feature_frd_moves_the_row_and_says_ready(cfab_dir: Path, source: Path,
                                                                     tmp_path: Path):
    bundle_path = _complete_q1_bundle(source, tmp_path)
    _pending_local_q1_with_h(cfab_dir)
    frd_path = epic_path(cfab_dir) / "features" / "h" / "frd.md"
    before = frd_path.read_text()
    assert "**Status:** defined" in before and "q1" in _sections(before)[1].split(PENDING)[1]
    _import(cfab_dir, bundle_path)
    after = frd_path.read_text()
    section = _sections(after)[1]
    assert "q1" in section.split(COMPLETE)[1].split(PENDING)[0]
    assert "q1" not in section.split(PENDING)[1]
    assert "**Status:** ready" in after
    strip = [line for line in _sections(before)[0].splitlines() if "**Status:**" not in line]
    assert [line for line in _sections(after)[0].splitlines() if "**Status:**" not in line] == strip
    assert _sections(after)[2] == _sections(before)[2]


def test_R8_T7_fr11_promoted_feature_epic_json_entry_is_recomputed(cfab_dir: Path, source: Path, tmp_path: Path):
    bundle_path = _complete_q1_bundle(source, tmp_path)
    _pending_local_q1_with_h(cfab_dir)
    _import(cfab_dir, bundle_path)
    entry = _epic_entry(cfab_dir, "h")
    assert (entry["quest_progress"], entry["status"]) == ("1/1", "ready")


def test_R8_T8_fr11_changed_feature_is_listed_and_stamped(cfab_dir: Path, source: Path, tmp_path: Path,
                                                          monkeypatch):
    bundle_path = _complete_q1_bundle(source, tmp_path)
    _pending_local_q1_with_h(cfab_dir)
    fix_now(monkeypatch, T)
    assert _import(cfab_dir, bundle_path)["local_features_updated"] == ["h"]
    assert _feature(cfab_dir, "h")["updated_at"] == T


def test_R8_T9_fr11_one_of_two_refs_completed_updates_without_promoting(cfab_dir: Path, source: Path,
                                                                       tmp_path: Path):
    bundle_path = _complete_q1_bundle(source, tmp_path)
    _recipient(cfab_dir)
    create_quest(cfab_dir, "E", "q1")
    create_quest(cfab_dir, "E", "q4")
    create_feature(cfab_dir, "E", "h", "q1", "q4")
    extra = _import(cfab_dir, bundle_path)
    feature = _feature(cfab_dir, "h")
    assert (_ref(feature, "q1")["status"], _ref(feature, "q1")["grail_path"]) == ("complete", "../quests/q1/grail.md")
    assert feature["status"] == "defined"
    entry = _epic_entry(cfab_dir, "h")
    assert (entry["quest_progress"], entry["status"]) == ("1/2", "defined")
    assert extra["local_features_updated"] == ["h"]


def _pending_q1_bundle(source: Path, tmp_path: Path) -> Path:
    return make_epic_bundle(source, tmp_path / "q1-pending.zip", "--quests", "q1")


def test_R8_T10_fr11_pending_quest_over_a_complete_one_clears_the_grail_path(cfab_dir: Path, source: Path,
                                                                            tmp_path: Path):
    bundle_path = _pending_q1_bundle(source, tmp_path)
    _complete_local_q1_with_h(cfab_dir)
    extra = _import(cfab_dir, bundle_path)
    ref = _ref(_feature(cfab_dir, "h"), "q1")
    assert ref["status"] == "pending" and "grail_path" not in ref
    assert _epic_entry(cfab_dir, "h")["quest_progress"] == "0/1"
    assert extra["local_features_updated"] == ["h"]


def test_R8_T11_fr11_ready_feature_is_never_demoted(cfab_dir: Path, source: Path, tmp_path: Path):
    bundle_path = _pending_q1_bundle(source, tmp_path)
    _complete_local_q1_with_h(cfab_dir)
    _import(cfab_dir, bundle_path)
    assert _feature(cfab_dir, "h")["status"] == "ready"
    assert _epic_entry(cfab_dir, "h")["status"] == "ready"
    assert "**Status:** ready" in (epic_path(cfab_dir) / "features" / "h" / "frd.md").read_text()


def test_R8_T12_fr11_feature_whose_ref_already_matches_is_untouched(cfab_dir: Path, source: Path, tmp_path: Path):
    bundle_path = _complete_q1_bundle(source, tmp_path)
    _complete_local_q1_with_h(cfab_dir)
    feature_dir = epic_path(cfab_dir) / "features" / "h"
    before = ((feature_dir / "feature.json").read_bytes(), (feature_dir / "frd.md").read_bytes(),
              _epic_entry(cfab_dir, "h"))
    extra = _import(cfab_dir, bundle_path)
    assert ((feature_dir / "feature.json").read_bytes(), (feature_dir / "frd.md").read_bytes(),
            _epic_entry(cfab_dir, "h")) == before
    assert "h" not in extra["local_features_updated"]


def test_R8_T13_fr11_feature_not_referencing_an_imported_quest_is_untouched(cfab_dir: Path, source: Path,
                                                                           tmp_path: Path):
    bundle_path = _complete_q1_bundle(source, tmp_path)
    _recipient(cfab_dir)
    create_quest(cfab_dir, "E", "q9")
    create_feature(cfab_dir, "E", "k", "q9")
    feature_dir = epic_path(cfab_dir) / "features" / "k"
    before = ((feature_dir / "feature.json").read_bytes(), (feature_dir / "frd.md").read_bytes())
    extra = _import(cfab_dir, bundle_path)
    assert ((feature_dir / "feature.json").read_bytes(), (feature_dir / "frd.md").read_bytes()) == before
    assert "k" not in extra["local_features_updated"]


def test_R8_T14_fr11_frd_without_the_heading_gets_only_its_status_and_a_warning(cfab_dir: Path, source: Path,
                                                                               tmp_path: Path):
    bundle_path = _complete_q1_bundle(source, tmp_path)
    _pending_local_q1_with_h(cfab_dir)
    frd = put_text(epic_path(cfab_dir) / "features" / "h" / "frd.md", "# H\n\n**Status:** defined\n\nNarrative.\n")
    extra = _import(cfab_dir, bundle_path)
    assert frd.read_text() == "# H\n\n**Status:** ready\n\nNarrative.\n"
    assert len(extra["warnings"]) == 1 and "h" in extra["warnings"][0]
    feature = _feature(cfab_dir, "h")
    assert (feature["status"], _ref(feature, "q1")["status"]) == ("ready", "complete")


def test_R8_T15_fr11_missing_frd_is_skipped_with_a_warning(cfab_dir: Path, source: Path, tmp_path: Path):
    bundle_path = _complete_q1_bundle(source, tmp_path)
    _pending_local_q1_with_h(cfab_dir)
    frd = epic_path(cfab_dir) / "features" / "h" / "frd.md"
    frd.unlink()
    extra = _import(cfab_dir, bundle_path)
    assert not frd.exists()
    assert len(extra["warnings"]) == 1 and "h" in extra["warnings"][0]
    assert _feature(cfab_dir, "h")["status"] == "ready"


def _f_drops_q2(source: Path, root: Path, tmp_path: Path) -> Path:
    edit_json(epic_path(source) / "features" / "f" / "feature.json",
              lambda d: d.update(quest_refs=[r for r in d["quest_refs"] if r["slug"] == "q1"]))
    bundle_path = make_epic_bundle(source, tmp_path / "f-q1.zip")
    _recipient(root)
    create_quest(root, "E", "q1")
    create_quest(root, "E", "q2")
    create_feature(root, "E", "f", "q1", "q2")
    create_feature(root, "E", "h", "q2")
    assert _quest(root, "q2")["referenced_by_features"] == ["f", "h"]
    return bundle_path


def test_R8_T16_fr11_feature_that_dropped_a_quest_leaves_its_back_refs(cfab_dir: Path, source: Path,
                                                                      tmp_path: Path, monkeypatch):
    bundle_path = _f_drops_q2(source, cfab_dir, tmp_path)
    fix_now(monkeypatch, T)
    extra = _import(cfab_dir, bundle_path)
    quest = _quest(cfab_dir, "q2")
    assert quest["referenced_by_features"] == ["h"]
    assert quest["updated_at"] == T
    assert extra["back_refs_removed"] == [{"quest": "q2", "feature": "f"}]


def test_R8_T17_fr11_created_by_feature_is_never_changed(cfab_dir: Path, source: Path, tmp_path: Path):
    bundle_path = _f_drops_q2(source, cfab_dir, tmp_path)
    edit_json(epic_path(cfab_dir) / "quests" / "q2" / "quest.json", lambda d: d.update(created_by_feature="f"))
    _import(cfab_dir, bundle_path)
    assert _quest(cfab_dir, "q2")["created_by_feature"] == "f"


def test_R8_T18_fr11_local_quest_naming_no_bundled_feature_is_byte_identical(cfab_dir: Path, source: Path,
                                                                            tmp_path: Path):
    bundle_path = make_epic_bundle(source, tmp_path / "V.zip")
    _recipient(cfab_dir)
    create_quest(cfab_dir, "E", "q5")
    create_feature(cfab_dir, "E", "h", "q5")
    q5 = epic_path(cfab_dir) / "quests" / "q5" / "quest.json"
    before = q5.read_bytes()
    extra = _import(cfab_dir, bundle_path)
    assert q5.read_bytes() == before
    assert extra["back_refs_removed"] == []


def test_R8_T19_fr11_delete_quest_succeeds_once_its_features_are_deleted(cfab_dir: Path, source: Path,
                                                                        tmp_path: Path):
    _import(cfab_dir, _shared_q1(source, cfab_dir, tmp_path))
    ok(invoke(cfab_dir, ["delete-feature", "E", "h"]))
    ok(invoke(cfab_dir, ["delete-feature", "E", "f"]))
    ok(invoke(cfab_dir, ["delete-quest", "E", "q1"]))
    assert not (epic_path(cfab_dir) / "quests" / "q1").exists()


def test_R8_T20_fr11_validate_is_clean_after_local_features_changed(cfab_dir: Path, source: Path,
                                                                   tmp_path: Path):
    bundle_path = _complete_q1_bundle(source, tmp_path)
    _pending_local_q1_with_h(cfab_dir)
    assert _import(cfab_dir, bundle_path)["local_features_updated"] == ["h"]
    validate_clean(cfab_dir)


def test_R8_T21_fr11_every_timestamp_the_apply_writes_is_one_value(cfab_dir: Path, source: Path, tmp_path: Path):
    complete_quest(source, "E", "q1")
    bundle_path = _f_drops_q2(source, cfab_dir, tmp_path)
    create_feature(cfab_dir, "E", "k", "q1")
    extra = _import(cfab_dir, bundle_path)
    assert extra["local_features_updated"] == ["k"] and extra["back_refs_removed"]
    epics = read_json_file(cfab_dir / "planning" / "epics.json")["epics"]
    stamps = {_feature(cfab_dir, "k")["updated_at"], _quest(cfab_dir, "q2")["updated_at"],
              read_json_file(epic_path(cfab_dir) / "epic.json")["updated_at"],
              next(e for e in epics if e["slug"] == "E")["updated_at"]}
    assert len(stamps) == 1


def test_R8_T22_fr11_changed_local_json_uses_the_store_format(cfab_dir: Path, source: Path, tmp_path: Path):
    bundle_path = _complete_q1_bundle(source, tmp_path)
    _pending_local_q1_with_h(cfab_dir)
    _import(cfab_dir, bundle_path)
    raw = (epic_path(cfab_dir) / "features" / "h" / "feature.json").read_text()
    assert json.loads(raw)["status"] == "ready"
    assert raw == json.dumps(json.loads(raw), indent=2, default=str) + "\n"


def _without_ref(root: Path, feature: str, quest: str) -> None:
    edit_json(epic_path(root) / "features" / feature / "feature.json",
              lambda d: d.update(quest_refs=[r for r in d["quest_refs"] if r["slug"] != quest]))
    edit_json(epic_path(root) / "quests" / quest / "quest.json",
              lambda d: d.update(referenced_by_features=[s for s in d["referenced_by_features"] if s != feature]))


def test_R8_T24_fr11_imported_quest_drops_a_local_back_ref_the_bundled_feature_no_longer_holds(
        cfab_dir: Path, source: Path, tmp_path: Path):
    _without_ref(source, "f", "q2")
    bundle_path = make_epic_bundle(source, tmp_path / "f-without-q2.zip", "--features", "f", "--quests", "q2")
    seed_epic_source(cfab_dir)
    assert _quest(cfab_dir, "q2")["referenced_by_features"] == ["f"]
    _import(cfab_dir, bundle_path)
    assert _quest(cfab_dir, "q2")["referenced_by_features"] == []
    validate_clean(cfab_dir)
    ok(invoke(cfab_dir, ["delete-quest", "E", "q2"]))


def test_R8_T25_fr11_imported_quest_gains_no_back_ref_for_a_local_feature_that_does_not_ref_it(
        cfab_dir: Path, source: Path, tmp_path: Path):
    bundle_path = make_epic_bundle(source, tmp_path / "f.zip", "--features", "f")
    assert json.loads(read_zip(bundle_path)["epic/quests/q1/quest.json"])["referenced_by_features"] == ["f", "g"]
    _recipient(cfab_dir)
    create_feature(cfab_dir, "E", "g")
    _import(cfab_dir, bundle_path)
    assert _quest(cfab_dir, "q1")["referenced_by_features"] == ["f"]
    validate_clean(cfab_dir)
