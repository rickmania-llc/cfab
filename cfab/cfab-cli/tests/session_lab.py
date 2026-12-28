"""A throwaway account for session tests: its folders, its programs, and proof that nothing is left running."""

from __future__ import annotations

import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import termios
import time
from pathlib import Path
from typing import Callable, Optional, TypeVar

from cfab_cli.sessionlib import procs, wire
from tests.terminal_model import Terminal

FAKE_AGENTS = Path(__file__).resolve().parent / "fake_agents"
SESSIONS_DIR = Path(__file__).resolve().parents[2] / "deploy" / "sessions"
CLI_ROOT = Path(__file__).resolve().parents[1]
CFAB = [sys.executable, "-c", "from cfab_cli.cli import cli; cli()"]
SYSTEM_PATH = "/usr/bin:/bin"
PYTHON = "/usr/bin/python3"

T = TypeVar("T")


def wait_for(probe: Callable[[], T], limit: float = 10.0, what: str = "") -> T:
    """Ask *probe* until it gives something true, and fail after *limit* seconds."""
    end = time.monotonic() + limit
    while True:
        found = probe()
        if found:
            return found
        if time.monotonic() > end:
            raise AssertionError(f"waited {limit}s for {what or getattr(probe, '__name__', 'a condition')}")
        time.sleep(0.005)


def stays(probe: Callable[[], object], seconds: float = 0.2) -> None:
    """Look, for as long as it could still happen, that something does not; the first sight of it fails."""
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        assert probe(), "it changed"
        time.sleep(0.01)


def settled_value(read: Callable[[], T], seconds: float = 0.2) -> T:
    """What *read* gives once it has given the same for this long."""
    value, since = read(), time.monotonic()
    while time.monotonic() < since + seconds:
        time.sleep(0.01)
        if (now := read()) != value:
            value, since = now, time.monotonic()
    return value


def next_second() -> None:
    """Records count in whole seconds, so what must be later than now waits for the clock."""
    from cfab_cli.sessionlib import records

    now = records.timestamp()
    wait_for(lambda: records.timestamp() != now)


# Sessions that were started by 1.0.1 go on after an update, and there whoever types sets the size.
OF_1_0_1 = "Helper._smallest = lambda self: self.control.size"
# For a session that would end soon after its last window, without the five real seconds.
QUICK_END = {"__init__": "KILL_WAIT = 0.3"}


class Client:
    """A window without a terminal: it speaks the contract to a helper and keeps all it is told."""

    def __init__(self, path: str) -> None:
        self.socket = socket.socket(socket.AF_UNIX)
        self.socket.settimeout(10)
        self.socket.connect(path)
        self.decoder = wire.Decoder()
        self.frames: list[tuple[str, bytes]] = []
        self.output = b""
        self.messages: list[dict] = []
        self.ended = False

    def hello(self, role: str = "drive", size: tuple = (100, 30), **fields) -> "Client":
        self.say("hello", proto=1, min_proto=1, version="1", role=role, cols=size[0], rows=size[1],
                 **{"client": "test", "px": [1000, 600], "history": True, "any_size": False, "facts": {}, **fields})
        return self

    def say(self, name: str, **fields) -> None:
        self.send("J", json.dumps({"t": name, **fields}).encode())

    def send(self, kind: str, data: bytes) -> None:
        self.socket.sendall(wire.frame(kind, data))

    def type(self, text) -> None:
        self.send("K", text.encode() if isinstance(text, str) else text)

    def facts(self, complete: bool = True, **facts) -> None:
        self.say("facts", facts=facts, complete=complete)

    def pump(self, wait: float = 0.01) -> bool:
        """Read once; False when nothing came or the connection has ended."""
        if self.ended:
            return False
        self.socket.settimeout(wait)
        try:
            data = self.socket.recv(65536)
        except (TimeoutError, BlockingIOError):
            return False
        except ConnectionResetError:
            data = b""
        finally:
            self.socket.settimeout(10)
        if not data:
            self.ended = True
            return False
        for kind, payload in self.decoder.feed(data):
            self.frames.append((kind, payload))
            if kind == "O":
                self.output += payload
            elif kind == "J":
                self.messages.append(json.loads(payload))
        return True

    def wait(self, probe: Callable[["Client"], T], limit: float = 10.0, what: str = "") -> T:
        end = time.monotonic() + limit
        while True:
            found = probe(self)
            if found:
                return found
            if time.monotonic() > end:
                raise AssertionError(f"waited {limit}s for {what or 'a client'}; ended: {self.ended}, "
                                     f"{self.messages[-3:]}, {self.output[-200:]!r}")
            self.pump()

    def message(self, name: str, count: int = 1, limit: float = 10.0) -> dict:
        found = self.wait(lambda c: (each := c.named(name)) and len(each) >= count and each, limit, name)
        return found[count - 1]

    def named(self, name: str) -> list[dict]:
        return [each for each in self.messages if each["t"] == name]

    def wait_output(self, data, limit: float = 10.0) -> None:
        wanted = data.encode() if isinstance(data, str) else data
        self.wait(lambda c: wanted in c.output, limit, repr(data))

    def wait_end(self, limit: float = 10.0) -> None:
        self.wait(lambda c: c.ended, limit, "the end of the connection")

    def quiet(self, seconds: float = 0.2) -> None:
        """Read until nothing came for this long."""
        while self.pump(seconds):
            pass

    def close(self) -> None:
        self.socket.close()
        self.ended = True


