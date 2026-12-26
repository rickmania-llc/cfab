"""create-feature --roadmap-item."""

from __future__ import annotations

import json
import os
import shutil

import pytest

from tests.bundle_support import set_lock_timeout, tree_without_locks
from tests.index_engine_support import Held
from tests.roadmap_support import (
    create, edit_roadmap, envelope, epic_dir, feature_file, invoke, item, lane, registries, roadmap_dir, seed,
)


def roadmap_path(cfab_dir, slug="main"):
    return roadmap_dir(cfab_dir, slug) / "roadmap.json"


def stored_item(cfab_dir, item_id, slug="main"):
    data = json.loads(roadmap_path(cfab_dir, slug).read_text())
    return next(e for e in data["items"] if e["id"] == item_id)


@pytest.fixture
def store(cfab_dir, tmp_path):
    seed(cfab_dir)
    data = {"lanes": [lane()], "items": [item("F1"), item("F4b", horizon="next", stub_status="startable")]}
    assert create(cfab_dir, tmp_path, data)[0] == 0
    return cfab_dir


def promote(cfab_dir, slug="f", value="main/F4b", *flags):
    return invoke(cfab_dir, ["create-feature", "E", slug, slug.upper(), *flags, "--roadmap-item", value])


def no_feature(cfab_dir, slug):
    return not feature_file(cfab_dir, slug).exists()


def test_R9_T1_fr11_create_and_link_in_one_call(store):
    before = json.loads(roadmap_path(store).read_text())
    code, _env = promote(store)
    assert code == 0 and feature_file(store, "f").is_file()
    entry = stored_item(store, "F4b")
    assert entry["feature"] == "f" and "stub_status" not in entry
    after = json.loads(roadmap_path(store).read_text())
    assert after["updated_at"] >= before["updated_at"] and after["created_at"] == before["created_at"]


def test_R9_T2_fr11_files_touched_names_roadmap(store):
    _code, env = promote(store)
    assert any(p.endswith("roadmaps/main/roadmap.json") for p in env["post_cascade"]["files_touched"])


def test_R9_T3_fr11_extra_names_stored_spelling(store):
    _code, env = promote(store, value="main/f4b")
    assert env["post_cascade"]["extra"]["roadmap_item"] == {"roadmap": "main", "item": "F4b",
                                                            "previous_stub_status": "startable"}
    assert stored_item(store, "F4b")["feature"] == "f"
    assert [e["id"] for e in json.loads(roadmap_path(store).read_text())["items"]] == ["F1", "F4b"]


def test_R9_T5_fr11_show_feature_lists_the_item(store):
    promote(store)
    data = envelope(store, ["show", "feature", "E", "f"])["data"]
    assert data["roadmap_items"] == [{"roadmap": "main", "roadmap_name": "Main", "item": "F4b", "title": "Item F4b",
                                      "lane": "billing", "lane_name": "Billing", "horizon": "next",
                                      "status": "in_planning", "column": "next"}]
    assert data["roadmap_issues"] == []


def test_R9_T6_fr11_dev_frd_links_the_same_way(cfab_dir, tmp_path):
    seed(cfab_dir)
    create(cfab_dir, tmp_path, {"lanes": [lane()], "items": [item("F4b", stub_status="idea")]})
    code, env = invoke(cfab_dir, ["create-feature", "E", "d", "D", "--dev-frd", "--roadmap-item", "main/F4b"])
    assert code == 0
    assert json.loads(feature_file(cfab_dir, "d").read_text())["type"] == "dev_frd"
    entry = stored_item(cfab_dir, "F4b")
    assert entry["feature"] == "d" and "stub_status" not in entry
    assert env["post_cascade"]["extra"]["roadmap_item"]["previous_stub_status"] == "idea"


def test_R9_T7_fr11_second_link_is_item_already_linked(store):
    assert promote(store)[0] == 0
    pinned = [roadmap_path(store).read_bytes(), *registries(store)]
    code, env = promote(store, "g")
    assert code == 1 and env["error"]["code"] == "PRECONDITION_ERROR"
    assert env["error"]["details"]["reason"] == "item_already_linked" and env["error"]["details"]["feature"] == "f"
    assert no_feature(store, "g")
    assert [roadmap_path(store).read_bytes(), *registries(store)] == pinned


@pytest.mark.parametrize("value", ["main", "main/F4b/x", "Main/F4b", "main/", "main/a..b"])
def test_R9_T8_fr11_bad_roadmap_item(store, value):
    code, env = promote(store, value=value)
    assert code == 1 and env["error"]["code"] == "VALIDATION_ERROR"
    assert env["error"]["details"]["reason"] == "bad_roadmap_item"
    assert no_feature(store, "f")


def test_R9_T9_fr11_unknown_roadmap(store, tmp_path):
    create(store, tmp_path, slug="alpha", name="Alpha")
    code, env = promote(store, value="nope/F4b")
    assert code == 1 and env["error"]["code"] == "PRECONDITION_ERROR"
    assert env["error"]["details"]["available_roadmaps"] == ["alpha", "main"]
    assert no_feature(store, "f")


