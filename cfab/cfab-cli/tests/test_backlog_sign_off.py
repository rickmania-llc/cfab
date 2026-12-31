"""Items follow a sign-off: what an approved run closes, what goes back, and what is left alone."""

from __future__ import annotations

import json
import shutil

import pytest

from tests.backlog_support import commit_changes, snapshot_tree
from tests.bundle_support import set_lock_timeout
from tests.index_engine_support import Held
from tests.shop_support import EPIC, FEATURE, RUN_A, RUN_B, Shop, fail_rename, gone, write_json

ALL_SIX = [f"shop-api-{n}" for n in range(1, 7)]
OPENED = "Not confirmed by the approved run"
SOURCES = {1: "src/export.py", 2: "src/coupon.py", 3: "src/address.py", 4: "src/search.py", 5: "src/total.py", 6: "src/rows.py"}


def build(shop, *rds):
    shop.add_six()
    shop.make_feature(*ALL_SIX)
    shop.plan(FEATURE, *rds)
    for n in range(1, 7):
        shop.tip = shop.commit_on("dev-a", SOURCES[n], f"def repaired():\n    return {n}\n")
        shop.fix = getattr(shop, "fix", shop.tip)
    shop.start_run(rd=rds[0] if rds else "1-export-fixes")
    shop.record_run(RUN_A, rds[0] if rds else "1-export-fixes")
    return shop


@pytest.fixture
def shop(cfab_dir, tmp_path):
    return build(Shop(cfab_dir, tmp_path))


def good(shop, *numbers, **more):
    return [gone(n, shop.tip, f"{SOURCES[n]}:2", **more) for n in numbers]


def results(shop, name="e2e-results.json", **cases):
    rows = [{"id": case.replace("_", "-"), "result": result} for case, result in cases.items()]
    write_json(shop.run_dir() / name, {"schema_version": 1, **({"cases": rows} if name.startswith("e2e") else {"reruns": [{"rerun": 1, "cases": rows}]})})


def waive(*cases):
    return ["--waivers-file", "-"], json.dumps([{"case": case, "note": "Known."} for case in cases])


def test_R2_T25_confirmed_item_is_fixed(shop):
    shop.confirm(*good(shop, 1, fixed_in=shop.fix))
    shop.sign()
    item = shop.item(1)
    assert item["state"] == "fixed" and item["plan"] is None
    assert (item["resolution"]["commit"], item["resolution"]["feature"], item["resolution"]["run_id"]) == (
        shop.fix, {"epic": EPIC, "feature": FEATURE}, RUN_A)


def test_R2_T26_check_becomes_the_last_check(shop):
    shop.confirm(*good(shop, 1))
    shop.sign()
    check = shop.item(1)["last_check"]
    assert (check["result"], check["commit"], check["note"], check["evidence"]) == (
        "gone", shop.tip, "It is repaired.", [{"ref": "src/export.py:2", "note": "the new line"}])


def test_R2_T27_without_fixed_in(shop):
    shop.confirm(*good(shop, 1, fixed_in=None))
    shop.sign()
    assert shop.item(1)["resolution"]["commit"] == shop.tip


def test_R2_T28_history_names_the_run(shop):
    shop.confirm(*good(shop, 1))
    shop.sign()
    assert [(shop.item(n)["history"][-1]["action"], shop.item(n)["history"][-1]["run_id"]) for n in (1, 6)] == [
        ("closed", RUN_A), ("reopened", RUN_A)]


def test_R2_T29_failed_case_beats_the_check(shop):
    results(shop, M_3="fail")
    shop.confirm(*good(shop, 3, cases=["M-3"]))
    extra, waivers = waive("M-3")
    shop.sign("approved", *extra, stdin=waivers)
    assert shop.states(3) == ["open"] and shop.note(3) == f"{OPENED}: its case M-3 failed"


def test_R2_T30_rerun_that_passed(shop):
    results(shop, M_3="fail")
    results(shop, "review-reruns.json", M_3="pass")
    shop.confirm(*good(shop, 3, cases=["M-3"]))
    shop.sign()
    assert shop.states(3) == ["fixed"]


