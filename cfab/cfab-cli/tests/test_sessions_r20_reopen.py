"""Starting an ended session again, what is refused before anything is written, and the list of ended ones."""

from __future__ import annotations

import json
import os
import signal
from pathlib import Path

import pytest

from cfab_cli.sessionlib import live as live_mod
from cfab_cli.sessionlib import listing, places, procs, records
from tests.session_lab import PYTHON, SESSIONS_DIR, stays, wait_for
from tests.test_sessions_r6_register import direct, known
from tests.test_sessions_r11_unconnected import unconnected
from tests.test_sessions_r12_list import entry, listed
from tests.test_sessions_r13_open import begin, open_it
from tests.test_sessions_r18_end import stored

CONVERSATION = "0d9b2c4e-1f3a-4b5c-8d7e-9f0a1b2c3d4e"


@pytest.fixture
def lab(session_lab):
    session_lab.install_agents()
    session_lab.deploy_hooks()
    session_lab.install_cfab()
    return session_lab


def ended(at="2026-01-01T10:00:00Z", how="ended", cause="exit", code=0, number=None):
    return {"at": at, "how": how, "cause": cause, "exit_code": code, "signal": number}


def an_ended(lab, name="planner: stock-alerts", conversation="c-1", lines=("you: hello", "answer 1: olleh"), end=None,
             connection="held", folder=None, **changes):
    """The record of an ended session, with a conversation its agent finds."""
    if lines is not None:
        known(lab, conversation)
        (lab.home / f"fake-conversations/claude/{conversation}.json").write_text(json.dumps(list(lines)))
    return stored(lab, connection, name=name, conversation={"id": conversation, "earlier": []},
                  folder=str(folder or lab.work), ended=end or ended(), **changes)


def raw(lab, record):
    return Path(lab.places.records, record["id"] + ".json").read_bytes()


def reopened(lab, record, **options):
    terminal = open_it(lab, record, **options)
    ready = lab.wait_agent("ready")
    return terminal, ready


def argv_of(lab, pid):
    return lab.agent_log(pid, "start")[0]["argv"]


def test_R20_T1_when_and_how(session_lab):
    ends = {"exit": ended("2026-01-01T10:00:00Z"),
            "crash": ended("2026-01-01T12:00:00Z", "unexpected", "crash", 1),
            "helper": ended("2026-01-01T11:00:00Z", "unexpected", "helper_gone", None),
            "restart": ended("2026-01-01T09:00:00Z", "unexpected", "computer_stopped", None),
            "gone": ended("2026-01-01T08:00:00Z", "unexpected", "gone", None)}
    for name, end in ends.items():
        stored(session_lab, "not_connected" if name == "gone" else "held", name=f"planner: {name}", ended=end)
    lines = session_lab.cfab("sessions", "--ended").stdout.splitlines()
    assert [line.split("planner: ")[1].split()[0] for line in lines] == ["crash", "helper", "exit", "restart", "gone"]
    words = ["it stopped with code 1", "its helper stopped", None, "the computer stopped",
             "it is gone; CFAB did not see how"]
    for line, word in zip(lines, words):
        assert ("unexpected" in line) is (word is not None) and (word or "ended") in line and "2026-01-01 " in line


def test_R20_T2_the_same_session_again(lab):
    folder = lab.root / "elsewhere"
    folder.mkdir()
    link = {"kind": "feature", "epic": "store-ops", "feature": "stock-alerts", "did": ["create-rd"], "source": "cli"}
    before = an_ended(lab, folder=folder, type="planner", link=link, earlier_links=[{"kind": "epic", "epic": "x"}])
    terminal = lab.terminal(lab.bin / "cfab", "sessions", "open", before["id"])
    terminal.wait_text("answer 1: olleh")
    pid, = lab.agent_pids()
    start, = lab.agent_log(pid, "start")
    assert start["argv"] == ["--resume", "c-1"] and start["cwd"] == str(folder)
    assert start["env"]["CFAB_SESSION_ID"] == before["id"]
    record = lab.wait_record(lambda each: each["ended"] is None)
    for key in ("id", "type", "link", "earlier_links", "name", "folder", "registered_at"):
        assert record[key] == before[key], key
    assert record["connection"] == "held" and record["agent"]["pid"] == pid
    assert record["earlier_runs"] == [{"started_at": before["started_at"], "ended": before["ended"]}]
    assert record["conversation"]["id"] == "c-1" and record["status"]["state"] != "ended"


