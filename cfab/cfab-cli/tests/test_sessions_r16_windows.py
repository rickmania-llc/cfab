"""Several windows on one session: who is shown what, who is in control, and how each of them is left."""

from __future__ import annotations

import json
import os
import re
import signal
import time

import pytest

from cfab_cli.sessionlib import procs, screen
from tests import session_lab as session_lab_module
from tests.fake_agents import _fake
from tests.session_lab import OF_1_0_1, PYTHON, SESSIONS_DIR, settled_value, stays, wait_for
from tests.terminal_model import Screen, Terminal
from tests.test_sessions_r13_open import begin, drawn, model, open_it, settled
from tests.test_sessions_r14_inside import ask, choose, two
from tests.test_sessions_r15_leave import received

SMALL, LARGE = {"cols": 80, "rows": 24}, {"cols": 120, "rows": 40}
NOTICE = "This session is 120x40 in another window. Press any key to use it at this size."


@pytest.fixture
def lab(session_lab):
    session_lab.install_agents()
    session_lab.deploy_hooks()
    return session_lab


def hold(lab, size=(100, 30)):
    """A registered session with one raw window."""
    held = lab.hold(size=size) if size != (100, 30) else lab.hold()
    held.say("/cfab-planner")
    return held


def typed_in(held):
    return re.sub(rb"\x1b\[[IO]", b"", held.lab.agent_bytes(held.pid, "in"))


def size_of(held):
    info = held.info()
    return info["cols"], info["rows"]


def attach(held, **options):
    client = held.window(**options)
    client.message("welcome")
    client.quiet(0.15)
    return client


def parked_pair(lab):
    """Window A of 120x40 in control of a 1.0.1 session with an open permission request, and B, too small for it."""
    a, live = begin(lab, runtime=lab.runtime_copy(helper=OF_1_0_1), **LARGE)
    a.line("ask")
    lab.wait_agent("asked")
    b = open_it(lab, live, **SMALL)
    wait_for(lambda: drawn(lab, live)[-1] == (80, 24))
    before = len(drawn(lab, live))
    # Movement of the focus is no key, so it answers nothing; a click takes control back.
    a.send(b"\x1b[<0;5;5M")
    wait_for(lambda: len(drawn(lab, live)) > before and drawn(lab, live)[-1] == (120, 40))
    b.wait_text("in another window")
    return a, b, live


@pytest.mark.parametrize("keys", [[b"\r"], [b"y"], [b"\x1b[200~y\r\x1b[201~"], [b"\r\r"], [b"\r", b"\r"]])
def test_R16_T1_the_key_that_wakes(lab, keys):
    _a, b, live = parked_pair(lab)
    before, count = received(lab, live), len(drawn(lab, live))
    if len(keys) > 1:
        # The helper stands still, so no picture can come between the two.
        assert procs.signal_exact(live["helper"], signal.SIGSTOP)
        for key in keys:
            b.send(key)
            b.wait(lambda each: not each._to_send and not each.unread())
        assert procs.signal_exact(live["helper"], signal.SIGCONT)
    else:
        b.send(keys[0])
    wait_for(lambda: len(drawn(lab, live)) > count and drawn(lab, live)[-1] == (80, 24))
    b.wait_text("Do you want to allow this? (y/n)")
    stays(lambda: received(lab, live) == before)
    assert lab.agent_log(live["agent"]["pid"], "answer") == []


def test_R16_T2_the_next_key(lab):
    _a, b, live = parked_pair(lab)
    before, count = received(lab, live), len(drawn(lab, live))
    b.send("\r")
    wait_for(lambda: len(drawn(lab, live)) > count)
    b.wait(lambda each: "in another window" not in each.screen.text() and "[80x24]" in each.screen.text())
    b.send("y")
    assert lab.wait_agent("answer")["key"] == b"y".hex()
    assert received(lab, live)[len(before):] == b"y"


@pytest.fixture
def pair(lab):
    first, live = begin(lab)
    count = len(drawn(lab, live))
    second = open_it(lab, live)
    settled(lab, live, second, count + 2)
    return first, second, live


def equal(first, second):
    first.wait(lambda each: model(each) == model(second), 3, "equal screens")


