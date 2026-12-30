"""Items follow a feature: create-feature, delete-feature, show feature, joining and the text options."""

from __future__ import annotations

import json
import shutil

import pytest

from tests.backlog_support import register_project_entry, snapshot_tree
from tests.bundle_support import set_lock_timeout
from tests.index_engine_support import Held
from tests.shop_support import EPIC, FEATURE, Shop, fail_rename, frd_naming

ALL_SIX = [f"shop-api-{n}" for n in range(1, 7)]
PLAN = {"epic": EPIC, "feature": FEATURE}


@pytest.fixture
def shop(cfab_dir, tmp_path):
    store = Shop(cfab_dir, tmp_path)
    store.add_six()
    return store


def create(shop, items, frd, *extra, feature=FEATURE):
    return ["create-feature", EPIC, feature, "Export fixes", "--frd-file", "-", "--backlog-items", items, *extra], frd


def refuse(shop, items, frd, *extra, **expected):
    args, body = create(shop, items, frd, *extra)
    return shop.refused(*args, stdin=body, **expected)


def seed_roadmap(shop, feature=None):
    entry = {"id": "export", "title": "Export", "lane": "shop", "horizon": "now", "order": 0}
    entry.update({"feature": feature} if feature else {"stub_status": "idea"})
    doc = {"name": "Shop plan", "summary": None, "status": "active", "lanes": [{"id": "shop", "name": "Shop"}],
           "items": [entry], "asks": []}
    shop.ok("create-roadmap", EPIC, "shop-plan", "Shop plan", "--roadmap-file", "-", stdin=json.dumps(doc))
    return shop.dir / "planning" / "epics" / EPIC / "roadmaps" / "shop-plan" / "roadmap.json"


def test_R1_T1_create_feature_plans_all_six(shop):
    shop.make_feature(*ALL_SIX)
    for n in range(1, 7):
        assert (shop.item(n)["state"], shop.item(n)["plan"]) == ("planned", PLAN)


def test_R1_T2_create_feature_answers_with_the_items(shop):
    assert shop.make_feature(*ALL_SIX)["extra"]["backlog_items"] == ALL_SIX


def test_R1_T3_items_of_two_projects(shop):
    shop.second_project()
    shop.make_feature("shop-api-1", "cart-web-1")
    assert shop.item(1)["plan"] == shop.item("cart-web-1")["plan"] == PLAN


def test_R1_T4_projects_join_related_projects(shop):
    shop.second_project()
    args, body = create(shop, "shop-api-1,cart-web-1", frd_naming("shop-api-1", "cart-web-1"), "--related-projects", "shop-api")
    shop.ok(*args, stdin=body)
    assert sorted(json.loads((shop.feature_dir() / "feature.json").read_text())["related_projects"]) == ["cart-web", "shop-api"]


def test_R1_T5_item_by_unique_id(shop):
    args, body = create(shop, shop.item(2)["uid"], frd_naming("shop-api-2"))
    shop.ok(*args, stdin=body)
    assert shop.item(2)["plan"] == PLAN


def test_R1_T6_item_named_twice_is_linked_once(shop):
    args, body = create(shop, f"shop-api-1,shop-api-1,{shop.item(1)['uid']}", frd_naming("shop-api-1"))
    assert shop.ok(*args, stdin=body)["extra"]["backlog_items"] == ["shop-api-1"]
    assert [h["action"] for h in shop.item(1)["history"]].count("planned") == 1


def test_R1_T7_missing_from_the_criteria(shop):
    error = refuse(shop, ",".join(ALL_SIX), frd_naming(*ALL_SIX, criteria=ALL_SIX[:5]), reason="item_not_named")
    assert error["details"]["missing"] == [{"item": "shop-api-6", "section": "Acceptance Criteria"}]


def test_R1_T8_missing_from_the_requirements(shop):
    error = refuse(shop, ",".join(ALL_SIX), frd_naming(*ALL_SIX, requirements=ALL_SIX[:5]), reason="item_not_named")
    assert error["details"]["missing"] == [{"item": "shop-api-6", "section": "Requirements"}]


def test_R1_T9_refused_call_writes_nothing(shop):
    before = snapshot_tree(shop.dir / "backlogs"), snapshot_tree(shop.dir / "planning")
    refuse(shop, ",".join(ALL_SIX), frd_naming(*ALL_SIX, criteria=ALL_SIX[:5]), reason="item_not_named")
    assert (snapshot_tree(shop.dir / "backlogs"), snapshot_tree(shop.dir / "planning")) == before
    assert not shop.feature_dir().exists()


