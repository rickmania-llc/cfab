"""A held start from the user's side: what reaches the agent, and what comes back to the terminal."""

from __future__ import annotations

import json
import os
import re
import signal
import socket
import termios

import pytest

from cfab_cli.sessionlib import procs, questions, screen, wire
from cfab_cli.sessionlib import window as window_mod
from tests.session_lab import FAKE_AGENTS, PYTHON, SESSIONS_DIR, wait_for
from tests.test_sessions_r4_wire import stored_frames


def first(lab, event="start"):
    return lab.wait_agent(event)


def typed_bytes(lab, wanted: bytes, limit=10.0):
    """Wait until the newest agent has read *wanted*; everything it read."""
    pid = lab.agent_pids()[-1]
    return wait_for(lambda: wanted in (found := lab.agent_bytes(pid, "in")) and found, limit, repr(wanted[:40]))


def ready(lab, terminal):
    lab.wait_agent("ready")
    terminal.wait_text("[")
    return terminal


def held_by(lab):
    log = first(lab)
    return procs.identity(log["parent"]) is not None and log["parent"] == lab.sessions()[-1]["helper"]["pid"]


def test_R1_T1_arguments_arrive_unchanged(session_lab):
    session_lab.install_agents()
    session_lab.deploy()
    shell = session_lab.shell()
    shell.line(r"""claude 'a b' "it's" 'say "x"' $'line1\nline2' '' $'na\xc3\xafve-\xc3\xa9' $'\xff'""")
    ready(session_lab, shell)
    assert first(session_lab)["argv"] == ["a b", "it's", 'say "x"', "line1\nline2", "", "naïve-é", "\udcff"]
    assert held_by(session_lab)


def test_R1_T2_the_environment_arrives_unchanged_but_for_one_variable(session_lab):
    session_lab.install_agents()
    env = session_lab.env(LANG=None, CFAB_SESSIONS="on", X="1")
    ready(session_lab, session_lab.start(env=env))
    found = first(session_lab)["env"]
    assert re.fullmatch(r"[0-9a-f]{16}", found.pop("CFAB_SESSION_ID"))
    assert found == env


def test_R1_T3_folder_umask_limits_and_priority(session_lab):
    session_lab.install_agents()
    folder = session_lab.root / "a b"
    folder.mkdir()
    script = f'umask 027; ulimit -n 512; exec nice -n 5 "{PYTHON}" -I -S "{SESSIONS_DIR}/run.py" start claude'
    ready(session_lab, session_lab.terminal("/bin/bash", "-c", script, cwd=str(folder)))
    log = first(session_lab)
    assert (log["cwd"], log["umask"], log["limits"]["RLIMIT_NOFILE"], log["nice"]) == (str(folder), 0o27, [512, 512], 5)


def test_R1_T4_no_ignored_signals_and_no_open_files(session_lab):
    path = session_lab.bin / "claude"
    path.write_text('#!/bin/sh\ngrep SigIgn /proc/$$/status\nls -l /proc/$$/fd\nread end\n')
    path.chmod(0o755)
    terminal = session_lab.start()
    terminal.wait(lambda t: re.search(r" 2 -> /dev/pts/\d+", t.screen.text()))
    text = terminal.screen.text()
    ignored = int(re.search(r"SigIgn:\s+(\w+)", text)[1], 16)
    assert not [number for number in (signal.SIGPIPE, signal.SIGXFSZ, signal.SIGTTOU) if ignored >> (number - 1) & 1]
    files = {number: target for number, target in re.findall(r" (\d+) -> (\S+)", text) if number != "10"}
    # The shell opens its own script as number 10; everything else was given to it.
    assert set(files) - {"255"} == {"0", "1", "2"}
    assert all(target.startswith("/dev/pts/") for target in files.values())
    terminal.line("")
    terminal.wait_exit()


