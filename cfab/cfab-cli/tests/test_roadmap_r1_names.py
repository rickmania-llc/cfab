"""Roadmap names: slugs, document names, epic arguments, lane and item ids."""

from __future__ import annotations

import pytest

from cfab_cli.views import roadmap_model as rm


def test_R1_T1_fr1_slug_and_doc_name_accept_valid_names():
    for name in ("release-2", "a", "0x", "a" + "b" * 63):
        assert rm.is_roadmap_slug(name), name
        assert rm.is_doc_name(name), name


@pytest.mark.parametrize("slug", ["Main", "-x", "a/b", "..", "", "a" * 65])
def test_R1_T2_fr1_slug_rule_rejects_bad_slugs(slug):
    assert not rm.is_roadmap_slug(slug)


@pytest.mark.parametrize("name", ["Doc", "a.b", "notes.md", "-x"])
def test_R1_T3_fr1_doc_name_rule_rejects_bad_names(name):
    assert not rm.is_doc_name(name)


@pytest.mark.parametrize("epic", ["cfab-v2", "E", "a.b_c", "Epic9"])
def test_R1_T4_fr1_safe_epic_accepts_registry_slugs(epic):
    assert rm.safe_epic(epic)


@pytest.mark.parametrize("epic", ["../x", "..", "a..b", ".x", "", "a/b", "-x"])
def test_R1_T5_fr1_safe_epic_rejects_traversal(epic):
    assert not rm.safe_epic(epic)


def test_R1_T6_fr1_lane_and_item_id_rules():
    lanes = {"billing": True, "a" * 32: True, "a" * 33: False, "Billing": False, "-b": False}
    for lane_id, ok in lanes.items():
        assert rm.is_lane_id(lane_id) is ok, lane_id
    items = {
        "F4b": True, "Q-3": True, "a.b_c": True, "A" * 32: True,
        "A" * 33: False, "a..b": False, ".x": False, "-x": False,
    }
    for item_id, ok in items.items():
        assert rm.is_item_id(item_id) is ok, item_id


def test_fr1_trailing_newline_fails_every_name_rule():
    assert not rm.is_roadmap_slug("abc\n")
    assert not rm.is_doc_name("notes\n")
    assert not rm.is_lane_id("x\n")
    assert not rm.is_item_id("A\n")
    assert not rm.safe_epic("E\n")

def test_R4_T32_fr1_document_and_log_writes_leave_registries_untouched(cfab_dir, tmp_path):
    from tests.roadmap_support import append_log, create, invoke, registries, seed, write_doc

    seed(cfab_dir)
    assert create(cfab_dir, tmp_path)[0] == 0
    before = registries(cfab_dir)
    assert write_doc(cfab_dir, tmp_path, "backlog", b"# B\n")[0] == 0
    assert invoke(cfab_dir, ["delete-roadmap-doc", "E", "main", "backlog"])[0] == 0
    assert append_log(cfab_dir, tmp_path, {"summary": "s"})[0] == 0
    assert registries(cfab_dir) == before


def test_R5_T45_fr1_leftover_folder_absent_from_list(cfab_dir, tmp_path):
    from tests.roadmap_support import create, envelope, roadmap_dir, seed

    seed(cfab_dir)
    assert create(cfab_dir, tmp_path)[0] == 0
    (roadmap_dir(cfab_dir, "old") / "docs").mkdir(parents=True)
    data = envelope(cfab_dir, ["list", "roadmaps"])["data"]
    assert [(e["epic"], e["slug"]) for e in data] == [("E", "main")]


def test_R8_T36_fr1_refine_leaves_registries_untouched(cfab_dir, tmp_path):
    from tests.roadmap_support import create, refine, registries, seed, show

    seed(cfab_dir)
    assert create(cfab_dir, tmp_path)[0] == 0
    before = registries(cfab_dir)
    data = show(cfab_dir)
    data["name"] = "Renamed"
    assert refine(cfab_dir, data)[0] == 0
    assert registries(cfab_dir) == before