def test_R16_T4_R16_T5_two_of_one_size(lab, pair):
    first, second, live = pair
    first.line("hello from the first")
    lab.wait_agent("turn", count=2)
    second.wait_text("hello from the first")
    equal(first, second)
    before = received(lab, live)
    first.send("a")
    wait_for(lambda: received(lab, live).endswith(b"a"))
    second.send("b")
    wait_for(lambda: received(lab, live)[len(before):] == b"ab")
    first.wait_text("> ab")
    equal(first, second)


def test_R16_T6_R16_T7_the_smallest_window_sets_the_size(lab):
    a, live = begin(lab, **LARGE)
    b = open_it(lab, live, **SMALL)
    b.wait_text("[80x24]")
    a.wait_text("[80x24]")
    count = settled_value(lambda: len(drawn(lab, live)))
    a.send("x")
    b.wait_text("> x")
    b.send("y")
    a.wait_text("> xy")
    a.line("")
    lab.wait_agent("turn", count=2)
    for each in (a, b):
        each.wait_text("you: xy")
        assert "in another window" not in each.screen.text()
    assert set(drawn(lab, live)[count:]) <= {(80, 24)}


def test_R16_a_request_is_answered_from_the_larger_window(lab):
    a, live = begin(lab, **LARGE)
    a.line("ask")
    lab.wait_agent("asked")
    b = open_it(lab, live, **SMALL)
    b.wait_text("Do you want to allow this? (y/n)")
    a.wait_text("[80x24]")
    a.send("y")
    assert lab.wait_agent("answer")["key"] == b"y".hex()


def test_R16_the_narrowest_and_the_lowest(lab):
    held = hold(lab, (120, 24))
    other = attach(held, size=(80, 40))
    assert size_of(held) == (80, 24)
    third = attach(held, size=(60, 50))
    assert size_of(held) == (60, 24)
    other.say("size", cols=80, rows=20, px=[0, 0])
    assert size_of(held) == (60, 20)
    third.say("size", cols=200, rows=50, px=[0, 0])
    assert size_of(held) == (80, 20)
    for each in (held.first, other, third):
        each.quiet()
        assert each.named("parked") == [] and (each.named("size")[-1]["cols"], each.named("size")[-1]["rows"]) == (80, 20)


def test_R16_a_window_whose_size_does_not_matter_is_drawn_again(lab):
    held = hold(lab)
    larger = attach(held, size=(120, 40))
    larger.quiet()
    seen, count = len(larger.output), len(lab.agent_log(held.pid, "drawn"))
    larger.say("size", cols=130, rows=45, px=[0, 0])
    wait_for(lambda: len(lab.agent_log(held.pid, "drawn")) >= count + 2)
    larger.quiet()
    assert b"you: /cfab-planner" in larger.output[seen:] and size_of(held) == (100, 30)


def test_R16_the_size_in_pixels_belongs_to_the_size(lab):
    held = hold(lab)
    larger = attach(held, size=(200, 60), px=[2400, 1440])
    count = settled_value(lambda: len(lab.agent_log(held.pid, "drawn")))
    before = len(typed_in(held))
    larger.type("raw " + b"\x1b[14t\x1b[16t".hex() + "\r")
    wait_for(lambda: b"\x1b[4;720;1200t\x1b[6;24;12t" in typed_in(held)[before:])
    # Two windows with cells of one size: who types is no reason to draw everything again.
    same = attach(held, size=(150, 50), px=[1805, 1207])
    count = settled_value(lambda: len(lab.agent_log(held.pid, "drawn")))
    for each, key in ((larger, "a"), (same, "b"), (larger, "c")):
        each.type(key)
        held.info()
    wait_for(lambda: typed_in(held).endswith(b"abc"))
    stays(lambda: len(lab.agent_log(held.pid, "drawn")) == count)


def test_R16_T8_a_parked_window_gets_no_output(lab):
    held = hold(lab)
    small = attach(held, role="watch", size=(80, 24))
    small.message("parked")
    small.quiet()
    seen = len(small.output)
    held.first.type("\x15lines 1 50\r")
    lab.wait_agent("wrote", pid=held.pid)
    held.first.wait_output("line 0050")
    small.quiet()
    assert len(small.output) == seen
    held.first.say("size", cols=80, rows=24, px=[0, 0])
    small.message("unparked")
    small.wait_output("line 0050")