@pytest.mark.parametrize("section", ["Requirements", "Acceptance Criteria"])
def test_R1_T10_longer_number_is_not_the_name(shop, section):
    error = refuse(shop, "shop-api-1", frd_naming("shop-api-12"), reason="item_not_named")
    assert {"item": "shop-api-1", "section": section} in error["details"]["missing"]


def test_R1_T11_longer_project_is_not_the_name(shop):
    error = refuse(shop, "shop-api-1", frd_naming("my-shop-api-1"), reason="item_not_named")
    assert {m["item"] for m in error["details"]["missing"]} == {"shop-api-1"}


def test_R1_T12_name_in_a_fence_counts(shop):
    shop.make_feature("shop-api-1", frd="# F\n\n## Requirements\n\n```\nshop-api-1\n```\n\n## Acceptance Criteria\n\nshop-api-1 is gone.\n")
    assert shop.states(1) == ["planned"]


@pytest.mark.parametrize("fence", ["```", "~~~~"])
def test_R1_T13_heading_in_a_fence_does_not_end_the_section(shop, fence):
    shop.make_feature("shop-api-1", frd=f"# F\n\n## Requirements\n\n{fence}\n## Not a heading\n{fence}\n\nshop-api-1\n\n## Acceptance Criteria\n\nshop-api-1\n")
    assert shop.states(1) == ["planned"]


def test_R1_T14_lower_heading_stays_in_the_section(shop):
    shop.make_feature("shop-api-1", frd="# F\n\n## Requirements\n\n### Details\n\nshop-api-1\n\n## Acceptance Criteria\n\nshop-api-1\n")
    assert shop.states(1) == ["planned"]


def test_R1_T15_next_heading_ends_the_section(shop):
    error = refuse(shop, "shop-api-1", "# F\n\n## Requirements\n\nNone.\n\n## Notes\n\nshop-api-1\n\n## Acceptance Criteria\n\nshop-api-1\n",
                   reason="item_not_named")
    assert error["details"]["missing"] == [{"item": "shop-api-1", "section": "Requirements"}]


def test_R1_T16_unknown_item(shop):
    error = refuse(shop, "shop-api-1,shop-api-99", frd_naming("shop-api-1", "shop-api-99"), reason="unknown_item")
    assert error["details"]["items"] == ["shop-api-99"] and shop.states(1) == ["open"]


def test_R1_T17_item_that_is_not_open(shop):
    shop.make_feature(feature="other-fixes")
    shop.ok("backlog", "plan", "shop-api-1", "--feature", f"{EPIC}/other-fixes")
    for step in (["reopen", "shop-api-1"], ["close", "shop-api-1", "--commit", shop.start]), (["reopen", "shop-api-1"], ["dismiss", "shop-api-1", "--reason", "no"]), ():
        refuse(shop, "shop-api-1", frd_naming("shop-api-1"), reason="wrong_state")
        assert not shop.feature_dir().exists()
        for args in step:
            shop.ok("backlog", *args)


def test_R1_T18_joined_item(shop):
    shop.ok("backlog", "merge", "shop-api-3", "--into", "shop-api-4")
    refuse(shop, "shop-api-3", frd_naming("shop-api-3"), reason="item_is_merged")


def test_R1_T19_needs_an_frd_file(shop):
    shop.refused("create-feature", EPIC, FEATURE, "Export fixes", "--backlog-items", "shop-api-1", reason="frd_file_needed")
    assert shop.states(1) == ["open"]


def test_R1_T20_not_with_a_dev_frd(shop):
    refuse(shop, "shop-api-1", frd_naming("shop-api-1"), "--dev-frd", code="VALIDATION_ERROR", reason="bad_input")
    assert not shop.feature_dir().exists() and shop.states(1) == ["open"]


@pytest.mark.parametrize("items", ["", " , "])
def test_R1_T21_empty_list(shop, items):
    refuse(shop, items, frd_naming(), code="VALIDATION_ERROR", reason="bad_input")
    assert not shop.feature_dir().exists()


def test_R1_T22_roadmap_item_and_backlog_items(shop):
    roadmap = seed_roadmap(shop)
    args, body = create(shop, "shop-api-1", frd_naming("shop-api-1"), "--roadmap-item", "shop-plan/export")
    extra = shop.ok(*args, stdin=body)["extra"]
    assert extra["backlog_items"] == ["shop-api-1"] and extra["roadmap_item"]["item"] == "export"
    assert json.loads(roadmap.read_text())["items"][0]["feature"] == FEATURE and shop.item(1)["plan"] == PLAN


