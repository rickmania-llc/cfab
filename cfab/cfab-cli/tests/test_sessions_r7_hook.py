"""The hook as the agents run it: quick, silent and successful whatever happens."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from cfab_cli.sessionlib import commands, procs, records, wire
from cfab_cli.sessionlib import live as live_mod
from cfab_cli.sessionlib import places as places_mod
from tests.session_lab import PYTHON, SESSIONS_DIR, wait_for

FORMS = {"claude": ("claude", ""), "1.1": ("agy", "1.1"), "native": ("agy", "native")}
SILENT = {"claude": "", "1.1": "", "native": "{}"}


def given(form, text="please fix MARKER", conversation="c-1"):
    if form == "native":
        return {"hookEventName": "PreInvocation", "conversationId": conversation, "lastUserInput": text, "cwd": "/",
                "invocationNum": 0}
    return {"hook_event_name": "UserPromptSubmit", "session_id": conversation, "prompt": text, "cwd": "/"}


class Below:
    """A process that counts as an agent, runs the hook below itself and hands back how that went."""

    CODE = ("import json, os, subprocess, sys, time\n"
            "job = json.load(open(sys.argv[-1]))\n"
            "stdin = {'open': subprocess.PIPE, 'data': open(job['input'], 'rb')}[job['stdin']]\n"
            "if job['gone']: os.mkdir('gone'); os.chdir('gone'); os.rmdir('../gone')\n"
            "begun = time.monotonic()\n"
            "p = subprocess.Popen(job['command'], stdin=stdin, stdout=subprocess.PIPE, stderr=subprocess.PIPE)\n"
            "out = p.stdout.read(); err = p.stderr.read(); code = p.wait()\n"
            "json.dump([code, out.decode(), err.decode(), time.monotonic() - begun], open(job['output'], 'w'))\n")

    def __init__(self, lab, session=True):
        self.lab = lab
        self.session = session
        self.server = None
        self.count = 0

    def listen(self):
        places_mod.prepare(self.lab.places)
        self.server = wire.listen(self.lab.places.socket("3f9a1c0b7d2e4f68"))

    def run(self, form, raw, *, stdin="data", gone=False, cwd=None, runtime=SESSIONS_DIR, code=None, env=None):
        """Run the hook with *raw* as its input; the exit code, both outputs and the time it took."""
        self.count += 1
        agent, name = FORMS[form]
        root = self.lab.root
        program = root / f"agent-{agent}" / agent
        program.parent.mkdir(exist_ok=True)
        program.write_text(self.CODE)
        files = {key: str(root / f"{key}-{self.count}") for key in ("input", "output", "job")}
        Path(files["input"]).write_bytes(raw if isinstance(raw, bytes) else json.dumps(raw).encode())
        command = [PYTHON, "-I", "-S", *(["-c", code] if code else [str(runtime / "hook.py")]), agent, name]
        gate = root / f"gate-{self.count}"
        Path(files["job"]).write_text(json.dumps({**files, "command": command, "stdin": stdin, "gone": gone}))
        # The agent waits until the test has written the files that name its process.
        started = self.lab.popen(["/bin/sh", "-c", f'while [ ! -e "{gate}" ]; do sleep 0.005; done; exec '
                                                   f'"{PYTHON}" "{program}" "{files["job"]}"'],
                                 cwd=str(cwd or self.lab.work), env=env or self.lab.env())
        if self.session:
            self.name_session(agent, procs.identity(started.pid))
        gate.touch()
        started.wait(timeout=20)
        return json.loads(Path(files["output"]).read_text())

    def name_session(self, agent, who):
        here = self.lab.places
        me = procs.identity(os.getpid())
        helper = {"pid": me["pid"], "start": me["start"], "version": "1", "proto": 1,
                  "socket": here.socket("3f9a1c0b7d2e4f68")}
        places_mod.prepare(here)
        live_mod.write_live(here, live_mod.make_live(
            "3f9a1c0b7d2e4f68", {"name": agent, **who}, helper, "/", state_dir=here.state, store=str(self.lab.store),
            start_options=None, started_at=records.timestamp()))
        live_mod.write_index(here, who, "3f9a1c0b7d2e4f68")

    def received(self):
        """What the hook sent on its one connection."""
        connection = wait_for(lambda: wire.accept(self.server))
        connection.settimeout(5)
        data = b""
        while chunk := connection.recv(65536):
            data += chunk
        connection.close()
        assert wire.accept(self.server) is None
        return data


@pytest.fixture
def below(session_lab):
    made = Below(session_lab)
    made.listen()
    yield made
    made.server.close()


@pytest.mark.parametrize("form", FORMS)
def test_R7_T1_R7_T2_an_ordinary_message(below, form):
    code, out, err, _took = below.run(form, given(form))
    assert (code, out, err) == (0, SILENT[form], "")
    data = below.received()
    hello, event = [json.loads(payload) for _kind, payload in wire.Decoder().feed(data)]
    assert (hello["t"], hello["role"]) == ("hello", "control")
    assert (event["t"], event["event"], event["conversation"]) == (
        "event", "PreInvocation" if form == "native" else "UserPromptSubmit", "c-1")
    assert b"MARKER" not in data


LISTED = """
import os, sys
sys.argv = ["hook.py", *sys.argv[1:]]
sys.path.insert(0, {folder!r})
import hook
def finish(text):
    names = [name for name in sys.modules if name.startswith("cfab_sessions.")]
    open({out!r}, "w").write(" ".join(names))
    os._exit(0)
