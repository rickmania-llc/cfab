"""Verdicts of a bot, the rows made of them, the user's decisions, and what an accept writes."""

from __future__ import annotations

import json
import re

import pytest

from tests.bundle_support import set_lock_timeout
from tests.index_engine_support import Held
from tests.shop_support import SIX, Shop, cfab_list, fail_rename, tree_bytes

ANSWER = "<!-- cfab-backlog-answer 1 -->"
NEW = "The basket page needs ten seconds to open"
FOUR = ("file", "same_as", "leave_out")


@pytest.fixture
def shop(cfab_dir, tmp_path):
    store = Shop(cfab_dir, tmp_path)
    store.add_six()
    return store


def new_text(title: str = NEW, *fields: str, uid: str | None = None) -> str:
    comment = [f"  <!-- cfab-item {uid} -->"] if uid else []
    return "\n".join([f"- [ ] **{title}**", *comment, *(f"  - {line}" for line in fields)]) + "\n"


def record(shop, result: str, **more) -> dict:
    """A check or a fix at HEAD, with a line that is there."""
    return {"result": result, "commit": shop.git("rev-parse", "HEAD"),
            "evidence": [{"ref": "src/export.py:2", "note": "seen"}], "note": "Looked at it.", **more}


def draft(impact: str = "high", **more) -> dict:
    return {"title": "The basket page is slow", "type": "bug", "impact": impact, "consequence": "Buyers leave.", **more}


def none(shop, entry: int = 1, check: str = "still_there", impact: str = "high", **more) -> dict:
    return {"entry": entry, "match": {"is": "none"}, "check": record(shop, check, **more), "draft": draft(impact)}


def maybe(entry: int, item: str, how: str = "maybe") -> dict:
    return {"entry": entry, "match": {"is": how, "item": item, "why": "The same page."}}


def fix(shop, entry: int, result: str = "there", **more) -> dict:
    return {"entry": entry, "fix": record(shop, result, **more)}


def compared(shop, text: str, *verdicts: dict, decisions: tuple = ()) -> str:
    """Compare a list, hand in the verdicts and store the decisions."""
    made = shop.compare(text)["id"]
    if verdicts:
        shop.propose(made, *verdicts)
    if decisions:
        shop.decide(made, *decisions)
    return made


def row(shop, made: str, entry: int = 1) -> dict:
    return next(r for r in shop.shown(made)["entries"] if r["entry"] == entry)


def offered(shown: dict) -> list[str]:
    return list(dict.fromkeys(offer["do"] for offer in shown["offers"]))


def bad_verdicts(shop, made: str, *verdicts: dict) -> list:
    """Hand in verdicts that are refused, and give the entries that are named."""
    path = shop.dir / "backlogs" / "shop-api" / "proposals" / f"{made}.json"
    before = path.read_bytes()
    error = shop.refused("backlog", "propose", "shop-api", made, "--input", "-", code="VALIDATION_ERROR",
                         stdin=json.dumps({"verdicts": list(verdicts)}))
    assert path.read_bytes() == before
    return list(dict.fromkeys(fault["entry"] for fault in error["details"]["faults"]))


def bad_decision(shop, made: str, *decisions: dict, **want) -> dict:
    path = shop.dir / "backlogs" / "shop-api" / "proposals" / f"{made}.json"
    before = path.read_bytes()
    error = shop.refused("backlog", "decide", "shop-api", made, "--input", "-",
                         stdin=json.dumps({"decisions": list(decisions)}), **want)
    assert path.read_bytes() == before
    return error


def items_bytes(shop) -> dict:
    return tree_bytes(shop.dir / "backlogs" / "shop-api" / "items")


def of_lee(shop, number: int) -> list[dict]:
    return [s for s in shop.item(number)["sightings"] if s["source"].get("name") == "Lee"]


def dones(answer: dict) -> dict[int, str]:
    return {each["entry"]: each["did"] for each in answer["done"]}


def test_R6_T1_propose_stores_verdicts(shop):
    made = shop.compare(f"- {NEW}")["id"]
    answer = shop.propose(made, none(shop))
    data = shop.stored(made)
    assert (answer["state"], answer["revision"], data["revision"]) == ("ready", 2, 2)
    assert data["verdicts"]["1"]["match"] == {"is": "none"}


def test_R6_T2_propose_changes_no_item(shop):
    text = cfab_list(shop.their_item(1, ticked=True), new_text(), new_text("Another thing"))
    before = items_bytes(shop)
    compared(shop, text, fix(shop, 1), none(shop, 2), maybe(3, "shop-api-3"))
    assert items_bytes(shop) == before


def test_R6_T3_item_of_this_project(shop):
    shop.second_project()
    made = shop.compare("- a\n- b")["id"]
    assert bad_verdicts(shop, made, maybe(1, "cart-web-1", "same"), maybe(2, "shop-api-99", "same")) == [1, 2]


