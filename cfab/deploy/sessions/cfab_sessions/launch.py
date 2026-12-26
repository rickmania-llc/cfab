"""Starting: whether a session is held at all, its helper, and the way back when that does not work."""

from __future__ import annotations

import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import time
from typing import Mapping, Optional

from . import SCOPE_WAIT, START_WAIT, adapters, ancestry, live, places, procs, records, settings, wire
from .places import CannotStart
from .terminal import Terminal
from .window import End, Window

# Set once an agent runs under a helper: from then on nothing may start it a second time.
running = False


class NoProgram(CannotStart):
    """The agent's own program does not start, which is best said by starting it."""


class Start:
    """One helper on its way. It starts the agent only when a window has said hello."""

    def __init__(self, session_id: str, job: dict, env: Mapping[str, str], python: str, entry: str) -> None:
        self.session_id = session_id
        self.job = job
        self.env = dict(env)
        self.command = [python, "-I", "-S", entry, "helper", "--id", session_id, "--channel"]
        self.process: Optional[subprocess.Popen] = None
        self.channel: Optional[socket.socket] = None
        self.helper: Optional[dict] = None
        self.agent: Optional[dict] = None
        self._rest = b""

    def begin(self) -> None:
        """Bring a helper to the point where it waits for a window, in a scope of its own where there can be one."""
        limit = time.monotonic() + START_WAIT
        scope = shutil.which(procs.SCOPE_PROGRAM, path=self.env.get("PATH"))
        try:
            if not (scope and self._wake(procs.scope_command(scope, self.session_id), SCOPE_WAIT)):
                self.stop()
                if not self._wake([], limit - time.monotonic()):
                    raise CannotStart("its helper does not answer")
            assert self.channel is not None
            self.channel.sendall((json.dumps(self.job) + "\n").encode())
            self._take_ready(self.next_word(limit))
        except (OSError, CannotStart, live.Taken) as exc:
            self.stop()
            if isinstance(exc, OSError):
                raise CannotStart(f"its helper cannot be started ({exc.strerror or type(exc).__name__})") from None
            raise

    def _wake(self, prefix: list[str], wait: float) -> bool:
        """Start the helper's process; whether it asked in time what to do."""
        self.channel, theirs = socket.socketpair()
        self._rest = b""
        try:
            self.process = subprocess.Popen(
                [*prefix, *self.command, str(theirs.fileno())], env=self.env, stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True,
                pass_fds=[theirs.fileno()])
        finally:
            theirs.close()
        word = self.next_word(time.monotonic() + wait)
        return word is not None and word.get("say") == "awake"

    def next_word(self, limit: float) -> Optional[dict]:
        """The helper's next line, or None when it is gone or says nothing in time."""
        assert self.channel is not None
        while b"\n" not in self._rest:
            left = limit - time.monotonic()
            if left <= 0:
                return None
            self.channel.settimeout(left)
            try:
                data = self.channel.recv(65536)
            except OSError:
                return None
            if not data:
                return None
            self._rest += data
        line, _, self._rest = self._rest.partition(b"\n")
        try:
            word = json.loads(line)
        except ValueError:
            return None
        return word if isinstance(word, dict) else None

    def agent_runs(self) -> None:
        """From here on nothing may start the agent a second time."""
        global running
        running = True
        if self.channel is not None:
            self.channel.close()
            self.channel = None

    def _take_ready(self, word: Optional[dict]) -> None:
        if word is None:
            raise CannotStart("its helper does not answer")
        if word.get("say") == "ready":
            self.helper, self.agent = word["helper"], word["agent"]
            return
        self.refused(word)

    @staticmethod
    def refused(word: dict) -> None:
        if "taken" in word:
            raise live.Taken(word["taken"])
        raise (NoProgram if word.get("program") else CannotStart)(word.get("reason") or "its helper failed")

    def stop(self) -> None:
        """End everything this start began, and come back only when none of it is left."""
        if self.channel is not None:
            self.channel.close()
            self.channel = None
        if self.process is not None:
            _kill_group(self.process.pid)
            self.process.wait()
            self.process = None
        for who in (self.helper, self.agent):
            _end(who)
        self.helper = self.agent = None