def test_R20_T3_after_a_killed_helper(lab):
    held = lab.hold("claude", *known(lab))
    held.say("/cfab-planner")
    held.first.quiet()
    held.signal("helper", signal.SIGKILL)
    held.wait_gone()
    count = len(lab.agent_pids())
    terminal = open_it(lab, {"id": held.id})
    wait_for(lambda: len(lab.agent_pids()) == count + 1)
    terminal.wait_text("you: /cfab-planner")
    record = lab.wait_record(lambda each: each["ended"] is None)
    assert [each["ended"]["cause"] for each in record["earlier_runs"]] == ["helper_gone"]
    assert procs.alive(record["agent"]) and record["conversation"]["id"] == "c-1"


def test_R20_T4_from_not_connected_to_held(lab):
    before = an_ended(lab, connection="not_connected", helper=None)
    _terminal, _ready = reopened(lab, before)
    record = lab.wait_record(lambda each: each["ended"] is None)
    assert record["connection"] == "held" and record["helper"]["socket"] == lab.places.socket(before["id"])
    assert argv_of(lab, record["agent"]["pid"]) == ["--resume", "c-1"]


def test_R20_T5_with_the_helper_off(lab):
    before = an_ended(lab)
    Path(lab.places.off).parent.mkdir(parents=True, exist_ok=True)
    Path(lab.places.off).touch()
    reopened(lab, before, env=lab.env(CFAB_SESSIONS="off"))
    assert [live["id"] for live in lab.sessions()] == [before["id"]]


def test_R20_T6_the_settings_are_said_first(lab):
    terminal = lab.start("claude", *known(lab), "--permission-mode", "plan", "MARKER prompt")
    lab.wait_agent("ready")
    first, = lab.agent_pids()
    terminal.line("/cfab-planner")
    lab.wait_agent("turn")
    terminal.line("/exit")
    terminal.wait_exit()
    record = lab.wait_record(lambda each: each["ended"])
    second = open_it(lab, record)
    wait_for(lambda: len(lab.agent_pids()) == 2)
    pid = next(each for each in lab.agent_pids() if each != first)
    lab.wait_agent("ready", pid=pid)
    assert second.output.startswith(b"Started again with: --permission-mode plan\r\n")
    assert argv_of(lab, pid) == ["--permission-mode", "plan", "--resume", "c-1"]


def test_R20_T7_nothing_to_say(lab):
    terminal, _ready = reopened(lab, an_ended(lab))
    assert b"Started again with" not in terminal.output


def test_R20_T8_only_settings_on_the_list(lab):
    edited = {"args": ["--append-system-prompt", "x", "--model", "a b", "--effort", "high"], "env": {"PATH": "/x"}}
    terminal, _ready = reopened(lab, an_ended(lab, start_options=edited))
    pid, = lab.agent_pids()
    assert argv_of(lab, pid) == ["--effort", "high", "--resume", "c-1"]
    assert b"Started again with: --effort high\r\n" in terminal.output


def test_R20_T9_a_prompt_is_in_no_file(lab):
    lab.start("claude", "MARKER do this")
    held = lab.wait_agent("ready") and lab.sessions()[0]
    lab.terminals[-1].line("/cfab-planner")
    lab.wait_agent("turn", pid=held["agent"]["pid"])
    agent = direct(lab, "claude", "MARKER do this")
    agent.line("/cfab-planner")
    lab.wait_agent("turn", pid=agent.process.pid)
    wait_for(lambda: len(lab.records()) == 2)
    assert all(record["start_options"]["args"] == [] for record in lab.records())
    for root in (lab.root, lab.runtime_root):
        for path in root.rglob("*"):
            if path.is_file() and "fake-log" not in path.parts and "fake-conversations" not in path.parts:
                assert b"MARKER" not in path.read_bytes(), path