def test_R9_T10_fr11_unknown_item(cfab_dir, tmp_path):
    seed(cfab_dir)
    create(cfab_dir, tmp_path, {"lanes": [lane()], "items": [item("F5"), item("F4b"), item("F1")]})
    code, env = promote(cfab_dir, value="main/ZZ")
    assert code == 1 and env["error"]["code"] == "PRECONDITION_ERROR"
    assert env["error"]["details"]["available_items"] == ["F5", "F4b", "F1"]
    assert no_feature(cfab_dir, "f")


def test_R9_T11_fr11_invalid_roadmap(store):
    edit_roadmap(store, lambda d: d["items"][0].update(lane="nope"))
    before = roadmap_path(store).read_bytes()
    code, env = promote(store)
    assert code == 1 and env["error"]["code"] == "INTEGRITY_ERROR"
    assert env["error"]["details"]["reason"] == "roadmap_invalid"
    assert "unknown_lane" in [p["reason"] for p in env["error"]["details"]["problems"]]
    assert no_feature(store, "f") and roadmap_path(store).read_bytes() == before


def test_R9_T12_fr11_unparseable_roadmap(store):
    roadmap_path(store).write_text("{")
    code, env = promote(store)
    assert code == 1 and env["error"]["code"] == "INTEGRITY_ERROR"
    assert env["error"]["details"]["reason"] == "roadmap_invalid"
    assert "unreadable" in [p["reason"] for p in env["error"]["details"]["problems"]]
    assert no_feature(store, "f")


def test_R9_T13_fr11_newer_roadmap(store):
    edit_roadmap(store, lambda d: d.update(schema_version=2))
    code, env = promote(store)
    assert code == 1 and env["error"]["code"] == "PRECONDITION_ERROR"
    assert env["error"]["details"]["reason"] == "newer_schema"
    assert no_feature(store, "f")


def test_R9_T14_fr11_stale_link_to_the_new_slug(store):
    edit_roadmap(store, lambda d: (d["items"][0].pop("stub_status"), d["items"][0].update(feature="f")))
    before = roadmap_path(store).read_bytes()
    code, env = promote(store)
    assert code == 1 and env["error"]["code"] == "PRECONDITION_ERROR"
    assert "feature_linked_twice" in [p["reason"] for p in env["error"]["details"]["problems"]]
    assert no_feature(store, "f") and roadmap_path(store).read_bytes() == before


def test_R9_T15_fr11_dangling_link_elsewhere_does_not_block(cfab_dir, tmp_path):
    seed(cfab_dir, {"gone": "ready"})
    create(cfab_dir, tmp_path, {"lanes": [lane()], "items": [item("F1", feature="gone"), item("F4b")]})
    shutil.rmtree(epic_dir(cfab_dir) / "features" / "gone")
    assert promote(cfab_dir)[0] == 0
    assert stored_item(cfab_dir, "F4b")["feature"] == "f" and feature_file(cfab_dir, "f").is_file()
    assert stored_item(cfab_dir, "F1")["feature"] == "gone"


def test_R9_T16_fr11_commit_failure_leaves_neither(store, monkeypatch):
    before = tree_without_locks(store / "planning")
    pinned = [roadmap_path(store).read_bytes(), *registries(store)]
    target = feature_file(store, "f")
    real_replace = os.replace

    # Only the rename onto feature.json fails; the rollback's own os.replace calls must still work.
    def failing_replace(src, dst, *args, **kwargs):
        if str(src).endswith(".tmp") and os.fspath(dst) == str(target):
            raise OSError("disk full")
        return real_replace(src, dst, *args, **kwargs)

    monkeypatch.setattr(os, "replace", failing_replace)
    code, _env = promote(store)
    monkeypatch.setattr(os, "replace", real_replace)
    assert code != 0
    assert not target.exists()
    assert [roadmap_path(store).read_bytes(), *registries(store)] == pinned
    assert tree_without_locks(store / "planning") == before


def test_R9_T17_fr11_without_the_flag_nothing_changes(store):
    before = roadmap_path(store).read_bytes()
    code, env = invoke(store, ["create-feature", "E", "f", "F"])
    assert code == 0 and "extra" not in env["post_cascade"]
    assert not any("roadmaps" in p for p in env["post_cascade"]["files_touched"])
    assert roadmap_path(store).read_bytes() == before


def test_R9_T18_fr11_existing_refusals_unchanged(store):
    envelope(store, ["create-feature", "E", "f", "F"])
    for args in (["create-feature", "E", "f", "Again"], ["create-feature", "nope", "g", "G"]):
        code, env = invoke(store, args)
        assert code == 1 and env["error"]["code"] == "PRECONDITION_ERROR"


def test_R9_T19_fr11_lock_timeout_stays_io_error(store, monkeypatch):
    before = roadmap_path(store).read_bytes()
    set_lock_timeout(monkeypatch, 0.2)
    held = Held(epic_dir(store) / "epic.json")
    try:
        code, env = promote(store)
    finally:
        held.release()
    assert code == 2 and env["error"]["code"] == "IO_ERROR"
    assert no_feature(store, "f") and roadmap_path(store).read_bytes() == before


def test_R9_T20_fr11_empty_roadmap_item_is_bad_roadmap_item(store):
    code, env = promote(store, value="")
    assert code == 1 and env["error"]["code"] == "VALIDATION_ERROR"
    assert env["error"]["details"]["reason"] == "bad_roadmap_item"
    assert no_feature(store, "f")
