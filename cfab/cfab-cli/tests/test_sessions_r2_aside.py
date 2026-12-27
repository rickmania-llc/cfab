"""Stepping aside: starts that are not held, starts that fail, and which session a process is in."""

from __future__ import annotations

import json
import os
import signal

import pytest

from cfab_cli.sessionlib import procs
from tests.session_lab import CLI_ROOT, PYTHON, SESSIONS_DIR, wait_for


def untouched(lab):
    return not os.path.exists(lab.places.state) and not os.path.exists(lab.places.runtime)


CASES = ["pipe", "file", "off", "flag", "no interpreter file", "no interpreter", "no run.py", "unreadable run.py"]


@pytest.mark.parametrize("case", CASES)
def test_R2_T1_the_shell_runs_the_agent_directly(session_lab, case):
    session_lab.install_agents()
    runtime = session_lab.deploy()
    command = {"pipe": "echo | claude x", "file": f"claude x > {session_lab.root}/out",
               "off": "CFAB_SESSIONS=off claude x"}.get(case, "claude x")
    if case == "flag":
        flag = session_lab.home / ".config/cfab/sessions.off"
        flag.parent.mkdir(parents=True)
        flag.touch()
    elif case == "no interpreter file":
        (runtime / "interpreter").unlink()
    elif case == "no interpreter":
        (runtime / "interpreter").write_text("/nothing/python3\n")
    elif case == "no run.py":
        (runtime / "run.py").unlink()
    elif case == "unreadable run.py":
        (runtime / "run.py").chmod(0)
    shell = session_lab.shell()
    shell.line(command)
    log = session_lab.wait_agent("start", "printed")
    assert log["argv"] == ["x"]
    assert log["parent"] == shell.process.pid or case == "pipe"
    wait_for(lambda: case in ("pipe", "file") or session_lab.agent_log(log["pid"], "ready"))
    assert len(session_lab.agent_pids()) == 1
    assert "cfab" not in shell.screen.text() and untouched(session_lab)


@pytest.mark.parametrize("program, arguments", [("claude", ["-p", "hi"]), ("claude", ["doctor"]),
                                                ("claude", ["--version"]), ("quill", ["x"])])
def test_R2_T2_the_launcher_runs_the_agent_directly(session_lab, program, arguments):
    session_lab.install_agents("claude", "quill")
    terminal = session_lab.start(program, *arguments)
    log = session_lab.wait_agent("start", "printed")
    assert (log["pid"], log["argv"]) == (terminal.process.pid, arguments)
    assert "cfab" not in terminal.screen.text() and untouched(session_lab)


def test_R2_T3_a_direct_start_leaves_no_trace(session_lab):
    session_lab.install_agents()
    env = session_lab.env(LANG=None)
    session_lab.start("claude", "-p", "hi", env=env)
    assert session_lab.wait_agent("printed")["env"] == env


def held(lab, *args, **options):
    terminal = lab.start("claude", *args, **options)
    lab.wait_agent("ready")
    return terminal


def test_R2_T4_a_start_inside_a_held_session(session_lab):
    session_lab.install_agents()
    session_lab.deploy()
    outer = held(session_lab)
    inner = session_lab.root / "inner"
    outer.line(f'run script -qec "{PYTHON} -I -S {session_lab.deployed}/run.py start claude inner" {inner} </dev/null')
    wait_for(lambda: len(session_lab.agent_pids()) == 2)
    pid = session_lab.agent_pids()[1]
    log = session_lab.wait_agent("start", pid=pid)
    assert log["env"]["CFAB_SESSION_ID"] == session_lab.sessions()[0]["id"]
    session_lab.wait_agent("ready", pid=pid)
    assert len(session_lab.sessions()) == 1
    assert log["parent"] != session_lab.sessions()[0]["helper"]["pid"]
    assert procs.signal_exact(procs.identity(pid), signal.SIGTERM)
    wait_for(lambda: session_lab.agent_log(session_lab.agent_pids()[0], "ran"), 20)


def test_R2_T5_a_left_over_variable(session_lab):
    session_lab.install_agents()
    held(session_lab, env=session_lab.env(CFAB_SESSION_ID="0123456789abcdef"))
    found = session_lab.wait_agent("start")["env"]["CFAB_SESSION_ID"]
    assert found == session_lab.sessions()[0]["id"] != "0123456789abcdef"


