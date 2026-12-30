"""Answers and replies that are typed: what has to be on the screen before each key, and what stops the typing."""

from __future__ import annotations

import io
import json
import shutil
import signal
import subprocess
import tarfile
import time
from pathlib import Path

import pytest

from cfab_cli.sessionlib import HOOK_LIMIT, adapters, page, typed, typing_in
from cfab_cli.setup import sessions as setup_sessions
from tests.session_lab import SESSIONS_DIR, stays, wait_for
from tests.test_sessions_focus import desk, last_live, lives  # noqa: F401
from tests.test_sessions_helpers import away, files_of, tell
from tests.test_sessions_r5_setup import account  # noqa: F401
from tests.test_sessions_r7_hook import Below
from tests.test_sessions_requests import COMMAND, Asked, answered, followed, names, one

AGY = adapters.by_name("agy")
# Found here, since an account of its own has no PATH to it.
GIT = shutil.which("git") or "git"
RUN = {"name": "run_command", "args": {"CommandLine": "npm run build", "WaitMsBeforeAsync": 5000}}
CLICK, MOVED, WHEEL = b"\x1b[<0;5;5M", b"\x1b[<35;5;5M", b"\x1b[<64;5;5M"


def asking(*questions, **how):
    return {"name": "ask_question", "args": {"questions": [
        {"question": text, "options": list(options), "is_multi_select": several}
        for text, options, several in questions]}, **how}


COLOUR = ("Which colour?", ("Red", "Green", "Blue"), False)
FRUIT = ("Which fruits?", ("Apple", "Pear", "Plum", "Fig"), True)
STORE = ("Which store?", ("North", "South"), False)


class Typed(Asked):
    """The same for Antigravity, whose answers are keys."""

    def __init__(self, lab, **options) -> None:
        self.lab = lab
        self.held = lab.hold(options.pop("program", "agy"), **options)
        self.held.say("/cfab-planner")
        self.follower = self.follow()
        self.count = __import__("itertools").count(1)
        self.idle()

    def idle(self) -> None:
        self.follower.wait(lambda each: last_live(each)["status"]["state"] == "idle"
                           and last_live(each)["status"]["source"] == "agent")

    def path(self, call: dict) -> str:
        path = self.lab.root / f"call-{next(self.count)}.json"
        path.write_text(json.dumps(call), encoding="utf-8")
        return str(path)

    def call(self, call: dict) -> dict:
        """Have the agent make a call and show its card; the request that comes of it."""
        before = len(self.log("asked"))
        self.held.first.type(f"call {self.path(call)}\r")
        self.lab.wait_agent("asked", count=before + 1, pid=self.held.pid)
        found = self.open()
        self.mark()
        return found

    def mark(self) -> None:
        self.read = len(self.lab.agent_bytes(self.held.pid, "in"))

    def keys(self) -> bytes:
        """What the agent has read since the card came, without reports of the focus."""
        return self.lab.agent_bytes(self.held.pid, "in")[self.read:].replace(b"\x1b[I", b"").replace(b"\x1b[O", b"")

    def reply(self, text: str, client=None) -> dict:
        client = client or self.follower
        client.say("reply", reply="r-1", text=text)
        found = client.message("answered", count=len(client.named("answered")) + 1)
        assert found["id"] == "r-1"
        if found["is_sent"]:
            # It is answered when the Enter is on its way, not when the agent has read it.
            wait_for(lambda: self.lab.agent_bytes(self.held.pid, "in").endswith(b"\r"))
        return found


@pytest.fixture
def agy_lab(session_lab):
    session_lab.install_agents()
    session_lab.deploy_hooks()
    return session_lab


@pytest.fixture
def asked(agy_lab):
    return Typed(agy_lab)


SENT = (True, None)


def result(found: dict) -> tuple:
    return found["is_sent"], found["why"]


def test_R5_T1_BC4_a_command_opens_a_request(asked):
    found = asked.call(RUN)
    assert len(asked.requests()) == 1
    assert (found["kind"], found["input"], found["of"]) == ("permission", {"text": "npm run build", "about": "command"},
                                                            None)
    assert (found["can_answer"], found["why"]) == (True, None)
    assert [(each["out"], each["err"], each["code"]) for each in asked.log("called")] == [("", "", 0)]


def test_R5_T2_BC4_a_question_opens_a_request(asked):
    found = asked.call(asking(COLOUR))
    assert found["kind"] == "question" and found["can_answer"] is True
    asked_, = found["input"]["questions"]
    assert asked_["text"] == "Which colour?" and asked_["several"] is False
    assert [each["label"] for each in asked_["choices"]] == ["Red", "Green", "Blue"]


def test_R5_T3_BC4_report_and_call_in_either_order(asked):
    found = asked.call({**RUN, "report_first": True})
    assert found["input"]["text"] == "npm run build" and found["can_answer"] and len(asked.requests()) == 1


def report(state: str, message: str = "", kind: str = "permission") -> str:
    encoded = __import__("base64").b64encode(message.encode()).decode()
    return f"{state}:kind={kind}:app=antigravity:msg={encoded}"


def agy_desk(desk):  # noqa: F811
    desk.helper.adapter, desk.helper.registered = AGY, True
    desk.helper.requests.is_about = AGY.is_about
    desk.helper._record_due = lambda: None
    return followed(desk)


def told(desk, name: str, args: dict, **more) -> None:  # noqa: F811
    work = AGY.read_work({"hookEventName": "PreToolUse", "conversationId": "c-1", "rootConversationId": "c-1",
                          "toolCall": {"name": name, "args": args}, **more})
    if work is not None:
        desk.say(desk.window("control"), "work", **work)


