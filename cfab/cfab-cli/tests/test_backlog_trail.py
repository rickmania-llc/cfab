"""What a run or a feature did to backlog items, and the numbers of a project."""

from __future__ import annotations

import json
import shutil

import pytest

from tests.backlog_support import commit_changes, register_project_entry, snapshot_tree
from tests.shop_support import EPIC, FEATURE, RUN_A, RUN_B, Shop, gone, six_entries, write_json

ALL_SIX = [f"shop-api-{n}" for n in range(1, 7)]


@pytest.fixture
def shop(cfab_dir, tmp_path):
    return Shop(cfab_dir, tmp_path)


@pytest.fixture
def ran(shop):
    """Six planned items, one repair on dev-a, and run A recorded."""
    shop.add_six()
    shop.make_feature(*ALL_SIX)
    shop.plan()
    shop.tip = shop.commit_on("dev-a", "src/export.py", "def export_orders(orders):\n    return list(orders)\n")
    shop.start_run(cases={"M-1": "pass"})
    shop.record_run()
    return shop


def add(shop, *impacts, project="shop-api"):
    shop.add([{"title": f"Case {n}: part {n} is wrong", "type": "bug", "impact": impact}
              for n, impact in enumerate(impacts, 1)], project)


def counts(shop, *names):
    return {row["project_id"]: row for row in shop.ok("backlog", "counts", *names)["projects"]}


def plan(shop, *numbers):
    if not shop.feature_dir().exists():
        shop.make_feature()
    shop.ok("backlog", "plan", *(f"shop-api-{n}" for n in numbers), "--feature", f"{EPIC}/{FEATURE}")


def trail(shop, run=RUN_A):
    return shop.ok("backlog", "trail", "--run", run)


def row(rows, item):
    return next(r for r in rows if r["item"] == item)


def sight(shop, number, run=RUN_A, finding="B-2", first=False):
    """Give an item a sighting of a run, as filing writes it."""
    item = shop.item(number)
    seen = {"at": "2026-01-02T03:04:05Z", "title": item["title"], "source": {"kind": "run", "run_id": run, "finding": finding}}
    shop.edit_item(f"shop-api-{number}", sightings=[seen] if first else [*item["sightings"], seen])


def test_R3_T1_counts_by_state(shop):
    add(shop, *["low"] * 10)
    plan(shop, 7, 8)
    shop.ok("backlog", "close", "shop-api-9", "--commit", shop.start)
    shop.ok("backlog", "dismiss", "shop-api-10", "--reason", "No.")
    got = counts(shop, "shop-api")["shop-api"]
    assert [got[k] for k in ("open", "planned", "fixed", "dismissed", "all")] == [6, 2, 1, 1, 10]


def test_R3_T2_open_items_by_impact(shop):
    add(shop, "critical", "high", "high", "medium", "medium", "low", "critical")
    plan(shop, 7)
    assert counts(shop, "shop-api")["shop-api"]["open_by_impact"] == {"critical": 1, "high": 2, "medium": 2, "low": 1}


def test_R3_T3_all_projects(shop):
    register_project_entry(shop.dir, "stock-api", None)
    add(shop, "low")
    shutil.copytree(shop.dir / "backlogs" / "shop-api", shop.dir / "backlogs" / "old-shop")
    meta = shop.dir / "backlogs" / "old-shop" / "backlog.json"
    write_json(meta, {**json.loads(meta.read_text()), "project_id": "old-shop"})
    assert set(counts(shop)) == {"shop-api", "stock-api", "old-shop"}


def test_R3_T4_project_without_a_backlog(shop):
    register_project_entry(shop.dir, "stock-api", None)
    got = counts(shop, "stock-api")["stock-api"]
    assert [got[k] for k in ("open", "planned", "fixed", "dismissed", "all", "maybe_pairs", "proposals")] == [0] * 6 + [[]]


