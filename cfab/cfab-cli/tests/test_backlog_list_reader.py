"""Reading the list of another person: its limits, its form and its entries."""

from __future__ import annotations

import re

import pytest

from cfab_cli.engine import backlog_list_reader as reader
from tests.shop_support import Shop

HEAD = "<!-- cfab-backlog 1 -->"


@pytest.fixture
def shop(cfab_dir, tmp_path):
    return Shop(cfab_dir, tmp_path)


@pytest.fixture
def six(shop):
    """The list that CFAB writes of the six items."""
    shop.add_six()
    return shop.markdown()


def refuse(shop, data, reason, *extra):
    error = shop.refused("backlog", "compare", "shop-api", "--from", "Lee", "--list-file", "-", *extra,
                         reason=reason, stdin=data)
    assert shop.proposal_files() == []
    return error


def spans(text: str, **how) -> list[tuple[int, int]]:
    return [(e.first, e.last) for e in reader.read_list(text.encode(), **how).entries]


def uids(text: str) -> list[str | None]:
    listed = reader.read_list(text.encode())
    lines = listed.text.split("\n")
    return [reader.read_words(reader.entry_text(lines, e.first, e.last), listed.form).uid for e in listed.entries]


def big_list(size: int) -> bytes:
    lines = ["- " + "x" * 2600 for _ in range(400)]
    lines[-1] += "y" * (size - len("\n".join(lines)))
    return "\n".join(lines).encode()


def test_R5_T1_exactly_one_mebibyte(shop):
    data = big_list(1_048_576)
    assert len(data) == 1_048_576
    assert len(shop.stored(shop.compare(data)["id"])["entries"]) == 400


def test_R5_T2_above_one_mebibyte(shop):
    refuse(shop, big_list(1_048_577), "too_large")


def test_R5_T3_500_entries(shop):
    assert len(shop.stored(shop.compare("- a\n" * 500)["id"])["entries"]) == 500


def test_R5_T4_501_entries(shop):
    refuse(shop, "- a\n" * 501, "too_many_entries")


def test_R5_T5_entry_of_20000_characters(shop):
    text = "- " + "x" * 19_998
    assert shop.shown(shop.compare(text)["id"])["entries"][0]["text"] == text


def test_R5_T6_entry_of_20001_characters(shop):
    refuse(shop, "- " + "x" * 19_999, "too_large")


def test_R5_T7_leading_byte_order_mark(six):
    listed = reader.read_list(b"\xef\xbb\xbf" + six.encode())
    assert listed.form == "cfab" and listed.text.startswith(HEAD)


def test_R5_T8_other_encoding(shop):
    refuse(shop, b"- Stra\xdfe fehlt", "not_utf8")
    stored = [p.read_bytes() for p in shop.dir.rglob("*") if p.is_file()]
    assert not any("\ufffd".encode() in data for data in stored)


def test_R5_T9_line_ends(six):
    plain, windows = reader.read_list(six.encode()), reader.read_list(six.replace("\n", "\r\n").encode())
    assert plain.text == windows.text and plain.entries == windows.entries


def test_R5_T10_control_characters(shop):
    refuse(shop, "- a\x00b", "not_text")
    refuse(shop, "- a\x07b", "not_text")


def test_R5_T11_tab_is_allowed():
    listed = reader.read_list(b"- a\tb")
    assert listed.text == "- a\tb" and len(listed.entries) == 1


def test_R5_T12_hidden_characters():
    listed = reader.read_list("- a\u200bb\u202ec".encode())
    assert listed.text == "- abc" and listed.removed == 2


def test_R5_T13_sender_of_1_and_80_characters(shop):
    for sender in ("L", "L" * 80):
        assert shop.stored(shop.compare("- a", sender=sender)["id"])["sender"] == sender


def test_R5_T14_bad_sender(shop):
    for sender in ("", "L" * 81, "Lee\nKim"):
        shop.refused("backlog", "compare", "shop-api", "--from", sender, "--list-file", "-", stdin="- a",
                     code="VALIDATION_ERROR")
    assert shop.proposal_files() == []


def test_R5_T15_name_without_folder(shop):
    assert shop.stored(shop.compare("- a", "--name", "/srv/lists/shop-findings.md")["id"])["source"]["name"] == "shop-findings.md"


def test_R5_T16_empty_list(shop):
    refuse(shop, "", "no_entries")
    refuse(shop, "\n\r\n\n", "no_entries")


def test_R5_T17_cfab_list_without_entries(shop, six):
    head, example = six.split("## Critical")[0], six[six.index("## New problems"):]
    refuse(shop, head + example, "no_entries")


def test_R5_T18_three_forms():
    forms = [reader.read_list(f"\n\n{first}\n\n- [ ] a\n".encode()).form
             for first in (HEAD, "<!-- cfab-backlog-answer 1 -->", "Hello,")]
    assert forms == ["cfab", "answer", "free"]


def test_R5_T19_newer_list(shop):
    error = refuse(shop, "<!-- cfab-backlog 2 -->\n\n- [ ] a\n", "newer_list")
    assert "update cfab" in error["message"].lower()


def test_R5_T20_lost_first_line(six):
    listed = reader.read_list(six.split("\n", 1)[1].encode())
    assert listed.form == "cfab" and len(listed.entries) == 6


