"""Ending a session on request: the question before it, the end, and what it never touches."""

from __future__ import annotations

import json
import os
import re
import signal
import subprocess
import threading
import time
from pathlib import Path

import pytest

from cfab_cli.sessionlib import ending, places, procs, records, wire
from cfab_cli.sessionlib import live as live_mod
from tests.session_lab import FAKE_AGENTS, stays, wait_for
from tests.test_sessions_r4_wire import stored_frames
from tests.test_sessions_r11_unconnected import SENTENCE, unconnected
from tests.test_sessions_r12_list import chosen, listed, put
from tests.test_sessions_r13_open import begin, open_it

RUN = "3f9a1c0b-1111-4222-8333-444455556666"


@pytest.fixture
def lab(session_lab):
    session_lab.install_agents()
    session_lab.deploy_hooks()
    session_lab.install_cfab()
    return session_lab


def hold(lab, program="claude"):
    held = lab.hold(program)
    held.say("/cfab-planner")
    lab.wait_record(lambda record: record["id"] == held.id) if len(lab.records()) == 1 else None
    return held


def end(lab, *names, answer=None):
    """Run the command on a terminal, and answer its question."""
    terminal = lab.terminal(lab.bin / "cfab", "sessions", "end", *names)
    if answer is not None:
        terminal.wait_text("Type y to end")
        terminal.send(answer)
    return terminal


def record_of(lab, session_id):
    return lab.store_of_records.read(session_id)


def stopped(lab, pid):
    return lab.agent_log(pid, "told to stop")


def test_R19_T1_a_yes(lab):
    window, live = begin(lab)
    terminal = end(lab, live["id"], answer="yes\r")
    assert terminal.wait_exit() == 0
    assert f"ended  {live['id']}" in terminal.screen.text()
    assert window.wait_exit() == 143 and "bye" in window.screen.text()
    assert stopped(lab, live["agent"]["pid"])
    record = record_of(lab, live["id"])
    assert record["status"]["state"] == "ended"
    assert (record["ended"]["how"], record["ended"]["cause"]) == ("ended", "end")


@pytest.mark.parametrize("program, code", [("claude", 143), ("agy", 0)])
def test_R19_T2_the_code_makes_no_crash(lab, program, code):
    held = hold(lab, program)
    assert lab.cfab("sessions", "end", held.id, "--yes").returncode == 0
    ended = record_of(lab, held.id)["ended"]
    assert (ended["how"], ended["cause"], ended["exit_code"]) == ("ended", "end", code)


@pytest.mark.parametrize("answer", ["no\r", "\r", "\x04"])
def test_R19_T3_a_no(lab, answer):
    held = hold(lab)
    held.first.quiet()
    before = Path(lab.places.records, held.id + ".json").read_bytes()
    assert end(lab, held.id, answer=answer).wait_exit() == 1
    assert not stopped(lab, held.pid) and held.alive("agent") and held.alive("helper")
    assert Path(lab.places.records, held.id + ".json").read_bytes() == before


def test_R19_T4_without_a_terminal(lab):
    held = hold(lab)
    done = lab.cfab("sessions", "end", held.id, stdin=subprocess.DEVNULL)
    assert (done.returncode, done.stdout) == (1, "") and "--yes" in done.stderr and len(done.stderr.splitlines()) == 1
    assert not stopped(lab, held.pid) and held.alive("agent")


def test_R19_T5_what_each_is_doing(session_lab):
    entries = [put(session_lab, "planner: a", "waiting", kind="permission"), put(session_lab, "planner: b", "working"),
               put(session_lab, "planner: c")]
    for entry in entries:
        entry["agent"]["pid"] = None
    lines = ending.question(entries, str(session_lab.store))
    assert lines == ["End these 3 sessions?", "  planner: a, waiting for permission", "  planner: b, working",
                     "    Subagents inside the agent cannot be seen from here.", "  planner: c"]


def test_R19_T6_one_question(lab):
    several = [hold(lab) for _ in range(3)]
    terminal = end(lab, *(held.id for held in several), answer="y\r")
    assert terminal.wait_exit() == 0
    assert terminal.output.count(b"Type y to end") == 1
    assert all(record_of(lab, held.id)["ended"]["cause"] == "end" for held in several)