def test_R1_T5_the_terminal_inside_equals_the_one_outside(session_lab):
    session_lab.install_agents()
    options = {"cols": 97, "rows": 31, "pixels": (970, 620)}
    direct = session_lab.terminal("/bin/bash", "-c", "stty erase ^H; exec claude", **options)
    outside = ready(session_lab, direct) and first(session_lab)
    direct.line("/exit")
    direct.wait_exit()
    command = f'stty erase ^H; exec {PYTHON} -I -S "{SESSIONS_DIR}/run.py" start claude'
    session_lab.terminal("/bin/bash", "-c", command, **options)
    wait_for(lambda: len(session_lab.agent_pids()) == 2)
    inside = first(session_lab)
    assert inside["settings"] == outside["settings"]
    assert inside["size"] == outside["size"] == [97, 31, 970, 620]


def test_R1_T6_a_resize_reaches_the_agent(session_lab):
    session_lab.install_agents()
    terminal = ready(session_lab, session_lab.start())
    terminal.resize(90, 25)
    wait_for(lambda: session_lab.wait_agent("drawn")["cols"] == 90)
    drawn = session_lab.wait_agent("drawn")
    assert (drawn["cols"], drawn["rows"]) == (90, 25)
    terminal.wait_text("[90x25]")


@pytest.mark.parametrize("command, code", [("/exit", 0), ("crash 1", 1), ("crash 7", 7), (None, 137)])
def test_R1_T7_the_exit_code_is_the_agents(session_lab, command, code):
    session_lab.install_agents()
    session_lab.deploy()
    shell = session_lab.shell()
    shell.line("claude")
    ready(session_lab, shell)
    if command:
        shell.line(command)
    else:
        assert procs.signal_exact(session_lab.sessions()[0]["agent"], signal.SIGKILL)
    shell.wait(lambda t: t.settings_restored() or t.foreground() == t.process.pid)
    shell.line("echo code=$?")
    shell.wait_text(f"code={code}\n")


WITHOUT = re.compile(b"|".join(re.escape(each) for each in (
    b"\x1b]11;?\x1b\\", b"\x1b]10;?\x1b\\", b"\x1b[?u", b"\x1b[>q", b"\x1b]7501;?\x1b\\", b"\x1b[?2026$p", b"\x1b[c",
    b"\x1b[?1004h", b"\x1b[?1004l")))


@pytest.mark.parametrize("name", ["claude", "agy"])
def test_R1_T8_the_output_equals_the_plain_agents(session_lab, name):
    session_lab.install_agents()

    def session(terminal, count):
        wait_for(lambda: len(session_lab.agent_pids()) == count)
        session_lab.wait_agent("ready")
        terminal.line("one")
        session_lab.wait_agent("turn")
        terminal.line("split")
        terminal.wait_text("split it")
        terminal.line("/exit")
        terminal.wait_exit()
        return terminal.output

    direct = session(session_lab.terminal(session_lab.bin / name), 1)
    held = session(session_lab.start(name), 2)
    begun = held.index(questions.FACT_QUESTIONS) + len(questions.FACT_QUESTIONS)
    assert held[begun:held.rindex(screen.RESET)].replace(b"\x1b[?1004h", b"") == WITHOUT.sub(b"", direct)


@pytest.mark.parametrize("supported", [False, True])
def test_R1_T9_status_reports_only_where_they_are_known(session_lab, supported):
    session_lab.install_agents()
    terminal = ready(session_lab, session_lab.start(answers={} if supported else {"status": None}))
    terminal.line("ask")
    terminal.wait_text("allow this")
    assert (b"\x1b]7501;state=blocked:kind=permission\x1b\\" in terminal.output) is supported
    assert supported or terminal.screen.reports == []


