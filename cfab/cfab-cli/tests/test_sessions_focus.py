"""Following a session, and whether somebody is at it: what windows tell, and the terminal's focus reports."""

from __future__ import annotations

import json
import signal
import socket
from pathlib import Path

import pytest

from cfab_cli.sessionlib import helper as helper_module, procs, screen, window as window_module, wire
from tests.session_lab import PYTHON, SESSIONS_DIR, wait_for
from tests.terminal_model import Screen
from tests.test_sessions_r13_open import begin

FIELDS = {"t", "status", "requests", "agents", "at", "last_input_at"}
FOCUS_ON, FOCUS_OFF = b"\x1b[?1004h", b"\x1b[?1004l"
MOVED, WHEEL, CLICK = b"\x1b[<35;5;5M", b"\x1b[<64;5;5M", b"\x1b[<0;5;5M"


@pytest.fixture
def lab(session_lab):
    session_lab.install_agents()
    session_lab.deploy_hooks()
    return session_lab


def follow(held):
    client = held.control()
    client.say("follow")
    client.message("live")
    return client


def last_live(client):
    return client.named("live")[-1]


def test_R2_T1_BC3_a_follower_gets_the_state_at_once(lab):
    held = lab.hold()
    client = held.control()
    client.say("follow")
    first = client.message("live")
    client.quiet(0.2)
    assert set(first) == FIELDS and len(client.named("live")) == 1
    assert (first["status"]["state"], first["requests"], first["agents"], first["at"]) == ("idle", [], [], False)


def test_R2_T2_BC3_a_follower_gets_the_whole_state_after_each_change(lab):
    held = lab.hold()
    client = follow(held)
    for state in ("working", "idle"):
        held.first.type("raw " + f"\x1b]7501;state={state}\x07".encode().hex() + "\r")
        client.wait(lambda each, wanted=state: last_live(each)["status"]["state"] == wanted)
    assert all(set(each) == FIELDS for each in client.named("live"))


def test_R2_T4_BC3_two_followers_get_the_same_state(lab):
    held = lab.hold()
    one, other = follow(held), follow(held)
    held.first.type("ask\r")
    for client in (one, other):
        client.wait(lambda each: last_live(each)["status"]["state"] == "waiting")
        client.quiet(0.15)
    assert last_live(one) == last_live(other)


def test_R2_T5_BC3_nobody_gets_live_without_asking(lab):
    held = lab.hold()
    watcher, control = held.window("watch"), held.control()
    control.say("info")
    control.message("info")
    follower = follow(held)
    held.say("one")
    held.say("two")
    held.say("three")
    follower.quiet(0.15)
    for client in (held.first, watcher, control):
        client.quiet(0.1)
        assert client.named("live") == []
    assert len(follower.named("live")) > 1


def test_R2_T6_BC3_a_follower_that_breaks_off_disturbs_nobody(lab):
    held = lab.hold()
    gone, stays = follow(held), follow(held)
    gone.close()
    held.first.type("ask\r")
    stays.wait(lambda each: last_live(each)["status"]["state"] == "waiting")
    assert held.alive("helper") and held.alive("agent")
    held.first.quiet(0.1)
    assert not held.first.ended


class Clock:
    """Time moved by hand, in place of the module the helper asks."""

    def __init__(self) -> None:
        self.now = 1000.0

    def monotonic(self) -> float:
        return self.now

    def time(self) -> float:
        return self.now