def test_R2_T31_rerun_that_failed(shop):
    results(shop, M_3="pass")
    results(shop, "review-reruns.json", M_3="fail")
    shop.confirm(*good(shop, 3, cases=["M-3"]))
    extra, waivers = waive("M-3")
    assert {"item": "shop-api-3", "why": "its case M-3 failed"} in shop.sign("approved", *extra, stdin=waivers)["reopened"]
    assert shop.states(3) == ["open"]


@pytest.mark.parametrize("result", [None, "deferred", "human-only", "not-run"])
def test_R2_T32_case_without_pass_or_fail(shop, result):
    if result:
        results(shop, M_5=result)
    shop.confirm(*good(shop, 3, cases=["M-5"]))
    shop.sign()
    assert shop.states(3) == ["fixed"]


def test_R2_T33_code_changed_after_the_check(shop):
    shop.confirm(*good(shop, 4))
    shop.commit_on("dev-a", "src/search.py", "def repaired():\n    return 44\n")
    shop.sign()
    assert shop.states(4) == ["open"] and shop.note(4) == f"{OPENED}: the code changed after the check"


def test_R2_T34_change_in_another_file(shop):
    shop.confirm(*good(shop, 1))
    shop.commit_on("dev-a", "src/total.py", "def repaired():\n    return 55\n")
    shop.sign()
    assert shop.states(1) == ["fixed"]


def test_R2_T35_problem_still_found(shop):
    shop.confirm({"item": "shop-api-5", "result": "still_there", "commit": shop.tip, "note": "The sum is still rounded."},
                 {"item": "shop-api-4", "result": "unclear", "commit": shop.tip, "note": "No test shows it."})
    shop.sign()
    assert shop.states(5, 4) == ["open", "open"]
    assert "The sum is still rounded." in shop.note(5) and "No test shows it." in shop.note(4)
    assert shop.item(5)["last_check"]["result"] == "still_there"


def test_R2_T36_item_without_a_record(shop):
    shop.confirm(*good(shop, 1, 2, 3, 4, 5))
    assert shop.sign()["reopened"] == [{"item": "shop-api-6", "why": "this run did not check it"}]
    assert shop.states(6) == ["open"] and shop.note(6) == f"{OPENED}: this run did not check it"


@pytest.mark.parametrize("content", [None, b"{ broken", b"\xff\xfe\x00", b"[]"])
def test_R2_T37_no_usable_file(shop, content):
    if content is not None:
        (shop.run_dir() / "backlog-items.json").write_bytes(content)
    shop.sign()
    assert shop.feature()["factory_runs"][0]["sign_off"]["outcome"] == "approved"
    assert {shop.note(n) for n in range(1, 7)} == {f"{OPENED}: this run did not check it"}


def test_R2_T38_items_that_left_the_planned_state(shop):
    shop.confirm(*good(shop, 1, 2, 3))
    shop.ok("backlog", "close", "shop-api-1", "--commit", shop.tip)
    shop.ok("backlog", "dismiss", "shop-api-2", "--reason", "No.")
    shop.ok("backlog", "merge", "shop-api-3", "--into", "shop-api-4")
    before = [shop.item_file(f"shop-api-{n}").read_bytes() for n in (1, 2, 3)]
    assert shop.sign()["untouched"] == ["shop-api-1", "shop-api-2", "shop-api-3"]
    assert [shop.item_file(f"shop-api-{n}").read_bytes() for n in (1, 2, 3)] == before


def test_R2_T39_without_the_repository(shop):
    shop.confirm(*good(shop, 1))
    shutil.rmtree(shop.repo)
    shop.sign()
    assert shop.states(1) == ["fixed"]


@pytest.mark.parametrize("outcome", ["changes-requested", "blocked"])
def test_R2_T40_other_outcomes_change_nothing(shop, outcome):
    shop.confirm(*good(shop, 1, 2, 3, 4, 5, 6))
    before = snapshot_tree(shop.dir / "backlogs")
    assert shop.sign(outcome)["still_planned"] == ALL_SIX
    assert snapshot_tree(shop.dir / "backlogs") == before


@pytest.fixture
def two_plans(cfab_dir, tmp_path):
    return build(Shop(cfab_dir, tmp_path), "1-first", "2-second")


def second_run(shop, rd="2-second"):
    shop.start_run(RUN_B, rd=rd)
    shop.record_run(RUN_B, rd)