def _kill_group(leader: int) -> None:
    try:
        os.killpg(leader, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass


def _end(who: Optional[dict]) -> None:
    while procs.alive(who):
        procs.signal_exact(who, signal.SIGKILL)
        time.sleep(0.005)


def plain_settings(attributes: list) -> list:
    """A terminal's settings in a form that JSON can carry."""
    return [*attributes[:6], [list(each) if isinstance(each, bytes) else each for each in attributes[6]]]


def entry_file() -> str:
    """The entry of the runtime files this code belongs to."""
    return os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "run.py")


def interpreter() -> str:
    return sys.executable


def find_program(program: str, env: Mapping[str, str]) -> Optional[str]:
    return shutil.which(program, path=env.get("PATH", os.defpath))


def run_directly(program: str, arguments: list[str], env: Mapping[str, str]) -> int:
    """Become the agent. What comes back is the exit code a shell gives when that is not possible."""
    path = find_program(program, env)
    if path is None:
        print(f"{program}: command not found", file=sys.stderr)
        return 127
    for number in (signal.SIGPIPE, signal.SIGXFSZ):
        signal.signal(number, signal.SIG_DFL)
    try:
        procs.run_program(path, [program, *arguments], env)
    except OSError as exc:
        print(f"{path}: {exc.strerror}", file=sys.stderr)
        return 126 if isinstance(exc, PermissionError) else 127
    return 127


def start(arguments: list[str]) -> int:
    """``start <program> <arguments…>``: held where a session is wanted, else as if this were not here."""
    program, given = arguments[0], arguments[1:]
    env = procs.environ() or dict(os.environ)
    adapter = adapters.by_program(os.path.basename(program))
    path = find_program(program, env)
    if adapter is None or path is None or not adapter.is_session(given):
        return run_directly(program, given, env)
    if not all(os.isatty(handle) for handle in (0, 1)):
        return run_directly(program, given, env)
    here = places.resolve(env)
    if env.get("CFAB_SESSION_ID") and ancestry.held_above(here):
        return run_directly(program, given, env)
    job = {"agent": adapter.name, "program": path, "argv": [program, *adapter.held_argv(given, env)],
           "conversation": adapter.resumes(given), "start_options": adapter.kept_options(given, env)}
    terminal = Terminal()
    try:
        return hold(terminal, here, records.new_id(), job, env)
    except NoProgram:
        pass
    except (CannotStart, live.Taken) as exc:
        print(f"cfab: this session is not held ({exc}); starting {program} directly", file=sys.stderr, flush=True)
    return run_directly(program, given, env)


def hold(terminal: Terminal, here: places.Places, session_id: str, job: dict, env: Mapping[str, str]) -> int:
    """Start a session under a helper and stay as its first window. It raises only when no agent runs."""
    cols, rows, across, down = terminal.size()
    job = {**job, "cols": cols, "rows": rows, "px": [across, down], "settings": plain_settings(terminal.settings)}
    begun = Start(session_id, job, env, interpreter(), entry_file())
    window = None
    try:
        terminal.raw()
        begun.begin()
        window = Window(terminal, _connect(here.socket(session_id)), settings.leave_key(here), lambda: None, begun)
        end = window.run()
    except Exception as exc:
        if running:
            raise
        begun.stop()
        if window is not None:
            terminal.push_back(window.typed_early)
        if isinstance(exc, (CannotStart, live.Taken)):
            raise
        raise CannotStart(type(exc).__name__) from None
    finally:
        terminal.restore()
    return after(end)


def after(end: End) -> int:
    if end.how == "lost":
        print("cfab: the session's helper stopped, and the session with it", file=sys.stderr)
    return end.code


def _connect(path: str) -> socket.socket:
    try:
        return wire.connect(path, START_WAIT)
    except OSError as exc:
        raise CannotStart(f"its helper cannot be reached ({exc.strerror or type(exc).__name__})") from None
