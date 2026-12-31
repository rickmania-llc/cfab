"""The answer to a list, and the way back into the backlog of its sender."""

from __future__ import annotations

import json
import re
import time

import pytest

from tests.shop_support import EPIC, FEATURE, RUN_A, Shop, cfab_list, gone, tree_bytes, write_json

HERE = "3f9c2ab14d07"
THEIR_UID = "e" * 32
NEW = "The basket page needs ten seconds to open"
EXAMPLE = """<!-- cfab-backlog-answer 1 -->
# Answer to the list from Lee

Project `shop-api`, 2026-01-15, commit `3f9c2ab14d07`. 4 entries: 1 fixed, 2 open, 1 not decided yet.

A ticked box means: fixed here. The line "Here:" says what became of an entry.

1. [x] The export stops after 1000 orders
   <!-- cfab-here shop-api-27 0b8e6d1f7a2c4c39a5d4e8f1b2c3d4e5 fixed a81c0de94b17 -->
   - Here: known as `shop-api-27`, fixed in `a81c0de94b17`.
2. [ ] Coupons can be used twice when two tabs are open
   <!-- cfab-here shop-api-45 7f3c9a52b1e84d0c9b6a2f1d8e4c7a90 open -->
   - Here: new, filed as `shop-api-45`, impact high, open.
3. [ ] The address form forgets the country
   <!-- cfab-here shop-api-31 5d1c0b9e8f7a46c2b3a4958677665544 open -->
   - Here: known as `shop-api-31`, open. The fix was not found here at `3f9c2ab14d07`.
4. [ ] Search is slow
   - Here: not decided yet.
"""


@pytest.fixture
def shop(cfab_dir, tmp_path):
    store = Shop(cfab_dir, tmp_path)
    store.add_six()
    return store


@pytest.fixture
def second(tmp_path_factory):
    """Another store of another person, with items of its own."""
    folder = tmp_path_factory.mktemp("second")
    (folder / "cfab").mkdir()
    store = Shop(folder / "cfab", folder)
    store.add([{"title": "Refunds are booked twice", "type": "bug", "impact": "medium", "description": "It is booked again."},
               {"title": "The stored address is short", "type": "bug", "impact": "medium", "description": "Only two parts."},
               {"title": "Orders are missing in the books", "type": "bug", "impact": "high", "description": "They are cut."}])
    return store


def new_text(title: str = NEW, *fields: str, uid: str | None = None, box: str = " ") -> str:
    comment = [f"  <!-- cfab-item {uid} -->"] if uid else []
    return "\n".join([f"- [{box}] **{title}**", *comment, *(f"  - {line}" for line in fields)]) + "\n"


def same(shop, entry: int, item: str) -> dict:
    return {"entry": entry, "match": {"is": "same", "item": item, "why": "The same."}}


def none(shop, entry: int = 1, result: str = "still_there", impact: str = "medium") -> dict:
    return {"entry": entry, "match": {"is": "none"},
            "check": {"result": result, "commit": shop.start, "note": "Seen.", "evidence": [{"ref": "src/export.py:2"}]},
            "draft": {"title": "A new problem", "type": "bug", "impact": impact, "consequence": ""}}


def settled(shop, text: str, *verdicts: dict, decisions: tuple = (), sender: str = "Lee", extra: tuple = ()) -> str:
    """Compare a list, settle it, and give the proposal."""
    made = shop.compare(text, *extra, sender=sender)["id"]
    if verdicts:
        shop.propose(made, *verdicts)
    if decisions:
        shop.decide(made, *decisions)
    shop.accept(made)
    return made


def answer(shop, made: str, *extra: str) -> str:
    out = shop.tmp / "answer.md"
    out.unlink(missing_ok=True)
    shop.ok("backlog", "answer", "shop-api", made, "--out", str(out), *extra)
    return out.read_text("utf-8")


def said(text: str) -> list[str]:
    return re.findall(r"- Here: (.*)", text)


def source_of(shop, number: int, sender: str = "Lee") -> list[dict]:
    return [s["source"] for s in shop.item(number)["sightings"] if s["source"].get("name") == sender]


