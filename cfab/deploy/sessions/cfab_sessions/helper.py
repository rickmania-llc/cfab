"""The helper: one process that owns one agent's terminal and serves every window on it."""

from __future__ import annotations

import errno
import fcntl
import json
import os
import resource
import select
import signal
import socket
import struct
import termios
import time
from collections import deque
from typing import Callable, Optional

from . import (AFTER_ESCAPE, AGENT_INPUT, AT_AFTER_TYPING, FEATURES, KILL_WAIT, LAST_OUTPUT_WAIT, LIVE_EVERY, LOCK_RETRY,
               LOG_LIMIT, LOOK_EVERY, PASTE_WAIT, PROTO, REDRAW_AFTER, SILENT_TURNS, START_WAIT, WINDOW_GRACE, WINDOW_QUEUE,
               WINDOWS_EVERY, adapters, links, live, places as places_mod, procs, product_version, questions, records, screen, typed, typing_in, wire)
from .helpers import Files, Helpers, is_agent
from .places import CannotStart, NotPrivate, Places
from .requests import Request, Requests
from .status import Status, read_child, read_message, read_report

READ = 65536
STOPPING = "The computer shuts down or you log out, so this session ends."
ENTER = (b"\r", b"\x1b[13u")
FOCUS_IN, FOCUS_OUT = b"\x1b[I", b"\x1b[O"


