"""What differs on a remote line: a terminal that answers late, and a window that is gone without a word."""

from __future__ import annotations

import re
import time

import pytest

from cfab_cli.sessionlib import procs, wire
from tests.fake_agents import _fake
from tests.session_lab import settled_value, stays, wait_for
from tests.terminal_model import ANSWERS
from tests.test_sessions_r13_open import begin, detach, drawn, model, open_it, settled
from tests.test_sessions_r15_leave import received


@pytest.fixture
def lab(session_lab):
    session_lab.install_agents()
    session_lab.deploy_hooks()
    return session_lab


def replies(lab, live=None):
    pid = live["agent"]["pid"] if live else lab.agent_pids()[0]
    return [(each["question"], bytes.fromhex(each["data"])) for each in lab.agent_log(pid, "reply")]


ASKED = [name for name, _question in _fake.QUESTIONS]


def test_R17_T1_late_replies_at_the_start(lab):
    terminal = lab.start("claude", delay=0.7)
    begun = lab.wait_agent("start")
    assert not re.search(rb"\x1b\]11;rgb", received(lab, lab.sessions()[0]))
    ready = lab.wait_agent("ready")
    assert ready["at"] - begun["at"] > 0.4
    found = replies(lab)
    assert [name for name, _data in found] == ASKED
    assert dict(found)["background"] == ANSWERS["background"] and dict(found)["attributes"] == ANSWERS["attributes"]
    assert terminal.process.poll() is None


def test_R17_T2_replies_after_the_limit(lab):
    terminal = lab.start("claude", delay=1.5)
    lab.wait_agent("ready")
    names = [name for name, _data in replies(lab)]
    assert names == [name for name in ASKED if name in names] and names[-1] == "attributes"
    live, = lab.sessions()
    before = received(lab, live)
    stays(lambda: received(lab, live) == before, 1)
    terminal.send("x")
    terminal.wait_text("> x")
    after = settled_value(lambda: received(lab, live)).split(dict(replies(lab))["attributes"], 1)[1]
    assert after == b"x"


@pytest.fixture
def slow(lab):
    """A registered session, a fast terminal that shows it and a slow one that has just opened it."""
    first, live = begin(lab)
    count = len(drawn(lab, live))
    second = open_it(lab, live, delay=0.7)
    return first, live, second, count


def test_R17_T3_late_replies_at_an_opening(lab, slow):
    first, live, second, count = slow
    settled(lab, live, second, count + 2)
    second.wait(lambda each: model(each) == model(first), 3, "equal screens")
    before = settled_value(lambda: received(lab, live), 1)
    second.send("x")
    wait_for(lambda: received(lab, live)[len(before):] == b"x")
    second.wait(lambda each: model(each) == model(first), 3, "equal screens")


def test_R17_T4_no_answer_changes_its_place(lab, slow):
    first, live, second, count = slow
    settled(lab, live, second, count + 2)
    before = received(lab, live)
    # Typed in the slow window, so that it is the one whose facts are still on their way.
    second.line("raw " + b"\x1b]11;?\x1b\\\x1b[5n".hex())
    lab.wait_agent("wrote")
    wait_for(lambda: received(lab, live).endswith(b"\x1b[0n"), 3)
    answers = received(lab, live)[len(before):].split(b"\r", 1)[1]
    assert answers == ANSWERS["background"] + b"\x1b[0n"


def broken(lab, live, client):
    """The line goes away: no farewell, and nothing is read any more."""
    client.socket.close()
    client.ended = True


def test_R17_T5_a_lost_line_of_a_registered_session(lab):
    held = lab.hold()
    held.say("/cfab-planner")
    broken(lab, None, held.first)
    wait_for(lambda: lab.records()[0]["windows"]["open"] == 0)
    second = open_it(lab, {"id": held.id})
    second.wait_text("you: /cfab-planner")
    second.wait_text("[100x30]")
    assert held.alive("agent") and held.alive("helper")


def test_R17_T6_a_lost_line_of_an_unregistered_session(lab):
    lab.configure_agents(note_hangup=True)
    held = lab.hold()
    broken(lab, None, held.first)
    lab.wait_agent("hung up", limit=1)
    held.wait_gone()
    assert lab.records() == []


def test_R17_T7_a_line_lost_inside_a_frame(lab):
    held = lab.hold()
    held.say("/cfab-planner")
    before = received(lab, {"agent": held.agent})
    frame = wire.frame("K", b"\x1b[200~" + b"a" * 1000 + b"\x1b[201~")
    held.first.socket.sendall(frame[:500])
    broken(lab, None, held.first)
    wait_for(lambda: held.info()["windows"]["open"] == 0)
    second = held.window()
    second.message("welcome")
    second.type("ok")
    wait_for(lambda: received(lab, {"agent": held.agent})[len(before):] == b"ok")


def test_a_line_lost_between_the_frames_of_a_paste(lab):
    held = lab.hold()
    held.say("/cfab-planner")
    before = received(lab, {"agent": held.agent})
    held.first.type(b"\x1b[200~" + b"a" * 10)
    broken(lab, None, held.first)
    wait_for(lambda: held.info()["windows"]["open"] == 0)
    held.window().type("ok")
    wait_for(lambda: received(lab, {"agent": held.agent})[len(before):] == b"\x1b[200~aaaaaaaaaa\x1b[201~ok")


def test_R17_T8_a_terminal_gone_under_the_list(lab):
    terminal, live = begin(lab)
    who = procs.identity(terminal.process.pid)
    terminal.send(b"\x1c")
    terminal.wait_text("Esc leave")
    begun = time.monotonic()
    detach(lab, terminal)
    assert not procs.alive(who) and time.monotonic() - begun < 2
    assert procs.alive(live["agent"]) and procs.alive(live["helper"])
