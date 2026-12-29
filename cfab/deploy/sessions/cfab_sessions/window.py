"""A window: it joins the user's terminal to one session and puts the terminal back whatever happens."""

from __future__ import annotations

import os
import re
import select
import signal
import socket
import time
from typing import Callable, NamedTuple, Optional

from . import (END_WAIT, ESCAPE_WAIT, PICTURE_WAIT, QUESTION_WAIT, START_WAIT, TERMINAL_WAIT, product_version,
               questions, screen)
from . import typed, wire
from .places import CannotStart
from .terminal import Terminal

SAVE_TITLE, PUT_TITLE_BACK = b"\x1b[22;2t", b"\x1b[23;2t"
FOCUS_MODE, FOCUS_ON = 1004, b"\x1b[?1004h"
PIECE = 65536
QUEUED = 256 * 1024
FACTS = frozenset(questions.REPLIES) - questions.PASSED_ON
SIGNALS = (signal.SIGWINCH, signal.SIGTERM, signal.SIGHUP, signal.SIGTSTP)


class End(NamedTuple):
    """How a window ended: ``exit``, ``left``, ``switch``, ``lost`` or ``stopped``."""

    how: str
    code: int = 0
    session: Optional[str] = None


class Stopped(Exception):
    """A signal, or the end of the terminal, ended what was shown."""

    def __init__(self, number: int) -> None:
        super().__init__(number)
        self.number = number


class FocusKept:
    """Takes the switch of the focus reports out of what is written: in this terminal it belongs to the window."""

    _SWITCH = re.compile(rb"\x1b\[\?([\d;]*)([hl])")
    _BEGUN = re.compile(rb"\x1b(?:\[(?:\?[\d;]*)?)?\Z")

    def __init__(self) -> None:
        self._held = b""

    def feed(self, data: bytes) -> bytes:
        data, self._held = self._held + data, b""
        begun = self._BEGUN.search(data, max(0, len(data) - screen.HELD))
        if begun:
            data, self._held = data[:begun.start()], data[begun.start():]
        return self._SWITCH.sub(self._without, data)

    @staticmethod
    def _without(match: re.Match) -> bytes:
        numbers = match[1].split(b";")
        kept = [number for number in numbers if number.lstrip(b"0") != b"%d" % FOCUS_MODE]
        if len(kept) == len(numbers):
            return match[0]
        return b"\x1b[?" + b";".join(kept) + match[2] if kept else b""