def factory_run(lab, run_id=RUN, status="running", phase="executing", **more):
    folder = lab.store / "factory" / "runs" / run_id
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "run-state.json"
    path.write_text(json.dumps({"run_id": run_id, "status": status, "phase": phase, "epic_slug": "store-ops",
                                "feature_slug": "stock-alerts", **more}))
    return path


def asked(lab, record):
    return "\n".join(ending.question([record], str(lab.store)))


LINE = (f"factory run 3f9a1c0b of stock-alerts (executing) is still going. It is not cancelled; continue it later "
        f"with /cfab-factory resume {RUN}.")


def test_R19_T7_a_run_that_names_the_session(session_lab):
    record = put(session_lab)
    factory_run(session_lab, session={"id": record["id"], "agent": "claude", "conversation_id": "c-1"})
    assert LINE in asked(session_lab, record).split("\n    ")


def test_a_run_that_names_the_conversation(session_lab):
    record = put(session_lab, conversation={"id": "c-2", "earlier": ["c-1"]})
    factory_run(session_lab, session={"agent": "claude", "conversation_id": "c-1"})
    assert LINE in asked(session_lab, record)
    factory_run(session_lab, session={"agent": "agy", "conversation_id": "c-1"})
    assert "factory run" not in asked(session_lab, record)


def test_R19_T8_a_run_the_link_names(session_lab):
    record = put(session_lab, link={"kind": "run", "run_id": RUN, "store": str(session_lab.store)})
    factory_run(session_lab, paused=True)
    assert LINE in asked(session_lab, record)


def test_R19_T9_other_runs(session_lab):
    record = put(session_lab)
    factory_run(session_lab, status="completed", session={"id": record["id"]})
    factory_run(session_lab, "aaaaaaaa-1", session={"id": "0" * 16})
    factory_run(session_lab, "bbbbbbbb-1")
    assert "factory run" not in asked(session_lab, record)


def test_R19_T10_a_run_is_never_changed(lab):
    held = hold(lab)
    path = factory_run(lab, session={"id": held.id})
    before = path.read_bytes()
    assert lab.cfab("sessions", "end", held.id, "--yes").returncode == 0
    assert path.read_bytes() == before and json.loads(before)["status"] == "running"


def test_R19_T11_an_unreadable_run(lab):
    held = hold(lab)
    factory_run(lab, session={"id": held.id})
    (lab.store / "factory/runs/broken").mkdir()
    (lab.store / "factory/runs/broken/run-state.json").write_text("{broken")
    (lab.store / "factory/runs/empty").mkdir()
    terminal = end(lab, held.id, answer="y\r")
    assert terminal.wait_exit() == 0
    assert "factory run 3f9a1c0b of stock-alerts" in terminal.screen.text()
    assert terminal.screen.text().count("factory run") == 1 and record_of(lab, held.id)["ended"]


def test_R19_T12_programs_by_name_only(lab):
    held = hold(lab)
    held.first.type("later 0 run sh -c 'sleep 600; :' MARKER\r")
    wait_for(lambda: "sleep" in procs.programs_below(held.pid))
    # The fake agent itself waits for this program, so only the question is looked at.
    text = asked(lab, record_of(lab, held.id))
    assert re.search(r"Still running in it: .*\bsleep\b", text) and "MARKER" not in text and "600" not in text
    for pid in procs._trees([held.pid])[0]:
        if procs.program_name(pid) == "sleep":
            procs.signal_exact(procs.identity(pid), signal.SIGTERM)


def test_R19_T13_forced(lab):
    lab.configure_agents(ignore=["SIGTERM"])
    held = hold(lab)
    child = lab.ran(held, "sleep 600 >/dev/null 2>&1 & echo $!")["out"].strip()
    who = procs.identity(int(child))
    begun = time.monotonic()
    done = {}
    thread = threading.Thread(target=lambda: done.update(it=lab.cfab("sessions", "end", held.id, "--yes")))
    thread.start()
    stays(lambda: held.alive("agent") and procs.alive(who), 4.5)
    wait_for(lambda: not held.alive("agent") and not procs.alive(who), 4)
    assert 5 <= time.monotonic() - begun < 8
    thread.join()
    assert done["it"].returncode == 0 and done["it"].stdout.startswith("forced  ")
    assert record_of(lab, held.id)["ended"]["cause"] == "end"