def refused(lab, record, *words, env=None):
    """Open it, expect a refusal in one line, and check that nothing was changed or started."""
    before, agents = raw(lab, record), len(lab.agent_pids())
    terminal = open_it(lab, record, cols=300, **({"env": env} if env else {}))
    assert terminal.wait_exit() == 1
    line, = [each for each in terminal.screen.text().splitlines() if each]
    assert all(word in line for word in ("cannot be opened again", *words)), line
    assert raw(lab, record) == before and len(lab.agent_pids()) == agents
    assert record["id"] not in [live["id"] for live in lab.sessions()] and terminal.settings_restored()
    return line


def claim_is_free(lab, conversation="c-1"):
    live_mod.Claim(lab.places, "claude", conversation, "0" * 16).release()
    return True


def test_R20_T10_R20_T11_something_is_missing(lab):
    refused(lab, an_ended(lab, folder=lab.root / "gone"), str(lab.root / "gone"))
    nameless = an_ended(lab, name="planner: b")
    lab.store_of_records.update(nameless["id"], lambda record: record["conversation"].update(id=None))
    refused(lab, nameless, "conversation")
    (lab.bin / "claude").unlink()
    refused(lab, an_ended(lab, name="planner: c"), "claude was not found")
    assert claim_is_free(lab)


@pytest.mark.parametrize("held", [True, False])
def test_R20_T12_open_in_another_session(lab, held):
    if held:
        _terminal, live = begin(lab, "claude", *known(lab))
        holder = live["id"]
    else:
        unconnected(lab)
        holder = "3f9a1c0b7d2e4f68"
        lab.store_of_records.update(holder, lambda record: record["conversation"].update(id="c-1"))
    record = an_ended(lab, name="planner: old", lines=None)
    name = lab.store_of_records.read(holder)["name"]
    refused(lab, record, f"is open in {name} ({holder})")


def test_R20_T13_open_outside(lab):
    record = an_ended(lab)
    outside = direct(lab, "claude", *known(lab))
    refused(lab, record, f"process {outside.process.pid}")
    assert claim_is_free(lab)


def test_R20_T14_two_at_once(lab):
    record = an_ended(lab)
    both = [open_it(lab, record, cols=300) for _ in range(2)]
    lab.wait_agent("ready")
    lost = wait_for(lambda: next((each for each in both if each.process.poll() is not None), None))
    kept = both[1 - both.index(lost)]
    stays(lambda: kept.process.poll() is None, 0.3)
    assert lost.wait_exit() == 1 and "cannot be opened again" in lost.screen.text() and lost.settings_restored()
    assert len(lab.agent_pids()) == 1 and kept.process.poll() is None
    kept.wait_text("answer 1: olleh")


def test_R20_T15_the_claim_comes_first(lab):
    record = an_ended(lab)
    places.prepare(lab.places)
    claim = live_mod.Claim(lab.places, "claude", "c-1", "0" * 16)
    try:
        refused(lab, record, "is open in another session")
    finally:
        claim.release()


def test_R20_T16_the_agent_does_not_find_it(lab):
    record = an_ended(lab, lines=None)
    terminal = open_it(lab, record)
    assert terminal.wait_exit() == 1
    assert "No conversation found with session ID: c-1" in terminal.screen.text()
    after = lab.wait_record(lambda each: each["earlier_runs"] and each["ended"])
    assert (after["ended"]["cause"], after["ended"]["exit_code"]) == ("crash", 1)
    assert after["earlier_runs"] == [{"started_at": record["started_at"], "ended": record["ended"]}]