class Desk:
    """A helper without an agent or a socket, whose time stands still until it is moved."""

    def __init__(self, monkeypatch) -> None:
        self.clock = Clock()
        monkeypatch.setattr(helper_module, "time", self.clock)
        self.far: list[socket.socket] = []
        ours, theirs = socket.socketpair()
        self.far.append(theirs)
        self.helper = helper_module.Helper("3f9a1c0b7d2e4f68", ours)
        self.helper.started = True
        self.helper.unheard_turns = None
        self.helper.scanner = screen.Scanner(80, 24)
        self.helper.size = (80, 24)
        self.helper.pixels = (0, 0)
        self.helper._set_size = lambda *_: None
        self.helper._last_window_closed = lambda: None

    def window(self, role: str = "drive"):
        ours, theirs = socket.socketpair()
        ours.setblocking(False)
        self.far.append(theirs)
        window = helper_module.Window(ours, self.clock.now)
        window.end.hello = {"role": role}
        window.told = []
        send = window.send

        def noted(frame, shape=None):
            window.told.append(json.loads(frame[wire.HEADER:]))
            send(frame, shape)

        window.send = noted
        self.helper.windows.append(window)
        return window

    def say(self, window, name: str, **fields) -> None:
        self.helper._message(window, {"t": name, **fields})
        self.helper._timers(self.clock.now)

    def bytes(self, window, kind: str, data: bytes) -> None:
        self.helper._bytes(window, kind, data)
        self.helper._timers(self.clock.now)

    def report(self, text: str) -> None:
        self.helper._deliver([screen.Event("report", b"\x1b]7501;state=" + text.encode() + b"\x07")])
        self.helper._timers(self.clock.now)

    def after(self, seconds: float) -> None:
        self.clock.now += seconds
        self.helper._timers(self.clock.now)

    def close(self) -> None:
        for window in self.helper.windows:
            window.connection.close()
        for each in [*self.far, self.helper.channel]:
            each.close()


@pytest.fixture
def desk(monkeypatch):
    made = Desk(monkeypatch)
    yield made
    made.close()


def lives(window) -> list[dict]:
    return [each for each in window.told if each["t"] == "live"]


def test_R2_T3_BC3_ten_changes_at_once_give_at_most_two_messages(desk):
    follower = desk.window("control")
    desk.say(follower, "follow")
    desk.after(5)
    assert len(lives(follower)) == 1
    for index in range(10):
        desk.report("working" if index % 2 == 0 else "idle")
        desk.after(0.009)
    desk.after(1)
    assert len(lives(follower)) <= 3 and lives(follower)[-1]["status"]["state"] == "idle"


def test_BC3_the_wait_for_the_next_message_ends_by_a_deadline(desk):
    follower = desk.window("control")
    desk.say(follower, "follow")
    desk.report("working")
    assert len(lives(follower)) == 1
    assert min(desk.helper._deadlines()) == pytest.approx(desk.clock.now + 0.1)
    desk.after(0.1)
    assert lives(follower)[-1]["status"]["state"] == "working"


def test_R2_T7_BC5_a_new_window_counts_for_nothing(desk):
    desk.window().focused = True
    desk.after(0)
    assert desk.helper.at is False


def test_R2_T8_BC5_a_told_focus_counts_until_it_is_lost(desk):
    window = desk.window()
    desk.say(window, "focus", focus=True)
    assert desk.helper.at is True
    desk.after(3600)
    assert desk.helper.at is True
    desk.say(window, "focus", focus=False)
    assert desk.helper.at is False


def test_R2_T9_BC5_typing_counts_for_29_seconds(desk):
    window = desk.window()
    desk.bytes(window, "K", b"a")
    desk.after(29)
    assert desk.helper.at is True


def test_R2_T10_BC5_typing_ends_by_time_alone(desk):
    window, follower = desk.window(), desk.window("control")
    desk.bytes(window, "K", b"a")
    desk.say(follower, "follow")
    assert lives(follower)[-1]["at"] is True
    desk.after(29.9)
    deadline = min(desk.helper._deadlines())
    assert deadline == pytest.approx(desk.clock.now + 0.1)
    desk.after(1.1)
    assert desk.helper.at is False and lives(follower)[-1]["at"] is False
    assert not [each for each in desk.helper._deadlines() if each <= desk.clock.now]


def test_R2_T11_BC5_moving_the_mouse_is_nothing_and_a_click_is(desk):
    window = desk.window()
    desk.bytes(window, "P", MOVED)
    desk.bytes(window, "P", WHEEL)
    assert desk.helper.at is False
    desk.bytes(window, "K", CLICK)
    assert desk.helper.at is True


def test_R2_T12_BC5_a_watching_window_never_counts(desk):
    desk.say(desk.window("watch"), "focus", focus=True)
    assert desk.helper.at is False


def test_R2_T13_BC5_one_of_two_windows_is_enough(desk):
    one, other = desk.window(), desk.window()
    desk.say(one, "focus", focus=False)
    desk.say(other, "focus", focus=True)
    assert desk.helper.at is True


def test_BC5_a_window_that_goes_takes_its_word_with_it(desk):
    window = desk.window()
    desk.say(window, "focus", focus=True)
    desk.helper._close(window)
    desk.after(0)
    assert desk.helper.at is False


