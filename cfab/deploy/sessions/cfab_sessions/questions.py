"""What the agent asks the terminal, and the one place that answers it, strictly in the order asked."""

from __future__ import annotations

import re
from collections import deque
from typing import NamedTuple, Optional

from . import FACTS_WAIT, QUESTION_WAIT

# Without the "?:" neither agent takes this for the answer, and neither reports a status.
STATUS_ANSWER = b"\x1b]7501;?:states=idle,working,done,blocked,error:kinds=permission,question,auth\x1b\\"
DEFAULT_ATTRIBUTES = b"\x1b[?62;22c"
NO_WINDOW_CURSOR = b"\x1b[1;1R"

_END = rb"(?:\x07|\x1b\\)"
_TEXT = rb"[^\x07\x1b]*"
# The form of each reply a terminal gives, by what was asked.
REPLIES: dict[str, re.Pattern[bytes]] = {
    "background": re.compile(rb"\x1b\]11;" + _TEXT + _END),
    "foreground": re.compile(rb"\x1b\]10;" + _TEXT + _END),
    "cursor_colour": re.compile(rb"\x1b\]12;" + _TEXT + _END),
    "attributes": re.compile(rb"\x1b\[\?[\d;]*c"),
    "secondary": re.compile(rb"\x1b\[>[\d;]*c"),
    "version": re.compile(rb"\x1bP>\|" + _TEXT + rb"\x1b\\"),
    "keyboard": re.compile(rb"\x1b\[\?\d+u"),
    "mode": re.compile(rb"\x1b\[\?(\d{1,9});(\d)\$y"),
    "status": re.compile(rb"\x1b\]7501;" + _TEXT + _END),
    "cursor": re.compile(rb"\x1b\[\d+;\d+R"),
    "cursor_page": re.compile(rb"\x1b\[\?[\d;]+R"),
    "capability": re.compile(rb"\x1bP[01][+$]r" + _TEXT + rb"\x1b\\"),
    "tertiary": re.compile(rb"\x1bP!\|" + _TEXT + rb"\x1b\\"),
    "palette": re.compile(rb"\x1b\]4;" + _TEXT + _END),
    "colour": re.compile(rb"\x1b\]1[3-9];" + _TEXT + _END),
    "graphics": re.compile(rb"\x1b_G" + _TEXT + rb"\x1b\\|\x1b\[\?[\d;]*S"),
    "clipboard": re.compile(rb"\x1b\]52;" + _TEXT + _END),
    "scheme": re.compile(rb"\x1b\[\?997;\d+n"),
}
REPLY_FACTS = ("background", "foreground", "cursor_colour", "attributes", "secondary", "version")
PASSED_ON = frozenset({"cursor", "cursor_page", "capability", "tertiary", "palette", "colour", "graphics", "clipboard",
                       "scheme"})
ASKED_MODES = (1, 7, 25, 1000, 1002, 1003, 1004, 1006, 1016, 1049, 2004, 2026, 2027, 2031, 2048)

# Everything a window asks its own terminal, the primary attributes last: every terminal answers those.
FACT_QUESTIONS = (b"\x1b]11;?\x1b\\\x1b]10;?\x1b\\\x1b]12;?\x1b\\\x1b[?u\x1b[>q\x1b[>c\x1b]7501;?\x1b\\"
                  + b"".join(b"\x1b[?%d$p" % mode for mode in ASKED_MODES) + b"\x1b[c")


class Question(NamedTuple):
    """One question, with what the followed state said at the moment it was asked."""

    kind: str
    text: bytes
    state: object = None


class Facts:
    """What a window found out about its terminal. ``complete`` ends the waiting for what is missing."""

    def __init__(self, now: float) -> None:
        self.deadline = now + FACTS_WAIT
        self.complete = False
        self.known: dict[str, object] = {}
        self.lacks: set[int] = set()

    def take(self, kind: str, reply: bytes) -> None:
        if kind in REPLY_FACTS:
            self.known[kind] = reply.decode("latin-1")
        elif kind == "mode":
            number, value = REPLIES["mode"].fullmatch(reply).groups()  # type: ignore[union-attr]
            if value == b"0":
                self.lacks.add(int(number))
            else:
                modes = self.known.setdefault("modes", [])
                modes.append(int(number))  # type: ignore[attr-defined]
        else:
            self.known[kind] = True
        if kind == "attributes":
            self.complete = True

    def late(self, now: float) -> bool:
        """Whether the wait has just ended without the last reply."""
        if self.complete or now < self.deadline:
            return False
        self.complete = True
        return True