@pytest.mark.parametrize("cut", [False, True])
def test_R1_T10_keys_arrive_byte_for_byte(session_lab, cut):
    session_lab.install_agents()
    terminal = ready(session_lab, session_lab.start())
    keys = [b"ab", b"\x1b[A", b"\x1bx", b"\x1b[<0;10;5M", b"\x1b[15~"]
    for key in keys:
        if cut:
            terminal.send(key[:-1])
            typed_before = session_lab.agent_bytes(session_lab.agent_pids()[-1], "in")
            terminal.wait(lambda t: not t._to_send)
            assert typed_before is not None
            terminal.send(key[-1:])
        else:
            terminal.send(key)
    read = typed_bytes(session_lab, b"\x1b[15~")
    assert b"".join(keys) in read


def test_R1_T11_a_large_paste_arrives_whole(session_lab):
    session_lab.install_agents()
    terminal = ready(session_lab, session_lab.start())
    text = b"".join(b"%07d " % number for number in range(131072))
    assert len(text) == 1048576
    terminal.send(b"\x1b[200~" + text + b"\x1b[201~")
    read = typed_bytes(session_lab, b"\x1b[201~", 60)
    assert read.endswith(b"\x1b[200~" + text + b"\x1b[201~")
    assert read.count(b"\x1b[200~") == 1


def test_R1_T12_a_lone_escape(session_lab):
    session_lab.install_agents()
    terminal = ready(session_lab, session_lab.start())
    before = session_lab.agent_bytes(session_lab.agent_pids()[-1], "in")
    terminal.send(b"\x1b")
    wait_for(lambda: session_lab.agent_bytes(session_lab.agent_pids()[-1], "in") == before + b"\x1b", 1)


def test_R1_T13_the_agent_does_not_wait_for_facts(session_lab):
    session_lab.install_agents()
    session_lab.start(answers=dict.fromkeys(("background", "foreground", "cursor colour", "keyboard", "version",
                                             "secondary", "attributes", "status"), None) | {"modes": False})
    log = first(session_lab)
    answered = session_lab.wait_agent("reply")
    assert answered["at"] - log["at"] > 0.7


def test_R1_T14_early_keys_and_no_replies(session_lab):
    session_lab.install_agents()
    terminal = session_lab.start()
    terminal.send("hello")
    ready(session_lab, terminal)
    terminal.wait_text("> hello")
    read = session_lab.agent_bytes(session_lab.agent_pids()[-1], "in")
    replies = b"".join(bytes.fromhex(each["data"]) for each in session_lab.agent_log(session_lab.agent_pids()[-1], "reply"))
    assert sorted(read) == sorted(b"hello" + replies)
    assert b"\x1b[>41;354;0c" not in read


def test_R1_T15_the_title_is_put_back(session_lab):
    session_lab.install_agents()
    terminal = session_lab.terminal("/bin/bash", "-c", f'printf "\\033]0;shell\\007"; exec {PYTHON} -I -S '
                                    f'"{SESSIONS_DIR}/run.py" start claude')
    ready(session_lab, terminal)
    terminal.line("raw " + b"\x1b]0;agent\x07".hex())
    terminal.wait(lambda t: t.screen.title == "agent")
    terminal.line("/exit")
    terminal.wait_exit()
    assert terminal.screen.title == "shell"


@pytest.mark.parametrize("alternate", [False, True])
def test_R1_T16_suspending_and_coming_back(session_lab, alternate):
    session_lab.install_agents()
    session_lab.configure_agents(alternate=alternate)
    session_lab.deploy()
    shell = session_lab.shell()
    prompt = shell.settings()
    shell.line("claude")
    ready(session_lab, shell)
    for number in range(16):
        shell.line(f"text {number}")
        shell.wait_text(f"you: text {number}")
        session_lab.wait_agent("turn", count=number + 1)
    shell.wait_text("answer 16")
    before = shell.screen.text()
    shell.send(b"\x1a")
    shell.wait(lambda t: t.foreground() == t.process.pid and "Stopped" in t.screen.text())
    shell.line("echo still $((40 + 2))")
    shell.wait_text("still 42")
    assert shell.settings() == prompt
    shell.line("fg")
    shell.wait(lambda t: t.screen.text() == before, what="the picture of before")
    assert "Stopped" not in shell.screen.text()