def asked_of(desk, follower) -> list[dict]:  # noqa: F811
    desk.after(0.2)
    return lives(follower)[-1]["requests"]


def test_R5_T4_BC4_a_call_that_is_never_asked_about(desk):  # noqa: F811
    follower = agy_desk(desk)
    told(desk, **RUN)
    desk.report(report("working"))
    desk.report(report("idle"))
    assert asked_of(desk, follower) == []


def test_R5_T5_BC4_blocked_with_another_text(desk):  # noqa: F811
    follower = agy_desk(desk)
    told(desk, "run_command", {"CommandLine": "make a"})
    desk.report(report("blocked", "Approve Bash: make a"))
    first, = asked_of(desk, follower)
    told(desk, "run_command", {"CommandLine": "make b"})
    assert asked_of(desk, follower) == [first]
    desk.report(report("blocked", "Approve Bash: make b"))
    second, = asked_of(desk, follower)
    assert (first["input"]["text"], second["input"]["text"]) == ("make a", "make b")
    assert first["request"] != second["request"]


def test_R5_T6_BC4_it_ends_when_the_agent_is_not_blocked(desk):  # noqa: F811
    follower = agy_desk(desk)
    told(desk, **RUN)
    desk.report(report("blocked", "Approve Bash: npm run build"))
    name, = names(desk, follower)
    desk.report(report("working"))
    assert names(desk, follower) == []
    assert answered(desk, name, {"allow": True}) == (False, "over") and desk.helper.answers == b""
    # The same report again, without a call of its own, is about something nobody knows.
    desk.report(report("blocked", "Approve Bash: npm run build"))
    assert names(desk, follower) == []


@pytest.mark.parametrize("name, args, message", [
    ("run_command", {"CommandLine": "make"}, "Approve subagent action"),
    ("write_file", {"Path": "/w/a.py", "Content": "x"}, "Approve Write: /w/a.py"),
    ("run_command", {"CommandLine": "make"}, "Approve Bash: rm"),
    ("run_command", {"CommandLine": "make"}, ""),
    ("ask_question", {"questions": [{"question": "Which?", "options": list("abcdefghij")}]}, "Which?")])
def test_R5_T7_R26_what_cannot_be_answered(desk, name, args, message):  # noqa: F811
    follower = agy_desk(desk)
    told(desk, name, args)
    desk.report(report("blocked", message, "question" if name == "ask_question" else "permission"))
    found = asked_of(desk, follower)
    assert len(found) == (name == "ask_question")
    for each in found:
        assert (each["can_answer"], each["why"]) == (False, "no_way")
        assert answered(desk, each["request"], one([0])) == (False, "unclear")
    assert desk.helper.answers == b"" and desk.helper.typing is None


@pytest.mark.parametrize("message, text, is_same", [
    ("Approve Bash: make", "make", True), ("Approve Bash: make\n  b", "make b", True), ("make", "make", False),
    ("Approve Bash: " + "x" * 40 + "...", "x" * 90, True), ("Approve Bash: " + "x" * 39, "x" * 90, False),
    ("Approve Bash: ", "", False), ("Approve Bash: make", "make b", False)])
def test_BC4_whether_a_report_is_about_a_call(message, text, is_same):
    assert AGY.is_about(message, "run_command", {"text": text}) is is_same


def test_BC4_the_kind_of_the_report_has_to_fit_too(desk):  # noqa: F811
    follower = agy_desk(desk)
    told(desk, "ask_question", {"questions": [{"question": "Which?", "options": ["a", "b"]}]})
    desk.report(report("blocked", "Which?", "permission"))
    assert asked_of(desk, follower) == []
    desk.report(report("blocked", "Which?", "question"))
    assert len(asked_of(desk, follower)) == 1
    desk.report(report("blocked", "Which?", "auth"))
    assert asked_of(desk, follower) == []


FOLDER = "cd /w/storefront/services/checkout/v2 && "


def test_BC4_a_cut_report_that_fits_two_calls_names_none(desk):  # noqa: F811
    follower = agy_desk(desk)
    for command in ("make test", "rm -r build"):
        told(desk, "run_command", {"CommandLine": FOLDER + command})
    desk.report(report("blocked", "Approve Bash: " + FOLDER.strip() + "..."))
    found, = asked_of(desk, follower)
    assert (found["input"], found["can_answer"], found["why"]) == (None, False, "no_way")
    assert answered(desk, found["request"], {"allow": True}) == (False, "unclear") and desk.helper.answers == b""
    # With the card gone, what stood behind it is no longer in question.
    desk.report(report("working"))
    told(desk, "run_command", {"CommandLine": FOLDER + "make lint"})
    desk.report(report("blocked", "Approve Bash: " + FOLDER.strip() + "..."))
    found, = asked_of(desk, follower)
    assert found["input"]["text"] == FOLDER + "make lint" and found["can_answer"] is True


def test_BC4_a_whole_report_finds_its_call_behind_a_later_one(desk):  # noqa: F811
    follower = agy_desk(desk)
    for command in ("make a", "make b"):
        told(desk, "run_command", {"CommandLine": command})
    desk.report(report("blocked", "Approve Bash: make a"))
    assert [each["input"]["text"] for each in asked_of(desk, follower)] == ["make a"]


CUT = "Approve Bash: " + FOLDER.strip() + "..."


def texts(desk, follower):  # noqa: F811
    return [each["input"] and each["input"]["text"].removeprefix(FOLDER) for each in asked_of(desk, follower)]


def run_told(desk, *commands):  # noqa: F811
    for command in commands:
        told(desk, "run_command", {"CommandLine": FOLDER + command})