@pytest.mark.parametrize("program, option, name", [("claude", "--resume", CONVERSATION), ("agy", "--conversation", "c-2")])
def test_R20_T17_typed_by_hand(lab, program, option, name):
    _first, live = begin(lab, program, *known(lab, name, program))
    second = lab.start(program, option, name)
    second.wait_text("you: /cfab-planner")
    text = second.output.decode()
    line = text.splitlines()[0]
    assert "this conversation is open in planner: store-ops" in line
    assert len(lab.agent_pids()) == 1 and [each["id"] for each in lab.sessions()] == [live["id"]]
    wait_for(lambda: lab.records()[0]["windows"]["open"] == 2)


def test_typed_by_hand_for_a_session_without_a_record(lab):
    lab.start("claude", *known(lab, CONVERSATION))
    lab.wait_agent("ready")
    second = lab.start("claude", "--resume", CONVERSATION)
    second.wait_text("[100x30]")
    assert "is open in claude: store-ops" in second.output.decode() and len(lab.agent_pids()) == 1


@pytest.mark.parametrize("arguments, first", [(["--resume", "c-1", "--fork-session"], True), (["--resume", "c-9"], False)])
def test_R20_T18_R20_T19_a_session_of_its_own(lab, arguments, first):
    known(lab, "c-9")
    if first:
        begin(lab, "claude", *known(lab))
    count = len(lab.agent_pids())
    lab.start("claude", *arguments)
    wait_for(lambda: len(lab.agent_pids()) == count + 1)
    pid = lab.agent_pids()[-1]
    lab.wait_agent("ready", pid=pid)
    assert argv_of(lab, pid) == arguments and len(lab.sessions()) == count + 1
    if first:
        assert lab.records()[0]["windows"]["open"] == 1


def test_a_holder_that_does_not_answer_gets_no_second_agent(lab):
    lab.start("claude", *known(lab, CONVERSATION))
    live = wait_for(lambda: next(iter(lab.sessions()), None))
    lab.wait_agent("ready")
    assert procs.signal_exact(live["helper"], signal.SIGSTOP)
    try:
        second = lab.start("claude", "--resume", CONVERSATION, cols=300)
        assert second.wait_exit(15) == 1 and "does not answer" in second.screen.text() and second.settings_restored()
        assert len(lab.agent_pids()) == 1
    finally:
        procs.signal_exact(live["helper"], signal.SIGCONT)


def test_two_starts_with_one_conversation_at_once(lab):
    known(lab, CONVERSATION)
    both = [lab.start("claude", "--resume", CONVERSATION) for _ in range(2)]
    wait_for(lambda: "is open in claude: store-ops" in both[0].output.decode() + both[1].output.decode())
    for each in both:
        each.wait_text("[100x30]")
    assert len(lab.agent_pids()) == 1 and len(lab.sessions()) == 1


def test_words_to_search_by_name_no_conversation(lab):
    begin(lab, "claude", *known(lab))
    known(lab, "store")
    before = {live["id"] for live in lab.sessions()}
    lab.start("claude", "--resume", "store")
    live = wait_for(lambda: next((each for each in lab.sessions() if each["id"] not in before), None))
    assert live["conversation"] is None


def test_R20_T20_a_start_with_a_known_record(lab):
    folder = lab.store / "planning/epics/store-ops/features/stock-alerts"
    folder.mkdir(parents=True)
    (folder / "feature.json").write_text('{"name": "Stock Alerts"}')
    lab.terminal(PYTHON, "-I", "-S", SESSIONS_DIR / "run.py", "start", "--register", "planner", "--feature",
                 "store-ops/stock-alerts", "claude", "--effort", "high")
    lab.wait_agent("start")
    record = lab.wait_record()
    assert (record["type"], record["link"]["feature"], record["link"]["title"]) == ("planner", "stock-alerts",
                                                                                    "Stock Alerts")
    pid, = lab.agent_pids()
    assert record["name"] == "planner: stock-alerts" and argv_of(lab, pid) == ["--effort", "high"]
    assert lab.agent_log(pid, "turn") == []