def test_R2_T41_another_open_plan(two_plans):
    shop = two_plans
    shop.confirm(*good(shop, 1), {"item": "shop-api-5", "result": "still_there", "commit": shop.tip, "note": "So."})
    answer = shop.sign(rd="1-first")
    assert "shop-api-5" in answer["still_planned"] and answer["fixed"] == ["shop-api-1"]
    assert shop.states(5, 1) == ["planned", "fixed"]


def test_R2_T42_last_plan_opens_it(two_plans):
    shop = two_plans
    shop.sign(rd="1-first")
    second_run(shop)
    shop.sign(run_id=RUN_B, rd="2-second")
    assert shop.states(5) == ["open"] and shop.item(5)["history"][-1]["run_id"] == RUN_B


def test_R2_T43_second_approval_closes_what_the_first_opened(shop):
    shop.sign()
    assert shop.states(6) == ["open"]
    shop.confirm(*good(shop, 6))
    assert shop.sign()["fixed"] == ["shop-api-6"]
    assert shop.states(6) == ["fixed"] and shop.item(6)["resolution"]["run_id"] == RUN_A


def test_R2_T44_state_a_person_changed_since(shop):
    shop.confirm(*good(shop, 6))
    shop.commit_on("dev-a", "src/rows.py", "def repaired():\n    return 66\n")
    shop.sign()
    shop.ok("backlog", "plan", "shop-api-6", "--feature", f"{EPIC}/{FEATURE}")
    shop.ok("backlog", "reopen", "shop-api-6")
    path = shop.run_dir() / "backlog-items.json"
    data = json.loads(path.read_text())
    data["items"][0]["commit"] = shop.git("rev-parse", "dev-a")
    write_json(path, data)
    before = shop.item_file("shop-api-6").read_bytes()
    shop.sign()
    assert shop.item_file("shop-api-6").read_bytes() == before


def test_R2_T45_changes_requested_after_approved(shop):
    shop.confirm(*good(shop, 1))
    shop.sign()
    before = shop.item(1)
    shop.sign("changes-requested")
    assert shop.item(1) == before and before["state"] == "fixed"


def test_R2_T46_fixed_by_an_earlier_run(shop):
    shop.confirm(*good(shop, 1))
    shop.sign()
    second_run(shop, "1-export-fixes")
    shop.sign(run_id=RUN_B)
    assert shop.states(1) == ["fixed"] and shop.item(1)["resolution"]["run_id"] == RUN_A


def test_R2_T47_words_edited_during_the_run(shop):
    shop.confirm(*good(shop, 1))
    shop.ok("backlog", "change", "shop-api-1", "--impact", "critical", "--title", "Exports end too early")
    shop.sign()
    assert (shop.item(1)["impact"], shop.item(1)["title"], shop.states(1)) == ("critical", "Exports end too early", ["fixed"])


def with_cart(shop):
    repo = shop.second_project()
    shop.ok("backlog", "plan", "cart-web-1", "--feature", f"{EPIC}/{FEATURE}")
    (repo / "src" / "cart.py").write_text("def cart():\n    return load()\n")
    return gone("cart-web-1", commit_changes(repo), "src/cart.py:2")


def test_R2_T48_items_of_two_projects(shop):
    shop.confirm(*good(shop, 1), with_cart(shop))
    assert shop.sign()["fixed"] == ["cart-web-1", "shop-api-1"]
    assert shop.item("cart-web-1")["state"] == "fixed" and shop.states(1) == ["fixed"]


def test_R2_T49_answer_tells_about_every_item(shop):
    for n in (4, 5, 6):
        shop.ok("backlog", "reopen", f"shop-api-{n}")
    shop.ok("backlog", "merge", "shop-api-3", "--into", "shop-api-2")
    shop.confirm(*good(shop, 1))
    assert shop.sign() == {"fixed": ["shop-api-1"], "reopened": [{"item": "shop-api-2", "why": "this run did not check it"}],
                           "still_planned": [], "untouched": ["shop-api-3"], "problem": None}


def test_R2_T50_unreadable_backlog(shop):
    shop.confirm(*good(shop, 1))
    (shop.dir / "backlogs" / "shop-api" / "backlog.json").write_text("{")
    before = snapshot_tree(shop.dir / "backlogs")
    answer = shop.sign()
    assert "shop-api" in answer["problem"] and snapshot_tree(shop.dir / "backlogs") == before
    assert shop.feature()["factory_runs"][0]["sign_off"]["outcome"] == "approved"


