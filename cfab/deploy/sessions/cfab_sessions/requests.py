"""What the agent asks its user, from the question to its end. Given events and times, it says what to let go."""

from __future__ import annotations

import json
import os
import re
from typing import Callable, Optional

from . import CALLS_KEPT, INPUT_LIMIT, MADE_UP_LASTS, MOST_CHOICES, OWN_WORDS, REQUESTS_LIMIT

ID = re.compile(r"[0-9a-f]{16}")
KINDS = ("permission", "question")
ABOUTS = ("command", "edit", "plan", "other")
PLAN = "ExitPlanMode"


def size_of(given: object) -> int:
    """As many bytes as it takes on its way: everything that is not ASCII is escaped there."""
    return len(json.dumps(given))


def _is_text(*values: object) -> bool:
    return all(isinstance(value, str) for value in values)


def is_input(kind: object, given: object) -> bool:
    """Whether it has the one form that all agents' requests are brought into."""
    if not isinstance(given, dict):
        return False
    if kind == "permission":
        return _is_text(given.get("text")) and given.get("about") in ABOUTS
    questions = given.get("questions")
    return isinstance(questions, list) and bool(questions) and all(
        isinstance(each, dict) and _is_text(each.get("header"), each.get("text")) and type(each.get("several")) is bool
        and isinstance(each.get("choices"), list)
        and all(isinstance(choice, dict) and _is_text(choice.get("label"), choice.get("about"))
                for choice in each["choices"])
        for each in questions)


def fits(kind: str, given: dict, answer: object) -> bool:
    """Whether an answer has the form that its question asks for."""
    if not isinstance(answer, dict) or len(answer) != 1:
        return False
    if kind == "permission":
        return type(answer.get("allow")) is bool
    answers, questions = answer.get("questions"), given["questions"]
    return (isinstance(answers, list) and len(answers) == len(questions)
            and all(_answers(question, each) for question, each in zip(questions, answers)))


def _answers(question: dict, answer: object) -> bool:
    if not isinstance(answer, dict):
        return False
    choices, own = answer.get("choices"), answer.get("own")
    if not isinstance(choices, list) or not all(
            type(number) is int and 0 <= number < len(question["choices"]) for number in choices):
        return False
    if own is not None:
        return not choices and isinstance(own, str) and bool(own.strip()) and len(own) <= OWN_WORDS
    return len(set(choices)) == len(choices) and (len(choices) == 1 or question["several"] and bool(choices))


class Request:
    """One question. *is_held*: a hook waits for its answer."""

    def __init__(self, name: str, kind: str, given: Optional[dict], of: Optional[dict], since: float) -> None:
        self.name = name
        self.kind = kind
        self.input = given
        # The agent's call that it came from, where a report says what is asked.
        self.call: Optional[dict] = None
        self.is_clear = True
        self.of = of
        self.since = since
        self.is_held = False
        # Answered by keys in the agent's own card, so a key of somebody else since then gets in its way.
        self.is_typed = False
        self.was_disturbed = False
        self.saw_blocked = False
        self.why: Optional[str] = None

    def shown(self, with_input: bool = True) -> dict:
        why = self.why if with_input else "too_long"
        return {"request": self.name, "kind": self.kind, "input": self.input if with_input else None, "of": self.of,
                "since": self.since, "can_answer": why is None, "why": why}