def test_R6_T4_same_and_maybe_need_a_reason(shop):
    made = shop.compare("- a")["id"]
    assert bad_verdicts(shop, made, {"entry": 1, "match": {"is": "maybe", "item": "shop-api-3"}}) == [1]


def test_R6_T5_unknown_entry(shop):
    made = shop.compare("- a\n- b\n- c\n- d")["id"]
    assert bad_verdicts(shop, made, maybe(99, "shop-api-3")) == [99]


def test_R6_T6_a_fix_needs_evidence(shop):
    made = shop.compare(cfab_list(shop.their_item(1, ticked=True)))["id"]
    assert bad_verdicts(shop, made, fix(shop, 1, evidence=[])) == [1]
    assert bad_verdicts(shop, made, fix(shop, 1, evidence=[{"ref": "src/export.py:900"}])) == [1]


def test_R6_T7_evidence_outside_the_project(shop):
    made = shop.compare("- a")["id"]
    assert bad_verdicts(shop, made, none(shop, check="gone", evidence=[{"ref": "../../outside.py"}])) == [1]


def test_R6_T8_place_outside_the_project(shop):
    made = shop.compare("- a")["id"]
    assert bad_verdicts(shop, made, none(shop, place={"path": "../../etc/passwd", "line": 1})) == [1]


def test_R6_T9_commit_that_head_does_not_hold(shop):
    other = shop.commit_on("their-fix", "src/export.py", "def export_orders(orders):\n    return orders\n")
    made = shop.compare(cfab_list(shop.their_item(1, ticked=True)))["id"]
    assert bad_verdicts(shop, made, fix(shop, 1, commit=other)) == [1]


def test_R6_T10_commit_before_head(shop):
    shop.commit("src/new.py", "x = 1\n")
    made = compared(shop, cfab_list(shop.their_item(1, ticked=True)), fix(shop, 1, commit=shop.start))
    assert shop.stored(made)["verdicts"]["1"]["fix"]["commit"] == shop.start


def test_R6_T11_unclear_needs_a_note(shop):
    made = shop.compare(cfab_list(shop.their_item(1, ticked=True)))["id"]
    for result in ("unclear", "not_found"):
        assert bad_verdicts(shop, made, fix(shop, 1, result, note=None)) == [1]


def test_R6_T12_draft_with_an_unknown_value(shop):
    made = shop.compare("- a")["id"]
    for wrong in ({"type": "idea"}, {"impact": "urgent"}):
        assert bad_verdicts(shop, made, {**none(shop), "draft": draft(**{"impact": "high", **wrong})}) == [1]


def test_R6_T13_all_faults_come_back(shop):
    made = shop.compare("- a\n- b\n- c\n- d")["id"]
    bad = [maybe(1, "shop-api-99"), {**none(shop, 2), "draft": draft("urgent")}, none(shop, 3, place={"path": "../x"})]
    assert bad_verdicts(shop, made, *bad, none(shop, 4)) == [1, 2, 3]


def test_R6_T14_part_of_an_earlier_entry_only(shop):
    made = shop.compare("- a\n- b\n- c\n- d\n- e")["id"]
    assert bad_verdicts(shop, made, {"entry": 2, "part_of": 5}) == [2]


def test_R6_T15_a_second_call_replaces(shop):
    made = compared(shop, cfab_list(shop.their_item(1, ticked=True)), fix(shop, 1, "unclear"))
    shop.propose(made, fix(shop, 1))
    assert shop.stored(made)["verdicts"]["1"]["fix"]["result"] == "there"


def test_R6_T16_a_done_row_keeps_its_verdict(shop):
    made = compared(shop, cfab_list(shop.their_item(1, ticked=True), new_text()), fix(shop, 1))
    shop.accept(made, "--entries", "1")
    before = shop.stored(made)
    shop.propose(made, fix(shop, 1, "unclear"))
    after = shop.stored(made)
    assert after["verdicts"]["1"] == before["verdicts"]["1"] and after["done"] == before["done"]


def test_R6_T17_their_values_win_over_the_draft(shop):
    made = compared(shop, cfab_list(new_text(NEW, "Type: fix. Impact: low.")), none(shop, impact="high"))
    assert (row(shop, made)["new"]["type"], row(shop, made)["new"]["impact"]) == ("fix", "low")


def test_R6_T18_new_is_filed_by_default(shop):
    shown = row(shop, compared(shop, f"- {NEW}", none(shop, impact="high")))
    assert shown["label"] == "New" and shown["default"] == {"do": "file", "impact": "high"}
    assert [o["impact"] for o in shown["offers"] if o["do"] == "file"] == ["high", "critical", "medium", "low"]
    assert offered(shown) == list(FOUR)


def test_R6_T19_new_but_not_in_the_code(shop):
    shown = row(shop, compared(shop, f"- {NEW}", none(shop, check="gone")))
    assert shown["label"] == "New, not in the code" and shown["default"] == {"do": "leave_out"}
    assert set(offered(shown)) == set(FOUR)