class HeldSession:
    """A helper this test started, with the windows on it."""

    def __init__(self, lab: "SessionLab", start) -> None:
        self.lab = lab
        self.start = start
        self.id = start.session_id
        self.helper = start.helper
        self.agent = start.agent
        self.first: Optional[Client] = None

    @property
    def pid(self) -> int:
        return self.agent["pid"]

    @property
    def socket(self) -> str:
        return self.lab.places.socket(self.id)

    def window(self, role: str = "drive", size: tuple = (100, 30), **fields) -> Client:
        client = Client(self.socket)
        client.hello(role, size, **fields)
        self.lab.clients.append(client)
        return client

    def control(self) -> Client:
        client = self.window("control")
        client.message("welcome")
        return client

    def say(self, text: str, client: Optional[Client] = None) -> dict:
        """Type a message and wait until the agent has dealt with it."""
        count = len(self.lab.agent_log(self.pid, "turn", "refused"))
        (client or self.first).type(text + "\r")
        return self.lab.wait_agent("turn", "refused", count=count + 1, pid=self.pid)

    def info(self) -> dict:
        client = self.control()
        client.say("info")
        found = client.message("info")
        client.close()
        return found

    def word(self, limit: float = 10.0) -> Optional[dict]:
        return self.start.next_word(time.monotonic() + limit)

    def started(self) -> None:
        assert self.word() == {"say": "started"}
        self.first.facts()
        self.lab.wait_agent("ready", pid=self.pid)

    def alive(self, who: str) -> bool:
        return procs.alive(getattr(self, who))

    def wait_gone(self, *who: str, limit: float = 10.0) -> None:
        wait_for(lambda: not any(self.alive(each) for each in who or ("agent", "helper")), limit, "the end of it all")

    def signal(self, who: str, number: int) -> None:
        """Signal one of this session's own two processes, checked by pid and start time."""
        assert procs.signal_exact(getattr(self, who), number)

    def leave(self) -> None:
        """End the session the way its user would."""
        self.lab.agent_log(self.pid) and self.signal("agent", signal.SIGTERM)
        self.wait_gone()


TURNED_ON = {"components": {"sessions": {"status": "deployed", "startup_line": {"answer": "yes"}}}}