def put_item(shop, number: int, uid: str, **changes) -> None:
    from cfab_cli.engine import backlog as bl

    item = bl.make_item(number=number, title=f"Item {number}", item_type="bug", impact="high", uid=uid, now="2026-01-01T00:00:00Z")
    write_json(shop.item_file(f"shop-api-{number}"), {**item, **changes})


def edit_proposal(shop, made: str, **changes) -> None:
    write_json(shop.dir / "backlogs" / "shop-api" / "proposals" / f"{made}.json", {**shop.stored(made), **changes})


def test_R8_T1_the_number_on_the_other_side(shop):
    text = cfab_list(new_text(f"shop-api-7: {NEW}", uid=THEIR_UID))
    settled(shop, text, same(shop, 1, "shop-api-3"), extra=("--name", "shop-findings.md"))
    assert source_of(shop, 3) == [{"kind": "person", "name": "Lee", "their_number": 7, "their_item": "shop-api-7",
                                   "their_uid": THEIR_UID, "list": "shop-findings.md"}]


def test_R8_T2_a_free_list_gives_a_number_only(shop):
    settled(shop, f"1. a greeting\n2. {NEW}", {"entry": 1, "no_entry": True}, none(shop, 2), sender="Kim")
    source = source_of(shop, 7, "Kim")[0]
    assert source["their_number"] == 2 and not {"their_item", "their_uid"} & set(source)


def test_R8_T3_two_senders_keep_their_numbers(shop):
    settled(shop, cfab_list(new_text(f"shop-api-7: {NEW}", uid=THEIR_UID)), same(shop, 1, "shop-api-3"))
    settled(shop, "1. a\n2. No country", {"entry": 1, "no_entry": True}, same(shop, 2, "shop-api-3"), sender="Kim")
    assert [s["their_number"] for s in source_of(shop, 3)] == [7]
    assert [s["their_number"] for s in source_of(shop, 3, "Kim")] == [2]


def test_R8_T4_their_number_is_not_our_item(shop):
    before = shop.item_file("shop-api-2").read_bytes()
    settled(shop, cfab_list(new_text(f"shop-api-2: {NEW}", uid=THEIR_UID)), same(shop, 1, "shop-api-3"))
    assert len(source_of(shop, 3)) == 1 and shop.item_file("shop-api-2").read_bytes() == before


def test_R8_T5_the_example(shop, monkeypatch):
    from cfab_cli.engine import backlog_answer

    fixed_at = "a81c0de94b17" + "0" * 28
    put_item(shop, 27, "0b8e6d1f7a2c4c39a5d4e8f1b2c3d4e5", state="fixed", resolution={"kind": "fixed", "commit": fixed_at})
    put_item(shop, 31, "5d1c0b9e8f7a46c2b3a4958677665544")
    put_item(shop, 45, "7f3c9a52b1e84d0c9b6a2f1d8e4c7a90")
    made = shop.compare("1. The export stops after 1000 orders\n2. Coupons can be used twice when two tabs are open\n"
                        "3. [x] The address form forgets the country\n4. Search is slow\n")["id"]
    head = HERE + "0" * 28
    edit_proposal(
        shop, made,
        verdicts={"3": {"match": {"is": "same", "item": "shop-api-31", "why": "x"}, "fix": {"result": "not_found", "commit": head}}},
        done={"1": {"did": "nothing", "item": "shop-api-27"}, "2": {"did": "file", "item": "shop-api-45"},
              "3": {"did": "note", "item": "shop-api-31"}},
    )
    monkeypatch.setattr(backlog_answer, "now_utc", lambda: "2026-01-15T10:00:00Z")
    monkeypatch.setattr(backlog_answer.bp, "head_facts", lambda *_: type("Facts", (), {"tip": head}))
    assert answer(shop, made) == EXAMPLE


def test_R8_T6_before_the_accept(shop):
    made = shop.compare("- a\n- [x] b\n- c")["id"]
    shop.decide(made, *({"entry": n, "do": "file"} for n in (1, 2, 3)))
    text = answer(shop, made)
    assert said(text) == ["not decided yet."] * 3 and "[x]" not in text