class Window:
    """One connection shown in the terminal. *start* is the helper's start, while that is not finished."""

    def __init__(self, terminal: Terminal, connection: Optional[socket.socket], leave_key: str,
                 choose: Callable[[], Optional[str]], start: Optional[object] = None, title: str = "") -> None:
        self.terminal = terminal
        self.connection = connection
        self.choose = choose
        self.start = start
        self.title = title
        self.end = wire.WindowEnd()
        self.reader = typed.Reader(leave_key)
        self.reader.expected = set(FACTS)
        self.facts: Optional[questions.Facts] = None
        self.started = start is None
        self.typed_early = b""
        self.parked: Optional[tuple[int, int]] = None
        # Keys go nowhere until a window that was too small shows the session again.
        self.waking = False
        self.wake_pictures = 0
        self.wake_until: Optional[float] = None
        self.skipping = False
        self.asked: dict[str, float] = {}
        self.sending = b""
        self.result: Optional[End] = None
        self.shown = False
        self.focus_due = False
        self.focus_kept = FocusKept()
        self.start_until = time.monotonic() + START_WAIT
        self.scanner = screen.Scanner(*terminal.size()[:2], limit=0)

    def run(self) -> End:
        assert self.connection is not None
        self.start_until = time.monotonic() + START_WAIT
        self._wake, wake_write = os.pipe()
        for handle in (self._wake, wake_write):
            os.set_blocking(handle, False)
        old_wake = signal.set_wakeup_fd(wake_write, warn_on_full_buffer=False)
        old = {number: signal.signal(number, lambda *_: None) for number in SIGNALS}
        try:
            self.connection.setblocking(False)
            self._say_hello()
            while self.result is None:
                self._turn()
            return self.result
        finally:
            self.connection.close()
            self._put_back()
            self.terminal.drain()
            for number, handler in old.items():
                signal.signal(number, handler)
            signal.set_wakeup_fd(old_wake)
            os.close(self._wake)
            os.close(wake_write)

    def _say_hello(self) -> None:
        cols, rows, across, down = self.terminal.size()
        self.sending += wire.hello("drive", "terminal", product_version(), cols=cols, rows=rows, px=[across, down],
                                   history=self.start is None, any_size=False, facts={})
        self._flush()

    def _take_over(self) -> None:
        """From here on this is known of the terminal: what it has really received."""
        self.shown = True
        self.terminal.raw()
        self.scanner = screen.Scanner(*self.terminal.size()[:2], limit=0)
        self.terminal.follow = self.scanner.feed
        self.focus_due, self.focus_kept = True, FocusKept()

    def _watch_focus(self) -> None:
        """Have the terminal tell its focus, whether or not the agent asks. Never in the middle of a sequence."""
        if not self.focus_due or not self.shown or self.facts is None or not self.facts.complete:
            return
        if FOCUS_MODE in self.facts.lacks:
            self.focus_due = False
        elif not self.terminal.pending and not self.scanner.cut:
            self.focus_due = False
            self.terminal.write(FOCUS_ON)

    def show(self) -> None:
        """Take the terminal over: its title is put aside and it is asked what it can do."""
        self._take_over()
        opening = b""
        if self.start is None:
            opening = self._scrolled_up() + b"\x1b[H" + self.title.encode("utf-8", "replace") + b"\r\n"
        self.facts = questions.Facts(time.monotonic())
        self.terminal.write(SAVE_TITLE + opening + questions.FACT_QUESTIONS)

    def _scrolled_up(self) -> bytes:
        """Move what is on the screen into the scrollback, where a redraw does not erase it."""
        _, rows, _, _ = self.terminal.size()
        return screen.RESET + b"\x1b[r\x1b[%d;1H" % rows + b"\n" * rows

    def _put_back(self, own_line: bool = True) -> None:
        """Leave the terminal as it was found. Every way out of a window comes through here."""
        if not self.shown:
            return
        self.shown = False
        # A slow terminal gets time for the rest; what it does not take is gone, and the undoing must not be in it.
        self.terminal.drain()
        self.terminal.follow = None
        _, rows, _, _ = self.terminal.size()
        end = b"\x1b\\" if self.scanner.cut else b""
        if not self.started:
            own_line = False
        elif self.result is not None and self.result.how == "exit":
            own_line = self.result.code > 128
        below = b"\x1b[%d;1H\r\n" % rows if own_line and not self.scanner.modes.second and not self.parked else b""
        self.terminal.write(end + self.scanner.modes.undo() + PUT_TITLE_BACK + below)

    def give_up(self) -> None:
        """Nothing is shown after all. Answers still on their way must not reach the next program as typed keys."""
        while self.facts is not None and not self.facts.complete and not self.terminal.gone:
            left = max(0.0, self.facts.deadline - time.monotonic())
            found = self.reader.tick(time.monotonic())
            # What has already arrived is taken even when the time is over: a slow start may have used all of it.
            arrived = bool(select.select([self.terminal.input], [], [], min(left, ESCAPE_WAIT))[0])
            if arrived:
                found += self.reader.feed(self.terminal.read(), time.monotonic())
            for each in found:
                if each.kind == "reply":
                    self.facts.take(each.answers, each.data)
                elif each.kind == "key":
                    self.typed_early += each.data
            if not left and not arrived:
                break
        self._put_back()
        self.terminal.drain()

    def _turn(self) -> None:
        reads = [self._wake, self.connection]
        if self.shown and len(self.sending) < QUEUED:
            reads.append(self.terminal.input)
        if len(self.terminal.pending) >= QUEUED:
            reads.remove(self.connection)
        if not self.started:
            reads.append(self.start.channel)  # type: ignore[union-attr]
        writes: list = [self.connection] if self.sending else []
        if self.terminal.pending:
            writes.append(self.terminal.output)
        readable, writable, _ = select.select(reads, writes, [], self._timeout())
        if self._wake in readable:
            self._signals()
        if self.terminal.output in writable:
            self.terminal.flush()
        if self.result is None and not self.started and self.start.channel in readable:  # type: ignore[union-attr]
            self._hear_start()
        if self.result is None and self.connection in readable:
            self._receive()
        if self.result is None and self.terminal.input in readable:
            data = self.terminal.read()
            if self.terminal.gone:
                self.result = End("stopped", 128 + signal.SIGHUP)
                return
            self._typed(self.reader.feed(data, time.monotonic()))
        if self.result is None:
            self._timers(time.monotonic())
            self._watch_focus()
            self._flush()

    def _timeout(self) -> Optional[float]:
        ends = [self.reader.deadline(), self.wake_until, *self.asked.values()]
        if self.facts is not None and not self.facts.complete:
            ends.append(self.facts.deadline)
        if not self.started or self.end.welcome is None:
            ends.append(self.start_until)
        known = [end for end in ends if end is not None]
        return max(0.0, min(known) - time.monotonic()) if known else None

    def _timers(self, now: float) -> None:
        self._typed(self.reader.tick(now))
        if self.facts is not None and self.facts.late(now):
            self._send("facts", facts=self.facts.known, complete=True)
        for kind in [kind for kind, until in self.asked.items() if now >= until]:
            del self.asked[kind]
            self.reader.expected.discard(kind)
        if self.wake_until is not None and now >= self.wake_until:
            # Still no picture: keys go on going nowhere, but the next one asks for it again.
            self.wake_until = None
        if now >= self.start_until and (not self.started or self.end.welcome is None):
            raise CannotStart("its helper does not answer")

    def _hear_start(self) -> None:
        """Until the helper has said that the agent runs, the start can still be done without it."""
        word = self.start.next_word(time.monotonic() + QUESTION_WAIT)  # type: ignore[union-attr]
        if word is None:
            raise CannotStart("its helper stopped")
        if word.get("say") == "started":
            self.started = True
            self.start.agent_runs()  # type: ignore[union-attr]
            return
        self.start.refused(word)  # type: ignore[union-attr]

    def _signals(self) -> None:
        try:
            numbers = os.read(self._wake, 100)
        except (BlockingIOError, InterruptedError):
            return
        if signal.SIGWINCH in numbers:
            self._resized()
        if signal.SIGTSTP in numbers:
            self._suspend()
        for number in (signal.SIGTERM, signal.SIGHUP):
            if number in numbers:
                self.result = End("stopped", 128 + number)

    def _resized(self) -> None:
        cols, rows, across, down = self.terminal.size()
        self._send("size", cols=cols, rows=rows, px=[across, down])

    def _suspend(self) -> None:
        """Give the terminal to the shell and stop; the shell's fg lets this go on."""
        self._put_back()
        self._send("pause")
        self._finish_sending()
        self.terminal.drain()
        self.terminal.restore()
        signal.signal(signal.SIGTSTP, signal.SIG_DFL)
        os.kill(os.getpid(), signal.SIGTSTP)
        signal.signal(signal.SIGTSTP, lambda *_: None)
        self._come_back(scrolled=True)

    def _come_back(self, scrolled: bool) -> None:
        """Show the session again after the terminal was used for something else."""
        self._take_over()
        self.terminal.write(SAVE_TITLE + (self._scrolled_up() if scrolled else b""))
        self.skipping = True
        self._resized()
        self._send("resume")

    def _send(self, name: str, **fields: object) -> None:
        self.sending += wire.message(name, "window", **fields)

    def _flush(self) -> None:
        while self.sending:
            try:
                self.sending = self.sending[self.connection.send(self.sending):]
            except (BlockingIOError, InterruptedError):
                return
            except OSError:
                # What the helper said last can still be read; the end of the connection follows it.
                self.sending = b""

    def _finish_sending(self) -> None:
        end = time.monotonic() + TERMINAL_WAIT
        self._flush()
        while self.sending and time.monotonic() < end:
            select.select([], [self.connection], [], max(0.0, end - time.monotonic()))
            self._flush()

    def _typed(self, found: list[typed.Typed]) -> None:
        heard = False
        for each in found:
            if each.kind == "leave":
                self._leave()
                return
            if each.kind == "reply":
                heard = self._reply(each) or heard
            elif each.kind == "focus":
                self._send("focus", focus=each.data == b"\x1b[I")
            elif each.kind == "passive":
                self.sending += b"" if self.parked or self.waking else wire.frame("P", each.data)
            elif self.parked or self.waking:
                self._wake_up()
            else:
                self.typed_early += b"" if self.started else each.data
                for start in range(0, len(each.data), PIECE):
                    self.sending += wire.frame("K", each.data[start:start + PIECE])
        if heard:
            assert self.facts is not None
            self._send("facts", facts=self.facts.known, complete=self.facts.complete)

    def _reply(self, each: typed.Typed) -> bool:
        """Send on the answer to a question that was passed on; whether it was a fact instead."""
        if each.answers in self.asked:
            del self.asked[each.answers]
            self.reader.expected.discard(each.answers)
            self.sending += wire.frame("A", each.data)
            return False
        if self.facts is not None:
            self.facts.take(each.answers, each.data)
        return True

    def _wake_up(self) -> None:
        """A key in a window that is too small only asks for the picture: nobody saw what it would answer."""
        if self.waking and self.wake_until is not None:
            return
        self.waking, self.wake_pictures = True, 0
        self.wake_until = time.monotonic() + PICTURE_WAIT
        self._send("take_control" if self.parked else "resume")

    def _leave(self) -> None:
        self._say_goodbye()
        self.result = End("left")

    def _say_goodbye(self) -> None:
        """Leave, and stay until the helper has taken note, so that the list shows what was left."""
        self._send("leave")
        self._finish_sending()
        end = time.monotonic() + END_WAIT
        while (left := end - time.monotonic()) > 0 and select.select([self.connection], [], [], left)[0]:
            try:
                if not self.connection.recv(PIECE):
                    return
            except (BlockingIOError, InterruptedError):
                continue
            except OSError:
                return

    def _receive(self) -> None:
        try:
            data = self.connection.recv(PIECE)
        except (BlockingIOError, InterruptedError):
            return
        except OSError:
            data = b""
        found = self.end.feed(data)
        if self.end.welcome is not None and self.facts is None:
            self.show()
        for kind, item in found:
            if kind == "O":
                self._output(item)  # type: ignore[arg-type]
            else:
                handler = getattr(self, "_told_" + item["t"], None)  # type: ignore[index]
                if handler is not None:
                    handler(item)
            if self.result is not None:
                return
        if self.end.refused is not None:
            raise CannotStart(str(self.end.refused.get("message") or "the helper refused")[:200])
        if not data or self.end.closed:
            if self.end.welcome is None or not self.started:
                raise CannotStart("its helper closed the connection")
            self.result = End("lost", 1)

    def _output(self, data: bytes) -> None:
        if self.skipping or self.parked:
            return
        self.terminal.write(self.focus_kept.feed(data))
        if self.waking:
            # The first is only the settings; what the agent draws comes after it.
            self.wake_pictures += 1
            if self.wake_pictures > 1:
                self.waking, self.wake_until = False, None

    def _told_size(self, message: dict) -> None:
        self.skipping = False
        size = wire.size_of(message)
        if size is not None:
            self.scanner.resize(*size)

    def _told_exit(self, message: dict) -> None:
        name, code = message.get("signal"), message.get("code")
        if isinstance(name, str) and name in signal.Signals.__members__:
            code = 128 + signal.Signals[name]
        self.result = End("exit", code if type(code) is int else 1)

    def _told_ask(self, message: dict) -> None:
        kind, text = message.get("kind"), message.get("text")
        if kind in questions.PASSED_ON and isinstance(text, str) and self.shown and not self.parked:
            self.reader.expected.add(kind)
            self.asked[kind] = time.monotonic() + QUESTION_WAIT
            self.terminal.write(text.encode("latin-1", "replace"))

    def _told_suspend(self, _message: dict) -> None:
        self._suspend()

    def _told_notice(self, message: dict) -> None:
        text = "".join(char for char in str(message.get("text")) if char.isprintable())
        self.terminal.write(b"\r\n" + text.encode("utf-8", "replace") + b"\r\n")

    def _told_parked(self, message: dict) -> None:
        """Show why nothing is shown, in place of a picture that would not fit."""
        size = wire.size_of(message)
        if size is None:
            return
        if self.parked is None:
            self._put_back()
            self._take_over()
            self.terminal.write(SAVE_TITLE)
        self.parked, self.waking, self.wake_until = size, False, None
        self.terminal.write(b"\r\x1b[2K" + parked_line(size).encode())

    def _told_unparked(self, _message: dict) -> None:
        self.parked = None
        self.waking, self.wake_pictures = True, 0
        self.wake_until = time.monotonic() + PICTURE_WAIT
        self.terminal.write(b"\r\n")

    def _told_open_list(self, _message: dict) -> None:
        """Lay the list over the session; the session goes on without this window meanwhile."""
        self._put_back(own_line=False)
        self._send("pause")
        self._finish_sending()
        self.terminal.drain()
        try:
            chosen = self.choose()
        except Stopped as exc:
            self.result = End("stopped", 128 + exc.number)
            return
        if chosen is None or chosen == (self.end.welcome or {}).get("session"):
            self._come_back(scrolled=False)
        else:
            self._say_goodbye()
            self.result = End("switch", session=chosen)


def parked_line(size: tuple[int, int]) -> str:
    return f"This session is {size[0]}x{size[1]} in another window. Press any key to use it at this size."
