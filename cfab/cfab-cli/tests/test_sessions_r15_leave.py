"""Leaving a session with the shortcut: every form of the key, the list behind it, and the setting."""

from __future__ import annotations

import json
import os
import re
import stat
from pathlib import Path

import pytest

from cfab_cli.sessionlib import procs, typed
from tests.session_lab import QUICK_END, stays, wait_for
from tests.test_sessions_r13_open import begin, detach, open_it

KEYS = {"ctrl+\\": b"\x1c", "ctrl+]": b"\x1d", "ctrl+^": b"\x1e", "f1": b"\x1bOP", "f2": b"\x1bOQ", "f3": b"\x1bOR",
        "f4": b"\x1bOS", "f5": b"\x1b[15~", "f6": b"\x1b[17~", "f7": b"\x1b[18~", "f8": b"\x1b[19~", "f9": b"\x1b[20~",
        "f10": b"\x1b[21~", "f11": b"\x1b[23~", "f12": b"\x1b[24~"}


@pytest.fixture
def lab(session_lab):
    session_lab.install_agents()
    session_lab.deploy_hooks()
    return session_lab


def received(lab, live):
    """What the agent was given, without the reports that say whether a window has the focus."""
    return re.sub(rb"\x1b\[[IO]", b"", lab.agent_bytes(live["agent"]["pid"], "in"))


def in_list(terminal):
    terminal.wait_text("Esc leave")
    assert terminal.screen.second


@pytest.mark.parametrize("split", [False, True])
@pytest.mark.parametrize("form", [b"\x1c", b"\x1b[92;5u", b"\x1b[92;5:1u", b"\x1b[92:124;5u", b"\x1b[27;5;92~"])
def test_R15_T1_every_form(lab, form, split):
    terminal, live = begin(lab)
    before = received(lab, live)
    middle = len(form) // 2
    if split and middle:
        terminal.send(form[:middle])
        terminal.wait(lambda each: not each._to_send)
    terminal.send(form[middle if split and middle else 0:])
    in_list(terminal)
    assert received(lab, live) == before


def test_R15_T2_the_release(lab):
    terminal, live = begin(lab)
    terminal.send(b"\x1b[92;5:1u")
    in_list(terminal)
    second = open_it(lab, live)
    second.wait_text("[100x30]")
    before = received(lab, live)
    second.send(b"\x1b[92;5:3u")
    second.send("z")
    wait_for(lambda: received(lab, live).endswith(b"z"))
    assert received(lab, live)[len(before):] == b"z"
    assert second.process.poll() is None and not second.screen.second


def test_R15_T3_inside_a_paste(lab):
    terminal, live = begin(lab)
    terminal.send(b"\x1b[200~one ")
    terminal.wait(lambda each: not each._to_send)
    wait_for(lambda: b"one " in received(lab, live))
    terminal.send(b"two\x1cthree\x1b[201~")
    wait_for(lambda: received(lab, live).endswith(b"\x1b[200~one two\x1cthree\x1b[201~"))
    assert not terminal.screen.second and terminal.process.poll() is None


def test_R15_T4_what_stands_around_it(lab):
    terminal, live = begin(lab)
    terminal.send(b"abc\x1cdef")
    in_list(terminal)
    wait_for(lambda: received(lab, live).endswith(b"abc"))
    stays(lambda: received(lab, live).endswith(b"abc"), 0.1)


def test_R15_T5_the_list_and_the_shell(lab):
    lab.deploy()
    shell = lab.shell()
    shell.line("claude; echo \"[$?]\"")
    lab.wait_agent("ready")
    shell.line("/cfab-planner")
    lab.wait_agent("turn")
    live, = lab.sessions()
    before = shell.before
    shell.send(b"\x1c")
    in_list(shell)
    shell.send("\x1b")
    shell.wait_text("[0]")
    assert shell.left_on() <= {"paste"}  # bash's own prompt switches this on
    assert procs.alive(live["agent"]) and shell.before == before
    shell.line("exit")
    shell.wait_exit()
    assert shell.settings_restored()


def test_R15_T6_leaving_registers(lab):
    terminal = lab.start("claude", runtime=lab.runtime_copy(**QUICK_END))
    lab.wait_agent("ready")
    live, = lab.sessions()
    assert lab.records() == []
    terminal.send(b"\x1c")
    in_list(terminal)
    terminal.wait_text("claude: store-ops")
    record, = lab.records()
    assert (record["id"], record["type"], record["connection"]) == (live["id"], None, "held")
    stays(lambda: procs.alive(live["agent"]) and procs.alive(live["helper"]), 1)


