"""What the agent asks its user: from the hook to the helper, to whoever answers, and back."""

from __future__ import annotations

import itertools
import json
import os
import signal
import threading
import time
from pathlib import Path

import pytest

from cfab_cli.sessionlib import FEATURES, HOOK_LIMIT, REQUESTS, helper as helper_module, hooking, live as live_mod
from cfab_cli.sessionlib import places as places_mod
from cfab_cli.sessionlib import procs, records, requests, wire
from cfab_cli.setup import sessions as setup_sessions
from tests.session_lab import PYTHON, SESSIONS_DIR, stays, wait_for
from tests.test_sessions_focus import Desk, desk, last_live, lives  # noqa: F401
from tests.test_sessions_r7_hook import Below

COMMAND = {"tool": "Bash", "input": {"command": "npm run build", "description": "Builds the storefront"}}
STORES = {"question": "Which store?", "header": "Store", "multiSelect": False,
          "options": [{"label": "North", "description": "The old one"}, {"label": "South", "description": ""}]}
WAYS = {"question": "How to tell?", "header": "Ways", "multiSelect": True,
        "options": [{"label": "Email", "description": ""}, {"label": "Text", "description": ""},
                    {"label": "Push", "description": ""}]}
COLOUR = {"question": "Which colour?", "header": "Colour", "multiSelect": False,
          "options": [{"label": "Red", "description": ""}, {"label": "Blue", "description": ""},
                      {"label": "Green", "description": ""}]}


def question(*asked, **more):
    return {"tool": "AskUserQuestion", "input": {"questions": list(asked), "metadata": {"source": "x"}}, **more}


@pytest.fixture
def lab(session_lab):
    session_lab.install_agents()
    session_lab.deploy_hooks()
    return session_lab


class Asked:
    """A registered session whose agent asks, with one connection that follows it."""

    def __init__(self, lab, **options) -> None:
        self.lab = lab
        self.held = lab.hold(**options)
        self.held.say("/cfab-planner")
        self.follower = self.follow()
        self.count = itertools.count(1)

    def follow(self):
        client = self.held.control()
        client.say("follow")
        client.message("live")
        return client

    def ask(self, call: dict) -> int:
        """Have the agent make a call that needs the user; the pid of its hook."""
        path = self.lab.root / f"call-{next(self.count)}.json"
        path.write_text(json.dumps(call), encoding="utf-8")
        before = len(self.log("asking"))
        self.held.first.type(f"permission {path}\r")
        return self.lab.wait_agent("asking", count=before + 1, pid=self.held.pid)["pid"]

    def log(self, *events: str) -> list[dict]:
        return self.lab.agent_log(self.held.pid, *events)

    def requests(self, client=None) -> list[dict]:
        return last_live(client or self.follower)["requests"]

    def open(self, client=None) -> dict:
        client = client or self.follower
        client.wait(lambda each: self.requests(each), what="a request")
        return self.requests(client)[-1]

    def gone(self) -> None:
        self.follower.wait(lambda each: not self.requests(each), what="no request")

    def answer(self, request: str, answer: object, client=None) -> dict:
        client = client or self.follower
        client.say("answer", request=request, answer=answer)
        return client.message("answered", count=len(client.named("answered")) + 1)

    def hook_ended(self, count: int = 1, limit: float = 10.0) -> dict:
        return self.lab.wait_agent("hook ended", count=count, pid=self.held.pid, limit=limit)

    def decision(self, answer: object) -> dict:
        """Send this answer to the open request; what the hook then printed for the agent."""
        assert self.answer(self.open()["request"], answer)["is_sent"] is True
        ended = self.hook_ended()
        assert (ended["code"], ended["err"]) == (0, "")
        printed = json.loads(ended["out"])["hookSpecificOutput"]
        assert printed["hookEventName"] == "PermissionRequest"
        return printed["decision"]


@pytest.fixture
def asked(lab):
    return Asked(lab)


@pytest.fixture
def alone(lab):
    """The same without anybody who follows."""
    found = Asked(lab)
    found.follower.close()
    return found


def one(choices=(), own=None):
    return {"questions": [{"choices": list(choices), "own": own}]}


def test_R3_T1_BC2_the_prompt_in_the_terminal_works_while_the_hook_waits(alone):
    alone.ask(COMMAND)
    seen = alone.follow()
    alone.open(seen)
    seen.close()
    alone.lab.wait_agent("asked", pid=alone.held.pid)
    alone.held.first.type("1")
    assert alone.lab.wait_agent("settled", pid=alone.held.pid)["by"] == "key"
    ended = alone.hook_ended()
    assert (ended["out"], ended["code"], ended["err"]) == ("", 0, "")
    alone.held.say("and on")