def test_R5_T21_one_entry_for_each_item(six):
    listed, lines = reader.read_list(six.encode()), six.split("\n")
    assert len(listed.entries) == 6
    first = listed.entries[0]
    assert lines[first.first - 1].startswith("- [ ] **shop-api-5:")
    assert lines[first.last - 1] == "  - Note:" and lines[first.last] == ""


def test_R5_T22_lines_begin_at_one():
    assert spans("- one\n  more\n- two") == [(1, 2), (3, 3)]


def test_R5_T23_what_an_editor_does(six):
    ticked = six.replace("- [ ] **shop-api-2:", "- [x] **shop-api-2:")
    edited = re.sub(r"^( *)- ", lambda m: m.group(1) * 2 + "* ", ticked, flags=re.M).replace("[x]", "[X]")
    edited = re.sub(r"^  <!--", "    <!--", edited, flags=re.M)
    assert edited != ticked
    assert reader.read_list(edited.encode()).entries == reader.read_list(ticked.encode()).entries
    assert uids(edited) == uids(ticked)
    assert [e.ticked for e in reader.read_list(edited.encode()).entries].count(True) == 1


def test_R5_T24_reordered_translated_removed(shop, six):
    parts = {n: re.search(rf"- \[ \] \*\*shop-api-{n}:.*?- Note:\n", six, re.S).group(0) for n in (1, 3)}
    german = (parts[3] + "\n" + parts[1]).replace("Type:", "Art:").replace("Problem:", "Fehler:").replace("Place:", "Ort:")
    assert uids(f"{HEAD}\n# Liste\n\n{german}") == [shop.item(3)["uid"], shop.item(1)["uid"]]


def test_R5_T25_example_is_no_entry(six):
    listed = reader.read_list((six + "\n- [ ] **The basket is slow**\n  - Problem: It waits.\n").encode())
    assert len(listed.entries) == 7
    last = listed.entries[-1]
    assert "The basket is slow" in listed.text.split("\n")[last.first - 1]


def test_R5_T26_open_fence():
    text = f"{HEAD}\n\n- [ ] **One**\n  - Problem: see\n    ```\n    code\n\n- [ ] **Two**\n  - Problem: more\n"
    assert spans(text) == [(3, 6), (8, 9)]


def test_R5_T27_nested_lines():
    assert spans("- a\n  - b\n- c") == [(1, 2), (3, 3)]


def test_R5_T28_every_list_mark():
    assert len(spans("- a\n* b\n+ c\n1. d\n2) e\n- [ ] f")) == 6


def test_R5_T29_quoted_list():
    assert spans("> - one\n> - two") == [(1, 1), (2, 2)]


def test_R5_T30_paragraphs():
    assert spans("a\nb\n\nc\nd\n\ne\nf") == [(1, 2), (4, 5), (7, 8)]


def test_R5_T31_lines_of_one_paragraph():
    assert spans("a\nb\nc\nd") == [(1, 1), (2, 2), (3, 3), (4, 4)]


def test_R5_T32_lines_outside_of_entries():
    text = "Hello Kim,\n\n" + "".join(f"- problem {n}\n" for n in range(9)) + "\nBest\nLee\n"
    listed = reader.read_list(text.encode())
    assert len(listed.entries) == 9 and listed.other_lines == [(1, 1), (13, 14)]


def test_R5_T33_only_a_greeting(shop):
    rows = shop.shown(shop.compare("Hello,")["id"])["entries"]
    assert [row["needs"] for row in rows] == [["match"]]


def test_R5_T34_as_free(shop, six):
    two = six.split("- [ ] **shop-api-2:")[0]
    data = shop.stored(shop.compare(two, "--as-free")["id"])
    assert data["source"]["form"] == "free" and len(data["entries"]) == 2
    assert not any((e["here"] or {}).get("by") in ("uid", "their_uid") for e in data["entries"])


def test_R5_T35_number_from_the_title():
    entry = reader.read_list(f"{HEAD}\n- [ ] **shop-api-12: The basket is slow**\n".encode()).entries[0]
    assert entry.number == 12


def test_R5_T36_number_from_the_list_or_position():
    numbers = [[e.number for e in reader.read_list(text).entries] for text in (b"4. a\n5. b", b"- a\n- b")]
    assert numbers == [[4, 5], [1, 2]]


LOOKALIKES = ("CVE-2024-3094: xz has a backdoor", "UTF-8: names with accents are cut", "SHA-256: the sum is wrong")


@pytest.mark.parametrize("form", ["cfab", "without a head", "free"])
def test_a_title_that_only_looks_like_an_item_name_stays_whole(shop, six, form):
    text = six if form != "without a head" else "\n".join(line for line in six.split("\n") if not line.startswith("Project `"))
    text += "".join(f"\n- [ ] **{title}**\n  - Type: bug. Impact: low.\n  - Problem: It is so.\n" for title in LOOKALIKES)
    rows = shop.shown(shop.compare(text, *(["--as-free"] if form == "free" else []))["id"])["entries"]
    assert [row["title"] for row in rows[-3:]] == list(LOOKALIKES)
    assert [(row["their_item"], row["their_number"]) for row in rows[-3:]] == [(None, 7), (None, 8), (None, 9)]
    if form != "free":
        assert {row["their_item"] for row in rows[:6]} == {f"shop-api-{n}" for n in range(1, 7)}


def test_the_projects_of_a_list_are_found_in_time():
    assert reader.named_projects(" \n" * 400_000 + "- [ ] " * 40_000) == frozenset()
