"""Starting: whether a session is held at all, its helper, and the way back when that does not work."""

from __future__ import annotations

import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import time
from typing import Mapping, Optional

from . import (GONE_POLL, GONE_WAIT, KILL_WAIT, LOCK_RETRY, SCOPE_WAIT, START_WAIT, adapters, ancestry, ending, links, listing, live,
               places, procs, records, settings)
from . import wire, work
from .places import CannotStart
from .terminal import Terminal
from .window import End, Stopped, Window

# What a shell passes for <(...). The helper cannot open it, because it is not the shell's child.
OPEN_FILE = re.compile(r"(?:-[^=]*=)?/(?:dev|proc/self)/fd/(?:[3-9]|[1-9][0-9]+)")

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
        self.runs = False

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
                [*prefix, *self.command, str(theirs.fileno())], env=self.env, cwd=self.job.get("folder"), stdin=subprocess.DEVNULL,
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
        running = self.runs = True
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
        time.sleep(GONE_POLL)


def plain_settings(attributes: list) -> list:
    """A terminal's settings in a form that JSON can carry."""
    return [*attributes[:6], [list(each) if isinstance(each, bytes) else each for each in attributes[6]]]


def entry_file() -> str:
    """The entry of the runtime files this code belongs to."""
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(__file__))), "run.py")
    if not os.path.isfile(path):
        raise CannotStart("the helper is not set up here; run cfab setup")
    return path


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


def _known_work(arguments: list[str], env: Mapping[str, str]) -> tuple[Optional[dict], list[str]]:
    """The type and the link a start gives its record at once, from the options before the program."""
    options = {}
    while arguments[:1] and arguments[0].startswith("--") and len(arguments) > 1:
        options[arguments[0][2:]] = arguments[1]
        arguments = arguments[2:]
    kind = options.pop("register", None)
    if not options and kind is None:
        return None, arguments
    if kind not in work.TYPES or len(options) > 1 or not options.keys() <= set(links.WORK_OPTIONS):
        raise ValueError("--register takes a type, and one link option")
    link = None
    for option, value in options.items():
        link = links.Work(places.store_path(env)).named(option, value)
        if link is None:
            raise ValueError(f"there is no {option} '{value}'")
    return {"type": kind, "link": link}, arguments


def start(arguments: list[str]) -> int:
    """``start <program> <arguments…>``: held where a session is wanted, else as if this were not here."""
    register = None
    if arguments[0].startswith("--"):
        try:
            register, arguments = _known_work(arguments, procs.environ() or os.environ)
        except ValueError as exc:
            print(f"cfab: {exc}", file=sys.stderr)
            return 2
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
           "conversation": adapter.resumes(given, env), "start_options": adapter.kept_options(given, env),
           "register": register}
    terminal = Terminal()
    held = job["conversation"] and _held_with(here, adapter.name, job["conversation"])
    if held:
        code = _show_holder(terminal, here, env, held, job)
        return run_directly(program, given, env) if code is None else code
    if any(OPEN_FILE.fullmatch(each) for each in given):
        print(f"cfab: this session is not held (it reads an open file of this shell); starting {program} directly",
              file=sys.stderr, flush=True)
        return run_directly(program, given, env)
    if job["conversation"]:
        _wait_for_the_last(here, adapter.name, job["conversation"])
    try:
        end = hold(terminal, here, records.new_id(), job, env)
    except NoProgram:
        pass
    except live.Taken as exc:
        code = _show_the_first(terminal, here, env, job, exc)
        if code is not None:
            return code
    except CannotStart as exc:
        print(f"cfab: this session is not held ({exc}); starting {program} directly", file=sys.stderr, flush=True)
    else:
        return stay(terminal, here, env, end)
    return run_directly(program, given, env)


def _show_holder(terminal: Terminal, here: places.Places, env: Mapping[str, str], held: dict,
                 job: dict) -> Optional[int]:
    """Show the session that has the conversation asked for. None when it is gone: only then may the agent start."""
    print(f"cfab: this conversation is open in {listing.clean(held['name'])}, which is shown now", flush=True)
    try:
        return stay(terminal, here, env, attach(terminal, here, env, held["id"], held))
    except (CannotStart, records.RecordError) as exc:
        if _held_with(here, job["agent"], job["conversation"]):
            print(f"cfab: {exc}", file=sys.stderr, flush=True)
            return 1
        print(f"cfab: {exc}; starting {job['argv'][0]} directly", file=sys.stderr, flush=True)
        return None