def test_R3_T2_BC2_allow_reaches_the_agent_once(asked):
    asked.ask(COMMAND)
    found = asked.answer(asked.open()["request"], {"allow": True})
    assert (found["is_sent"], found["why"]) == (True, None)
    ended = asked.hook_ended()
    assert json.loads(ended["out"]) == {"hookSpecificOutput": {
        "hookEventName": "PermissionRequest", "decision": {"behavior": "allow"}}}
    assert ended["code"] == 0
    assert asked.lab.wait_agent("settled", pid=asked.held.pid)["by"] == "hook"
    asked.gone()


def test_R3_T3_BC2_deny_reaches_the_agent_with_its_message(asked):
    asked.ask(COMMAND)
    assert asked.decision({"allow": False}) == {"behavior": "deny", "message": "Denied in CFAB."}


def test_R3_T4_BC2_a_choice_is_sent_as_its_label(asked):
    call = question(STORES)
    asked.ask(call)
    assert asked.decision(one([1])) == {
        "behavior": "allow", "updatedInput": {**call["input"], "answers": {"Which store?": "South"}}}


def test_R3_T5_BC2_several_choices_stand_behind_each_other(asked):
    asked.ask(question(WAYS))
    assert asked.decision(one([0, 2]))["updatedInput"]["answers"] == {"How to tell?": "Email, Push"}


def test_R3_T6_BC2_own_words_go_in_as_they_are(asked):
    asked.ask(question(STORES))
    own = 'neither, use é "both"'
    assert asked.decision(one(own=own))["updatedInput"]["answers"] == {"Which store?": own}


def test_R3_T7_BC2_three_questions_get_three_answers(asked):
    asked.ask(question(STORES, WAYS, COLOUR))
    answers = {"questions": [{"choices": [0], "own": None}, {"choices": [1, 2], "own": None},
                             {"choices": [], "own": "none"}]}
    assert asked.decision(answers)["updatedInput"]["answers"] == {
        "Which store?": "North", "How to tell?": "Text, Push", "Which colour?": "none"}


def test_R3_T8_BC2_a_request_carries_the_whole_command(asked):
    command = "\n".join(f"echo {number} \x1b[31m \\" for number in range(40))
    asked.ask({"tool": "Bash", "input": {"command": command}})
    found = asked.open()
    assert found["input"] == {"text": command, "about": "command"}
    assert (found["kind"], found["of"], found["can_answer"], found["why"]) == ("permission", None, True, None)
    assert records.seconds_of(found["since"]) == pytest.approx(time.time(), abs=10)


def test_R3_T9_BC2_a_question_carries_all_of_it(asked):
    asked.ask(question({**STORES, "multiSelect": True}))
    found = asked.open()
    assert found["kind"] == "question"
    assert found["input"] == {"questions": [{
        "header": "Store", "text": "Which store?", "several": True,
        "choices": [{"label": "North", "about": "The old one"}, {"label": "South", "about": ""}]}]}


CLAUDE = hooking.adapters.by_name("claude")


def read(tool: str, given: object) -> dict:
    return CLAUDE.read_request({"tool_name": tool, "tool_input": given})


@pytest.mark.parametrize("tool, given, about, text", [
    ("Edit", {"file_path": "/w/storefront/a.py", "old_string": "x = 1", "new_string": "x = 2\ny = 3"}, "edit",
     "/w/storefront/a.py\n-x = 1\n+x = 2\n+y = 3"),
    ("Edit", {"file_path": "/w/a.py", "old_string": "a", "new_string": "", "replace_all": True}, "edit",
     "/w/a.py\n@@ everywhere in the file @@\n-a"),
    ("Write", {"file_path": "/w/b.py", "content": "one\x0btwo"}, "edit",
     "/w/b.py\n@@ this becomes the whole file @@\n+one\x0btwo"),
    ("Write", {"file_path": "/w/b.py", "content": ""}, "edit", "/w/b.py\n@@ the file becomes empty @@"),
    ("MultiEdit", {"file_path": "/w/b.py", "edits": [{"old_string": "a", "new_string": "b"},
                                                    {"old_string": "c", "new_string": "d"}]}, "edit",
     "/w/b.py\n@@\n-a\n+b\n@@\n-c\n+d"),
    ("NotebookEdit", {"notebook_path": "/w/n.ipynb", "new_source": "1"}, "edit", "/w/n.ipynb\n+1"),
    ("NotebookEdit", {"notebook_path": "/w/n.ipynb", "new_source": "1", "cell_id": "c4", "edit_mode": "delete"}, "edit",
     "/w/n.ipynb\n@@ deletes the cell c4 @@"),
    ("NotebookEdit", {"notebook_path": "/w/n.ipynb", "new_source": "1", "cell_id": "c4", "edit_mode": "replace"}, "edit",
     "/w/n.ipynb\n@@ replaces the cell c4 @@\n+1"),
    ("NotebookEdit", {"notebook_path": "/w/n.ipynb", "new_source": "1", "cell_id": "c\n4"}, "edit",
     "/w/n.ipynb\n@@ replaces the cell c 4 @@\n+1"),
    ("NotebookEdit", {"notebook_path": "/w/n.ipynb", "new_source": "1", "cell_id": "c4", "edit_mode": "insert"}, "edit",
     "/w/n.ipynb\n@@ a new cell after the cell c4 @@\n+1"),
    ("NotebookEdit", {"notebook_path": "/w/n.ipynb", "new_source": "1", "edit_mode": "insert"}, "edit",
     "/w/n.ipynb\n@@ a new cell at the start @@\n+1"),
    ("Bash", {"command": "make", "dangerouslyDisableSandbox": False, "description": "Builds"}, "command", "make"),
    ("Bash", {"command": "make", "dangerouslyDisableSandbox": True}, "command", "[Runs outside the sandbox]\nmake"),
    ("Bash", {"command": "make", "run_in_background": True}, "command", "[Runs in the background]\nmake"),
    ("Bash", {"command": "make", "dangerouslyDisableSandbox": True, "run_in_background": True}, "command",
     "[Runs outside the sandbox and in the background]\nmake"),
    ("WebFetch", {"url": "https://example.com"}, "other", 'WebFetch\n{\n  "url": "https://example.com"\n}'),
    ("Bash", {"odd": 1}, "other", 'Bash\n{\n  "odd": 1\n}')])
