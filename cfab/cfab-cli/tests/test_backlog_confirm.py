"""What a run confirmed: the command that stores the check records of a run."""

from __future__ import annotations

import json
import shutil

import pytest

from tests.backlog_support import snapshot_tree
from tests.shop_support import EPIC, FEATURE, RUN_A, Shop, gone, write_json

ALL_SIX = [f"shop-api-{n}" for n in range(1, 7)]


@pytest.fixture
def shop(cfab_dir, tmp_path):
    """Six planned items, a run on dev-a, and one repair there."""
    store = Shop(cfab_dir, tmp_path)
    store.add_six()
    store.make_feature(*ALL_SIX)
    store.plan()
    store.first = store.commit_on("dev-a", "src/export.py", "def export_orders(orders):\n    return list(orders)\n")
    store.tip = store.commit_on("dev-a", "src/coupon.py", "def use_coupon(coupon):\n    coupon.take()\n")
    store.start_run()
    return store


def stored(shop, folder=None):
    return json.loads(((folder or shop.run_dir()) / "backlog-items.json").read_text())


def by_item(shop, folder=None):
    return {row["item"]: row for row in stored(shop, folder)["items"]}


def refuse(shop, *records, field=None, reason="invalid_check_records"):
    before = snapshot_tree(shop.dir)
    details = shop.refused(*shop.confirm_args(), stdin=json.dumps(list(records)), reason=reason)["details"]
    assert snapshot_tree(shop.dir) == before
    if field:
        assert field in {(f["item"], f["field"]) for f in details["faults"]} or field in {f["field"] for f in details["faults"]}
    return details


def test_R2_T1_confirm_stores_a_record(shop):
    shop.confirm(gone(1, shop.tip, fixed_in=shop.first))
    data = stored(shop)
    assert (data["schema_version"], data["run_id"], len(data["items"])) == (1, RUN_A, 1)
    row = data["items"][0]
    assert row.pop("at").endswith("Z")
    assert row == {"item": "shop-api-1", "uid": shop.item(1)["uid"], "result": "gone", "commit": shop.tip,
                   "fixed_in": shop.first, "note": "It is repaired.", "cases": [], "by": "backlog-checker",
                   "evidence": [{"ref": "src/export.py:2", "note": "the new line"}]}


def five(shop):
    found = {"result": "still_there", "commit": shop.tip, "note": "Still so."}
    return [gone(1, shop.tip), gone(2, shop.tip, "src/coupon.py:2"), *({"item": f"shop-api-{n}", **found} for n in (3, 4, 5))]


def test_R2_T2_confirm_answers_with_results_and_missing(shop):
    answer = shop.confirm(*five(shop))
    assert answer["statuses"] == {"shop-api-1": "gone", "shop-api-2": "gone", "shop-api-3": "still_there",
                                  "shop-api-4": "still_there", "shop-api-5": "still_there"}
    assert answer["missing"] == ["shop-api-6"]


def test_R2_T3_confirm_changes_no_item(shop):
    before = snapshot_tree(shop.dir / "backlogs")
    shop.confirm(*five(shop))
    assert snapshot_tree(shop.dir / "backlogs") == before


def test_R2_T4_still_there_and_unclear_are_stored(shop):
    shop.confirm({"item": "shop-api-3", "result": "still_there", "commit": shop.tip, "note": "Still so."},
                 {"item": "shop-api-4", "result": "unclear", "commit": shop.tip, "note": "Cannot tell."})
    rows = by_item(shop)
    assert [(rows[n]["result"], rows[n]["note"]) for n in ("shop-api-3", "shop-api-4")] == [
        ("still_there", "Still so."), ("unclear", "Cannot tell.")]


@pytest.mark.parametrize("more", [{"result": "moved", "place": {"path": "src/total.py", "line": 1}},
                                  {"result": "impact_changed", "impact": "low"}])
def test_R2_T5_other_results(shop, more):
    shop.refused(*shop.confirm_args(), stdin=json.dumps([{"item": "shop-api-1", "commit": shop.tip, **more}]),
                 code="VALIDATION_ERROR")
    assert not (shop.run_dir() / "backlog-items.json").exists()


def test_R2_T6_gone_needs_evidence(shop):
    refuse(shop, {**gone(1, shop.tip), "evidence": []}, field=("shop-api-1", "evidence"))


def test_R2_T7_evidence_behind_the_end(shop):
    refuse(shop, gone(1, shop.tip, "src/export.py:99"), field=("shop-api-1", "evidence"))


def test_R2_T8_evidence_with_a_project_name(shop):
    refuse(shop, gone(1, shop.tip, "shop-api:src/export.py:2"), field="evidence")


def test_R2_T9_tip_and_commit_before_it(shop):
    shop.confirm(gone(1, shop.first), gone(2, shop.tip, "src/coupon.py:2"))
    assert set(by_item(shop)) == {"shop-api-1", "shop-api-2"}


def test_R2_T10_commit_the_branch_does_not_hold(shop):
    other = shop.commit("src/export.py", "def export_orders(orders):\n    return [*orders]\n")
    refuse(shop, gone(1, other), field="commit")


def test_R2_T11_branch_gone_and_commit_in_head(shop):
    shop.git("branch", "-q", "-D", "dev-a")
    here = shop.commit("src/export.py", "def export_orders(orders):\n    return [*orders]\n")
    shop.confirm(gone(1, here))
    assert by_item(shop)["shop-api-1"]["commit"] == here