BROKEN = {
    "an import error": ({"questions": "raise ImportError('x')"}, "ImportError"),
    "an open folder": ({}, "is open to other users"),
    "a long path": ({"places": "SOCKET_PATH_LIMIT = 10"}, "the socket's path is"),
    "dies": ({"helper": "Helper.prepare = lambda *_: os._exit(1)"}, "does not answer"),
}


@pytest.mark.parametrize("case", BROKEN)
def test_R2_T6_one_line_and_the_agent(session_lab, case):
    session_lab.install_agents()
    patches, reason = BROKEN[case]
    if case == "an open folder":
        os.makedirs(session_lab.places.state, 0o755)
        os.chmod(session_lab.places.state, 0o755)
    env = session_lab.env(LANG=None)
    errors = session_lab.root / "errors"
    command = f'exec "{PYTHON}" -I -S "{session_lab.runtime_copy(**patches)}/run.py" start claude x 2>{errors}'
    terminal = session_lab.terminal("/bin/sh", "-c", command, env=env)
    log = session_lab.wait_agent("ready") and session_lab.wait_agent("start")
    line, = errors.read_text().splitlines()
    assert line.startswith("cfab: this session is not held (") and reason in line
    assert line.endswith("); starting claude directly")
    found = {key: value for key, value in log["env"].items() if key not in ("PWD", "OLDPWD", "SHLVL", "_")}
    assert (log["argv"], log["pid"], found) == (["x"], terminal.process.pid, env)
    assert len(session_lab.agent_pids()) == 1


def test_R2_T7_a_helper_that_does_not_answer(session_lab):
    session_lab.install_agents()
    pid_file = session_lab.root / "pid"
    runtime = session_lab.runtime_copy(
        helper=f"def _hang(*_):\n    open({str(pid_file)!r}, 'w').write(str(os.getpid()))\n    time.sleep(60)\n"
               "Helper.prepare = _hang")
    terminal = session_lab.start("claude", "x", runtime=runtime)
    wait_for(lambda: pid_file.exists() and pid_file.read_text())
    helper = procs.identity(int(pid_file.read_text()))
    assert session_lab.agent_pids() == []
    log = session_lab.wait_agent("start", limit=7)
    assert not procs.alive(helper)
    assert log["at"] - os.stat(pid_file).st_mtime > 4
    terminal.wait_text("starting claude directly")


STEPS = {
    "before ready": "if word == 'ready': _stop()\n    _say(self, word, **more)",
    "after ready": "_say(self, word, **more)\n    if word == 'ready': _stop()",
    "before started": "if word == 'started': _stop()\n    _say(self, word, **more)",
    "after the hello": "_say(self, word, **more)",
}


@pytest.mark.parametrize("number", ["SIGKILL", "SIGSTOP"])
@pytest.mark.parametrize("step", STEPS)
def test_R2_T8_never_two_agents_and_never_none(session_lab, step, number):
    session_lab.install_agents()
    code = (f"_say = Helper.say\ndef _stop():\n    os.kill(os.getpid(), signal.{number})\n"
            f"def say(self, word, **more):\n    {STEPS[step]}\nHelper.say = say\n")
    if step == "after the hello":
        code += ("_attach = Helper._attach\ndef attach(self, window, hello):\n    _attach(self, window, hello)\n"
                 "    _stop()\nHelper._attach = attach\n")
    terminal = session_lab.start("claude", "x", runtime=session_lab.runtime_copy(helper=code))
    known = {}

    def only_one_and_ready():
        for pid in session_lab.agent_pids():
            known.setdefault(pid, procs.identity(pid))
        running = [pid for pid, who in known.items() if procs.alive(who)]
        assert len(running) < 2
        return session_lab.agent_log(terminal.process.pid, "ready")

    wait_for(only_one_and_ready, 15)
    assert "starting claude directly" in terminal.screen.text()


