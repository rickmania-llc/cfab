"""What exists only while a session runs: its live file, the index of agents and the claims."""

from __future__ import annotations

import errno
import fcntl
import hashlib
import json
import os
import socket
import stat
from typing import Optional

from . import LIVE_VERSION, places as places_mod, procs
from .places import Places


class Taken(Exception):
    """A conversation another running session has."""

    def __init__(self, holder: str) -> None:
        super().__init__(f"the conversation is open in session {holder or 'unknown'}")
        self.holder = holder


def live_path(places: Places, session_id: str) -> str:
    return os.path.join(places.live, session_id + ".json")


def make_live(session_id: str, agent: dict, helper: dict, folder: str, *, state_dir: str, store: str,
              start_options: Optional[dict], started_at: str, conversation: Optional[str] = None) -> dict:
    return {
        "live_version": LIVE_VERSION,
        "id": session_id,
        "agent": {key: agent[key] for key in ("name", "pid", "start", "boot")},
        "helper": helper,
        "conversation": conversation,
        "folder": folder,
        "start_options": start_options or {"args": [], "env": {}},
        "state_dir": state_dir,
        "store": store,
        "started_at": started_at,
    }


def write_live(places: Places, live: dict) -> None:
    content = json.dumps(live, indent=2, ensure_ascii=False) + "\n"
    places_mod.write_private(live_path(places, live["id"]), content.encode("utf-8", "surrogateescape"))


def read_live(places: Places, session_id: str) -> Optional[dict]:
    try:
        with open(live_path(places, session_id), encoding="utf-8", errors="surrogateescape") as handle:
            found = json.load(handle)
    except (OSError, ValueError, RecursionError):
        return None
    valid = isinstance(found, dict) and found.get("id") == session_id and all(
        isinstance(found.get(key), dict) for key in ("agent", "helper"))
    return found if valid else None


def all_live(places: Places) -> list[dict]:
    """The live files whose helper still runs."""
    names = [name[:-5] for name in _names(places.live) if name.endswith(".json") and not name.startswith(".")]
    found = (read_live(places, name) for name in names)
    return [live for live in found if live and helper_alive(live)]


def helper_alive(live: dict) -> bool:
    helper = live.get("helper") or {}
    boot = (live.get("agent") or {}).get("boot")
    return procs.alive({"pid": helper.get("pid"), "start": helper.get("start"), "boot": boot})


def index_path(places: Places, agent: dict) -> str:
    return os.path.join(places.procs, f"{agent['pid']}-{agent['start']}")


def write_index(places: Places, agent: dict, session_id: str) -> None:
    places_mod.write_private(index_path(places, agent), session_id.encode("ascii"))


def remove_index(places: Places, agent: dict) -> None:
    _unlink(index_path(places, agent))


def lookup(places: Places, pid: int, start: int) -> Optional[str]:
    """The session of one agent process, by its index entry."""
    try:
        with open(index_path(places, {"pid": pid, "start": start}), encoding="ascii", errors="replace") as handle:
            return handle.read(64).strip() or None
    except OSError:
        return None


def same_store(one: str, other: str) -> bool:
    """Compared as written: the default store is a link, and a branch switch points it elsewhere."""
    return os.path.abspath(one) == os.path.abspath(other)


def claim_path(places: Places, agent_name: str, conversation: str) -> str:
    digest = hashlib.sha256(conversation.encode("utf-8", "surrogateescape")).hexdigest()[:32]
    return os.path.join(places.claims, f"{agent_name}-{digest}")


class Claim:
    """A conversation held for as long as this process lives, or until it is released."""

    def __init__(self, places: Places, agent_name: str, conversation: str, session_id: str) -> None:
        self.conversation = conversation
        self.path = claim_path(places, agent_name, conversation)
        self._handle = _lock_current(self.path)
        os.ftruncate(self._handle, 0)
        os.pwrite(self._handle, session_id.encode("ascii"), 0)

    def release(self) -> None:
        if self._handle >= 0:
            _unlink(self.path)
            os.close(self._handle)
            self._handle = -1