def test_R16_T9_one_side_is_enough(lab):
    held = hold(lab)
    sizes = ((100, 29), (99, 30), (100, 30))
    # A window that only watches never sets the size, so attaching it asks only whether it fits.
    found = [attach(held, role="watch", size=size) for size in sizes]
    assert [bool(each.named("parked")) for each in found] == [True, True, False]


def test_R16_T10_it_grows(lab):
    held = hold(lab)
    small = attach(held, role="watch", size=(80, 24))
    assert small.named("parked")[-1]["cols"] == 100
    seen, count = len(small.output), len(lab.agent_log(held.pid, "drawn"))
    small.say("size", cols=100, rows=30, px=[0, 0])
    small.message("unparked")
    wait_for(lambda: len(lab.agent_log(held.pid, "drawn")) >= count + 2)
    small.quiet()
    screen = Screen(100, 30)
    screen.feed(small.output[seen:].decode())
    assert "you: /cfab-planner" in screen.text() and "[100x30]" in screen.text()
    info = held.info()
    assert (info["cols"], info["rows"]) == (100, 30)


def test_R16_T11_a_window_that_can_scale(lab):
    held = hold(lab)
    held.first.say("size", cols=120, rows=40, px=[0, 0])
    small = attach(held, role="watch", size=(80, 24), any_size=True)
    held.first.type("lines 1 5\r")
    small.wait_output("line 0005")
    assert small.named("parked") == [] and small.named("size") == []


def test_R16_T12_a_watching_window(lab):
    held = hold(lab)
    watching = attach(held, role="watch", size=(60, 20), any_size=True)
    before = typed_in(held)
    watching.type("x")
    watching.send("P", b"\x1b[<35;5;5M")
    watching.say("take_control")
    watching.say("size", cols=90, rows=20, px=[0, 0])
    held.first.type("raw " + b"\x1b]4;1;?\x1b\\".hex() + "\r")
    held.first.message("ask")
    held.first.send("A", b"\x1b]4;1;rgb:11/22/33\x1b\\")
    wait_for(lambda: b"rgb:11/22/33" in typed_in(held))
    watching.quiet()
    assert b"x" not in typed_in(held)[len(before):] and b"\x1b[<35" not in typed_in(held)
    assert watching.named("ask") == []
    info = held.info()
    assert (info["cols"], info["rows"]) == (100, 30)


def test_R16_T13_the_facts_come_first(lab):
    lab.configure_agents(asks_on_x=True)
    held = hold(lab)
    other = held.window(size=(120, 40))
    other.message("welcome")
    other.facts(background="\x1b]11;rgb:1111/2222/3333\x1b\\")
    held.first.facts(background="\x1b]11;rgb:0000/0000/0000\x1b\\")
    held.first.say("take_control")
    held.info()
    other.type("x")
    asked = lab.wait_agent("asks", pid=held.pid)
    assert (asked["cols"], asked["rows"]) == (100, 30)
    wait_for(lambda: b"\x1b]11;" in typed_in(held).split(b"x", 1)[1])
    assert b"rgb:1111/2222/3333" in typed_in(held).split(b"x", 1)[1]


def test_R16_T14_R16_T15_the_mouse(lab, pair):
    first, second, live = pair
    first.send("a")
    wait_for(lambda: received(lab, live).endswith(b"a"))
    before = received(lab, live)
    second.send(b"\x1b[<35;5;5M\x1b[<64;5;5M")
    second.wait(lambda each: not each._to_send)
    stays(lambda: received(lab, live) == before)
    second.send(b"\x1b[<0;6;6M")
    wait_for(lambda: received(lab, live)[len(before):] == b"\x1b[<0;6;6M")
    second.send(b"\x1b[<35;7;7M")
    wait_for(lambda: received(lab, live)[len(before):] == b"\x1b[<0;6;6M\x1b[<35;7;7M")


def test_R16_T16_focus(lab):
    held = hold(lab)
    second = attach(held)
    second.say("focus", focus=False)
    held.first.say("focus", focus=True)
    held.info()
    before = lab.agent_bytes(held.pid, "in")
    second.say("focus", focus=True)
    held.info()
    held.first.say("focus", focus=False)
    held.info()
    stays(lambda: lab.agent_bytes(held.pid, "in") == before, 0.1)
    second.say("focus", focus=False)
    wait_for(lambda: lab.agent_bytes(held.pid, "in")[len(before):] == b"\x1b[O")