def test_R2_T51_readable_backlog_beside_a_broken_one(shop):
    shop.confirm(*good(shop, 1), with_cart(shop))
    (shop.dir / "backlogs" / "cart-web" / "backlog.json").write_text("{")
    assert "cart-web" in shop.sign()["problem"] and shop.states(1) == ["fixed"]


def test_R2_T52_held_lock(shop, monkeypatch):
    shop.confirm(*good(shop, 1))
    before = snapshot_tree(shop.dir / "backlogs"), shop.feature()
    set_lock_timeout(monkeypatch, 0.2)
    held = Held(shop.dir / "backlogs" / "shop-api" / "backlog.json")
    try:
        shop.refused(*shop.sign_args(), code="LOCK_TIMEOUT")
    finally:
        held.release()
    assert (snapshot_tree(shop.dir / "backlogs"), shop.feature()) == before


def test_R2_T53_other_faults_stay_io_errors(shop, monkeypatch):
    from cfab_cli.engine.transaction import Transaction

    def broken(self):
        raise RuntimeError("unexpected")

    monkeypatch.setattr(Transaction, "_atomic_flush", broken)
    shop.refused(*shop.sign_args(), code="IO_ERROR")


def test_R2_T54_fault_between_two_renames(shop, monkeypatch):
    shop.confirm(*good(shop, 1, 2))
    before = snapshot_tree(shop.dir / "backlogs"), snapshot_tree(shop.dir / "planning")
    fail_rename(monkeypatch, shop.item_file("shop-api-2"))
    shop.refused(*shop.sign_args(), code="IO_ERROR")
    assert (snapshot_tree(shop.dir / "backlogs"), snapshot_tree(shop.dir / "planning")) == before


@pytest.mark.parametrize("late_item", ["shop-api-6", "cart-web-1"])
def test_R2_T55_item_planned_before_the_lock(shop, monkeypatch, late_item):
    from cfab_cli.verbs.planning import sign_off as verb

    shop.second_project()
    shop.ok("backlog", "reopen", "shop-api-6")
    shop.confirm(*good(shop, 1))
    real = verb.Transaction

    def late(cfab_dir, lock_files):
        monkeypatch.setattr(verb, "Transaction", real)
        shop.ok("backlog", "plan", late_item, "--feature", f"{EPIC}/{FEATURE}")
        return real(cfab_dir, lock_files=lock_files)

    monkeypatch.setattr(verb, "Transaction", late)
    assert {"item": late_item, "why": "this run did not check it"} in shop.sign()["reopened"]
    assert shop.item(late_item)["state"] == "open"


def test_R2_T56_refused_approval(shop):
    results(shop, M_3="fail")
    shop.confirm(*good(shop, 1, 2, 3, 4, 5, 6))
    before = snapshot_tree(shop.dir / "backlogs")
    shop.refused(*shop.sign_args(), reason="waiver_missing")
    assert snapshot_tree(shop.dir / "backlogs") == before


def other_reports(shop):
    """A reports folder that says gone, beside a run's folder that says still there."""
    shop.confirm(*good(shop, 1))
    reports = shop.tmp / "reports"
    reports.mkdir()
    shutil.copy(shop.run_dir() / "backlog-items.json", reports)
    shop.confirm({"item": "shop-api-1", "result": "still_there", "commit": shop.tip, "note": "So."})
    return reports


def test_R2_T57_reports_folder_comes_first(shop):
    shop.sign("approved", "--reports", str(other_reports(shop)))
    assert shop.states(1) == ["fixed"]


def test_R2_T58_copy_holds_the_file_that_was_used(shop):
    reports = other_reports(shop)
    copy = shop.feature_dir() / "factory-runs" / RUN_A / "backlog-items.json"
    copy.parent.mkdir(parents=True)
    copy.write_text('{"schema_version": 1, "items": []}')
    shop.sign("approved", "--reports", str(reports))
    assert copy.read_bytes() == (reports / "backlog-items.json").read_bytes()