def test_R2_T9_no_direct_start_once_the_agent_runs(session_lab):
    session_lab.install_agents()
    code = ("_say = Helper.say\ndef say(self, word, **more):\n    _say(self, word, **more)\n"
            "    if word == 'started': os.kill(os.getpid(), signal.SIGKILL)\nHelper.say = say")
    terminal = session_lab.start("claude", "x", runtime=session_lab.runtime_copy(helper=code))
    assert terminal.wait_exit() == 1
    assert len(session_lab.agent_pids()) <= 1 and terminal.settings_restored() and terminal.left_on() == set()
    assert "directly" not in terminal.screen.text()


# The helper looks again only when the agent has ended, as on a computer that is busy.
LATE = ("_attach = Helper._attach\ndef attach(self, window, hello):\n    _attach(self, window, hello)\n"
        "    if self.go < 0: os.waitid(os.P_PID, self.agent_pid, os.WEXITED | os.WNOWAIT)\nHelper._attach = attach\n")


@pytest.mark.parametrize("code", [0, 3])
def test_R2_an_agent_that_ends_at_once_runs_once(session_lab, code):
    session_lab.stub("claude", f"echo ran; exit {code}")
    terminal = session_lab.start("claude", "x", runtime=session_lab.runtime_copy(helper=LATE))
    assert terminal.wait_exit() == code
    assert session_lab.stub_log("claude") == ["x"]
    assert terminal.screen.text().split() == ["ran"] and terminal.settings_restored()


def test_R2_an_agent_that_was_stopped_before_its_start_is_started_directly(session_lab):
    session_lab.install_agents()
    code = ("_ready = Helper.say\ndef say(self, word, **more):\n    _ready(self, word, **more)\n"
            "    if word == 'ready': os.kill(self.agent_pid, signal.SIGKILL)\nHelper.say = say\n")
    terminal = session_lab.start("claude", "x", runtime=session_lab.runtime_copy(helper=code))
    assert session_lab.wait_agent("ready") and session_lab.agent_pids() == [terminal.process.pid]


def test_R2_T10_the_terminal_of_before(session_lab):
    session_lab.install_agents()
    terminal = session_lab.start("claude", runtime=session_lab.runtime_copy(helper="Helper.prepare = lambda *_: os._exit(1)"))
    log = session_lab.wait_agent("start")
    before = terminal.before[:6] + [[bytes(each) if isinstance(each, bytes) else each for each in terminal.before[6]]]
    assert log["settings"] == repr(before)


def test_R2_T11_a_program_that_cannot_run(session_lab):
    path = session_lab.bin / "claude"
    path.write_text("#!/nothing/node\n")
    path.chmod(0o755)
    terminal = session_lab.start("claude")
    assert terminal.wait_exit() == 127
    assert f"{path}: No such file or directory" in terminal.screen.text().replace("\n", "")
    assert "not held" not in terminal.screen.text()


def test_R2_T12_the_function_can_be_bypassed(session_lab):
    session_lab.install_agents()
    session_lab.deploy()
    shell = session_lab.shell()
    shell.line("command claude")
    assert session_lab.wait_agent("ready") and session_lab.wait_agent("start")["parent"] == shell.process.pid
    assert untouched(session_lab)


ASK = f"""
import json, os, sys
sys.path.insert(0, {str(CLI_ROOT)!r})
from cfab_cli.sessionlib import join, places
found = join.find(places.resolve(), os.environ)
print(json.dumps([found.session, found.agent and found.agent["name"]]))
"""


@pytest.fixture
def ask(session_lab):
    """A script that says which session it is in."""
    path = session_lab.root / "ask.py"
    path.write_text(ASK)
    return f"/usr/bin/python3 {path}"


def answer(lab, terminal, command, pid=None):
    count = len(lab.agent_log(pid or lab.agent_pids()[0], "ran"))
    terminal.line(f"run {command}")
    ran = lab.wait_agent("ran", count=count + 1, pid=pid or lab.agent_pids()[0])
    assert ran["code"] == 0, ran["err"]
    return json.loads(ran["out"].splitlines()[-1])


def test_R2_T13_a_session_is_found_by_its_ancestors(session_lab, ask):
    session_lab.install_agents()
    terminal = held(session_lab)
    assert answer(session_lab, terminal, f"sh -c 'sh -c \"{ask}; :\"; :'")[0] == session_lab.sessions()[0]["id"]


