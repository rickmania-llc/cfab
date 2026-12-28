"""A terminal the tests drive as the user's own: it answers questions, records everything and keeps the screen.

Standard library only and usable outside pytest, so the same terminal drives sandbox cases.
"""

from __future__ import annotations

import errno
import fcntl
import os
import pty
import re
import select
import signal
import struct
import subprocess
import termios
import threading
import time
import unicodedata
from typing import Callable, Optional, Sequence

ANSWERS = {
    "background": b"\x1b]11;rgb:1e1e/1e1e/2e2e\x1b\\",
    "foreground": b"\x1b]10;rgb:cdcd/d6d6/f4f4\x1b\\",
    "cursor colour": b"\x1b]12;rgb:ffff/0000/0000\x1b\\",
    "keyboard": b"\x1b[?0u",
    "version": b"\x1bP>|TestTerm 1.0\x1b\\",
    "secondary": b"\x1b[>41;354;0c",
    "attributes": b"\x1b[?62;22;52c",
    "status": b"\x1b]7501;?:states=idle,working,done,blocked,error:kinds=permission,question,auth\x1b\\",
    "modes": True,
    "cursor": True,
    "ready": b"\x1b[0n",
    "pixels": True,
}
MODE_NAMES = {
    "1": "cursor keys", "7": "wrapping", "9": "mouse reports", "25": "cursor", "47": "second screen",
    "1000": "mouse reports", "1002": "mouse reports", "1003": "mouse reports", "1004": "focus reports",
    "1005": "mouse form", "1006": "mouse form", "1015": "mouse form", "1047": "second screen",
    "1049": "second screen", "2004": "paste", "2026": "synchronised output", "2031": "light and dark reports",
}
DEFAULT_ON = {"7", "25"}
TOKEN = re.compile(
    r"\x1b\[(?P<private>[<=>?]?)(?P<params>[0-9;:]*)(?P<between>[ -/]*)(?P<final>[@-~])"
    r"|\x1b\](?P<osc>[^\x07\x1b]*)(?:\x07|\x1b\\)"
    r"|\x1b[P_^X](?P<string>.*?)\x1b\\"
    r"|\x1b(?P<charset>[()*+])(?P<set>.)"
    r"|\x1b(?P<escape>[^\[\]P_^X()*+])"
    r"|(?P<control>[\x00-\x1a\x1c-\x1f\x7f])"
    r"|(?P<text>[^\x00-\x1f\x7f]+)", re.S)


def width(char: str) -> int:
    if unicodedata.combining(char):
        return 0
    return 2 if unicodedata.east_asian_width(char) in "WF" else 1


