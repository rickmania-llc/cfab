"""What comes from the user's terminal: keys, pastes, mouse, focus, and the terminal's own replies among them."""

from __future__ import annotations

import re
from typing import NamedTuple, Optional

from . import ESCAPE_WAIT, QUESTION_WAIT
from .questions import REPLIES

PASTE_START = b"\x1b[200~"
PASTE_END = b"\x1b[201~"

_SEQUENCE = re.compile(
    rb"\x1b\[M[\x20-\xff]{3}|\x1b\[(?!M)[0-?]*[ -/]*[@-~]|\x1bO[ -~]|\x1b[\]P_^X][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b\x1b"
    rb"|\x1b[^\[O\]P_^X\x1b]", re.S)
_BEGUN = re.compile(rb"\x1b(?:\[(?:M[\x20-\xff]{0,2}|[0-?]*[ -/]*)?|O|[\]P_^X][^\x07\x1b]*\x1b?)?", re.S)
_MOUSE = re.compile(rb"\x1b\[<(\d{1,9});\d+;\d+[Mm]|\x1b\[(\d{1,9});\d+;\d+M|\x1b\[M(.)..", re.S)
# Sequences only a terminal sends by itself; no key looks like them.
_ONLY_REPLY = re.compile(rb"\x1b\[[?>=][0-?]*[ -/]*[@-~]|\x1b\[[0-?]*\$y|\x1b\[[468];\d+;\d+t|\x1b[\]P_^X].*", re.S)
# Numbers are no longer than any key has, because Python refuses to read thousands of digits.
_KITTY = re.compile(rb"\x1b\[(\d{1,9})(?::(\d*))?(?::\d*)?(?:;(\d{0,9})(?::(\d))?)?(?:;[\d:]*)?u")
_FUNCTION = re.compile(rb"\x1b\[(?:1|(\d{1,9}))?(?:;(\d{1,9})(?::(\d))?)?([~PQRS])")
_OTHER_KEYS = re.compile(rb"\x1b\[27;(\d{1,9});(\d{1,9})~")

_CONTROL_KEYS = {"ctrl+\\": (0x1c, (92,)), "ctrl+]": (0x1d, (93,)), "ctrl+^": (0x1e, (94, 54))}
_FUNCTION_NUMBERS = dict(zip(("11", "12", "13", "14", "15", "17", "18", "19", "20", "21", "23", "24"), range(1, 13)))
LEAVE_KEYS = (*_CONTROL_KEYS, *(f"f{number}" for number in range(1, 13)), "none")
DEFAULT_LEAVE_KEY = "ctrl+\\"
_LOCKS = 64 | 128


class Typed(NamedTuple):
    """``key``, ``passive``, ``focus``, ``leave`` or ``reply``; a reply names what it answers."""

    kind: str
    data: bytes = b""
    answers: str = ""


