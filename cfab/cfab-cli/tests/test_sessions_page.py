"""The followed screen: what stands on it, which lines are finished, and what a change of size moves."""

from __future__ import annotations

import random
import re
import time

import pytest

from cfab_cli.sessionlib import page as page_module
from cfab_cli.sessionlib import screen
from cfab_cli.sessionlib.page import Page
from tests.terminal_model import Screen

MIB = 1024 * 1024
SETTING = re.compile(rb"\x1b\[[0-9;:]*m")
SEED = 20261228


class Followed:
    """A page behind a scanner, fed with text, in the words of the tests: rows and columns count from 1."""

    def __init__(self, cols, rows, *text, limit=MIB):
        self.scanner = screen.Scanner(cols, rows, limit=limit)
        self.feed(*text)

    @property
    def page(self) -> Page:
        return self.scanner.page

    def feed(self, *text):
        for each in text:
            self.scanner.feed(each if isinstance(each, bytes) else each.encode())
        return self

    def resize(self, cols, rows):
        self.scanner.resize(cols, rows)
        return self

    @property
    def rows(self):
        return [row.text() for row in self.page.grid]

    @property
    def cursor(self):
        return self.page.y + 1, self.page.x + 1

    @property
    def done(self):
        return [line.decode() for line in self.page.lines()]

    def state(self):
        return self.rows, self.cursor, self.page._at_edge, self.page.lines(), self.page.finished


class Drawn(Screen):
    """A fresh terminal that also remembers how each of its characters was drawn."""

    def __init__(self, cols, rows, text):
        super().__init__(cols, rows)
        self.link = ""
        self.cells = []
        self.feed(text.decode())

    def put(self, char):
        super().put(char)
        self.cells.append((char, self.style, self.link))

    def command(self, body):
        super().command(body)
        if body.startswith("8;"):
            self.link = body.split(";", 2)[2]


def lines(*texts):
    return "\r\n".join(texts)


def test_F1_T1_R1_T1_text_and_line_ends():
    page = Followed(10, 4, "ab\r\ncd")
    assert page.rows == ["ab", "cd", "", ""] and page.cursor == (2, 3) and page.done == []


def test_F1_T2_R1_T2_a_wide_character():
    page = Followed(10, 4, "a漢b")
    assert page.rows[0] == "a漢b" and page.cursor == (1, 5)


def test_F1_T3_R1_T3_a_mark_stays_with_its_character():
    page = Followed(10, 4, "abcdefghi", "e\u0301")
    assert page.page.grid[0].chars == [*"abcdefghi", "e\u0301"]
    assert page.rows[1] == ""


def test_a_mark_after_a_wide_character_and_one_without_any():
    page = Followed(10, 2, "\u0301漢\u0301" + "\u0301" * 100)
    assert page.page.grid[0].chars[0].startswith("漢\u0301") and len(page.page.grid[0].chars[0]) < 20


def test_F1_T4_R1_T4_tab():
    page = Followed(10, 4, "\t")
    assert page.cursor == (1, 9)
    assert page.feed("\t").cursor == (1, 10)


def test_F1_T5_R1_T5_the_edge():
    page = Followed(10, 4, "0123456789")
    assert page.rows[1] == "" and page.cursor[0] == 1
    page.feed("x")
    assert page.rows[1] == "x" and page.cursor == (2, 2)


def test_F1_T6_R1_T6_back_over_text():
    page = Followed(10, 4, "abc\bX\r\nabc\rX\r\n\bz")
    assert page.rows == ["abX", "Xbc", "z", ""]


def test_F1_T7_R1_T7_vt_and_ff():
    assert Followed(10, 4, "a\x0bb\x0cc").rows == ["a", " b", "  c", ""]


@pytest.mark.parametrize("sequence, place", [
    ("A", (2, 4)), ("0A", (2, 4)), ("9A", (1, 4)), ("B", (4, 4)), ("99B", (6, 4)), ("C", (3, 5)), ("99C", (3, 10)),
    ("D", (3, 3)), ("99D", (3, 1)), ("2E", (5, 1)), ("2F", (1, 1)), ("7G", (3, 7)), ("7`", (3, 7)), ("2a", (3, 6)),
    ("2d", (2, 4)), ("2e", (5, 4)), ("2;5H", (2, 5)), ("2;5f", (2, 5)), ("H", (1, 1)), ("99;99H", (6, 10))])