def test_R6_T20_new_and_not_sure(shop):
    shown = row(shop, compared(shop, f"- {NEW}", none(shop, check="unclear")))
    assert shown["label"] == "New, not sure" and shown["default"] is None and set(offered(shown)) == set(FOUR)


def test_R6_T21_maybe_the_same(shop):
    shown = row(shop, compared(shop, f"- {NEW}", maybe(1, "shop-api-3")))
    assert shown["label"] == "Maybe the same" and shown["default"] is None
    assert {"do": "same_as", "item": "shop-api-3"} in shown["offers"] and set(offered(shown)) == set(FOUR)


def test_R6_T22_likeness_alone_is_a_maybe(shop):
    shown = row(shop, compared(shop, "- The country is lost, see shop-api-3."))
    assert shown["label"] == "Maybe the same" and shown["default"] is None and shown["needs"] == ["match"]


def test_R6_T23_none_outranks_a_maybe_of_the_code(shop):
    shown = row(shop, compared(shop, "- The country is lost, see shop-api-3.", none(shop)))
    assert shown["label"] == "New" and shown["default"]["do"] == "file" and shown["maybe"] == []


def test_R6_T24_a_fix_that_is_here_closes(shop):
    shown = row(shop, compared(shop, cfab_list(shop.their_item(1, ticked=True)), fix(shop, 1)))
    assert shown["default"] == {"do": "close"} and offered(shown) == ["close", "note", "leave_out"]


def test_R6_T25_a_fix_that_is_not_here_stays_open(shop):
    made = shop.compare(cfab_list(shop.their_item(2, ticked=True)))["id"]
    for result in ("not_found", "unclear"):
        shop.propose(made, fix(shop, 1, result))
        shown = row(shop, made)
        assert shown["default"] == {"do": "note"} and offered(shown) == ["note", "leave_out"]


def test_R6_T26_another_text_is_kept(shop):
    shown = row(shop, compared(shop, cfab_list(shop.their_item(3, ("street and city", "the street")))))
    assert shown["label"] == "Known, their text differs"
    assert shown["default"] == {"do": "note"} and offered(shown) == ["note", "leave_out"]


def test_R6_T27_known_entries(shop):
    text = shop.markdown()
    shop.make_feature("shop-api-2")
    shop.ok("backlog", "close", "shop-api-3", "--commit", shop.start)
    shop.ok("backlog", "dismiss", "shop-api-4", "--reason", "Not wanted")
    shown = {r["here"]["item"][-1]: r for r in shop.shown(shop.compare(text)["id"])["entries"]}
    assert [shown[n]["label"] for n in "1234"] == ["Known", "Known", "Known and fixed", "Known and dismissed"]
    assert all(shown[n]["default"] == {"do": "nothing"} for n in "1234")


def dismissed_there(shop, number: int = 4) -> str:
    """An answer whose sender dismissed the item in their own backlog."""
    text = shop.their_item(number)
    head, rest = text.split("\n", 1)
    return cfab_list(f"{head}\n  <!-- cfab-here shop-web-8 {'b' * 32} dismissed -->\n{rest}", head=ANSWER)


def test_R6_T28_an_item_they_dismissed(shop):
    shown = row(shop, compared(shop, dismissed_there(shop)))
    assert shown["label"] == "They dismissed it" and shown["default"] is None and set(offered(shown)) == {"dismiss", "nothing"}


def test_R6_T29_nothing_to_do(shop):
    shop.second_project()
    text = cfab_list(new_text("Hello"), new_text("a"), new_text("The cart", uid=shop.item("cart-web-1")["uid"]))
    made = compared(shop, text, {"entry": 1, "no_entry": True}, {"entry": 2, "part_of": 1})
    assert [r["default"] for r in shop.shown(made)["entries"]] == [{"do": "nothing"}] * 3


def test_R6_T30_decide_stores_a_choice(shop):
    made = compared(shop, f"- {NEW}", none(shop))
    before = shop.stored(made)["revision"]
    shop.decide(made, {"entry": 1, "do": "same_as", "item": "shop-api-3"})
    data, decision = shop.stored(made), row(shop, made)["decision"]
    assert (decision["do"], decision["item"]) == ("same_as", "shop-api-3")
    assert data["decisions"]["1"]["item"] == "shop-api-3" and data["revision"] == before + 1


def test_R6_T31_another_impact(shop):
    made = compared(shop, f"- {NEW}", none(shop, impact="medium"), decisions=({"entry": 1, "do": "file", "impact": "high"},))
    shop.accept(made)
    assert shop.item(7)["impact"] == "high"


def test_R6_T32_a_choice_that_is_not_offered(shop):
    made = compared(shop, cfab_list(new_text(), shop.their_item(2, ticked=True)), none(shop), fix(shop, 2, "not_found"))
    for entry in (1, 2):
        bad_decision(shop, made, {"entry": entry, "do": "close"}, reason="not_offered")