def test_R3_T10_BC2_what_a_permission_is_about(tool, given, about, text):
    found = read(tool, given)
    assert found["kind"] == "permission" and found["input"] == {"text": text, "about": about}


def test_R3_T10_BC2_a_change_is_held_as_an_edit(asked):
    asked.ask({"tool": "Write", "input": {"file_path": "/w/storefront/b.py", "content": "b"}})
    assert asked.open()["input"]["about"] == "edit"


def test_R3_T11_BC2_no_suggestion_is_passed_on(asked):
    asked.ask({**COMMAND, "more": {"permission_suggestions": [{"type": "addRules", "rules": ["MARKER"]}]}})
    assert "MARKER" not in json.dumps(asked.open()) and "suggest" not in json.dumps(asked.open())
    assert asked.decision({"allow": True}) == {"behavior": "allow"}


class MadeUp(threading.Thread):
    """A helper that says only what it was told to, and keeps what it hears."""

    def __init__(self, server, *, features=("requests",), says=("held",)) -> None:
        super().__init__(daemon=True)
        self.server, self.features, self.says = server, features, says
        self.heard: list[dict] = []
        self.connection = None
        self.go = threading.Event()
        self.closed = threading.Event()
        self.start()

    def run(self) -> None:
        while self.connection is None:
            try:
                self.connection = wire.accept(self.server)
            except OSError:
                return
            time.sleep(0.002)
        self.connection.setblocking(True)
        end = wire.HelperEnd(time.monotonic())
        try:
            while data := self.connection.recv(65536):
                for _kind, item in end.feed(data, 0.0):
                    self.heard.append(item)
                    if item.get("role"):
                        self.connection.sendall(end.welcome(
                            self.features, session="x", agent="claude", version="1", cols=80, rows=24, registered=True,
                            status={}))
                    elif item["t"] == "request":
                        for each in self.says:
                            self.tell(each, item["request"])
        except OSError:
            pass
        self.closed.set()

    def tell(self, name: str, request: str, **fields) -> None:
        self.connection.sendall(wire.message(name, "helper", request=request, **fields))

    def request(self) -> dict:
        return wait_for(lambda: next((each for each in self.heard if each.get("t") == "request"), None))


def asks(call=COMMAND, **more):
    return {"hook_event_name": "PermissionRequest", "session_id": "c-1", "cwd": "/", "tool_name": call["tool"],
            "tool_input": call["input"], **more}


@pytest.fixture
def below(session_lab):
    made = Below(session_lab)
    made.listen()
    yield made
    made.server.close()


def test_R3_T12_BC2_an_older_helper_is_asked_for_nothing(below):
    helper = MadeUp(below.server, features=())
    code, out, err, took = below.run("claude", asks())
    assert (code, out, err) == (0, "", "") and took < 2 * HOOK_LIMIT
    assert helper.closed.wait(5) and [each.get("t") for each in helper.heard] == ["hello"]


@pytest.mark.parametrize("why", ["no helper", "no held", "another state directory", "recording off", "inside another",
                                 "no JSON", "no list of questions", "no tool", "no choices"])