def test_R8_T7_known_entries(shop):
    text = cfab_list(*(shop.their_item(n) for n in range(1, 6)))
    shop.make_feature("shop-api-2")
    shop.ok("backlog", "close", "shop-api-3", "--feature", f"{EPIC}/{FEATURE}")
    shop.ok("backlog", "close", "shop-api-4", "--commit", shop.start)
    shop.ok("backlog", "dismiss", "shop-api-5", "--reason", "Not wanted")
    assert said(answer(shop, settled(shop, text))) == [
        "known as `shop-api-1`, open.", "known as `shop-api-2`, planned.", "known as `shop-api-3`, fixed.",
        f"known as `shop-api-4`, fixed in `{shop.start[:12]}`.", "known as `shop-api-5`, dismissed."]


def test_R8_T8_a_filed_entry(shop):
    assert said(answer(shop, settled(shop, f"- {NEW}", none(shop)))) == ["new, filed as `shop-api-7`, impact medium, open."]


def test_R8_T9_an_entry_that_was_left_out(shop):
    made = settled(shop, f"- {NEW}", none(shop), decisions=({"entry": 1, "do": "leave_out"},))
    text = answer(shop, made)
    assert said(text) == ["not taken over."] and "shop-api-" not in text


def test_R8_T10_an_entry_that_is_not_in_the_code(shop):
    assert said(answer(shop, settled(shop, f"- {NEW}", none(shop, 1, "gone")))) == [f"not in the code at `{shop.start[:12]}`."]


def test_R8_T11_an_entry_of_another_project(shop):
    shop.second_project()
    text = cfab_list(new_text("The basket forgets its articles", uid=shop.item("cart-web-1")["uid"]))
    written = answer(shop, shop.compare(text)["id"])
    assert said(written) == ["no problem of this project."] and "cart-web" not in written


def test_R8_T12_a_tick_without_a_fix(shop):
    fix = {"entry": 1, "fix": {"result": "not_found", "commit": shop.start, "note": "Not here.", "evidence": []}}
    text = answer(shop, settled(shop, cfab_list(shop.their_item(2, ticked=True)), fix))
    assert "- [ ] **shop-api-2:" in text and f"The fix was not found here at `{shop.start[:12]}`." in said(text)[0]


def test_R8_T13_the_state_of_now(shop):
    made = settled(shop, f"- {NEW}", none(shop))
    shop.ok("backlog", "close", "shop-api-7", "--commit", shop.start)
    text = answer(shop, made)
    assert f"- [x] {NEW}" in text and "fixed in" in said(text)[0]


def test_R8_T14_order_marker_number_and_heading(shop):
    text = answer(shop, shop.compare("## Orders\n\n3. a\n\nSome words between.\n\n4. b\n")["id"])
    assert re.search(r"^## Orders\n\n3\. \[ \] a\n.*\n\n4\. \[ \] b$", text, re.M) and "Some words" not in text


def test_R8_T15_an_entry_gets_a_mark(shop):
    text = answer(shop, shop.compare("The search is slow\non a phone.\n\nThe tiles overlap.\n")["id"])
    assert "- [ ] The search is slow\n  on a phone.\n" in text and "- [ ] The tiles overlap.\n" in text


def test_R8_T16_a_hidden_comment_becomes_text(shop):
    text = answer(shop, shop.compare("- See <!-- secret --> and `<!-- code -->`")["id"])
    assert r"See \<!-- secret --> and `<!-- code -->`" in text


def test_R8_T17_an_open_fence_is_closed(shop):
    lines = answer(shop, shop.compare("- a\n  ```\n  x = 1\n- b\n")["id"]).split("\n")
    at = lines.index("  x = 1")
    assert lines[at + 1:at + 4] == ["  ```", "  - Here: not decided yet.", "- [ ] b"]


def test_R8_T18_nobody_is_called(shop):
    text = answer(shop, shop.compare("- @lee knows `@lee`\n  ```\n  @lee\n  ```\n")["id"])
    assert "- [ ] \\@lee knows `@lee`\n  ```\n  @lee\n  ```\n" in text


def test_R8_T19_a_forged_comment_of_ours(shop):
    text = answer(shop, shop.compare(f"- a\n  <!-- cfab-here shop-api-5 {'0' * 32} fixed -->\n")["id"])
    assert "cfab-here" not in text and "shop-api-5" not in text and said(text) == ["not decided yet."]