def test_F1_T8_R1_T8_the_moves(sequence, place):
    assert Followed(10, 6, "\x1b[3;4H\x1b[" + sequence).cursor == place


@pytest.mark.parametrize("sequence, rows", [
    ("J", ["abcdef", "gh", ""]), ("1J", ["", "   jkl", "mnopqr"]), ("2J", ["", "", ""]),
    ("K", ["abcdef", "gh", "mnopqr"]), ("1K", ["abcdef", "   jkl", "mnopqr"]), ("2K", ["abcdef", "", "mnopqr"]),
    ("7J", ["abcdef", "ghijkl", "mnopqr"]), ("7K", ["abcdef", "ghijkl", "mnopqr"])])
def test_F1_T9_R1_T9_erasing(sequence, rows):
    page = Followed(10, 3, lines("abcdef", "ghijkl", "mnopqr"), "\x1b[2;3H\x1b[" + sequence)
    assert page.rows == rows and page.cursor == (2, 3)


@pytest.mark.parametrize("sequence, row", [("K", "gh"), ("1K", "   jkl"), ("2K", "")])
def test_F1_T10_R1_T10_erasing_in_the_row(sequence, row):
    page = Followed(10, 3, lines("abcdef", "ghijkl", "mnopqr"), "\x1b[2;3H\x1b[" + sequence)
    assert page.rows == ["abcdef", row, "mnopqr"]


@pytest.mark.parametrize("sequence, row", [("2P", "abef"), ("2X", "ab  ef"), ("2@", "ab  cdef"), ("4@", "ab    cd")])
def test_F1_T11_R1_T11_characters(sequence, row):
    assert Followed(8, 2, "abcdef\x1b[1;3H\x1b[" + sequence).rows[0] == row


@pytest.mark.parametrize("sequence, rows", [("L", ["a", "b", "", "c", "e"]), ("M", ["a", "b", "d", "", "e"])])
def test_F1_T12_R1_T12_rows_in_the_region(sequence, rows):
    page = Followed(10, 5, lines(*"abcde"), "\x1b[2;4r\x1b[3;4H\x1b[" + sequence)
    assert page.rows == rows and page.cursor == (3, 1)
    outside = Followed(10, 5, lines(*"abcde"), "\x1b[2;4r\x1b[5;1H\x1b[" + sequence)
    assert outside.rows == [*"abcde"]


@pytest.mark.parametrize("save", ["\x1b7", "\x1b[s"])
@pytest.mark.parametrize("restore", ["\x1b8", "\x1b[u"])
def test_F1_T13_R1_T13_saved_and_restored(save, restore):
    assert Followed(10, 6, "\x1b[3;4H" + save + "\x1b[H" + restore).cursor == (3, 4)


def test_F1_T14_R1_T14_the_keyboard_protocol_moves_nothing():
    assert Followed(10, 6, "\x1b[s\x1b[3;4H\x1b[>1u\x1b[=1u\x1b[<u").cursor == (3, 4)


@pytest.mark.parametrize("letter, place", [("D", (3, 2)), ("E", (3, 1)), ("M", (1, 2))])
def test_F1_T15_R1_T15_one_row(letter, place):
    page = Followed(10, 3, lines(*"abc"), "\x1b[2;2H\x1b" + letter)
    assert page.cursor == place and page.rows == [*"abc"]
    assert Followed(10, 3, lines(*"abc"), "\x1b[1;2H\x1bM").rows == ["", "a", "b"]


@pytest.mark.parametrize("sequence", ["\x1b[T", "\x1b[H\x1bM", "\x1b[H\x1b[L"])
def test_F1_T16_R1_T16_out_at_the_bottom(sequence):
    page = Followed(10, 3, lines(*"abc"), sequence)
    assert page.rows == ["", "a", "b"] and page.done == [] and page.page.finished == 0


def test_F1_T17_R1_T17_anew():
    page = Followed(10, 4, "\x1b[31m", lines(*"abcd"), "\x1b[2;3r\x1b[31m\x1bcx")
    assert page.rows == ["x", "", "", ""] and not page.page.grid[0].styled
    assert page.feed("\x1b[4;1H\n").done == ["x"]