def test_R15_T7_on_to_another_session(lab):
    other, two = begin(lab)
    other.line("I am the second")
    lab.wait_agent("turn", count=2, pid=two["agent"]["pid"])
    detach(lab, other)
    terminal, one = begin(lab)
    pid = terminal.process.pid
    terminal.send(b"\x1c")
    in_list(terminal)
    from cfab_cli.sessionlib import listing

    order = [each["id"] for each in listing.running(lab.places).entries]
    terminal.send("\x1b[H" + "\x1b[B" * order.index(two["id"]))
    terminal.send("\r")
    terminal.wait_text("I am the second")
    terminal.line("go on")
    lab.wait_agent("turn", count=3, pid=two["agent"]["pid"])
    assert terminal.process.pid == pid and terminal.process.poll() is None and not terminal.screen.second
    assert procs.alive(one["agent"])


def configure(lab, *args):
    return lab.cfab("sessions", "config", *args)


@pytest.mark.parametrize("key", KEYS)
def test_R15_T8_each_allowed_key(lab, key):
    assert set(KEYS) == set(typed.LEAVE_KEYS) - {"none"}
    assert configure(lab, "--leave-key", key).returncode == 0
    terminal, live = begin(lab)
    if key != "ctrl+\\":
        terminal.send(b"\x1c")
        wait_for(lambda: received(lab, live).endswith(b"\x1c"))
    terminal.send(KEYS[key])
    in_list(terminal)


def test_R15_T9_no_key(lab):
    assert configure(lab, "--leave-key", "none").returncode == 0
    terminal, live = begin(lab)
    second = open_it(lab, live)
    second.wait_text("[100x30]")
    assert b"leaves it running" not in second.output
    second.send(b"\x1c")
    wait_for(lambda: received(lab, live).endswith(b"\x1c"))
    assert second.process.poll() is None and not second.screen.second


def test_R15_T10_other_keys(session_lab):
    configure(session_lab, "--leave-key", "ctrl+]")
    for key in ("ctrl+c", "ctrl+z", "f13", "x", ""):
        done = configure(session_lab, "--leave-key", key)
        assert (done.returncode, done.stdout) == (1, "") and "ctrl+]" in done.stderr and "agents use" in done.stderr
        assert len(done.stderr.splitlines()) == 1
    assert json.loads(Path(session_lab.places.settings).read_text())["leave_key"] == "ctrl+]"


def test_R15_T11_from_then_on(lab):
    first, live = begin(lab)
    configure(lab, "--leave-key", "f5")
    second = open_it(lab, live)
    second.wait_text("[100x30]")
    first.send(b"\x1c")
    in_list(first)
    second.send(KEYS["f5"])
    in_list(second)


def test_R15_T12_the_key_is_shown(lab):
    configure(lab, "--leave-key", "ctrl+]")
    first, live = begin(lab)
    detach(lab, first)
    second = open_it(lab, live)
    second.wait_text("[100x30]")
    assert b"Ctrl+] leaves it running" in second.output
    second.send(KEYS["ctrl+]"])
    in_list(second)
    second.wait_text("Ctrl+] in a session")
    assert b"Ctrl+\\" not in second.output


def test_R15_T13_the_settings_file(session_lab):
    path = Path(session_lab.places.settings)
    path.parent.mkdir(parents=True)
    path.parent.chmod(0o775)
    path.write_text('{"future": 1}')
    path.chmod(0o644)
    assert configure(session_lab, "--leave-key", "f5").returncode == 0
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
    assert json.loads(path.read_text()) == {"future": 1, "leave_key": "f5"}


def test_R15_T14_a_broken_settings_file(lab):
    path = Path(lab.places.settings)
    path.parent.mkdir(parents=True)
    path.write_text("{broken")
    terminal, _live = begin(lab)
    terminal.send(b"\x1c")
    in_list(terminal)


def test_R15_T15_json(session_lab):
    done = configure(session_lab, "--leave-key", "f5", "--json")
    answer = json.loads(done.stdout)
    assert (done.returncode, done.stderr, answer["ok"], answer["verb"]) == (0, "", True, "sessions config")
    assert answer["post_cascade"]["leave_key"] == "f5"
    assert re.search("F5 leaves", configure(session_lab).stdout)