def test_R2_T14_BC5_a_paused_window_no_longer_counts(desk):
    window = desk.window()
    desk.bytes(window, "K", b"a")
    desk.say(window, "focus", focus=True)
    desk.after(2)
    desk.say(window, "pause")
    assert desk.helper.at is False


def test_R2_T15_BC5_it_counts_again_after_something_new(desk):
    window = desk.window()
    desk.say(window, "focus", focus=True)
    desk.say(window, "pause")
    desk.say(window, "resume")
    assert desk.helper.at is False
    desk.say(window, "focus", focus=True)
    assert desk.helper.at is True


def has_focus_reports(terminal) -> bool:
    return "1004" in terminal.screen.modes


def shows_focus(terminal) -> None:
    terminal.wait(has_focus_reports, what="focus reports")


@pytest.mark.parametrize("name", ["claude", "agy"])
def test_R2_T16_BC5_the_terminals_focus_reports_are_on(session_lab, name):
    session_lab.install_agents()
    session_lab.configure_agents(never_asks_focus=True)
    terminal = session_lab.start(name)
    shows_focus(terminal)


def suspended(lab):
    """A shell in which a session was started and then suspended by its key."""
    lab.deploy()
    shell = lab.shell()
    shell.line("claude")
    shell.wait_text("[100x30]")
    shows_focus(shell)
    shell.send(b"\x1a")
    shell.wait(lambda each: each.foreground() == each.process.pid and "Stopped" in each.screen.text())
    return shell


@pytest.mark.parametrize("how", ["shortcut", "exit", "agent killed", "helper killed", "suspended"])
def test_R2_T17_BC5_they_are_off_after_every_way_to_leave(lab, how):
    if how == "suspended":
        shell = suspended(lab)
        assert not has_focus_reports(shell)
        return
    terminal, live = begin(lab)
    shows_focus(terminal)
    if how == "shortcut":
        terminal.send(b"\x1c")
        terminal.wait_text("Esc leave")
        terminal.send("\x1b")
    elif how == "exit":
        terminal.line("/exit")
    else:
        assert procs.signal_exact(live["agent" if how == "agent killed" else "helper"], signal.SIGKILL)
    terminal.wait_exit()
    assert not has_focus_reports(terminal)


@pytest.mark.parametrize("how", ["suspended", "list"])
def test_R2_T18_BC5_they_are_on_again_after_coming_back(lab, how):
    if how == "suspended":
        terminal = suspended(lab)
        terminal.line("fg")
    else:
        terminal, _live = begin(lab)
        shows_focus(terminal)
        terminal.send(b"\x1c")
        terminal.wait_text("Esc leave")
        assert not has_focus_reports(terminal)
        terminal.send("\r")
    shows_focus(terminal)


class Recorder:
    """A terminal that takes everything at once and keeps it."""

    def __init__(self) -> None:
        self.got = b""
        self.pending = b""
        self.follow = None

    def size(self):
        return 80, 24, 0, 0

    def raw(self) -> None:
        pass

    def drain(self) -> None:
        pass

    def write(self, data: bytes) -> None:
        self.got += data
        if self.follow is not None:
            self.follow(data)

    def modes(self) -> set[str]:
        shown = Screen(80, 24)
        shown.feed(self.got.decode("latin-1"))
        return shown.modes


def shown_window(lacks=()):
    terminal = Recorder()
    window = window_module.Window(terminal, None, "none", lambda: None)
    window.show()
    window.facts.complete, window.facts.lacks = True, set(lacks)
    window._watch_focus()
    return window, terminal


def test_R2_T18_BC5_they_are_on_again_after_being_parked():
    window, terminal = shown_window()
    window._told_parked({"cols": 120, "rows": 40})
    window._told_unparked({})
    window._watch_focus()
    assert "1004" in terminal.modes()


def test_R2_T19_BC5_a_terminal_without_the_mode_is_not_sent_it():
    window, terminal = shown_window(lacks={1004})
    window._put_back()
    assert FOCUS_ON not in terminal.got


def test_BC5_an_unknown_mode_is_known_from_the_terminals_reply():
    from cfab_cli.sessionlib import questions

    facts = questions.Facts(0.0)
    facts.take("mode", b"\x1b[?1004;0$y")
    facts.take("mode", b"\x1b[?2004;2$y")
    assert facts.lacks == {1004} and facts.known["modes"] == [2004]


