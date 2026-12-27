"""What ends a session, what does not, and what its record says afterwards."""

from __future__ import annotations

import json
import os
import signal
import time
from pathlib import Path

import pytest

from cfab_cli.sessionlib import procs, records
from tests.session_lab import PYTHON, QUICK_END, SESSIONS_DIR, stays, wait_for


@pytest.fixture
def lab(session_lab):
    session_lab.install_agents()
    session_lab.deploy_hooks()
    return session_lab


def registered(lab, windows=1, **options):
    held = lab.hold(**options)
    held.say("/cfab-planner")
    others = [held.window() for _ in range(windows - 1)]
    for each in others:
        each.message("welcome")
    lab.wait_record(lambda record: record["windows"]["open"] == windows)
    return (held, *others)


def record_file(lab, session_id):
    return Path(lab.places.records, session_id + ".json")


def end_of(lab):
    record, = lab.records()
    assert record["status"]["state"] == "ended" and record["windows"]["open"] == 0
    return {key: value for key, value in record["ended"].items() if key != "at"}


def ended(how, cause, code=None, name=None):
    return {"how": how, "cause": cause, "exit_code": code, "signal": name}


def test_R18_T1_the_agent_exits_with_0(lab):
    held, second = registered(lab, windows=2)
    held.first.type("/exit\r")
    for window in (held.first, second):
        window.wait_output("bye")
        assert window.message("exit")["code"] == 0
        window.wait_end()
    held.wait_gone()
    assert end_of(lab) == ended("ended", "exit", 0)


def started(lab):
    """A registered session on a real launcher and a real terminal."""
    terminal = lab.start("claude")
    lab.wait_agent("ready")
    terminal.line("/cfab-planner")
    lab.wait_agent("turn")
    lab.wait_record(lambda record: record["windows"]["open"] == 1)
    return terminal, lab.sessions()[0]


def test_R18_T2_the_agent_exits_with_another_code(lab):
    terminal, live = started(lab)
    terminal.line("crash 7")
    assert terminal.wait_exit() == 7
    wait_for(lambda: not procs.alive(live["helper"]))
    assert end_of(lab) == ended("unexpected", "crash", 7)


def test_R18_T3_a_signal_nobody_asked_for(lab):
    terminal, live = started(lab)
    assert procs.signal_exact(live["agent"], signal.SIGKILL)
    assert terminal.wait_exit() == 137
    wait_for(lambda: not procs.alive(live["helper"]))
    found = end_of(lab)
    assert (found["how"], found["cause"], found["signal"]) == ("unexpected", "signal", "SIGKILL")


@pytest.mark.parametrize("code, expected", [(0, ended("ended", "exit", 0)), (7, ended("unexpected", "crash", 7))])
def test_R18_T4_an_end_with_no_window(lab, code, expected):
    held, = registered(lab)
    held.first.type(f"run sleep 0.5\rcrash {code}\r" if code else "run sleep 0.5\r/exit\r")
    lab.wait_agent("line", count=2, pid=held.pid)
    held.first.close()
    held.wait_gone()
    assert end_of(lab) == expected


def test_R18_T5_a_registered_session_goes_on(lab):
    held, second = registered(lab, windows=2, runtime=lab.runtime_copy(**QUICK_END))
    held.first.close()
    second.close()
    lab.wait_record(lambda record: record["windows"]["open"] == 0)
    stays(lambda: held.alive("agent") and held.alive("helper"), 1)
    assert lab.records()[0]["ended"] is None


def test_R18_T6_registering_just_before_the_last_window_closes(lab):
    lab.install_cfab()
    lab.make_store()
    held = lab.hold()
    assert lab.records() == []
    lab.ran(held, "cfab list epics")
    held.first.close()
    lab.wait_record(lambda record: record["windows"]["open"] == 0)
    assert held.info()["status"]["state"] == "idle"
    assert held.alive("agent") and not lab.agent_log(held.pid, "exit", "hung up")