def test_R3_T13_BC2_each_reason_not_to_wait(below, session_lab, why):
    helper, options, given = None, {}, asks()
    if why == "no helper":
        below.server.close()
    else:
        helper = MadeUp(below.server, says=())
    if why == "another state directory":
        options["env"] = session_lab.env(XDG_STATE_HOME=str(session_lab.root / "elsewhere"))
    elif why == "recording off":
        options["env"] = session_lab.env(CFAB_SESSIONS_RECORD="off")
    elif why == "inside another":
        # One more agent stands between the session's own and the hook.
        inner = session_lab.root / "inner" / "claude"
        inner.parent.mkdir()
        inner.write_text(f"import subprocess, sys; sys.exit(subprocess.run([{PYTHON!r}, '-I', '-S', "
                         f"{str(SESSIONS_DIR / 'hook.py')!r}, 'claude']).returncode)")
        options["code"] = f"import os; os.execv({PYTHON!r}, [{PYTHON!r}, {str(inner)!r}])"
    elif why == "no JSON":
        given = b"{broken"
    elif why == "no list of questions":
        given = asks({"tool": "AskUserQuestion", "input": {"questions": "none"}})
    elif why == "no tool":
        given = {**asks(), "tool_input": "none"}
    elif why == "no choices":
        given = asks({"tool": "AskUserQuestion", "input": {"questions": [{**STORES, "options": ["North"]}]}})
    code, out, err, took = below.run("claude", given, **options)
    assert (code, out, err) == (0, "", "") and took < 2 * HOOK_LIMIT
    if why == "no held":
        assert helper.closed.wait(5)
    elif helper is not None:
        assert not [each for each in helper.heard if each.get("t") == "request"]


def test_R3_T13_BC2_a_session_that_is_not_registered(lab):
    held = lab.hold()
    path = lab.root / "call.json"
    path.write_text(json.dumps(COMMAND))
    held.first.type(f"permission {path}\r")
    ended = lab.wait_agent("hook ended", pid=held.pid)
    assert (ended["out"], ended["code"], ended["err"]) == ("", 0, "")
    follower = held.control()
    follower.say("follow")
    assert follower.message("live")["requests"] == [] and lab.records() == []


def test_R3_T14_BC2_a_request_changes_no_record_without_a_helper(below, session_lab):
    store = session_lab.store_of_records
    below.name_session("claude", procs.identity(os.getpid()))
    live = live_mod.read_live(session_lab.places, "3f9a1c0b7d2e4f68")
    store.create({**records.from_live(live), "connection": "ended"})
    below.server.close()
    path = Path(store.path("3f9a1c0b7d2e4f68"))
    before = path.read_bytes()
    code, out, _err, _took = below.run("claude", asks(session_id="c-2"))
    assert (code, out) == (0, "") and path.read_bytes() == before and len(session_lab.records()) == 1


def test_R3_T14_BC2_a_request_changes_nothing_of_a_live_session(asked):
    kept = ("type", "conversation", "earlier_types", "link", "name")
    before = {key: asked.lab.records()[0].get(key) for key in kept}
    asked.ask({**COMMAND, "more": {"session_id": "c-9"}})
    asked.open()
    assert {key: asked.lab.records()[0].get(key) for key in kept} == before
    assert asked.held.info()["conversation"] == before["conversation"]["id"]


def test_R3_T14_BC2_a_request_is_no_contact_and_no_turn(desk, monkeypatch):  # noqa: F811
    monkeypatch.setattr(live_mod, "note_contact", lambda *_: pytest.fail("it counted as a contact"))
    desk.helper.unheard_turns, desk.helper.conversation = 2, "c-1"
    request(desk, "a" * 16, conversation="c-2")
    assert (desk.helper.unheard_turns, desk.helper.conversation) == (2, "c-1")


PLAN = {"tool": "ExitPlanMode", "input": {"plan": "1. MARKER"}}


@pytest.mark.parametrize("call", [{**PLAN, "gap": 0.3}, {**PLAN, "gap": 0.3, "report_first": True}])
def test_R3_T15_R3_T16_R26_a_plan_is_told_and_let_go(asked, call):
    asked.ask(call)
    assert asked.hook_ended()["out"] == ""
    found = asked.open()
    assert found["input"] == {"text": "", "about": "plan"} and len(asked.requests()) == 1
    assert (found["can_answer"], found["why"]) == (False, "no_way")
    assert asked.answer(found["request"], {"allow": True})["is_sent"] is False
    assert not any("MARKER" in json.dumps(each) for each in asked.follower.messages)
    asked.held.first.type("1")
    asked.gone()


@pytest.mark.parametrize("how", ["let go", "helper killed", "SIGTERM"])
def test_R3_T17_BC2_the_hook_ends_silently(asked, how):
    pid = asked.ask(COMMAND)
    asked.open()
    asked.lab.wait_agent("asked", pid=asked.held.pid)
    begun = time.monotonic()
    if how == "let go":
        asked.held.first.type("1")
    elif how == "SIGTERM":
        os.kill(pid, signal.SIGTERM)
    elif how == "helper killed":
        asked.held.signal("helper", signal.SIGKILL)
        wait_for(lambda: not Path(f"/proc/{pid}").exists() or "Z" in Path(f"/proc/{pid}/stat").read_text().split()[2])
        assert time.monotonic() - begun < 1
        assert not [each for each in asked.log("hook ended") if each["out"]]
        return
    ended = asked.hook_ended()
    assert (ended["out"], ended["code"], ended["err"]) == ("", 0, "") and time.monotonic() - begun < 1