@pytest.mark.parametrize("arguments", [["--register", "nonsense"], ["--feature", "store-ops/stock-alerts"],
                                       ["--register", "planner", "--feature", "stock-alerts"],
                                       ["--register", "planner", "--epic", "gone"]])
def test_a_start_with_a_wrong_record(lab, arguments):
    terminal = lab.terminal(PYTHON, "-I", "-S", SESSIONS_DIR / "run.py", "start", *arguments, "claude")
    assert terminal.wait_exit() == 2 and lab.agent_pids() == []


def test_R20_T21_remove(lab):
    both = [an_ended(lab, name=f"planner: {name}", conversation=name) for name in ("a", "b")]
    talks = {path: path.read_bytes() for path in (lab.home / "fake-conversations/claude").iterdir()}
    done = lab.cfab("sessions", "remove", *(each["id"] for each in both))
    assert (done.returncode, done.stderr) == (0, "") and len(done.stdout.splitlines()) == 2
    assert os.listdir(lab.places.records) == []
    assert {path: path.read_bytes() for path in talks} == talks


def test_a_name_that_is_no_text_is_printed_clean(lab):
    name = os.fsdecode(b"planner: caf\xe9\x1b[31m")
    one, other = (an_ended(lab, name=name, conversation=each, lines=None) for each in ("c-1", "c-2"))
    # In most locales, unlike the lab's own, Python refuses to print what is no text.
    env = lab.env(PYTHONIOENCODING="utf-8:strict")
    several = lab.cfab("sessions", "remove", "caf", env=env)
    assert (several.returncode, several.stdout.count("  planner: caf[31m  (ended)\n")) == (1, 2)
    linked = lab.cfab("sessions", "link", one["id"], "--none", env=env)
    assert (linked.returncode, linked.stdout) == (0, f"{one['id']}  planner: caf[31m: no link\n")
    removed = lab.cfab("sessions", "remove", one["id"], other["id"], env=env)
    assert (removed.returncode, removed.stdout.count("  planner: caf[31m\n"), lab.records()) == (0, 2, [])


def test_R20_T22_a_running_one_stays(session_lab):
    record = stored(session_lab, alive=True, connection="held", name="planner: running")
    stored(session_lab, name="planner: ended", ended=ended())
    done = session_lab.cfab("sessions", "remove", "running")
    assert done.returncode == 1 and "is running" in done.stderr and session_lab.store_of_records.exists(record["id"])


def three(lab):
    running = stored(lab, "held", alive=True, name="planner: running")
    several = [stored(lab, name=f"planner: ended {number}", ended=ended(f"2026-01-0{number}T10:00:00Z"))
               for number in (2, 1)]
    return running, several


def test_R20_T23_in_the_list(session_lab):
    _running, several = three(session_lab)
    terminal = listed(session_lab)
    terminal.send("\x14")
    terminal.wait_text("Ended sessions (2)")
    assert "planner: ended 2" in terminal.screen.lines()[2] and "planner: running" not in terminal.screen.text()
    terminal.send("\x12")
    terminal.wait_text("Ended sessions (1)")
    assert not session_lab.store_of_records.exists(several[0]["id"])
    terminal.send("\x14")
    terminal.wait_text("Sessions (1)")
    terminal.wait_text("planner: running")
    assert len(session_lab.records()) == 2


def test_R20_T24_not_on_a_running_one(session_lab):
    running, _several = three(session_lab)
    terminal = listed(session_lab)
    terminal.send("\x12")
    terminal.send("\t")
    terminal.wait(lambda each: ">*planner: running" in each.screen.text())
    assert session_lab.store_of_records.exists(running["id"]) and len(session_lab.records()) == 3


def test_a_cli_without_the_runtime_files_says_so(lab, monkeypatch):
    from cfab_cli.sessionlib import launch

    monkeypatch.setattr(launch, "__file__", str(lab.root / "site/cfab_cli/sessionlib/launch.py"))
    with pytest.raises(places.CannotStart, match="run cfab setup"):
        launch.entry_file()