def test_R3_T5_broken_backlog(shop):
    shop.add_six()
    folder = shop.dir / "backlogs" / "mail-jobs"
    folder.mkdir()
    (folder / "backlog.json").write_text("{")
    got = counts(shop)
    assert set(got["mail-jobs"]) == {"project_id", "problem"} and got["shop-api"]["open"] == 6


def test_R3_T6_unknown_project(shop):
    shop.refused("backlog", "counts", "nowhere", reason="unknown_project")


def test_R3_T7_counts_write_nothing(shop):
    before = snapshot_tree(shop.dir)
    folders = {p for p in shop.dir.rglob("*")}
    counts(shop)
    assert snapshot_tree(shop.dir) == before and {p for p in shop.dir.rglob("*")} == folders


@pytest.fixture
def pairs(shop):
    add(shop, *["low"] * 8)

    def point(**to):
        for number, others in to.items():
            shop.edit_item(f"shop-api-{number[1:]}", maybe_same_as=others)
        return counts(shop, "shop-api")["shop-api"]["maybe_pairs"]

    shop.point = point
    return shop


def test_R3_T8_one_way(pairs):
    assert pairs.point(n7=[2]) == 1


def test_R3_T9_both_ways(pairs):
    assert pairs.point(n7=[2], n2=[7]) == 1


def test_R3_T10_planned_item(pairs):
    plan(pairs, 3)
    assert pairs.point(n7=[3]) == 1


def test_R3_T11_closed_items(pairs):
    pairs.ok("backlog", "close", "shop-api-2", "--commit", pairs.start)
    pairs.ok("backlog", "dismiss", "shop-api-3", "--reason", "No.")
    assert pairs.point(n7=[2], n8=[3]) == 0


def test_R3_T12_joined_into_its_partner(pairs):
    pairs.point(n7=[2])
    pairs.ok("backlog", "merge", "shop-api-7", "--into", "shop-api-2")
    assert pairs.point() == 0


def test_R3_T13_pointer_to_a_joined_item(pairs):
    pairs.ok("backlog", "merge", "shop-api-3", "--into", "shop-api-4")
    assert pairs.point(n7=[3]) == 1


def test_R3_T14_planned_before_the_sign_off(ran):
    planned = trail(ran)["planned"]
    assert [(r["item"], r["did"]) for r in planned] == [(name, "planned") for name in ALL_SIX]


def test_R3_T15_result_of_the_check(ran):
    ran.confirm(gone(1, ran.tip))
    planned = trail(ran)["planned"]
    assert row(planned, "shop-api-1")["result"] == "gone" and row(planned, "shop-api-6")["result"] is None


def test_R3_T16_fixed_with_its_commit(ran):
    ran.confirm(gone(1, ran.tip))
    ran.sign()
    got = row(trail(ran)["planned"], "shop-api-1")
    assert (got["did"], got["commit"]) == ("fixed", ran.tip)


def rounded(shop):
    return {"item": "shop-api-5", "result": "still_there", "commit": shop.tip, "note": "The sum is still rounded."}


def test_R3_T17_not_confirmed_with_its_reason(ran):
    ran.confirm(rounded(ran))
    ran.sign()
    got = row(trail(ran)["planned"], "shop-api-5")
    assert (got["did"], got["why"]) == ("not_confirmed", "The sum is still rounded.")


def test_R3_T18_after_changes_requested(ran):
    ran.sign("changes-requested")
    assert [r["did"] for r in trail(ran)["planned"]] == ["planned"] * 6


def seventh(shop):
    shop.add([{"title": "Refunds are booked twice", "type": "bug", "impact": "low"}])
    sight(shop, 7, first=True)


def test_R3_T19_filed_by_the_run(ran):
    seventh(ran)
    got = trail(ran)
    assert [(r["item"], r["finding"], r["times"]) for r in got["filed"]] == [("shop-api-7", "B-2", 1)] and got["seen"] == []