def test_BC4_a_later_call_that_fits_as_well_takes_the_text_away(desk):  # noqa: F811
    follower = agy_desk(desk)
    run_told(desk, "make test")
    desk.report(report("blocked", CUT))
    first, = asked_of(desk, follower)
    assert first["can_answer"] is True
    run_told(desk, "rm -r build")
    second, = asked_of(desk, follower)
    assert (second["input"], second["can_answer"], second["why"]) == (None, False, "no_way")
    assert answered(desk, first["request"], {"allow": True}) == (False, "over") and desk.helper.answers == b""


def test_BC4_the_next_of_several_calls_gets_its_card_too(desk):  # noqa: F811
    follower = agy_desk(desk)
    run_told(desk, "make a", "make b", "make b")
    for command in ("make a", "make b", "make b"):
        desk.report(report("blocked", "Approve Bash: " + FOLDER + command))
        assert texts(desk, follower) == [command]
        desk.report(report("working"))
        assert texts(desk, follower) == []


def test_BC4_a_call_that_ran_without_a_card_is_in_nobodys_way(desk):  # noqa: F811
    follower = agy_desk(desk)
    run_told(desk, "make test")
    desk.report(report("working"))
    desk.report(report("blocked", CUT))
    run_told(desk, "make lint")
    assert texts(desk, follower) == ["make lint"]


@pytest.mark.parametrize("calls", (("make test", "make test -k a"), ("make test -k a", "make test")))
def test_BC4_a_call_that_is_named_in_full_goes_first(desk, calls):  # noqa: F811
    follower = agy_desk(desk)
    run_told(desk, *calls)
    desk.report(report("blocked", "Approve Bash: " + FOLDER + "make test"))
    assert texts(desk, follower) == ["make test"]


def test_BC4_a_call_that_asks_nothing_makes_no_other_forgotten(desk):  # noqa: F811
    follower = agy_desk(desk)
    run_told(desk, "make test")
    told(desk, "invoke_subagent", {"TypeName": "builder", "Role": "Reads the cart"})
    desk.report(report("blocked", "Approve Bash: " + FOLDER + "make test"))
    assert texts(desk, follower) == ["make test"]


def test_R14_a_cut_card_that_fits_another_command_gets_no_key():
    begin = "echo " + "a" * 130
    card = command_card(begin + "\u2026")
    for others, key in (((), b"1"), (("make b",), b"1"), ((begin + " --production",), b"")):
        assert typing_in.for_command("p", begin + " --dry-run", True, others).look(card, False, 0.0) == key


def test_R5_T8_R14_allow_is_the_digit_1(asked):
    found = asked.call(RUN)
    assert result(asked.answer(found["request"], {"allow": True})) == SENT
    assert asked.keys() == b"1" and asked.lab.wait_agent("card ended", pid=asked.held.pid)["how"] == "allowed"


def test_R5_T9_R14_deny_is_escape_alone(asked):
    found = asked.call(RUN)
    assert result(asked.answer(found["request"], {"allow": False})) == SENT
    assert asked.keys() == b"\x1b" and asked.lab.wait_agent("card ended", pid=asked.held.pid)["how"] == "denied"


def test_R5_T9_R14_nothing_follows_an_escape_at_once(desk):  # noqa: F811
    desk.helper.escape_due = True
    assert desk.helper._next_input() == b"\x1b"
    desk.helper.answers = b"\x1b[I"
    assert desk.helper._next_input() == b"" and not desk.helper._next_input_ready()
    assert min(desk.helper._deadlines()) == pytest.approx(desk.clock.now + 0.05)
    desk.clock.now += 0.051
    assert desk.helper._next_input() == b"\x1b[I"


def test_R5_T10_R13_one_choice_is_its_digit(asked):
    found = asked.call(asking(COLOUR))
    assert result(asked.answer(found["request"], one([2]))) == SENT
    assert asked.keys() == b"3" and asked.log("card ended")[-1]["answers"] == ["Blue"]
    asked.gone()
    assert last_live(asked.follower)["status"]["state"] != "waiting"


def test_R5_T11_R13_several_choices_are_ticked_and_sent(asked):
    found = asked.call(asking(FRUIT))
    assert result(asked.answer(found["request"], one([0, 2]))) == SENT
    assert asked.keys() == b"13\r" and asked.log("card ended")[-1]["answers"] == [["Apple", "Plum"]]
    assert [each["ticked"] for each in asked.log("card")] == [[], [1], [1, 3]]


def test_R5_T12_R13_two_questions_one_after_the_other(asked):
    found = asked.call(asking(COLOUR, STORE, submit=True))
    answer = {"questions": [{"choices": [1], "own": None}, {"choices": [0], "own": None}]}
    assert result(asked.answer(found["request"], answer)) == SENT
    assert asked.keys() == b"21\r" and asked.log("card ended")[-1]["answers"] == ["Green", "North"]


def test_R13_the_last_of_several_questions_sends_them_all(asked):
    found = asked.call(asking(COLOUR, FRUIT))
    answer = {"questions": [{"choices": [1], "own": None}, {"choices": [3, 0], "own": None}]}
    assert result(asked.answer(found["request"], answer)) == SENT
    assert asked.keys() == b"241\r" and asked.log("card ended")[-1]["answers"] == ["Green", ["Apple", "Fig"]]


@pytest.mark.parametrize("own", ["use the south store", "nimm Süd, bitte 南"])
def test_R5_T13_R13_own_words_go_into_their_field(asked, own):
    found = asked.call(asking(STORE))
    assert result(asked.answer(found["request"], one(own=own))) == SENT
    assert asked.keys() == b"3" + own.encode() + b"\r"
    assert asked.log("card ended")[-1]["answers"] == [own]


