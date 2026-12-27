"""Sessions that run without a helper: refused with the way to connect them, listed as what they are, and their end."""

from __future__ import annotations

import json
import os
import signal
from pathlib import Path

import pytest

from cfab_cli.sessionlib import procs, records
from tests.session_lab import PYTHON, SESSIONS_DIR, wait_for
from tests.test_sessions_r6_register import direct, event, hook
from tests.test_sessions_r12_list import chosen, listed, put
from tests.test_sessions_r18_end import stored

ID = "3f9a1c0b7d2e4f68"
SENTENCE = ("planner: stock-alerts was started without the helper, so it cannot be opened from here. Leave it with "
            f"/exit, then open it again with: cfab sessions open {ID}")


@pytest.fixture
def lab(session_lab):
    session_lab.install_agents()
    session_lab.deploy_hooks()
    return session_lab


def unconnected(lab, session_id=ID):
    """An agent that runs by itself, with a record of a known name and ID."""
    terminal = direct(lab)
    who = procs.identity(terminal.process.pid)
    from cfab_cli.sessionlib import live, places

    places.prepare(lab.places)
    record = records.new_record(session_id, {"name": "claude", **who}, "/work", connection="not_connected")
    record.update(type="planner", name="planner: stock-alerts")
    lab.store_of_records.create(record)
    live.write_index(lab.places, who, session_id)
    return terminal


def test_R11_T1_R11_T2_it_cannot_be_opened(lab):
    agent = unconnected(lab)
    before = Path(lab.places.records, ID + ".json").read_bytes()
    lab.install_cfab()
    errors = lab.root / "errors"
    terminal = lab.terminal("/bin/sh", "-c", f'exec "{lab.bin}/cfab" sessions open 3f9a 2>"{errors}"')
    assert terminal.wait_exit() == 1
    assert errors.read_text() == SENTENCE + "\n"
    assert Path(lab.places.records, ID + ".json").read_bytes() == before
    assert agent.process.poll() is None and not lab.agent_log(agent.process.pid, "told to stop", "hung up")
    assert lab.sessions() == [] and len(lab.agent_pids()) == 1


def test_R11_T3_the_list_says_so(lab):
    unconnected(lab)
    line, = lab.cfab("sessions").stdout.splitlines()
    assert line.startswith(ID) and "not connected" in line
    assert "not connected" in chosen(listed(lab))
    found, = json.loads(lab.cfab("sessions", "--json").stdout)["data"]
    assert (found["connection"], found["status"]["state"], found["reason"]) == ("not_connected", "unknown", SENTENCE)


def shown(terminal):
    return " ".join(" ".join(terminal.screen.lines()).split())


def test_R11_T4_R11_T5_the_chosen_row_explains(lab):
    unconnected(lab)
    put(lab, "planner: held")
    terminal = listed(lab)
    assert chosen(terminal).startswith("> planner: held") and "without the helper" not in shown(terminal)
    terminal.send("\x1b[B")
    terminal.wait(lambda each: SENTENCE in shown(each))
    terminal.send("\r")
    # The next key is only read after the Enter, so its effect shows that the list is still there.
    terminal.send("\t")
    terminal.wait(lambda each: chosen(each).startswith(">*planner: stock-alerts") and SENTENCE in shown(each))
    terminal.send("\x1b[A")
    terminal.wait(lambda each: "without the helper" not in shown(each))


def test_R11_T6_the_helper_is_off(session_lab):
    put(session_lab)
    off = Path(session_lab.places.off)
    off.parent.mkdir(parents=True)
    assert "sessions on" not in session_lab.cfab("sessions").stdout
    off.touch()
    lines = session_lab.cfab("sessions").stdout.splitlines()
    assert len(lines) == 2 and "helper is off" in lines[-1] and "cfab sessions on" in lines[-1]


@pytest.mark.parametrize("record, off", [
    (None, True), ({"components": {}}, True), ({"components": {"sessions": {"status": "skipped"}}}, True),
    ({"components": {"sessions": {"status": "deployed", "startup_line": {"answer": "no"}}}}, True),
    ({"components": {"sessions": {"status": "deployed", "startup_line": {"file": "/x"}}}}, False), ("broken", False)])
def test_R11_the_helper_was_never_turned_on(session_lab, record, off):
    if record is None:
        session_lab.setup_record.unlink()
    else:
        session_lab.setup_record.write_text(json.dumps(record))
    assert ("cfab sessions on" in session_lab.cfab("sessions").stdout) is off
    assert "cfab sessions on" not in session_lab.cfab("sessions", "--json").stdout


@pytest.mark.parametrize("reason", ["prompt_input_exit", "logout", "other"])
def test_R11_T7_an_end(lab, reason):
    agent = unconnected(lab)
    hook(lab, agent.process.pid, agent.send, event("SessionEnd", "c-1", reason=reason), "claude")
    record, = lab.records()
    assert (record["status"]["state"], record["ended"]["how"]) == ("ended", "ended")


@pytest.mark.parametrize("reason", ["clear", "resume"])
def test_R11_T8_no_end(lab, reason):
    agent = unconnected(lab)
    hook(lab, agent.process.pid, agent.send, event("SessionEnd", "c-1", reason=reason), "claude")
    assert lab.records()[0]["ended"] is None


def test_R11_T9_an_end_taken_back(lab):
    agent = unconnected(lab)
    hook(lab, agent.process.pid, agent.send, event("SessionEnd", "c-1", reason="other"), "claude")
    assert lab.records()[0]["ended"]
    agent.line("hello")
    lab.wait_agent("turn", pid=agent.process.pid)
    record, = lab.records()
    assert (record["ended"], record["status"]["state"]) == (None, "unknown")
    assert "not connected" in lab.cfab("sessions").stdout


def test_R11_T10_not_for_a_held_session(lab):
    held = lab.hold()
    held.say("/cfab-planner")
    hook(lab, held.pid, held.first.type, event("SessionEnd", "c-1", reason="other"), "claude")
    held.first.quiet()
    assert lab.records()[0]["ended"] is None and held.alive("agent")


def test_R11_T11_an_agent_that_is_gone(lab):
    agent = direct(lab, "agy")
    agent.line("/cfab-planner")
    lab.wait_agent("turn", pid=agent.process.pid)
    assert len(json.loads(lab.cfab("sessions", "--json").stdout)["data"]) == 1
    os.kill(agent.process.pid, signal.SIGKILL)
    agent.wait_exit()
    assert lab.cfab("sessions").stdout == "No sessions.\n"
    ended = lab.records()[0]["ended"]
    assert (ended["how"], ended["cause"]) == ("unexpected", "gone")


def test_the_runtimes_own_entry_refuses_too(session_lab):
    record = stored(session_lab, name="planner: x", alive=True)
    terminal = session_lab.terminal(PYTHON, "-I", "-S", SESSIONS_DIR / "run.py", "open", record["id"], cols=300)
    assert terminal.wait_exit() == 1 and "without the helper" in terminal.screen.text()
    wait_for(terminal.settings_restored)