def test_F1_T18_R1_T18_no_wrapping():
    assert Followed(10, 4, "\x1b[?7l0123456789KL").rows[:2] == ["012345678L", ""]
    assert Followed(10, 4, "\x1b[?7l0123456789KL漢").rows[:2] == ["012345678L", ""]


def test_F1_T19_R1_T19_a_line_feed_on_the_last_row():
    page = Followed(10, 3, lines(*"abc"), "\n")
    assert page.rows == ["b", "c", ""] and page.done == ["a"] and page.page.finished == 1


def test_F1_T20_R1_T20_a_blank_row():
    page = Followed(10, 1, "a\r\n\r\nb\r\n")
    assert page.done == ["a", "", "b"] and page.page.finished == 3


def test_F1_T21_R1_T21_a_region_from_the_first_row():
    page = Followed(10, 4, lines(*"abcd"), "\x1b[1;3r\x1b[3;1H\n")
    assert page.rows == ["b", "c", "", "d"] and page.done == ["a"]


@pytest.mark.parametrize("act", ["\x1b[4;1H\n", "\x1b[1S"])
def test_F1_T22_R1_T22_a_region_lower_down(act):
    page = Followed(10, 4, lines(*"abcd"), "\x1b[2;4r" + act)
    assert page.rows == ["a", "c", "d", ""] and page.done == []


def test_F1_T23_R1_T23_scrolled_up():
    page = Followed(10, 3, lines(*"abc"), "\x1b[2S")
    assert page.rows == ["c", "", ""] and page.done == ["a", "b"]


def test_F1_T24_R1_T24_below_the_region():
    page = Followed(10, 4, lines(*"abcd"), "\x1b[1;2r\x1b[4;1H\n")
    assert page.rows == [*"abcd"] and page.cursor[0] == 4 and page.done == []


def test_F1_T25_R1_T25_erasing_finishes_nothing():
    page = Followed(10, 3, lines(*"abc"), "\x1b[H\x1b[2Jx")
    assert page.rows == ["x", "", ""] and page.done == []


def test_F1_T26_R1_T26_no_break_in_a_long_line():
    assert Followed(5, 2, "abcdefgh\r\nx\r\ny\r\n").done == ["abcdefgh", "x"]


def test_F1_T27_R1_T27_a_row_that_is_just_full():
    assert Followed(5, 2, "abcde\r\nfgh\r\nx\r\n").done == ["abcde", "fgh"]


def test_F1_T28_R1_T28_erased_to_its_end():
    page = Followed(5, 3, "abcdefg", "\x1b[1;3H\x1b[K\x1b[3;1H\n\n")
    assert page.done == ["ab", "fg"]


def test_a_long_line_ends_where_its_rest_is_erased():
    page = Followed(5, 2, "abcdefg\r\nx", "\x1b[1;1H\x1b[2Know", "\x1b[2;1H\n")
    assert page.done == ["abcde", "now"]
    above = Followed(5, 3, "abcdefg", "\x1b[2;1H\x1b[2Know", "\x1b[3;1H\n\n")
    assert above.done == ["abcde", "now"]


def test_F1_T29_R1_T29_a_colour_and_plain_text():
    line = Followed(20, 1, "\x1b[31mred\x1b[0m plain\r\n").page.lines()[0]
    assert SETTING.sub(b"", line) == b"red plain"
    drawn = Drawn(20, 2, line + b"!")
    assert [char for char, style, _link in drawn.cells if style == "\x1b[31m"] == [*"red"]
    assert all(style == "" for _char, style, _link in drawn.cells[3:])


def test_F1_T30_R1_T30_a_colour_over_several_lines():
    found = Followed(20, 1, "\x1b[32mone\r\ntwo\r\nthree\r\n\x1b[m").page.lines()
    assert len(found) == 3
    for line in found:
        drawn = Drawn(20, 2, line)
        assert {style for _char, style, _link in drawn.cells} == {"\x1b[32m"} and drawn.style == ""


SETTINGS = ["1", "3", "4", "4:3", "7", "9", "38;5;208", "48;2;10;20;30", "38:2::10:20:30"]