def test_R6_T33_dismiss_needs_a_reason(shop):
    made = compared(shop, dismissed_there(shop))
    bad_decision(shop, made, {"entry": 1, "do": "dismiss"}, code="VALIDATION_ERROR")


def test_R6_T34_same_as_needs_an_item_of_this_project(shop):
    shop.second_project()
    made = compared(shop, f"- {NEW}", none(shop))
    for item in ("cart-web-1", "shop-api-99"):
        bad_decision(shop, made, {"entry": 1, "do": "same_as", "item": item})


def test_R6_T35_one_bad_decision_stores_none(shop):
    made = compared(shop, "- a\n- b", none(shop, 1), none(shop, 2))
    bad_decision(shop, made, {"entry": 1, "do": "leave_out"}, {"entry": 2, "do": "close"}, reason="not_offered")


def at_revision_4(shop) -> str:
    made = compared(shop, f"- {NEW}", none(shop), decisions=({"entry": 1, "do": "leave_out"},))
    shop.decide(made, {"entry": 1, "do": "file"})
    assert shop.stored(made)["revision"] == 4
    return made


def test_R6_T36_decision_on_an_old_revision(shop):
    made = at_revision_4(shop)
    before = shop.stored(made)
    shop.refused("backlog", "decide", "shop-api", made, "--input", "-", "--revision", "3", reason="stale_proposal",
                 stdin=json.dumps({"decisions": [{"entry": 1, "do": "leave_out"}]}))
    assert shop.stored(made) == before


def four_rows(shop) -> str:
    """Rows to close 1, to note on 2, to keep words with 3, and to file a new one."""
    text = cfab_list(shop.their_item(1, ticked=True), shop.their_item(2, ("- Note:", "- Note: Done last week"), ticked=True),
                     shop.their_item(3, ("street and city", "the street")), new_text())
    return compared(shop, text, fix(shop, 1), fix(shop, 2, "not_found"), none(shop, 4))


def test_R6_T37_defaults_are_carried_out(shop):
    made = four_rows(shop)
    answer = shop.accept(made)
    assert dones(answer) == {1: "close", 2: "note", 3: "note", 4: "file"} and answer["state"] == "settled"
    assert shop.states(1, 2, 3, 7) == ["fixed", "open", "open", "open"]


def test_R6_T38_a_filed_item(shop):
    text = cfab_list(new_text("Search is case bound", "Type: bug. Impact: high.", "Problem: Search compares letter by letter.",
                              "If it is not fixed: Buyers find nothing."))
    made = compared(shop, text, none(shop, place={"path": "src/search.py", "line": 2, "symbol": "search"}))
    shop.accept(made)
    item = shop.item(7)
    assert (item["state"], item["title"], item["type"], item["impact"]) == ("open", "Search is case bound", "bug", "high")
    assert item["consequence"] == "Buyers find nothing."
    assert (item["place"]["path"], item["place"]["line"]) == ("src/search.py", 2)
    assert item["sightings"][0]["source"]["name"] == "Lee" and item["last_check"]["result"] == "still_there"
    assert shop.run("validate")[1]["result"]["clean"] is True


def test_R6_T39_description_without_its_frame(shop):
    text = cfab_list(new_text(NEW, "Type: bug. Impact: low.", "Place: `src/search.py`, line 2", "Problem: Search compares letter by letter."))
    shop.accept(compared(shop, text, none(shop)))
    assert shop.item(7)["description"] == "Search compares letter by letter."


def test_R6_T40_the_draft_never_replaces_their_description(shop):
    verdict = none(shop)
    verdict["draft"]["description"] = "Words of a bot"
    shop.accept(compared(shop, f"- {NEW}\n  It loads every picture.", verdict))
    assert "It loads every picture." in shop.item(7)["description"] and "Words of a bot" not in json.dumps(shop.item(7))


def test_R6_T41_a_new_item_names_what_it_is_like(shop):
    text = cfab_list(new_text("The address form loses the postcode", "Place: `src/address.py`, line 2, `save_address`",
                              "Problem: The form does not keep the postcode of a customer."))
    made = compared(shop, text, none(shop, place={"path": "src/address.py", "line": 2, "symbol": "save_address"}))
    shop.accept(made)
    assert shop.item(7)["maybe_same_as"] == [3]


def critical(title: str, uid: str | None = None) -> str:
    return new_text(title, "Type: bug. Impact: critical.", "Problem: The country is not there.", uid=uid)


def test_R6_T42_same_as_adds_a_sighting(shop):
    made = compared(shop, cfab_list(critical("No country")), none(shop), decisions=({"entry": 1, "do": "same_as", "item": "shop-api-3"},))
    before = len(shop.item(3)["sightings"])
    shop.accept(made)
    seen = shop.item(3)["sightings"]
    assert len(seen) == before + 1 and seen[-1]["source"]["name"] == "Lee"
    assert (seen[-1]["title"], seen[-1]["description"], seen[-1]["impact"]) == ("No country", "The country is not there.", "critical")