def test_BC5_the_switch_waits_for_the_end_of_a_sequence():
    window, terminal = shown_window()
    window.focus_due = True
    terminal.write(b"\x1b]0;half a ti")
    before = terminal.got
    window._watch_focus()
    assert terminal.got == before
    terminal.write(b"tle\x07")
    window._watch_focus()
    assert terminal.got.endswith(FOCUS_ON)


def test_R2_T20_BC5_the_agent_gets_reports_only_after_it_asked(lab):
    lab.configure_agents(never_asks_focus=True)
    held = lab.hold("agy")
    for focus in (False, True, False):
        held.first.say("focus", focus=focus)
    held.say("one")
    assert b"\x1b[I" not in lab.agent_bytes(held.pid, "in") and b"\x1b[O" not in lab.agent_bytes(held.pid, "in")
    held.first.type("raw " + FOCUS_ON.hex() + "\r")
    held.first.wait_output(FOCUS_ON)
    held.first.say("focus", focus=True)
    wait_for(lambda: b"\x1b[I" in lab.agent_bytes(held.pid, "in"))


def test_R2_T21_BC5_the_agents_own_switch_does_not_reach_the_terminal(lab):
    terminal, _live = begin(lab)
    shows_focus(terminal)
    before = len(terminal.output)
    terminal.line("raw " + (FOCUS_OFF + b"MARK").hex())
    terminal.wait(lambda each: b"MARK" in each.output[before:])
    assert has_focus_reports(terminal) and FOCUS_OFF not in terminal.output[before:]


@pytest.mark.parametrize("given, passed", [
    (b"\x1b[?1004;2004h", b"\x1b[?2004h"), (b"\x1b[?2004;1004l", b"\x1b[?2004l"), (b"\x1b[?25l", b"\x1b[?25l"),
    (b"\x1b[?1;1004;25h", b"\x1b[?1;25h"), (b"\x1b[?01004h", b""), (b"\x1b[?10040h", b"\x1b[?10040h"),
    (b"\x1b[1004h", b"\x1b[1004h"), (b"\x1b[?1004$p", b"\x1b[?1004$p")])
def test_R2_T22_BC5_only_this_number_is_taken_out(given, passed):
    assert window_module.FocusKept().feed(b"a" + given + b"b") == b"a" + passed + b"b"


def test_R2_T23_BC5_a_switch_cut_in_two_is_found():
    whole = b"a" + FOCUS_OFF + b"b"
    for cut in range(len(whole) + 1):
        kept = window_module.FocusKept()
        assert kept.feed(whole[:cut]) + kept.feed(whole[cut:]) == b"ab", cut


def test_BC5_another_sequence_cut_in_two_stays_whole():
    whole = b"a\x1b[?2004h\x1b[31mb\x1b]0;t\x07c"
    for cut in range(len(whole) + 1):
        kept = window_module.FocusKept()
        assert kept.feed(whole[:cut]) + kept.feed(whole[cut:]) == whole, cut


def test_R2_T24_BC5_the_reset_of_an_older_helper_leaves_them_on():
    window, terminal = shown_window()
    window._output(b"\x1b[?2004h\x1b[?1000h\x1b[?1h" + screen.RESET)
    assert terminal.modes() == {"7", "25", "1004"}


def test_R2_T25_BC3_the_protocol_of_before_stays_as_it_is():
    found = json.loads((Path(__file__).parent / "fixtures/sessions_protocol_1.json").read_text(encoding="utf-8"))
    for part in ("window", "control"):
        for line in found.get(part, []):
            kind, payload = line["type"], line["payload"].encode()
            assert wire.Decoder().feed(wire.frame(kind, payload)) == [(kind, payload)]
            if kind == "J":
                fields = json.loads(payload)
                sender = "window" if fields["t"] == "hello" else line["from"]
                sent = wire.message(fields.pop("t"), sender, **fields)
                assert json.loads(sent[wire.HEADER:]) == json.loads(payload)
    assert wire.PROTO == 1
    end, window = wire.HelperEnd(0.0), wire.WindowEnd()
    end.feed(wire.hello("control", "test", "1"), 0.0)
    window.feed(end.welcome(session="x", agent="claude", version="1", cols=80, rows=24, registered=True, status={}))
    assert window.welcome["features"] == [] and window.welcome["proto"] == 1
