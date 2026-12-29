"""Answers that are typed into the agent's own card, and looked at after every key.

It is given the screen and the time and says which keys come next, or why it stops. What it does not recognise ends
the typing: a number typed into the wrong thing is worse than no answer.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Callable, NamedTuple, Optional

from . import MOST_CHOICES, PICTURE_AFTER_KEY, PROMPT_AFTER_TEXT
from .page import Screen

ESCAPE, ENTER = b"\x1b", b"\r"
# So much of a text has to be on the screen; the card may cut the rest.
SEEN = 120
LONGEST_REPLY = 200
OWN_FIELD = "Your answer"

_FRAME = re.compile(r"[\s\u2500-\u257f\u2800-\u28ff]+")
_QUESTION = re.compile(r"[\s\u2500-\u257f]*Question (\d+)/(\d+):")
_ROW = re.compile(r"[\s\u2500-\u257f>❯]*?(\d{1,2})\. (?:\[([ xX✓✔])\] )?(.*)")
_YES = re.compile(r"[\s\u2500-\u257f>❯]*1\. Yes\b")
_SUBMIT = re.compile(r"\bSubmit\b")


def squeezed(text: str) -> str:
    """Without white space, frames and what is not shown: a card breaks its lines where it likes."""
    return "".join(char for char in _FRAME.sub("", text) if unicodedata.category(char) not in ("Cc", "Cf"))


def is_typable(text: object, longest: int) -> bool:
    """Whether a text can be typed: a line end or an escape in it would be a key."""
    return (isinstance(text, str) and 0 < len(text) <= longest and bool(text.strip())
            and not any(unicodedata.category(char) in ("Cc", "Cs") for char in text))


def _begins(text: str) -> str:
    return squeezed(text[:SEEN])


def shows_command(screen: Screen, text: str) -> bool:
    """Whether the card for this command stands there, with the row that allows it below."""
    if screen.is_second:
        return False
    at = next((index for index in range(len(screen.rows) - 1, -1, -1) if _YES.match(screen.rows[index])), None)
    return at is not None and bool(_begins(text)) and _begins(text) in squeezed("".join(screen.rows[:at]))


class Card(NamedTuple):
    """One question on the screen: its place among all, its text and its numbered rows."""

    number: int
    count: int
    text: str
    rows: list[tuple[Optional[str], str]]


def read_card(screen: Screen) -> Optional[Card]:
    if screen.is_second:
        return None
    at = next((index for index in range(len(screen.rows) - 1, -1, -1) if _QUESTION.match(screen.rows[index])), None)
    if at is None:
        return None
    match = _QUESTION.match(screen.rows[at])
    text, rows = screen.rows[at][match.end():], []  # type: ignore[union-attr]
    for line in screen.rows[at + 1:]:
        row = _ROW.match(line)
        if row and int(row[1]) == len(rows) + 1:
            rows.append((row[2], row[3]))
        elif not rows:
            text += line
        else:
            rows[-1] = rows[-1][0], rows[-1][1] + line
    return Card(int(match[1]), int(match[2]), squeezed(text), rows)  # type: ignore[index]


def shows_question(screen: Screen, questions: list[dict], index: int, ticked: Optional[set[int]] = None) -> bool:
    """Whether exactly this question stands there: its text, all its choices, and what is ticked."""
    card, asked = read_card(screen), questions[index]
    if card is None or (card.number, card.count) != (index + 1, len(questions)):
        return False
    if not card.text.startswith(_begins(asked["text"])) or len(card.rows) != len(asked["choices"]) + 1:
        return False
    for number, choice in enumerate(asked["choices"]):
        tick, shown = card.rows[number]
        if squeezed(shown) != squeezed(choice["label"]) or (tick is not None) != asked["several"]:
            return False
        if ticked is not None and (tick != " ") != (number in ticked):
            return False
    return True


def _shows_field(screen: Screen, text: str = "") -> bool:
    rows = [squeezed(row) for row in screen.rows]
    at = next((index for index in range(len(rows) - 1, -1, -1) if rows[index].startswith(squeezed(OWN_FIELD))), None)
    return not screen.is_second and at is not None and squeezed(text) in "".join(rows[at:])


def _asks_to_submit(screen: Screen) -> bool:
    return not screen.is_second and read_card(screen) is None and any(map(_SUBMIT.search, screen.rows))


def prompt_row(screen: Screen, signs: tuple[str, ...]) -> Optional[str]:
    """What the prompt holds. Some agents leave the cursor below it, so then the lowest row with the sign counts."""
    for row in [screen.rows[screen.y], *reversed(screen.rows)]:
        text = row.strip(" \u2502\u2503\u00a0")
        if text.startswith(signs):
            return text[1:].strip(" \u00a0")
    return None


class Step(NamedTuple):
    """Keys, and what has to be on the screen before they are typed."""

    expects: Callable[[Screen], bool]
    keys: bytes


class Typing:
    """One answer or reply on its way. ``result`` is None while it goes on, "" when all was typed, else why not."""

    def __init__(self, name: str, steps: list[Step], *, waits: float = PICTURE_AFTER_KEY, missing: str = "not_shown",
                 submits: bool = False, until_over: bool = True) -> None:
        self.name = name
        self.is_reply = not until_over
        self.result: Optional[str] = None
        self.typed = b""
        self._steps = steps
        self._waits, self._missing, self._submits, self._until_over = waits, missing, submits, until_over
        self.deadline: Optional[float] = None

    def look(self, screen: Screen, is_over: bool, now: float) -> bytes:
        """The keys to type now, if any. *is_over*: the agent waits for this answer no longer."""
        if self.result is not None:
            return b""
        if is_over:
            # Before the last key it was answered in some other way.
            self.stop("over" if self._steps else "")
        elif self._steps and self._steps[0].expects(screen):
            return self._type(self._steps.pop(0).keys, now)
        elif not self._steps and self._submits and _asks_to_submit(screen):
            self._submits = False
            return self._type(ENTER, now)
        elif self.deadline is None or now >= self.deadline:
            # Before the first key everything has to be there already.
            self.stop(self._missing)
        return b""

    def stop(self, why: str) -> None:
        if self.result is None:
            self.result, self.deadline = why, None

    def _type(self, keys: bytes, now: float) -> bytes:
        self.typed += keys
        self.deadline = now + self._waits
        if not self._steps and not self._until_over:
            self.stop("")
        return keys


def for_command(name: str, text: str, is_allowed: bool) -> Typing:
    return Typing(name, [Step(lambda screen: shows_command(screen, text), b"1" if is_allowed else ESCAPE)])


def for_questions(name: str, questions: list[dict], answers: list[dict]) -> Optional[Typing]:
    """The keys for every question, or None when one of them has no key of its own or cannot be typed."""
    steps: list[Step] = []
    for index, (asked, answer) in enumerate(zip(questions, answers)):
        def stands(screen: Screen, index: int = index, ticked: Optional[set[int]] = None) -> bool:
            return shows_question(screen, questions, index, ticked)

        def is_ticked(count: int, stands: Callable = stands, chosen: list = answer["choices"]) -> Callable:
            return lambda screen: stands(screen, ticked=set(chosen[:count]))

        own, last = answer["own"], len(asked["choices"]) + 1
        if len(asked["choices"]) > MOST_CHOICES or (own is not None and (
                last > MOST_CHOICES or not is_typable(own, len(own)))):
            return None
        first = is_ticked(0) if asked["several"] else stands
        if own is not None:
            steps += [Step(first, b"%d" % last), Step(_shows_field, own.encode()),
                      Step(lambda screen, own=own: _shows_field(screen, own), ENTER)]
        elif asked["several"]:
            steps += [Step(is_ticked(count), b"%d" % (choice + 1)) for count, choice in enumerate(answer["choices"])]
            steps.append(Step(is_ticked(len(answer["choices"])), ENTER))
        else:
            steps.append(Step(stands, b"%d" % (answer["choices"][0] + 1)))
    return Typing(name, steps, submits=True)


def for_reply(name: str, text: str, screen: Screen, signs: tuple[str, ...]) -> Typing:
    """The text first, and Enter only when the prompt holds exactly that: whether it was empty cannot be seen."""
    before = prompt_row(screen, signs)
    return Typing(name, [Step(lambda _screen: True, text.encode()),
                         Step(lambda now: prompt_row(now, signs) == text != before and not now.is_second, ENTER)],
                  waits=PROMPT_AFTER_TEXT, missing="unclear", until_over=False)