def test_R18_T7_it_survives_its_launcher_and_terminal(lab):
    terminal, live = started(lab)
    assert procs.signal_exact(procs.identity(terminal.process.pid), signal.SIGKILL)
    terminal.close()
    lab.wait_record(lambda record: record["windows"]["open"] == 0)
    from tests.session_lab import Client

    window = Client(live["helper"]["socket"]).hello()
    lab.clients.append(window)
    assert window.message("welcome")
    assert procs.alive(live["agent"]) and procs.alive(live["helper"])


@pytest.mark.parametrize("number", [signal.SIGTERM, signal.SIGHUP])
def test_R18_T8_a_shutdown_is_written_at_once(lab, number):
    # An agent that does not end when asked keeps the helper there for its five seconds.
    lab.configure_agents(ignore=["SIGTERM"])
    held, = registered(lab)
    held.signal("helper", number)
    lab.wait_record(lambda record: record["ended"], limit=2)
    assert held.alive("helper")
    found = end_of(lab)
    assert (found["how"], found["cause"]) == ("unexpected", "computer_stopped")
    assert held.first.message("exit")["how"] == "unexpected"
    held.wait_gone()
    found = end_of(lab)
    assert (found["how"], found["cause"]) == ("unexpected", "computer_stopped")


def killed(lab):
    held, = registered(lab)
    held.first.quiet()
    held.signal("helper", signal.SIGKILL)
    held.wait_gone()
    return held


def test_R18_T9_a_killed_helper(lab):
    held = killed(lab)
    assert lab.records()[0]["ended"] is None
    assert lab.store_of_records.settle() == [held.id]
    assert end_of(lab) == ended("unexpected", "helper_gone")


def stored(lab, connection="not_connected", *, alive=False, **changes):
    """A record of a process that is gone, or of this one."""
    from cfab_cli.sessionlib import places

    places.prepare(lab.places)
    who = procs.identity(os.getpid())
    if not alive:
        who = {**who, "start": who["start"] + 1}
    helper = {"pid": who["pid"], "start": who["start"], "version": "1", "proto": 1, "socket": "/nothing"}
    record = records.new_record(records.new_id(), {"name": "claude", **who}, "/", connection=connection,
                                helper=helper if connection == "held" else None)
    record.update(changes)
    if "boot" in changes:
        record["agent"]["boot"] = record.pop("boot")
    lab.store_of_records.create(record)
    return record


def test_R18_T10_an_agent_that_is_gone(session_lab):
    stored(session_lab)
    session_lab.store_of_records.settle()
    assert end_of(session_lab) == ended("unexpected", "gone")


def test_R18_T11_before_a_restart(session_lab):
    for connection in ("held", "not_connected"):
        stored(session_lab, connection, alive=True, boot="another")
    assert len(session_lab.store_of_records.settle()) == 2
    assert [record["ended"]["cause"] for record in session_lab.records()] == ["computer_stopped"] * 2


def test_R18_T12_the_others_stay_as_they_are(session_lab):
    done = {"at": "2026-01-01T00:00:00Z", **ended("ended", "exit", 0)}
    made = [stored(session_lab, "held", alive=True), stored(session_lab, ended=done),
            stored(session_lab, record_version=2)]
    files = [record_file(session_lab, each["id"]) for each in made]
    before = [path.read_bytes() for path in files]
    assert session_lab.store_of_records.settle() == []
    assert [path.read_bytes() for path in files] == before


def test_R18_T13_an_end_written_meanwhile(session_lab, monkeypatch):
    stale = stored(session_lab)
    store = session_lab.store_of_records
    update = records.Records.update

    def later(self, session_id, change, wait=0.0):
        update(self, session_id, lambda record: records.mark_ended(record, "ended", "exit", 0), wait)
        return update(self, session_id, change, wait)

    monkeypatch.setattr(records.Records, "update", later)
    store.settle()
    assert store.read(stale["id"])["ended"]["cause"] == "exit"


