"""What the agent asks its user, from the question to its end. Given events and times, it says what to let go."""

from __future__ import annotations

import json
import re
from typing import Optional

from . import INPUT_LIMIT, OWN_WORDS, REQUESTS_LIMIT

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
        self.of = of
        self.since = since
        self.is_held = False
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
        self._plans = 0

    def find(self, name: object) -> Optional[Request]:
        return next((each for each in self.open if each.name == name), None)

    def ask(self, message: dict, now: float) -> tuple[bool, list[str]]:
        """A hook's question: whether it is held, and who is let go for it."""
        name, kind, given, of = (message.get(key) for key in ("request", "kind", "input", "of"))
        if not isinstance(name, str) or not ID.fullmatch(name) or kind not in KINDS or self.find(name) is not None:
            return False, []
        if of is not None or (given is not None and not is_input(kind, given)):
            return False, []
        if self._is_idle:
            # A slow hook: the terminal had its answer, and the turn is over, before this came.
            return False, []
        gone = self._end_main()
        request = Request(name, kind, given, None, now)
        request.is_held = True
        request.saw_blocked = self._is_blocked and not self._is_spent
        if given is None or size_of(given) > INPUT_LIMIT:
            request.input, request.why = None, "too_long"
        elif kind == "question" and _repeats(given["questions"]):
            request.why = "no_way"
        self.open.append(request)
        return True, gone

    def tool(self, tool: object, now: float) -> list[str]:
        """The agent is about to use a tool. Only a plan matters here: its question has no answer from outside."""
        if tool != PLAN:
            return []
        gone = self._end_main()
        self._plan = True
        self._show_plan(now)
        return gone

    def reported(self, state: str, now: float) -> list[str]:
        """The agent's own report of its state, also when it says the same again."""
        self._is_idle = state == "idle"
        if state == "waiting":
            self._is_blocked, self._is_spent = True, False
            for each in self._main():
                each.saw_blocked = True
            self._show_plan(now)
            return []
        self._is_blocked = self._is_spent = False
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
        """Take the user's answer; why it is not sent, or None when it goes to the hook."""
        found = self.find(name)
        if found is None or found.why == "at_desk":
            return "over"
        if not found.shown()["can_answer"] or not fits(found.kind, found.input or {}, answer):
            return "unclear"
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
            self._plans += 1
            request = Request(f"{self._plans:016x}", "permission", {"text": "", "about": "plan"}, None, now)
            request.saw_blocked, request.why = True, "no_way"
            self.open.append(request)

    def _end_main(self, which=lambda each: True, plan: bool = True) -> list[str]:
        ended = [each for each in self._main() if which(each)]
        self._plan = self._plan and not plan and not ended
        return self._remove(ended)

    def _remove(self, ended: list[Request]) -> list[str]:
        self.open = [each for each in self.open if each not in ended]
        self._is_spent = self._is_spent or (self._is_blocked and any(each.saw_blocked for each in ended))
        return [each.name for each in ended if each.is_held]


def _repeats(questions: list[dict]) -> bool:
    """Where a hook answers, each answer stands under its question's text, so two of the same cannot be told apart."""
    texts = [each["text"] for each in questions]
    return len(set(texts)) < len(texts)