def test_R5_T14_R13_own_words_behind_a_number_of_two_digits(asked):
    found = asked.call(asking(("Which?", list("abcdefghi"), False)))
    assert found["can_answer"] is True
    assert result(asked.answer(found["request"], one(own="other"))) == (False, "unclear")
    assert asked.keys() == b""
    assert result(asked.answer(found["request"], one([8]))) == SENT and asked.keys() == b"9"


@pytest.mark.parametrize("own", ["two\nlines", "\x1b[A", "a\rb"])
def test_R13_own_words_that_would_be_keys_are_not_typed(asked, own):
    found = asked.call(asking(STORE))
    assert result(asked.answer(found["request"], one(own=own))) == (False, "unclear") and asked.keys() == b""


def test_R5_T15_R13_nothing_is_typed_after_a_key_of_somebody(asked):
    found = asked.call(asking(COLOUR))
    asked.held.first.type(b"\x1b[B")
    wait_for(lambda: asked.keys() == b"\x1b[B")
    assert result(asked.answer(found["request"], one([0]))) == (False, "typed")
    stays(lambda: asked.keys() == b"\x1b[B", 0.2)


@pytest.mark.parametrize("kind, data, wanted", [("K", CLICK, (False, "typed")), ("P", MOVED, SENT), ("P", WHEEL, SENT)])
def test_R5_T16_BC5_a_click_stops_an_answer_and_a_movement_does_not(asked, kind, data, wanted):
    found = asked.call(asking(COLOUR))
    asked.held.first.send(kind, data)
    wait_for(lambda: asked.keys() == data)
    assert result(asked.answer(found["request"], one([0]))) == wanted
    assert asked.keys() == data + (b"1" if wanted == SENT else b"")


def test_R5_T17_R13_a_question_that_is_not_on_the_screen(asked):
    found = asked.call(asking(COLOUR))
    asked.held.first.type("")
    asked.held.first.say("size", cols=100, rows=4, px=[1000, 80])
    asked.follower.quiet(0.2)
    assert result(asked.answer(found["request"], one([0]))) == (False, "not_shown") and asked.keys() == b""


def test_R5_T18_R13_rows_that_do_not_fit_the_choices(asked):
    found = asked.call(asking(COLOUR, shown=["Red", "Grey", "Blue"]))
    assert result(asked.answer(found["request"], one([0]))) == (False, "not_shown") and asked.keys() == b""


@pytest.mark.parametrize("call, answer", [(asking(COLOUR), one([0])), (RUN, {"allow": True}), (RUN, {"allow": False})])
def test_R5_T19_R13_nothing_is_typed_on_the_second_screen(agy_lab, call, answer):
    agy_lab.configure_agents(alternate=True)
    asked = Typed(agy_lab)
    found = asked.call(call)
    assert result(asked.answer(found["request"], answer)) == (False, "not_shown") and asked.keys() == b""


LONG = "Which of the two stores should take over the orders that were placed before the change of the prices last month?"


@pytest.mark.parametrize("text", [(LONG + " " * 8 + "x" * 8)[:120], "どの店舗が先月の価格変更の前に出された注文を引き継ぐべきですか、教えてください"])
def test_R5_T20_R13_a_question_that_wraps_is_found(agy_lab, text):
    asked = Typed(agy_lab, size=(40, 24))
    found = asked.call(asking((text, ("North", "A choice that is itself longer than one row of the card"), False),
                              frame="│"))
    assert result(asked.answer(found["request"], one([1]))) == SENT and asked.keys() == b"2"


def test_R13_a_command_that_wraps_is_found(agy_lab):
    asked = Typed(agy_lab, size=(40, 24))
    found = asked.call({"name": "run_command", "args": {"CommandLine": "npm run build -- --filter storefront " * 5}})
    assert result(asked.answer(found["request"], {"allow": True})) == SENT and asked.keys() == b"1"


def shown(text: str, cols: int = 60, rows: int = 12) -> page.Page:
    made = page.Page(cols, rows, 1000)
    made._write(text.replace("\n", "\r\n"))
    return made


def command_card(*command: str, before: str = "") -> page.Screen:
    lines = [before, "Command", "Requesting permission for:", *command, "Run this command?", "> 1. Yes, run command",
             "  4. No, cancel"]
    return shown("\n".join(lines), cols=200, rows=20).screen()


BEGIN = "npm run build -- --filter storefront " * 5


@pytest.mark.parametrize("card, command, is_shown", [
    (command_card("   ls"), "ls", True),
    (command_card("   rm -r build", before="ls\nRequesting permission for: ls"), "ls", False),
    (command_card("   rm -r tools"), "ls", False),
    (command_card("   echo a", "ls"), "ls", False),
    (command_card("   echo a", "ls"), "echo a\nls", True),
    (command_card("   " + BEGIN + "a"), BEGIN + "b", False),
    (command_card("   " + BEGIN + "\u2026"), BEGIN + "b", True),
    (command_card("   npm run..."), "npm run build", False),
    (command_card(), "ls", False),
    (command_card(""), "", False)])
def test_R14_only_the_card_of_exactly_this_command(card, command, is_shown):
    assert typing_in.shows_command(card, command) is is_shown


@pytest.mark.parametrize("text, at, below, wanted", [
    ("> old\n> resume", 1, False, "resume"), ("> resume\nworking", 1, False, None), ("> resume\n", 1, False, None),
    ("> resume\n", 1, True, "resume"), ("> resume\n? for shortcuts\n", 2, True, "resume"),
    ("> resume\n? for shortcuts", 1, True, None), ("\n> resume", 0, True, None),
    ("\u2502 \u276f resume \u2502", 0, False, "resume")])