def test_R16_T17_two_pastes(lab):
    held = hold(lab)
    second = attach(held)
    before = len(typed_in(held))
    pastes = [b"\x1b[200~" + letter * 200 * 1024 + b"\x1b[201~" for letter in (b"a", b"b")]
    for start in range(0, len(pastes[0]), 50000):
        for client, paste in zip((held.first, second), pastes):
            client.send("K", paste[start:start + 50000])
            client.pump(0)
    wait_for(lambda: len(typed_in(held)) >= before + 2 * len(pastes[0]))
    assert typed_in(held)[before:] in (pastes[0] + pastes[1], pastes[1] + pastes[0])


def flooded(lab, held, size=4194304):
    """The session after a flood that only the second window has read."""
    other = attach(held)
    other.type(f"flood {size}\r")
    other.wait_output("the flood is over", 60)
    other.quiet()
    return other


def test_R16_T18_R16_T19_R16_T20_a_window_that_stops_reading(lab):
    held = hold(lab)
    held.first.quiet()
    begun = len(held.first.output)
    other = flooded(lab, held)
    numbers = re.findall(rb"(\d{10}) x{51}", other.output)
    assert numbers == [b"%010d" % number for number in range(4194304 // 64)]
    held.first.quiet(0.4)
    other.quiet()
    late = held.first.output[begun:]
    assert 0 < len(late) < 4194304 and not held.first.ended
    seen = re.findall(rb"(\d{10}) x{51}", late)
    assert len(seen) == len(set(seen)), "history came again"
    pictures = [Screen(100, 30), Screen(100, 30)]
    pictures[0].feed(held.first.output.decode("utf-8", "replace"))
    pictures[1].feed(other.output.decode("utf-8", "replace"))
    assert pictures[0].lines() == pictures[1].lines() and "the flood is over" in pictures[0].text()


def test_R16_T21_a_large_picture(lab):
    lab.configure_agents(picture=400 * 1024, clears_screen=True)
    held = hold(lab)
    held.first.quiet()
    begun = len(held.first.output)
    other = flooded(lab, held)
    other.quiet()
    count = len(lab.agent_log(held.pid, "drawn"))
    held.first.quiet(0.4)
    assert len(lab.agent_log(held.pid, "drawn")) > count
    late = held.first.output[begun:]
    fills = re.findall(rb"\x1b\[H\x1b\[2J((?:\x1b\[m)*)", late)
    assert fills and len(fills[-1]) == 400 * 1024 // 3 * 3 and not held.first.ended


def test_R16_T22_the_most_recent_other(lab):
    held = hold(lab)
    a, b, c = held.first, attach(held), attach(held)
    for client, key in ((a, "a"), (b, "b"), (c, "c")):
        client.type(key)
        held.info()
    c.type("\x15later 0.5 raw " + b"\x1b]4;1;?\x1b\\".hex() + "\r")
    lab.wait_agent("later", pid=held.pid)
    a.type("x")
    held.info()
    b.type("y")
    held.info()
    c.type("z")
    held.info()
    c.close()
    b.message("ask")
    a.quiet()
    assert a.named("ask") == []
    a.send("A", b"\x1b]4;1;rgb:00/00/01\x1b\\")
    b.send("A", b"\x1b]4;1;rgb:00/00/02\x1b\\")
    wait_for(lambda: b"\x1b]4;1;" in typed_in(held))
    assert b"rgb:00/00/02" in typed_in(held) and b"rgb:00/00/01" not in typed_in(held)


@pytest.mark.parametrize("how", ["leaves", "is closed"])
def test_R16_T23_the_smallest_window_goes(lab, how):
    held = hold(lab, (80, 24))
    large, middle = attach(held, size=(120, 40)), attach(held, size=(100, 50))
    assert size_of(held) == (80, 24)
    held.first.say("leave") if how == "leaves" else held.first.close()
    wait_for(lambda: size_of(held) == (100, 40))
    lab.wait_agent("drawn", pid=held.pid)
    wait_for(lambda: (lab.agent_log(held.pid, "drawn")[-1]["cols"], lab.agent_log(held.pid, "drawn")[-1]["rows"]) == (100, 40))
    middle.close()
    wait_for(lambda: size_of(held) == (120, 40))
    large.close()
    stays(lambda: size_of(held) == (120, 40), 0.2)


@pytest.mark.parametrize("windows", [0, 1, 3])
def test_R16_T24_each_question_once(lab, windows):
    held = hold(lab)
    text = b"".join(question for _name, question in _fake.QUESTIONS)
    held.first.type("later 0.7 raw " + text.hex() + "\r")
    lab.wait_agent("later", pid=held.pid)
    facts = {"background": "\x1b]11;rgb:0/0/0\x1b\\", "foreground": "\x1b]10;rgb:f/f/f\x1b\\", "keyboard": True,
             "version": "\x1bP>|test 1\x1b\\", "status": True, "modes": [2026], "attributes": "\x1b[?62c"}
    for each in [held.first, *(attach(held) for _ in range(windows - 1))]:
        each.facts(**facts)
    attach(held, role="watch", any_size=True)
    if not windows:
        held.first.close()
    held.info()
    before = len(typed_in(held))
    lab.wait_agent("wrote", pid=held.pid)
    wait_for(lambda: re.search(rb"\x1b\[\?[\d;]*c", typed_in(held)[before:]), 2)
    rest, names = settled_value(lambda: typed_in(held)[before:]), []
    while rest:
        name, match = next((name, match) for name, form in _fake.REPLIES if (match := form.match(rest)))
        names.append(name)
        rest = rest[match.end():]
    assert names == [name for name, _question in _fake.QUESTIONS]


def test_R16_T25_a_reply_from_the_wrong_window(lab):
    held = hold(lab)
    other = attach(held)
    held.first.type("raw " + b"\x1b]4;1;?\x1b\\".hex() + "\r")
    held.first.message("ask")
    other.send("A", b"\x1b]4;1;rgb:00/00/01\x1b\\")
    held.info()
    held.first.send("A", b"\x1b]4;1;rgb:00/00/02\x1b\\")
    wait_for(lambda: b"rgb:00/00/02" in typed_in(held))
    assert b"rgb:00/00/01" not in typed_in(held) and other.named("ask") == []


def test_R16_T26_the_clipboard(lab):
    held = hold(lab)
    other = attach(held)
    held.first.type("raw " + b"\x1b]52;c;eA==\x07".hex() + "\r")
    held.first.wait_output(b"\x1b]52;c;eA==\x07")
    held.first.type("lines 1 1\r")
    other.wait_output("line 0001")
    assert b"]52;" not in other.output


def test_R16_T27_how_many_there_are(lab):
    held = hold(lab)
    held.first.quiet()
    other = held.window()
    times = []
    until = time.monotonic() + 3
    while time.monotonic() < until:
        other.type("a")
        held.first.pump(0.03)
        seen = len(held.first.named("windows"))
        held.first.quiet(0.01)
        times += [time.monotonic()] * (len(held.first.named("windows")) - seen)
    assert held.first.named("windows")[-1]["open"] == 2
    other.say("leave")
    held.first.wait(lambda each: each.named("windows")[-1]["open"] == 1)
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", held.first.named("windows")[-1]["last_input_at"])
    assert 2 <= len(times) <= 5 and all(after - before > 0.9 for before, after in zip(times, times[1:]))


@pytest.mark.parametrize("how", [signal.SIGKILL, signal.SIGSTOP])
def test_R16_T28_one_window_breaks(lab, pair, how):
    first, second, live = pair
    who = procs.identity(first.process.pid)
    assert procs.signal_exact(who, how)
    try:
        second.line("still here")
        lab.wait_agent("turn", count=2)
        second.wait_text("answer 2: ereh llits")
        assert procs.alive(live["agent"]) and second.process.poll() is None
    finally:
        procs.signal_exact(who, signal.SIGCONT)


EVERY_MODE = (b"\x1b]0;the agent's own\x07\x1b[?1049h\x1b[?25l\x1b[5 q\x1b[?1000;1002;1003;1006;1016h\x1b[?1004;2004h"
              b"\x1b[?2026h\x1b[?2031h\x1b[?1h\x1b=\x1b[?7l\x1b[3;10r\x1b(0\x1b[31;44m\x1b[>5u"
              b"\x1b]10;rgb:ff/00/00\x07\x1b]11;rgb:00/00/ff\x07\x1b]12;rgb:00/ff/00\x07\x1b]4;1;rgb:12/34/56\x07")

BROKEN = """
import sys
sys.path.insert(0, sys.argv[1])
from cfab_sessions import launch, window
window.Window._told_size = lambda *_: 1 / 0
sys.exit(launch.open_session([sys.argv[2]]))
"""


@pytest.mark.parametrize("how", ["shortcut", "switching", "exit", "SIGTERM", "SIGHUP", "error", "helper killed"])
def test_R16_T29_every_way_to_leave(lab, how):
    lab.configure_agents(leaves_modes=True)
    if how == "switching":
        shown, live, other = two(lab)
    else:
        shown, live = begin(lab)
    title = shown.screen.title
    if how == "error":
        shown = lab.terminal("/bin/sh", "-c", 'printf "\\033]0;my own\\007"; exec "$0" "$@"', PYTHON, "-I", "-S", "-c",
                             BROKEN, SESSIONS_DIR, live["id"])
        shown.wait_text("[100x30]")
        title = "my own"
    shown.line("raw " + EVERY_MODE.hex())
    shown.wait(lambda each: {"wrapping off", "changed colours", "scroll region", "character set"}
               <= each.screen.left_on(), what="every mode")
    who = procs.identity(shown.process.pid)
    if how == "shortcut":
        shown.send(b"\x1c")
        shown.wait_text("Esc leave")
        shown.send("\x1b")
    elif how == "switching":
        ask(lab, shown, live)
        choose(lab, shown, other["id"])
        shown.wait_text("I am B")
        settled_value(lambda: len(shown.output))
        shown.send(b"\x1c")
        shown.wait_text("Esc leave")
        shown.send("\x1b")
    elif how == "exit":
        shown.line("crash 0")
    elif how == "error":
        shown.resize(90, 28)
    elif how == "helper killed":
        assert procs.signal_exact(live["helper"], signal.SIGKILL)
    else:
        assert procs.signal_exact(who, getattr(signal, how))
    shown.wait_exit()
    assert shown.left_on() == set() and shown.settings_restored()
    # Titles are put aside and taken back by the terminal, so the one before is the one there was.
    assert shown.screen.title != "the agent's own" and (how != "error" or shown.screen.title == title)
    assert shown.screen.x == 0


def test_R16_T30_the_last_output_stays(lab):
    lab.configure_agents(last_words="goodbye")
    lab.deploy()
    shell = lab.shell()
    shell.line("claude")
    lab.wait_agent("ready")
    shell.line("/exit")
    shell.wait_text("goodbye")
    shell.line("echo back")
    shell.wait(lambda each: "back" in each.screen.lines())
    lines = shell.screen.lines()
    assert any(line.startswith("goodbye") for line in lines[:lines.index("back")])
    assert os.path.exists(lab.deployed)


def test_R16_no_key_passes_before_the_picture_however_long_it_takes(lab):
    _a, b, live = parked_pair(lab)
    before = received(lab, live)
    assert procs.signal_exact(live["agent"], signal.SIGSTOP)
    try:
        b.send("y")
        stays(lambda: received(lab, live) == before, 1.3)
        b.send("y")
        b.wait(lambda each: not each._to_send and not each.unread())
    finally:
        assert procs.signal_exact(live["agent"], signal.SIGCONT)
    b.wait_text("Do you want to allow this? (y/n)")
    b.wait_text("[80x24]")
    stays(lambda: received(lab, live) == before, 0.3)
    b.send("y")
    assert lab.wait_agent("answer")["key"] == b"y".hex()


class SlowTerminal(Terminal):
    """A terminal behind a slow line: it takes a few bytes at a time once it is told to."""

    rate = 0

    def _read_once(self):
        if not self.rate:
            return super()._read_once()
        time.sleep(1024 / self.rate)
        with self.lock:
            try:
                self._take(os.read(self.master, 1024))
            except BlockingIOError:
                return True
            except OSError:
                return False
        return True


@pytest.mark.parametrize("how", ["exit", "leave", "end"])
@pytest.mark.parametrize("amount", [3000000, 400000])
def test_R16_a_slow_terminal_is_put_back_too(lab, monkeypatch, how, amount):
    monkeypatch.setattr(session_lab_module, "Terminal", SlowTerminal)
    terminal, live = begin(lab)
    assert terminal.left_on()
    terminal.rate = 50000
    seen = len(terminal.output)
    terminal.line(f"flood {amount}")
    terminal.wait(lambda each: len(each.output) > seen + 40000)
    if how == "exit":
        terminal.line("/exit")
    elif how == "leave":
        terminal.send("\x1c")
        terminal.wait_text("Esc leave", 15)
        terminal.send("\x1b")
    else:
        os.kill(terminal.process.pid, signal.SIGTERM)
    terminal.wait(lambda each: each.process.poll() is not None, 20, "the end")
    terminal.rate = 0
    terminal.drain()
    assert terminal.left_on() == set() and terminal.settings_restored()


def lines_of(held, last=60):
    held.first.type(f"lines 1 {last}\r")
    held.lab.wait_agent("wrote", pid=held.pid)
    held.first.quiet()


def numbered_in(data):
    return [int(number) for number in re.findall(rb"line (\d{4})", data)]


def told(client):
    """What a window was sent, in order: the name of each message, and each piece of output."""
    return [json.loads(data)["t"] if kind == "J" else data for kind, data in client.frames]


def joined(held, **options):
    client = held.window(**options)
    client.message("welcome")
    client.quiet(0.3)
    return client


REDRAW = b"\x1b[H\x1b[2K"


def test_F1_T64_R1_T64_the_order_of_the_opening(lab):
    held = hold(lab)
    lines_of(held)
    client = joined(held, size=(100, 20))
    seen = [each for each in told(client) if each not in ("windows", "status", "ask")]
    assert seen[:2] == ["welcome", "size"]
    welcome, size = client.named("welcome")[0], client.named("size")[0]
    assert [(each["cols"], each["rows"]) for each in (welcome, size)] == [(100, 30), (100, 20)]
    # 17 lines, the size and the prompt, and the row below it are drawn by the agent.
    assert numbered_in(seen[2]) == list(range(1, 44))
    assert screen.RESET in seen[3] and not numbered_in(seen[3])
    assert b"".join(seen[4:]).startswith(REDRAW)


def test_F1_T65_R1_T65_no_size_when_nothing_changes(lab):
    held = hold(lab)
    lines_of(held)
    client = joined(held)
    seen = told(client)
    history = next(index for index, each in enumerate(seen) if isinstance(each, bytes) and numbered_in(each))
    assert seen.index("welcome") < history and "size" not in seen


@pytest.mark.parametrize("rows", [7, 1])
def test_F1_T66_R1_T66_the_history_is_pushed_out_of_sight(lab, rows):
    held = hold(lab)
    lines_of(held)
    client = joined(held, size=(100, rows))
    history = next(each for each in told(client) if isinstance(each, bytes))
    fresh = Screen(100, rows)
    fresh.feed(history.decode())
    if rows > 1:
        assert not any(fresh.lines())
    found = [line for line in fresh.scrollback if line.startswith("line")]
    assert found == [f"line {number:04}" for number in range(1, len(found) + 1)] and len(found) >= 56


@pytest.mark.parametrize("client, height, drawn_at, blank", [
    ("desktop", 12, 12, 0), ("desktop", 42, 42, 0), ("terminal", 12, 42, 1), ("terminal", 42, 42, 1)])
def test_a_larger_window_gets_the_history_without_blank_rows(lab, client, height, drawn_at, blank):
    held = hold(lab, size=(100, height))
    lines_of(held)
    history = next(each for each in told(joined(held, size=(100, 42), client=client)) if isinstance(each, bytes))
    # A view of the app is as high as the session, a terminal as high as itself.
    fresh = Screen(100, drawn_at)
    fresh.feed(history.decode())
    assert not any(fresh.lines()) and numbered_in("\n".join(fresh.scrollback).encode())[:3] == [1, 2, 3]
    text = [line.strip() for line in fresh.scrollback]
    last = max(index for index, line in enumerate(text) if line.startswith("line"))
    assert all(text[text.index("line 0001"):last]) and len(text) - 1 - last <= blank


def test_F1_T72_R1_T72_windows_that_get_no_history(lab):
    held = hold(lab)
    lines_of(held)
    for options in ({"history": False}, {"role": "watch", "history": True}):
        client = joined(held, **options)
        before = client.output[:client.output.index(REDRAW)]
        assert client.output and numbered_in(before) == []


def test_F1_T73_R1_T73_a_full_history_is_not_slow(lab):
    held = hold(lab)
    flooded(lab, held, 3 * 1024 * 1024)
    client = held.window()
    time.sleep(0.5)
    client.quiet(0.3)
    numbers = [int(number) for number in re.findall(rb"(\d{10}) x{51}", client.output)]
    assert len(client.output) > 1000000 and numbers == list(range(numbers[0], numbers[0] + len(numbers)))
    assert REDRAW in client.output[-20000:] and not client.ended


def after(client, act, wait=0.3):
    """What a window is sent because of *act*."""
    client.quiet()
    seen = len(client.output)
    act()
    client.quiet(wait)
    return client.output[seen:]


def of_terminal(lab, size=(100, 30), last=60):
    """A session whose first window is a terminal."""
    held = lab.begin(size=size)
    held.first = held.window(size=size, client="terminal")
    held.started()
    held.say("/cfab-planner")
    if last:
        lines_of(held, last)
    return held


def test_F1_T77_R1_T77_the_form_of_the_finished_lines(lab):
    held = of_terminal(lab)
    found = after(held.first, lambda: joined(held, size=(100, 12), client="terminal"))
    block, rest = found.split(b"\x1b[H\x1b8", 1)
    assert block.startswith(b"\x1b7\x1b[r\x1b[H\x1b[J")
    # Of 30 rows 27 lines were shown, and 9 are drawn again.
    assert numbered_in(block) == list(range(34, 52)) and block.endswith(b"\n" * 18)
    assert rest.startswith(REDRAW) and b"\x1b7" not in rest


def test_F1_T78_R1_T78_a_terminal_with_a_new_size_of_its_own(lab):
    held = of_terminal(lab)
    found = after(held.first, lambda: held.first.say("size", cols=100, rows=12, px=[1000, 240]))
    assert numbered_in(found[:found.index(REDRAW)]) == []


def test_F1_T79_R1_T79_windows_they_are_not_meant_for(lab):
    held = hold(lab)
    lines_of(held)
    others = [joined(held, size=(100, 40), **options) for options in (
        {"client": "desktop"}, {"client": "terminal", "any_size": True}, {"client": "terminal", "role": "watch"},
        {"client": "terminal"})]
    others[3].say("pause")
    held.info()
    seen = []
    for each in others:
        each.quiet()
        seen.append(len(each.output))
    joined(held, size=(100, 12), client="terminal")
    for each, start in zip(others, seen):
        each.quiet()
        found = each.output[start:]
        assert b"\x1b7" not in found and numbered_in(found.split(REDRAW)[0]) == []


def test_F1_T80_R1_T80_nothing_when_no_line_was_finished(lab):
    held = of_terminal(lab, last=3)
    found = after(held.first, lambda: joined(held, size=(100, 20), client="terminal"))
    assert found.startswith(REDRAW)


def test_F1_T81_R1_T81_nothing_on_the_second_screen(lab):
    lab.configure_agents(alternate=True)
    held = of_terminal(lab)
    found = after(held.first, lambda: joined(held, size=(100, 12), client="terminal"))
    assert found and b"\x1b7" not in found


def test_F1_T82_R1_T82_the_session_stays_at_rest(lab):
    held = of_terminal(lab)
    before = held.info()["status"]
    joined(held, size=(100, 12), client="terminal")
    assert held.info()["status"] == before
    time.sleep(1)
    assert held.info()["status"] == before


def test_F1_T83_R1_T83_the_short_change_of_size(lab):
    held = of_terminal(lab)
    earlier = joined(held, client="terminal")
    second = []
    found = after(held.first, lambda: second.append(joined(held, client="terminal")))
    assert b"\x1b7" not in found
    # The first window was given the size when it started the session.
    assert [len(each.named("size")) for each in (held.first, earlier, second[0])] == [1, 0, 0]
    history = [next(numbered_in(each) for each in told(client) if isinstance(each, bytes) and numbered_in(each))
               for client in (earlier, second[0])]
    assert history[0] == history[1] == list(range(1, 34))