def test_a_sign_off_without_reports_uses_and_copies_the_run_folders_file(shop):
    shop.confirm(*good(shop, 1))
    shop.sign(reports=False)
    copy = shop.feature_dir() / "factory-runs" / RUN_A / "backlog-items.json"
    assert shop.states(1) == ["fixed"] and copy.read_bytes() == (shop.run_dir() / "backlog-items.json").read_bytes()


def test_R2_T59_recording_mirrors_the_file(shop):
    shop.confirm(*good(shop, 1))
    shop.record_run()
    copy = shop.feature_dir() / "factory-runs" / RUN_A / "backlog-items.json"
    assert copy.read_bytes() == (shop.run_dir() / "backlog-items.json").read_bytes()


def test_R2_T60_file_lists():
    from cfab_cli.engine.run_mirror import RUN_RECORD_FILES, SIGN_OFF_FILES
    from cfab_cli.verbs.planning.record_run import REPORT_FILES

    assert "backlog-items.json" in RUN_RECORD_FILES and "backlog-items.json" in SIGN_OFF_FILES
    assert "backlog-items.json" not in REPORT_FILES


def test_R2_T61_sign_off_without_items(cfab_dir, tmp_path):
    shop = Shop(cfab_dir, tmp_path)
    shop.make_feature()
    shop.plan()
    shop.start_run()
    shop.record_run(RUN_A, "1-export-fixes", "--test-status", "failing")
    before = snapshot_tree(cfab_dir)
    shop.sign()
    after = snapshot_tree(cfab_dir)
    feature = f"planning/epics/{EPIC}/features/{FEATURE}/feature.json"
    changed = {path for path in after if after[path] != before.get(path)} - {"manifest.json"}
    assert feature in changed <= {feature, f"planning/epics/{EPIC}/epic.json", "planning/epics.json"}
    assert not (cfab_dir / "backlogs").exists()


def complete_feature(cfab_dir, tmp_path, *items):
    shop = Shop(cfab_dir, tmp_path)
    shop.add_six()
    shop.make_feature(*items)
    shop.plan()
    return shop


def test_R2_T62_mark_executed_keeps_items_planned(cfab_dir, tmp_path):
    shop = complete_feature(cfab_dir, tmp_path, *ALL_SIX)
    assert shop.ok("mark-executed", EPIC, FEATURE)["backlog_still_planned"] == ALL_SIX
    assert shop.feature()["status"] == "executed" and set(shop.states(*range(1, 7))) == {"planned"}


def test_R2_T63_mark_executed_without_items(cfab_dir, tmp_path):
    shop = complete_feature(cfab_dir, tmp_path)
    assert set(shop.ok("mark-executed", EPIC, FEATURE)) == {"statuses", "files_touched"}


@pytest.mark.parametrize("change", [{"run_id": RUN_B}, {"schema_version": 2}])
def test_file_of_another_run_or_version_confirms_nothing(shop, change):
    shop.confirm(*good(shop, 1))
    path = shop.run_dir() / "backlog-items.json"
    write_json(path, {**json.loads(path.read_text()), **change})
    shop.sign()
    assert shop.states(1) == ["open"]


def test_gone_without_evidence_in_an_edited_file_confirms_nothing(shop):
    shop.confirm(*good(shop, 1))
    path = shop.run_dir() / "backlog-items.json"
    data = json.loads(path.read_text())
    data["items"][0]["evidence"] = []
    write_json(path, data)
    shop.sign()
    assert shop.states(1) == ["open"]


@pytest.mark.parametrize("last, changed, checkable, why", [
    ({"M-1": "blocked"}, set(), True, "its case M-1 failed"),
    ({}, None, True, "the commit of its check is not in the repository any more"),
    ({}, None, False, None),
])
def test_verdict_of_a_gone_record(last, changed, checkable, why):
    from cfab_cli.engine.backlog_confirm import verdict

    record = {"result": "gone", "cases": ["M-1"], "evidence": [{"ref": "src/a.py:1"}]}
    assert verdict(record, last, changed, checkable) == why


@pytest.mark.parametrize("result", ["still_there", "unclear"])
def test_verdict_without_a_note_still_says_why(result):
    from cfab_cli.engine.backlog_confirm import verdict

    assert "the check" in verdict({"result": result, "note": None}, {}, None, True)
