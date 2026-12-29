"""The agent's normal screen, followed so that every line that leaves it at the top is kept for later windows."""

from __future__ import annotations

import codecs
import re
import unicodedata
from collections import deque
from functools import lru_cache
from itertools import groupby
from typing import NamedTuple, Optional

BLANK = " "
# Stands in the last column when a wide character did not fit there; it is no part of the text.
FILLER = "\0"
TAB = 8
# So many plain lines in one piece go to the finished lines without being drawn.
PLAIN_FROM = 64
MARKS_PER_CELL = 16
LONGEST_NUMBER = 9

_PIECE = re.compile(r"[^\x00-\x1f\x7f-\x9f]+|[\x00-\x1f\x7f-\x9f]")
_PLAIN = re.compile(r"(?:[ -~]*\r\n){%d,}" % PLAIN_FROM)
_SETTING_OR_TEXT = re.compile(r"\x1b\[([0-9;:]*)m|(\x1b\]8;[^\x07\x1b]*(?:\x07|\x1b\\))|([^\x1b]+)")
_LINK = re.compile(r"\x1b\]8;[^;\x00-\x1f\x7f-\x9f]*;([^\x00-\x1f\x7f-\x9f]*)(?:\x07|\x1b\\)")
_SECOND = {b"47", b"1047", b"1049"}
# What ESC ( 0 makes of the characters from "_" to "~".
_LINE_DRAWING = dict(zip(range(0x5F, 0x7F), " ◆▒␉␌␍␊°±␤␋┘┐┌└┼⎺⎻─⎼⎽├┤┴┬│≤≥π≠£·"))

# Which setting each number belongs to; a number that switches off names what it ends.
_ON = {1: "bold", 2: "dim", 3: "italic", 4: "underline", 5: "blink", 6: "blink", 7: "inverse", 8: "hidden",
       9: "strike", 21: "underline", 51: "frame", 52: "frame", 53: "overline",
       **{number: "text" for number in (*range(30, 38), *range(90, 98))},
       **{number: "ground" for number in (*range(40, 48), *range(100, 108))}}
_OFF = {22: ("bold", "dim"), 23: ("italic",), 24: ("underline",), 25: ("blink",), 27: ("inverse",), 28: ("hidden",),
        29: ("strike",), 39: ("text",), 49: ("ground",), 54: ("frame",), 55: ("overline",), 59: ("line colour",)}
_SEEN_ON_BLANKS = {"ground", "inverse", "underline", "strike", "overline", "frame"}
_COLOUR = {38: "text", 48: "ground", 58: "line colour"}


class Style(NamedTuple):
    """How a cell is drawn: the parameters of CSI m, the sequence that opens its link, and if a blank shows it."""

    setting: str = ""
    link: str = ""
    seen: bool = False


PLAIN = Style()


@lru_cache(maxsize=4096)
def _width(char: str) -> int:
    if unicodedata.combining(char) or unicodedata.category(char) in ("Mn", "Me", "Cf"):
        return 0
    return 2 if unicodedata.east_asian_width(char) in "WF" else 1


@lru_cache(maxsize=1024)
def _settings(now: tuple[tuple[str, str], ...], params: str) -> tuple[tuple[str, str], ...]:
    """The settings after ``CSI params m``, each with the parameters that switch it on."""
    found = dict(now)
    parts = params.split(";")
    index = 0
    while index < len(parts):
        part = parts[index]
        index += 1
        head = part.partition(":")[0]
        if len(head) > LONGEST_NUMBER:
            continue
        number = int(head or 0)
        if number == 0:
            found.clear()
        elif number in _COLOUR:
            if ":" not in part:
                more = {"5": 2, "2": 4}.get(parts[index] if index < len(parts) else "", 1)
                part = ";".join([part, *parts[index:index + more]])
                index += more
            found[_COLOUR[number]] = part
        elif number in _OFF or part == "4:0":
            for name in _OFF.get(number, ("underline",)):
                found.pop(name, None)
        elif number in _ON:
            found[_ON[number]] = part
    return tuple(found.items())