def test_R2_T14_an_agent_inside_the_session(session_lab, ask):
    session_lab.install_agents()
    terminal = held(session_lab)
    assert answer(session_lab, terminal, f"claude -p 'run {ask}' </dev/null")[0] is None


def test_R2_T15_a_script_in_the_agents_place(session_lab, ask):
    session_lab.install_agents()
    real = session_lab.root / "real"
    real.mkdir()
    (session_lab.bin / "claude").rename(real / "claude")
    wrapper = session_lab.bin / "claude"
    wrapper.write_text(f'#!/bin/sh\n"{real}/claude" "$@"\n')
    wrapper.chmod(0o755)
    terminal = held(session_lab)
    session = session_lab.sessions()[0]
    assert session["agent"]["pid"] != session_lab.agent_pids()[0]
    assert answer(session_lab, terminal, ask)[0] == session["id"]
    inner = f"{real}/claude -p 'run {ask}' </dev/null"
    assert answer(session_lab, terminal, inner)[0] is None


def outside(lab, command, **env):
    """Run a command below no agent: the tests themselves may run in one."""
    number = len(list(lab.root.glob("outside-*.sh")))
    script, go, out = (lab.root / f"outside-{number}{end}" for end in (".sh", ".go", ".out"))
    script.write_text(f"while [ ! -e {go} ]; do sleep 0.01; done\n({command}) > {out}.part 2>&1\nmv {out}.part {out}\n")
    lab.popen(["setsid", "-f", "/bin/sh", script], env=lab.env(**env)).wait()
    go.touch()
    return json.loads(wait_for(lambda: out.exists() and out.read_text()).splitlines()[-1])


def test_R2_T16_a_detached_process_is_found_by_its_conversation(session_lab, ask):
    session_lab.install_agents()
    first = session_lab.hold(conversation="c-1")
    assert outside(session_lab, ask, CLAUDE_CODE_SESSION_ID="c-1") == [first.id, None]
    assert outside(session_lab, ask, CLAUDE_CODE_SESSION_ID="c-0") == [None, None]
    assert outside(session_lab, ask, ANTIGRAVITY_CONVERSATION_ID="c-1") == [None, None]


def test_R2_T17_another_store_or_state_directory(session_lab, ask):
    session_lab.install_agents()
    terminal = held(session_lab)
    assert answer(session_lab, terminal, f"env CFAB_DIR=/nothing {ask}")[0] is None
    assert answer(session_lab, terminal, f"env XDG_STATE_HOME={session_lab.root}/other {ask}")[0] is None
    assert answer(session_lab, terminal, f"env CFAB_DIR={session_lab.store}/ {ask}")[0] is not None


def test_R2_T18_no_agent_above(session_lab, ask):
    assert outside(session_lab, ask) == [None, None]
    assert untouched(session_lab)


def test_an_agent_without_a_session_is_named(session_lab, ask):
    session_lab.install_agents()
    session_lab.terminal(session_lab.bin / "claude")
    session_lab.wait_agent("ready")
    terminal = session_lab.terminals[-1]
    assert answer(session_lab, terminal, ask) == [None, "claude"]


def test_a_program_that_is_not_there(session_lab):
    terminal = session_lab.start("claude")
    assert terminal.wait_exit() == 127
    assert "claude: command not found" in terminal.screen.text()


def test_a_file_the_user_may_not_run(session_lab):
    folder = session_lab.bin / "claude"
    folder.write_text("#!/bin/sh\n")
    folder.chmod(0o755)
    interpreter = session_lab.root / "locked"
    interpreter.write_text("x")
    folder.write_text(f"#!{interpreter}\n")
    terminal = session_lab.start("claude")
    assert terminal.wait_exit() == 126
    assert "Permission denied" in terminal.screen.text()


@pytest.mark.parametrize("form", ["--settings <(echo '{}')", "--settings=/proc/self/fd/9"])
def test_an_argument_that_is_an_open_file_of_the_shell(session_lab, form):
    session_lab.install_agents()
    terminal = session_lab.terminal(
        "/bin/bash", "-c", f'exec 9</dev/null; {PYTHON} -I -S {SESSIONS_DIR}/run.py start claude {form}; true',
        cols=300)
    session_lab.wait_agent("ready")
    terminal.wait_text("not held (it reads an open file of this shell); starting claude directly")
    assert session_lab.sessions() == []
