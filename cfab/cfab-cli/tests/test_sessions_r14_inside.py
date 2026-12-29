"""The list opened from inside a session: who shows it, where it leads, and what is left in the agent."""

from __future__ import annotations

import importlib.util
import json
import re
import signal
from pathlib import Path

import pytest

from cfab_cli.sessionlib import adapters, listing, procs
from cfab_cli.setup import payload
from tests.conftest import REPO_DEPLOY_DIR
from tests.session_lab import OF_1_0_1, settled_value, stays, wait_for
from tests.test_sessions_r6_register import direct, event, hook
from tests.test_sessions_r7_hook import FORMS, given
from tests.test_sessions_r12_list import put
from tests.test_sessions_r13_open import begin, detach, drawn, model, open_it, settled
from tests.test_sessions_r15_leave import in_list, received

OPENED = "CFAB: session list opened."
SKILL = REPO_DEPLOY_DIR / "claude-skills" / "cfab-sessions" / "SKILL.md"


@pytest.fixture
def lab(session_lab):
    session_lab.install_agents()
    session_lab.deploy_hooks()
    return session_lab


def ask(lab, terminal, live, text="/cfab-sessions"):
    """Type the command and wait until its window shows the list and its agent has the note."""
    count = len(lab.agent_log(live["agent"]["pid"], "refused"))
    terminal.line(text)
    in_list(terminal)
    return lab.wait_agent("refused", count=count + 1, pid=live["agent"]["pid"])["text"]


def choose(lab, terminal, session_id):
    order = [each["id"] for each in listing.running(lab.places).entries]
    terminal.send("\x1b[H" + "\x1b[B" * order.index(session_id))
    terminal.send("\r")


def test_R14_T1_the_window_it_was_typed_in(lab):
    terminal, live = begin(lab)
    assert ask(lab, terminal, live) == OPENED
    terminal.send("\x1b")
    terminal.wait_text(OPENED)


@pytest.mark.parametrize("program", ["claude", "agy"])
def test_R14_T2_no_turn(lab, program):
    terminal = lab.start(program)
    lab.wait_agent("ready")
    live, = lab.sessions()
    for text in ("/cfab-sessions", "/cfab:cfab-sessions"):
        assert ask(lab, terminal, live, text) == OPENED
        terminal.send("\x1b")
        terminal.wait(lambda each: "Esc leave" not in each.screen.text())
    assert lab.agent_log(live["agent"]["pid"], "turn") == []


def test_R14_T3_it_registers(lab):
    terminal = lab.start("claude")
    lab.wait_agent("ready")
    live, = lab.sessions()
    assert lab.records() == []
    ask(lab, terminal, live)
    record, = lab.records()
    assert (record["id"], record["type"], record["connection"]) == (live["id"], None, "held")
    terminal.wait_text("> claude: store-ops")


def two(lab):
    """Session B, which nobody shows, and session A with its window."""
    other, second = begin(lab)
    other.line("I am B")
    lab.wait_agent("turn", count=2, pid=second["agent"]["pid"])
    detach(lab, other)
    terminal, first = begin(lab)
    terminal.line("I am A")
    lab.wait_agent("turn", count=2, pid=first["agent"]["pid"])
    terminal.wait_text("A ma I")
    return terminal, first, second


def windows(lab, live):
    return lab.store_of_records.read(live["id"])["windows"]["open"]


def test_R14_T4_R14_T5_there_and_back(lab):
    terminal, first, second = two(lab)
    pid = terminal.process.pid
    ask(lab, terminal, first)
    terminal.send("\x1b")
    terminal.wait_text(OPENED)
    before = settled_value(lambda: model(terminal), 0.3)
    ask(lab, terminal, first)
    choose(lab, terminal, second["id"])
    terminal.wait_text("I am B")
    wait_for(lambda: windows(lab, first) == 0 and windows(lab, second) == 1)
    assert terminal.process.pid == pid and procs.alive(first["agent"]) and procs.alive(second["agent"])
    ask(lab, terminal, second)
    drawings = len(drawn(lab, first))
    choose(lab, terminal, first["id"])
    settled(lab, first, terminal, drawings + 2)
    # The agent now has one note more in its conversation, and nothing else may differ.
    lines = terminal.screen.lines()
    assert lines.count(OPENED) == 2 and terminal.process.poll() is None
    lines.remove(OPENED)
    kept = [line for line in before[0] if line]
    assert [line for line in lines if line] == kept
    assert model(terminal)[3:] == before[3:] and terminal.screen.y == before[2] + 1
    assert procs.alive(first["agent"]) and procs.alive(second["agent"])