class Row:
    """One row of cells. ``runs_on``: its text goes on in the next row, because it reached the edge."""

    __slots__ = ("chars", "styles", "styled", "runs_on")

    def __init__(self, chars: list[str], styles: list[Style], styled: bool = False, runs_on: bool = False) -> None:
        self.chars, self.styles, self.styled, self.runs_on = chars, styles, styled, runs_on

    def used(self) -> int:
        if not self.styled:
            return len("".join([char or BLANK for char in self.chars]).rstrip(" \0"))
        end = len(self.chars)
        while end and self.chars[end - 1] in (BLANK, FILLER) and not self.styles[end - 1].seen:
            end -= 1
        return end

    def text(self) -> str:
        return "".join(self.chars).replace(FILLER, BLANK).rstrip()

    def drawn(self) -> bytes:
        """The row as text that begins and ends without any setting, so that each line can stand alone."""
        if not self.styled:
            text = "".join(self.chars)
            text = text.replace(FILLER, "") if self.runs_on else text.replace(FILLER, BLANK).rstrip(BLANK)
            return text.encode("utf-8", "replace")
        end = len(self.chars) if self.runs_on else self.used()
        parts, start = [], 0
        for style, cells in groupby(self.styles[:end]):
            stop = start + len(list(cells))
            text = "".join(self.chars[start:stop]).replace(FILLER, "")
            start = stop
            if style.setting:
                text = f"\x1b[{style.setting}m{text}\x1b[m"
            if style.link:
                text = style.link + text + "\x1b]8;;" + ("\x07" if style.link.endswith("\x07") else "\x1b\\")
            parts.append(text)
        return "".join(parts).encode("utf-8", "replace")


class Finished(NamedTuple):
    """A row that left the screen, with the number it got when it did."""

    number: int
    data: bytes
    runs_on: bool

    @property
    def size(self) -> int:
        return len(self.data) + (0 if self.runs_on else 2)


class Screen(NamedTuple):
    """The rows a person sees now, as text, and where the cursor stands."""

    rows: list[str]
    x: int
    y: int
    is_second: bool