def test_R3_T20_seen_again_by_the_run(ran):
    sight(ran, 2)
    got = trail(ran)
    assert [(r["item"], r["times"]) for r in got["seen"]] == [("shop-api-2", 2)] and got["filed"] == []


def test_R3_T21_filed_and_planned(ran):
    seventh(ran)
    plan(ran, 7)
    got = trail(ran)
    assert [sum(r["item"] == "shop-api-7" for r in got[k]) for k in ("planned", "filed", "seen")] == [1, 1, 0]


def test_R3_T22_joined_item(shop):
    shop.add_six()
    seventh(shop)
    sight(shop, 2)
    shop.ok("backlog", "merge", "shop-api-7", "--into", "shop-api-2")
    shop.make_feature()
    shop.start_run()
    got = trail(shop)
    rows = [*got["planned"], *got["filed"], *got["seen"]]
    assert [(r["item"], r["state"], r["times"]) for r in rows] == [("shop-api-2", "open", 3)]


def test_R3_T23_two_projects(ran):
    ran.second_project()
    ran.ok("backlog", "plan", "cart-web-1", "--feature", f"{EPIC}/{FEATURE}")
    assert trail(ran)["project_ids"] == ["cart-web", "shop-api"]


def test_R3_T24_a_row(ran):
    got = row(trail(ran)["planned"], "shop-api-1")
    assert (got["title"], got["impact"], got["type"], got["state"], got["place"]["path"], got["did"]) == (
        "The order export stops after 1000 orders", "high", "bug", "planned", "src/export.py", "planned")


def test_R3_T25_trail_of_a_feature(shop):
    shop.add_six()
    shop.make_feature("shop-api-1", "shop-api-2")
    shop.ok("backlog", "close", "shop-api-2", "--feature", f"{EPIC}/{FEATURE}")
    got = shop.ok("backlog", "trail", "--feature", f"{EPIC}/{FEATURE}")
    assert [(r["item"], r["did"]) for r in got["planned"]] == [("shop-api-1", "planned"), ("shop-api-2", "fixed")]
    assert got["filed"] == got["seen"] == []


def test_R3_T26_run_without_items(shop):
    shop.make_feature()
    shop.start_run()
    assert trail(shop) == {"project_ids": [], "planned": [], "filed": [], "seen": []}


def test_R3_T27_unknown_run_or_feature(shop):
    shop.refused("backlog", "trail", "--run", RUN_B, reason="unknown_run")
    shop.refused("backlog", "trail", "--feature", f"{EPIC}/nothing", reason="unknown_feature")


@pytest.mark.parametrize("args", [[], ["--run", RUN_A, "--feature", f"{EPIC}/{FEATURE}"]])
def test_R3_T28_exactly_one_option(shop, args):
    shop.refused("backlog", "trail", *args, code="VALIDATION_ERROR")


def test_R3_T29_after_the_folder_is_gone(ran):
    ran.confirm(gone(1, ran.tip), rounded(ran))
    ran.sign()
    before = trail(ran)
    shutil.rmtree(ran.run_dir())
    assert trail(ran) == before


def test_a_recorded_run_without_any_folder_is_known(ran):
    shutil.rmtree(ran.run_dir())
    shutil.rmtree(ran.feature_dir() / "factory-runs")
    assert len(trail(ran)["planned"]) == 6


def test_R3_T30_run_named_in_a_text(shop):
    shop.add([*six_entries()[:3], {"title": "A fourth", "type": "bug", "impact": "low", "description": f"Seen in {RUN_A}."}])
    shop.make_feature()
    shop.start_run()
    assert trail(shop)["project_ids"] == []


def test_an_item_planned_after_the_approval_belongs_to_the_next_run(ran):
    ran.sign()
    ran.add([{"title": "Refunds are booked twice", "type": "bug", "impact": "low"}])
    plan(ran, 7)
    assert "shop-api-7" not in [r["item"] for r in trail(ran)["planned"]]