def test_R6_T43_a_sighting_changes_nothing_else(shop):
    before = shop.item(3)
    shop.accept(compared(shop, cfab_list(critical("No country", before["uid"]))))
    after = shop.item(3)
    assert len(of_lee(shop, 3)) == 1
    assert [after[k] for k in ("title", "description", "impact", "state")] == [before[k] for k in ("title", "description", "impact", "state")]


def test_R6_T44_a_sighting_never_opens_an_item(shop):
    shop.ok("backlog", "close", "shop-api-2", "--commit", shop.start)
    shop.ok("backlog", "change", "shop-api-4", "--impact", "low")
    shop.ok("backlog", "dismiss", "shop-api-4", "--reason", "Not wanted")
    text = cfab_list(critical("Coupon twice"), critical("Twice in the list"))
    shop.accept(compared(shop, text, maybe(1, "shop-api-2", "same"), maybe(2, "shop-api-4", "same")))
    assert shop.states(2, 4) == ["fixed", "dismissed"] and len(of_lee(shop, 2)) == len(of_lee(shop, 4)) == 1


def test_R6_T45_a_claim_leaves_its_trace(shop):
    text = cfab_list(shop.their_item(2, ("- Note:", "- Note: Done last week"), ticked=True))
    shop.accept(compared(shop, text, fix(shop, 1, "not_found")))
    item = shop.item(2)
    assert item["state"] == "open" and item["last_check"]["result"] in ("still_there", "unclear")
    assert f"Said to be fixed by Lee, not found here at {shop.start[:12]}" in item["last_check"]["note"]
    assert "Done last week" in item["last_check"]["note"]


def test_R6_T46_a_fix_closes_the_item(shop):
    first = shop.commit("src/export.py", "def export_orders(orders):\n    return list(orders)\n")
    shop.commit("src/other.py", "x = 1\n")
    shop.accept(compared(shop, cfab_list(shop.their_item(1, ticked=True)), fix(shop, 1, fixed_in=first)))
    assert shop.states(1) == ["fixed"] and shop.item(1)["resolution"]["commit"] == first and len(of_lee(shop, 1)) == 1


def test_R6_T47_a_planned_item_is_closed(shop):
    shop.make_feature("shop-api-1")
    shop.accept(compared(shop, cfab_list(shop.their_item(1, ticked=True)), fix(shop, 1)))
    resolution = shop.item(1)["resolution"]
    assert shop.states(1) == ["fixed"] and resolution["feature"]["feature"] == "export-fixes"


def test_R6_T48_a_dismissal_takes_the_reason(shop):
    made = compared(shop, dismissed_there(shop), decisions=({"entry": 1, "do": "dismiss", "reason": "Not wanted"},))
    shop.accept(made)
    assert shop.states(4) == ["dismissed"] and shop.item(4)["resolution"]["reason"] == "Not wanted" and len(of_lee(shop, 4)) == 1


def test_R6_T49_a_known_entry_adds_nothing(shop):
    before = items_bytes(shop)
    assert dones(shop.accept(shop.compare(cfab_list(shop.their_item(1)))["id"])) == {1: "nothing"}
    assert items_bytes(shop) == before


def test_R6_T50_an_entry_left_out(shop):
    made = compared(shop, f"- {NEW}", none(shop), decisions=({"entry": 1, "do": "leave_out"},))
    before = items_bytes(shop)
    shop.accept(made)
    assert items_bytes(shop) == before and shop.stored(made)["done"]["1"]["did"] == "leave_out"


def test_R6_T51_the_same_words_once(shop):
    text = cfab_list(shop.their_item(3, ("street and city", "the street")))
    for _ in range(2):
        shop.accept(shop.compare(text)["id"])
    assert len(of_lee(shop, 3)) == 1


def test_R6_T52_only_the_named_rows(shop):
    made = four_rows(shop)
    shop.decide(made, {"entry": 2, "do": "leave_out"}, {"entry": 4, "do": "leave_out"})
    assert dones(shop.accept(made, "--entries", "1,3")) == {1: "close", 3: "note"}
    data = shop.stored(made)
    assert set(data["done"]) == {"1", "3"} and set(data["decisions"]) == {"2", "4"}


def test_R6_T53_a_named_row_without_a_choice(shop):
    made = compared(shop, cfab_list(shop.their_item(1, ticked=True), new_text()), fix(shop, 1), maybe(2, "shop-api-3"))
    before = tree_bytes(shop.dir / "backlogs")
    error = shop.refused("backlog", "accept", "shop-api", made, "--entries", "1,2")
    assert "2" in error["message"] and tree_bytes(shop.dir / "backlogs") == before


def test_R6_T54_rows_without_a_choice_wait(shop):
    made = compared(shop, cfab_list(shop.their_item(1, ticked=True), new_text()), fix(shop, 1), maybe(2, "shop-api-3"))
    answer = shop.accept(made)
    assert dones(answer) == {1: "close"} and answer["undecided"] == [2] and answer["state"] != "settled"