class Requests:
    """The open questions of a session. What a method returns are the requests whose hooks are to be let go."""

    def __init__(self) -> None:
        self.open: list[Request] = []
        self._is_blocked = False
        self._is_idle = False
        # The agent is still reported as blocked for a question that has ended; the next one has yet to be reported.
        self._is_spent = False
        self._plan = False
        # For an agent without a hook that waits: whether a report's message is about this call, or names all of it.
        self.is_about: Optional[Callable[..., bool]] = None
        # Those that may still get a card, because a report can come before its call or after a later one.
        self._calls: list[dict] = []
        self._message = ""
        self._kind: Optional[str] = None
        self._may_hold = False
        self._made_up: Optional[float] = None
        self._made_up_until: Optional[float] = None

    def find(self, name: object) -> Optional[Request]:
        return next((each for each in self.open if each.name == name), None)

    def ask(self, message: dict, now: float) -> tuple[bool, list[str]]:
        """A hook's question: whether it is held, and who is let go for it."""
        name, kind, given, of = (message.get(key) for key in ("request", "kind", "input", "of"))
        if not isinstance(name, str) or not ID.fullmatch(name) or kind not in KINDS or self.find(name) is not None:
            return False, []
        if given is not None and not is_input(kind, given):
            return False, []
        if of is not None:
            return self._ask_for_helper(name, kind, given, of, now)
        if self._is_idle:
            # A slow hook: the terminal had its answer, and the turn is over, before this came.
            return False, []
        gone = self._end_main()
        request = self._add(name, kind, given, None, now)
        request.is_held = True
        request.saw_blocked = self._is_blocked and not self._is_spent
        return True, gone

    def _add(self, name: str, kind: str, given: Optional[dict], of: Optional[dict], now: float) -> Request:
        request = Request(name, kind, given, of, now)
        if given is None or size_of(given) > INPUT_LIMIT:
            request.input, request.why = None, "too_long"
        elif kind == "question" and _repeats(given["questions"]):
            request.why = "no_way"
        self.open.append(request)
        return request

    def _ask_for_helper(self, name: str, kind: str, given: Optional[dict], of: dict, now: float
                        ) -> tuple[bool, list[str]]:
        """While this is held the terminal shows nothing of it, so only for somebody who sees it elsewhere."""
        request = self._add(name, kind, given, of, now)
        request.is_held = self._may_hold
        if request.is_held:
            self._made_up = now if self._made_up is None else self._made_up
        else:
            self._to_desk([request], now)
        return request.is_held, []

    def _to_desk(self, asked: list[Request], now: float) -> list[str]:
        """Let the terminal ask. What was asked stays known until that prompt has come and gone."""
        held = [each.name for each in asked if each.is_held]
        for each in asked:
            each.is_held, each.why = False, "at_desk"
            each.saw_blocked = self._is_blocked and not self._is_spent
        if asked:
            self._made_up_until = now + MADE_UP_LASTS
        return held

    def may_hold(self, is_followed: bool, is_attended: bool, now: float) -> list[str]:
        """Whether a helper agent's request may be kept out of the terminal from now on."""
        self._may_hold = is_followed and not is_attended
        return [] if self._may_hold else self._to_desk([each for each in self.open if each.of and each.is_held], now)

    def agent_stopped(self, name: str) -> list[str]:
        return self._remove([each for each in self.open if each.of and each.of["id"] == name])

    def waiting_since(self) -> Optional[float]:
        """Since when the agent waits without saying so itself: its hook is held, or its prompt is on its way."""
        return self._made_up

    def deadline(self) -> Optional[float]:
        return self._made_up_until

    def tick(self, now: float) -> bool:
        """No prompt has come for what was let go, so it has ended some other way; whether that changed anything."""
        if self._made_up_until is None or now < self._made_up_until:
            return False
        self._made_up_until = None
        self._remove([each for each in self.open if each.why == "at_desk" and not each.saw_blocked])
        return True

    def tool(self, message: dict, now: float) -> list[str]:
        """The agent is about to use a tool. Whether it asks for it at all, only its report says."""
        tool, given = message.get("tool"), message.get("input")
        if self.is_about is not None:
            kind = "question" if isinstance(given, dict) and "questions" in given else "permission"
            if isinstance(tool, str) and is_input(kind, given):
                call = {"tool": tool, "kind": kind, "input": given, "has_passed": False}
                self._calls = [*self._calls, call][-CALLS_KEPT:]
                self._open_call(now)
            return []
        if tool != PLAN:
            return []
        gone = self._end_main()
        self._plan = True
        self._show_plan(now)
        return gone

    def _open_call(self, now: float) -> None:
        """A call and the report that waits for it, whichever came last. A later call can show that another is meant."""
        fitting = self._fitting()
        if not fitting or not self._is_blocked:
            return
        call = fitting[0]
        is_clear = all(each["input"] == call["input"] for each in fitting)
        for each in self._typed():
            if each.is_clear == is_clear and (not is_clear or each.call["input"] == call["input"]):
                return
            self._remove([each])
        request = self._add(os.urandom(8).hex(), call["kind"], call["input"], None, now)
        request.call, request.is_typed, request.saw_blocked, request.is_clear = call, True, True, is_clear
        if not is_clear:
            # Which of them the card shows cannot be told, so none is named and none is answered from outside.
            request.input, request.why = None, "no_way"
        elif request.why != "too_long":
            request.why = None if can_be_typed(request) else "no_way"

    def _fitting(self) -> list[dict]:
        """The calls that the report can be about: first those it names in full, then those that have not run yet."""
        found = [each for each in self._calls if self._is_about(each)]
        found = [each for each in found if self._is_about(each, is_whole=True)] or found
        return [each for each in found if not each["has_passed"]] or found

    def _is_about(self, call: Optional[dict], is_whole: bool = False) -> bool:
        return (self.is_about is not None and call is not None and call["kind"] == self._kind
                and self.is_about(self._message, call["tool"], call["input"], is_whole))

    def look_alikes(self, asked: Request) -> list[str]:
        """The other commands that a card may show, which a cut card can look like as well."""
        texts = [each["input"]["text"] for each in self._calls if each["kind"] == "permission"]
        return [text for text in texts if asked.input is not None and text != asked.input.get("text")]

    def _forget_calls(self) -> None:
        """The agent goes on: what had a card is over, and what was called before that needs none any more."""
        over = [each for request in self._typed() for each in ([request.call] if request.is_clear else self._fitting())]
        last = max((at for at, each in enumerate(self._calls) if any(each is one for one in over)),
                   default=len(self._calls))
        for each in self._calls[:last]:
            each["has_passed"] = True
        self._calls = [each for each in self._calls if not any(each is one for one in over)]

    def _typed(self) -> list[Request]:
        return [each for each in self.open if each.is_typed]

    def disturbed(self) -> None:
        """Somebody pressed a key in a window, which may have changed what the card shows."""
        for each in self._typed():
            each.was_disturbed = True

    def reported(self, state: str, now: float, message: str = "", kind: Optional[str] = None) -> list[str]:
        """The agent's own report of its state, also when it says the same again."""
        self._is_idle = state == "idle"
        if state == "waiting":
            self._is_blocked, self._is_spent = True, False
            self._made_up_until = None
            for each in self.open:
                each.saw_blocked = each.saw_blocked or each.of is None or each.why == "at_desk"
            self._settle()
            self._show_plan(now)
            if self.is_about is not None:
                self._message, self._kind = message, kind
                self._remove([each for each in self._typed() if not self._is_about(each.call)])
                self._open_call(now)
            return []
        self._is_blocked = self._is_spent = False
        if state == "idle":
            self._calls = []
        self._forget_calls()
        self._remove([each for each in self.open if each.why == "at_desk" and each.saw_blocked])
        return self._end_main(lambda each: each.saw_blocked or state == "idle", plan=state == "idle")

    def new_turn(self) -> list[str]:
        self._is_idle = False
        return self._end_main()

    def left(self, name: str) -> None:
        """The hook of a request has ended by itself."""
        found = self.find(name)
        if found is not None:
            self._remove([found])

    def answer(self, name: object, answer: object) -> Optional[str]:
        """Take the user's answer; why it is not sent, or None when it goes to the hook or is to be typed."""
        found = self.find(name)
        if found is None or found.why == "at_desk":
            return "over"
        if not found.shown()["can_answer"] or not fits(found.kind, found.input or {}, answer):
            return "unclear"
        if found.is_typed:
            return "typed" if found.was_disturbed else None
        self._remove([found])
        return None

    def shown(self) -> list[dict]:
        """All of them for a follower. What no longer fits into one message comes without its input."""
        room, found = REQUESTS_LIMIT, []
        for each in self.open:
            whole = each.shown()
            if size_of([whole]) > room:
                whole = each.shown(with_input=False)
            room -= size_of([whole])
            found.append(whole)
        return found

    def _main(self) -> list[Request]:
        return [each for each in self.open if each.of is None]

    def _show_plan(self, now: float) -> None:
        if self._plan and self._is_blocked and not self._is_spent and not self._main():
            request = Request(os.urandom(8).hex(), "permission", {"text": "", "about": "plan"}, None, now)
            request.saw_blocked, request.why = True, "no_way"
            self.open.append(request)

    def _end_main(self, which=lambda each: True, plan: bool = True) -> list[str]:
        ended = [each for each in self._main() if which(each)]
        self._plan = self._plan and not plan and not ended
        return self._remove(ended)

    def _remove(self, ended: list[Request]) -> list[str]:
        self.open = [each for each in self.open if each not in ended]
        self._is_spent = self._is_spent or (self._is_blocked and any(each.saw_blocked for each in ended))
        self._settle()
        return [each.name for each in ended if each.is_held]

    def _settle(self) -> None:
        """The made-up waiting is over when nothing is held for a helper agent and no prompt is on its way."""
        if self._made_up_until is None and not any(each.of and each.is_held for each in self.open):
            self._made_up = None


def can_be_typed(request: Request) -> bool:
    """Whether the agent's card for it can be answered by single keys."""
    given = request.input or {}
    if request.kind == "permission":
        return given.get("about") == "command"
    return all(0 < len(each["choices"]) <= MOST_CHOICES for each in given["questions"])


def _repeats(questions: list[dict]) -> bool:
    """Where a hook answers, each answer stands under its question's text, so two of the same cannot be told apart."""
    texts = [each["text"] for each in questions]
    return len(set(texts)) < len(texts)