def test_R19_T14_a_helper_that_does_not_answer(lab):
    held = hold(lab)
    held.first.quiet()
    held.signal("helper", signal.SIGSTOP)
    begun = time.monotonic()
    try:
        done = lab.cfab("sessions", "end", held.id, "--yes")
        took = time.monotonic() - begun
        assert done.returncode == 0 and 2 <= took < 4
        assert stopped(lab, held.pid) and not held.alive("agent")
        assert (record_of(lab, held.id)["ended"]["how"], record_of(lab, held.id)["ended"]["cause"]) == ("ended", "end")
    finally:
        held.signal("helper", signal.SIGCONT)
    held.wait_gone()
    ended = record_of(lab, held.id)["ended"]
    assert (ended["how"], ended["cause"]) == ("ended", "end")


def test_R19_T15_a_reused_process_id(session_lab):
    stand_in = session_lab.popen(["sleep", "60"])
    record = put(session_lab, "planner: a")
    start = procs.start_time(stand_in.pid)
    session_lab.store_of_records.update(record["id"], lambda each: each["agent"].update(
        pid=stand_in.pid, start=start - 1))
    done = session_lab.cfab("sessions", "end", record["id"], "--yes")
    assert done.returncode == 1 and "was not ended by this command" in done.stderr
    assert stand_in.poll() is None
    stand_in.terminate()
    assert stand_in.wait() == -signal.SIGTERM


def test_R19_T16_checked_again_before_the_forced_signal(session_lab, monkeypatch):
    record = put(session_lab, "planner: a")
    monkeypatch.setattr(ending, "KILL_WAIT", 0.3)
    sent = []
    here = {"start": record["agent"]["start"]}
    real = procs.read_stat
    monkeypatch.setattr(procs, "read_stat", lambda pid: real(pid)._replace(start=here["start"])
                        if pid == record["agent"]["pid"] and real(pid) else real(pid))

    def kill(pid, number):
        sent.append(number)
        # The next look at the process is the one just before the forced signal.
        here["start"] += 5

    monkeypatch.setattr(os, "kill", kill)
    monkeypatch.setattr(os, "killpg", kill)
    monkeypatch.setattr(ending, "_wait", lambda probe, seconds: False if seconds == 0.3 else probe())
    ending._end_directly(session_lab.store_of_records, record)
    assert sent == [signal.SIGTERM]


def test_R19_T17_without_the_helper(lab):
    agent = unconnected(lab)
    done = lab.cfab("sessions", "end", "3f9a1c0b7d2e4f68", "--yes")
    assert (done.returncode, done.stdout, done.stderr) == (1, "", SENTENCE + "\n")
    assert agent.process.poll() is None and not stopped(lab, agent.process.pid)


def test_R19_T18_one_failure(lab):
    held = hold(lab)
    unconnected(lab)
    done = lab.cfab("sessions", "end", "3f9a1c0b7d2e4f68", held.id, "--yes", "--json")
    answer = json.loads(done.stdout)
    listed = {each["id"]: each for each in answer["error"]["details"]["sessions"]}
    assert done.returncode != 0 and not answer["ok"]
    assert listed[held.id]["how"] == "ended"
    assert (listed["3f9a1c0b7d2e4f68"]["how"], listed["3f9a1c0b7d2e4f68"]["reason"]) == ("failed", SENTENCE)
    assert record_of(lab, held.id)["ended"]["cause"] == "end"


def test_a_result_with_json(lab):
    held = hold(lab)
    answer = json.loads(lab.cfab("sessions", "end", held.id, "--yes", "--json").stdout)
    assert answer["ok"] and answer["post_cascade"]["statuses"] == {held.id: "ended"}


def test_R19_T19_a_name_that_fits_several(session_lab):
    both = [put(session_lab, f"planner: {name}") for name in "ab"]
    done = session_lab.cfab("sessions", "end", "planner", "--yes")
    assert done.returncode == 1 and all(each["id"] in done.stdout for each in both)
    assert all(each["ended"] is None for each in session_lab.records())