def test_R1_T17_the_others_notice_nothing_of_a_suspension(session_lab):
    session_lab.install_agents()
    terminal = ready(session_lab, session_lab.start())
    held = session_lab.sessions()[0]
    from tests.session_lab import Client

    second = Client(held["helper"]["socket"]).hello()
    session_lab.clients.append(second)
    second.wait_output("[100x30]")
    terminal.send(b"\x1a")
    session_lab.wait_agent("continued")
    for number in range(1, 6):
        second.type(f"raw {f'tick-{number}'.encode().hex()}\r")
        second.wait_output(f"tick-{number}")
    assert second.named("suspend") == [] and not second.ended


def test_R1_T18_a_lost_helper(session_lab):
    session_lab.install_agents()
    session_lab.configure_agents(alternate=True)
    terminal = ready(session_lab, session_lab.start())
    assert terminal.left_on() >= {"second screen", "mouse reports", "paste"}
    assert procs.signal_exact(session_lab.sessions()[0]["helper"], signal.SIGKILL)
    assert terminal.wait_exit() == 1
    assert terminal.settings_restored() and terminal.left_on() == set()


def test_R1_T19_the_program_the_shell_would_find(session_lab):
    session_lab.install_agents()
    other = session_lab.root / "first"
    other.mkdir()
    (other / "claude").write_text("not a program")
    env = session_lab.env(PATH=f"{other}:{session_lab.bin}:/usr/bin:/bin")
    ready(session_lab, session_lab.start(env=env))
    assert len(session_lab.agent_pids()) == 1


def _in_shell(lab, command="claude", **files):
    lab.install_agents()
    lab.deploy()
    shell = lab.shell(**files)
    assert "error" not in shell.screen.text() and "not found" not in shell.screen.text()
    shell.line(command)
    return shell


def test_R1_T20_an_alias_of_the_same_name(session_lab):
    ready(session_lab, _in_shell(session_lab, before="alias claude='claude --model opus'"))
    assert first(session_lab)["argv"] == ["--model", "opus"] and held_by(session_lab)


def test_R1_T21_an_alias_of_another_name(session_lab):
    ready(session_lab, _in_shell(session_lab, "yolo", after="alias yolo='VAR=1 claude --dangerously-skip-permissions'"))
    log = first(session_lab)
    assert log["argv"] == ["--dangerously-skip-permissions"] and log["env"]["VAR"] == "1" and held_by(session_lab)


def test_R1_T22_the_users_own_function(session_lab):
    shell = _in_shell(session_lab, before="claude() { echo my own; }")
    shell.wait_text("my own")
    assert session_lab.agent_pids() == [] and session_lab.sessions() == []


def test_R1_T23_a_script_is_not_affected(session_lab):
    session_lab.install_agents()
    session_lab.deploy()
    script = session_lab.root / "script.sh"
    script.write_text(f'. "{session_lab.deployed}/shell.sh"\nclaude\n:\n')
    terminal = session_lab.terminal("/bin/bash", script)
    ready(session_lab, terminal)
    assert first(session_lab)["parent"] == terminal.process.pid
    assert not os.path.exists(session_lab.places.live)


def test_R1_T24_reading_it_twice(session_lab):
    session_lab.deploy()
    shell = _in_shell(session_lab, before=f'. "{session_lab.deployed}/shell.sh"')
    ready(session_lab, shell)
    assert held_by(session_lab) and len(session_lab.agent_pids()) == 1


