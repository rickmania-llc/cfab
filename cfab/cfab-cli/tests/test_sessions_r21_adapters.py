"""Each agent's adapter, the fake agents they are tested with and the test terminal."""

from __future__ import annotations

import importlib.util
import json
import os
import re
import signal
import subprocess
import sys
from pathlib import Path

import pytest

from cfab_cli.sessionlib import adapters, procs
from cfab_cli.sessionlib.adapters import _base
from tests.session_lab import FAKE_AGENTS, SESSIONS_DIR, wait_for

CLAUDE = adapters.by_name("claude")
AGY = adapters.by_name("agy")

WORDS = {
    "claude": "accept-program agents attach auth auto-mode doctor gateway import install logs mcp plugin plugins purge "
              "respawn rm setup-token stop kill ultrareview update upgrade",
    "agy": "acp agent agents agentview changelog conversations help install login logout mcp mic-serve models plugin "
           "plugins remote-control server update usage",
}
OPTIONS = {
    "claude": "-p --print -v --version -h --help --bg --background --cloud --desktop --tmux",
    "agy": "-p --print --prompt --version -h --help --hub --server",
}
KEPT = {
    "claude": {"--dangerously-skip-permissions": None, "--allow-dangerously-skip-permissions": None,
               "--permission-mode": "plan", "--model": "opus", "--effort": "high"},
    "agy": {"--dangerously-skip-permissions": None, "--sandbox": None, "--mode": "plan", "--model": "neon",
            "--effort": "high"},
}
CONVERSATION, OTHER = "0d9b2c4e-1f3a-4b5c-8d7e-9f0a1b2c3d4e", "1d9b2c4e-1f3a-4b5c-8d7e-9f0a1b2c3d4e"
VARIABLE = "CLAUDE_CODE_EVEN_MORE_DANGEROUSLY_SKIP_PERMISSIONS"


