"""One pass over the agent's output: it takes the questions out, follows the modes and keeps the latest output."""

from __future__ import annotations

import re
from collections import deque
from typing import NamedTuple, Optional

from . import KEPT_OUTPUT
from .questions import Question

ESC = b"\x1b"
# A sequence that is longer is passed on as it comes, so an endless one cannot stop the output.
HELD = 4096
BLOCK = 4096
LONGEST_NUMBER = 9

_CSI = re.compile(rb"\x1b\[([<=>?]?)([0-?]*)([ -/]*)([@-~])")
_CSI_START = re.compile(rb"\x1b\[[0-?]*[ -/]*")
_SHORT = re.compile(rb"\x1b[ -/]+[0-~]|\x1b[0-OQ-WYZ\\`-~]")
_SHORT_START = re.compile(rb"\x1b[ -/]*")
_STRING_END = re.compile(rb"\x07|\x1b|[\x18\x1a]")
_TEXT_OR_SEQUENCE = re.compile(
    rb"[^\x1b]+|\x1b\[[0-?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)?|\x1b[PX^_][^\x1b]*(?:\x1b\\)?"
    rb"|\x1b[ -/]*[0-~]|\x1b", re.S)

ON_BY_DEFAULT = {7: True, 25: True}
SECOND_SCREEN = (47, 1047, 1049)
# Settings of the terminal beside the text. The restore sequence sets them, so the history leaves them out.
APART = frozenset({1, 9, 12, 25, 1000, 1001, 1002, 1003, 1004, 1005, 1006, 1015, 1016, 2004, 2026, 2031, 2048,
                   *SECOND_SCREEN})
_ONCE_OSC = frozenset({b"0", b"1", b"2", b"9", b"52", b"99", b"777", b"7501", b"10", b"11", b"12", b"110", b"111",
                       b"112"})


# Puts back everything a program may have left switched on, but neither the screen it is on nor its text.
RESET = (b"\x1b[?2026l\x1b[?1000l\x1b[?1002l\x1b[?1003l\x1b[?1004l\x1b[?1005l\x1b[?1006l\x1b[?1015l\x1b[?1016l"
         b"\x1b[?2004l\x1b[?2031l\x1b[?2048l\x1b[?1l\x1b>\x1b[?7h\x1b[?25h\x1b[0 q\x1b(B\x0f\x1b[m")
RESET_COLOURS = b"\x1b]104\x1b\\\x1b]110\x1b\\\x1b]111\x1b\\\x1b]112\x1b\\"


# What of a terminal must be undone step by step: the second screen, two depths of keyboard flags, and colours.
CLEAN = (False, 0, 0, False)


def _number(part: bytes) -> Optional[int]:
    """A parameter's value. Python refuses to read thousands of digits, so one no terminal knows counts as none."""
    return int(part) if len(part) <= LONGEST_NUMBER and part.isdigit() else None


def undo_shape(shape: tuple) -> bytes:
    """Take a terminal back to the first screen, with the keyboard flags and colours it had before."""
    second, depth, second_depth, coloured = shape
    parts = [b"\x1b[<%du" % second_depth if second and second_depth else b"", b"\x1b[?1049l" if second else b"",
             b"\x1b[<%du" % depth if depth else b"", RESET_COLOURS if coloured else b""]
    return b"".join(parts)


class Event(NamedTuple):
    """``out`` goes to every window, ``control`` to the one in control, ``report`` to those that know reports."""

    kind: str
    data: bytes
    question: Optional[Question] = None
    shape: tuple = CLEAN