class Reader:
    """Splits the terminal's input. A sequence cut in two stays whole, and a lone Escape is held for a moment."""

    def __init__(self, leave_key: str = DEFAULT_LEAVE_KEY) -> None:
        self.leave_key = leave_key
        self.expected: set[str] = set()
        self._held = b""
        self._held_until: Optional[float] = None
        self._pasting = False

    def deadline(self) -> Optional[float]:
        return self._held_until

    def feed(self, data: bytes, now: float) -> list[Typed]:
        data, self._held, self._held_until = self._held + data, b"", None
        found: list[Typed] = []
        position = 0
        while position < len(data):
            if self._pasting:
                position = self._paste(data, position, found)
                continue
            escape = data.find(b"\x1b", position)
            if escape != position:
                end = len(data) if escape < 0 else escape
                self._plain(data[position:end], found)
                position = end
                continue
            match = _SEQUENCE.match(data, position)
            if match is None:
                if _BEGUN.fullmatch(data, position):
                    self._held = data[position:]
                    self._held_until = now + (ESCAPE_WAIT if len(self._held) <= 2 else QUESTION_WAIT)
                    break
                self._add(found, Typed("key", data[position:position + 1]))
                position += 1
                continue
            # An Escape before another sequence is a key of its own.
            whole = match.group() if match.group() != b"\x1b\x1b" else b"\x1b"
            position += len(whole)
            self._sequence(whole, found)
        return found

    def tick(self, now: float) -> list[Typed]:
        """What was held back and turned out to be a key."""
        if self._held_until is None or now < self._held_until:
            return []
        held, self._held, self._held_until = self._held, b"", None
        return [] if held[1:2] in (b"]", b"P", b"_") and len(held) > 2 else [Typed("key", held)]

    @staticmethod
    def _add(found: list[Typed], typed: Typed) -> None:
        if found and typed.kind == "key" == found[-1].kind:
            found[-1] = Typed("key", found[-1].data + typed.data)
        else:
            found.append(typed)

    def _paste(self, data: bytes, position: int, found: list[Typed]) -> int:
        """Pass a paste on as it comes; only a possible beginning of its end is held."""
        end = data.find(PASTE_END, position)
        if end >= 0:
            self._pasting = False
            stop = end + len(PASTE_END)
            self._add(found, Typed("key", data[position:stop]))
            return stop
        keep = next((length for length in range(len(PASTE_END) - 1, 0, -1)
                     if data.endswith(PASTE_END[:length], position)), 0)
        self._add(found, Typed("key", data[position:len(data) - keep]))
        self._held = data[len(data) - keep:] if keep else b""
        return len(data)

    def _plain(self, data: bytes, found: list[Typed]) -> None:
        byte = _CONTROL_KEYS.get(self.leave_key, (None,))[0]
        if byte is None:
            self._add(found, Typed("key", data))
            return
        first = True
        for part in data.split(bytes([byte])):
            if not first:
                found.append(Typed("leave"))
            first = False
            if part:
                self._add(found, Typed("key", part))

    def _sequence(self, whole: bytes, found: list[Typed]) -> None:
        if whole == PASTE_START:
            self._pasting = True
            self._add(found, Typed("key", whole))
            return
        if whole in (b"\x1b[I", b"\x1b[O"):
            found.append(Typed("focus", whole))
            return
        pressed = self._leaves(whole)
        if pressed is not None:
            if pressed:
                found.append(Typed("leave"))
            return
        answered = next((kind for kind in self.expected if REPLIES[kind].fullmatch(whole)), None)
        if answered:
            found.append(Typed("reply", whole, answered))
        elif REPLIES["scheme"].fullmatch(whole):
            found.append(Typed("passive", whole))
        elif _ONLY_REPLY.fullmatch(whole):
            return
        elif _is_movement(whole):
            found.append(Typed("passive", whole))
        else:
            self._add(found, Typed("key", whole))

    def _leaves(self, whole: bytes) -> Optional[bool]:
        """Whether this is the shortcut: True when pressed, False for its release, None for another key."""
        if self.leave_key in _CONTROL_KEYS:
            codes = _CONTROL_KEYS[self.leave_key][1]
            other = _OTHER_KEYS.fullmatch(whole)
            if other:
                return True if int(other[2]) in codes and _only_control(int(other[1]), codes) else None
            kitty = _KITTY.fullmatch(whole)
            if kitty and int(kitty[1]) in codes and _only_control(int(kitty[3] or 1), codes):
                return kitty[4] != b"3"
            return None
        if self.leave_key == "none":
            return None
        number = int(self.leave_key[1:])
        if number <= 4 and whole == b"\x1bO" + b"PQRS"[number - 1:number]:
            return True
        match = _FUNCTION.fullmatch(whole)
        if not match or (int(match[2] or 1) - 1) & ~_LOCKS:
            return None
        named = b"PQRS".find(match[4]) + 1 or _FUNCTION_NUMBERS.get((match[1] or b"").decode())
        return match[3] != b"3" if named == number else None


def _only_control(modifiers: int, codes: tuple[int, ...]) -> bool:
    # The caret needs Shift on most keyboards, so there Shift does not make it another key.
    ignored = _LOCKS | (1 if 94 in codes else 0)
    return (modifiers - 1) & ~ignored == 4


def is_only_mouse(data: bytes) -> bool:
    """Whether a window's keys are clicks and nothing else, which leave no text in a prompt."""
    return bool(data) and not _MOUSE.sub(b"", data)


def is_escape(data: bytes) -> bool:
    kitty = _KITTY.fullmatch(data)
    return data == b"\x1b" or (kitty is not None and kitty[1] == b"27")


def _is_movement(whole: bytes) -> bool:
    """Mouse movement and the wheel, which are not an act on the session."""
    match = _MOUSE.fullmatch(whole)
    if not match:
        return False
    button = match[3][0] - 32 if match[3] else int(match[1] or match[2]) - (0 if match[1] else 32)
    return bool(button & (32 | 64))