def test_R6_T55_a_second_accept(shop):
    made = four_rows(shop)
    shop.accept(made)
    before = tree_bytes(shop.dir / "backlogs")
    assert shop.accept(made)["done"] == []
    assert tree_bytes(shop.dir / "backlogs") == before


def test_R6_T56_a_preview_writes_nothing(shop):
    made = four_rows(shop)
    before = tree_bytes(shop.dir / "backlogs")
    assert dones(shop.accept(made, "--preview")) == {1: "close", 2: "note", 3: "note", 4: "file"}
    assert tree_bytes(shop.dir / "backlogs") == before


def test_R6_T57_accept_on_an_old_revision(shop):
    made = at_revision_4(shop)
    before = tree_bytes(shop.dir / "backlogs")
    shop.refused("backlog", "accept", "shop-api", made, "--revision", "3", reason="stale_proposal")
    assert tree_bytes(shop.dir / "backlogs") == before


def test_R6_T58_a_join_is_followed(shop):
    made = compared(shop, f"- {NEW}", none(shop), decisions=({"entry": 1, "do": "same_as", "item": "shop-api-3"},))
    shop.ok("backlog", "merge", "shop-api-3", "--into", "shop-api-4")
    shop.accept(made)
    assert len(of_lee(shop, 4)) == 1 and of_lee(shop, 3) == []


def test_R6_T59_an_item_that_is_no_longer_open(shop):
    made = compared(shop, cfab_list(shop.their_item(1, ticked=True)), fix(shop, 1))
    shop.ok("backlog", "dismiss", "shop-api-1", "--reason", "Not wanted")
    answer = shop.accept(made)
    assert [s["reason"] for s in answer["skipped"]] == ["state_changed"]
    assert shop.states(1) == ["dismissed"] and shop.stored(made)["done"] == {} and answer["state"] != "settled"


def test_R6_T60_a_fix_that_head_lost(shop):
    first = shop.commit("src/export.py", "def export_orders(orders):\n    return list(orders)\n")
    made = compared(shop, cfab_list(shop.their_item(1, ticked=True)), fix(shop, 1, fixed_in=first))
    shop.git("reset", "-q", "--hard", shop.start)
    assert [s["reason"] for s in shop.accept(made)["skipped"]] == ["fix_not_here"] and shop.states(1) == ["open"]


TILES = {"title": "The tiles overlap on a small screen", "type": "bug", "impact": "low",
         "description": "render_tiles sets a fixed width for each tile.",
         "place": {"path": "src/tiles.py", "line": 4, "symbol": "render_tiles"}}


def tiles_text(title: str = TILES["title"], problem: str = TILES["description"]) -> str:
    return cfab_list(new_text(title, "Type: bug. Impact: low.", "Place: `src/tiles.py`, line 4, `render_tiles`", f"Problem: {problem}"))


def test_R6_T61_filed_meanwhile(shop):
    made = compared(shop, tiles_text(), none(shop))
    shop.add([TILES])
    assert [(s["reason"], s["item"]) for s in shop.accept(made)["skipped"]] == [("now_known", "shop-api-7")]
    assert not shop.item_file("shop-api-8").exists()
    shown = row(shop, made)
    assert shown["label"] == "Known" and shown["here"]["item"] == "shop-api-7"


def test_R6_T62_maybe_the_same_filed_meanwhile(shop):
    made = compared(shop, tiles_text("The tiles flicker", "The tiles are drawn again at every move."), none(shop))
    shop.add([TILES])
    shop.accept(made)
    assert shop.item(8)["title"] == "The tiles flicker" and shop.item(8)["maybe_same_as"] == [7]


def test_R6_T63_a_decision_for_an_item_that_is_gone(shop):
    shop.add([TILES])
    made = compared(shop, f"- {NEW}", none(shop), decisions=({"entry": 1, "do": "same_as", "item": "shop-api-7"},))
    shop.item_file("shop-api-7").unlink()
    assert [s["reason"] for s in shop.accept(made)["skipped"]] == ["unknown_item"]


def test_R6_T64_skipped_rows_hold_nothing_up(shop):
    text = cfab_list(shop.their_item(1, ticked=True), shop.their_item(3, ("street and city", "the street")), new_text())
    made = compared(shop, text, fix(shop, 1), none(shop, 3))
    shop.ok("backlog", "dismiss", "shop-api-1", "--reason", "Not wanted")
    revision = shop.stored(made)["revision"]
    answer = shop.accept(made)
    assert dones(answer) == {2: "note", 3: "file"}
    assert [(s["entry"], s["reason"]) for s in answer["skipped"]] == [(1, "state_changed")]
    assert shop.stored(made)["revision"] == revision + 1