def _quill():
    """The made-up agent's adapter, loaded as if its file stood beside the real ones."""
    name = "cfab_cli.sessionlib.adapters.quill"
    spec = importlib.util.spec_from_file_location(name, FAKE_AGENTS / "quill_adapter.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.adapter


QUILL = _quill()
EVERY = pytest.mark.parametrize("adapter", [CLAUDE, AGY, QUILL], ids=lambda each: each.name)
REAL = pytest.mark.parametrize("adapter", [CLAUDE, AGY], ids=lambda each: each.name)


def test_R21_T1_names():
    assert (CLAUDE.name, CLAUDE.label, CLAUDE.program, CLAUDE.command_prefix) == ("claude", "Claude Code", "claude", "/")
    assert (AGY.name, AGY.label, AGY.program, AGY.command_prefix) == ("agy", "Antigravity", "agy", "/")
    assert CLAUDE.conversation_env == "CLAUDE_CODE_SESSION_ID"
    assert AGY.conversation_env == "ANTIGRAVITY_CONVERSATION_ID"
    assert [each.name for each in adapters.all_adapters()] == ["agy", "claude"]
    assert adapters.by_program("claude") is CLAUDE and adapters.by_program("codex") is None


@EVERY
@pytest.mark.parametrize("argv", [[], ["fix the bug"], ["--model", "opus", "fix the bug"]])
def test_R21_T2_a_plain_start_is_a_session(adapter, argv):
    assert adapter.is_session(argv)


@REAL
def test_R21_T3_listed_first_words(adapter):
    for word in WORDS[adapter.name].split():
        for argv in ([word], ["--model", "opus", word], ["--model=opus", word]):
            assert not adapter.is_session(argv), argv


@REAL
def test_R21_T4_listed_options(adapter):
    for option in OPTIONS[adapter.name].split():
        for argv in ([option], [option, "--model", "opus"], ["--model", "opus", option]):
            assert not adapter.is_session(argv), argv


def test_R21_T5_an_options_value_is_no_first_word():
    assert CLAUDE.is_session(["--model", "doctor"])
    assert AGY.is_session(["--model", "help"])
    assert CLAUDE.is_session(["--add-dir", "logs", "stop", "--effort", "high"])


def test_R21_T6_only_the_first_word_counts():
    assert CLAUDE.is_session(["explain", "doctor"])
    assert CLAUDE.is_session(["--", "doctor"])


@EVERY
def test_R21_T7_an_unknown_word_is_held(adapter):
    assert adapter.is_session(["frobnicate"])


def test_R21_T8_held_arguments_are_kept():
    argv = ["--model", "opus", "a b", ""]
    assert CLAUDE.held_argv(argv, {}) == argv


@pytest.fixture
def server_setting(tmp_path):
    path = tmp_path / ".gemini" / "antigravity-cli" / "settings.json"
    path.parent.mkdir(parents=True)

    def write(text):
        path.write_text(text)
        return {"HOME": str(tmp_path)}
    write.path = path
    return write


@pytest.mark.parametrize("setting", ["attach", "auto-start"])
def test_R21_T9_the_shared_server_is_switched_off(server_setting, setting):
    held = AGY.held_argv(["--model", "x"], server_setting(json.dumps({"sharedServer": setting})))
    assert sorted(held) == sorted(["--no-server", "--model", "x"])
    assert held.index("x") == held.index("--model") + 1


@pytest.mark.parametrize("text", [None, "{}", '{"sharedServer": "off"}', "{not json", "[]", "folder"])
def test_R21_T10_arguments_are_unchanged_without_a_shared_server(server_setting, text):
    env = server_setting(text or "")
    if text is None or text == "folder":
        server_setting.path.unlink()
    if text == "folder":
        server_setting.path.mkdir()
    assert AGY.held_argv(["--model", "x"], env) == ["--model", "x"]


def test_R21_T11_no_server_once_and_before_the_end_of_options(server_setting):
    env = server_setting('{"sharedServer": "attach"}')
    assert AGY.held_argv(["--no-server"], env) == ["--no-server"]
    held = AGY.held_argv(["--", "text"], env)
    assert held.count("--no-server") == 1 and held.index("--no-server") < held.index("--")
    assert AGY.held_argv(["--", "--no-server"], env) == ["--no-server", "--", "--no-server"]


def test_R21_T12_a_server_start_is_no_session():
    assert not AGY.is_session(["--server"]) and not AGY.is_session(["--hub"])


@EVERY
def test_R21_T13_resume_line(adapter):
    argv = adapter.resume_argv(CONVERSATION, {"args": ["--model", "opus"], "env": {}})
    option = {"claude": "--resume", "agy": "--conversation", "quill": "--continue-with"}[adapter.name]
    assert argv[argv.index(option) + 1] == CONVERSATION
    assert argv[argv.index("--model") + 1] == "opus"
    assert adapter.resumes(argv) == CONVERSATION
    assert adapter.is_session(argv)


@REAL
def test_R21_T14_ways_to_ask_for_a_conversation(adapter):
    for argv in (["--resume", CONVERSATION], [f"--resume={CONVERSATION}"], ["-r", CONVERSATION]):
        assert adapter.resumes(argv) == CONVERSATION
    assert AGY.resumes(["--conversation", CONVERSATION]) == CONVERSATION


@REAL
def test_R21_T15_no_conversation_asked_for(adapter):
    for argv in ([], ["--resume"], ["--continue"], ["resume c-1"], ["--resume", "--model", "x"], ["--", "-r", "c"]):
        assert adapter.resumes(argv) is None


def test_R21_T15_a_copy_continues_no_conversation():
    assert CLAUDE.resumes(["--resume", CONVERSATION, "--fork-session"]) is None


def test_claude_continues_what_it_was_given_words_for_only_when_a_running_session_has_that_name(open_files, direct):
    env, pid = open_files.env, direct("claude").pid
    assert CLAUDE.resumes(["--resume", "planner"], env) is None
    open_files("1.json", json.dumps({"sessionId": CONVERSATION, "pid": pid, "name": "planner"}))
    assert CLAUDE.resumes(["--resume", "planner"], env) == CONVERSATION
    assert CLAUDE.resumes(["--resume", "plan"], env) is None
    open_files("2.json", json.dumps({"sessionId": OTHER, "pid": direct("claude").pid, "name": "planner"}))
    assert CLAUDE.resumes(["--resume", "planner"], env) is None


def test_only_names_the_user_gave_to_running_claude_sessions(open_files, direct):
    pid = direct("claude").pid
    for number, facts in enumerate(({"name": "Checkout 雪", "nameSource": "user"}, {"name": "Guess", "nameSource": "auto"},
                                    {"name": "Older Claude"}, {}, {"name": 7, "nameSource": "user"})):
        open_files(f"{number}.json", json.dumps({"sessionId": f"c-{number}", "pid": pid, **facts}))
    open_files("gone.json", json.dumps({"sessionId": "c-9", "pid": 1, "name": "Gone", "nameSource": "user"}))
    assert CLAUDE.given_names(open_files.env) == {"c-0": "Checkout 雪", "c-1": None, "c-2": None, "c-3": None, "c-4": 7}
    assert AGY.given_names(open_files.env) == {}


@REAL
def test_R21_T16_every_kept_option_in_both_spellings(adapter):
    for option, value in KEPT[adapter.name].items():
        if value is None:
            assert adapter.kept_options([option], {})["args"] == [option]
            continue
        apart = adapter.kept_options([option, value], {})
        assert apart == adapter.kept_options([f"{option}={value}"], {}) == {"args": [option, value], "env": {}}


def test_R21_T17_the_kept_variable():
    assert CLAUDE.kept_options([], {VARIABLE: "1"})["env"] == {VARIABLE: "1"}


def test_R21_T18_no_other_variable_is_kept():
    kept = CLAUDE.kept_options([], {"ANTHROPIC_API_KEY": "marker", VARIABLE: "nine-char"})
    assert kept["env"] == {} and "marker" not in json.dumps(kept)


def test_R21_T19_exact_lengths():
    def kept(*argv, **env):
        return CLAUDE.kept_options(argv, env)
    assert kept("--permission-mode", "a" * 20)["args"] == ["--permission-mode", "a" * 20]
    assert kept("--permission-mode", "a" * 21)["args"] == []
    assert kept("--model", "m" * 80)["args"] == ["--model", "m" * 80]
    assert kept("--model", "m" * 81)["args"] == []
    assert kept(**{VARIABLE: "a" * 8})["env"] == {VARIABLE: "a" * 8}
    assert kept(**{VARIABLE: "a" * 9})["env"] == {}


@pytest.mark.parametrize("argv", [["--permission-mode", "plan now"], ["--effort", "h1gh!"],
                                  ["--model", "my secret model"], ["--model"], ["--model", "--effort"],
                                  ["--permission-mode=plan\n"], ["--dangerously-skip-permissions=marker"]])
def test_R21_T20_a_value_of_the_wrong_form(argv):
    assert CLAUDE.kept_options(argv, {}) == {"args": [], "env": {}}


@EVERY
@pytest.mark.parametrize("argv", [["--model is broken, marker"], ["--append-system-prompt", "marker"],
                                  ["--", "--model", "opus"], ["marker"]])
def test_R21_T21_text_that_looks_like_an_option(adapter, argv):
    kept = adapter.kept_options(argv, {})
    assert kept["args"] == [] and "marker" not in json.dumps(kept)


@pytest.fixture
def direct(session_lab):
    """Start a fake agent straight on a test terminal."""
    session_lab.install_agents()

    def start(name="claude", *argv, **options):
        terminal = session_lab.terminal(session_lab.bin / name, *argv, **options)
        terminal.pid = terminal.process.pid
        session_lab.wait_agent("ready", pid=terminal.pid)
        return terminal
    return start


def test_R21_T22_an_agents_process(direct, tmp_path):
    claude, agy = direct("claude"), direct("agy")
    script = tmp_path / "other"
    script.write_text("#!/usr/bin/python3\nimport sys\nprint('up', flush=True)\nsys.stdin.read()\n")
    script.chmod(0o755)
    other = subprocess.Popen([str(script), "claude"], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    try:
        assert other.stdout.readline() == b"up\n"
        pids = (claude.pid, agy.pid, other.pid)
        assert [CLAUDE.is_agent(pid) for pid in pids] == [True, False, False]
        assert [AGY.is_agent(pid) for pid in pids] == [False, True, False]
        assert adapters.of_process(agy.pid) is AGY and adapters.of_process(other.pid) is None
    finally:
        other.communicate()


def test_R21_T22_the_arguments_of_a_process(direct):
    assert CLAUDE.arguments_of(direct("claude", "--model", "opus").pid) == ["--model", "opus"]


CLAUDE_INPUT = {"hook_event_name": "UserPromptSubmit", "session_id": "c-1", "cwd": "/w", "prompt": "hello"}
NATIVE_INPUT = {"hookEventName": "PreInvocation", "conversationId": "c-1", "cwd": "/w", "lastUserInput": "hello",
                "invocationNum": 0}


@pytest.mark.parametrize("adapter, given, event", [(CLAUDE, CLAUDE_INPUT, "UserPromptSubmit"),
                                                   (AGY, CLAUDE_INPUT, "UserPromptSubmit"),
                                                   (AGY, NATIVE_INPUT, "PreInvocation")])
def test_R21_T23_hook_inputs(adapter, given, event):
    assert adapter.read_event(given) == {"event": event, "conversation": "c-1", "folder": "/w", "prompt": "hello",
                                         "source": None}


@EVERY
def test_R21_T24_hook_inputs_of_the_wrong_shape(adapter):
    assert adapter.read_event([1])["event"] is None
    assert adapter.read_event({"prompt": "x"})["event"] is None
    assert adapter.read_event({**CLAUDE_INPUT, "prompt": 7})["prompt"] is None


def test_R21_T25_stopping_a_message():
    text = "CFAB: session list opened."
    claude = json.loads(CLAUDE.block(text))
    assert (claude["decision"], claude["reason"]) == ("block", text)
    assert claude["hookSpecificOutput"] == {"hookEventName": "UserPromptSubmit", "suppressOriginalPrompt": True}
    assert json.loads(AGY.block(text)) == {"decision": "deny", "reason": text}
    native = json.loads(AGY.block(text, "native"))
    assert native["terminationBehavior"] == "terminate"
    assert native["injectSteps"] == [{"errorMessage": {"userMessage": text}}]


def test_R21_T26_doing_nothing():
    assert (CLAUDE.silent(), AGY.silent(), AGY.silent("native")) == ("", "", "{}")


@pytest.fixture
def open_files(tmp_path):
    folder = tmp_path / ".claude" / "sessions"

    def write(name, text):
        folder.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text(text)
    write.env = {"HOME": str(tmp_path)}
    return write


@pytest.mark.parametrize("form", [None, str, int])
def test_R21_T27_a_conversation_open_elsewhere(open_files, direct, form):
    pid = direct("claude").pid
    start = {} if form is None else {"procStart": form(procs.start_time(pid))}
    open_files("1.json", json.dumps({"sessionId": "c-1", "pid": pid, **start}))
    assert CLAUDE.open_elsewhere("c-1", open_files.env) == {"pid": pid}
    assert CLAUDE.open_elsewhere("c-2", open_files.env) is None


def test_a_file_whose_process_number_went_to_another_process(open_files, direct):
    open_files("1.json", json.dumps({"sessionId": "c-1", "pid": os.getpid()}))
    pid = direct("claude").pid
    open_files("2.json", json.dumps({"sessionId": "c-1", "pid": pid, "procStart": str(procs.start_time(pid) - 1)}))
    assert CLAUDE.open_elsewhere("c-1", open_files.env) is None


def test_R21_T28_not_open_without_a_live_process(open_files):
    assert CLAUDE.open_elsewhere("c-1", open_files.env) is None
    gone = subprocess.Popen(["true"])
    gone.wait()
    open_files("1.json", json.dumps({"sessionId": "c-1", "pid": gone.pid}))
    open_files("2.json", "{broken")
    open_files("3.json", json.dumps({"sessionId": "c-1", "pid": "7"}))
    assert CLAUDE.open_elsewhere("c-1", open_files.env) is None
    assert AGY.open_elsewhere("c-1", open_files.env) is None


def test_R21_T29_stopped_by_request():
    assert [CLAUDE.stopped_by_request(code) for code in (0, 1, 143, None)] == [False, False, True, False]
    assert not any(AGY.stopped_by_request(code) for code in (0, 1, 143))


def test_R21_T30_a_third_adapter_is_found_by_its_file_alone(tmp_path):
    import shutil

    copy = tmp_path / "runtime"
    shutil.copytree(SESSIONS_DIR / "cfab_sessions", copy / "cfab_sessions")
    shutil.copy(FAKE_AGENTS / "quill_adapter.py", copy / "cfab_sessions" / "adapters" / "quill.py")
    code = ("import sys; sys.path.insert(0, sys.argv[1]); from cfab_sessions import adapters;"
            "print([a.name for a in adapters.all_adapters()], adapters.by_program('quill').label)")
    done = subprocess.run([sys.executable, "-I", "-S", "-c", code, str(copy)], capture_output=True, text=True)
    assert done.stdout.strip() == "['agy', 'claude', 'quill'] Quill"
    assert isinstance(QUILL, _base.Adapter)


def _sources_outside(*excluded: str):
    for path in sorted(SESSIONS_DIR.rglob("*.py")):
        if not any(part in excluded for part in path.relative_to(SESSIONS_DIR).parts):
            yield path, path.read_text(encoding="utf-8")


def test_R21_T31_no_agents_name_outside_the_adapters():
    names = re.compile("|".join(
        rf"\b{re.escape(text)}\b" for each in (CLAUDE, AGY)
        for text in (each.program, each.label, each.conversation_env, each.label.split()[0].upper())), re.I)
    for path, text in _sources_outside("adapters"):
        assert not names.search(text), f"{path}: {names.search(text)}"


def test_R21_T32_linux_only_calls_in_one_module():
    for path, text in _sources_outside("procs.py"):
        for name in ("/proc", "SO_PEERCRED", "systemd-run"):
            assert name not in text, f"{path}: {name}"


ASKED = ["background", "foreground", "keyboard", "version", "status", "mode 2026", "attributes"]


@pytest.mark.parametrize("name", ["claude", "agy"])
def test_R21_T33_questions_in_one_write(direct, session_lab, name):
    terminal = direct(name)
    assert terminal.questions == ASKED
    whole = b"\x1b]11;?\x1b\\\x1b]10;?\x1b\\\x1b[?u\x1b[>q\x1b]7501;?\x1b\\\x1b[?2026$p\x1b[c"
    assert any(whole in read for read in terminal.reads)
    replies = [each["question"] for each in session_lab.agent_log(terminal.pid, "reply")]
    assert replies == ["background", "foreground", "keyboard", "version", "status", "synchronised", "attributes"]


@pytest.mark.parametrize("name", ["claude", "agy"])
def test_R21_T34_no_status_without_support(direct, session_lab, name):
    quiet, loud = direct(name, answers={"status": None}), direct(name)
    for terminal in (quiet, loud):
        terminal.line("hello")
        session_lab.wait_agent("turn", pid=terminal.pid)
        terminal.wait_text("answer 1: olleh")
    loud.wait(lambda t: "state=done" in t.screen.reports)
    assert quiet.screen.reports == [] and b"7501;state" not in quiet.output


REFUSING_HOOK = """#!/usr/bin/python3
import json, sys
given = json.load(sys.stdin)
prompt = given.get("prompt", given.get("lastUserInput"))
if prompt == "stop me":
    print(json.dumps(ANSWER))
"""


@pytest.mark.parametrize("name", ["claude", "agy"])
def test_R21_T35_a_refusing_hook(direct, session_lab, name):
    if name == "claude":
        folder = session_lab.home / ".claude/skills/refuser"
        (folder / ".claude-plugin").mkdir(parents=True)
        (folder / ".claude-plugin/plugin.json").write_text('{"name": "refuser"}')
        (folder / "hooks").mkdir()
        manifest = {"hooks": {"UserPromptSubmit": [{"hooks": [
            {"type": "command", "command": "/usr/bin/python3", "args": [str(folder / "hook")]}]}]}}
        (folder / "hooks/hooks.json").write_text(json.dumps(manifest))
    else:
        folder = session_lab.home / ".gemini/config/plugins/refuser"
        folder.mkdir(parents=True)
        base = "https://agent-plugins.org/schemas/1.1.0/"
        (folder / "plugin.json").write_text(json.dumps({"$schema": base + "plugin.schema.json", "name": "refuser"}))
        (folder / "hooks.json").write_text(json.dumps(
            {"$schema": base + "hooks.schema.json", "hooks": {"UserPromptSubmit": [{"command": "./hook"}]}}))
    answer = {"decision": "block" if name == "claude" else "deny", "reason": "no"}
    (folder / "hook").write_text(REFUSING_HOOK.replace("ANSWER", repr(answer)))
    (folder / "hook").chmod(0o755)
    terminal = direct(name)
    terminal.line("stop me")
    session_lab.wait_agent("refused", pid=terminal.pid)
    terminal.line("go on")
    assert session_lab.wait_agent("turn", pid=terminal.pid)["number"] == 1


def _end(terminal, how):
    if how == "SIGTERM":
        os.kill(terminal.pid, signal.SIGTERM)
    else:
        terminal.send(how)


@pytest.mark.parametrize("name", ["claude", "agy"])
@pytest.mark.parametrize("how, code", [("/exit\r", 0), ("\x03\x03", 0), ("\x04\x04", 0), ("crash 7\r", 7),
                                       ("SIGTERM", None)])
def test_R21_T36_exit_codes(direct, name, how, code):
    terminal = direct(name)
    _end(terminal, how)
    assert terminal.wait_exit() == ({"claude": 143, "agy": 0}[name] if code is None else code)
    assert terminal.left_on() == set() and terminal.settings_restored()


def test_R21_T37_modes_left_on(session_lab):
    terminal = session_lab.terminal(
        "printf", r"\033[?1000h\033[?2004h\033[?1049h\033[?2004l")
    terminal.wait_exit()
    assert terminal.left_on() == {"mouse reports", "second screen"}


def test_R21_T37_the_screen_model_follows_a_resize_and_a_redraw(direct, session_lab):
    terminal = direct("claude")
    for number in range(3):
        terminal.line(f"message {number}")
        session_lab.wait_agent("turn", count=number + 1, pid=terminal.pid)
    terminal.resize(80, 20)
    terminal.wait_text("[80x20]")
    wait_for(lambda: terminal.screen.text().count("you: message 2") == 1)
    assert terminal.screen.text().splitlines()[-2:] == ["[80x20]", ">"]