@pytest.mark.parametrize("key", ["\x1b", "\r"])
def test_R14_T6_back_to_the_same_session(lab, key):
    terminal, live = begin(lab)
    ask(lab, terminal, live)
    before, count = received(lab, live), len(drawn(lab, live))
    terminal.send(key)
    settled(lab, live, terminal, count + 2)
    terminal.wait_text(OPENED)
    assert "you: /cfab-planner" in terminal.screen.text()
    assert received(lab, live) == before
    assert terminal.process.poll() is None and windows(lab, live) == 1


def test_R14_T7_R14_T9_the_window_that_typed_it(lab):
    first, live = begin(lab)
    second = open_it(lab, live)
    second.wait_text("[100x30]")
    second.line("typed in the second")
    lab.wait_agent("turn", count=2)
    first.send(b"\x1b[<35;5;5M")
    wait_for(lambda: received(lab, live))
    ask(lab, second, live)
    assert "Esc leave" not in first.screen.text()
    shown = second.screen.lines()
    count = len(lab.agent_log(live["agent"]["pid"], "wrote"))
    first.line("lines 1 20")
    lab.wait_agent("wrote", count=count + 1)
    first.wait(lambda each: all(f"line {number:04}" in "\n".join(each.screen.everything()) for number in range(1, 21)))
    stays(lambda: not [line for line in second.screen.lines() if "line 0" in line])
    assert [line.split("  ")[0] for line in second.screen.lines()][:3] == [line.split("  ")[0] for line in shown][:3]


def test_R14_T8_control_without_enter(lab):
    held = lab.hold()
    held.say("/cfab-planner")
    other = held.window()
    other.message("welcome")
    held.first.type("hello\r")
    other.type("x")
    held.info()
    control = held.control()
    control.say("list_requested")
    assert control.message("list_opened")["opened"] is True
    held.first.message("open_list")
    other.quiet()
    assert other.named("open_list") == []


def test_R14_T10_questions_are_answered_meanwhile(lab):
    terminal, live = begin(lab)
    # The agent asks by itself, because a line typed anywhere would come from a second window.
    terminal.line("later 1 raw " + b"\x1b[?u\x1b[5n".hex())
    lab.wait_agent("later")
    ask(lab, terminal, live)
    before = received(lab, live)
    assert lab.agent_log(live["agent"]["pid"], "wrote") == []
    lab.wait_agent("wrote")
    wait_for(lambda: re.fullmatch(rb"\x1b\[\?\d*u\x1b\[0n", received(lab, live)[len(before):]), 1)


def note_of(lab, terminal_pid, send, *arguments):
    out = hook(lab, terminal_pid, send, event("UserPromptSubmit", "c-1", prompt="/cfab-sessions"), *arguments)
    return json.loads(out)["reason"]


def test_R14_T11_the_list_as_text(lab):
    put(lab, "planner: other")
    held = lab.hold()
    held.say("/cfab-planner")
    held.first.type("later 1 /cfab-sessions\r")
    lab.wait_agent("later")
    held.first.close()
    wait_for(lambda: windows(lab, {"id": held.id}) == 0)
    note = lab.wait_agent("refused", pid=held.pid)["text"].splitlines()
    assert "planner: other" in "\n".join(note[:-1]) and held.id in "\n".join(note[:-1])
    assert "No window shows this session" in note[-1] and "cfab sessions open" in note[-1]

    agent = direct(lab)
    agent.line("/cfab-sessions")
    note = lab.wait_agent("refused", pid=agent.process.pid)["text"].splitlines()
    assert "planner: other" in "\n".join(note[:-1])
    assert re.search(r"without the helper.*Leave it with /exit.*cfab sessions open [0-9a-f]{16}", note[-1])


def test_R14_T12_twenty_lines(lab):
    for number in range(30):
        put(lab, f"planner: {number:02}")
    agent = direct(lab)
    agent.line("/cfab-sessions")
    note = lab.wait_agent("refused", pid=agent.process.pid)["text"].splitlines()
    assert len(note) == 21 and all("planner: " in line for line in note[:20]) and "without the helper" in note[20]


def test_R14_T13_a_helper_that_does_not_answer(lab):
    held = lab.hold()
    held.say("/cfab-planner")
    held.first.type("later 0.5 /cfab-sessions\r")
    lab.wait_agent("later")
    held.first.quiet()
    held.signal("helper", signal.SIGSTOP)
    try:
        note = lab.wait_agent("refused", pid=held.pid)["text"].splitlines()
        took, = [each for each in lab.agent_log(held.pid, "hook") if "does not answer" in each["out"]]
    finally:
        held.signal("helper", signal.SIGCONT)
    assert took["code"] == 0 and took["took"] < 0.6
    assert held.id in note[0] and "helper of this session does not answer" in note[-1]