def test_F1_T31_R1_T31_every_kind_of_setting():
    found = Followed(20, 1, "".join(f"\x1b[{each}mx\x1b[m\r\n" for each in SETTINGS)).page.lines()
    assert [Drawn(20, 2, line).cells for line in found] == [[("x", f"\x1b[{each}m", "")] for each in SETTINGS]


@pytest.mark.parametrize("on, off, left", [("1;2;31", "22", "31"), ("3;4", "23", "4"), ("4;31", "4:0", "31"), ("5", "25", ""),
                                           ("7;44", "27", "44"), ("38;5;1;48;5;2", "39", "48;5;2"), ("8;9", "28;29", ""),
                                           ("53;58;5;1", "55;59", ""), ("31;42", "49", "31"), ("1;31", "0;4", "4"),
                                           ("31", "9" * 20, "31"), ("31", "38", "38"), ("31", "77", "31")])
def test_a_setting_is_switched_off(on, off, left):
    line = Followed(20, 1, f"\x1b[{on}m\x1b[{off}mx\x1b[m\r\n").page.lines()[0]
    assert line == (f"\x1b[{left}mx\x1b[m" if left else "x").encode()


@pytest.mark.parametrize("params", ["1;?2", "1>", "0?", "3=", "1;<", "38;5;?", "38:?", "1:?", "1;" + "9" * 20 + "?"])
def test_a_malformed_setting_is_passed_over(params):
    page = Followed(10, 1, f"\x1b[31m\x1b[{params}mx\r\n")
    assert page.page.lines() == [b"\x1b[31mx\x1b[m"]
    assert page.resize(10, 2).rows == ["x", ""]
    page.feed("\x1b[32my")
    assert page.rows == ["x", "y"]


def test_F1_T32_R1_T32_the_ground_colour_of_erased_cells():
    drawn = Drawn(10, 2, Followed(10, 1, "\x1b[44mab\x1b[K\x1b[m\r\n").page.lines()[0])
    assert len(drawn.cells) == 10 and {style for _char, style, _link in drawn.cells} == {"\x1b[44m"}


def test_F1_T33_R1_T33_a_link():
    text = "\x1b]8;;http://x.test\x1b\\li\r\nnk\x1b]8;;\x1b\\ after\r\n"
    drawn = [Drawn(20, 2, line) for line in Followed(20, 1, text).page.lines()]
    assert ["".join(char for char, _style, link in each.cells if link == "http://x.test") for each in drawn] == ["li", "nk"]
    assert [each.link for each in drawn] == ["", ""]
    assert "".join(char for char, _style, link in drawn[1].cells if not link) == " after"


def test_F1_T34_R1_T34_no_effect_is_kept():
    page = Followed(20, 1, "a\x07\x1b]0;title\x07\x1b]52;c;aGk=\x07\x1b]9;note\x07\x1b[6n\x1b[C\x1b[Db\r\n")
    assert page.scanner.history() == [b"ab"]


def test_a_link_with_a_control_character_is_none():
    assert Followed(20, 1, "\x1b]8;;http://x\ny\x07a\r\n").done == ["a"]


@pytest.mark.parametrize("column, row", [(2, " xb"), (1, "x b")])
def test_F1_T35_R1_T35_half_a_wide_character(column, row):
    assert Followed(10, 2, f"漢b\x1b[1;{column}Hx").rows[0] == row


def test_F1_T36_R1_T36_a_wide_character_that_does_not_fit():
    page = Followed(5, 3, "abcd漢")
    assert page.rows == ["abcd", "漢", ""]
    assert page.feed("\r\n\n\n").done == ["abcd漢"]


def test_F1_T37_R1_T37_what_is_not_followed():
    page = Followed(10, 3, lines(*"abc"), "\x1b[2;2H")
    for each in ("4h", "?25l", "2 q", "5;2r", "9" * 20 + "A"):
        page.feed("\x1b[" + each)
        assert page.rows == [*"abc"] and page.done == [], each
    assert page.feed("\x1b[3;1H\n").done == ["a"]