def test_R3_T5_fr6_seed_written_and_registries_untouched(cfab_dir, tmp_path):
    import json

    from tests.roadmap_support import ask, create, item, lane, registries, roadmap_dir, seed

    seed(cfab_dir)
    before = registries(cfab_dir)
    five_item_seed = {
        "lanes": [lane(), lane("sms", "SMS")],
        "items": [item(f"F{i}", lane_id="billing" if i < 3 else "sms") for i in range(1, 6)],
        "asks": [ask("Q-1", items=["F1"])],
    }
    code, _env = create(cfab_dir, tmp_path, five_item_seed)
    assert code == 0
    data = json.loads((roadmap_dir(cfab_dir) / "roadmap.json").read_text(encoding="utf-8"))
    assert len(data["lanes"]) == 2 and len(data["asks"]) == 1
    assert [i["id"] for i in data["items"]] == ["F1", "F2", "F3", "F4", "F5"]
    assert registries(cfab_dir) == before


def test_R3_T14_fr6_traversal_epic_is_unknown(cfab_dir, tmp_path):
    from tests.roadmap_support import create, seed

    seed(cfab_dir)
    sibling = cfab_dir / "planning" / "x"
    sibling.mkdir()
    epics_before = sorted(p.name for p in (cfab_dir / "planning" / "epics").iterdir())
    code, env = create(cfab_dir, tmp_path, epic="../x")
    assert code == 1 and env["error"]["code"] == "PRECONDITION_ERROR"
    assert "available_epics" in env["error"]["details"]
    assert list(sibling.iterdir()) == []
    assert sorted(p.name for p in (cfab_dir / "planning" / "epics").iterdir()) == epics_before


@pytest.mark.parametrize("slug", ["Main", "-x", "a/b", "..", "a" * 65])
def test_R3_T17_fr6_bad_slug_is_bad_name(cfab_dir, tmp_path, slug):
    from tests.bundle_support import tree_without_locks
    from tests.roadmap_support import create, epic_dir, seed

    seed(cfab_dir)
    before = tree_without_locks(cfab_dir / "planning")
    code, env = create(cfab_dir, tmp_path, slug=slug)
    assert code == 1 and env["error"]["code"] == "VALIDATION_ERROR"
    assert env["error"]["details"]["reason"] == "bad_name"
    assert tree_without_locks(cfab_dir / "planning") == before
    assert not (epic_dir(cfab_dir) / "roadmaps").exists()


def test_fr6_trailing_newline_slug_is_bad_name(cfab_dir, tmp_path):
    from tests.bundle_support import tree_without_locks
    from tests.roadmap_support import create, epic_dir, seed

    seed(cfab_dir)
    before = tree_without_locks(cfab_dir / "planning")
    code, env = create(cfab_dir, tmp_path, slug="nl\n")
    assert code == 1 and env["error"]["code"] == "VALIDATION_ERROR"
    assert env["error"]["details"]["reason"] == "bad_name"
    assert tree_without_locks(cfab_dir / "planning") == before
    assert not (epic_dir(cfab_dir) / "roadmaps").exists()

def test_R4_T9_fr8_unknown_roadmap_lists_available(cfab_dir, tmp_path):
    from tests.roadmap_support import create, roadmap_dir, seed, write_doc

    seed(cfab_dir)
    assert create(cfab_dir, tmp_path)[0] == 0
    assert create(cfab_dir, tmp_path, slug="alpha", name="Alpha")[0] == 0
    (roadmap_dir(cfab_dir, "old") / "docs").mkdir(parents=True)
    code, env = write_doc(cfab_dir, tmp_path, "backlog", b"# B\n", roadmap="nope")
    assert code == 1 and env["error"]["code"] == "PRECONDITION_ERROR"
    assert env["error"]["details"]["available_roadmaps"] == ["alpha", "main"]