def test_R19_T20_in_the_list(lab):
    several = {held.id: held for held in (hold(lab) for _ in range(3))}
    terminal = listed(lab)
    from cfab_cli.sessionlib import listing

    order = [each["id"] for each in listing.running(lab.places).entries]
    terminal.send("\t\x1b[B\t\x18")
    terminal.wait_text("End these 2 sessions?")
    terminal.send("y")
    terminal.wait_text("Ended ")
    assert [bool(record_of(lab, each)["ended"]) for each in order] == [True, True, False]
    terminal.wait(lambda each: "Sessions (1)" in each.screen.text() and chosen(each))
    terminal.send("\x18")
    terminal.wait_text("End this session?")
    terminal.send("n")
    terminal.wait_text("Sessions (1)")
    assert several[order[2]].alive("agent") and record_of(lab, order[2])["ended"] is None


def test_ending_an_unconnected_session_from_the_list(lab):
    unconnected(lab)
    terminal = listed(lab)
    terminal.send("\x18")
    terminal.wait_text("without the helper")
    stays(lambda: "End this" not in terminal.screen.text())


def test_R19_T21_every_window_shows_the_end(lab):
    first, live = begin(lab, "agy")
    second = open_it(lab, live)
    second.wait_text("[100x30]")
    assert lab.cfab("sessions", "end", live["id"], "--yes").returncode == 0
    for window in (first, second):
        assert window.wait_exit() == 0 and "bye" in window.screen.text()
        assert window.left_on() == set() and window.settings_restored()


def test_R19_T22_the_stored_conversation(lab):
    held = hold(lab)
    control = held.control()
    asked_, answered = [each for each in stored_frames("control") if json.loads(each["payload"])["t"] in
                        ("end", "ending")]
    control.send(asked_["type"], asked_["payload"].encode())
    assert set(json.loads(answered["payload"])) <= set(control.message("ending"))
    held.first.wait_end()
    control.wait_end()
    wanted = next(json.loads(each["payload"]) for each in stored_frames("window")
                  if each["type"] == "J" and json.loads(each["payload"])["t"] == "exit")
    assert set(wanted) <= set(held.first.named("exit")[0])
    kinds = [name for name, _payload in held.first.frames]
    assert kinds.index("O") < len(kinds) and held.first.messages[-1]["t"] == "exit"


class OldHelper(threading.Thread):
    """A helper of another version that answers with the stored conversation and offers nothing more."""

    def __init__(self, lab, agent):
        super().__init__(daemon=True)
        self.lab, self.agent = lab, agent
        self.id = records.new_id()
        here = lab.places
        places.prepare(here)
        me = procs.identity(os.getpid())
        self.helper = {"pid": me["pid"], "start": me["start"], "version": "0.0.1-old", "proto": 1,
                       "socket": here.socket(self.id)}
        self.server = wire.listen(self.helper["socket"])
        self.server.setblocking(True)
        live = live_mod.make_live(self.id, {"name": "claude", **agent}, self.helper, str(lab.work),
                                  state_dir=here.state, store=str(lab.store), start_options=None,
                                  started_at=records.timestamp())
        live_mod.write_live(here, live)
        lab.store_of_records.create({**records.from_live(live), "name": "planner: old"})
        self.typed, self.said, self.windows = b"", [], []
        self.start()

    def run(self):
        while True:
            try:
                connection, _address = self.server.accept()
            except OSError:
                return
            threading.Thread(target=self.serve, args=(connection,), daemon=True).start()

    def stored(self, party, name):
        for each in stored_frames(party):
            if each["from"] == "helper" and each["type"] == "J" and json.loads(each["payload"])["t"] == name:
                return wire.frame("J", each["payload"].encode())
        raise AssertionError(name)

    def serve(self, connection):
        decoder = wire.Decoder()
        while data := connection.recv(65536):
            for kind, payload in decoder.feed(data):
                if kind == "K":
                    self.typed += payload
                    connection.sendall(wire.frame("O", b"echo:" + payload))
                if kind != "J":
                    continue
                message = json.loads(payload)
                self.said.append(message["t"])
                if message["t"] == "hello":
                    welcome = json.loads(self.stored("window", "welcome")[5:])
                    welcome.update(session=self.id, version="0.0.1-old", features=[], cols=100, rows=30)
                    connection.sendall(wire.frame("J", json.dumps(welcome).encode()))
                    if message["role"] == "drive":
                        self.windows.append(connection)
                        connection.sendall(wire.frame("O", b"the old picture\r\n"))
                elif message["t"] == "end":
                    connection.sendall(self.stored("control", "ending"))
                    procs.signal_exact(self.agent, signal.SIGTERM)
                    self.lab.store_of_records.update(self.id, lambda record: records.mark_ended(
                        record, "ended", "end", 0), 1)
                    for each in self.windows:
                        each.sendall(self.stored("window", "exit"))