@pytest.mark.parametrize("text, row, column", [
    ("-\x1b[9b|", "-" * 10 + "|", 12),
    ("a \x1b[3bb", "a    b", 7),
    ("x\x1b[b", "xx", 3),
    ("-\x1b[31m\x1b[2b", "---", 4),
    ("e\u0301\x1b[b", "e\u0301e", 3),
    ("漢\x1b[2b", "漢漢漢", 7),
    ("\x1b[5b", "", 1),
    ("x\x1bc\x1b[5b", "", 1),
])
def test_F8_a_repeated_character(text, row, column):
    page = Followed(20, 2, text)
    assert page.rows == [row, ""] and page.cursor == (1, column)


def test_F8_a_repeat_runs_over_the_edge_and_is_never_longer_than_a_row():
    assert Followed(5, 3, "abc-\x1b[3b").rows == ["abc--", "--", ""]
    assert Followed(5, 3, "-\x1b[999999999b").rows == ["-----", "-", ""]


def test_F8_the_character_before_a_repeat_can_be_in_many_plain_lines(monkeypatch):
    given = 40, 10, "a\r\n" * 200 + "\r\n" * 3 + "\x1b[4b"
    page = Followed(*given)
    assert page.rows[-1] == "aaaa" and page.state() == without_the_fast_way(monkeypatch, *given).state()


@pytest.mark.parametrize("text, column", [
    ("a\x1b[I", 9), ("a\x1b[2I", 17), ("\x1b[99I", 20), ("\x1b[10G\x1b[Z", 9), ("\x1b[9G\x1b[Z", 1), ("\x1b[18G\x1b[2Z", 9),
    ("abc\x1b[99Z", 1), ("x" * 20 + "\x1b[Z", 17),
])
def test_F8_tabs_forward_and_back(text, column):
    assert Followed(20, 2, text).cursor == (1, column)


def test_F8_a_tab_forward_at_the_edge_changes_nothing():
    assert Followed(5, 2, "abcde\x1b[If").rows == ["abcde", "f"]


def test_F8_line_drawing():
    page = Followed(20, 4, "\x1b(0lqqk\x1b(B lq\r\n\x1b(0x\x1b[2Cx\x1b(B\r\n\x1b(0mq\x1b[bj\x1b(B")
    assert page.rows == ["┌──┐ lq", "│  │", "└──┘", ""]
    assert page.feed("\x1b7\x1b(0q\x1b8q").rows[2] == "└──┘q"


def test_F8_line_drawing_in_many_plain_lines_and_across_the_second_screen(monkeypatch):
    given = 40, 10, "\x1b(0" + "q\r\n" * 200
    assert Followed(*given).done[-1] == "─" and Followed(*given).state() == without_the_fast_way(monkeypatch, *given).state()
    assert Followed(10, 1, "\x1b(0\x1b[?1049h\x1b(B\x1b[?1049lq").rows == ["q"]


def test_F1_T38_R1_T38_bytes_that_are_no_text():
    page = Followed(20, 1, b"ok\xff\xfe\r\nnext\r\n")
    assert page.scanner.history()[1] == b"next"


def test_a_character_that_a_sequence_breaks_off():
    page = Followed(20, 1, b"a\xe4\xb8", b"\x1b[31mb\x1b[m\r\n")
    assert page.done[0].startswith("a\ufffd") and "b" in page.done[0]


def test_F1_T39_R1_T39_a_lower_screen():
    page = Followed(10, 6, lines(*"abc")).resize(10, 2)
    assert page.done == ["a"] and page.rows == ["b", "c"] and page.cursor == (2, 2)


def test_F1_T40_R1_T40_the_row_below_the_text():
    page = Followed(10, 6, "a\r\nb\r\nc\r\n").resize(10, 2)
    assert page.done == ["a", "b"] and page.rows == ["c", ""] and page.cursor == (2, 1)


def test_F1_T41_R1_T41_a_prompt_with_blank_rows_below():
    page = Followed(10, 6, "a\r\nb\r\n>\r\n\r\n\x1b[2A").resize(10, 3)
    assert page.done == ["a"] and page.rows == ["b", ">", ""]


def test_F1_T42_R1_T42_the_cursor_above_the_text():
    page = Followed(10, 6, lines(*"abc"), "\x1b[2A").resize(10, 2)
    assert page.done == ["a"] and page.rows == ["b", "c"] and page.cursor[0] == 1