def test_R6_T65_a_choice_that_no_longer_fits(shop):
    made = compared(shop, cfab_list(shop.their_item(1, ticked=True)), fix(shop, 1), decisions=({"entry": 1, "do": "close"},))
    shop.ok("backlog", "close", "shop-api-1", "--commit", shop.start)
    shown = row(shop, made)
    assert (shown["label"], shown["decision"], shown["remark"]) == ("Known and fixed", None, "Changed since you chose")


def test_R6_T66_a_fault_leaves_all_as_it_was(shop, monkeypatch):
    made = compared(shop, cfab_list(shop.their_item(1, ticked=True), shop.their_item(3, ("street and city", "the street"))), fix(shop, 1))
    before = tree_bytes(shop.dir / "backlogs")
    fail_rename(monkeypatch, shop.item_file("shop-api-3"))
    shop.refused("backlog", "accept", "shop-api", made)
    assert tree_bytes(shop.dir / "backlogs") == before


def test_R6_T67_a_held_lock(shop, monkeypatch):
    made = four_rows(shop)
    before = tree_bytes(shop.dir / "backlogs")
    set_lock_timeout(monkeypatch, 0.2)
    held = Held(shop.dir / "backlogs" / "shop-api" / "backlog.json")
    try:
        shop.refused("backlog", "accept", "shop-api", made, code="LOCK_TIMEOUT")
    finally:
        held.release()
    assert tree_bytes(shop.dir / "backlogs") == before


def test_R6_T68_a_list_alone_never_dismisses_joins_or_raises(shop):
    impact = shop.item(6)["impact"]
    text = "\n".join([dismissed_there(shop), new_text("The country"), critical("Rows are lost", shop.item(6)["uid"])])
    made = compared(shop, text, maybe(2, "shop-api-3"))
    shop.accept(made)
    assert shop.states(4) == ["open"] and of_lee(shop, 3) == [] and shop.item(6)["impact"] == impact


def test_R6_T69_an_unknown_proposal(shop):
    for verb, key in (("propose", "verdicts"), ("decide", "decisions")):
        shop.refused("backlog", verb, "shop-api", "p-00000000", "--input", "-", stdin=json.dumps({key: []}), reason="unknown_proposal")
    shop.refused("backlog", "accept", "shop-api", "p-00000000", reason="unknown_proposal")


def test_two_new_entries_of_one_list_are_both_filed(shop):
    text = cfab_list(tiles_text().split("\n\n", 1)[1], tiles_text(TILES["title"] + " again").split("\n\n", 1)[1])
    shop.accept(compared(shop, text, none(shop, 1), none(shop, 2)))
    assert shop.item(8)["maybe_same_as"] == [7]


def test_a_row_that_was_skipped_once_can_be_settled(shop):
    made = compared(shop, cfab_list(shop.their_item(1, ticked=True)), fix(shop, 1))
    shop.ok("backlog", "dismiss", "shop-api-1", "--reason", "Not wanted")
    shop.accept(made)
    assert shop.accept(made)["state"] == "settled" and shop.states(1) == ["dismissed"]


def test_words_of_a_free_text_in_the_form_of_cfab(shop):
    shop.accept(compared(shop, new_text(NEW, "Type: bug. Impact: low.", "Problem: It loads every picture."), none(shop)))
    item = shop.item(7)
    assert item["description"] == "It loads every picture." and re.search("basket", item["title"])
    assert len(SIX) == 6


def test_a_decision_that_cannot_be_taken_changes_nothing(shop):
    made = compared(shop, new_text() + new_text("Another problem of the basket"), none(shop, 1), none(shop, 2))
    bad_decision(shop, made, {"entry": 1, "do": "file", "impact": "huge"}, reason="bad_impact")
    bad_decision(shop, made, {"entry": 9, "do": "file"}, reason="unknown_entry")
    bad_decision(shop, made, "file", reason="unknown_entry")
    shop.accept(made, "--entries", "1")
    bad_decision(shop, made, {"entry": 1, "do": "leave_out"}, reason="not_offered")


def test_a_decision_can_be_taken_back(shop):
    made = compared(shop, new_text(), none(shop), decisions=({"entry": 1, "do": "leave_out"},))
    assert shop.stored(made)["decisions"]
    shop.decide(made, {"entry": 1, "do": None})
    assert shop.stored(made)["decisions"] == {}


@pytest.mark.parametrize(("entries", "reason"), [("one", "bad_input"), (",", "bad_input"), ("1,7", "unknown_entry")])
def test_accept_refuses_entries_it_does_not_know(shop, entries, reason):
    made = compared(shop, new_text(), none(shop))
    before = items_bytes(shop)
    shop.refused("backlog", "accept", "shop-api", made, "--entries", entries, reason=reason)
    assert items_bytes(shop) == before