def test_R19_T23_a_session_of_an_older_version(lab):
    stand_in = lab.popen(["sleep", "60"])
    old = OldHelper(lab, procs.identity(stand_in.pid))
    try:
        assert "planner: old" in lab.cfab("sessions").stdout
        window = open_it(lab, {"id": old.id})
        window.wait_text("the old picture")
        window.send("hi")
        window.wait_text("echo:")
        wait_for(lambda: old.typed == b"hi")
        done = lab.cfab("sessions", "end", old.id, "--yes")
        assert (done.returncode, done.stderr) == (0, "") and stand_in.wait(5) == -signal.SIGTERM
        stored = next(json.loads(each["payload"]) for each in stored_frames("window")
                      if each["type"] == "J" and json.loads(each["payload"])["t"] == "exit")
        assert window.wait_exit() == (stored["code"] or 0) and window.settings_restored()
    finally:
        old.server.close()
        Path(lab.places.live, old.id + ".json").unlink(missing_ok=True)


def test_R19_what_the_agent_left_has_its_five_seconds(lab):
    held = hold(lab)
    held.first.type("run nohup sleep 60 >/dev/null 2>&1 & echo $!\r")
    child = procs.identity(int(lab.wait_agent("ran", pid=held.pid)["out"]))
    begun = time.monotonic()
    assert lab.cfab("sessions", "end", held.id, "--yes").returncode == 0
    held.wait_gone("agent", limit=2)
    assert procs.alive(child) and not os.path.exists(held.socket)
    held.wait_gone()
    assert not procs.alive(child) and 4.8 < time.monotonic() - begun < 6.5


def test_R19_only_the_agent_is_asked_to_stop(lab):
    held = hold(lab)
    note = lab.root / "told"
    held.first.type(f"run sh -c 'trap \"echo TERM >> {note}\" TERM; while :; do sleep 0.1; done' >/dev/null 2>&1 & echo $!\r")
    lab.wait_agent("ran", pid=held.pid)
    assert lab.cfab("sessions", "end", held.id, "--yes").returncode == 0
    held.wait_gone()
    assert not note.exists()


@pytest.fixture
def wrapped(session_lab):
    """The lab with a script in the agent's place that runs the agent and waits for it."""
    real = session_lab.root / "real"
    real.mkdir()
    (real / "claude").symlink_to(FAKE_AGENTS / "claude")
    session_lab.stub("claude", f'"{real}/claude" "$@"')
    session_lab.deploy_hooks()
    session_lab.install_cfab()
    return session_lab


@pytest.mark.parametrize("helper", [True, False])
def test_R19_an_agent_below_a_wrapper_is_asked_to_stop(wrapped, helper):
    held = wrapped.begin("claude")
    held.first = held.window()
    wrapped.wait_agent("ready")
    agent = procs.identity(wrapped.agent_pids()[-1])
    held.first.type("/cfab-planner\r")
    wrapped.wait_record()
    assert agent["pid"] != held.pid
    if helper:
        assert wrapped.cfab("sessions", "end", held.id, "--yes").returncode == 0
    else:
        ending._end_directly(wrapped.store_of_records, wrapped.records()[0])
    wait_for(lambda: not procs.alive(agent), 2)
    assert wrapped.agent_log(agent["pid"], "told to stop")


def test_R19_a_program_that_is_no_known_agent_is_asked_as_a_group(session_lab):
    note = session_lab.root / "told"
    session_lab.stub("claude", f"sh -c 'trap \"echo TERM >> {note}; exit\" TERM; echo up; while :; do sleep 0.1; done'")
    held = session_lab.begin("claude")
    held.first = held.window()
    held.first.wait_output("up")
    held.control().say("end", by="cli")
    held.wait_gone(limit=3)
    assert note.read_text() == "TERM\n"