class SessionLab:
    def __init__(self, tmp_path: Path) -> None:
        from cfab_cli.sessionlib import places

        self.tmp = tmp_path
        self.root = tmp_path / "lab"
        self.runtime_root = Path(tempfile.mkdtemp(prefix="cfl-"))
        self.home = self.root / "home"
        self.bin = self.root / "bin"
        self.work = self.root / "store-ops"
        self.store = self.home / ".cfab"
        for folder in (self.home, self.bin, self.work, self.store):
            folder.mkdir(parents=True)
        self.grace = 8.0
        # Beside a plain store, which is where it is looked for until a test makes branches or runs a setup.
        self.setup_record = self.home / "_setup/record.json"
        self.setup_record.parent.mkdir()
        self.setup_record.write_text(json.dumps(TURNED_ON), encoding="utf-8")
        self.handles: list[subprocess.Popen] = []
        self.terminals: list = []
        self.clients: list = []
        self.stub("systemd-run", "exit 1")
        self.places = places.resolve(self.env())

    def env(self, **changes: Optional[str]) -> dict[str, str]:
        """The whole environment of a process this lab starts. Nothing comes from the caller's."""
        env = {
            "HOME": str(self.home),
            "PATH": f"{self.bin}:{SYSTEM_PATH}",
            "TERM": "xterm-256color",
            "LANG": "C.UTF-8",
            "SHELL": "/bin/bash",
            "CFAB_DIR": str(self.store),
            "XDG_CONFIG_HOME": str(self.home / ".config"),
            "XDG_DATA_HOME": str(self.home / ".local/share"),
            "XDG_STATE_HOME": str(self.home / ".local/state"),
            "XDG_CACHE_HOME": str(self.home / ".cache"),
            "XDG_RUNTIME_DIR": str(self.runtime_root),
        }
        for name, value in changes.items():
            if value is None:
                env.pop(name, None)
            else:
                env[name] = value
        return env

    def stub(self, name: str, body: str) -> Path:
        """An executable shell script that logs its arguments, one per line, before it runs *body*."""
        path = self.bin / name
        log = self.root / f"{name}.log"
        path.write_text(f'#!/bin/sh\nfor each in "$@"; do printf "%s\\n" "$each" >> "{log}"; done\n{body}\n',
                        encoding="utf-8")
        path.chmod(0o755)
        return path

    def stub_log(self, name: str) -> list[str]:
        log = self.root / f"{name}.log"
        return log.read_text(encoding="utf-8").splitlines() if log.exists() else []

    def cfab(self, *args: str, env: Optional[dict] = None, **options) -> subprocess.CompletedProcess:
        """Run the CLI of this checkout as its own process in the lab's account."""
        given = {**(env or self.env()), "PYTHONPATH": str(CLI_ROOT), "PYTHONUSERBASE": os.environ["PYTHONUSERBASE"]}
        options.setdefault("cwd", str(self.work))
        return subprocess.run([*CFAB, *args], env=given, capture_output=True, text=True, timeout=60, **options)

    def make_branches(self, *names: str) -> None:
        """Turn the lab's plain store into the branch layout, with *names* and the first one active."""
        root = self.home / ".cfab-branches"
        root.mkdir()
        self.setup_record = self.setup_record.parent.rename(root / "_setup") / "record.json"
        entries = [{"name": name, "created_at": "2026-01-01T00:00:00+00:00", "description": None} for name in names]
        for name in names[1:]:
            (root / name).mkdir()
        self.store.rename(root / names[0])
        self.store.symlink_to(root / names[0])
        (root / "metadata.json").write_text(
            json.dumps({"version": 1, "active_branch": names[0], "branches": entries}), encoding="utf-8")

    def popen(self, argv: list, **options) -> subprocess.Popen:
        options.setdefault("env", self.env())
        options.setdefault("cwd", str(self.work))
        process = subprocess.Popen([str(part) for part in argv], **options)
        self.handles.append(process)
        return process

    def install_agents(self, *names: str) -> None:
        """Put the fake agents first on the lab's PATH, under the names of the real ones."""
        for name in names or ("claude", "agy"):
            (self.bin / name).symlink_to(FAKE_AGENTS / name)

    def configure_agents(self, **options) -> None:
        (self.home / ".fake-agent.json").write_text(json.dumps(options), encoding="utf-8")

    def terminal(self, *argv, **options) -> Terminal:
        """Run a program on a test terminal that is closed with the lab."""
        options.setdefault("env", self.env())
        options.setdefault("cwd", str(self.work))
        made = Terminal(argv, **options)
        self.terminals.append(made)
        return made

    def agent_pids(self) -> list[int]:
        """Every fake agent that ran in this lab, in the order they started."""
        found = [(path.stat().st_ctime_ns, int(path.stem)) for path in (self.home / "fake-log").glob("*.jsonl")]
        starts = {pid: (self.agent_log(pid) or [{"at": 0}])[0].get("at", 0) for _time, pid in found}
        return sorted(starts, key=starts.__getitem__)

    def agent_log(self, pid: int, *events: str) -> list[dict]:
        """What one fake agent wrote down, or only those *events*."""
        path = self.home / "fake-log" / f"{pid}.jsonl"
        if not path.exists():
            return []
        lines = path.read_bytes().split(b"\n")[:-1]
        found = [json.loads(line) for line in lines]
        return [each for each in found if not events or each["event"] in events]

    def wait_agent(self, *events: str, count: int = 1, pid: Optional[int] = None, limit: float = 10.0) -> dict:
        """Wait until the newest agent, or *pid*, has written *count* of these events; the last one of them."""
        def probe():
            pids = [pid] if pid else self.agent_pids()[-1:]
            found = self.agent_log(pids[0], *events) if pids else []
            return found[-1] if len(found) >= count else None
        return wait_for(probe, limit, f"{count} of {events}")

    def agent_bytes(self, pid: int, which: str) -> bytes:
        return (self.home / "fake-log" / f"{pid}.{which}").read_bytes()

    @property
    def deployed(self) -> Path:
        return Path(self.places.data)

    def deploy(self, interpreter: str = PYTHON, **patches: str) -> Path:
        """Put the runtime files where setup puts them in the lab's account."""
        if self.deployed.exists():
            shutil.rmtree(self.deployed)
        self.deployed.parent.mkdir(parents=True, exist_ok=True)
        self.runtime_copy("runtime", **patches).rename(self.deployed)
        self.deployed.chmod(0o700)
        (self.deployed / "interpreter").write_text(interpreter + "\n", encoding="utf-8")
        return self.deployed

    def deploy_hooks(self, interpreter: str = PYTHON, runtime: Path = SESSIONS_DIR) -> list:
        """Place the hook plugins in the lab's account, as setup does."""
        from cfab_cli.setup import sessions

        files = sessions.hook_files(SESSIONS_DIR, self.home / ".claude", self.home / ".gemini/config", interpreter,
                                    runtime)
        for each in files:
            each.dest.parent.mkdir(parents=True, exist_ok=True)
            each.dest.write_bytes(each.content)
            each.dest.chmod(0o755 if each.executable else 0o644)
        return files

    def install_cfab(self, name: str = "cfab", **patches: str) -> None:
        """Put this checkout's CLI on the lab's PATH, or a copy with code added at the end of its session modules."""
        root = CLI_ROOT
        if patches:
            root = self.root / f"{name}-code"
            shutil.copytree(CLI_ROOT / "cfab_cli", root / "cfab_cli", ignore=shutil.ignore_patterns("__pycache__"))
            for module, code in patches.items():
                with open(root / "cfab_cli" / "sessionlib" / f"{module}.py", "a", encoding="utf-8") as handle:
                    handle.write("\n" + code + "\n")
        path = self.bin / name
        path.write_text(f'#!/bin/sh\nPYTHONPATH="{root}" PYTHONUSERBASE="{os.environ["PYTHONUSERBASE"]}" exec '
                        f'"{sys.executable}" -c "from cfab_cli.cli import cli; cli()" "$@"\n', encoding="utf-8")
        path.chmod(0o755)

    def make_store(self) -> None:
        """An empty store with one epic, store-ops, and one feature in it, stock-alerts."""
        for args in (("create-epic", "store-ops", "Store Ops"),
                     ("create-feature", "store-ops", "stock-alerts", "Stock Alerts")):
            done = self.cfab(*args, env=self.env(CFAB_SESSIONS_RECORD="off"))
            assert done.returncode == 0, done.stdout + done.stderr

    @property
    def store_of_records(self):
        from cfab_cli.sessionlib import records

        return records.Records(self.places)

    def records(self) -> list[dict]:
        return self.store_of_records.scan()[0]

    def wait_record(self, probe: Callable[[dict], object] = lambda record: True, limit: float = 10.0) -> dict:
        """Wait until the lab's only record satisfies *probe*."""
        def found():
            records = self.records()
            assert len(records) < 2, records
            return records[0] if records and probe(records[0]) else None
        return wait_for(found, limit, "the record")

    def ran(self, held: "HeldSession", command: str, client: Optional[Client] = None) -> dict:
        """Have a held agent run a command, and hand back how that went."""
        return self.did(held.pid, command, (client or held.first).type)

    def did(self, pid: int, command: str, send: Callable[[str], None]) -> dict:
        count = len(self.agent_log(pid, "ran"))
        send(f"run {command}\r")
        return self.wait_agent("ran", count=count + 1, pid=pid, limit=30)

    def shell(self, before: str = "", after: str = "", reads: bool = True, **options) -> Terminal:
        """An interactive bash whose start-up file reads the runtime's shell.sh."""
        line = f'. "{self.deployed}/shell.sh"\n' if reads else ""
        (self.root / "bashrc").write_text(f"PS1='$ '\nPS2=\n{before}\n{line}{after}\n", encoding="utf-8")
        made = self.terminal("/bin/bash", "--noprofile", "--rcfile", self.root / "bashrc", "-i", **options)
        made.wait_text("$")
        return made

    def start(self, program: str = "claude", *args, runtime=None, **options) -> Terminal:
        """Run the launcher itself on a test terminal."""
        return self.terminal(PYTHON, "-I", "-S", (runtime or SESSIONS_DIR) / "run.py", "start", program, *args, **options)

    def sessions(self) -> list[dict]:
        """The live files of this lab, each with its two processes named whole."""
        found = []
        for path in Path(self.places.live).glob("*.json"):
            try:
                live, written = json.loads(path.read_text(encoding="utf-8", errors="surrogateescape")), path.stat().st_mtime_ns
            except FileNotFoundError:
                # A helper that ends takes its file away at any moment.
                continue
            live["helper"]["boot"] = live["agent"]["boot"]
            found.append((written, live))
        return [live for _written, live in sorted(found, key=lambda each: each[0])]

    def runtime_copy(self, name: str = "runtime", **patches: str) -> Path:
        """A copy of the runtime files, with code added at the end of the modules named in *patches*."""
        target = self.root / name
        shutil.copytree(SESSIONS_DIR, target, ignore=shutil.ignore_patterns("__pycache__"))
        for module, code in patches.items():
            with open(target / "cfab_sessions" / f"{module}.py", "a", encoding="utf-8") as handle:
                handle.write("\n" + code + "\n")
        return target

    def begin(self, name: str = "claude", *args: str, session_id: Optional[str] = None, runtime=SESSIONS_DIR,
              env: Optional[dict] = None, size: tuple = (100, 30), python: str = PYTHON,
              **job) -> "HeldSession":
        """Start a helper as the launcher does, up to the point where it waits for a window."""
        from cfab_cli.sessionlib import launch, records

        env = env or self.env()
        master, slave = os.openpty()
        settings = launch.plain_settings(termios.tcgetattr(slave))
        os.close(master)
        os.close(slave)
        given = {"agent": name, "program": str(self.bin / name), "argv": [name, *args], "cols": size[0],
                 "rows": size[1], "px": [1000, 600], "settings": settings, **job}
        start = launch.Start(session_id or records.new_id(), given, env, python, str(runtime / "run.py"))
        before = os.getcwd()
        os.chdir(self.work)
        try:
            start.begin()
        finally:
            os.chdir(before)
            if start.process is not None:
                self.handles.append(start.process)
                self.clients.append(start.channel)
        return HeldSession(self, start)

    def hold(self, name: str = "claude", *args: str, **options) -> "HeldSession":
        """A held session with its first window and an agent that is ready."""
        held = self.begin(name, *args, **options)
        held.first = held.window(size=options.get("size", (100, 30)))
        held.started()
        return held

    def _held(self) -> list[tuple[str, dict]]:
        """The helpers and agents named by the live files of this lab, each with its start time."""
        found = []
        for path in sorted(Path(self.places.live).glob("*.json")):
            try:
                live = json.loads(path.read_text(encoding="utf-8", errors="surrogateescape"))
            except (OSError, ValueError):
                continue
            boot = live["agent"]["boot"]
            for role in ("helper", "agent"):
                found.append((role, {"pid": live[role]["pid"], "start": live[role]["start"], "boot": boot}))
        return found

    def running(self) -> list[tuple[str, dict]]:
        return [(role, who) for role, who in self._held() if who["pid"] != os.getpid() and procs.alive(who)]

    def end_registered(self) -> None:
        """A session with a record outlives its windows, so the lab ends it by its helper."""
        registered = {record["id"] for record in self.records()}
        for live in self.sessions():
            if live["id"] in registered and live["helper"]["pid"] != os.getpid():
                procs.signal_exact(live["helper"], signal.SIGTERM)

    def close(self) -> list[str]:
        """End everything this lab started; the helpers that had not ended by themselves are named."""
        for each in [*self.terminals, *self.clients]:
            each.close()
        self.end_registered()
        end = time.monotonic() + self.grace
        while self.running() and time.monotonic() < end:
            time.sleep(0.01)
        outlived = []
        for role, who in self.running():
            outlived.append(f"{role} {who['pid']}")
            if procs.alive(who):
                os.kill(who["pid"], signal.SIGKILL)
        for process in self.handles:
            if process.poll() is None:
                process.kill()
            process.wait(timeout=10)
        end = time.monotonic() + 5
        while self.running() and time.monotonic() < end:
            time.sleep(0.01)
        shutil.rmtree(self.runtime_root, ignore_errors=True)
        return outlived