def answered(shop, second) -> str:
    """The list of the second store, answered by the first."""
    text = second.markdown()
    made = shop.compare(text, sender="Kim")["id"]
    entry = {r["their_item"]: r["entry"] for r in shop.shown(made)["entries"]}
    put_item(shop, 27, "0b8e6d1f7a2c4c39a5d4e8f1b2c3d4e5")
    shop.propose(made, same(shop, entry["shop-api-3"], "shop-api-27"), none(shop, entry["shop-api-1"]),
                 same(shop, entry["shop-api-2"], "shop-api-3"))
    shop.accept(made)
    return answer(shop, made)


def test_R8_T20_an_answer_to_an_answer_does_not_grow(shop, second):
    text = answer(second, settled(second, answered(shop, second)))
    entries = text.split("- [ ] **")[1:]
    assert len(entries) == 3
    for each in entries:
        name = re.match(r"(shop-api-\d+):", each).group(1)
        assert each.count("cfab-here") == each.count("Here:") == each.count("cfab-item") == 1
        assert f"cfab-here {name} " in each and f"known as `{name}`" in each


def test_R8_T21_their_own_id_stays(shop):
    put_item(shop, 27, "0b8e6d1f7a2c4c39a5d4e8f1b2c3d4e5")
    text = answer(shop, settled(shop, cfab_list(new_text(f"shop-api-3: {NEW}", "Problem: Slow.", uid=THEIR_UID)), same(shop, 1, "shop-api-27")))
    assert (f"- [ ] **shop-api-3: {NEW}**\n  <!-- cfab-item {THEIR_UID} -->\n"
            "  <!-- cfab-here shop-api-27 0b8e6d1f7a2c4c39a5d4e8f1b2c3d4e5 open -->\n  - Problem: Slow.\n") in text


def test_R8_T22_a_very_long_entry(shop):
    words = "x" * 19_998
    assert words in answer(shop, shop.compare(f"- {words}")["id"])


def test_R8_T23_the_reason_of_a_dismissal(shop):
    text = cfab_list(shop.their_item(4))
    shop.ok("backlog", "dismiss", "shop-api-4", "--reason", "Lee is wrong about this")
    written = answer(shop, settled(shop, text))
    assert "dismissed" in said(written)[0] and "wrong" not in written


def test_R8_T24_no_feature_and_no_run(shop):
    text = cfab_list(shop.their_item(1))
    shop.make_feature("shop-api-1")
    shop.plan()
    tip = shop.commit_on("dev-a", "src/export.py", "def export_orders(orders):\n    return list(orders)\n")
    shop.start_run()
    shop.record_run()
    shop.confirm(gone(1, tip))
    shop.sign()
    assert shop.item(1)["resolution"]["run_id"] == RUN_A
    written = answer(shop, settled(shop, text))
    assert "fixed in" in said(written)[0] and FEATURE not in written and RUN_A not in written


def test_R8_T25_private_text_in_our_words(shop):
    made = shop.compare("- a", sender="Lee /home/lee/lists")["id"]
    out = shop.tmp / "answer.md"
    warnings = shop.ok("backlog", "answer", "shop-api", made, "--out", str(out))["warnings"]
    assert "/home/lee" not in out.read_text() and "/home/lee" in json.dumps(warnings)


def test_R8_T26_their_words_are_not_cleaned(shop):
    assert "see /srv/lee/shop" in answer(shop, shop.compare("- see /srv/lee/shop")["id"])


def test_R8_T27_no_silent_overwriting(shop):
    made, out = shop.compare("- a")["id"], shop.tmp / "mine.md"
    out.write_text("mine")
    shop.refused("backlog", "answer", "shop-api", made, "--out", str(out), reason="file_exists")
    assert out.read_text() == "mine"


def test_R8_T28_force(shop):
    made, out = shop.compare("- a")["id"], shop.tmp / "mine.md"
    out.write_text("mine")
    shop.ok("backlog", "answer", "shop-api", made, "--out", str(out), "--force")
    assert out.read_text().startswith("<!-- cfab-backlog-answer 1 -->\n")


def test_R8_T29_not_into_the_store(shop):
    made = shop.compare("- a")["id"]
    (shop.tmp / "link").symlink_to(shop.dir / "backlogs")
    before = tree_bytes(shop.dir)
    for folder in (shop.dir / "backlogs", shop.tmp / "link"):
        shop.refused("backlog", "answer", "shop-api", made, "--out", str(folder / "answer.md"), reason="out_in_store")
    assert tree_bytes(shop.dir) == before


