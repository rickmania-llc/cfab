"""The user's own terminal: its settings, its size and a way to it that never blocks."""

from __future__ import annotations

import fcntl
import os
import select
import struct
import termios
import time
import tty
from typing import Callable, Optional

from . import TERMINAL_WAIT


class Terminal:
    def __init__(self) -> None:
        self.settings = termios.tcgetattr(0)
        # Opened again, because a change to the shared file would also reach the shell and its other programs.
        self.input = self._open(0, os.O_RDONLY)
        self.output = self._open(1, os.O_WRONLY)
        self.pending = b""
        self.gone = False
        # Told what the terminal has really taken, which may be less than what was written.
        self.follow: Optional[Callable[[bytes], object]] = None

    @staticmethod
    def _open(shared: int, how: int) -> int:
        try:
            return os.open(os.ttyname(shared), how | os.O_NOCTTY | os.O_NONBLOCK | os.O_CLOEXEC)
        except OSError:
            return os.dup(shared)

    def close(self) -> None:
        for handle in (self.input, self.output):
            os.close(handle)

    def raw(self) -> None:
        tty.setraw(self.input, termios.TCSANOW)

    def restore(self) -> None:
        try:
            termios.tcsetattr(self.input, termios.TCSANOW, self.settings)
        except (OSError, termios.error):
            self.gone = True

    def size(self) -> tuple[int, int, int, int]:
        """Columns, rows and both in pixels; a terminal that does not know its size gets the usual one."""
        try:
            rows, cols, across, down = struct.unpack("HHHH", fcntl.ioctl(self.output, termios.TIOCGWINSZ, b"\0" * 8))
        except OSError:
            rows = cols = across = down = 0
        return cols or 80, rows or 24, across, down

    def read(self) -> bytes:
        """What was typed, or nothing; ``gone`` is set when the terminal is."""
        try:
            data = os.read(self.input, 65536)
        except (BlockingIOError, InterruptedError):
            return b""
        except OSError:
            data = b""
        self.gone = self.gone or not data
        return data

    def write(self, data: bytes) -> None:
        self.pending += data
        self.flush()

    def flush(self) -> None:
        while self.pending and not self.gone:
            try:
                taken = os.write(self.output, self.pending[:65536])
            except (BlockingIOError, InterruptedError):
                return
            except OSError:
                self.gone = True
                return
            done, self.pending = self.pending[:taken], self.pending[taken:]
            if self.follow is not None:
                self.follow(done)

    def drain(self, limit: float = TERMINAL_WAIT) -> None:
        """Write what is left, but do not stay for a terminal that takes nothing."""
        end = time.monotonic() + limit
        while self.pending and not self.gone and time.monotonic() < end:
            select.select([], [self.output], [], max(0.0, end - time.monotonic()))
            self.flush()
        self.pending = b""

    def push_back(self, data: bytes) -> None:
        """Give typed keys back to whoever reads the terminal next, where the system still allows that."""
        try:
            for byte in data:
                fcntl.ioctl(self.input, termios.TIOCSTI, bytes([byte]))
        except OSError:
            pass