def _show_the_first(terminal: Terminal, here: places.Places, env: Mapping[str, str], job: dict,
                    taken: live.Taken) -> Optional[int]:
    """Two starts asked for one conversation at the same moment: this one shows what the other brings up."""
    limit = time.monotonic() + START_WAIT
    while time.monotonic() < limit:
        held = _held_with(here, job["agent"], job["conversation"])
        if held:
            return _show_holder(terminal, here, env, held, job)
        time.sleep(LOCK_RETRY)
    print(f"cfab: {taken}", file=sys.stderr, flush=True)
    return 1


def _wait_for_the_last(here: places.Places, agent: str, conversation: str, ended: Optional[dict] = None) -> None:
    """What an ended agent left has some seconds; until then its helper has the conversation and the scope's name."""
    limit = time.monotonic() + KILL_WAIT + GONE_WAIT
    while time.monotonic() < limit and (live.lingers(here, agent, conversation) or ended and live.helper_alive(ended)):
        time.sleep(LOCK_RETRY)


def _held_with(here: places.Places, agent: str, conversation: str) -> Optional[dict]:
    """The held session that has a conversation, as a record; one that never used CFAB has none of its own."""
    store = records.Records(here)
    for each in live.all_live(here):
        if each["agent"]["name"] == agent and each.get("conversation") == conversation:
            try:
                return store.read(each["id"])
            except records.RecordError:
                return records.from_live(each)
    return None


def hold(terminal: Terminal, here: places.Places, session_id: str, job: dict, env: Mapping[str, str]) -> End:
    """Start a session under a helper and stay as its first window. It raises only when no agent runs."""
    cols, rows, across, down = terminal.size()
    job = {**job, "cols": cols, "rows": rows, "px": [across, down], "settings": plain_settings(terminal.settings)}
    begun = Start(session_id, job, env, interpreter(), entry_file())
    window = Window(terminal, None, settings.leave_key(here), lambda: choose(terminal, here, env), begun)
    try:
        # The terminal thinks about its answers while the helper starts.
        window.show()
        begun.begin()
        window.connection = _connect(here.socket(session_id))
        return window.run()
    except Exception as exc:
        if begun.runs:
            raise
        begun.stop()
        window.give_up()
        if not job.get("reopens"):
            terminal.push_back(window.typed_early)
        if isinstance(exc, (CannotStart, live.Taken)):
            raise
        raise CannotStart(type(exc).__name__) from None
    finally:
        terminal.restore()


def choose(terminal: Terminal, here: places.Places, env: Mapping[str, str], notice: str = "",
           ended: bool = False) -> Optional[str]:
    """Show the list; the session that was chosen in it, or None when it was left."""
    return listing.Shown(terminal, here, env, notice, ended).run()


def attach(terminal: Terminal, here: places.Places, env: Mapping[str, str], session_id: str,
           record: Optional[dict] = None) -> End:
    """Show a session in this terminal; one that has ended is started again."""
    if record is None:
        store = records.Records(here)
        store.settle()
        record = store.read(session_id)
    if record.get("ended"):
        return reopen(terminal, here, env, record)
    if record.get("connection") != "held":
        raise CannotStart(listing.not_connected(record))
    key = settings.leave_key(here)
    way_out = "" if key == "none" else f" {settings.key_label(key)} leaves it running and goes back to the list."
    title = f"{listing.clean(record.get('name'))}.{way_out}"
    try:
        # The session may have been started where the runtime folder is another one.
        connection = _connect((record.get("helper") or {}).get("socket") or here.socket(session_id))
        return Window(terminal, connection, key, lambda: choose(terminal, here, env), title=title).run()
    except CannotStart as exc:
        raise CannotStart(f"{listing.clean(record.get('name'))} cannot be opened: {exc}") from None
    finally:
        terminal.restore()