def test_D10_the_prompt_is_where_the_cursor_stands(text, at, below, wanted):
    screen = shown(text).screen()._replace(y=at)
    assert typing_in.prompt_row(screen, AGY.prompt_signs, below) == wanted


QUESTION = "Question 1/1: Which fruits?\n> 1. [ ] Apple\n  2. [ ] Pear\n  3. Write-in...\n"
ASKED = [{"text": "Which fruits?", "several": True, "choices": [{"label": "Apple", "about": ""},
                                                             {"label": "Pear", "about": ""}]}]


def test_R5_T21_R13_it_stops_when_the_picture_does_not_come():
    keys = typing_in.for_questions("r", ASKED, [{"choices": [0, 1], "own": None}])
    screen = shown(QUESTION).screen()
    assert keys.look(screen, False, 10.0) == b"1" and keys.deadline == 12.0
    assert keys.look(screen, False, 11.9) == b"" and keys.result is None
    assert keys.look(screen, False, 12.0) == b"" and keys.result == "not_shown"
    assert keys.look(shown(QUESTION.replace("[ ] Apple", "[x] Apple")).screen(), False, 12.1) == b""


def test_R5_T21_R13_a_card_that_stands_still(asked):
    found = asked.call(asking(COLOUR, STORE, frozen=True))
    begun = time.monotonic()
    answer = {"questions": [{"choices": [1], "own": None}, {"choices": [0], "own": None}]}
    assert result(asked.answer(found["request"], answer)) == (False, "not_shown")
    assert asked.keys() == b"2" and 1.9 < time.monotonic() - begun < 4


def test_R5_T22_R13_it_stops_when_another_picture_comes(asked):
    found = asked.call(asking(FRUIT, other_after="Really delete it?"))
    assert result(asked.answer(found["request"], one([0, 1]))) == (False, "not_shown") and asked.keys() == b"1"


def test_R5_T23_R13_it_stops_when_somebody_types_in_between(asked):
    found = asked.call(asking(FRUIT, frozen=True))
    asked.follower.say("answer", request=found["request"], answer=one([0, 1]))
    wait_for(lambda: asked.keys() == b"1")
    asked.held.first.type("x")
    assert result(asked.follower.message("answered")) == (False, "typed")
    wait_for(lambda: asked.keys() == b"1x")
    stays(lambda: asked.keys() == b"1x", 0.2)


def test_R5_T24_R13_never_two_at_once(asked):
    found = asked.call(asking(FRUIT, frozen=True))
    asked.follower.say("answer", request=found["request"], answer=one([0, 1]))
    wait_for(lambda: asked.keys() == b"1")
    other = asked.follow()
    assert result(asked.answer(found["request"], one([2]), other)) == (False, "busy")
    assert result(asked.reply("resume", other)) == (False, "busy")
    assert result(asked.follower.message("answered")) == (False, "not_shown") and asked.keys() == b"1"


def test_R5_T25_BC5_what_the_helper_types_is_nobody(asked):
    path = asked.path(asking(COLOUR))
    asked.held.first.type(f"later 0.4 call {path}\r")
    asked.lab.wait_agent("later", pid=asked.held.pid)
    away(asked)
    found = asked.open()
    asked.lab.wait_agent("asked", pid=asked.held.pid)
    before = len(asked.follower.named("live"))
    assert result(asked.answer(found["request"], one([0]))) == SENT
    asked.gone()
    assert not any(each["at"] for each in asked.follower.named("live")[before:])


@pytest.mark.parametrize("program", ["agy", "claude"])
def test_R5_T26_R13_a_reply_is_typed_and_then_sent(agy_lab, program):
    asked = Typed(agy_lab, program=program)
    asked.mark()
    turns = len(asked.log("turn"))
    assert result(asked.reply("resume")) == SENT
    assert agy_lab.wait_agent("turn", count=turns + 1, pid=asked.held.pid)["text"] == "resume"
    assert asked.keys() == b"resume\r"


def test_R5_T27_R13_a_suggestion_does_not_hinder_it(agy_lab):
    agy_lab.configure_agents(suggestion="Try: write a test for the storefront")
    asked = Typed(agy_lab)
    asked.mark()
    assert result(asked.reply("resume")) == SENT and asked.keys() == b"resume\r"


def test_R5_T28_R13_no_enter_when_the_prompt_holds_something_else(agy_lab):
    agy_lab.configure_agents(left_in_prompt="abc")
    asked = Typed(agy_lab)
    asked.mark()
    assert result(asked.reply("resume")) == (False, "unclear")
    stays(lambda: asked.keys() == b"resume", 0.2)
    assert result(asked.reply("resume")) == (False, "typed") and asked.keys() == b"resume"


def test_R5_T29_R13_it_is_not_typed_over_unsent_text(asked):
    asked.held.first.type("abc")
    wait_for(lambda: asked.lab.agent_bytes(asked.held.pid, "in").endswith(b"abc"))
    asked.mark()
    assert result(asked.reply("resume")) == (False, "typed") and asked.keys() == b""


def test_R5_T30_R13_keys_before_the_last_message_do_not_count(asked):
    asked.held.say("hello")
    asked.follower.quiet(0.3)
    asked.idle()
    asked.mark()
    assert result(asked.reply("resume")) == SENT and asked.keys() == b"resume\r"