def test_R1_T23_refused_roadmap_link_leaves_items_open(shop):
    shop.make_feature(feature="other-fixes")
    seed_roadmap(shop, feature="other-fixes")
    refuse(shop, "shop-api-1", frd_naming("shop-api-1"), "--roadmap-item", "shop-plan/export", reason="item_already_linked")
    assert shop.states(1) == ["open"] and not shop.feature_dir().exists()


def test_R1_T24_refused_item_leaves_the_roadmap(shop):
    roadmap = seed_roadmap(shop)
    shop.ok("backlog", "dismiss", "shop-api-1", "--reason", "no")
    before = roadmap.read_bytes()
    refuse(shop, "shop-api-1", frd_naming("shop-api-1"), "--roadmap-item", "shop-plan/export", reason="wrong_state")
    assert roadmap.read_bytes() == before


def test_R1_T25_state_that_changes_before_the_lock(shop, monkeypatch):
    from cfab_cli.verbs.planning import feature as verb

    real = verb.Transaction

    def late(cfab_dir, lock_files):
        monkeypatch.setattr(verb, "Transaction", real)
        shop.ok("backlog", "dismiss", "shop-api-1", "--reason", "no")
        return real(cfab_dir, lock_files=lock_files)

    monkeypatch.setattr(verb, "Transaction", late)
    refuse(shop, "shop-api-1", frd_naming("shop-api-1"), reason="wrong_state")
    assert shop.states(1) == ["dismissed"] and not shop.feature_dir().exists()


def test_R1_T26_held_lock_at_create_feature(shop, monkeypatch):
    before = shop.item_file("shop-api-1").read_bytes()
    set_lock_timeout(monkeypatch, 0.2)
    held = Held(shop.dir / "backlogs" / "shop-api" / "backlog.json")
    try:
        refuse(shop, "shop-api-1", frd_naming("shop-api-1"), code="LOCK_TIMEOUT")
    finally:
        held.release()
    assert shop.item_file("shop-api-1").read_bytes() == before and not shop.feature_dir().exists()


def test_R1_T27_write_fault_leaves_neither(shop, monkeypatch):
    epic = shop.dir / "planning" / "epics" / EPIC / "epic.json"
    before = shop.item_file("shop-api-1").read_bytes(), epic.read_bytes()
    fail_rename(monkeypatch, shop.item_file("shop-api-1"))
    refuse(shop, "shop-api-1", frd_naming("shop-api-1"), code="IO_ERROR")
    assert (shop.item_file("shop-api-1").read_bytes(), epic.read_bytes()) == before


def test_R1_T28_without_items_no_backlog_is_touched(shop):
    for lock in (shop.dir / "backlogs").rglob("*.lock"):
        lock.unlink()
    before = snapshot_tree(shop.dir / "backlogs")
    answer = shop.make_feature()
    assert "extra" not in answer and snapshot_tree(shop.dir / "backlogs") == before
    assert not list((shop.dir / "backlogs").rglob("*.lock"))
    assert sorted(p.name for p in shop.feature_dir().iterdir()) == ["description.md", "feature.json", "frd.md"]


def planned_three(shop):
    shop.make_feature("shop-api-1", "shop-api-3", "shop-api-4")


def test_R1_T29_delete_feature_puts_items_back(shop):
    planned_three(shop)
    shop.ok("delete-feature", EPIC, FEATURE)
    for n in (1, 3, 4):
        assert (shop.item(n)["state"], shop.item(n)["plan"], shop.note(n)) == ("open", None, "Its feature Export fixes was deleted")


def test_R1_T30_delete_feature_names_them(shop):
    planned_three(shop)
    assert shop.ok("delete-feature", EPIC, FEATURE)["extra"]["reopened_items"] == ["shop-api-1", "shop-api-3", "shop-api-4"]


def test_R1_T31_fixed_item_stays_fixed(shop):
    planned_three(shop)
    shop.ok("backlog", "close", "shop-api-2", "--feature", f"{EPIC}/{FEATURE}")
    before = shop.item_file("shop-api-2").read_bytes()
    assert "shop-api-2" not in shop.ok("delete-feature", EPIC, FEATURE)["extra"]["reopened_items"]
    assert shop.item_file("shop-api-2").read_bytes() == before


def test_R1_T32_same_slug_in_another_epic(shop):
    shop.ok("create-epic", "other-epic", "Other")
    planned_three(shop)
    shop.make_feature("shop-api-5", epic="other-epic")
    shop.ok("delete-feature", EPIC, FEATURE)
    assert shop.item(5)["plan"] == {"epic": "other-epic", "feature": FEATURE}