def test_F1_T43_R1_T43_a_cursor_that_was_placed():
    page = Followed(10, 10, lines(*"abc"), "\x1b[8;1H").resize(10, 3)
    assert page.done == [] and page.rows == [*"abc"]


@pytest.mark.parametrize("text", ["", lines(*"abc")])
def test_F1_T44_R1_T44_room_enough(text):
    assert Followed(10, 10, text).resize(10, 5).done == []


@pytest.fixture
def two_done():
    page = Followed(10, 2, lines(*"abcd"))
    assert page.done == ["a", "b"]
    return page


def test_F1_T45_R1_T45_a_higher_screen(two_done):
    two_done.resize(10, 3)
    assert two_done.rows == ["b", "c", "d"] and two_done.cursor[0] == 3 and two_done.done == ["a"]


def test_F1_T46_R1_T46_no_more_than_there_is(two_done):
    two_done.resize(10, 6)
    assert two_done.rows == ["a", "b", "c", "d", "", ""] and two_done.done == []


def test_F1_T47_R1_T47_with_the_cursor_on_the_first_row():
    page = Followed(10, 3, lines(*"abcde"), "\x1b[H").resize(10, 5)
    assert page.rows == [*"abcde"] and page.cursor[0] == 3


def test_F1_T48_R1_T48_the_count_only_grows(two_done):
    counts = [two_done.resize(10, rows).page.finished for rows in (2, 3, 2)]
    assert counts == [2, 2, 3] and two_done.done == ["a", "b"]


def test_F1_T49_R1_T49_the_lines_since_a_number():
    page = Followed(10, 1, "a\r\nb\r\nc\r\nd\r\ne\r\n")
    assert [page.page.lines(since) for since in (0, 3, 5)] == [[b"a", b"b", b"c", b"d", b"e"], [b"d", b"e"], []]
    page.feed("x").resize(10, 2)
    assert page.rows == ["e", "x"] and page.page.lines(4) == []


def test_F1_T50_R1_T50_a_narrower_screen():
    page = Followed(10, 3, lines("one", "abcdefgh", "x")).resize(5, 3)
    assert page.done == ["one"] and page.rows == ["abcde", "fgh", "x"]


def test_F1_T51_R1_T51_a_wider_screen():
    page = Followed(5, 3, lines("ab", "cd")).resize(10, 3)
    assert page.rows == ["ab", "cd", ""] and page.done == []


def test_a_long_line_stays_one_line_through_changes_of_width():
    page = Followed(6, 4, "abc漢漢defghi\r\nx")
    for cols in (3, 10, 4, 7):
        page.resize(cols, 4)
    page.resize(7, 1)
    assert page.done == ["abc漢漢defghi"] and page.rows == ["x"]


def test_colours_and_links_come_back_with_their_lines():
    text = "\x1b]8;;http://x\x07\x1b[31mab漢e\u0301\x1b[m\x1b]8;;\x07 c\r\nd\r\n"
    page = Followed(10, 1, text)
    before = page.page.lines()
    page.resize(10, 3)
    assert page.rows[0] == "ab漢e\u0301 c" and page.done == []
    assert page.resize(10, 1).page.lines() == before


def claude_draws(conversation, cols, rows):
    """The redraw of Claude Code for this size, with one row left for the last line end."""
    shown = [*conversation[-(rows - 3):], f"[{cols}x{rows}]", "> "] if rows > 3 else ["> "]
    return "\x1b[H" + "\x1b[2K\x1b[1B" * rows + "\x1b[H" + "".join(row + "\r\r\n" for row in shown)


def claude_adds(new, cols, rows):
    return "\r\x1b[2A\x1b[J" + "".join(row + "\r\n" for row in new) + f"[{cols}x{rows}]\r\n> \r\n"