def reopen(terminal: Terminal, here: places.Places, env: Mapping[str, str], record: dict) -> End:
    """Start an ended session again as the same one. Whatever is in the way is found before anything is written."""
    name = listing.clean(record.get("name"))
    adapter = adapters.by_name((record.get("agent") or {}).get("name"))
    conversation = (record.get("conversation") or {}).get("id")
    folder = str(record.get("folder"))
    if adapter is None:
        raise CannotStart(f"{name} cannot be opened again: its agent is not known here")
    if not conversation:
        raise CannotStart(f"{name} cannot be opened again: CFAB does not know its conversation")
    if not os.path.isdir(folder):
        raise CannotStart(f"{name} cannot be opened again: its folder {folder} is gone")
    path = find_program(adapter.program, env)
    if path is None:
        raise CannotStart(f"{name} cannot be opened again: {adapter.program} was not found")
    _wait_for_the_last(here, adapter.name, conversation, record)
    _refuse_a_second(here, env, adapter, conversation, name)
    # What a record holds may have been edited, so it is looked through like a start line.
    kept = record.get("start_options") or {}
    options = adapter.kept_options([str(each) for each in kept.get("args") or []],
                                   {str(key): str(value) for key, value in (kept.get("env") or {}).items()})
    said = [f"{key}={value}" for key, value in options["env"].items()] + options["args"]
    if said:
        print(f"Started again with: {' '.join(said)}", flush=True)
    env = {**env, "PWD": folder}
    argv = [adapter.program, *adapter.held_argv(adapter.resume_argv(conversation, options), env)]
    job = {"agent": adapter.name, "program": path, "argv": argv, "env": options["env"], "folder": folder,
           "conversation": conversation, "start_options": options, "reopens": True}
    try:
        return hold(terminal, here, record["id"], job, env)
    except live.Taken as exc:
        raise CannotStart(f"{name} cannot be opened again: its conversation is open in "
                          f"{_name_of(here, exc.holder)}") from None
    except CannotStart as exc:
        raise CannotStart(f"{name} cannot be opened again: {exc}") from None


def _refuse_a_second(here: places.Places, env: Mapping[str, str], adapter: adapters.Adapter, conversation: str,
                     name: str) -> None:
    """Two agents that write one conversation spoil it."""
    holder = _held_with(here, adapter.name, conversation) or next(
        (each for each in records.Records(here).scan()[0] if records.is_live(each)
         and each["agent"]["name"] == adapter.name and (each.get("conversation") or {}).get("id") == conversation), None)
    if holder is not None:
        raise CannotStart(f"{name} cannot be opened again: its conversation is open in {_label(holder)}")
    elsewhere = adapter.open_elsewhere(conversation, env)
    if elsewhere:
        raise CannotStart(f"{name} cannot be opened again: its conversation is open in process {elsewhere['pid']}")


def _label(record: dict) -> str:
    return f"{listing.clean(record.get('name'))} ({record['id']})"


def _name_of(here: places.Places, session_id: object) -> str:
    try:
        return _label(records.Records(here).read(str(session_id)))
    except records.RecordError:
        return "another session"


def stay(terminal: Terminal, here: places.Places, env: Mapping[str, str], end: End, ended: bool = False) -> int:
    """Go from the list to sessions and back until one of them ends or the list is left."""
    notice = ""
    try:
        while True:
            wanted = end.session
            if end.how == "left":
                wanted = choose(terminal, here, env, notice, ended)
                if wanted is None:
                    return 0
            elif end.how != "switch":
                if end.how == "lost":
                    print("cfab: the session's helper stopped, and the session with it", file=sys.stderr)
                return end.code
            try:
                notice, end = "", attach(terminal, here, env, wanted)
            except (CannotStart, records.RecordError) as exc:
                notice, end = str(exc), End("left")
    except Stopped as exc:
        return 128 + exc.number
    finally:
        terminal.restore()


def show_list(arguments: list[str]) -> int:
    """``list``: the list as a program of its own."""
    env = procs.environ() or dict(os.environ)
    return stay(Terminal(), places.resolve(env), env, End("left"), "--ended" in arguments)


def open_session(arguments: list[str]) -> int:
    """``open <id>``: one session, and from it wherever its user goes."""
    env = procs.environ() or dict(os.environ)
    here, terminal = places.resolve(env), Terminal()
    try:
        end = attach(terminal, here, env, arguments[0])
    except (CannotStart, records.RecordError) as exc:
        print(f"cfab: {exc}", file=sys.stderr)
        return 1
    return stay(terminal, here, env, end)


def _connect(path: str) -> socket.socket:
    try:
        return wire.connect(path, START_WAIT)
    except OSError as exc:
        raise CannotStart(f"its helper cannot be reached ({exc.strerror or type(exc).__name__})") from None