def test_R1_T25_nothing_else_changes_in_the_shell(session_lab):
    session_lab.install_agents()
    session_lab.deploy()
    state = "{ set +o; shopt; trap; echo \"$PATH\"; } > "
    session_lab.shell(before=f"{state}{session_lab.root}/one; compgen -A function > {session_lab.root}/f1",
                      after=f"{state}{session_lab.root}/two; compgen -A function > {session_lab.root}/f2")
    one, two, f1, f2 = (session_lab.root / name for name in ("one", "two", "f1", "f2"))
    assert one.read_text() == two.read_text()
    assert set(f2.read_text().split()) - set(f1.read_text().split()) == {"claude", "agy"}


@pytest.mark.skipif(not os.path.exists("/usr/bin/zsh"), reason="there is no zsh here")
def test_R1_T26_the_functions_work_in_zsh(session_lab):
    session_lab.install_agents()
    session_lab.deploy()
    (session_lab.home / ".zshrc").write_text(
        f"PS1='$ '\nalias claude='claude --model opus'\n. \"{session_lab.deployed}/shell.sh\"\n")
    shell = session_lab.terminal("/usr/bin/zsh", "-i")
    shell.wait_text("$")
    shell.line("claude")
    ready(session_lab, shell)
    assert first(session_lab)["argv"] == ["--model", "opus"] and held_by(session_lab)


def test_R1_T27_a_made_up_agent(session_lab):
    session_lab.install_agents("quill")
    runtime = session_lab.runtime_copy()
    (runtime / "cfab_sessions/adapters/quill.py").write_bytes((FAKE_AGENTS / "quill_adapter.py").read_bytes())
    terminal = ready(session_lab, session_lab.start("quill", runtime=runtime))
    assert held_by(session_lab)
    terminal.line("some text")
    terminal.wait_text("you: some text")
    terminal.line("crash 3")
    assert terminal.wait_exit() == 3


DRIVER = """
import sys
sys.path.insert(0, {folder!r})
from cfab_sessions import wire
from cfab_sessions.terminal import Terminal
from cfab_sessions.window import Window
terminal = Terminal()
end = Window(terminal, wire.connect({path!r}, 5), "ctrl+\\\\", lambda: None).run()
terminal.restore()
sys.exit(end.code)
"""


class FakeHelper:
    """A helper's end of one connection, played by the test."""

    def __init__(self, lab, **options):
        path = str(lab.runtime_root / "played.sock")
        server = wire.listen(path)
        self.terminal = lab.terminal(PYTHON, "-I", "-S", "-c", DRIVER.format(folder=str(SESSIONS_DIR), path=path),
                                     **options)
        wait_for(lambda: self._accept(server), what="the window")
        server.close()
        self.connection.settimeout(0.01)
        self.decoder, self.frames = wire.Decoder(), []

    def _accept(self, server):
        self.connection = wire.accept(server)
        return self.connection

    def send(self, kind, payload):
        self.connection.sendall(wire.frame(kind, payload.encode() if isinstance(payload, str) else payload))

    def say(self, name, **fields):
        self.connection.sendall(wire.message(name, "helper", **fields))

    def heard(self, name=None, kind="J"):
        try:
            self.frames += self.decoder.feed(self.connection.recv(65536))
        except (TimeoutError, ConnectionResetError):
            pass
        found = [payload if kind != "J" else json.loads(payload) for each, payload in self.frames if each == kind]
        return [each for each in found if name is None or each["t"] == name]

    def wait(self, name=None, count=1, kind="J"):
        return wait_for(lambda: len(found := self.heard(name, kind)) >= count and found, what=str(name or kind))