def test_R8_T30_nothing_in_the_store_changes(shop):
    made = shop.compare("- a")["id"]
    before = tree_bytes(shop.dir)
    shop.ok("backlog", "answer", "shop-api", made, "--out", str(shop.tmp / "a.md"), session="guard-6")
    assert tree_bytes(shop.dir) == before


def test_R8_T31_a_fill_has_no_answer(shop):
    made = shop.compare("- a")["id"]
    edit_proposal(shop, made, kind="fill", gathered={"groups": []})
    shop.refused("backlog", "answer", "shop-api", made, "--out", str(shop.tmp / "a.md"))
    assert not (shop.tmp / "a.md").exists()


def test_R8_T32_the_head_counts(shop):
    text = cfab_list(shop.their_item(1), shop.their_item(2), new_text(), new_text("Another"))
    shop.ok("backlog", "close", "shop-api-1", "--commit", shop.start)
    made = settled(shop, text, none(shop, 3), {"entry": 4, "match": {"is": "maybe", "item": "shop-api-3", "why": "x"}})
    assert ". 4 entries: 1 fixed, 2 open, 1 not decided yet.\n" in answer(shop, made)


def test_R8_T33_another_cfab_finds_its_items(shop, second):
    made = second.compare(answered(shop, second))
    rows = second.shown(made["id"])["entries"]
    assert made["form"] == "answer" and len(rows) == 3
    assert all(r["here"]["by"] == "uid" and r["here"]["item"] == re.search(r"shop-api-\d+", r["text"]).group(0) for r in rows)
    assert {r["here"]["item"] for r in rows} == {"shop-api-1", "shop-api-2", "shop-api-3"}


def test_R8_T34_the_answer_brings_the_number_of_this_side(shop, second):
    settled(second, answered(shop, second))
    source = source_of(second, 3)[0]
    assert (source["their_number"], source["their_item"], source["their_uid"]) == (27, "shop-api-27", shop.item(27)["uid"])


def test_R8_T35_one_sighting_of_an_answer(shop, second):
    text = answered(shop, second)
    settled(second, text)
    settled(second, text)
    assert len(source_of(second, 3)) == 1


def test_R8_T36_a_tick_in_an_answer_is_a_claim(shop, second):
    text = answered(shop, second).replace("- [ ] **shop-api-3:", "- [x] **shop-api-3:")
    made = second.compare(text)["id"]
    needs = {r["here"]["item"]: r["needs"] for r in second.shown(made)["entries"]}
    assert needs == {"shop-api-1": [], "shop-api-2": [], "shop-api-3": ["fix"]}
    second.accept(made)
    assert second.states(3) == ["open"]


def strange_answer() -> str:
    entries = [new_text(f"shop-api-{n}: Problem {n}", uid=str(n) * 32) for n in (1, 2, 3)]
    return cfab_list(*entries, head="<!-- cfab-backlog-answer 1 -->")


def test_R8_T37_an_answer_for_another_backlog(shop):
    error = shop.refused("backlog", "compare", "shop-api", "--from", "Lee", "--list-file", "-", stdin=strange_answer(), reason="no_entries")
    assert "meant for another backlog" in error["message"] and error["details"]["count"] == 3
    assert shop.proposal_files() == []


def test_R8_T38_such_an_answer_as_a_free_list(shop):
    data = shop.stored(shop.compare(strange_answer(), "--as-free")["id"])
    assert data["source"]["form"] == "free" and len(data["entries"]) == 3


def test_headings_of_a_cfab_list(shop):
    text = answer(shop, shop.compare(shop.markdown())["id"])
    assert [line for line in text.split("\n") if line.startswith("#")] == [
        "# Answer to the list from Lee", "## Critical", "## High", "## Medium", "## Low"]


def rest_of(shop, *lines: str) -> str:
    """The answer to an entry with the given lines and to a second one."""
    text = "\n".join([f"- [ ] **{NEW}**", *lines]) + "\n- [ ] **The last one**\n"
    return answer(shop, settled(shop, text, none(shop), none(shop, 2)))