def test_an_ended_one_opened_from_the_list(lab):
    an_ended(lab)
    terminal = listed(lab)
    terminal.send("\x14")
    terminal.wait_text("Ended sessions (1)")
    terminal.send("\r")
    terminal.wait_text("answer 1: olleh")
    assert lab.wait_record(lambda each: each["ended"] is None)


def test_R20_T25_ended_with_json(session_lab):
    _running, several = three(session_lab)
    answer = json.loads(session_lab.cfab("sessions", "--ended", "--json").stdout)
    assert [each["id"] for each in answer["data"]] == [each["id"] for each in several]
    assert all(set(record) <= set(each) for record, each in zip(several, answer["data"]))


@pytest.mark.parametrize("cause, code, words", [
    ("computer_stopped", None, "the computer stopped"), ("crash", 1, "it stopped with code 1"),
    ("gone", None, "it is gone; CFAB did not see how")])
def test_R20_the_cause_is_never_cut(cause, code, words):
    record = entry(ended=ended("2026-01-01T08:00:00Z", "unexpected", cause, code), windows=0)
    opened = listing.List(listing.Found([record], 0), 0)
    opened.ended = True
    for cols in (80, 132, 200):
        assert f"unexpected: {words}" in " ".join(" ".join(opened.lines(cols, 24)).split()), cols


@pytest.mark.parametrize("command", ["open", "end", "remove"])
def test_R13_R19_R20_an_exact_name_first_in_whatever_state(lab, command):
    lab.install_cfab()
    stored(lab, name="planner: stock-alerts 2", alive=True)
    gone = an_ended(lab, name="stock-alerts")
    also = an_ended(lab, name="planner: one name")
    running = stored(lab, name="planner: one name", alive=True)
    flags = ["--yes"] if command == "end" else []
    before = {path: path.read_bytes() for path in Path(lab.places.records).glob("*.json")}
    terminal = lab.terminal(lab.bin / "cfab", "sessions", command, "planner: one name", *flags, cols=200)
    assert terminal.wait_exit() == 1 and "2 sessions fit" in terminal.screen.text()
    assert f"{also['id']}  planner: one name  (ended)" in terminal.screen.text()
    assert f"{running['id']}  planner: one name" in terminal.screen.text()
    assert {path: path.read_bytes() for path in Path(lab.places.records).glob("*.json")} == before
    if command == "remove":
        assert lab.cfab("sessions", "remove", "stock-alerts").returncode == 0
        assert not lab.store_of_records.exists(gone["id"])


@pytest.mark.parametrize("by_hand", [False, True])
def test_R20_what_the_agent_left_is_gone_before_the_conversation_opens_again(lab, by_hand):
    # Like the real one, this refuses a unit whose first process still runs.
    units = lab.root / "units"
    lab.stub("systemd-run", f'for each; do case $each in --unit=*) unit=$each; esac; done\n'
                            f'exec 9>>"{lab.root}/$unit"\nflock -n 9 || {{ echo refused >> "{units}"; exit 1; }}\n'
                            f'echo scoped >> "{units}"\nwhile [ "$1" != "--" ]; do shift; done\nshift\nexec "$@"')
    terminal, live = begin(lab)
    record = lab.wait_record(lambda each: each["conversation"]["id"])
    terminal.line("run nohup sleep 2 >/dev/null 2>&1 & echo $!")
    left = procs.identity(int(lab.wait_agent("ran")["out"]))
    assert lab.cfab("sessions", "end", live["id"], "--yes").returncode == 0 and procs.alive(left)
    terminal.wait_exit()
    again = (lab.start("claude", "--resume", record["conversation"]["id"]) if by_hand else open_it(lab, record))
    wait_for(lambda: len(lab.agent_pids()) == 2 or not procs.alive(left))
    assert not procs.alive(left)
    wait_for(lambda: len(lab.sessions()) == 1)
    lab.wait_agent("ready", pid=wait_for(lambda: lab.agent_pids()[1:])[0])
    assert units.read_text().split() == ["scoped", "scoped"] and "not held" not in again.screen.text()