STAND_IN = """
import os, subprocess, sys
out = open(sys.argv[1] + "/out", "wb")
hook = subprocess.Popen(sys.argv[2:], stdin=open(sys.argv[1] + "/in", "rb"), stdout=out)
open(sys.argv[1] + "/pid.new", "w").write(str(hook.pid))
os.rename(sys.argv[1] + "/pid.new", sys.argv[1] + "/pid")
hook.wait()
"""


class Waiting:
    """A hook below a stand-in for the agent, which a made-up helper holds."""

    def __init__(self, lab, below, says=("held",)) -> None:
        self.folder = lab.root / "waiting"
        program = self.folder / "claude"
        self.folder.mkdir()
        program.write_text(STAND_IN)
        (self.folder / "in").write_text(json.dumps(asks()))
        gate = self.folder / "gate"
        self.helper = MadeUp(below.server, says=says)
        self.agent = lab.popen(["/bin/sh", "-c", f'while [ ! -e "{gate}" ]; do sleep 0.005; done; exec "{PYTHON}" '
                                f'"{program}" "{self.folder}" "{PYTHON}" -I -S "{SESSIONS_DIR / "hook.py"}" claude'])
        below.name_session("claude", procs.identity(self.agent.pid))
        gate.touch()
        self.pid = int(wait_for(lambda: (self.folder / "pid").exists() and (self.folder / "pid").read_text()))
        self.request = self.helper.request()["request"]

    def runs(self) -> bool:
        try:
            return Path(f"/proc/{self.pid}/stat").read_text().rpartition(")")[2].split()[0] != "Z"
        except OSError:
            return False

    def printed(self) -> str:
        return (self.folder / "out").read_text()


def test_R3_T17_BC2_the_hook_ends_when_its_connection_closes(session_lab, below):
    waiting = Waiting(session_lab, below)
    waiting.helper.connection.shutdown(2)
    wait_for(lambda: not waiting.runs(), 1)
    assert waiting.printed() == ""


def test_R3_T17_BC2_the_hook_ends_after_its_parent(session_lab, below):
    waiting = Waiting(session_lab, below)
    waiting.agent.kill()
    waiting.agent.wait()
    wait_for(lambda: not waiting.runs(), 6)
    assert waiting.printed() == ""


def test_R3_T18_BC2_a_held_hook_waits_past_its_short_limit(session_lab, below):
    waiting = Waiting(session_lab, below)
    stays(waiting.runs, 10 * HOOK_LIMIT)
    waiting.helper.tell("decision", waiting.request, answer={"allow": True})
    wait_for(lambda: not waiting.runs())
    assert json.loads(waiting.printed())["hookSpecificOutput"]["decision"] == {"behavior": "allow"}


def request(desk, name: str, **fields):  # noqa: F811
    """A hook's connection on a helper without an agent, and its question."""
    desk.helper.registered = True
    desk.helper._record_due = lambda: None
    window = desk.window("control")
    desk.say(window, "request", **{"request": name, "kind": "permission", "tool": "Bash", "of": None,
                                   "input": {"text": "make test", "about": "command"}, "conversation": "c-1",
                                   **fields})
    return window


def followed(desk):  # noqa: F811
    window = desk.window("control")
    desk.say(window, "follow")
    return window


def names(desk, follower) -> list[str]:  # noqa: F811
    desk.after(0.2)
    return [each["request"] for each in lives(follower)[-1]["requests"]]


def let_go(window) -> bool:
    found = [each["answer"] for each in window.told if each["t"] == "decision"]
    assert found in ([], [None])
    return found == [None] and window.closing


A, B = "a" * 16, "b" * 16


def test_R3_T19_BC4_it_ends_when_the_agent_is_not_blocked_any_more(desk):  # noqa: F811
    follower, hook = followed(desk), request(desk, A)
    desk.report("blocked:kind=permission")
    assert names(desk, follower) == [A] and not let_go(hook)
    desk.report("working")
    assert let_go(hook) and names(desk, follower) == []


def test_R3_T20_BC4_the_working_before_blocked_ends_nothing(desk):  # noqa: F811
    follower, hook = followed(desk), request(desk, A)
    desk.report("working")
    assert names(desk, follower) == [A]
    desk.report("blocked:kind=permission")
    assert names(desk, follower) == [A] and not let_go(hook)


def test_BC4_the_report_of_the_request_before_does_not_count_for_the_next(desk):  # noqa: F811
    follower, first = followed(desk), request(desk, A)
    desk.report("blocked:kind=permission")
    desk.say(followed(desk), "answer", request=A, answer={"allow": True})
    second = request(desk, B)
    desk.report("working")
    assert names(desk, follower) == [B] and not let_go(second)
    desk.report("blocked:kind=permission")
    desk.report("working")
    assert let_go(second) and first.closing