class Log:
    """Where helpers note their errors: when, which session, what kind and where. Never what a message held."""

    def __init__(self, places: Places, session_id: str) -> None:
        self.path = places.log
        self.session_id = session_id

    def error(self, exc: BaseException) -> None:
        place = "?"
        step = exc.__traceback__
        while step is not None:
            place = f"{os.path.basename(step.tb_frame.f_code.co_filename)}:{step.tb_lineno}"
            step = step.tb_next
        line = f"{records.timestamp()} {self.session_id} {type(exc).__name__} {place}\n".encode()
        try:
            handle = os.open(self.path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
        except OSError:
            return
        with os.fdopen(handle, "r+b") as log:
            fcntl.flock(log, fcntl.LOCK_EX)
            size = log.seek(0, os.SEEK_END)
            if size + len(line) > LOG_LIMIT:
                log.seek(size - LOG_LIMIT // 2)
                kept = log.read().partition(b"\n")[2]
                log.seek(0)
                log.truncate()
                log.write(kept)
            log.write(line)


class Window:
    """One connection: what it is, what waits to be sent to it and what it typed that the agent has not read."""

    def __init__(self, connection: socket.socket, now: float) -> None:
        self.connection = connection
        self.end = wire.HelperEnd(now)
        self.size = (80, 24)
        self.pixels = (0, 0)
        self.any_size = False
        self.is_terminal = False
        # Up to which number it was sent finished lines, so that none is sent to it twice.
        self.told = 0
        self.facts: dict = {}
        self.facts_complete = False
        self.focused = False
        # What it has told of its focus and when it last typed; unlike *focused*, nothing is taken for granted here.
        self.told_focus = False
        self.typed_at: Optional[float] = None
        self.follows = False
        self.live_at: Optional[float] = None
        self.told_live_at = float("-inf")
        self.told_live: Optional[dict] = None
        # The request this connection belongs to: with the one the other ends.
        self.request: Optional[str] = None
        self.parked = False
        self.paused = False
        self.slow = False
        self.shape = screen.CLEAN
        self.input: deque[bytes] = deque()
        self.input_size = 0
        self.closing = False
        self._frames: deque[tuple[bytes, bool, Optional[tuple]]] = deque()
        self._sending = b""
        self.counted = 0
        self.full_since: Optional[float] = None

    @property
    def role(self) -> Optional[str]:
        return self.end.role

    @property
    def shows(self) -> bool:
        return self.role in ("drive", "watch") and not (self.parked or self.paused)

    @property
    def waiting(self) -> bool:
        return bool(self._sending or self._frames)

    def is_attended(self) -> bool:
        """Whether somebody is at this window: it has the focus by its own word, or was typed in just now."""
        return self.role == "drive" and (self.told_focus or self.typed_at is not None)

    def unattend(self) -> None:
        self.told_focus, self.typed_at = False, None

    def fits(self, size: tuple[int, int]) -> bool:
        return self.any_size or (self.size[0] >= size[0] and self.size[1] >= size[1])

    def send(self, frame: bytes, shape: Optional[tuple] = None) -> None:
        self._frames.append((frame, False, shape))

    def show(self, data: bytes, shape: tuple, counted: bool = True) -> None:
        """Queue output in whole frames. A picture is not counted, or a slow window could never get one."""
        for start in range(0, len(data), wire.LARGEST):
            frame = wire.frame("O", data[start:start + wire.LARGEST])
            self._frames.append((frame, counted, shape))
            self.counted += len(frame) if counted else 0
        if self.counted > WINDOW_QUEUE:
            self.slow = True
            self.drop()

    def drop(self) -> None:
        """Forget the output that was not begun; what its terminal has switched on is then known from what was."""
        self._frames = deque(each for each in self._frames if each[0][:1] != b"O")
        self.counted = 0

    def queued_shape(self) -> tuple:
        """What its terminal will have switched on once everything queued has arrived."""
        return next((shape for _frame, _counted, shape in reversed(self._frames) if shape is not None), self.shape)

    def flush(self, now: float) -> None:
        """Send what the connection takes without waiting."""
        while self.waiting:
            if not self._sending:
                self._sending, counted, shape = self._frames.popleft()
                self.shape = self.shape if shape is None else shape
                self.counted -= len(self._sending) if counted else 0
            try:
                sent = self.connection.send(self._sending)
            except (BlockingIOError, InterruptedError):
                break
            self._sending = self._sending[sent:]
        if self.counted < WINDOW_QUEUE // 2:
            self.full_since = None
        elif self.full_since is None:
            self.full_since = now


class Helper:
    def __init__(self, session_id: str, channel: socket.socket) -> None:
        self.id = session_id
        self.channel: Optional[socket.socket] = channel
        self.env = procs.environ() or dict(os.environ)
        self.places = places_mod.resolve(self.env)
        self.log = Log(self.places, session_id)
        self.windows: list[Window] = []
        self.control: Optional[Window] = None
        # Whoever had control comes back to it in reverse order when the others leave.
        self.in_control: list[Window] = []
        # One entry for every piece of input that waits, in the order it came.
        self.waiting_input: deque[Window] = deque()
        self.last_typed: Optional[Window] = None
        self.last_enter: Optional[Window] = None
        self.last_input_at: Optional[str] = None
        self.questions = questions.Queue()
        self.status = Status(time.time())
        self.requests = Requests()
        self.helpers = Helpers()
        self.files = Files()
        self.told_waiting: Optional[float] = None
        # The one answer or reply that is being typed, and who wants to know what became of it.
        self.typing: Optional[typing_in.Typing] = None
        self.typing_for: Optional[Window] = None
        self.escape_due = False
        self.quiet_until: Optional[float] = None
        # Whether the prompt may hold text that nobody sent, by the keys since the user's last message.
        self.is_unsent = False
        self.last_typed_in = ""
        self.claim: Optional[live.Claim] = None
        self.server: Optional[socket.socket] = None
        self.started = False
        self.exit: Optional[tuple[Optional[int], Optional[int]]] = None
        self.stop_cause: Optional[str] = None
        self.stop_started = False
        self.store = records.Records(self.places)
        self.registered = False
        self.kept = False
        self.reopens = False
        self.record_at: Optional[float] = None
        self.ended: Optional[dict] = None
        self.earlier: list[str] = []
        self.kill_at: Optional[float] = None
        self.group_until: Optional[float] = None
        self.finish_at: Optional[float] = None
        self.nudge_at: Optional[float] = None
        self.tell_windows_at: Optional[float] = None
        self.told_windows_at = float("-inf")
        self.told_windows: Optional[dict] = None
        self.recorded_open = -1
        self.at = False
        self.answers = b""
        self.writing = b""
        self.paster: Optional[Window] = None
        self.paste_until = 0.0
        self.agent_focus = True
        self.start_until = time.monotonic() + 2 * START_WAIT
        self._masks: dict[int, int] = {}
        self._poll = select.poll()

    def prepare(self, job: dict) -> None:
        """Everything that can fail before the agent runs. Nothing here starts it."""
        places_mod.prepare(self.places)
        path = places_mod.check_socket_path(self.places.socket(self.id))
        self.job = job
        self.adapter = adapters.by_name(job["agent"])
        self.requests.is_about = self.adapter.is_about if self.adapter.is_typed else None
        if self.adapter is None:
            raise CannotStart("this agent is not known here")
        live.sweep(self.places)
        self.store.settle()
        self.conversation: Optional[str] = job.get("conversation")
        self.reopens = bool(job.get("reopens"))
        # Turns that began before any hook arrived; None once one has, or when this start has none.
        self.unheard_turns: Optional[int] = 0 if self.adapter.reports_hooks(job["argv"][1:]) else None
        self.size = (job["cols"], job["rows"])
        self.pixels = tuple(job["px"])
        self.scanner = screen.Scanner(*self.size, self.pixels)
        self.folder = os.getcwd()
        if self.conversation:
            self.claim = live.Claim(self.places, self.adapter.name, self.conversation, self.id)
        self._open_terminal(job["settings"])
        self._fork_agent()
        # The agent keeps the limit it was given: it was forked before this one is lowered.
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
        os.chdir("/")
        me = procs.identity(os.getpid())
        assert me is not None
        self.agent = {"name": self.adapter.name, **(procs.identity(self.agent_pid) or {})}
        self.facts = {"pid": me["pid"], "start": me["start"], "version": product_version(), "proto": PROTO,
                      "socket": path}
        self.started_at = records.timestamp()
        self._write_live()
        self.server = wire.listen(path)

    def _open_terminal(self, settings: list) -> None:
        if os.getsid(0) != os.getpid():
            os.setsid()
        self.master, self.slave = os.openpty()
        fcntl.ioctl(self.slave, termios.TIOCSCTTY, 0)
        control = [bytes(each) if isinstance(each, list) else each for each in settings[6]]
        termios.tcsetattr(self.slave, termios.TCSANOW, [*settings[:6], control])
        self._set_size(*self.size)
        os.set_blocking(self.master, False)

    def _set_size(self, cols: int, rows: int) -> None:
        fcntl.ioctl(self.master, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, *self.pixels))

    def _fork_agent(self) -> None:
        """Fork the process the agent will be. It waits for the first window and ends if none comes."""
        go_read, self.go = os.pipe()
        self.outcome, outcome_write = os.pipe()
        # Handing the terminal to the agent would stop this process otherwise, as it is not in the front group then.
        signal.signal(signal.SIGTTOU, signal.SIG_IGN)
        self.agent_pid = os.fork()
        if self.agent_pid == 0:
            try:
                os.close(self.go)
                self._become_agent(go_read, outcome_write)
            finally:
                os._exit(127)
        os.close(go_read)
        os.close(outcome_write)
        try:
            os.setpgid(self.agent_pid, self.agent_pid)
        except OSError:
            pass

    def _become_agent(self, go: int, outcome: int) -> None:
        os.setpgid(0, 0)
        if os.read(go, 1) != b"g":
            return
        try:
            os.tcsetpgrp(self.slave, os.getpid())
            for target in (0, 1, 2):
                os.dup2(self.slave, target)
            os.closerange(3, outcome)
            os.closerange(outcome + 1, 65536)
            for number in (signal.SIGPIPE, signal.SIGXFSZ, signal.SIGTTOU):
                signal.signal(number, signal.SIG_DFL)
            env = {**self.env, **self.job.get("env", {}), "CFAB_SESSION_ID": self.id}
            procs.run_program(self.job["program"], self.job["argv"], env)
        except OSError as exc:
            os.write(outcome, str(exc.errno).encode())

    def _write_live(self) -> None:
        live.write_live(self.places, self._live_facts())

    def _live_facts(self) -> dict:
        return live.make_live(
            self.id, self.agent, self.facts, self.folder, state_dir=self.places.state,
            store=places_mod.store_path(self.env), start_options=self.job.get("start_options"),
            started_at=self.started_at, conversation=self.conversation)

    def say(self, word: str, **more: object) -> None:
        """Tell the launcher how far the start is."""
        if self.channel is None:
            return
        try:
            self.channel.sendall((json.dumps({"say": word, **more}) + "\n").encode())
        except OSError:
            pass

    def run(self) -> None:
        for number in (signal.SIGTERM, signal.SIGHUP, signal.SIGCHLD):
            signal.signal(number, lambda *_: None)
        for number in (signal.SIGINT, signal.SIGQUIT, signal.SIGTSTP, signal.SIGTTIN):
            signal.signal(number, signal.SIG_IGN)
        self.wake, wake_write = os.pipe()
        os.set_blocking(self.wake, False)
        os.set_blocking(wake_write, False)
        signal.set_wakeup_fd(wake_write, warn_on_full_buffer=False)
        self.say("ready", helper=procs.identity(os.getpid()), agent=self.agent)
        while not self._finished():
            self._turn()

    def _finished(self) -> bool:
        if self.exit is None:
            return self.agent_pid == 0
        if time.monotonic() >= (self.finish_at or 0):
            return True
        return self.record_at is None and not any(window.waiting for window in self.windows)

    def _turn(self) -> None:
        self._watch()
        for number, happened in self._poll.poll(self._timeout()):
            self._handle(number, happened)
        now = time.monotonic()
        self._timers(now)
        self._feed_agent()
        for window in list(self.windows):
            self._guard(window, lambda each: each.flush(now))
            if window.slow and not window.waiting and self.exit is None:
                window.slow = False
                self._guard(window, self._refresh)
                self._guard(window, lambda each: each.flush(now))
            if window.closing and not window.waiting:
                self._close(window)

    def _guard(self, window: Window, action: Callable[[Window], object]) -> None:
        """An error that concerns one window ends that window and nothing else."""
        try:
            action(window)
        except ConnectionError:
            self._read_rest(window)
            self._close(window)
        except Exception as exc:  # noqa: BLE001
            self.log.error(exc)
            self._close(window)

    def _watch(self) -> None:
        """Say which files to wait for. One that is not wanted now is still told when it breaks."""
        wanted = {self.wake: select.POLLIN}
        if self.server is not None:
            wanted[self.server.fileno()] = select.POLLIN
        if self.channel is not None:
            wanted[self.channel.fileno()] = select.POLLIN
        if self.outcome >= 0:
            wanted[self.outcome] = select.POLLIN
        if self.exit is None:
            now = time.monotonic()
            to_write = self.writing or self._next_input_ready()
            wanted[self.master] = (0 if self._all_full(now) else select.POLLIN) | (select.POLLOUT if to_write else 0)
        for window in self.windows:
            reads = 0 if window.closing or window.input_size >= AGENT_INPUT else select.POLLIN
            wanted[window.connection.fileno()] = reads | (select.POLLOUT if window.waiting else 0)
        for number in set(self._masks) - set(wanted):
            self._poll.unregister(number)
        for number, mask in wanted.items():
            if self._masks.get(number) != mask:
                self._poll.register(number, mask)
        self._masks = wanted

    def _all_full(self, now: float) -> bool:
        """One full window is no reason to let the agent wait, unless nobody else shows what it says."""
        shown = [window for window in self.windows if window.shows and not window.slow]
        return bool(shown) and all(window.full_since is not None and now < window.full_since + WINDOW_GRACE
                                   for window in shown)

    def _deadlines(self) -> list[float]:
        ends: list[Optional[float]] = [self.record_at, self.kill_at, self.finish_at, self.nudge_at,
                                       self.tell_windows_at, self.questions.deadline()]
        ends += [window.end.deadline for window in self.windows if window.role is None]
        ends += [window.full_since + WINDOW_GRACE for window in self.windows
                 if window.full_since is not None and time.monotonic() < window.full_since + WINDOW_GRACE]
        ends += [window.live_at for window in self.windows]
        ends += [window.typed_at + AT_AFTER_TYPING for window in self.windows if window.typed_at is not None]
        if self.typing is not None:
            ends.append(self.typing.deadline)
        if self.quiet_until is not None and time.monotonic() < self.quiet_until:
            ends.append(self.quiet_until)
        if self.paster is not None:
            ends.append(self.paste_until)
        if not self.started:
            ends.append(self.start_until)
        settles = self.status.deadline()
        ends += [time.monotonic() + each - time.time() for each in (settles, self.requests.deadline())
                 if each is not None]
        return [end for end in ends if end is not None]

    def _timeout(self) -> Optional[float]:
        ends = self._deadlines()
        return max(0.0, (min(ends) - time.monotonic()) * 1000 + 0.5) if ends else None

    def _timers(self, now: float) -> None:
        self.questions.tick(now)
        self._settle_questions()
        if self.status.tick(time.time()):
            self._status_changed()
        if self.requests.tick(time.time()):
            self._let_go([])
        if self.kill_at is not None and now >= self.kill_at:
            self.kill_at = None
            self._signal_agent(signal.SIGKILL)
        if self.nudge_at is not None and now >= self.nudge_at:
            self.nudge_at = None
            self._set_size(*self.size)
        if self.tell_windows_at is not None and now >= self.tell_windows_at:
            self._tell_windows(now)
        if self.paster is not None and now >= self.paste_until:
            self.paster = None
        if self.record_at is not None and now >= self.record_at:
            self._write_record(now)
        self._type_on()
        self._attendance_changed()
        self._tell_live(now)
        for window in list(self.windows):
            if window.role is None and window.end.late(now):
                self._close(window)
        if not self.started and now >= self.start_until:
            self._give_up()

    def _give_up(self) -> None:
        """End without an agent: nobody came for it, or it could not be started."""
        os.close(self.go) if self.go >= 0 else None
        self.go = -1
        self.agent_pid = 0

    def _handle(self, number: int, happened: int) -> None:
        if number == self.wake:
            self._signals()
        elif self.server is not None and number == self.server.fileno():
            self._accept()
        elif self.channel is not None and number == self.channel.fileno():
            self._channel_ready()
        elif number == self.outcome:
            self._agent_started()
        elif number == self.master:
            if happened & (select.POLLIN | select.POLLHUP | select.POLLERR):
                self._read_agent()
        else:
            window = next((each for each in self.windows if each.connection.fileno() == number), None)
            if window is not None and happened & ~select.POLLOUT:
                self._guard(window, self._read_window)

    def _channel_ready(self) -> None:
        """The launcher says nothing more; what can be read is its end."""
        try:
            ended = self.channel.recv(100) == b""  # type: ignore[union-attr]
        except (BlockingIOError, InterruptedError):
            return
        except OSError:
            ended = True
        if ended:
            self._drop_channel()
            if not self.started and self.go >= 0:
                self._give_up()

    def _drop_channel(self) -> None:
        if self.channel is not None:
            self.channel.close()
            self.channel = None

    def _agent_started(self) -> None:
        """The other end of this pipe closes when the agent's program has replaced the waiting process."""
        failure = os.read(self.outcome, 100)
        os.close(self.outcome)
        self.outcome = -1
        if self.agent_pid == 0:
            return
        if failure or self.go >= 0:
            why = os.strerror(int(failure)) if failure else "it was stopped before that"
            self.say("failed", reason=f"{self.job['argv'][0]} cannot be started ({why})", program=True)
            self.agent_pid = 0
            return
        self.started = True
        live.write_index(self.places, self.agent, self.id)
        self._first_record()
        self.say("started")
        self._drop_channel()
        # A window may have left, or closed, while there was no session yet that this could mean anything for.
        if self.kept:
            self._register()
        if self._windows_open() == 0:
            self._last_window_closed()

    def _signals(self) -> None:
        try:
            numbers = os.read(self.wake, 100)
        except (BlockingIOError, InterruptedError):
            return
        if signal.SIGCHLD in numbers:
            self._agent_changed()
        if signal.SIGTERM in numbers or signal.SIGHUP in numbers:
            self._told_to_stop()

    def _told_to_stop(self) -> None:
        """The computer shuts down or the user logs out."""
        if not self.started:
            self._give_up()
            return
        if self.stop_cause is None:
            self.stop_cause = "computer_stopped"
            # Written at once: a computer that shuts down may not wait for the agent.
            self._note_end()
            for window in self.windows:
                if window.role in ("drive", "watch"):
                    window.send(wire.message("notice", "helper", text=STOPPING))
        self._ask_to_stop(signal.SIGTERM)

    def _ask_to_stop(self, number: int) -> None:
        if self.exit is None and not self.stop_started:
            self.stop_started = True
            self.kill_at = time.monotonic() + KILL_WAIT
            if number == signal.SIGTERM and self.agent_pid > 0:
                self.adapter.ask_to_stop(self.agent_pid)
                return
            # A closing terminal reaches everything in it.
            for each in (number, signal.SIGCONT):
                self._signal_agent(each)

    def _signal_agent(self, number: int) -> None:
        if self.agent_pid > 0 and self.exit is None:
            try:
                os.killpg(self.agent_pid, number)
            except (ProcessLookupError, PermissionError):
                pass

    def _agent_changed(self) -> None:
        while self.agent_pid > 0 and self.exit is None:
            change = os.waitid(os.P_PID, self.agent_pid, os.WEXITED | os.WSTOPPED | os.WNOHANG | os.WNOWAIT)
            if change is None:
                return
            if change.si_code == os.CLD_STOPPED:
                os.waitid(os.P_PID, self.agent_pid, os.WSTOPPED | os.WNOHANG)
                if change.si_status == signal.SIGTSTP:
                    self._agent_suspended()
                continue
            if self.outcome >= 0:
                # One that ends at once has run all the same, and must not be started a second time.
                self._agent_started()
                if self.agent_pid == 0:
                    return
            if self.kill_at is None:
                os.waitpid(self.agent_pid, 0)
            else:
                # Not collected yet: while it is there, the number of its group can belong to nobody else.
                self.group_until = self.kill_at
            ended = change.si_code == os.CLD_EXITED
            self._agent_ended(change.si_status if ended else None, None if ended else change.si_status)

    def _agent_suspended(self) -> None:
        """Only the window that typed last goes to the background. The session goes on for the others."""
        self._signal_agent(signal.SIGCONT)
        window = self.last_typed or self.control
        if window is not None:
            window.paused = True
            window.unattend()
            window.send(wire.message("suspend", "helper"), screen.CLEAN)

    def _agent_ended(self, code: Optional[int], number: Optional[int]) -> None:
        self._drain()
        self.helpers.clear()
        self.exit = (code, number)
        self.kill_at = self.nudge_at = None
        self.finish_at = time.monotonic() + LAST_OUTPUT_WAIT
        if not self.started:
            return
        self._note_end()
        name = signal.Signals(number).name if number else None
        for window in self.windows:
            if window.role in ("drive", "watch"):
                window.send(wire.message("exit", "helper", code=code, signal=name, how=self.how()[0]))

    def how(self) -> tuple[str, str]:
        """How the session ended, and why, in the record's words."""
        code, number = self.exit or (None, None)
        if self.stop_cause == "end":
            return "ended", "end"
        if self.stop_cause:
            return "unexpected", self.stop_cause
        if number or self.adapter.stopped_by_request(code):
            return "unexpected", "signal"
        return ("ended", "exit") if code == 0 else ("unexpected", "crash")

    def _note_end(self) -> None:
        code, number = self.exit or (None, None)
        how, cause = self.how()
        if cause == "signal" and number is None:
            # The agent caught the signal and left in good order, with an exit code that says so.
            number = signal.SIGTERM
        self.ended = {"how": how, "cause": cause, "exit_code": code,
                      "signal": signal.Signals(number).name if number else None}
        self._record_due()

    def _first_record(self) -> None:
        """What a start already knows of its record. It is written only now, so a start that fails changes nothing."""
        known = self.job.get("register")
        if known:
            record = records.from_live(self._live_facts())
            records.set_type(record, known["type"])
            if known.get("link"):
                links.place(record, known["link"], "command")
            try:
                self.store.create(record)
            except (records.Exists, OSError) as exc:
                self.log.error(exc)
        if known or self.reopens:
            self._record_due()
            self._write_record(time.monotonic())

    def _record_due(self) -> None:
        """Have the helper's own facts written on this turn, when there is a record to write them in."""
        if not self.started:
            return
        if not self.registered:
            self.registered = self.store.exists(self.id)
        if self.registered:
            self.record_at = time.monotonic()

    def _write_record(self, now: float) -> None:
        """Try to write what is newest now. A record in use is tried again soon; the loop never waits for it."""
        self.record_at = None
        try:
            self.store.update(self.id, self._put_facts)
        except records.Busy:
            self.record_at = now + LOCK_RETRY
        except Exception as exc:  # noqa: BLE001 - whatever is wrong with a file, the agent goes on
            self.log.error(exc)

    def _put_facts(self, record: dict) -> bool:
        """Change the helper's own fields; False when all of them say that already."""
        before = {key: record.get(key) for key in ("status", "connection", "helper", "windows", "agent", "ended")}
        changed = [records.set_conversation(record, each) for each in (*self.earlier, self.conversation)
                   if each and (each == self.conversation or not self._knows(record, each))]
        given = self.adapter.given_names()
        if self.conversation in given:
            changed.append(records.set_given_name(record, given[self.conversation]))
        if self.reopens:
            record["earlier_runs"] = [*(record.get("earlier_runs") or []),
                                      {"started_at": record.get("started_at"), "ended": record.get("ended")}]
            record["started_at"] = self.started_at
            self.reopens, before["ended"] = False, None
            changed.append(True)
        record.update(agent=self.agent, helper=self.facts, connection="held", ended=None,
                      status=self._status_shown(), windows={**(record.get("windows") or {}),
                                                               "open": self._windows_open()})
        if self.ended is not None:
            # Whoever ended the session in this helper's place has said so, and its own view is then the wrong one.
            asked = {"how": "ended", "cause": "end"} if (before["ended"] or {}).get("cause") == "end" else {}
            records.mark_ended(record, **{**self.ended, **asked})
            if before["ended"]:
                record["ended"]["at"] = record["status"]["since"] = before["ended"]["at"]
        return any(changed) or any(record[key] != value for key, value in before.items())

    @staticmethod
    def _knows(record: dict, conversation: str) -> bool:
        found = record.get("conversation") or {}
        return conversation == found.get("id") or conversation in (found.get("earlier") or [])

    def _change_conversation(self, conversation: str) -> None:
        """Follow the agent to another conversation, and hold that one instead, unless another session does."""
        if self.conversation:
            self.earlier.append(self.conversation)
        self.conversation = conversation
        old, self.claim = self.claim, None
        if old is not None:
            old.release()
        try:
            self.claim = live.Claim(self.places, self.adapter.name, conversation, self.id)
        except (live.Taken, OSError):
            pass
        self._write_live()
        self._record_due()

    def _drain(self) -> None:
        """The agent's last output; a child it left behind may go on writing, so not without end."""
        for _ in range(1024):
            if not self._read_agent():
                break
        self._deliver(self.scanner.finish())

    def _read_agent(self) -> bool:
        try:
            data = os.read(self.master, READ)
        except (BlockingIOError, InterruptedError):
            return False
        except OSError as exc:
            if exc.errno != errno.EIO:
                raise
            return False
        self._deliver(self.scanner.feed(data))
        return bool(data)

    def _deliver(self, events: list[screen.Event]) -> None:
        shown = False
        for event in events:
            if event.kind == "ask":
                self.questions.ask(event.question, time.monotonic())  # type: ignore[arg-type]
            elif event.kind == "control":
                if self.control is not None and self.control.shows and not self.control.slow:
                    self.control.show(event.data, event.shape)
            elif event.kind == "report":
                before, body = self.status.current, screen.report_body(event.data)
                if self.status.report(body, time.time()):
                    self._count_turn(before)
                    self._status_changed()
                if (told := read_report(body)) is not None:
                    self._let_go(self.requests.reported(self.status.current["state"], time.time(), read_message(body),
                                                        told[2]))
                    if self.status.current["state"] == "idle":
                        self.helpers.clear()
                self._child_told(read_child(body))
                self._show(event, reports=True)
            else:
                shown = True
                self._show(event)
        if shown and self.status.output(time.time()):
            self._status_changed()
        self._settle_questions()
        self._type_on()

    def _show(self, event: screen.Event, reports: bool = False) -> None:
        for window in self.windows:
            if window.shows and not window.slow and (not reports or window.facts.get("status")):
                window.show(event.data, event.shape)

    def _settle_questions(self) -> None:
        self.answers += self.questions.take_answers()
        for question in self.questions.take_questions():
            if self.control is not None:
                self.control.send(wire.message("ask", "helper", kind=question.kind,
                                               text=question.text.decode("latin-1")))

    def _status_changed(self) -> None:
        for window in self.windows:
            if window.role in ("drive", "watch"):
                window.send(wire.message("status", "helper", status=self._status_shown()))
        self._record_due()
        self._live_changed()

    def _status_shown(self) -> dict:
        """The status for others. A hook that is held keeps a waiting out of the agent's own reports."""
        since = self.requests.waiting_since()
        if since is None or self.status.current["state"] == "waiting":
            return self.status.as_record()
        return {"state": "waiting", "kind": "permission", "report": "blocked", "source": "agent",
                "since": records.timestamp(since)}

    def _live(self) -> dict:
        """All a follower is told, the whole of it each time."""
        asked, agents = ([{**each, "since": records.timestamp(each["since"])} for each in listed]
                         for listed in (self.requests.shown(), self.helpers.listed()))
        return {"status": self._status_shown(), "requests": asked, "agents": agents, "at": self.at,
                "last_input_at": self.last_input_at}

    def _child_told(self, child: Optional[tuple[str, Optional[str]]]) -> None:
        if child is not None and child[1] is not None:
            self.helpers.titled(*child)
            self._live_changed()

    def _live_changed(self) -> None:
        for window in self.windows:
            if window.follows and window.live_at is None:
                window.live_at = window.told_live_at + LIVE_EVERY

    def _tell_live(self, now: float) -> None:
        due = [window for window in self.windows if window.live_at is not None and now >= window.live_at]
        state = self._live() if due else {}
        for window in due:
            window.live_at = None
            if state != window.told_live:
                window.told_live, window.told_live_at = state, now
                window.send(wire.message("live", "helper", **state))

    def _attendance_changed(self) -> None:
        """Work out again whether somebody is at the session; time alone can change that."""
        now = time.monotonic()
        for window in self.windows:
            if window.typed_at is not None and now >= window.typed_at + AT_AFTER_TYPING:
                window.typed_at = None
        at = any(window.is_attended() for window in self.windows)
        if at != self.at:
            self.at = at
            self._may_hold()

    def _may_hold(self) -> None:
        followed = any(window.follows for window in self.windows)
        self._let_go(self.requests.may_hold(followed, self.at, time.time()))

    def _count_turn(self, before: dict) -> None:
        """An agent that works again after it was idle began a turn; an answered question goes on with the old one."""
        went_on = before["source"] == "agent" and before["state"] != "idle"
        if self.unheard_turns is None or went_on or self.status.current["state"] != "working":
            return
        self.unheard_turns += 1
        if self.unheard_turns == SILENT_TURNS:
            try:
                live.note_silence(self.places, self.adapter.name, self.id, records.timestamp())
            except OSError as exc:
                self.log.error(exc)

    def _windows_open(self) -> int:
        return sum(window.role in ("drive", "watch") for window in self.windows)

    def _windows_fact(self) -> dict:
        return {"open": self._windows_open(), "last_input_at": self.last_input_at}

    def _windows_changed(self) -> None:
        if self.registered and self._windows_open() != self.recorded_open:
            self.recorded_open = self._windows_open()
            self._record_due()
        if self.tell_windows_at is None and self._windows_fact() != self.told_windows:
            self.tell_windows_at = max(time.monotonic(), self.told_windows_at + WINDOWS_EVERY)

    def _tell_windows(self, now: float) -> None:
        self.tell_windows_at, self.told_windows_at, self.told_windows = None, now, self._windows_fact()
        for window in self.windows:
            if window.role in ("drive", "watch"):
                window.send(wire.message("windows", "helper", **self.told_windows))

    def _next_input_ready(self) -> bool:
        return not self._is_quiet() and bool((self.answers or self.escape_due) and self.paster is None or self._typist())

    def _typist(self) -> Optional[Window]:
        """Whose input is next. A paste is finished before anybody else's input goes in."""
        if self.paster is not None:
            return self.paster if self.paster.input else None
        return self.waiting_input[0] if self.waiting_input else None

    def _feed_agent(self) -> None:
        if self.exit is not None:
            return
        while True:
            if not self.writing:
                self.writing = self._next_input()
                if not self.writing:
                    return
            try:
                self.writing = self.writing[os.write(self.master, self.writing):]
            except (BlockingIOError, InterruptedError):
                return
            except OSError as exc:
                if exc.errno != errno.EIO:
                    raise
                self.writing = b""
                return

    def _is_quiet(self) -> bool:
        return self.quiet_until is not None and time.monotonic() < self.quiet_until

    def _next_input(self) -> bytes:
        if self._is_quiet():
            return b""
        if self.escape_due and self.paster is None:
            if self.answers:
                answers, self.answers = self.answers, b""
                return answers
            self.escape_due, self.quiet_until = False, time.monotonic() + AFTER_ESCAPE
            return typing_in.ESCAPE
        if self.answers and self.paster is None:
            answers, self.answers = self.answers, b""
            return answers
        window = self._typist()
        if window is None:
            return b""
        data = window.input.popleft()
        self.waiting_input.remove(window)
        window.input_size -= len(data)
        begun, ended = data.rfind(typed.PASTE_START), data.rfind(typed.PASTE_END)
        if begun > ended:
            self.paster = window
        elif ended >= 0:
            self.paster = None
        if self.paster is not None:
            self.paste_until = time.monotonic() + PASTE_WAIT
        return data

    def _accept(self) -> None:
        connection = wire.accept(self.server)  # type: ignore[arg-type]
        if connection is not None:
            self.windows.append(Window(connection, time.monotonic()))

    def _read_window(self, window: Window) -> None:
        room = READ if window.role is None else max(1, min(READ, AGENT_INPUT - window.input_size))
        try:
            data = window.connection.recv(room)
        except (BlockingIOError, InterruptedError):
            return
        if not data:
            self._close(window)
            return
        self._take(window, data)

    def _read_rest(self, window: Window) -> None:
        """A window that is gone may have typed something first; writing to it fails before that is read."""
        try:
            while window in self.windows and window.input_size < AGENT_INPUT and (data := window.connection.recv(READ)):
                self._take(window, data)
        except OSError:
            pass
        except Exception as exc:  # noqa: BLE001
            self.log.error(exc)

    def _take(self, window: Window, data: bytes) -> None:
        for kind, item in window.end.feed(data, time.monotonic()):
            if window not in self.windows:
                return
            if kind == "hello":
                self._attach(window, item)  # type: ignore[arg-type]
            elif kind == "J":
                self._message(window, item)  # type: ignore[arg-type]
            else:
                self._bytes(window, kind, item)  # type: ignore[arg-type]
        if window.end.closed:
            if window.end.refusal:
                window.send(window.end.refusal)
                window.closing = True
            else:
                self._close(window)

    def _bytes(self, window: Window, kind: str, data: bytes) -> None:
        if window.role == "drive" and kind == "P" and data in (FOCUS_IN, FOCUS_OUT):
            self._window_focus(window, {"focus": data == FOCUS_IN})
            return
        if window.role != "drive" or not data:
            return
        if kind == "K":
            self._take_control(window)
            self.last_typed = window
            if any(each in data for each in ENTER):
                self.last_enter = window
            self._was_typed(data)
            self.last_input_at = records.timestamp()
            window.typed_at = time.monotonic()
            self._windows_changed()
            self._live_changed()
            self._queue_input(window, data)
        elif window is self.control:
            if kind == "A":
                self.questions.reply(data, time.monotonic())
                self._settle_questions()
            elif questions.REPLIES["scheme"].fullmatch(data) is None or questions.wanted_by(self.scanner.modes, data):
                self._queue_input(window, data)

    def _queue_input(self, window: Window, data: bytes) -> None:
        window.input.append(data)
        window.input_size += len(data)
        self.waiting_input.append(window)

    def _attach(self, window: Window, hello: dict) -> None:
        if window.role == "control":
            window.send(self._welcome(window))
            return
        window.size, window.pixels = wire.size_of(hello), tuple(hello["px"])  # type: ignore[assignment]
        window.any_size = hello["any_size"]
        window.is_terminal = hello.get("client") == "terminal"
        window.facts = questions.clean_facts(hello["facts"])
        first = self.go >= 0
        window.send(self._welcome(window))
        self._windows_changed()
        if first:
            self.size = (0, 0) if window.role == "drive" else self.size
            if window.role == "drive":
                window.focused = True
                self._take_control(window)
            os.write(self.go, b"g")
            os.close(self.go)
            self.go = -1
            return
        if window.role == "drive":
            window.focused = True
            self._focus_changed()
            # The size comes first: the history is then made for the size that stays.
            drawn = self._take_control(window, attaching=True)
            if hello["history"]:
                # A view of the app is empty and has the session's size. A terminal has its own, and a row with its command.
                size, above = (window.size, 1) if window.is_terminal else (self.size, 0)
                window.show(screen.pushed_up(self.scanner.history(), size, above), screen.CLEAN, counted=False)
            window.told = self.scanner.page.finished
            self._refresh(window, drawn)
        elif window.fits(self.size):
            self._refresh(window)
        else:
            self._park(window)

    def _welcome(self, window: Window) -> bytes:
        return window.end.welcome(FEATURES, session=self.id, agent=self.adapter.name, version=self.facts["version"],
                                  cols=self.size[0], rows=self.size[1], registered=self.registered,
                                  status=self._status_shown())

    def _take_control(self, window: Window, attaching: bool = False) -> bool:
        """Give a window control: its terminal answers from now on. Says whether the session's size changed."""
        now = time.monotonic()
        if window is not self.control:
            self.control = window
            self.in_control = [each for each in self.in_control if each is not window] + [window]
            self.questions.set_window(True, now)
            self.questions.set_facts(window.facts, window.facts_complete, now)
            self._settle_questions()
        return self._fit(window if attaching else None)

    def _smallest(self) -> tuple[int, int]:
        """The largest size that every window can show. One that only watches is no reason to draw less."""
        sizes = [window.size for window in self.windows if window.role == "drive" and not window.any_size]
        cols, rows = zip(*(sizes or [self.control.size]))  # type: ignore[union-attr]
        return min(cols), min(rows)

    def _fit(self, attaching: Optional[Window] = None, changed: Optional[Window] = None) -> bool:
        """Give the session the size its windows allow; whether that is a new one. *changed* has a new size itself."""
        if self.control is None or self.exit is not None:
            return False
        size, own = self._smallest(), self.control.size
        pixels = (self.control.pixels[0] * size[0] // own[0], self.control.pixels[1] * size[1] // own[1])
        # Only the size of a cell counts: the rest differs between windows, and typing in turns would redraw each time.
        cells = [(across // size[0], down // size[1]) for across, down in (pixels, self.pixels)]
        if size == self.size and (pixels == (0, 0) or cells[0] == cells[1]):
            return False
        self._resize(size, pixels, attaching, changed)
        return True

    def _resize(self, size: tuple[int, int], pixels: tuple[int, int], attaching: Optional[Window] = None,
                changed: Optional[Window] = None) -> None:
        old_rows, finished = self.size[1], self.scanner.page.finished
        self.size, self.pixels, self.nudge_at = size, pixels, None
        self.scanner.resize(*size, pixels)
        self.status.redraw_asked(time.time())
        self._set_size(*size)
        for window in self.windows:
            if window.role not in ("drive", "watch"):
                continue
            window.send(wire.message("size", "helper", cols=size[0], rows=size[1]))
            if window is not attaching:
                if window is not changed:
                    self._push_lines(window, finished - max(0, window.size[1] - old_rows))
                self._check_fit(window, drawn=True)

    def _note_growth(self, window: Window, old_rows: int) -> None:
        """A terminal with its cursor on its last row takes earlier lines back into the picture when it grows."""
        page, spare = self.scanner.page, old_rows - self.size[1]
        if window.size[1] <= old_rows or spare < 0 or self.scanner.modes.second or page.y != page.rows - 1:
            return
        if page.finished - window.told >= spare:
            window.told = min(window.told, max(0, page.finished - (window.size[1] - self.size[1])))

    def _push_lines(self, window: Window, since: int) -> None:
        """Give a terminal that stays open the lines that a redraw would cost it."""
        if window.role != "drive" or not window.is_terminal or window.any_size or not window.shows or window.slow:
            return
        if self.scanner.modes.second or not window.fits(self.size):
            return
        lines = self.scanner.page.lines(max(window.told, since))
        window.told = self.scanner.page.finished
        if lines:
            block = b"\x1b7\x1b[r\x1b[H\x1b[J\x1b[m" + screen.pushed_up(lines, window.size) + b"\x1b[H\x1b8"
            window.show(block, self.scanner.modes.shape(), counted=False)

    def _check_fit(self, window: Window, drawn: bool = False) -> None:
        fits = window.fits(self.size)
        if window.parked and fits:
            window.parked = False
            window.send(wire.message("unparked", "helper"))
            self._refresh(window, drawn)
        elif not fits:
            self._park(window)

    def _park(self, window: Window) -> None:
        window.parked = True
        window.send(wire.message("parked", "helper", cols=self.size[0], rows=self.size[1]), screen.CLEAN)

    def _refresh(self, window: Window, drawn: bool = False) -> None:
        """A complete picture: the modes, then a redraw by the agent. *drawn*: a new size already asks for it."""
        if window.parked or window.paused:
            return
        modes = self.scanner.modes
        picture = screen.undo_shape(window.queued_shape()) + screen.RESET + b"\x1b[r" + modes.restore()
        window.show(picture, modes.shape(), counted=False)
        if drawn or self.exit is not None:
            return
        # Every window gets the redraw, and it covers what a terminal higher than the session still shows above it.
        for each in [window] if self.nudge_at is not None else self.windows:
            self._push_lines(each, self.scanner.page.finished - max(0, each.size[1] - self.size[1]))
        if self.nudge_at is None:
            # The agents redraw only when the size changes, so it changes for a moment.
            cols, rows = self.size
            self.status.redraw_asked(time.time())
            self._set_size(cols, rows - 1 if rows > 1 else rows + 1)
            self.nudge_at = time.monotonic() + REDRAW_AFTER

    def _focus_changed(self) -> None:
        focused = any(window.focused for window in self.windows)
        if focused != self.agent_focus:
            self.agent_focus = focused
            if self.scanner.modes.is_on(1004):
                self.answers += FOCUS_IN if focused else FOCUS_OUT

    def _message(self, window: Window, message: dict) -> None:
        name = message["t"]
        if window.role == "control":
            handler = getattr(self, "_control_" + name, None)
        elif name in ("size", "facts", "focus", "pause", "resume", "take_control", "leave"):
            handler = getattr(self, "_window_" + name)
        else:
            handler = None
        if handler is not None:
            handler(window, message)

    def _window_size(self, window: Window, message: dict) -> None:
        size = wire.size_of(message)
        if size is None:
            return
        changed = size != window.size
        rows = window.size[1]
        window.size, window.pixels = size, wire.pixels_of(message)
        if self._fit(changed=window if changed else None) or window.paused:
            return
        if window.parked or not window.fits(self.size):
            self._check_fit(window)
        elif changed and not window.any_size:
            # The terminal has moved what it showed, and nobody told the agent.
            self._note_growth(window, rows)
            self._refresh(window)

    def _window_facts(self, window: Window, message: dict) -> None:
        window.facts.update(questions.clean_facts(message.get("facts")))
        window.facts_complete = window.facts_complete or message.get("complete") is True
        if window is self.control:
            self.questions.set_facts(window.facts, window.facts_complete, time.monotonic())
            self._settle_questions()

    def _window_focus(self, window: Window, message: dict) -> None:
        window.focused = window.told_focus = message.get("focus") is True
        self._focus_changed()

    def _window_pause(self, window: Window, _message: dict) -> None:
        """The window has put its terminal back, and the output on its way to it goes nowhere."""
        window.paused = True
        window.unattend()
        window.drop()
        window.shape = screen.CLEAN

    def _window_resume(self, window: Window, _message: dict) -> None:
        """The size tells the window where the output it must not show ends."""
        window.paused = False
        window.send(wire.message("size", "helper", cols=self.size[0], rows=self.size[1]))
        if window is not self.control and not window.fits(self.size):
            self._park(window)
            return
        if window.parked:
            # It was told so before or while something else was on its screen, and still believes it.
            window.parked = False
            window.send(wire.message("unparked", "helper"))
        self._refresh(window)

    def _window_take_control(self, window: Window, _message: dict) -> None:
        if window.role == "drive":
            self._take_control(window)

    def _window_leave(self, window: Window, _message: dict) -> None:
        """Who leaves a session running wants to find it again, so it needs a record from here on."""
        self._register()
        self.kept = True
        self._close(window)

    def _register(self) -> None:
        if self.started and not self.store.exists(self.id):
            try:
                self.store.create(records.from_live(self._live_facts()))
            except records.Exists:
                pass
            except OSError as exc:
                self.log.error(exc)
        self._record_due()

    def _control_event(self, _window: Window, message: dict) -> None:
        self.unheard_turns = None
        live.note_contact(self.places, self.adapter.name)
        if message.get("event") in ("UserPromptSubmit", "PreInvocation"):
            self.is_unsent, self.last_typed_in = False, ""
            self._let_go(self.requests.new_turn())
        conversation = message.get("conversation")
        if message.get("event") == "SessionEnd" or not isinstance(conversation, str) or not conversation:
            return
        if conversation != self.conversation:
            self._change_conversation(conversation)
            self.helpers.clear()
            self._let_go(self.requests.new_turn())

    def _control_request(self, window: Window, message: dict) -> None:
        """A hook asks. It must count as nothing else: no contact, no turn and no other conversation."""
        name = message.get("request")
        if window.request is not None or not isinstance(name, str):
            return
        held, gone = self.requests.ask(message, time.time()) if self._is_registered() else (False, [])
        self._let_go(gone)
        if held:
            window.request = name
            window.send(wire.message("held", "helper", request=name))
        else:
            window.send(wire.message("decision", "helper", request=name, answer=None))
            window.closing = True

    def _let_go(self, names: list[str]) -> None:
        for window in self.windows:
            if window.request in names:
                window.send(wire.message("decision", "helper", request=window.request, answer=None))
                window.request, window.closing = None, True
        self._requests_changed()

    def _requests_changed(self) -> None:
        self._live_changed()
        if self.requests.waiting_since() != self.told_waiting:
            self.told_waiting = self.requests.waiting_since()
            self._status_changed()

    def _is_registered(self) -> bool:
        self.registered = self.registered or self.store.exists(self.id)
        return self.registered

    def _control_work(self, _window: Window, message: dict) -> None:
        event, of = message.get("event"), message.get("of")
        if event == "tool" and of is None and self._is_registered():
            self._let_go(self.requests.tool(message, time.time()))
            if message.get("tool") == "invoke_subagent":
                self.helpers.announced(message.get("input"))
        elif event == "agent_started":
            self.helpers.started(of, time.time())
        elif event == "agent_stopped" and is_agent(of):
            self.helpers.stopped(of["id"])
            self._let_go(self.requests.agent_stopped(of["id"]))
        elif event == "stopped":
            self.helpers.only(message.get("background"))
        elif event == "file":
            self.files.touched(message.get("file"), records.timestamp())
        self._live_changed()

    def _control_files(self, window: Window, _message: dict) -> None:
        window.send(wire.message("files", "helper", files=self.files.listed(), since=self.started_at))

    def _control_answer(self, window: Window, message: dict) -> None:
        """The user's answer. It counts as sent when the hook that asked was still there to take it."""
        name, answer = message.get("request"), message.get("answer")
        asked = self.requests.find(name)
        why = self.requests.answer(name, answer)
        if why is None and asked is not None and asked.is_typed:
            why = self._begin_typing(window, self._keys_for(asked, answer))  # type: ignore[arg-type]
            if why is None:
                return
        elif why is None and not self._give(name, answer):  # type: ignore[arg-type]
            why = "over"
        self._tell_answered(window, name, why)
        self._requests_changed()

    @staticmethod
    def _tell_answered(window: Window, name: object, why: Optional[str]) -> None:
        window.send(wire.message("answered", "helper", id=name if isinstance(name, str) else None,
                                 is_sent=why is None, why=why))

    def _keys_for(self, asked: Request, answer: dict) -> Optional[typing_in.Typing]:
        if asked.kind == "permission":
            return typing_in.for_command(asked.name, asked.input["text"], answer["allow"],  # type: ignore[index]
                                         self.requests.look_alikes(asked))
        return typing_in.for_questions(asked.name, asked.input["questions"], answer["questions"])  # type: ignore[index]

    def _control_reply(self, window: Window, message: dict) -> None:
        """Text for a prompt that waits for nothing else, such as a paused run's."""
        name, text = message.get("reply"), message.get("text")
        why = self._why_no_reply(text)
        if why is None:
            keys = typing_in.for_reply(str(name), text, self.scanner.page.screen(),  # type: ignore[arg-type]
                                       self.adapter.prompt_signs, self.adapter.is_cursor_below)
            why = self._begin_typing(window, keys)
        if why is not None:
            self._tell_answered(window, name, why)

    def _why_no_reply(self, text: object) -> Optional[str]:
        """The reason not to type a reply at all; the prompt itself is looked at only afterwards."""
        if not typing_in.is_typable(text, typing_in.LONGEST_REPLY):
            return "unclear"
        status = self._status_shown()
        if self.typing is not None or self.requests.open or (status["state"], status["source"]) != ("idle", "agent"):
            return "busy"
        page = self.scanner.page.screen()
        if page.is_second:
            return "not_shown"
        left = typing_in.prompt_row(page, self.adapter.prompt_signs, self.adapter.is_cursor_below)
        if self.is_unsent or self.paster is not None or (self.last_typed_in and left == self.last_typed_in):
            return "typed"
        return None

    def _begin_typing(self, window: Window, keys: Optional[typing_in.Typing]) -> Optional[str]:
        """Type the first keys; why not, or None when it is under way and answered later."""
        if keys is None:
            return "unclear"
        if self.typing is not None:
            return "busy"
        if self.paster is not None:
            return "typed"
        self.typing, self.typing_for = keys, window
        self._type_on()
        if keys.result and not keys.typed:
            return keys.result
        return None

    def _type_on(self) -> None:
        """Look at the screen again, and type what comes next or say how it ended."""
        keys = self.typing
        if keys is None or self.scanner.page is None:
            return
        is_reply = keys.is_reply
        if is_reply and self.status.current["state"] != "idle" and keys.deadline is not None:
            keys.stop("busy")
        is_over = not is_reply and self.requests.find(keys.name) is None
        found = keys.look(self.scanner.page.screen(), is_over, time.monotonic())
        if found == typing_in.ESCAPE:
            self.escape_due = True
        elif found:
            self.answers += found
        if keys.result is None:
            return
        self.typing, window, self.typing_for = None, self.typing_for, None
        if keys.result and keys.typed:
            self.is_unsent = True
        self.last_typed_in = keys.typed.decode("utf-8", "replace") if keys.typed.isdigit() else ""
        if window in self.windows and (keys.typed or not keys.result):
            self._tell_answered(window, keys.name, keys.result or None)  # type: ignore[arg-type]

    def _was_typed(self, data: bytes) -> None:
        """Keys of a window: they stop what is being typed, and may stand in the prompt from now on."""
        self.requests.disturbed()
        if self.typing is not None:
            self.typing.stop("typed")
            self._type_on()
        waits = self._status_shown()["state"] == "waiting"
        if not typed.is_only_mouse(data) and (typed.is_escape(data) if waits else True):
            self.is_unsent = True

    def _give(self, name: str, answer: object) -> bool:
        window = next((each for each in self.windows if each.request == name), None)
        if window is None:
            return False
        window.request, window.closing = None, True
        window.send(wire.message("decision", "helper", request=name, answer=answer))
        try:
            window.flush(time.monotonic())
        except OSError:
            return False
        return True

    def _control_follow(self, window: Window, _message: dict) -> None:
        self._attendance_changed()
        window.follows, window.live_at = True, time.monotonic()
        window.told_live = None
        self._may_hold()

    def _control_record_changed(self, _window: Window, _message: dict) -> None:
        self._record_due()

    def _control_info(self, window: Window, _message: dict) -> None:
        window.send(wire.message("info", "helper", status=self._status_shown(), windows=self._windows_fact(),
                                 cols=self.size[0], rows=self.size[1], conversation=self.conversation,
                                 registered=self.registered))

    def _control_list_requested(self, window: Window, _message: dict) -> None:
        """Open the list where the command was typed, or where the control is."""
        target = self.last_enter or self.control
        if target is not None:
            target.send(wire.message("open_list", "helper"))
        window.send(wire.message("list_opened", "helper", opened=target is not None))

    def _control_end(self, window: Window, _message: dict) -> None:
        window.send(wire.message("ending", "helper"))
        self.stop_cause = "end"
        self._ask_to_stop(signal.SIGTERM)

    def _close(self, window: Window) -> None:
        if window not in self.windows:
            return
        self.windows.remove(window)
        window.connection.close()
        if window.request is not None:
            self.requests.left(window.request)
            self._requests_changed()
        if window.follows:
            self._may_hold()
        # What was typed just before the window went is on its way to the agent like everything else.
        rest = b"".join(window.input)
        begun, ended = rest.rfind(typed.PASTE_START), rest.rfind(typed.PASTE_END)
        if begun > ended or (self.paster is window and ended < 0):
            # The rest of the paste will never come, and without its end every later key would count as pasted.
            rest += typed.PASTE_END
        self.answers += rest
        window.input.clear()
        self.waiting_input = deque(each for each in self.waiting_input if each is not window)
        self.in_control = [each for each in self.in_control if each is not window]
        shown = window.role in ("drive", "watch")
        for name in ("last_typed", "last_enter", "paster"):
            if getattr(self, name) is window:
                setattr(self, name, None)
        if window is self.control:
            self.control = self.in_control[-1] if self.in_control else None
            now = time.monotonic()
            self.questions.set_window(self.control is not None, now)
            if self.control is not None:
                self.questions.set_facts(self.control.facts, self.control.facts_complete, now)
            self._settle_questions()
        if shown:
            self._fit()
            self._focus_changed()
            self._windows_changed()
            if self._windows_open() == 0:
                self._last_window_closed()

    def _last_window_closed(self) -> None:
        """A session nobody registered ends with its last window, as with a closing terminal."""
        if not self._is_registered() and not self.kept and self.started:
            self._ask_to_stop(signal.SIGHUP)

    def clean_up(self) -> None:
        for window in list(self.windows):
            window.connection.close()
        if self.server is not None:
            self.server.close()
            _remove(self.places.socket(self.id))
        agent = getattr(self, "agent", None)
        if agent is not None and agent.get("start") is not None:
            live.remove_index(self.places, agent)
            _remove(live.live_path(self.places, self.id))
        self._end_group()
        # Not before: what the agent left behind may still write the conversation.
        if self.claim is not None:
            self.claim.release()

    def _end_group(self) -> None:
        """What the agent left behind has the rest of the time it was given, and is then ended."""
        if self.group_until is None or self.agent_pid <= 0:
            return
        os.close(self.master)
        while time.monotonic() < self.group_until and procs.group_runs(self.agent_pid):
            time.sleep(LOOK_EVERY)
        try:
            os.killpg(self.agent_pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
        os.waitpid(self.agent_pid, 0)


def _remove(path: str) -> None:
    try:
        os.unlink(path)
    except OSError:
        pass


def _read_job(channel: socket.socket) -> dict:
    """What to start. It is only given to a helper that asks, so one that wakes up too late gets nothing."""
    channel.sendall(b'{"say": "awake"}\n')
    data = b""
    channel.settimeout(START_WAIT)
    while not data.endswith(b"\n"):
        more = channel.recv(READ)
        if not more:
            raise CannotStart("the start was given up")
        data += more
    channel.settimeout(None)
    return json.loads(data)


def main(arguments: list[str]) -> int:
    """``helper --id <id> --channel <file number>``; what to start comes over the channel, out of every log."""
    given = dict(zip(arguments[::2], arguments[1::2]))
    channel = socket.socket(fileno=int(given["--channel"]))
    channel.set_inheritable(False)
    helper = Helper(given["--id"], channel)
    try:
        try:
            helper.prepare(_read_job(channel))
        except live.Taken as exc:
            helper.say("failed", reason=str(exc), taken=exc.holder)
            return 1
        except (CannotStart, NotPrivate, OSError, ValueError) as exc:
            helper.say("failed", reason=str(exc) or type(exc).__name__)
            return 1
        helper.run()
    except Exception as exc:  # noqa: BLE001
        helper.log.error(exc)
        helper.say("failed", reason=type(exc).__name__)
        return 1
    finally:
        helper.clean_up()
    return 0