@pytest.mark.parametrize(("verdict", "field"), [
    ({}, ""),
    ({"match": "none"}, "match"),
    ({"match": {"is": "perhaps"}}, "match"),
    ({"check": {"result": "good"}}, "check"),
    ({"check": "still_there"}, "check"),
    ({"draft": "a text"}, "draft"),
])
def test_a_verdict_of_a_wrong_shape_is_refused_by_name(shop, verdict, field):
    made = shop.compare(new_text())["id"]
    sent = json.dumps({"verdicts": [{**none(shop), **verdict} if verdict else {"entry": 1}]})
    error = shop.refused("backlog", "propose", "shop-api", made, "--input", "-", stdin=sent)
    assert (1, field) in {(fault["entry"], fault["field"]) for fault in error["details"]["faults"]}
    assert shop.stored(made)["verdicts"] == {}


@pytest.mark.parametrize("sent", ["[]", "{}", '{"verdicts": 1}'])
def test_input_without_its_list_is_refused(shop, sent):
    made = shop.compare(new_text())["id"]
    shop.refused("backlog", "propose", "shop-api", made, "--input", "-", stdin=sent, reason="bad_input")


@pytest.mark.parametrize(("changes", "why"), [
    ({"schema_version": None}, "has no schema_version"),
    ({"schema_version": 99}, "written by a newer CFAB"),
    ({"kind": "guess"}, "is damaged"),
    ({"verdicts": []}, "is damaged"),
])
def test_a_proposal_that_cannot_be_used_says_why_and_can_be_discarded(shop, changes, why):
    made = shop.compare(new_text())["id"]
    shop.settle(made, **changes)
    error = shop.refused("backlog", "proposal", "shop-api", made)
    assert why in error["message"] and "backlog discard" in error["message"]
    shop.ok("backlog", "discard", "shop-api", made)
    assert shop.proposal_files() == []


@pytest.mark.parametrize("result", ["still_there", "gone", "unclear"])
@pytest.mark.parametrize("bad", [
    {"place": {"path": "src/export.py", "line": "2"}},
    {"place": {"path": "src/export.py", "line": 0}},
    {"place": {"path": "src/export.py", "line": 2, "symbol": 7}},
    {"place": {"path": "../../etc/passwd"}},
    {"place": "src/export.py"},
    {"evidence": [{"ref": "src/export.py:2"}, {"ref": 5}]},
    {"evidence": [{"ref": "src/export.py:2"}, {"ref": "src/export.py:2", "note": ["x"]}]},
    {"evidence": "src/export.py:2"},
])
def test_a_place_or_evidence_of_a_wrong_form_is_refused_for_every_result(shop, result, bad):
    made = shop.compare(f"- {NEW}")["id"]
    assert bad_verdicts(shop, made, none(shop, check=result, **bad)) == [1]


def test_a_good_place_is_filed_for_every_result(shop):
    made = compared(shop, "- One thing\n- Two of them\n- Three", *(
        none(shop, n, check=result, place={"path": " src/export.py ", "line": 2}) for n, result in enumerate(("still_there", "gone", "unclear"), 1)))
    shop.decide(made, *({"entry": n, "do": "file"} for n in (1, 2, 3)))
    shop.accept(made)
    assert [(shop.item(n)["place"]["path"], shop.item(n)["place"]["line"]) for n in (7, 8, 9)] == [("src/export.py", 2)] * 3


def test_answering_one_need_after_the_other(shop):
    made = shop.compare(cfab_list(new_text(), new_text("Something else is slow").replace("[ ]", "[x]")))["id"]
    given = {1: none(shop, 1), 2: {**maybe(2, "shop-api-1", "same"), **fix(shop, 2)}}
    for _round in range(3):
        asked = {row["entry"]: row["needs"] for row in shop.shown(made)["entries"] if row["needs"]}
        if asked:
            state = shop.propose(made, *({"entry": n, **{need: given[n][need] for need in needs}} for n, needs in asked.items()))["state"]
    assert asked == {} and state == "ready"
    assert row(shop, made, 2)["here"]["item"] == "shop-api-1"


def test_another_match_makes_what_was_found_before_void(shop):
    made = compared(shop, f"- {NEW}", none(shop))
    shop.propose(made, {"entry": 1, "match": {"is": "none"}})
    assert {"check", "draft"} <= shop.stored(made)["verdicts"]["1"].keys()
    shop.propose(made, maybe(1, "shop-api-3"))
    assert not {"check", "draft"} & shop.stored(made)["verdicts"]["1"].keys()
    shop.propose(made, {"entry": 1, "no_entry": True})
    assert shop.stored(made)["verdicts"]["1"].keys() == {"no_entry", "by", "at"}


def test_a_draft_names_what_the_sender_did_not(shop):
    made = shop.compare(cfab_list(new_text(NEW, "Type: bug. Impact: low.", "If it is not fixed: People leave.")))["id"]
    short = {key: value for key, value in draft().items() if key != "consequence"}
    shop.propose(made, {**none(shop), "draft": short})
    free = shop.compare(f"- {NEW}")["id"]
    assert bad_verdicts(shop, free, {**none(shop), "draft": short}) == [1]