def test_R1_T33_unreadable_backlog_is_skipped(shop):
    shop.second_project()
    shop.make_feature("shop-api-1")
    (shop.dir / "backlogs" / "cart-web" / "backlog.json").write_text("{")
    extra = shop.ok("delete-feature", EPIC, FEATURE)["extra"]
    assert extra["backlogs_skipped"] == [{"project_id": "cart-web", "reason": "unreadable_backlog"}]
    assert shop.states(1) == ["open"] and not shop.feature_dir().exists()


def test_R1_T34_project_without_a_backlog(shop):
    register_project_entry(shop.dir, "stock-api")
    shop.make_feature()
    assert shop.ok("delete-feature", EPIC, FEATURE)["extra"]["reopened_items"] == []
    assert not (shop.dir / "backlogs" / "stock-api").exists()


def test_R1_T35_held_lock_at_delete_feature(shop, monkeypatch):
    shop.make_feature("shop-api-1")
    set_lock_timeout(monkeypatch, 0.2)
    held = Held(shop.dir / "backlogs" / "shop-api" / "backlog.json")
    try:
        shop.refused("delete-feature", EPIC, FEATURE, code="LOCK_TIMEOUT")
    finally:
        held.release()
    assert shop.feature_dir().is_dir() and shop.states(1) == ["planned"]


def test_R1_T36_archiving_leaves_items_planned(shop):
    shop.make_feature("shop-api-1")
    before = shop.item_file("shop-api-1").read_bytes()
    for verb in ("archive-feature", "unarchive-feature"):
        shop.ok(verb, EPIC, FEATURE)
        assert shop.item_file("shop-api-1").read_bytes() == before


@pytest.mark.parametrize("way", ["file", "stdin"])
def test_R1_T37_reopen_takes_a_note_file(shop, way):
    shop.make_feature("shop-api-2")
    note = shop.tmp / "note.txt"
    note.write_text("Taken out of Export fixes\n")
    shop.ok("backlog", "reopen", "shop-api-2", "--note-file", str(note) if way == "file" else "-", stdin=note.read_text())
    assert shop.states(2) == ["open"] and shop.note(2) == "Taken out of Export fixes"


def test_R1_T38_close_takes_a_note_file(shop):
    note = shop.tmp / "note.txt"
    note.write_text("Done by hand")
    shop.ok("backlog", "close", "shop-api-2", "--commit", shop.start, "--note-file", str(note))
    assert shop.states(2) == ["fixed"] and shop.item(2)["resolution"]["note"] == "Done by hand"


def test_R1_T39_dismiss_takes_a_reason_file(shop):
    reason = shop.tmp / "reason.txt"
    reason.write_text("Not wanted")
    shop.ok("backlog", "dismiss", "shop-api-2", "--reason-file", str(reason))
    assert shop.states(2) == ["dismissed"] and shop.item(2)["resolution"]["reason"] == "Not wanted"


@pytest.mark.parametrize("args", [["reopen", "shop-api-2", "--note", "a", "--note-file", "-"],
                                  ["close", "shop-api-1", "--commit", "START", "--note", "a", "--note-file", "-"],
                                  ["dismiss", "shop-api-1", "--reason", "a", "--reason-file", "-"]])
def test_R1_T40_option_and_file_exclude_each_other(shop, args):
    shop.make_feature("shop-api-2")
    before = snapshot_tree(shop.dir / "backlogs")
    shop.refused("backlog", *[shop.start if a == "START" else a for a in args], stdin="b", code="VALIDATION_ERROR")
    assert snapshot_tree(shop.dir / "backlogs") == before


def test_R1_T41_dismiss_without_a_reason(shop):
    shop.refused("backlog", "dismiss", "shop-api-1", code="VALIDATION_ERROR", reason="reason_missing")
    assert shop.states(1) == ["open"]


def test_R1_T42_blank_reason_file(shop):
    shop.refused("backlog", "dismiss", "shop-api-1", "--reason-file", "-", stdin="  \n", reason="reason_missing")
    assert shop.states(1) == ["open"]


def test_R1_T43_text_file_that_is_not_there(shop):
    shop.make_feature("shop-api-2")
    shop.refused("backlog", "reopen", "shop-api-2", "--note-file", str(shop.tmp / "none.txt"), code="VALIDATION_ERROR")
    assert shop.states(2) == ["planned"]


def test_R1_T44_planned_into_open(shop):
    shop.make_feature("shop-api-3")
    shop.refused("backlog", "merge", "shop-api-3", "--into", "shop-api-2", reason="merge_loses_plan")
    assert shop.states(3) == ["planned"] and shop.item(3)["merged_into"] is None