def clean_facts(given: object) -> dict:
    """Facts as they came in a message, without anything that has not the form of a fact."""
    found: dict[str, object] = {}
    if not isinstance(given, dict):
        return found
    for kind in REPLY_FACTS:
        value = given.get(kind)
        if isinstance(value, str) and REPLIES[kind].fullmatch(value.encode("latin-1", "replace")):
            found[kind] = value
    for kind in ("keyboard", "status"):
        if given.get(kind) is True:
            found[kind] = True
    modes = given.get("modes")
    if isinstance(modes, list):
        found["modes"] = [mode for mode in modes if type(mode) is int]
    return found


class Queue:
    """The open questions. A fact on its way holds back the answers behind it, and nothing else."""

    def __init__(self) -> None:
        self.facts: dict = {}
        self.complete = False
        self.window = False
        self._open: deque[tuple[Question, float]] = deque()
        self._passed: Optional[Question] = None
        self._passed_until = 0.0
        self._answers: list[bytes] = []
        self._to_ask: list[Question] = []

    def set_facts(self, facts: dict, complete: bool, now: float) -> None:
        self.facts, self.complete = facts, complete
        self._advance(now)

    def set_window(self, present: bool, now: float) -> None:
        """Whether a window can be asked. A question passed to one that left is not waited for."""
        self.window = present
        if self._passed is not None:
            self._finish_passed(b"" if present or self._passed.kind != "cursor" else NO_WINDOW_CURSOR)
        self._advance(now)

    def ask(self, question: Question, now: float) -> None:
        self._open.append((question, now))
        self._advance(now)

    def reply(self, data: bytes, now: float) -> None:
        """The terminal's reply; one that fits no open question came too late and is dropped."""
        if self._passed is not None and REPLIES[self._passed.kind].fullmatch(data):
            self._finish_passed(data)
            self._advance(now)

    def tick(self, now: float) -> None:
        if self._passed is not None and now >= self._passed_until:
            self._finish_passed(b"")
        self._advance(now)

    def deadline(self) -> Optional[float]:
        if self._passed is not None:
            return self._passed_until
        return self._open[0][1] + QUESTION_WAIT if self._open else None

    def take_answers(self) -> bytes:
        answers, self._answers = b"".join(self._answers), []
        return answers

    def take_questions(self) -> list[Question]:
        """The questions a window has to pass on to its terminal now."""
        questions, self._to_ask = self._to_ask, []
        return questions

    def _finish_passed(self, answer: bytes) -> None:
        self._passed = None
        self._to_ask.clear()
        self._answers.append(answer)

    def _advance(self, now: float) -> None:
        while self._open and self._passed is None:
            question, asked_at = self._open[0]
            if question.kind in PASSED_ON:
                self._open.popleft()
                if self.window:
                    self._passed, self._passed_until = question, now + QUESTION_WAIT
                    self._to_ask.append(question)
                elif question.kind == "cursor":
                    self._answers.append(NO_WINDOW_CURSOR)
                continue
            answer = self._answer(question, self.complete or now >= asked_at + QUESTION_WAIT)
            if answer is None:
                return
            self._open.popleft()
            self._answers.append(answer)

    def _answer(self, question: Question, settled: bool) -> Optional[bytes]:
        """The answer, nothing for a question that gets none, or None while its fact may still come."""
        kind = question.kind
        if kind == "status":
            return STATUS_ANSWER
        if kind == "ready":
            return b"\x1b[0n"
        if kind in ("size", "unanswered"):
            return question.state if isinstance(question.state, bytes) else b""
        if kind in REPLY_FACTS:
            if kind in self.facts:
                return self.facts[kind].encode("latin-1")
            if not settled:
                return None
            return DEFAULT_ATTRIBUTES if kind == "attributes" else b""
        if kind == "keyboard":
            if self.facts.get("keyboard"):
                return b"\x1b[?%du" % question.state
            return b"" if settled else None
        number, switched_on = question.state  # type: ignore[misc]
        if number in self.facts.get("modes", ()):
            return b"\x1b[?%d;%d$y" % (number, 1 if switched_on else 2)
        return b"\x1b[?%d;0$y" % number if settled else None


def wanted_by(modes: object, data: bytes) -> bool:
    """Whether the agent asked to be told of a change of light and dark."""
    return REPLIES["scheme"].fullmatch(data) is not None and modes.is_on(2031)  # type: ignore[attr-defined]