@pytest.mark.parametrize("call", [{**COMMAND, "report_first": True, "gap": 0.1}, {**COMMAND, "gap": 2}])
def test_R3_T21_BC4_report_and_hook_in_either_order(asked, call):
    asked.ask(call)
    asked.lab.wait_agent("asked", pid=asked.held.pid)
    asked.follower.wait(lambda each: last_live(each)["status"]["state"] == "waiting" and asked.requests())
    found, = asked.requests()
    assert found["can_answer"] is True


def test_R3_T22_BC4_a_newer_request_ends_the_one_before(desk):  # noqa: F811
    follower, first = followed(desk), request(desk, A)
    second = request(desk, B)
    assert let_go(first) and not let_go(second) and names(desk, follower) == [B]


def test_BC4_a_hook_that_comes_after_the_turn_is_let_go(desk):  # noqa: F811
    for report in ("working", "blocked:kind=permission", "working", "idle"):
        desk.report(report)
    assert let_go(request(desk, A))
    desk.report("working")
    assert not let_go(request(desk, B))


@pytest.mark.parametrize("how", ["a new turn", "idle", "another conversation"])
def test_R3_T23_BC4_it_ends_with_its_turn(desk, monkeypatch, how):  # noqa: F811
    monkeypatch.setattr(desk.helper, "_change_conversation", lambda conversation: None)
    monkeypatch.setattr(live_mod, "note_contact", lambda *_: None)
    desk.helper.adapter, desk.helper.conversation = CLAUDE, "c-1"
    follower, hook = followed(desk), request(desk, A)
    if how == "idle":
        desk.report("working")
        desk.report("idle")
    else:
        event, conversation = ("UserPromptSubmit", "c-1") if how == "a new turn" else ("SessionStart", "c-2")
        desk.say(desk.window("control"), "event", event=event, conversation=conversation, source=None)
    assert let_go(hook) and names(desk, follower) == []


def test_R3_T23_BC4_esc_in_the_terminal_ends_it(asked):
    asked.ask(COMMAND)
    asked.open()
    asked.lab.wait_agent("asked", pid=asked.held.pid)
    asked.held.first.type("\x1b")
    asked.gone()
    assert asked.hook_ended()["out"] == ""


def test_R3_T24_BC4_it_ends_with_its_hook(asked):
    pid = asked.ask(COMMAND)
    name = asked.open()["request"]
    os.kill(pid, signal.SIGKILL)
    asked.gone()
    found = asked.answer(name, {"allow": True})
    assert (found["is_sent"], found["why"]) == (False, "over")


def test_R3_T25_BC4_the_first_answer_wins(asked):
    other = asked.follow()
    asked.ask(COMMAND)
    name = asked.open()["request"]
    asked.follower.say("answer", request=name, answer={"allow": True})
    other.say("answer", request=name, answer={"allow": False})
    found = [client.message("answered") for client in (asked.follower, other)]
    assert sorted((each["is_sent"], each["why"]) for each in found) == [(False, "over"), (True, None)]
    ended = asked.hook_ended()
    wanted = "allow" if found[0]["is_sent"] else "deny"
    assert json.loads(ended["out"])["hookSpecificOutput"]["decision"]["behavior"] == wanted


def answered(desk, name, answer) -> tuple:  # noqa: F811
    window = desk.window("control")
    desk.say(window, "answer", request=name, answer=answer)
    found, = [each for each in window.told if each["t"] == "answered"]
    assert found["id"] == (name if isinstance(name, str) else None)
    return found["is_sent"], found["why"]


def test_R3_T26_BC4_an_answer_to_another_request_is_not_sent(desk):  # noqa: F811
    request(desk, A)
    hook = request(desk, B)
    for name in (A, "c" * 16, None, 7, ["x"]):
        assert answered(desk, name, {"allow": True}) == (False, "over")
    assert not let_go(hook) and [each["t"] for each in hook.told] == ["held"]


def test_BC4_an_answer_to_a_hook_that_is_gone_is_not_sent(desk):  # noqa: F811
    hook = request(desk, A)
    for each in desk.far:
        each.close()
    hook.connection.close()
    assert answered(desk, A, {"allow": True}) == (False, "over")


TWO = {"questions": [{"header": "", "text": text, "several": several,
                      "choices": [{"label": label, "about": ""} for label in "abc"]}
                     for text, several in (("One?", False), ("Two?", True))]}


def two(first, second):
    return {"questions": [first, second]}


GOOD, OWN = {"choices": [0], "own": None}, {"choices": [], "own": "mine"}