def test_F1_T52_R1_T52_claudes_redraw_at_any_height():
    chance = random.Random(SEED)
    for run in range(300):
        rows, conversation = chance.randint(4, 60), []
        page = Followed(40, rows, f"[40x{rows}]\r\n> \r\n")
        for step in range(12):
            new = [f"line {len(conversation) + number:04}" for number in range(1, chance.choice((0, 1, 3, 20, 70)) + 1)]
            conversation += new
            page.feed(claude_adds(new, 40, rows))
            if chance.random() < 0.7:
                rows = chance.randint(4, 60)
                page.resize(40, rows).feed(claude_draws(conversation, 40, rows))
            found = [line for line in [*page.done, *page.rows] if line.startswith("line")]
            wrong = next((line for line in conversation if found.count(line) != 1), None)
            assert found == conversation, f"seed {SEED}, run {run}, step {step}, {wrong}"


def test_F1_T52_R1_T52_the_lowest_height():
    conversation = [f"line {number:04}" for number in range(1, 31)]
    page = Followed(40, 20, "[40x20]\r\n> \r\n", claude_adds(conversation, 40, 20))
    for rows in (3, 9, 3, 40, 3):
        page.resize(40, rows).feed("\x1b[H" + "\x1b[2K\x1b[1B" * rows + "\x1b[H" + "".join(
            row + "\r\r\n" for row in [*conversation, f"[40x{rows}]", "> "][-(rows - 1):]))
        found = [line for line in [*page.done, *page.rows] if line.startswith("line")]
        assert found == conversation, rows


MIXED = "".join([
    *(f"\x1b[3{number % 8}m{number:04}\x1b[m é漢e\u0301 \x1b]8;;http://x/{number}\x07link\x1b]8;;\x07 {'x' * (number % 60)}\r\n"
      for number in range(200)),
    "\x1b[3;5H\x1b[44mhere\x1b[K\x1b[m\x1b7\x1b[H\x1b[2L\x1b8\x1b[2P\t漢\x1b[2A\x1bM"]).encode()


def test_F1_T53_R1_T53_the_cuts_do_not_matter():
    whole = Followed(40, 10, MIXED).state()
    assert whole[4] > 190
    for size in (1, 7, 4096):
        page = Followed(40, 10, *(MIXED[start:start + size] for start in range(0, len(MIXED), size)))
        assert page.state() == whole, size


def without_the_fast_way(monkeypatch, *args):
    with monkeypatch.context() as patch:
        patch.setattr(page_module, "PLAIN_FROM", 10 ** 9)
        return Followed(*args)


def random_output(chance):
    """Plain lines, and between them what a plain line is not."""
    parts = []
    for _ in range(chance.randint(1, 6)):
        kind = chance.random()
        if kind < 0.6:
            parts += ["".join(chance.choice(("word ", "x", " ", "longer-word")) for _ in range(chance.randint(0, 14))) + "\r\n"
                      for _ in range(chance.randint(20, 220))]
        else:
            parts.append(chance.choice(["y" * 200, "漢字" * 30 + "\r\n", "\r\n" * 5, "\x1b[31m", "\x1b[m", "\x1b[5;9H", "\x1b[2A",
                                        "\x1b[3;7r", "\x1b[r", "\x1b[44m\x1b[K", "bare\nfeed", "\x1b[?7l", "\x1b[?7h", "\ttab\r\n",
                                        "\x1b[2J", "\x1b[H", "middle of a line", "\x1b[3J", "é\r\n"]))
    return "".join(parts)


def test_F1_T54_R1_T54_the_fast_way_gives_the_same(monkeypatch):
    chance = random.Random(SEED)
    for run in range(300):
        size, text = (chance.randint(2, 60), chance.randint(1, 30)), random_output(chance)
        assert Followed(*size, text).state() == without_the_fast_way(monkeypatch, *size, text).state(), f"seed {SEED}, run {run}"


@pytest.mark.parametrize("count", [63, 64, 65, 200])
def test_F1_T55_R1_T55_where_the_fast_way_begins(monkeypatch, count):
    given = 40, 10, "\x1b[4;1Hhalf a line", "".join(f"plain {number}\r\n" for number in range(count))
    assert Followed(*given).state() == without_the_fast_way(monkeypatch, *given).state()