def test_R1_T28_the_window_keeps_to_the_stored_conversation(session_lab):
    helper = FakeHelper(session_lab, cols=120, rows=40)
    stored = {each["payload"]: each for each in stored_frames("window") if each["from"] == "window"}
    named = {json.loads(each["payload"])["t"]: json.loads(each["payload"]) for each in stored.values()
             if each["type"] == "J"}
    hello = helper.wait("hello")[0]
    assert set(named["hello"]) == set(hello)
    assert {key: hello[key] for key in ("proto", "role", "cols", "rows")} == {"proto": 1, "role": "drive", "cols": 120,
                                                                               "rows": 40}
    for each in stored_frames("window"):
        if each["from"] != "helper":
            continue
        helper.send(each["type"], each["payload"])
        name = json.loads(each["payload"])["t"] if each["type"] == "J" else None
        if name == "welcome":
            facts = helper.wait("facts")[-1]
            assert set(facts) == set(named["facts"])
            wait_for(lambda: helper.heard("facts")[-1]["complete"])
            helper.terminal.send("hello\r")
            assert helper.wait(kind="K") == [b"hello\r"]
            helper.terminal.send("\x1b[<35;10;5M")
            assert helper.wait(kind="P") == [b"\x1b[<35;10;5M"]
        elif name == "ask":
            assert re.fullmatch(rb"\x1b\[\d+;\d+R", helper.wait(kind="A")[0])
        elif name == "suspend":
            assert helper.wait("pause") and helper.wait("resume")
        elif name == "open_list":
            assert helper.wait("pause", 2) and helper.wait("resume", 2)
    assert helper.terminal.wait_exit() == 0
    assert helper.terminal.settings_restored() and helper.terminal.left_on() == set()


def test_a_window_without_an_answer_ends(session_lab, monkeypatch):
    helper = FakeHelper(session_lab)
    helper.wait("hello")
    helper.say("refuse", reason="proto", message="this session speaks protocol 3", proto=3, min_proto=3)
    assert helper.terminal.wait_exit() == 1
    assert "speaks protocol 3" in helper.terminal.screen.text()
    assert helper.terminal.settings_restored()


def test_a_notice_and_unknown_messages(session_lab):
    helper = FakeHelper(session_lab)
    helper.say("welcome", proto=1, session="3f9a1c0b7d2e4f68", agent="claude", version="1", cols=100, rows=30,
               registered=False, status={})
    helper.send("J", '{"t": "sparkle"}')
    helper.say("notice", text="one\x1b[31m line")
    helper.terminal.wait_text("one[31m line")
    helper.say("exit", code=None, signal="SIGTERM", how="unexpected")
    assert helper.terminal.wait_exit() == 143


def test_the_line_of_a_parked_window():
    assert window_mod.parked_line((120, 40)) == (
        "This session is 120x40 in another window. Press any key to use it at this size.")


def test_R1_the_terminal_is_asked_while_the_helper_starts(session_lab):
    session_lab.install_agents()
    slow = session_lab.runtime_copy(helper="_prepare = Helper.prepare\ndef _late(*given):\n    time.sleep(1)\n"
                                           "    _prepare(*given)\nHelper.prepare = _late")
    terminal = session_lab.start(runtime=slow)
    terminal.wait(lambda each: "attributes" in each.questions, 0.9)
    assert session_lab.agent_pids() == []
    ready(session_lab, terminal)


@pytest.mark.parametrize("delay, took", [(0, 0), (0.3, 0), (0, 1.3)])
def test_R1_a_start_that_fails_leaves_no_answers_behind(session_lab, delay, took):
    session_lab.install_agents()
    broken = session_lab.runtime_copy(helper=f"Helper.prepare = lambda *_: (time.sleep({took}), os._exit(1))")
    terminal = session_lab.terminal(
        "/bin/bash", "-c", f'printf "\\033]0;shell\\007"; exec {PYTHON} -I -S "{broken}/run.py" start claude', delay=delay)
    session_lab.wait_agent("ready")
    terminal.wait_text("starting claude directly")
    terminal.line("typed")
    session_lab.wait_agent("line")
    pid = session_lab.agent_pids()[-1]
    replies = b"".join(bytes.fromhex(each["data"]) for each in session_lab.agent_log(pid, "reply"))
    assert sorted(session_lab.agent_bytes(pid, "in")) == sorted(b"typed\r" + replies)
    assert terminal.screen.title == "shell"