def test_R18_T14_two_readers_settle_once(session_lab):
    stale = stored(session_lab)
    gate = session_lab.root / "gate"
    code = (f"import sys, os; sys.path.insert(0, {str(SESSIONS_DIR)!r})\n"
            "from cfab_sessions import places, records\n"
            f"while not os.path.exists({str(gate)!r}): pass\n"
            "records.Records(places.resolve(os.environ)).settle()\n")
    readers = [session_lab.popen([PYTHON, "-I", "-S", "-c", code]) for _ in range(2)]
    gate.touch()
    assert [each.wait(timeout=20) for each in readers] == [0, 0]
    record, = session_lab.records()
    assert (record["ended"]["cause"], record["revision"]) == ("gone", stale["revision"] + 1)


def test_R18_T15_a_starting_helper_settles(lab):
    held = killed(lab)
    lab.hold()
    assert lab.store_of_records.read(held.id)["ended"]["cause"] == "helper_gone"


def test_R18_T16_a_locked_record(lab):
    held, = registered(lab)
    held.first.quiet()
    with records.Lock(str(record_file(lab, held.id))[:-5] + ".lock", 5):
        held.first.type("/exit\r")
        lab.wait_agent("exit", pid=held.pid)
        stays(lambda: lab.records()[0]["ended"] is None, 0.5)
    held.wait_gone()
    assert end_of(lab) == ended("ended", "exit", 0)


def test_R18_T17_an_unwritable_record(lab):
    held, = registered(lab)
    held.first.quiet()
    os.chmod(lab.places.records, 0o500)
    try:
        held.first.type("/exit\r")
        assert held.first.message("exit")["code"] == 0
        held.wait_gone(limit=4)
    finally:
        os.chmod(lab.places.records, 0o700)


def test_R18_T18_nothing_ends_by_time(lab):
    flag = lab.root / "later"
    runtime = lab.runtime_copy(helper=(
        "_now, _today = time.monotonic, time.time\n"
        f"_moved = lambda: 30 * 86400 if os.path.exists({str(flag)!r}) else 0\n"
        "time.monotonic = lambda: _now() + _moved()\n"
        "time.time = lambda: _today() + _moved()\n"))
    held, = registered(lab, runtime=runtime)
    held.first.close()
    lab.wait_record(lambda record: record["windows"]["open"] == 0)
    flag.touch()
    assert held.info()["status"]["state"] == "idle"
    # A second question only gets its answer after the loop has gone through its timers.
    assert held.info()["status"]["state"] == "idle"
    assert held.alive("agent") and not lab.agent_log(held.pid, "exit", "told to stop", "hung up")


def test_a_damaged_record_harms_no_session(lab):
    held, = registered(lab)
    path = record_file(lab, held.id)
    held.first.quiet()
    path.write_text(json.dumps({**json.loads(path.read_text()), "windows": 3}))
    held.first.type("hello\r")
    second = held.window()
    second.message("welcome")
    held.info()
    assert held.alive("helper") and held.alive("agent")
    assert "1 record could not be read" in lab.cfab("sessions").stdout
    assert lab.hold().alive("agent")
    assert "record_unreadable" in lab.cfab("doctor").stdout
    held.signal("agent", signal.SIGTERM)
    held.wait_gone()


def test_a_session_in_a_folder_whose_name_is_no_text(lab):
    lab.work = lab.root / os.fsdecode(b"caf\xe9")
    lab.work.mkdir()
    held, = registered(lab)
    for _ in range(2):
        assert "caf" in lab.cfab("sessions", cwd=str(lab.home)).stdout
        assert os.path.exists(held.socket)
    assert json.loads(lab.cfab("sessions", "--json", cwd=str(lab.home)).stdout)["data"][0]["id"] == held.id
    assert lab.cfab("sessions", "end", held.id, "--yes", cwd=str(lab.home)).returncode == 0
    held.wait_gone()


@pytest.mark.parametrize("name, how, cause, code, number", [
    ("claude", "unexpected", "signal", 143, "SIGTERM"), ("agy", "ended", "exit", 0, None)])
def test_R21_a_signal_from_outside_that_the_agent_obeys(lab, name, how, cause, code, number):
    held, = registered(lab, name=name)
    held.signal("agent", signal.SIGTERM)
    held.wait_gone()
    assert end_of(lab) == ended(how, cause, code, number)