def test_F1_T56_R1_T56_the_limit():
    data = b"".join(b"\x1b[3%dm%08d text\x1b[0m\r\n" % (number % 8, number) for number in range(140000))
    assert len(data) > 3 * MIB
    page = Followed(120, 40)
    for start in range(0, len(data), 60000):
        page.feed(data[start:start + 60000])
        assert page.page.size <= MIB
    assert MIB - 64 < len(b"\r\n".join(page.scanner.history())) <= MIB
    numbers = [int(re.fullmatch(rb"\x1b\[3\dm(\d{8}) text\x1b\[m", line)[1]) for line in page.scanner.history()]
    assert numbers == list(range(numbers[0], 140000 - 39))


def test_F1_T57_R1_T57_a_line_without_an_end():
    page = Followed(80, 24)
    for _ in range(48):
        page.feed("x" * 65536)
        assert len(b"\r\n".join(page.scanner.history())) <= MIB
    page.feed("\r\nafter" + "\r\n" * 30)
    history = page.scanner.history()
    assert b"after" in history and len(b"\r\n".join(history)) <= MIB
    assert not any(b"x" in line for line in history), "a line is kept whole or not at all"


def test_F1_T58_R1_T58_the_scrollback_is_cleared(two_done):
    two_done.feed("\x1b[3J")
    assert two_done.done == [] and two_done.rows == ["c", "d"] and two_done.page.finished == 2


def test_F1_T59_R1_T59_the_second_screen_leaves_no_trace():
    page = Followed(10, 4, lines(*"abc"), "\x1b[?1049h", "second\r\n" * 20, "\x1b[?1049l\x1b[4;1H\n\n\n\n")
    assert page.done == ["a", "b", "c", ""]


def test_F1_T60_R1_T60_a_change_of_height_during_the_second_screen():
    page = Followed(10, 4, lines(*"abc"), "\x1b[?1049hsecond").resize(10, 2).feed("\x1b[?1049l")
    assert page.scanner.history() == [b"a"] and page.rows == ["b", "c"]


def test_a_full_reset_ends_the_second_screen():
    page = Followed(10, 1, "\x1b[?1049hsecond\x1bca\r\n")
    assert page.scanner.history() == [b"a"]


def test_F1_T61_R1_T61_no_history_on_the_second_screen():
    page = Followed(10, 1, "1\r\n2\r\n3\r\n4\r\n5\r\n")
    assert page.feed("\x1b[?1049h").scanner.history() == []
    assert page.feed("\x1b[?1049l").scanner.history() == [b"1", b"2", b"3", b"4", b"5"]


def test_F1_T62_R1_T62_a_scanner_without_a_page():
    data = b"\x1b]0;title\x07\x1b[c" + b"".join(b"\x1b[32m%d\x1b[m\r\n" % number for number in range(500))
    found = []
    for limit in (0, MIB):
        scanner = screen.Scanner(80, 24, limit=limit)
        events = scanner.feed(data)
        scanner.resize(80, 10)
        found.append((events + scanner.feed(b"more"), scanner))
    assert found[0][0] == found[1][0]
    assert found[0][1].page is None and found[0][1].history() == [] and found[1][1].history()


def redraws():
    for number in range(400):
        yield claude_draws([f"\x1b[2mline {each:04}\x1b[22m and a few words more" for each in range(number, number + 60)], 120, 40)


KINDS = {
    "plain": (3.3, lambda: "".join(f"{number:010} {'word ' * 10}\r\n" for number in range(60000))),
    "coloured": (0.33, lambda: "".join(f"\x1b[3{number % 8}m{number:08}\x1b[0m some \x1b[1mbold\x1b[22m text\r\n" for number in range(20000))),
    "without line ends": (0.33, lambda: "abcdefghij" * 200000),
    "redraws": (0, lambda: "".join(redraws())),
}


@pytest.mark.parametrize("kind", KINDS)
def test_F1_T63_R1_T63_it_keeps_up(kind):
    goal, make = KINDS[kind]
    data, scanner, slowest = make().encode(), screen.Scanner(120, 40), 0.0
    begun = time.process_time()
    for start in range(0, len(data), 65536):
        before = time.process_time()
        scanner.feed(data[start:start + 65536])
        slowest = max(slowest, time.process_time() - before)
    speed = len(data) / 1e6 / (time.process_time() - begun)
    print(f"{kind}: {speed:.2f} MB/s, slowest piece {slowest * 1000:.0f} ms")
    assert speed >= goal and slowest <= 0.3