hook.finish = finish
hook.main(*sys.argv[1:3])
"""
RECORD_CODE = {"cfab_sessions." + name for name in ("records", "join", "work", "listing", "registering")}


@pytest.mark.parametrize("text, loads", [("hello", False), ("tell me about /cfab-planner", False),
                                         ("/cfab-planner status", True)])
def test_R7_T3_R7_T4_record_code_only_for_a_command(below, session_lab, text, loads):
    out = session_lab.root / "modules"
    below.run("claude", given("claude", text), code=LISTED.format(folder=str(SESSIONS_DIR), out=str(out)))
    loaded = set(out.read_text().split())
    assert "cfab_sessions.hooking" in loaded
    assert bool(RECORD_CODE & loaded) is loads
    assert (commands.read(text) is not None) is loads


def test_R7_T5_no_waiting_for_an_answer(below):
    code, out, _err, took = below.run("claude", given("claude"))
    assert (code, out) == (0, "") and took < 0.5


def _wrong(name, below, lab):
    options, raw = {}, given("claude", "/cfab-planner")
    if name == "no JSON":
        raw = b"{broken"
    elif name == "nothing":
        raw = b""
    elif name == "an unknown event":
        raw = {**raw, "hook_event_name": "Sparkle"}
    elif name == "a list":
        raw = [1, 2]
    elif name == "no text":
        raw = b"\xff\xfe\x80"
    elif name == "no helper":
        below.session = False
    elif name == "nobody listens":
        below.server.close()
    elif name == "an unwritable state":
        os.makedirs(lab.places.state, 0o700, exist_ok=True)
        os.chmod(lab.places.records, 0o500)
    elif name == "a broken module":
        options["runtime"] = lab.root / "runtime"
        if not options["runtime"].exists():
            lab.runtime_copy(hooking="raise ImportError")
    return raw, options


@pytest.mark.parametrize("name", ["no JSON", "nothing", "an unknown event", "a list", "no text", "no helper",
                                  "nobody listens", "an unwritable state", "a broken module"])
def test_R7_T6_whatever_is_wrong(below, session_lab, name):
    for form in FORMS:
        raw, options = _wrong(name, below, session_lab)
        assert below.run(form, raw, **options)[:3] == [0, SILENT[form], ""], form
    os.chmod(session_lab.places.records, 0o700)


@pytest.mark.parametrize("form", FORMS)
def test_R7_T7_an_input_without_an_end(below, form):
    code, out, err, took = below.run(form, b"", stdin="open")
    assert (code, out, err) == (0, SILENT[form], "")
    assert 0.4 <= took <= 1.0


def test_R7_T8_a_very_long_message(below):
    code, _out, _err, took = below.run("claude", given("claude", "x" * (5 * 1024 * 1024)))
    assert code == 0 and took < 0.5
    assert b"UserPromptSubmit" in below.received()


@pytest.mark.parametrize("folder", ["deleted", "with a json.py"])
def test_R7_T9_from_any_folder(below, session_lab, folder):
    (session_lab.work / "json.py").write_text("raise RuntimeError('the wrong one')")
    if folder == "deleted":
        (session_lab.work / "json.py").unlink()
    assert below.run("claude", given("claude"), gone=folder == "deleted")[:3] == [0, "", ""]
    assert b"c-1" in below.received()


def test_R7_T10_no_file_for_an_ordinary_message(below, session_lab):
    state = Path(session_lab.places.state)
    before = sorted(state.rglob("*"))
    for form in FORMS:
        below.run(form, given(form))
        below.received()
    assert sorted(state.rglob("*")) == before and os.listdir(session_lab.places.records) == []


def test_recording_can_be_switched_off(below, session_lab):
    env = session_lab.env(CFAB_SESSIONS_RECORD="off")
    assert below.run("claude", given("claude", "/cfab-planner"), env=env)[:3] == [0, "", ""]
    assert wire.accept(below.server) is None and os.listdir(session_lab.places.records) == []