@pytest.mark.parametrize("form", FORMS)
def test_R14_T14_each_format(lab, form):
    agent = {"claude": "claude", "1.1": "agy", "native": "agy"}[form]
    lab.configure_agents(no_hooks=["claude", "1.1", "native"])
    terminal = direct(lab, agent)
    answer = json.loads(hook(lab, terminal.process.pid, terminal.send, given(form, "/cfab-sessions"), *FORMS[form]))
    if form == "claude":
        assert answer["decision"] == "block" and answer["hookSpecificOutput"]["suppressOriginalPrompt"] is True
        note = answer["reason"]
    elif form == "1.1":
        assert set(answer) == {"decision", "reason"} and answer["decision"] == "deny"
        note = answer["reason"]
    else:
        assert answer["terminationBehavior"] == "terminate"
        note = answer["injectSteps"][0]["errorMessage"]["userMessage"]
    assert "without the helper" in note.splitlines()[-1]
    assert json.loads(adapters.by_name(agent).block(note, FORMS[form][1])) == answer


def test_R14_T15_the_end_of_the_other_session(lab):
    terminal, first, second = two(lab)
    ask(lab, terminal, first)
    choose(lab, terminal, second["id"])
    terminal.wait_text("I am B")
    wait_for(lambda: windows(lab, second) == 1)
    settled_value(lambda: len(terminal.output))
    terminal.line("crash 7")
    assert terminal.wait_exit() == 7
    assert terminal.left_on() == set() and terminal.settings_restored()
    assert procs.alive(first["agent"]) and not procs.alive(second["agent"])


def rendered(name, *arguments):
    spec = importlib.util.spec_from_file_location(f"{name}_deploy_for_sessions", REPO_DEPLOY_DIR / name / "deploy.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.render(*arguments)


def outputs(found):
    return found[0] if isinstance(found, tuple) else found


def skills_of(files):
    return {key.split("/")[1] for key in files if key.startswith("skills/") and key.endswith("/SKILL.md")}


def test_R14_T16_for_both_agents_and_not_for_codex(tmp_path):
    agy = skills_of(outputs(rendered("agy", tmp_path, tmp_path / "config")))
    codex = skills_of(outputs(rendered("codex", tmp_path, tmp_path / ".codex", tmp_path / "skills")))
    assert len(agy) == 8 and "cfab-sessions" in agy
    assert codex and "cfab-sessions" not in codex


def test_R14_T17_no_model_calls_it(tmp_path):
    front = SKILL.read_text().split("---")[1]
    assert "\ndisable-model-invocation: true\n" in front and "\nname: cfab-sessions\n" in front
    files = outputs(rendered("agy", tmp_path, tmp_path / "config"))
    assert "explicit" in files["skills/cfab-sessions/SKILL.md"].decode().split("---")[1].lower()


def test_R14_T18_the_text_for_when_the_hook_did_not_run():
    text = " ".join(SKILL.read_text().split())
    assert "the hook did not run" in text
    assert "Run `cfab sessions`" in text and "Show the user its output" in text and "`cfab doctor`" in text


def test_R14_T19_setup_places_it():
    files = payload.enumerate_files(REPO_DEPLOY_DIR)
    skills = {each.dest.split("/", 1)[0] for each in files if each.kind == "skill"}
    assert len(skills) == 8 and "cfab-sessions" in skills


def test_R14_R16_a_window_that_was_too_small_while_its_list_was_open(lab):
    terminal, live = begin(lab, runtime=lab.runtime_copy(helper=OF_1_0_1))
    ask(lab, terminal, live)
    larger = open_it(lab, live, cols=140, rows=45)
    larger.wait_text("[140x45]")
    detach_one(lab, larger)
    terminal.send("\x1b")
    terminal.wait_text("[100x30]")
    terminal.wait(lambda each: "in another window" not in each.screen.text())
    settled_value(lambda: len(terminal.output))
    terminal.line("typed after the list")
    terminal.wait_text("you: typed after the list")


def test_R14_R16_a_terminal_made_larger_while_its_list_is_open(lab):
    terminal, live = begin(lab)
    ask(lab, terminal, live)
    larger = open_it(lab, live, cols=140, rows=45)
    larger.wait_text("[100x30]")
    terminal.resize(150, 50)
    terminal.send("\x1b")
    larger.wait_text("[140x45]")
    terminal.wait(lambda each: "[140x45]" in each.screen.text())
    terminal.line("typed after the list")
    terminal.wait_text("you: typed after the list")


def detach_one(lab, terminal):
    terminal.close()
    wait_for(lambda: [record["windows"]["open"] for record in lab.records()] == [1])
