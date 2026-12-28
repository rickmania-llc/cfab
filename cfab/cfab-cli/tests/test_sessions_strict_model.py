"""The test terminal and the fake agents move their lines at a change of height as the real ones do."""

from __future__ import annotations

import re

import pytest

from tests.session_lab import settled_value, wait_for
from tests.terminal_model import Screen


@pytest.fixture
def seven():
    screen = Screen(20, 4)
    screen.feed("\r\n".join(f"l{number}" for number in range(1, 8)))
    assert screen.scrollback == ["l1", "l2", "l3"] and (screen.x, screen.y) == (2, 3)
    return screen


ALL_SEVEN = [f"l{number}" for number in range(1, 8)]


def test_F4_T1_R4_T1_growth_takes_lines_back(seven):
    seven.resize(20, 6)
    assert seven.lines() == ALL_SEVEN[1:]
    assert seven.scrollback == ["l1"] and (seven.x, seven.y) == (2, 5)


def test_F4_T2_R4_T2_no_more_than_there_are(seven):
    seven.resize(20, 10)
    assert seven.lines() == [*ALL_SEVEN, "", "", ""]
    assert seven.scrollback == [] and seven.y == 6


def test_F4_T3_R4_T3_blank_rows_below_without_a_scrollback():
    screen = Screen(20, 3)
    screen.feed("l1\r\nl2\r\nl3")
    screen.resize(20, 5)
    assert screen.lines() == ["l1", "l2", "l3", "", ""] and screen.y == 2


def test_F4_T4_R4_T4_nothing_back_with_the_cursor_higher(seven):
    seven.feed("\x1b[2;1H")
    seven.resize(20, 6)
    assert seven.lines() == ["l4", "l5", "l6", "l7", "", ""]
    assert seven.scrollback == ["l1", "l2", "l3"] and seven.y == 1


def test_F4_T5_R4_T5_up_and_down_again(seven):
    for rows in (6, 4, 7, 2):
        seven.resize(20, rows)
        assert seven.everything() == ALL_SEVEN, rows


def test_F4_T6_R4_T6_the_second_screen_has_no_scrollback(seven):
    seven.feed("\x1b[?1049h\x1b[4;1H")
    seven.resize(20, 6)
    assert not {"l1", "l2", "l3"} & set(seven.lines())
    seven.feed("\x1b[?1049l")
    assert seven.everything() == ALL_SEVEN


@pytest.fixture
def agent(session_lab):
    """Start a fake agent right on a test terminal and give it numbered lines."""
    def start(name="claude", lines=40, **config):
        session_lab.install_agents()
        session_lab.configure_agents(**config)
        terminal = session_lab.terminal(session_lab.bin / name)
        session_lab.wait_agent("ready")
        if lines:
            terminal.line(f"lines 1 {lines}")
            session_lab.wait_agent("wrote")
        terminal.drain()
        return terminal
    return start


def redraw(lab, terminal, rows):
    """What the agent writes for a change to *rows*."""
    settled_value(lambda: len(terminal.output))
    before, count = len(terminal.output), len(lab.agent_log(terminal.process.pid, "drawn"))
    terminal.resize(100, rows)
    lab.wait_agent("drawn", count=count + 1)
    settled_value(lambda: len(terminal.output))
    return terminal.output[before:]


def test_F4_T7_R4_T7_claude_erases_row_by_row(session_lab, agent):
    found = redraw(session_lab, agent(), 10)
    start = b"\x1b[H" + b"\x1b[2K\x1b[1B" * 10 + b"\x1b[H"
    assert found.startswith(start)
    rows = [*(f"line {number:04}" for number in range(34, 41)), "[100x10]", "> "]
    assert found[len(start):] == "".join(row + "\r\r\n" for row in rows).encode()


def test_F4_T8_R4_T8_claude_never_clears_the_scrollback(session_lab, agent):
    terminal = agent(lines=60)
    for rows in (7, 20, 7):
        redraw(session_lab, terminal, rows)
    assert b"\x1b[3J" not in terminal.output and terminal.screen.cleared_scrollback == 0


def test_F4_T9_R4_T9_claudes_redraw_scrolls_nothing(session_lab, agent):
    fresh = Screen(100, 7)
    fresh.feed(redraw(session_lab, agent(lines=60), 7).decode())
    assert fresh.scrollback == [] and "[100x7]" in fresh.lines()


def test_F4_T10_R4_T10_agy_draws_everything(session_lab, agent):
    found = redraw(session_lab, agent("agy"), 10)
    assert re.findall(rb"line \d{4}", found[found.index(b"\x1b[3J"):]) == [b"line %04d" % n for n in range(1, 41)]


def test_F4_T11_R4_T11_the_earlier_way_by_configuration(session_lab, agent):
    found = redraw(session_lab, agent(clears_screen=True), 10)
    assert found.startswith(b"\x1b[H\x1b[2J") and b"\x1b[2K" not in found


def test_F4_T12_R4_T12_once_for_each_size(session_lab, agent):
    terminal = agent(lines=0)

    def drawn():
        return [(each["cols"], each["rows"]) for each in session_lab.agent_log(terminal.process.pid, "drawn")[1:]]
    terminal.resize(100, 20)
    wait_for(drawn)
    terminal.resize(100, 12)
    wait_for(lambda: len(drawn()) > 1)
    assert settled_value(drawn) == [(100, 20), (100, 12)]