def lingers(places: Places, agent_name: str, conversation: str) -> bool:
    """Whether a session that is over still has the conversation, because what its agent left still runs."""
    path = claim_path(places, agent_name, conversation)
    if not os.path.exists(path):
        return False
    try:
        handle = _lock_current(path)
    except Taken as exc:
        return read_live(places, exc.holder) is None
    except OSError:
        return False
    _unlink(path)
    os.close(handle)
    return False


def _lock_current(path: str) -> int:
    """Lock the file that has this name now: its last holder may have removed the one that was opened."""
    while True:
        handle = os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            holder = os.pread(handle, 64, 0).decode("ascii", "replace").strip()
            os.close(handle)
            if exc.errno in (errno.EAGAIN, errno.EACCES):
                raise Taken(holder) from None
            raise
        try:
            if os.path.samestat(os.fstat(handle), os.stat(path)):
                return handle
        except FileNotFoundError:
            pass
        os.close(handle)


def _names(folder: str) -> list[str]:
    try:
        return sorted(os.listdir(folder))
    except OSError:
        return []


def _unlink(path: str) -> bool:
    try:
        os.unlink(path)
        return True
    except OSError:
        return False


def _is_socket(path: str) -> bool:
    try:
        return stat.S_ISSOCK(os.lstat(path).st_mode)
    except OSError:
        return False


def _owner_alive(places: Places, stem: str) -> bool:
    """Whether the session or the process a file is named after still runs."""
    pid, dash, start = stem.partition("-")
    if dash:
        return not (pid.isdigit() and start.isdigit()) or procs.alive(
            {"pid": int(pid), "start": int(start), "boot": procs.boot_id()})
    live = read_live(places, stem)
    if live is None and os.path.lexists(live_path(places, stem)):
        # A file that cannot be read says nothing about its helper, whose socket does.
        return _answers(places.socket(stem))
    return live is not None and helper_alive(live)


def _answers(path: str) -> bool:
    with socket.socket(socket.AF_UNIX) as probe:
        probe.setblocking(False)
        try:
            probe.connect(path)
        except BlockingIOError:
            return True
        except OSError:
            return False
    return True


def contact_path(places: Places, agent_name: str) -> str:
    return os.path.join(places.agents, agent_name + ".json")


def note_silence(places: Places, agent_name: str, session_id: str, now: str) -> None:
    """Write down that an agent's hook does not arrive, for the check to report."""
    facts = {"agent": agent_name, "silent_since": now, "session": session_id}
    places_mod.write_private(contact_path(places, agent_name), (json.dumps(facts, indent=2) + "\n").encode())


def note_contact(places: Places, agent_name: str) -> None:
    _unlink(contact_path(places, agent_name))


def silent_since(places: Places, agent_name: str) -> Optional[str]:
    try:
        with open(contact_path(places, agent_name), encoding="utf-8") as handle:
            found = json.load(handle)
    except (OSError, ValueError, RecursionError):
        return None
    since = found.get("silent_since") if isinstance(found, dict) else None
    return since if isinstance(since, str) else None


def leftovers(places: Places) -> list[str]:
    """The files of helpers and agents that are gone. A live file is written before its socket is made."""
    named = [(places.live, name) for name in _names(places.live) if "." in name and not name.startswith(".")]
    named += [(places.runtime, name) for name in _names(places.runtime)
              if name.endswith(".sock") and _is_socket(os.path.join(places.runtime, name))]
    named += [(places.procs, name) for name in _names(places.procs) if not name.startswith(".")]
    return [os.path.join(folder, name) for folder, name in named
            if not _owner_alive(places, name.split(".", 1)[0])]


def sweep(places: Places) -> int:
    """Remove what is left of sessions that are gone, claims nobody holds included."""
    removed = sum(_unlink(path) for path in leftovers(places))
    for name in _names(places.claims):
        path = os.path.join(places.claims, name)
        try:
            handle = _lock_current(path)
        except (Taken, OSError):
            continue
        _unlink(path)
        os.close(handle)
    return removed