class Modes:
    """What the agent has switched on, and the sequence that switches it on in another terminal."""

    def __init__(self) -> None:
        self.private: dict[int, bool] = {}
        self.keypad = False
        self.region: Optional[bytes] = None
        self.cursor_shape: Optional[bytes] = None
        self.keyboard: dict[bool, list[int]] = {False: [], True: []}
        self.colours: dict[bytes, bytes] = {}
        self.palette: dict[bytes, bytes] = {}
        self.title: Optional[bytes] = None
        self.charset: Optional[bytes] = None

    @property
    def second(self) -> bool:
        return any(self.private.get(number) for number in SECOND_SCREEN)

    def is_on(self, number: int) -> bool:
        return self.private.get(number, ON_BY_DEFAULT.get(number, False))

    def flags(self) -> int:
        stack = self.keyboard[self.second]
        return stack[-1] if stack else 0

    def undo(self) -> bytes:
        """Take a terminal that followed this output back to where it was before, but for its title."""
        # Setting the region moves the cursor home, so its place is kept across it.
        return RESET + (b"\x1b7\x1b[r\x1b8" if self.region else b"") + undo_shape(self.shape())

    def shape(self) -> tuple:
        return self.second, len(self.keyboard[False]), len(self.keyboard[True]), bool(self.colours or self.palette)

    def restore(self) -> bytes:
        """Everything that differs from a terminal that was just reset."""
        parts = [self.title or b"", *self.colours.values(), *self.palette.values()]
        parts += [b"\x1b[>%du" % flags for flags in self.keyboard[False]]
        if self.second:
            parts.append(next(b"\x1b[?%dh" % number for number in SECOND_SCREEN if self.private.get(number)))
            parts += [b"\x1b[>%du" % flags for flags in self.keyboard[True]]
        parts.append(self.region or b"")
        for number, on in sorted(self.private.items()):
            if number not in SECOND_SCREEN and on != ON_BY_DEFAULT.get(number, False):
                parts.append(b"\x1b[?%d%c" % (number, b"h" if on else b"l"))
        parts += [b"\x1b=" if self.keypad else b"", self.cursor_shape or b"", self.charset or b""]
        return b"".join(parts)

    def csi(self, private: bytes, params: bytes, between: bytes, final: bytes) -> None:
        if private == b"?" and final in b"hl" and not between:
            for part in params.split(b";"):
                number = _number(part)
                if number is not None and number != 1048:
                    self.private[number] = final == b"h"
        elif final == b"u" and private in (b">", b"<", b"="):
            self._keyboard(private, [_number(part) or 0 for part in params.split(b";")])
        elif private:
            return
        elif final == b"r" and not between:
            self.region = b"\x1b[" + params + b"r" if params.strip(b";0") else None
        elif final == b"q" and between == b" ":
            self.cursor_shape = b"\x1b[" + params + b" q" if params.strip(b"0") else None
        elif final == b"p" and between == b"!":
            self.keypad, self.region, self.charset = False, None, None
            for number in (1, 7, 25):
                self.private.pop(number, None)

    def _keyboard(self, private: bytes, numbers: list[int]) -> None:
        stack = self.keyboard[self.second]
        if private == b">":
            stack.append(numbers[0])
            del stack[:-16]
        elif private == b"<":
            del stack[max(0, len(stack) - max(1, numbers[0])):]
        else:
            how = numbers[1] if len(numbers) > 1 else 1
            now = self.flags()
            flags = {1: numbers[0], 2: now | numbers[0], 3: now & ~numbers[0]}.get(how, now)
            stack[-1:] = [flags]

    def osc(self, number: bytes, rest: bytes, whole: bytes) -> None:
        if number in (b"0", b"2"):
            self.title = whole
        elif number in (b"10", b"11", b"12"):
            self.colours[number] = whole
        elif number in (b"110", b"111", b"112"):
            self.colours.pop(number[1:], None)
        elif number == b"4":
            self.palette[rest.split(b";", 1)[0]] = whole
        elif number == b"104":
            if rest:
                self.palette.pop(rest, None)
            else:
                self.palette.clear()


class Kept:
    """The latest output of the normal screen, in blocks that begin and end between sequences."""

    def __init__(self, limit: int = KEPT_OUTPUT) -> None:
        self.limit = limit
        self.size = 0
        self._blocks: deque[tuple[int, bytearray]] = deque()

    def add(self, cols: int, data: bytes) -> None:
        if not data or not self.limit:
            return
        if self._blocks and self._blocks[-1][0] == cols and len(self._blocks[-1][1]) < BLOCK:
            self._blocks[-1][1].extend(data)
        else:
            self._blocks.append((cols, bytearray(data)))
        self.size += len(data)
        while self.size - self.limit >= len(self._blocks[0][1]):
            self.size -= len(self._blocks.popleft()[1])
        if self.size > self.limit:
            block = self._blocks[0][1]
            cut = _next_start(block, self.size - self.limit)
            del block[:cut]
            self.size -= cut

    def history(self, cols: int) -> bytes:
        """What a window of this width can show: nothing from before the session was last wider than it."""
        found: list[bytes] = []
        for width, block in reversed(self._blocks):
            if width > cols:
                break
            found.append(bytes(block))
        return b"".join(reversed(found))


def _next_start(block: bytearray, at_least: int) -> int:
    """The first place from *at_least* on that begins a character or a sequence."""
    for match in _TEXT_OR_SEQUENCE.finditer(block):
        if match.end() < at_least:
            continue
        if match.group()[:1] == ESC:
            if match.start() >= at_least:
                return match.start()
            return match.end()
        position = max(at_least, match.start())
        while position < match.end() and block[position] & 0xC0 == 0x80:
            position += 1
        return position
    return len(block)