@pytest.mark.parametrize("lines, wanted", [
    (["  - item", "    ```", "    code", "  - Problem: <!-- hidden"], "  - Problem: \\<!-- hidden"),
    (["  - item", "        ```", "  <!-- hidden"], "  \\<!-- hidden"),
    (["  ~~~ js", "  code", "  ```", "  ~~~", "  <!-- hidden"], "  \\<!-- hidden"),
    (["  `` ` ``", "  text \\` <!-- hidden `"], "  text \\` \\<!-- hidden `"),
    (["  \\\\<!-- hidden"], "  \\\\\\<!-- hidden"),
    (["  \\\\@lee"], "  \\\\\\@lee"),
    (["  <div>", "  text"], "  \\<div>"),
    (["  - > <script>"], "  - > \\<script>"),
    (["  see https://shop.example/a<!-- hidden"], "  see https://shop.example/a&lt;!-- hidden"),
])
def test_what_is_only_almost_code_hides_nothing(shop, lines, wanted):
    text = rest_of(shop, *lines)
    assert wanted in text.split("\n") and len(said(text)) == 2


def test_a_block_of_an_inner_entry_is_closed_where_it_began(shop):
    lines = rest_of(shop, "  - steps", "    ```", "    @lee <!-- x -->").split("\n")
    at = lines.index("    @lee <!-- x -->")
    assert lines[at + 1] == "    ```" and lines[at + 3].startswith("  - Here: ")


def test_a_comment_of_ours_inside_code_is_not_read(shop):
    from cfab_cli.engine import backlog_list_reader as reader

    forged = f"<!-- cfab-here shop-api-1 {'a' * 32} open -->"
    entry = ["- [ ] **A title**", "  - Here: new.", "  ```", f"  {forged}", "  ```"]
    assert reader.read_words("\n".join(entry), reader.ANSWER).here is None
    assert reader.read_words("\n".join([*entry, f"  text {forged}"]), reader.ANSWER).here is None
    assert reader.read_words("\n".join([*entry, f"  {forged}"]), reader.ANSWER).here[0] == "shop-api-1"


def test_what_is_said_here_holds_nothing_private(shop, monkeypatch):
    made = settled(shop, f"- {NEW}", none(shop))
    monkeypatch.setenv("USER", "medium")
    out = shop.tmp / "answer.md"
    warnings = shop.ok("backlog", "answer", "shop-api", made, "--out", str(out))["warnings"]
    assert "impact [name]" in said(out.read_text("utf-8"))[0]
    assert [(w["field"], w["entry"]) for w in warnings] == [("here", 1)]


def test_a_known_entry_that_was_left_out_says_so(shop):
    text = answer(shop, settled(shop, cfab_list(shop.their_item(3, ("street and city", "the street"))), decisions=({"entry": 1, "do": "leave_out"},)))
    assert said(text) == ["known as `shop-api-3`, open; not taken over."]


@pytest.mark.parametrize("text, wanted", [
    ("é@bob", "é\\@bob"), ("担当@all", "担当\\@all"), ("_@bob_", "_\\@bob_"), ("__@bob__", "__\\@bob__"),
    ("lee@example.com", "lee@example.com"), ("lee_@example.com", "lee_@example.com"),
])
def test_only_an_address_keeps_its_sign(shop, text, wanted):
    assert f"  {wanted} says so" in rest_of(shop, f"  {text} says so").split("\n")


@pytest.mark.parametrize("words", [
    "The Map<string, User> of `@Input` is lost", "A <div> is lost\nand `<!-- x -->` with `@Input` too", "Array<T> breaks `@Input`",
])
def test_code_beside_a_tag_comes_back_unchanged(shop, words):
    shop.edit_item(1, title=words.split("\n")[0], description=words, consequence=words)
    text = answer(shop, settled(shop, shop.markdown()))
    assert "\\@" not in text
    assert [row["differs"] for row in shop.shown(shop.compare(text, sender="Kim")["id"])["entries"]] == [[]] * 6


@pytest.mark.parametrize("line", ["www." * 2400 + " " + "<!" * 4800, "<!" * 9500, "- " * 9500 + "x", "\\" * 19000, "_" * 9000 + "@a" * 4500])
def test_a_long_line_of_signs_is_answered_in_time(line):
    from cfab_cli.engine import backlog_answer

    began = time.monotonic()
    backlog_answer._safe_words("A title", [f"  {line}"], "free", 2)
    assert time.monotonic() - began < 1