@pytest.mark.parametrize("key, wanted", [("1", SENT), ("\x1b", (False, "typed"))])
def test_R5_T31_R13_keys_that_answered_a_question(asked, key, wanted):
    asked.held.first.type(f"later 0.4 call {asked.path(asking(COLOUR))}\r")
    asked.lab.wait_agent("later", pid=asked.held.pid)
    # A message that the agent took leaves nothing unsent of what was typed until then.
    asked.held.control().say("event", event="UserPromptSubmit", conversation=None, source=None)
    asked.open()
    asked.lab.wait_agent("asked", pid=asked.held.pid)
    asked.held.first.type(key)
    asked.gone()
    asked.idle()
    asked.follower.quiet(0.2)
    asked.mark()
    assert result(asked.reply("resume")) == wanted
    assert asked.keys() == (b"resume\r" if wanted == SENT else b"")


def test_R5_T32_R13_the_mouse_leaves_no_text(asked):
    asked.held.first.send("K", CLICK)
    asked.held.first.send("P", WHEEL)
    wait_for(lambda: asked.lab.agent_bytes(asked.held.pid, "in").endswith(WHEEL))
    asked.mark()
    assert result(asked.reply("resume")) == SENT and asked.keys() == b"resume\r"


@pytest.mark.parametrize("data, is_mouse", [(CLICK, True), (CLICK * 2, True), (CLICK + b"a", False), (b"", False),
                                            (b"\x1b[M !!", True), (b"\x1b", False)])
def test_R13_what_counts_as_the_mouse(data, is_mouse):
    assert typed.is_only_mouse(data) is is_mouse


@pytest.mark.parametrize("data, is_escape", [(b"\x1b", True), (b"\x1b[27u", True), (b"\x1b[A", False), (b"1", False)])
def test_R13_what_counts_as_escape(data, is_escape):
    assert typed.is_escape(data) is is_escape


def test_R5_T33_R13_a_late_digit_in_the_prompt_is_seen(desk):  # noqa: F811
    helper = desk.helper
    follower = agy_desk(desk)
    helper.scanner = __import__("cfab_cli.sessionlib.screen", fromlist=["x"]).Scanner(60, 12)
    helper.scanner.feed(b"Question 1/1: Which colour?\r\n> 1. Red\r\n  2. Green\r\n  3. Write-in...\r\n")
    told(desk, "ask_question", {"questions": [{"question": "Which colour?", "options": ["Red", "Green"]}]})
    desk.report(report("blocked", "Which colour?", "question"))
    name, = names(desk, follower)
    client = desk.window("control")
    desk.say(client, "answer", request=name, answer=one([0]))
    assert helper.answers == b"1"
    helper.answers = b""
    # It ended by itself at that moment, so the digit lands in the prompt.
    desk.report(report("working"))
    helper.scanner.feed(b"\x1b[H\x1b[2J> 1")
    desk.report(report("idle"))
    desk.say(client, "reply", reply="r-1", text="resume")
    assert [(each["is_sent"], each["why"]) for each in client.told if each["t"] == "answered"][-1] == (False, "typed")
    assert helper.answers == b""


@pytest.mark.parametrize("why", ["works", "asks", "is only guessed"])
def test_R5_T34_R13_a_busy_agent_gets_no_reply(desk, why):  # noqa: F811
    agy_desk(desk)
    if why == "works":
        desk.report("working")
    elif why == "asks":
        told(desk, **RUN)
        desk.report(report("blocked", "Approve Bash: npm run build"))
    client = desk.window("control")
    desk.say(client, "reply", reply="r-1", text="resume")
    assert client.told[-1] == {"t": "answered", "id": "r-1", "is_sent": False, "why": "busy"}
    assert desk.helper.answers == b""


@pytest.mark.parametrize("text", ["", "  ", "two\nlines", "\x1b", None, "x" * 201])
def test_R13_a_reply_that_cannot_be_typed(desk, text):  # noqa: F811
    agy_desk(desk)
    desk.report("idle")
    client = desk.window("control")
    desk.say(client, "reply", reply="r-1", text=text)
    assert client.told[-1]["why"] == "unclear" and desk.helper.answers == b""


def test_R5_T35_R13_no_reply_on_the_second_screen(agy_lab):
    agy_lab.configure_agents(alternate=True)
    asked = Typed(agy_lab)
    asked.mark()
    assert result(asked.reply("resume")) == (False, "not_shown") and asked.keys() == b""


def test_R5_T36_R13_never_between_the_bytes_of_a_paste(asked):
    asked.mark()
    asked.held.first.type(b"\x1b[200~one ")
    assert asked.reply("resume")["is_sent"] is False
    asked.held.first.type(b"two\x1b[201~")
    wait_for(lambda: asked.keys() == b"\x1b[200~one two\x1b[201~")


def test_R5_T36_R13_an_answer_waits_for_no_paste(desk):  # noqa: F811
    follower = agy_desk(desk)
    window = desk.window()
    desk.bytes(window, "K", b"\x1b[200~one ")
    assert desk.helper._next_input() == b"\x1b[200~one "
    told(desk, **RUN)
    desk.report(report("blocked", "Approve Bash: npm run build"))
    name, = names(desk, follower)
    assert answered(desk, name, {"allow": True})[0] is False and desk.helper.answers == b""


def child(event: str, name: str = "c-2", **more) -> dict:
    return {"hookEventName": event, "conversationId": name, "rootConversationId": "c-1", **more}


def agy_tell(asked, event: str, **fields) -> None:
    path = asked.path({"hookEventName": event, **fields})
    before = len(asked.log("told"))
    asked.held.first.type(f"event {path}\r")
    codes = asked.lab.wait_agent("told", count=before + 1, pid=asked.held.pid)["codes"]
    assert codes and {(each[0], each[1], each[2]) for each in codes} == {
        (0, "" if event == "PreToolUse" else "{}", "")}


