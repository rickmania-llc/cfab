"""A throwaway account for session tests: its folders, its programs, and proof that nothing is left running."""

from __future__ import annotations

import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Callable, Optional, TypeVar

from tests.terminal_model import Terminal

FAKE_AGENTS = Path(__file__).resolve().parent / "fake_agents"
SESSIONS_DIR = Path(__file__).resolve().parents[2] / "deploy" / "sessions"
CLI_ROOT = Path(__file__).resolve().parents[1]
CFAB = [sys.executable, "-c", "from cfab_cli.cli import cli; cli()"]
SYSTEM_PATH = "/usr/bin:/bin"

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
        self.handles: list[subprocess.Popen] = []
        self.terminals: list = []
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
        import json

        root = self.home / ".cfab-branches"
        root.mkdir()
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
        import json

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
        import json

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

    def _held(self) -> list[tuple[str, dict]]:
        """The helpers and agents named by the live files of this lab, each with its start time."""
        import json

        found = []
        for path in sorted(Path(self.places.live).glob("*.json")):
            try:
                live = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            boot = live["agent"]["boot"]
            for role in ("helper", "agent"):
                found.append((role, {"pid": live[role]["pid"], "start": live[role]["start"], "boot": boot}))
        return found

    def running(self) -> list[tuple[str, dict]]:
        from cfab_cli.sessionlib import procs

        return [(role, who) for role, who in self._held() if who["pid"] != os.getpid() and procs.alive(who)]

    def close(self) -> list[str]:
        """End everything this lab started; the helpers that had not ended by themselves are named."""
        from cfab_cli.sessionlib import procs

        for terminal in self.terminals:
            terminal.close()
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