def test_R2_T12_branch_gone_and_commit_outside_head(shop):
    shop.git("branch", "-q", "-D", "dev-a")
    refuse(shop, gone(1, shop.tip), field="commit")


def test_R2_T13_item_of_another_project(shop):
    from tests.backlog_support import commit_changes

    repo = shop.second_project()
    (repo / "src" / "cart.py").write_text("def cart():\n    return load()\n")
    sha = commit_changes(repo)
    shop.ok("backlog", "plan", "cart-web-1", "--feature", f"{EPIC}/{FEATURE}")
    shop.confirm(gone("cart-web-1", sha, "src/cart.py:2"))
    assert by_item(shop)["cart-web-1"]["commit"] == sha


def test_R2_T14_fixed_in_after_the_commit(shop):
    refuse(shop, gone(1, shop.first, fixed_in=shop.tip), field="fixed_in")


def test_R2_T15_item_that_is_not_planned(shop):
    shop.add([{"title": "A seventh problem", "type": "bug", "impact": "low"}])
    assert refuse(shop, gone(7, shop.tip), reason="item_not_planned")["items"] == ["shop-api-7"]


def test_R2_T16_later_record_replaces_only_its_item(shop):
    shop.confirm({"item": "shop-api-1", "result": "unclear", "commit": shop.tip, "note": "Hm."},
                 gone(2, shop.tip, "src/coupon.py:2"))
    second = by_item(shop)["shop-api-2"]
    shop.confirm(gone(1, shop.tip))
    rows = stored(shop)["items"]
    assert len(rows) == 2 and by_item(shop)["shop-api-1"]["result"] == "gone" and by_item(shop)["shop-api-2"] == second


def test_R2_T17_item_named_twice(shop):
    shop.confirm({"item": "shop-api-1", "result": "unclear", "commit": shop.tip, "note": "Hm."}, gone(1, shop.tip))
    assert [(row["item"], row["result"]) for row in stored(shop)["items"]] == [("shop-api-1", "gone")]


def test_R2_T18_one_fault_writes_nothing(shop):
    refuse(shop, gone(1, shop.tip), gone(2, shop.tip, "src/coupon.py:2"), {**gone(3, shop.tip), "evidence": []})
    assert not (shop.run_dir() / "backlog-items.json").exists()


def test_R2_T19_all_faults_together(shop):
    details = refuse(shop, {**gone(1, shop.tip), "evidence": []}, gone(2, "deadbeef" * 5))
    assert {f["item"] for f in details["faults"]} == {"shop-api-1", "shop-api-2"}


def test_R2_T20_checks_that_are_no_list(shop):
    shop.refused(*shop.confirm_args(), stdin='{"item": "shop-api-1"}', code="VALIDATION_ERROR")
    assert not (shop.run_dir() / "backlog-items.json").exists()


def test_R2_T21_empty_list(shop):
    shop.confirm(gone(1, shop.tip))
    before = snapshot_tree(shop.dir)
    assert shop.confirm()["missing"] == ALL_SIX[1:]
    assert snapshot_tree(shop.dir) == before


def test_R2_T22_unknown_run(shop):
    before = snapshot_tree(shop.dir)
    shop.refused(*shop.confirm_args("33333333-3333-4333-8333-333333333333"), stdin="[]", reason="unknown_run")
    assert snapshot_tree(shop.dir) == before


def test_R2_T23_run_folder_gone(shop):
    shop.start_run(cases={"M-1": "pass"})
    shop.record_run()
    shutil.rmtree(shop.run_dir())
    shop.confirm(gone(1, shop.tip))
    assert set(by_item(shop, shop.feature_dir() / "factory-runs" / RUN_A)) == {"shop-api-1"}
    assert not shop.run_dir().exists()


@pytest.mark.parametrize("key", ["devBranch", "dev_branch"])
def test_R2_T24_branch_from_project_json(shop, key):
    shop.start_run(branch=None)
    write_json(shop.run_dir() / "project.json", {key: "dev-a"})
    shop.confirm(gone(1, shop.tip))
    assert set(by_item(shop)) == {"shop-api-1"}


def test_cases_are_stored_in_one_spelling(shop):
    shop.confirm(gone(1, shop.tip, cases=["m-003"]))
    assert by_item(shop)["shop-api-1"]["cases"] == ["M-3"]
    refuse(shop, gone(1, shop.tip, cases=["three"]), field="cases")


def test_a_broken_file_is_replaced(shop):
    (shop.run_dir() / "backlog-items.json").write_text("{ broken")
    shop.confirm(gone(1, shop.tip))
    assert set(by_item(shop)) == {"shop-api-1"}


@pytest.mark.parametrize("change", [{"commit": "main"}, {"commit": None}, {"uid": "x"}, {"result": "good"}, {"evidence": "a line"}])
def test_a_stored_record_that_was_damaged_confirms_nothing(shop, change):
    shop.confirm(gone(1, shop.tip))
    data = stored(shop)
    write_json(shop.run_dir() / "backlog-items.json", {**data, "items": [{**data["items"][0], **change}]})
    shop.record_run()
    shop.git("merge", "-q", "--no-edit", "dev-a")
    shop.sign()
    assert shop.item(1)["state"] == "open" and shop.note(1).startswith("Not confirmed")