class Screen:
    """Rows of characters, a cursor, a scrollback and every mode the test agents can switch on."""

    def __init__(self, cols: int, rows: int) -> None:
        self.cols, self.rows = cols, rows
        self.main = self.blank(rows)
        self.other = self.blank(rows)
        self.grid = self.main
        self.scrollback: list[str] = []
        self.x = self.y = 0
        self.saved = (0, 0)
        self.at_edge = False
        self.modes: set[str] = set(DEFAULT_ON)
        self.region = (0, rows - 1)
        self.style = ""
        self.cursor_shape = "0"
        self.charset = "B"
        self.keypad = False
        self.title = ""
        self.titles: list[str] = []
        self.keyboard: dict[bool, list[int]] = {False: [0], True: [0]}
        self.colours: set[str] = set()
        self.bells = 0
        self.clipboard: list[str] = []
        self.notices: list[str] = []
        self.reports: list[str] = []
        self.cleared_scrollback = 0
        self.rest = ""

    def blank(self, rows: int) -> list[list[str]]:
        return [[" "] * self.cols for _ in range(rows)]

    @property
    def second(self) -> bool:
        return self.grid is self.other

    def lines(self) -> list[str]:
        return ["".join(row).rstrip() for row in self.grid]

    def text(self) -> str:
        return "\n".join(self.lines()).rstrip()

    def everything(self) -> list[str]:
        """The scrollback and the normal screen, as a person who scrolls up reads them."""
        shown = ["".join(row).rstrip() for row in self.main]
        while shown and not shown[-1]:
            shown.pop()
        return [*self.scrollback, *shown]

    def left_on(self) -> set[str]:
        """What differs from a terminal nobody changed, in words."""
        found = {MODE_NAMES.get(mode, "mode " + mode) for mode in self.modes - DEFAULT_ON}
        found |= {MODE_NAMES[mode] + " off" for mode in DEFAULT_ON - self.modes}
        if self.second:
            found.add("second screen")
        for name, differs in (("keypad", self.keypad), ("colours", bool(self.style)),
                              ("cursor shape", self.cursor_shape not in ("0", "")),
                              ("scroll region", self.region != (0, self.rows - 1)),
                              ("character set", self.charset != "B"), ("title stack", bool(self.titles)),
                              ("keyboard flags", any(flags != [0] for flags in self.keyboard.values())),
                              ("changed colours", bool(self.colours))):
            if differs:
                found.add(name)
        return found

    def cells(self, line: str) -> list[str]:
        """A line of the scrollback as a row of the screen again."""
        row = [cell for char in line for cell in ([char, ""] if width(char) == 2 else [char])][:self.cols]
        return row + [" "] * (self.cols - len(row))

    def resize(self, cols: int, rows: int) -> None:
        whole = self.region == (0, self.rows - 1)
        # As real terminals do it: only a cursor on the last row makes growth reach into the scrollback.
        back = min(len(self.scrollback), rows - self.rows) if self.grid is self.main and self.y == self.rows - 1 else 0
        for grid in (self.main, self.other):
            for row in grid:
                row[cols:] = []
                row.extend(" " * (cols - len(row)))
            extra = len(grid) - rows
            if extra > 0:
                used = max([self.y] + [index for index, row in enumerate(grid) if "".join(row).strip()])
                top = max(0, min(extra, used + 1 - rows))
                if grid is self.main:
                    self.scrollback += ["".join(row).rstrip() for row in grid[:top]]
                if grid is self.grid:
                    self.y -= top
                del grid[:top]
                del grid[rows:]
            while len(grid) < rows:
                grid.append([" "] * cols)
        self.cols, self.rows = cols, rows
        if back > 0:
            self.main[:] = [*map(self.cells, self.scrollback[-back:]), *self.main[:rows - back]]
            del self.scrollback[-back:]
            self.y += back
        self.x, self.y = min(self.x, cols - 1), max(0, min(self.y, rows - 1))
        self.at_edge = False
        self.region = (0, rows - 1) if whole else (self.region[0], min(self.region[1], rows - 1))

    def feed(self, text: str) -> None:
        text, self.rest = self.rest + text, ""
        position = 0
        while position < len(text):
            match = TOKEN.match(text, position)
            if match is None:
                self.rest = text[position:]
                return
            if match.end() == len(text) and match.lastgroup == "escape" and match.group() == "\x1b":
                self.rest = text[position:]
                return
            position = match.end()
            self.token(match)

    def token(self, match: re.Match) -> None:
        if match["text"] is not None:
            for char in match["text"]:
                self.put(char)
        elif match["control"] is not None:
            self.control(match["control"])
        elif match["osc"] is not None:
            self.command(match["osc"])
        elif match["charset"] is not None:
            if match["charset"] == "(":
                self.charset = match["set"]
        elif match["escape"] is not None:
            self.escape(match["escape"])
        elif match["final"] is not None:
            self.sequence(match["private"], match["params"], match["between"], match["final"])

    def put(self, char: str) -> None:
        size = width(char)
        if size == 0:
            return
        if self.at_edge or (size == 2 and self.x == self.cols - 1):
            if "7" in self.modes:
                self.x = 0
                self.down()
            self.at_edge = False
        self.grid[self.y][self.x] = char
        if size == 2 and self.x + 1 < self.cols:
            self.grid[self.y][self.x + 1] = ""
        if self.x + size >= self.cols:
            self.x, self.at_edge = self.cols - 1, True
        else:
            self.x += size

    def down(self) -> None:
        top, bottom = self.region
        if self.y == bottom:
            gone = self.grid.pop(top)
            if self.grid is self.main and top == 0:
                self.scrollback.append("".join(gone).rstrip())
            self.grid.insert(bottom, [" "] * self.cols)
        elif self.y < self.rows - 1:
            self.y += 1

    def control(self, char: str) -> None:
        if char == "\n":
            self.down()
        elif char == "\r":
            self.x = 0
        elif char == "\b":
            self.x = max(0, self.x - 1)
        elif char == "\t":
            self.x = min(self.cols - 1, self.x // 8 * 8 + 8)
        elif char == "\a":
            self.bells += 1
        self.at_edge = False

    def escape(self, char: str) -> None:
        if char == "7":
            self.saved = (self.x, self.y)
        elif char == "8":
            self.x, self.y = self.saved
        elif char in "=>":
            self.keypad = char == "="
        elif char == "M":
            self.y = max(0, self.y - 1)
        elif char in "DE":
            self.down()

    def command(self, body: str) -> None:
        number, _, rest = body.partition(";")
        if number in ("0", "2"):
            self.title = rest
        elif number in ("10", "11", "12") and rest != "?":
            self.colours.add(number)
        elif number in ("110", "111", "112"):
            self.colours.discard(number[1:])
        elif number == "52" and not rest.endswith("?"):
            self.clipboard.append(rest)
        elif number in ("9", "99", "777"):
            self.notices.append(body)
        elif number == "7501" and rest != "?":
            self.reports.append(rest)

    def switch(self, second: bool) -> None:
        if second and not self.second:
            self.other[:] = self.blank(self.rows)
            self.grid = self.other
        elif not second:
            self.grid = self.main
        self.at_edge = False

    def sequence(self, private: str, params: str, between: str, final: str) -> None:
        numbers = [int(part.split(":")[0] or 0) for part in params.split(";")] if params else []
        first = numbers[0] if numbers else 0
        if private == "?" and final in "hl" and not between:
            for number in params.split(";"):
                (self.modes.add if final == "h" else self.modes.discard)(number)
                if number in ("47", "1047", "1049"):
                    if number == "1049" and final == "h":
                        self.saved = (self.x, self.y)
                    self.switch(final == "h")
                    if number == "1049" and final == "l":
                        self.x, self.y = self.saved
                    self.modes.discard(number)
        elif final == "u" and private:
            stack = self.keyboard[self.second]
            if private == ">":
                stack.append(first)
            elif private == "<":
                for _ in range(max(1, first)):
                    if len(stack) > 1:
                        stack.pop()
            elif private == "=":
                stack[-1] = first
        elif private or between not in ("", " "):
            return
        elif final == "q" and between == " ":
            self.cursor_shape = params
        elif final == "m":
            self.style = "" if not params.strip("0;") else self.style + "\x1b[" + params + "m"
        elif final == "t":
            if first == 22:
                self.titles.append(self.title)
            elif first == 23 and self.titles:
                self.title = self.titles.pop()
        elif final == "r":
            top, bottom = first or 1, (numbers[1:] or [0])[0] or self.rows
            self.region = (top - 1, min(bottom, self.rows) - 1)
            self.x = self.y = 0
        elif final in "ABCDEFGHd`fJKLMPX@":
            self.move(final, first, numbers)

    def move(self, final: str, first: int, numbers: list[int]) -> None:
        count = max(1, first)
        self.at_edge = False
        row = self.grid[self.y]
        if final == "A":
            self.y = max(0, self.y - count)
        elif final == "B":
            self.y = min(self.rows - 1, self.y + count)
        elif final == "C":
            self.x = min(self.cols - 1, self.x + count)
        elif final == "D":
            self.x = max(0, self.x - count)
        elif final in "EF":
            self.y = max(0, min(self.rows - 1, self.y + (count if final == "E" else -count)))
            self.x = 0
        elif final in "G`":
            self.x = min(self.cols, count) - 1
        elif final == "d":
            self.y = min(self.rows, count) - 1
        elif final in "Hf":
            self.y = min(self.rows, count) - 1
            self.x = min(self.cols, max(1, (numbers[1:] or [1])[0])) - 1
        elif final == "J":
            if first == 3:
                self.scrollback.clear()
                self.cleared_scrollback += 1
                return
            lines = {0: range(self.y + 1, self.rows), 1: range(0, self.y), 2: range(0, self.rows)}[first]
            for line in lines:
                self.grid[line][:] = [" "] * self.cols
            if first != 2:
                self.move("K", first, numbers)
        elif final == "K":
            start, end = {0: (self.x, self.cols), 1: (0, self.x + 1), 2: (0, self.cols)}[first]
            row[start:end] = [" "] * (end - start)
        elif final == "P":
            del row[self.x:self.x + count]
            row.extend(" " * (self.cols - len(row)))
        elif final == "X":
            row[self.x:self.x + count] = [" "] * min(count, self.cols - self.x)
        elif final == "@":
            row[self.x:self.x] = [" "] * count
            del row[self.cols:]
        elif final == "L":
            for _ in range(count):
                self.grid.insert(self.y, [" "] * self.cols)
                del self.grid[self.region[1] + 1]
        elif final == "M":
            for _ in range(count):
                del self.grid[self.y]
                self.grid.insert(self.region[1], [" "] * self.cols)


QUESTION = re.compile(
    rb"\x1b\](?P<colour>1[012]);\?(?:\x07|\x1b\\)|\x1b\[\?u(?P<keyboard>)|\x1b\[>(?P<version>0?)q"
    rb"|\x1b\[>(?P<secondary>0?)c|\x1b\[(?P<attributes>0?)c|\x1b\]7501;(?P<status>\?)(?:\x07|\x1b\\)"
    rb"|\x1b\[\?(?P<mode>\d+)\$p|\x1b\[(?P<report>[56])n|\x1b\[(?P<pixels>1[468])t")


class Terminal:
    """A pseudo-terminal with a program on it, read by a thread so the program never waits for the test."""

    def __init__(self, argv: Sequence, env: dict, *, cols: int = 100, rows: int = 30, pixels: tuple = (1000, 600),
                 cwd: Optional[str] = None, answers: Optional[dict] = None, delay: float = 0.0,
                 umask: Optional[int] = None) -> None:
        self.answers = {**ANSWERS, **(answers or {})}
        self.delay = delay
        self.pixels = pixels
        self.screen = Screen(cols, rows)
        self.output = b""
        self.reads: list[bytes] = []
        self.questions: list[str] = []
        self.failure: Optional[BaseException] = None
        self.lock = threading.RLock()
        self.master, self.slave = pty.openpty()
        os.set_inheritable(self.slave, False)
        self._set_size(cols, rows)
        self.before = termios.tcgetattr(self.slave)
        self.frozen = threading.Event()
        self.closed = False
        self._decoder = __import__("codecs").getincrementaldecoder("utf-8")("replace")
        self._question_rest = b""
        self._to_send = b""
        slave = self.slave

        def take_terminal() -> None:
            fcntl.ioctl(slave, termios.TIOCSCTTY, 0)
            if umask is not None:
                os.umask(umask)

        self.process = subprocess.Popen([str(part) for part in argv], env=env, cwd=cwd, stdin=slave, stdout=slave,
                                        stderr=slave, start_new_session=True, preexec_fn=take_terminal)
        self._wake_read, self._wake_write = os.pipe()
        os.set_blocking(self.master, False)
        self._thread = threading.Thread(target=self._pump, daemon=True)
        self._thread.start()

    def _set_size(self, cols: int, rows: int) -> None:
        across, down = self.pixels
        fcntl.ioctl(self.master, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, across, down))

    def _pump(self) -> None:
        while not self.closed:
            reading = [self._wake_read] if self.frozen.is_set() else [self.master, self._wake_read]
            try:
                ready, writable, _ = select.select(reading, [self.master] if self._to_send else [], [])
            except (OSError, ValueError):
                return
            if self._wake_read in ready:
                os.read(self._wake_read, 4096)
            if writable:
                with self.lock:
                    try:
                        self._to_send = self._to_send[os.write(self.master, self._to_send[:4096]):]
                    except BlockingIOError:
                        pass
            if self.master in ready and not self._read_once():
                return

    def _read_once(self) -> bool:
        """Read and show one piece in one step, so nobody finds the terminal read and the screen not yet changed."""
        with self.lock:
            try:
                data = os.read(self.master, 65536)
            except BlockingIOError:
                return True
            except OSError as exc:
                if exc.errno == errno.EIO:
                    return False
                raise
            try:
                self._take(data)
            except BaseException as exc:  # noqa: BLE001 - shown by the next check
                self.failure = exc
                return False
            return True

    def _take(self, data: bytes) -> None:
        with self.lock:
            self.output += data
            self.reads.append(data)
            whole = self._question_rest + data
            last = 0
            replies = b""
            for match in QUESTION.finditer(whole):
                last = match.end()
                replies += self._answer(match)
            tail = whole[last:]
            escape = tail.rfind(b"\x1b", max(0, len(tail) - 40))
            self._question_rest = tail[escape:] if escape >= 0 else b""
            if any(match.end() for match in QUESTION.finditer(self._question_rest)):
                self._question_rest = b""
            self.screen.feed(self._decoder.decode(data))
            if replies:
                if self.delay:
                    threading.Timer(self.delay, self.send, [replies]).start()
                else:
                    self.send(replies)

    def _answer(self, match: re.Match) -> bytes:
        kind = next(name for name, value in match.groupdict().items() if value is not None)
        value = match[kind].decode()
        if kind == "colour":
            kind = {"10": "foreground", "11": "background", "12": "cursor colour"}[value]
        elif kind == "report":
            kind = "ready" if value == "5" else "cursor"
        self.questions.append(kind if kind not in ("mode", "pixels") else f"{kind} {value}")
        if kind == "mode":
            if not self.answers["modes"]:
                return b""
            known = value in MODE_NAMES
            return f"\x1b[?{value};{(1 if value in self.screen.modes else 2) if known else 0}$y".encode()
        if kind == "cursor":
            return f"\x1b[{self.screen.y + 1};{self.screen.x + 1}R".encode() if self.answers["cursor"] else b""
        if kind == "pixels":
            if not self.answers["pixels"]:
                return b""
            across, down = self.pixels
            cols, rows = self.screen.cols, self.screen.rows
            return {"14": f"\x1b[4;{down};{across}t", "16": f"\x1b[6;{down // rows};{across // cols}t",
                    "18": f"\x1b[8;{rows};{cols}t"}[value].encode()
        return self.answers[kind] or b""

    def check(self) -> None:
        if self.failure is not None:
            raise AssertionError(f"the test terminal failed: {self.failure!r}") from self.failure

    def send(self, data) -> None:
        with self.lock:
            self._to_send += data.encode() if isinstance(data, str) else data
        self._wake()

    def _wake(self) -> None:
        try:
            os.write(self._wake_write, b"x")
        except OSError:
            pass

    def line(self, text: str) -> None:
        self.send(text + "\r")

    def wait(self, probe: Callable[["Terminal"], object], limit: float = 10.0, what: str = "") -> object:
        end = time.monotonic() + limit
        while True:
            self.check()
            with self.lock:
                found = probe(self)
            if found:
                return found
            if time.monotonic() > end:
                raise AssertionError(f"waited {limit}s for {what or 'the terminal'}; it shows:\n{self.screen.text()}\n"
                                     f"last output: {self.output[-300:]!r}")
            time.sleep(0.005)

    def wait_text(self, text: str, limit: float = 10.0) -> None:
        self.wait(lambda t: text in t.screen.text(), limit, repr(text))

    def wait_exit(self, limit: float = 10.0) -> int:
        self.wait(lambda t: t.process.poll() is not None, limit, "the end of the program")
        self.drain()
        return self.process.returncode

    def unread(self) -> int:
        """How many typed bytes the program has not read yet."""
        return struct.unpack("i", fcntl.ioctl(self.slave, termios.FIONREAD, b"\0" * 4))[0]

    def drain(self) -> None:
        """Wait until everything written so far was read."""
        def empty(terminal: "Terminal") -> bool:
            return struct.unpack("i", fcntl.ioctl(terminal.master, termios.FIONREAD, b"\0" * 4))[0] == 0
        self.wait(empty, what="an empty terminal")

    def resize(self, cols: int, rows: int) -> None:
        with self.lock:
            self.screen.resize(cols, rows)
            self._set_size(cols, rows)

    def freeze(self) -> None:
        self.frozen.set()
        self._wake()

    def thaw(self) -> None:
        self.frozen.clear()
        self._wake()

    def settings(self) -> list:
        return termios.tcgetattr(self.slave)

    def settings_restored(self) -> bool:
        return self.settings() == self.before

    def left_on(self) -> set[str]:
        with self.lock:
            return self.screen.left_on()

    def foreground(self) -> int:
        return os.tcgetpgrp(self.master)

    def close(self) -> None:
        """Take the terminal away, as closing its window does."""
        if self.closed:
            return
        self.closed = True
        self._wake()
        self._thread.join(5)
        os.close(self.slave)
        os.close(self.master)
        try:
            self.process.wait(5)
        except subprocess.TimeoutExpired:
            self.process.send_signal(signal.SIGKILL)
            self.process.wait(5)
        os.close(self._wake_read)
        os.close(self._wake_write)