class Scanner:
    """Follows the output however it was cut. Between two events there is never half a sequence."""

    def __init__(self, cols: int, rows: int, pixels: tuple[int, int] = (0, 0), limit: int = KEPT_OUTPUT) -> None:
        self.modes = Modes()
        self.kept = Kept(limit)
        self.cols, self.rows, self.pixels = cols, rows, pixels
        self._rest = b""
        self._stream: Optional[str] = None
        self._events: list[Event] = []

    def resize(self, cols: int, rows: int, pixels: tuple[int, int] = (0, 0)) -> None:
        if (cols, rows) != (self.cols, self.rows):
            self.modes.region = None
        self.cols, self.rows, self.pixels = cols, rows, pixels

    @property
    def cut(self) -> bool:
        """Whether what was fed so far ends inside a sequence."""
        return self._stream is not None or bool(self._rest)

    def history(self, cols: int) -> bytes:
        return b"" if self.modes.second else self.kept.history(cols)

    def feed(self, data: bytes) -> list[Event]:
        data, self._rest = self._rest + data, b""
        position = 0
        while position < len(data):
            if self._stream is not None:
                position = self._continue(data, position)
                continue
            escape = data.find(ESC, position)
            if escape != position:
                end = len(data) if escape < 0 else escape
                self._text(data[position:end])
                position = end
                continue
            end = self._sequence(data, position)
            if end is None:
                self._rest = data[position:]
                break
            position = end
        return self._take()

    def finish(self) -> list[Event]:
        """What was held back for its end, when no end will come."""
        rest, self._rest = self._rest, b""
        self._emit("out", rest)
        return self._take()

    def _take(self) -> list[Event]:
        events, self._events = self._events, []
        return events

    def _emit(self, kind: str, data: bytes, question: Optional[Question] = None) -> None:
        if question is None:
            if not data:
                return
            if self._events and self._events[-1].kind == kind == "out":
                self._events[-1] = Event(kind, self._events[-1].data + data, None, self.modes.shape())
                return
        self._events.append(Event(kind, data, question, self.modes.shape()))

    def _keep(self, data: bytes) -> None:
        if not self.modes.second:
            self.kept.add(self.cols, data)

    def _text(self, data: bytes) -> None:
        self._emit("out", data)
        self._keep(data.replace(b"\x07", b"") if b"\x07" in data else data)

    def _sequence(self, data: bytes, start: int) -> Optional[int]:
        """Handle the sequence at *start*; where it ends, or None while more of it must come."""
        introducer = data[start + 1:start + 2]
        if not introducer:
            return None
        if introducer == b"[":
            match = _CSI.match(data, start)
            if match:
                self._csi(match)
                return match.end()
            begun = _CSI_START.match(data, start).end()  # type: ignore[union-attr]
            if begun == len(data) and begun - start <= HELD:
                return None
            self._text(data[start:begun])
            return begun
        if introducer in b"]PX^_":
            return self._string(data, start, introducer)
        match = _SHORT.match(data, start)
        if match:
            self._short(match.group())
            return match.end()
        begun = _SHORT_START.match(data, start).end()  # type: ignore[union-attr]
        if begun == len(data) and begun - start <= HELD:
            return None
        self._text(data[start:begun])
        return begun

    def _string(self, data: bytes, start: int, introducer: bytes) -> Optional[int]:
        end = _end_of_string(data, start + 2, introducer)
        length = (end or len(data)) - start
        if length > HELD:
            self._stream = ("control " if data.startswith(b"\x1b]52;", start) else "out ") + introducer.decode()
            return self._continue(data, start, start + 2)
        if end is None:
            return None
        whole = data[start:end]
        if whole.endswith((b"\x07", b"\x1b\\")):
            self._whole_string(whole, introducer)
        else:
            self._emit("out", whole)
        return end

    def _continue(self, data: bytes, start: int, search: Optional[int] = None) -> int:
        """Pass on more of a sequence too long to hold, until it ends."""
        kind, introducer = self._stream.split(" ")  # type: ignore[union-attr]
        end = _end_of_string(data, start if search is None else search, introducer.encode())
        stop = len(data) if end is None else end
        if end is None and data.endswith(ESC):
            stop -= 1
            self._rest = ESC
        self._emit(kind, data[start:stop])
        if end is not None:
            self._stream = None
            return end
        return len(data)

    def _csi(self, match: re.Match) -> None:
        private, params, between, final = match.groups()
        whole = match.group()
        question = self._csi_question(private, params, between, final, whole)
        if question is not None:
            self._emit("ask", whole, question)
            return
        was_second = self.modes.second
        self.modes.csi(private, params, between, final)
        self._emit("out", whole)
        apart = private == b"?" and final in b"hl" and all(
            _number(part) in APART for part in params.split(b";"))
        once = (final == b"J" and not private and params == b"3") or (final == b"t" and not between)
        if not (apart or once or was_second or final == b"u" or (final == b"q" and between == b" ")):
            self._keep(whole)

    def _csi_question(self, private: bytes, params: bytes, between: bytes, final: bytes,
                      whole: bytes) -> Optional[Question]:
        if final == b"c" and not between:
            kind = {b"": "attributes", b">": "secondary", b"=": "tertiary"}.get(private)
            return Question(kind, whole) if kind and params in (b"", b"0") else None
        if final == b"q" and private == b">":
            return Question("version", whole)
        if final == b"u" and private == b"?":
            return Question("keyboard", whole, self.modes.flags())
        if final == b"p" and between == b"$":
            number = _number(params) or 0
            if private == b"?":
                return Question("mode", whole, (number, self.modes.is_on(number)))
            return Question("unanswered", whole, b"\x1b[%d;0$y" % number)
        if final == b"n" and not between:
            kind = {(b"", b"5"): "ready", (b"", b"6"): "cursor", (b"?", b"6"): "cursor_page",
                    (b"?", b"996"): "scheme"}.get((private, params))
            return Question(kind, whole) if kind else None
        if final == b"S" and private == b"?":
            return Question("graphics", whole)
        if final == b"t" and not private and not between:
            return self._size_question(params, whole)
        return None

    def _size_question(self, params: bytes, whole: bytes) -> Optional[Question]:
        across, down = self.pixels
        if params == b"18":
            return Question("size", whole, b"\x1b[8;%d;%dt" % (self.rows, self.cols))
        if params == b"14":
            return Question("size", whole, b"\x1b[4;%d;%dt" % (down, across) if across and down else b"")
        if params == b"16":
            answer = b"\x1b[6;%d;%dt" % (down // self.rows, across // self.cols) if across and down else b""
            return Question("size", whole, answer)
        return Question("unanswered", whole) if params in (b"11", b"13", b"15", b"19", b"20", b"21") else None

    def _short(self, whole: bytes) -> None:
        if whole == b"\x1bc":
            self.modes = Modes()
        elif whole in (b"\x1b=", b"\x1b>"):
            self.modes.keypad = whole == b"\x1b="
        elif whole[1:2] == b"(":
            self.modes.charset = None if whole == b"\x1b(B" else whole
        self._emit("out", whole)
        if whole not in (b"\x1b=", b"\x1b>"):
            self._keep(whole)

    def _whole_string(self, whole: bytes, introducer: bytes) -> None:
        body = whole[2:-2] if whole.endswith(b"\x1b\\") else whole[2:-1]
        kind = _string_question(introducer, body)
        if kind is not None:
            self._emit("ask", whole, Question(kind, whole))
            return
        if introducer != b"]":
            self._emit("out", whole)
            self._keep(whole)
            return
        number, _, rest = body.partition(b";")
        self.modes.osc(number, rest, whole)
        self._emit({b"52": "control", b"7501": "report"}.get(number, "out"), whole)
        if number not in _ONCE_OSC:
            self._keep(whole)


def _end_of_string(data: bytes, position: int, introducer: bytes) -> Optional[int]:
    """Where a string ends: at its terminator, or before another escape that breaks it off."""
    while True:
        match = _STRING_END.search(data, position)
        if match is None:
            return None
        found = match.group()
        if found == ESC:
            following = data[match.end():match.end() + 1]
            if not following:
                return None
            return match.end() + 1 if following == b"\\" else match.start()
        if found == b"\x07" and introducer != b"]":
            position = match.end()
            continue
        return match.end()


def _string_question(introducer: bytes, body: bytes) -> Optional[str]:
    if introducer == b"P":
        return "capability" if body[:2] in (b"+q", b"$q") else None
    if introducer == b"_":
        asks = body[:1] == b"G" and b"a=q" in body[1:].split(b";", 1)[0].split(b",")
        return "graphics" if asks else None
    if introducer != b"]":
        return None
    number, _, rest = body.partition(b";")
    if rest == b"?":
        fixed = {b"10": "foreground", b"11": "background", b"12": "cursor_colour", b"7501": "status"}
        return fixed.get(number) or ("colour" if number in (b"13", b"14", b"15", b"16", b"17", b"18", b"19") else None)
    if rest.endswith(b";?"):
        return {b"4": "palette", b"52": "clipboard"}.get(number)
    return None


def report_body(whole: bytes) -> bytes:
    """The text of a status report between its number and its end."""
    body = whole[2:-2] if whole.endswith(b"\x1b\\") else whole[2:-1]
    return body.partition(b";")[2]