def test_R1_T45_planned_into_another_feature(shop):
    shop.make_feature("shop-api-3")
    shop.make_feature("shop-api-2", feature="other-fixes")
    shop.refused("backlog", "merge", "shop-api-3", "--into", "shop-api-2", reason="merge_loses_plan")


def test_R1_T46_two_of_the_same_feature(shop):
    shop.make_feature("shop-api-3", "shop-api-2")
    shop.ok("backlog", "merge", "shop-api-3", "--into", "shop-api-2")
    assert shop.item(3)["merged_into"] == 2 and shop.states(2) == ["planned"]


def test_R1_T47_open_into_planned(shop):
    shop.make_feature("shop-api-3")
    shop.ok("backlog", "merge", "shop-api-2", "--into", "shop-api-3")
    assert shop.item(2)["merged_into"] == 3 and shop.states(3) == ["planned"]


def show(shop, feature=FEATURE):
    return shop.ok("show", "feature", EPIC, feature)["backlog_items"]


def test_R1_T48_show_feature_lists_planned_and_closed(shop):
    shop.make_feature("shop-api-1")
    shop.ok("backlog", "close", "shop-api-2", "--feature", f"{EPIC}/{FEATURE}")
    assert show(shop) == [
        {"item": "shop-api-1", "title": "The order export stops after 1000 orders", "impact": "high", "state": "planned"},
        {"item": "shop-api-2", "title": "A coupon can be used twice at the same moment", "impact": "high", "state": "fixed"},
    ]


def test_R1_T49_taken_out_is_not_listed(shop):
    shop.make_feature("shop-api-1", "shop-api-2")
    shop.ok("backlog", "reopen", "shop-api-2")
    assert [row["item"] for row in show(shop)] == ["shop-api-1"]


def test_R1_T50_context_feature_carries_the_same(shop):
    shop.make_feature("shop-api-1")
    shop.plan()
    for target in ("rd", "plan", "factory"):
        assert shop.ok("context", "feature", EPIC, FEATURE, "--for", target)["feature"]["backlog_items"] == show(shop) != []


def test_R1_T51_feature_without_items(shop):
    shop.make_feature()
    assert show(shop) == []


def test_R1_T52_feature_file_stores_no_items(shop):
    shop.make_feature("shop-api-1")
    text = (shop.feature_dir() / "feature.json").read_text()
    assert "backlog_items" not in json.loads(text) and "shop-api-1" not in text


def test_R1_T53_plan_whose_feature_is_gone(shop):
    shop.make_feature("shop-api-1")
    epic = shop.dir / "planning" / "epics" / EPIC / "epic.json"
    data = json.loads(epic.read_text())
    epic.write_text(json.dumps({**data, "features": []}))
    shutil.rmtree(shop.feature_dir())
    _code, env = shop.run("validate")
    assert "shop-api" not in json.dumps(env)
    assert shop.ok("backlog", "show", "shop-api-1")["items"][0]["feature_missing"] is True


def test_joined_items_of_a_deleted_feature_are_opened_but_not_named(shop):
    shop.make_feature("shop-api-3", "shop-api-2")
    shop.ok("backlog", "merge", "shop-api-3", "--into", "shop-api-2")
    assert [row["item"] for row in show(shop)] == ["shop-api-2"]
    assert shop.ok("delete-feature", EPIC, FEATURE)["extra"]["reopened_items"] == ["shop-api-2"]
    assert shop.states(2, 3) == ["open", "open"]


def test_item_planned_between_scan_and_lock_is_put_back(shop, monkeypatch):
    from cfab_cli.verbs.planning import delete as verb

    shop.second_project()
    shop.make_feature("shop-api-1")
    real = verb.Transaction

    def late(cfab_dir, lock_files):
        monkeypatch.setattr(verb, "Transaction", real)
        shop.ok("backlog", "plan", "cart-web-1", "--feature", f"{EPIC}/{FEATURE}")
        return real(cfab_dir, lock_files=lock_files)

    monkeypatch.setattr(verb, "Transaction", late)
    assert shop.ok("delete-feature", EPIC, FEATURE)["extra"]["reopened_items"] == ["cart-web-1", "shop-api-1"]


@pytest.mark.parametrize("title", ["## 3. Requirements", "## Requirements:", "# REQUIREMENTS ##"])
def test_section_titles_with_numbers_and_marks(title):
    from cfab_cli.verbs.planning.feature import _section_text

    assert "shop-api-1" in _section_text(f"# Doc\n{title}\nshop-api-1\n", "Requirements")