@pytest.mark.parametrize("answer", [
    {"questions": [GOOD]}, two({"choices": [3], "own": None}, GOOD), two({"choices": [-1], "own": None}, GOOD),
    two({"choices": [0, 1], "own": None}, GOOD), {"allow": "yes"}, {"allow": True}, two(GOOD, {**OWN, "own": "x" * 4001}),
    two(GOOD, {"choices": [], "own": None}), two(GOOD, {"choices": [1, 1], "own": None}),
    two(GOOD, {"choices": [True], "own": None}), two(GOOD, {"choices": [0], "own": "both"}), two(GOOD, {"own": "x"}),
    two(GOOD, {"choices": [], "own": "  "}), two(GOOD, {"choices": [], "own": 7}), two(GOOD, None), None, [], {},
    {**two(GOOD, GOOD), "allow": True}])
def test_R3_T27_BC2_an_answer_in_a_wrong_form_is_not_sent(desk, answer):  # noqa: F811
    hook = request(desk, A, kind="question", input=TWO)
    assert answered(desk, A, answer) == (False, "unclear")
    assert [each["t"] for each in hook.told] == ["held"]
    assert answered(desk, A, two(GOOD, {"choices": [0, 2], "own": None})) == (True, None)
    assert hook.told[-1]["t"] == "decision" and hook.closing


def test_R3_T27_BC2_a_text_for_allow_is_no_answer(desk):  # noqa: F811
    request(desk, A)
    for answer in ({"allow": "yes"}, {"allow": 1}, {"allow": None}, {"questions": []}):
        assert answered(desk, A, answer) == (False, "unclear")
    assert answered(desk, A, {"allow": False}) == (True, None)


def test_R3_T28_BC2_own_words_of_the_largest_size(asked):
    asked.ask(question(STORES))
    own = "é" * 4000
    assert asked.decision(one(own=own))["updatedInput"]["answers"]["Which store?"] == own


def of_size(size: int) -> str:
    return "x" * (size - requests.size_of({"text": "", "about": "command"}))


@pytest.mark.parametrize("size, is_shown", [(255 * 1024, True), (256 * 1024, True), (257 * 1024, False)])
def test_R3_T29_BC3_an_input_at_the_limit(asked, size, is_shown):
    asked.ask({"tool": "Bash", "input": {"command": of_size(size)}})
    found = asked.open()
    assert (found["input"] is not None, found["can_answer"]) == (is_shown, is_shown)
    assert found["why"] == (None if is_shown else "too_long")
    if not is_shown:
        assert asked.answer(found["request"], {"allow": True})["is_sent"] is False


def test_R3_T30_BC3_the_size_is_measured_as_it_is_encoded(below):
    helper = MadeUp(below.server, says=("held", "decision_none"))
    helper.tell = lambda name, request, **_: helper.connection.sendall(
        wire.message("decision", "helper", request=request, answer=None))
    code, out, _err, _took = below.run("claude", asks({"tool": "Bash", "input": {"command": "é" * 60000}}))
    sent = helper.request()
    assert (code, out, sent["input"]) == (0, "", None)
    assert len(wire.message("request", "control", **{key: sent[key] for key in sent if key != "t"})) < wire.LARGEST


def test_R3_T30_BC3_without_an_input_it_is_too_long(asked):
    asked.ask({"tool": "Bash", "input": {"command": "é" * 60000}})
    assert (asked.open()["input"], asked.open()["why"]) == (None, "too_long")


def test_R3_T31_R13_two_questions_with_one_text(asked):
    asked.ask(question(STORES, {**COLOUR, "question": "Which store?"}))
    found = asked.open()
    assert (found["can_answer"], found["why"]) == (False, "no_way") and len(found["input"]["questions"]) == 2
    answers = {"questions": [GOOD, GOOD]}
    assert asked.answer(found["request"], answers)["is_sent"] is False
    assert asked.log("hook ended") == []


def test_R3_T32_BC4_a_request_of_the_main_agent_needs_no_follower(asked):
    pid = asked.ask(COMMAND)
    asked.open()
    asked.follower.close()
    stays(lambda: Path(f"/proc/{pid}").exists() and not asked.log("hook ended"), 0.3)
    follower = asked.held.control()
    follower.say("follow")
    assert follower.message("live")["requests"][0]["input"]["text"] == "npm run build"


def test_R3_T33_BC3_the_welcome_says_so(lab):
    welcome = lab.hold().control().named("welcome")[0]
    assert "requests" in welcome["features"] and welcome["proto"] == 1


def test_R3_T34_BC2_the_hook_file(tmp_path):
    files = {each.dest.relative_to(tmp_path).as_posix(): each for each in setup_sessions.hook_files(
        SESSIONS_DIR, tmp_path / "claude", tmp_path / "agy", "/opt/py/python3", Path("/r"))}
    hooks = json.loads(next(each for name, each in files.items() if name.endswith("hooks/hooks.json")
                            and name.startswith("claude")).content)["hooks"]
    group, = hooks["PermissionRequest"]
    assert group.get("matcher") in (None, "", "*") and group["hooks"][0]["timeout"] == 86400
    assert group["hooks"][0]["args"][-2:] == ["/r/hook.py", "claude"]
    for name in ("UserPromptSubmit", "SessionStart", "SessionEnd"):
        assert [each["timeout"] for each in hooks[name][0]["hooks"]] == [5]