@pytest.mark.parametrize("args, title, kind", [
    ({"Role": "Writes the plan", "TypeName": "plan-writer", "Prompt": "x"}, "Writes the plan", "plan-writer"),
    ({"TypeName": "plan-writer"}, "plan-writer", "plan-writer")])
def test_R5_T37_R5_T38_R3_a_helper_agent_from_its_call_to_its_stop(asked, args, title, kind):
    agy_tell(asked, "PreToolUse", conversationId="c-1", rootConversationId="c-1",
             toolCall={"name": "invoke_subagent", "args": args})
    agy_tell(asked, "SessionStart", conversationId="c-2", rootConversationId="c-1")
    asked.follower.wait(lambda each: last_live(each)["agents"])
    found, = last_live(asked.follower)["agents"]
    assert (found["id"], found["title"], found["type"]) == ("c-2", title, kind)
    agy_tell(asked, "Stop", conversationId="c-2", rootConversationId="c-1", fullyIdle=False)
    agy_tell(asked, "Stop", conversationId="c-2", rootConversationId="c-1", fullyIdle=True)
    asked.follower.wait(lambda each: not last_live(each)["agents"])


def test_R5_T39_R3_no_event_of_a_child_touches_the_session(asked):
    before = asked.lab.records()[0]
    root = before["conversation"]["id"]
    for event, more in (("SessionStart", {}), ("PreInvocation", {"lastUserInput": "/cfab-factory run x",
                                                                "invocationNum": 0}), ("Stop", {"fullyIdle": True})):
        agy_tell(asked, event, conversationId="c-2", rootConversationId=root, **more)
    after, = asked.lab.records()
    assert (after["conversation"], after["type"]) == (before["conversation"], "planner")
    assert asked.held.info()["conversation"] == root


def test_R5_T40_D25_touched_files_are_known_by_their_path(asked):
    agy_tell(asked, "PreToolUse", toolCall={"name": "write_file", "args": {"Path": "/w/a", "Content": "zebra-4711"}})
    agy_tell(asked, "PreToolUse", toolCall={"name": "edit_file", "args": {
        "Path": "/w/b", "Target": "zebra-4711", "Replacement": "zebra-4711"}}, conversationId="c-2",
             rootConversationId="c-1")
    wait_for(lambda: len(files_of(asked)["files"]) == 2)
    assert [each["path"] for each in files_of(asked)["files"]] == ["/w/a", "/w/b"]
    assert "zebra" not in json.dumps(asked.follower.messages)
    work = AGY.read_work({"hookEventName": "PreToolUse",
                          "toolCall": {"name": "write_file", "args": {"Path": "/w/a", "Content": "zebra-4711"}}})
    assert work == {"event": "file", "of": None, "tool": "write_file", "file": "/w/a"}


@pytest.mark.parametrize("given", [
    {"hookEventName": "PreToolUse"}, {"hookEventName": "PreToolUse", "toolCall": {"name": "run_command", "args": []}},
    {"hookEventName": "PreToolUse", "toolCall": {"name": "run_command", "args": {}}},
    {"hookEventName": "PreToolUse", "toolCall": {"name": "write_file", "args": {"Path": 7}}},
    {"hookEventName": "PreToolUse", "toolCall": {"name": "ask_question", "args": {"questions": [{"question": "x"}]}}},
    child("PreToolUse", toolCall={"name": "run_command", "args": {"CommandLine": "make"}}),
    {"hookEventName": "SessionStart", "conversationId": "c-1", "rootConversationId": "c-1"},
    {"hookEventName": "Stop", "fullyIdle": False}])
def test_BC2_events_that_say_nothing(given):
    assert AGY.read_work(given) is None


@pytest.fixture
def below(session_lab):
    made = Below(session_lab)
    made.listen()
    yield made
    made.server.close()


HOOK = str(SESSIONS_DIR / "hook.py")
WITH = "import sys, runpy; sys.argv = [{0!r}, *sys.argv[1:], *{1!r}]; runpy.run_path({0!r}, run_name='__main__')"


@pytest.mark.parametrize("more, silent", [(["tool"], ""), ([], "{}")])
@pytest.mark.parametrize("stdin", ["data", "open"])
def test_R5_T41_R5_T42_BC2_the_silent_answer_fits_the_event(below, more, silent, stdin):
    given = {"hookEventName": "PreToolUse" if more else "Stop", "conversationId": "c-1"}
    code, out, err, took = below.run("native", given, stdin=stdin, code=WITH.format(HOOK, more))
    assert (code, out, err) == (0, silent, "") and took < 2 * HOOK_LIMIT + 0.5


def test_R5_T43_BC2_only_a_message_is_a_contact(below, session_lab):
    path = Path(session_lab.places.state) / "agents/agy.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('{"agent": "agy"}')
    for given in ({"hookEventName": "SessionStart", "conversationId": "c-1"},
                  {"hookEventName": "PreToolUse", "toolCall": {"name": "run_command", "args": {"CommandLine": "x"}}},
                  {"hookEventName": "Stop", "fullyIdle": True}):
        assert below.run("native", given)[:2] == [0, "{}"]
    assert path.read_text() == '{"agent": "agy"}'
    assert not list(Path(session_lab.places.live).glob("*.hook"))