class Page:
    """The normal screen of a session and the lines that have left it. No input or output, and no clock."""

    def __init__(self, cols: int, rows: int, limit: int) -> None:
        self.cols, self.rows, self.limit = cols, rows, limit
        # Only grows: rows that come back to the screen get a new number when they leave it again.
        self.finished = 0
        self.size = 0
        self.second = False
        self._done: deque[Finished] = deque()
        self._cutting = False
        self._begin()

    def _begin(self) -> None:
        self._decoder = codecs.getincrementaldecoder("utf-8")("replace")
        # Whether the last text ended inside a character.
        self._broken = False
        self._now: tuple[tuple[str, str], ...] = ()
        self._link = ""
        self._style = self._ground = PLAIN
        self._wraps = True
        self._draws_lines = False
        # The last character that was written, for CSI b.
        self._last = ""
        self.region = (0, self.rows - 1)
        self.grid = [self._blank() for _ in range(self.rows)]
        self.x = self.y = 0
        self._at_edge = False
        # The lowest row the cursor reached by itself since CSI H placed it, or -1.
        self._low = -1
        self._saved: tuple = (0, 0, (), "", False)

    def _blank(self) -> Row:
        return Row([BLANK] * self.cols, [self._ground] * self.cols, self._ground is not PLAIN)

    def screen(self) -> Screen:
        """What stands on the normal screen, also while the agent shows the second one, which is not followed."""
        return Screen([row.text() for row in self.grid], self.x, self.y, self.second)

    def lines(self, since: int = 0) -> list[bytes]:
        """The finished lines from that number on, each whole: a text that ran over the edge has no break in it."""
        found: list[bytes] = []
        joined: list[bytes] = []
        for row in self._done:
            if row.number < since:
                continue
            joined.append(row.data)
            if not row.runs_on:
                found.append(b"".join(joined))
                joined = []
        return found + [b"".join(joined)] * bool(joined)

    def _finish(self, row: Row) -> None:
        self._add(row.drawn(), row.runs_on)

    def _add(self, data: bytes, runs_on: bool) -> None:
        done = Finished(self.finished, data, runs_on)
        self.finished += 1
        if self._cutting:
            # The begin of this line is gone already, and a line is only kept whole.
            self._cutting = runs_on
            return
        self._done.append(done)
        self.size += done.size
        while self.size > self.limit:
            self._drop_oldest()

    def _drop_oldest(self) -> None:
        while self._done:
            row = self._done.popleft()
            self.size -= row.size
            if not row.runs_on:
                return
        self._cutting = True

    def _forget(self) -> None:
        self._done.clear()
        self.size, self._cutting = 0, False

    def text(self, data: bytes) -> None:
        if self.second:
            return
        if data.isascii() and not self._broken:
            self._write(data.decode("ascii"))
            return
        text = self._decoder.decode(data)
        self._broken = bool(self._decoder.getstate()[0])
        self._write(text)

    def _write(self, text: str) -> None:
        position = 0
        if len(text) >= 2 * PLAIN_FROM and text.count("\n") >= PLAIN_FROM:
            for match in _PLAIN.finditer(text):
                self._pieces(text[position:match.start()])
                self._plain_lines(match.group())
                position = match.end()
        self._pieces(text[position:] if position else text)

    def _pieces(self, text: str) -> None:
        for piece in _PIECE.findall(text):
            if piece >= " " and not "\x7f" <= piece < "\xa0":
                self._put(piece.translate(_LINE_DRAWING) if self._draws_lines else piece)
            else:
                self._control(piece)

    def _plain_lines(self, text: str) -> None:
        """Many plain lines at once: what would only pass over the screen goes straight to the finished lines."""
        lines = text[:-2].split("\r\n")
        first = min(self.rows, len(lines))
        self._pieces("\r\n".join(lines[:first]) + "\r\n")
        lines = lines[first:]
        if (self.region != (0, self.rows - 1) or self._style is not PLAIN or not self._wraps
                or self._draws_lines or self.y != self.rows - 1 or self.grid[-1].used()):
            self._pieces("\r\n".join(lines) + "\r\n" if lines else "")
            return
        rows: list[tuple[str, bool]] = []
        for line in lines:
            while len(line) > self.cols:
                rows.append((line[:self.cols], True))
                line = line[self.cols:]
            rows.append((line, False))
        stay = self.rows - 1
        bottom = self.grid.pop()
        for row in self.grid[:len(rows)]:
            self._finish(row)
        del self.grid[:len(rows)]
        for line, runs_on in rows[:max(0, len(rows) - stay)]:
            self._add((line if runs_on else line.rstrip(BLANK)).encode("ascii"), runs_on)
        for line, runs_on in rows[max(0, len(rows) - stay):]:
            self.grid.append(Row([*line, *[BLANK] * (self.cols - len(line))], [PLAIN] * self.cols, False, runs_on))
        self.grid.append(bottom)
        self._last = text.rstrip("\r\n")[-1:] or self._last

    def _put(self, text: str) -> None:
        if not text.isascii() and any(_width(char) != 1 for char in text):
            for char in text:
                self._put_one(char)
            return
        self._last = text[-1]
        position = 0
        while position < len(text):
            if self._at_edge:
                if not self._wraps:
                    # Everything that is too much is written over the last cell.
                    position = len(text) - 1
                    self._at_edge = False
                else:
                    self._run_on()
            part = text[position:position + self.cols - self.x]
            self._set(self.x, part, self._style)
            position += len(part)
            self._move_on(len(part))

    def _put_one(self, char: str) -> None:
        size = _width(char)
        if size == 0:
            self._mark(char)
            return
        self._last = char
        if self._at_edge and self._wraps:
            self._run_on()
        if size == 2 and self.x == self.cols - 1:
            if not self._wraps or self.cols < 2:
                return
            self._set(self.x, FILLER, self._ground)
            self._run_on()
        self._set(self.x, [char, ""] if size == 2 else char, self._style)
        self._move_on(size)

    def _mark(self, mark: str) -> None:
        at = self.x if self._at_edge else self.x - 1
        chars = self.grid[self.y].chars
        if at > 0 and chars[at] == "":
            at -= 1
        if at >= 0 and chars[at] != FILLER and len(chars[at]) < MARKS_PER_CELL:
            chars[at] += mark

    def _move_on(self, size: int) -> None:
        self.x += size
        self._at_edge = self.x >= self.cols
        if self._at_edge:
            self.x = self.cols - 1

    def _run_on(self) -> None:
        row = self.grid[self.y]
        moves = self.y == self.region[1] or self.y < self.rows - 1
        row.runs_on = moves
        self.x, self._at_edge = 0, False
        self._down()

    def _set(self, start: int, cells: "str | list[str]", style: Style) -> None:
        """Write cells into the cursor's row; a wide character that loses one half loses the other too."""
        row = self.grid[self.y]
        self._part(row, start)
        self._part(row, start + len(cells))
        row.chars[start:start + len(cells)] = cells
        row.styles[start:start + len(cells)] = [style] * len(cells)
        if style is not PLAIN:
            row.styled = True

    @staticmethod
    def _part(row: Row, at: int) -> None:
        """Make sure no wide character stands across this place."""
        if 0 < at < len(row.chars) and row.chars[at] == "":
            row.chars[at - 1] = row.chars[at] = BLANK

    def _down(self) -> None:
        if self.y == self.region[1]:
            self._up_by(1)
        elif self.y < self.rows - 1:
            self.y += 1
        self._low = max(self._low, self.y)

    def _up_by(self, count: int) -> None:
        """Move the rows of the region up. What leaves at the first row of the screen is finished."""
        top, bottom = self.region
        for _ in range(min(count, bottom - top + 1)):
            row = self.grid.pop(top)
            if top == 0:
                self._finish(row)
            else:
                self.grid[top - 1].runs_on = False
            self.grid.insert(bottom, self._blank())

    def _down_by(self, count: int, top: int) -> None:
        bottom = self.region[1]
        self._part_rows(top)
        for _ in range(min(count, bottom - top + 1)):
            del self.grid[bottom]
            self.grid.insert(top, self._blank())
        self.grid[bottom].runs_on = False

    def _part_rows(self, y: int) -> None:
        """The row above this one no longer runs on into it."""
        if y > 0:
            self.grid[y - 1].runs_on = False
        elif self._done and self._done[-1].runs_on:
            self._done[-1] = self._done[-1]._replace(runs_on=False)
            self.size += 2
        self._cutting = self._cutting and y > 0

    def _control(self, char: str) -> None:
        if char in "\n\x0b\x0c":
            self._down()
        elif char == "\r":
            self.x = 0
        elif char == "\b":
            self.x = max(0, self.x - 1)
        elif char == "\t":
            if self._at_edge:
                return
            self.x = min(self.cols - 1, self.x // TAB * TAB + TAB)
        else:
            return
        self._at_edge = False

    def _end_text(self) -> None:
        """A character that a sequence cuts off will not be finished."""
        if self._broken:
            self._broken = False
            self._pieces(self._decoder.decode(b"", True))

    def control(self, whole: bytes) -> None:
        self._end_text()
        if whole == b"\x1bc":
            self.second = False
            self._begin()
        elif whole[1:2] == b"(":
            # Both screens share it.
            self._draws_lines = whole == b"\x1b(0"
        elif self.second:
            return
        elif whole == b"\x1b7":
            self._save()
        elif whole == b"\x1b8":
            self._restore()
        elif whole in (b"\x1bD", b"\x1bE"):
            self.x = 0 if whole == b"\x1bE" else self.x
            self._at_edge = False
            self._down()
        elif whole == b"\x1bM":
            self._at_edge = False
            if self.y == self.region[0]:
                self._down_by(1, self.y)
            else:
                self.y = max(0, self.y - 1)

    def _save(self) -> None:
        self._saved = (self.x + self._at_edge, self.y, self._now, self._link, self._draws_lines)

    def _restore(self) -> None:
        x, y, self._now, self._link, self._draws_lines = self._saved
        self.x, self.y, self._at_edge = min(x, self.cols - 1), min(y, self.rows - 1), x >= self.cols
        self._restyle()

    def link(self, whole: bytes) -> None:
        """OSC 8: the sequence that opens a link, or the one without an address that ends it."""
        self._end_text()
        if self.second:
            return
        text = whole.decode("utf-8", "replace")
        match = _LINK.fullmatch(text)
        self._link = text if match and match[1] else ""
        self._restyle()

    def _restyle(self) -> None:
        self._style = _style(self._now, self._link)
        self._ground = _style(tuple(each for each in self._now if each[0] == "ground"), "")

    def sequence(self, private: bytes, params: bytes, between: bytes, final: bytes) -> None:
        """A CSI sequence. Passed over: what changes no text or place, and insert mode, which no known agent uses."""
        self._end_text()
        if private == b"?" and final in b"hl" and not between:
            self._modes(params.split(b";"), final == b"h")
        if private or between or self.second:
            return
        if final == b"m":
            # Any other byte would end the helper, or stand in a finished line as text.
            if not params.strip(b"0123456789;:"):
                self._now = _settings(self._now, params.decode("ascii"))
                self._restyle()
            return
        numbers = [0 if not part else int(part) if part.isdigit() and len(part) <= LONGEST_NUMBER else None
                   for part in params.split(b";")]
        if None in numbers:
            return
        first = numbers[0] or 0
        moved = self._moves(final, max(1, first), [each or 0 for each in numbers])
        if moved:
            self.x, self.y = max(0, min(self.cols - 1, moved[0])), max(0, min(self.rows - 1, moved[1]))
            self._at_edge = False
        elif final == b"J":
            self._erase_display(first)
        elif final == b"K":
            self._erase_row(self.y, first)
        elif final in b"PX@":
            self._shift(final, max(1, first))
        elif final == b"b" and self._last:
            # One row at most: a few bytes must not keep the helper busy for long.
            self._put(self._last * min(self.cols, max(1, first)))
        elif final == b"I":
            self.x = self.x if self._at_edge else min(self.cols - 1, (self.x // TAB + max(1, first)) * TAB)
        elif final in b"LM":
            self._shift_rows(final, max(1, first))
        elif final == b"S":
            self._up_by(max(1, first))
        elif final == b"T" and len(numbers) == 1:
            self._down_by(max(1, first), self.region[0])
        elif final == b"r":
            self._set_region(first or 1, (numbers[1:] or [0])[0] or self.rows)
        elif final in b"su" and not params:
            self._save() if final == b"s" else self._restore()

    def _modes(self, numbers: list[bytes], on: bool) -> None:
        if _SECOND.intersection(numbers):
            self.second = on
        if b"7" in numbers and not self.second:
            self._wraps = on

    def _moves(self, final: bytes, count: int, numbers: list[int]) -> Optional[tuple[int, int]]:
        x, y = self.x, self.y
        if final in b"Hf":
            self._low = -1
            return max(1, (numbers[1:] or [1])[0]) - 1, count - 1
        if final in b"BEe":
            self._low = max(self._low, min(self.rows - 1, y + count))
        return {b"A": (x, y - count), b"B": (x, y + count), b"C": (x + count, y), b"D": (x - count, y),
                b"E": (0, y + count), b"F": (0, y - count), b"G": (count - 1, y), b"`": (count - 1, y),
                b"a": (x + count, y), b"d": (x, count - 1), b"e": (x, y + count),
                b"Z": (((x - 1) // TAB + 1 - count) * TAB, y)}.get(final)

    def _set_region(self, top: int, bottom: int) -> None:
        bottom = min(bottom, self.rows)
        if top < bottom:
            self.region = (top - 1, bottom - 1)
            self.x = self.y = 0
            self._at_edge = False

    def _erase_display(self, what: int) -> None:
        if what == 3:
            self._forget()
            return
        if what > 2:
            return
        for y in {0: range(self.y + 1, self.rows), 1: range(self.y), 2: range(self.rows)}[what]:
            self._part_rows(y)
            self.grid[y] = self._blank()
        if what != 2:
            self._erase_row(self.y, what)

    def _erase_row(self, y: int, what: int) -> None:
        if what > 2 or (what == 0 and self._at_edge):
            # Behind the last column there is nothing to erase, and the next character still begins a new row.
            return
        start, end = {0: (self.x, self.cols), 1: (0, self.x + 1), 2: (0, self.cols)}[what]
        self._set(start, [BLANK] * (end - start), self._ground)
        if start == 0:
            self._part_rows(y)
        if end == self.cols:
            self.grid[y].runs_on = False

    def _shift(self, final: bytes, count: int) -> None:
        if self._at_edge:
            return
        row, count = self.grid[self.y], min(count, self.cols - self.x)
        if final == b"X":
            self._set(self.x, [BLANK] * count, self._ground)
            row.runs_on = row.runs_on and self.x + count < self.cols
            return
        self._part(row, self.x)
        blank, styles = [BLANK] * count, [self._ground] * count
        if final == b"P":
            self._part(row, self.x + count)
            row.chars[self.x:] = [*row.chars[self.x + count:], *blank]
            row.styles[self.x:] = [*row.styles[self.x + count:], *styles]
            row.runs_on = False
        else:
            self._part(row, self.cols - count)
            row.chars[self.x:] = [*blank, *row.chars[self.x:self.cols - count]]
            row.styles[self.x:] = [*styles, *row.styles[self.x:self.cols - count]]
        row.styled = row.styled or self._ground is not PLAIN

    def _shift_rows(self, final: bytes, count: int) -> None:
        top, bottom = self.region
        if not top <= self.y <= bottom:
            return
        self.x, self._at_edge = 0, False
        if final == b"L":
            self._down_by(count, self.y)
            return
        self._part_rows(self.y)
        for _ in range(min(count, bottom - self.y + 1)):
            del self.grid[self.y]
            self.grid.insert(bottom, self._blank())

    def resize(self, cols: int, rows: int) -> None:
        """Move rows to the finished lines or back, as many as the rows in use ask for."""
        if (cols, rows) == (self.cols, self.rows):
            return
        if cols != self.cols:
            self._change_width(cols)
        used = self._used()
        away = max(0, used - rows)
        for row in self.grid[:away]:
            self._finish(row)
        del self.grid[:away]
        back = self._take_back(rows - used)
        self.grid[:0] = back
        del self.grid[rows:]
        ground, self._ground = self._ground, PLAIN
        self.grid += [self._blank() for _ in range(rows - len(self.grid))]
        self._ground = ground
        moved = len(back) - away
        self.rows, self.region = rows, (0, rows - 1)
        self.y = max(0, min(rows - 1, self.y + moved))
        self._low = min(rows - 1, max(-1, self._low + moved)) if self._low >= 0 else -1
        self._at_edge = False

    def _used(self) -> int:
        """The rows down to the last one that is not blank, and one more when the cursor went on below it."""
        used = len(self.grid)
        while used and not self.grid[used - 1].used():
            used -= 1
        return min(len(self.grid), used + (self._low >= used))

    def _take_back(self, count: int) -> list[Row]:
        found: list[Row] = []
        while len(found) < count and self._done:
            done = self._done.pop()
            self.size -= done.size
            rows = self._folded(*_cells(done.data), done.runs_on)
            room = count - len(found)
            for row in rows[:-room]:
                # Wider than the screen is now, and only its end fits.
                self._done.append(Finished(done.number, row.drawn(), row.runs_on))
                self.size += self._done[-1].size
            found[:0] = rows[-room:]
        return found

    def _change_width(self, cols: int) -> None:
        """Give every row the new width. A longer one is wrapped, and the cursor stays on its text."""
        old, self.cols = self.grid, cols
        self.grid = []
        y, low, at = self.y, self._low, self.x
        for index, row in enumerate(old):
            end = len(row.chars) if row.runs_on else row.used()
            rows = self._folded(row.chars[:end], row.styles[:end], row.runs_on)
            if index == y:
                down = min(at // cols, len(rows) - 1)
                self.y, self.x = len(self.grid) + down, min(cols - 1, at - down * cols)
            self.grid += rows
            if index == low:
                self._low = len(self.grid) - 1

    def _folded(self, chars: list[str], styles: list[Style], runs_on: bool) -> list[Row]:
        rows, start = [], 0
        styled = any(style is not PLAIN for style in styles)
        while True:
            end = min(len(chars), start + self.cols)
            if end < len(chars) and chars[end] == "" and end - start > 1:
                end -= 1
            last = end >= len(chars)
            missing = self.cols - (end - start)
            goes_on = runs_on or not last
            rows.append(Row([*chars[start:end], *[FILLER if goes_on else BLANK] * missing],
                            [*styles[start:end], *[PLAIN] * missing], styled, goes_on))
            start = end
            if last:
                return rows


def height(line: bytes, cols: int) -> int:
    """How many rows a finished line needs in a window of this width; one too many rather than one too few."""
    chars = "".join(text for _params, _opened, text in _SETTING_OR_TEXT.findall(line.decode("utf-8", "replace")))
    cells = len(chars) if chars.isascii() else sum(map(_width, chars))
    if cells > len(chars) and cols > 1:
        cols -= 1
    return max(1, -(-cells // cols))


@lru_cache(maxsize=1024)
def _style(settings: tuple[tuple[str, str], ...], link: str) -> Style:
    if not settings and not link:
        return PLAIN
    seen = any(name in _SEEN_ON_BLANKS for name, _value in settings)
    return Style(";".join(value for _name, value in settings), link, seen)


def _cells(data: bytes) -> tuple[list[str], list[Style]]:
    """The way back from ``drawn``, for a row that returns to a screen that grew."""
    chars: list[str] = []
    styles: list[Style] = []
    now: tuple[tuple[str, str], ...] = ()
    link = ""
    for params, opened, text in _SETTING_OR_TEXT.findall(data.decode("utf-8", "replace")):
        if opened:
            match = _LINK.fullmatch(opened)
            link = opened if match and match[1] else ""
        elif not text:
            now = _settings(now, params)
        else:
            for char in text:
                size = _width(char)
                if size == 0 and chars:
                    chars[-1 if chars[-1] else -2] += char
                    continue
                chars += [char, ""][:max(1, size)]
            styles += [_style(now, link)] * (len(chars) - len(styles))
    return chars, styles