def test_R3_T35_R25_nothing_of_it_is_stored(asked):
    asked.ask({"tool": "Bash", "input": {"command": "echo zebra-4711"}})
    asked.decision({"allow": False})
    asked.ask(question({**STORES, "question": "zebra-4711?"}))
    asked.follower.wait(lambda each: asked.requests() and asked.requests()[-1]["kind"] == "question")
    asked.answer(asked.open()["request"], one(own="zebra-4711"))
    asked.hook_ended(count=2)
    asked.gone()
    asked.held.leave()
    for path in asked.lab.home.rglob("*"):
        if path.is_file() and "fake-" not in str(path) and path.name != ".fake-agent.json":
            assert b"zebra-4711" not in path.read_bytes(), path
    log = Path(asked.lab.places.log)
    assert not log.exists() or b"zebra" not in log.read_bytes()


def test_R25_an_error_in_the_log_holds_no_text(session_lab):
    places_mod.prepare(session_lab.places)
    try:
        raise ValueError("zebra-4711")
    except ValueError as exc:
        helper_module.Log(session_lab.places, A).error(exc)
    assert "zebra" not in Path(session_lab.places.log).read_text()


def test_BC3_the_requests_of_one_message_stay_below_the_limit():
    found = requests.Requests()
    for index in range(4):
        each = requests.Request(f"{index:016x}", "permission", {"text": of_size(200 * 1024), "about": "command"},
                                {"id": str(index), "type": "x"}, 0.0)
        found.open.append(each)
    shown = found.shown()
    assert [each["input"] is not None for each in shown] == [True, True, True, False]
    assert shown[3]["why"] == "too_long" and requests.size_of(shown) < 768 * 1024


@pytest.mark.parametrize("fields", [
    {"request": "short"}, {"request": A.upper()}, {"kind": "other"}, {"input": {"text": 7, "about": "command"}},
    {"input": {"text": "x", "about": "odd"}}, {"input": []}, {"kind": "question", "input": {"questions": []}},
    {"kind": "question", "input": {"questions": [{"text": "x"}]}}])
def test_BC2_a_request_in_a_wrong_form_is_let_go(desk, fields):  # noqa: F811
    follower = followed(desk)
    hook = request(desk, **{"name": A, **{key: value for key, value in fields.items() if key != "request"}}
                   ) if "request" not in fields else request(desk, fields["request"])
    assert let_go(hook) and names(desk, follower) == []


def test_BC2_a_request_of_a_helper_agent_or_a_second_one_on_a_connection(desk):  # noqa: F811
    follower, hook = followed(desk), request(desk, A)
    desk.say(hook, "request", request=B, kind="permission", tool="Bash", of=None, input={"text": "", "about": "other"})
    assert names(desk, follower) == [A] and not let_go(hook)
    assert let_go(request(desk, A))
    desk.say(desk.window("control"), "work", event="tool", tool="Bash", of=None)
    desk.report("blocked:kind=permission")
    assert names(desk, follower) == [A]


def test_BC2_both_sides_know_the_feature_by_the_same_word():
    path = Path(__file__).parent / "fixtures/sessions_requests_1.json"
    welcome = json.loads(path.read_text(encoding="utf-8"))["welcome"]
    assert welcome["features"] == list(FEATURES) == [REQUESTS]
    assert set(welcome) - {"t", "proto"} == set(wire.MESSAGES["welcome", "helper"]) - {"proto"}


def test_R6_T31_both_sides_know_the_same_messages():
    path = Path(__file__).parent / "fixtures/sessions_requests_1.json"
    told = [(each["from"], each["message"]) for each in json.loads(path.read_text(encoding="utf-8"))["messages"]]
    for sender, message in told:
        fields = {name: value for name, value in message.items() if name != "t"}
        assert set(fields) == set(wire.MESSAGES[message["t"], sender]), message["t"]
        decoder = wire.Decoder()
        assert json.loads(decoder.feed(wire.message(message["t"], sender, **fields))[0][1]) == message
    assert {message["t"] for _sender, message in told} == {
        "request", "held", "decision", "work", "follow", "live", "answer", "reply", "answered", "files"}
    given = next(message for _sender, message in told if message["t"] == "request")
    asked = requests.Requests()
    assert asked.ask(given, 0.0) == (True, [])
    answers = [message for _sender, message in told if message["t"] == "answer"]
    assert asked.answer(given["request"], answers[0]["answer"]) is None
    live = next(message for _sender, message in told if message["t"] == "live")
    shown = requests.Request("x", "permission", live["requests"][0]["input"], None, 0.0).shown()
    assert set(shown) == set(live["requests"][0])