def test_R5_T44_BC2_the_fallbacks_files(tmp_path):
    files = setup_sessions.hook_files(SESSIONS_DIR, tmp_path / "claude", tmp_path / "agy", "/opt/py/python3", Path("/r"))
    of = {each.template: each for each in files}
    group = json.loads(of["hooks/agy-fallback/hooks.json"].content)["cfab-hooks-fallback"]
    plain = [{"type": "command", "command": "./hook", "timeout": 5}]
    assert group["SessionStart"] == group["Stop"] == group["PreInvocation"] == plain
    entry, = group["PreToolUse"]
    assert entry == {"matcher": "ask_question|run_command|invoke_subagent|write_file|edit_file",
                     "hooks": [{"type": "command", "command": "./hook tool", "timeout": 5}]}
    assert of["hooks/agy-fallback/hook"].content.decode().endswith('/r/hook.py agy native "$@"\n')


def old_runtime(where: Path) -> Path:
    """The runtime of 1.1.1, out of the repository's own history."""
    root = SESSIONS_DIR.parents[2]
    for name in ("v1.1.1", "5964d0c"):
        done = subprocess.run([GIT, "-C", str(root), "archive", name, "cfab/deploy/sessions"], capture_output=True)
        if done.returncode == 0:
            with tarfile.open(fileobj=io.BytesIO(done.stdout)) as archive:
                archive.extractall(where, filter="data")
            return where / "cfab/deploy/sessions"
    pytest.skip("this checkout has no history")


def test_R5_T45_setup_updates_checks_and_removes_the_hook_files(account, tmp_path):  # noqa: F811
    account.base.add_stub("agy")
    account.setup()
    fallback, claude = account.plugins / "cfab-hooks-fallback", account.home / ".claude/skills/cfab-hooks"
    old = old_runtime(tmp_path / "old")
    interpreter = (account.runtime / "interpreter").read_text().strip()
    new = {}
    for each in setup_sessions.hook_files(old, account.home / ".claude", account.plugins.parent, interpreter,
                                          account.runtime):
        new[each.dest] = each.dest.read_bytes()
        each.dest.write_bytes(each.content)
    changed = {str(path) for path, content in new.items() if path.read_bytes() != content}
    assert {str(fallback / "hooks.json"), str(fallback / "hook"), str(claude / "hooks/hooks.json")} <= changed
    found = account.check()
    assert found["state"] == "drifted" and {each["path"] for each in found["differences"]} == changed
    assert account.setup()["statuses"]["sessions"] == "deployed"
    assert {path: path.read_bytes() for path in new} == new and account.check()["state"] == "current"
    account.setup("--remove")
    assert not any(path.exists() for path in new)


def test_R5_T46_a_hook_file_the_user_changed(account):  # noqa: F811
    account.base.add_stub("agy")
    account.setup()
    results = []
    for path in (account.plugins / "cfab-hooks-fallback/hooks.json", account.plugins / "cfab-hooks/hooks.json"):
        good = path.read_bytes()
        path.write_text('{"mine": {}}')
        done = account.setup()
        results.append((path.read_bytes() == good, len(done["backups"]), done["statuses"]["sessions"]))
    assert results[0] == results[1] == (True, 1, "deployed")


def test_R5_T47_the_screen_can_be_read():
    made = page.Page(40, 5, 1000)
    made._write("one\r\ntwo 南")
    made.sequence(b"", b"4;7", b"", b"H")
    screen = made.screen()
    assert screen.rows == ["one", "two 南", "", "", ""]
    assert (screen.x, screen.y, screen.is_second) == (6, 3, False)
    made.sequence(b"?", b"1049", b"", b"h")
    assert made.screen().is_second is True


@pytest.mark.parametrize("old_side", ["helper", "hook"])
def test_R5_T48_old_and_new_together_leave_the_prompt(session_lab, tmp_path, old_side):
    session_lab.install_agents()
    old = old_runtime(tmp_path / "old")
    helper, hook = (old, SESSIONS_DIR) if old_side == "helper" else (SESSIONS_DIR, old)
    session_lab.deploy_hooks(runtime=hook)
    if old_side == "hook":
        for each in setup_sessions.hook_files(old, session_lab.home / ".claude", session_lab.home / ".gemini/config",
                                              "/usr/bin/python3", old):
            each.dest.write_bytes(each.content)
    held = session_lab.hold(runtime=helper)
    held.say("/cfab-planner")
    path = session_lab.root / "call.json"
    path.write_text(json.dumps(COMMAND))
    held.first.type(f"permission {path}\r")
    session_lab.wait_agent("asked", pid=held.pid)
    if old_side == "helper":
        ended = session_lab.wait_agent("hook ended", pid=held.pid)
        assert (ended["out"], ended["code"], ended["err"]) == ("", 0, "")
    else:
        follower = held.control()
        follower.say("follow")
        assert follower.message("live")["requests"] == []
    held.first.type("1")
    assert session_lab.wait_agent("settled", pid=held.pid)["by"] == "key"
    held.say("and on")
    assert held.info()["conversation"] == session_lab.records()[0]["conversation"]["id"]


def test_R5_T49_R25_nothing_typed_is_stored(asked):
    found = asked.call(asking(("zebra-4711?", ("Yes", "No"), False)))
    assert result(asked.answer(found["request"], one(own="zebra-4711"))) == SENT
    asked.gone()
    asked.held.say("next")
    asked.follower.quiet(0.3)
    asked.idle()
    assert result(asked.reply("zebra-4711")) == SENT
    asked.held.signal("agent", signal.SIGTERM)
    asked.held.wait_gone()
    for path in asked.lab.home.rglob("*"):
        if path.is_file() and "fake-" not in str(path) and path.name != ".fake-agent.json":
            assert b"zebra-4711" not in path.read_bytes(), path