def test_a_broken_backlog_is_named_beside_the_rows(ran):
    ran.second_project()
    (ran.dir / "backlogs" / "cart-web" / "backlog.json").write_text("{")
    got = trail(ran)
    assert len(got["planned"]) == 6 and "cart-web" in got["problem"]


def test_the_list_gives_descriptions_only_when_asked(shop):
    shop.add_six()
    plain = shop.ok("backlog", "list", "shop-api")["items"]
    full = shop.ok("backlog", "list", "shop-api", "--with-text")["items"]
    assert all("description" not in row for row in plain)
    assert next(row for row in full if row["item"] == "shop-api-1")["description"] == "export_orders cuts the list with a fixed limit of 1000."
    assert [{k: v for k, v in row.items() if k not in ("description", "senders")} for row in full] == plain


def test_the_list_names_each_person_whose_list_an_item_was_in_once(shop):
    shop.add_six()
    for sender, words in (("Lee", "First words"), ("Kim", "Other words"), ("Lee", "Later words")):
        made = shop.compare(f"- {words}", sender=sender)["id"]
        shop.decide(made, {"entry": 1, "do": "same_as", "item": "shop-api-3"})
        shop.accept(made)
    senders = {row["number"]: row["senders"] for row in shop.ok("backlog", "list", "shop-api", "--with-text")["items"]}
    assert senders[3] == ["Lee", "Kim"] and senders[1] == []


def test_a_summary_counts_the_rows_that_leave_a_choice(shop):
    shop.add_six()
    text = shop.markdown()
    made = shop.compare(text, sender="Lee")["id"]
    [summary] = shop.ok("backlog", "proposals", "shop-api")["proposals"]
    assert summary["rows"] > 0 and summary["to_decide"] == 0
    shop.ok("backlog", "discard", "shop-api", made)
    shop.compare("- a new thing\n- another thing", sender="Lee")
    [summary] = shop.ok("backlog", "proposals", "shop-api")["proposals"]
    assert (summary["rows"], summary["to_decide"]) == (2, 2)


def test_a_refusal_of_several_names_the_item_and_writes_nothing(shop):
    shop.add_six()
    shop.ok("backlog", "close", "shop-api-5", "--note", "Gone with the old page")
    before = shop.ok("backlog", "show", "shop-api-4")
    error = shop.refused("backlog", "dismiss", "shop-api-4", "shop-api-5", "--reason", "Meant", reason="wrong_state")
    assert "shop-api-5" in error["message"] and error["details"]["item"] == "shop-api-5"
    assert shop.ok("backlog", "show", "shop-api-4") == before


def test_an_item_can_be_closed_with_a_note_alone(shop):
    shop.add_six()
    shop.refused("backlog", "close", "shop-api-4", "--note", " ")
    shop.ok("backlog", "close", "shop-api-4", "--note", "Gone with the old page")
    [item] = shop.ok("backlog", "show", "shop-api-4")["items"]
    assert (item["state"], item["resolution"]["commit"], item["resolution"]["note"]) == ("fixed", None, "Gone with the old page")


def test_a_pair_with_a_joined_item_is_listed_as_it_is_counted_and_can_be_decided(pairs):
    pairs.ok("backlog", "merge", "shop-api-3", "--into", "shop-api-4")
    assert pairs.point(n7=[3, 4]) == 1

    def listed() -> list[int]:
        items = pairs.ok("backlog", "list", "shop-api", "--state", "all")["items"]
        return next(i for i in items if i["number"] == 7)["maybe_same_as"]

    assert listed() == pairs.ok("backlog", "show", "shop-api-7")["items"][0]["maybe_same_as"] == [4]
    pairs.ok("backlog", "change", "shop-api-7", "--not-same-as", "shop-api-4")
    assert listed() == [] and pairs.point() == 0
