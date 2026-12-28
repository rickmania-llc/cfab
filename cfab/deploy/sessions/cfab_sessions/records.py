"""The record of a registered session: one JSON file, changed under its own lock and swapped in whole."""

from __future__ import annotations

import errno
import fcntl
import json
import os
import re
import time
from datetime import datetime, timezone
from typing import Callable, Optional

from . import LOCK_POLL, RECORD_VERSION, places as places_mod, procs
from .places import Places

ID_FORM = re.compile(r"[0-9a-f]{16}")
WORK_KEYS = ("feature", "roadmap", "epic", "project")
TITLE_LIMIT = 200
# What the code looks into; the place in the record and the kind of value that may stand there.
SHAPES = {("given_name",): str,
          ("cfab_name",): dict, ("cfab_name", "name"): str, ("cfab_name", "over"): str,
          ("agent",): dict, ("helper",): dict, ("conversation",): dict, ("conversation", "earlier"): list,
          ("start_options",): dict, ("start_options", "args"): list, ("start_options", "env"): dict,
          ("status",): dict, ("status", "state"): str, ("status", "kind"): str, ("windows",): dict, ("ended",): dict,
          ("link",): dict, ("link", "did"): list, ("earlier_types",): list, ("earlier_links",): list,
          ("earlier_runs",): list}


class RecordError(Exception):
    """A record that cannot be read or changed."""


class Missing(RecordError):
    pass


class Unreadable(RecordError):
    pass


class Busy(RecordError):
    """Somebody else held the record's lock for the whole wait."""


class Newer(RecordError):
    """The record was written by a later version, which this one must not overwrite."""


class Exists(RecordError):
    pass


def new_id() -> str:
    return os.urandom(8).hex()


def is_id(value: object) -> bool:
    return isinstance(value, str) and ID_FORM.fullmatch(value) is not None


def timestamp(seconds: Optional[float] = None) -> str:
    moment = datetime.fromtimestamp(time.time() if seconds is None else seconds, timezone.utc)
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def seconds_of(stamp: object) -> Optional[float]:
    if not isinstance(stamp, str):
        return None
    try:
        return datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp()
    except ValueError:
        return None


def new_record(session_id: str, agent: dict, folder: str, *, connection: str, helper: Optional[dict] = None,
               conversation: Optional[str] = None, start_options: Optional[dict] = None,
               started_at: Optional[str] = None, windows: int = 0) -> dict:
    """A complete record with no type and no link yet."""
    now = timestamp()
    state = "idle" if connection == "held" else "unknown"
    record = {
        "record_version": RECORD_VERSION,
        "id": session_id,
        "revision": 1,
        "name": "",
        "given_name": None,
        "cfab_name": None,
        "agent": {key: agent[key] for key in ("name", "pid", "start", "boot")},
        "conversation": {"id": conversation, "earlier": []},
        "folder": folder,
        "start_options": start_options or {"args": [], "env": {}},
        "type": None,
        "earlier_types": [],
        "link": None,
        "earlier_links": [],
        "status": {"state": state, "kind": None, "report": None, "source": "none", "since": now},
        "connection": connection,
        "helper": helper,
        "windows": {"open": windows},
        "started_at": started_at or now,
        "registered_at": now,
        "updated_at": now,
        "ended": None,
        "earlier_runs": [],
    }
    record["name"] = build_name(record)
    return record


def from_live(live: dict) -> dict:
    """The first record of a held session, from what its helper wrote when it started."""
    return new_record(live["id"], live["agent"], live["folder"], connection="held", helper=live["helper"],
                      conversation=live.get("conversation"), start_options=live.get("start_options"),
                      started_at=live.get("started_at"), windows=1)


def set_conversation(record: dict, conversation: str) -> bool:
    """Make *conversation* the present one, and keep each earlier one once."""
    found = record.setdefault("conversation", {})
    current = found.get("id")
    if current == conversation:
        return False
    earlier = [each for each in found.get("earlier") or [] if each not in (conversation, current)]
    found.update(id=conversation, earlier=earlier + ([current] if current else []))
    return True


def mark_ended(record: dict, how: str, cause: str, exit_code: Optional[int] = None,
               signal: Optional[str] = None, now: Optional[str] = None) -> None:
    moment = now or timestamp()
    source = (record.get("status") or {}).get("source") or "none"
    record["ended"] = {"at": moment, "how": how, "cause": cause, "exit_code": exit_code, "signal": signal}
    record["status"] = {"state": "ended", "kind": None, "report": None, "source": source, "since": moment}
    record["windows"] = {**(record.get("windows") or {}), "open": 0}


def revive(record: dict) -> bool:
    """Take back an end that a message from the same process has disproved."""
    if not record.get("ended"):
        return False
    record["ended"] = None
    record["status"] = {"state": "unknown", "kind": None, "report": None, "source": "none", "since": timestamp()}
    return True


def work_name(link: Optional[dict]) -> str:
    """The shortest name of the linked work, or an empty string."""
    if not link:
        return ""
    for key in WORK_KEYS:
        if link.get(key):
            return str(link[key])
    return str(link.get("run_id") or "")[:8]


def title(value: object) -> Optional[str]:
    """A name from outside as one short printable line, or None when nothing is left of it."""
    if not isinstance(value, str):
        return None
    return "".join(char for char in value if char.isprintable()).strip()[:TITLE_LIMIT] or None


def build_name(record: dict) -> str:
    """The name the user gave last, in CFAB or in the agent, else one made from its type and work."""
    # A helper of 1.0.3 leaves the key from CFAB behind, so only the comparison tells which of the two is newer.
    own, given = record.get("cfab_name") or {}, record.get("given_name")
    if own.get("name") and (not given or given == own.get("over")):
        return own["name"]
    return given or made_name(record)


def set_cfab_name(record: dict, name: Optional[str]) -> bool:
    """Name the session in CFAB, over the name the agent has for it now; None takes that name away."""
    if name is None and not record.get("cfab_name") or name is not None and name == record.get("name"):
        return False
    record["cfab_name"] = None if name is None else {"name": name, "over": record.get("given_name")}
    record["name"] = build_name(record)
    return True


def set_given_name(record: dict, name: object) -> bool:
    """Take over the name the agent has for the session. A new one is newer than the name from CFAB; none is not."""
    given = title(name)
    if record.get("given_name") == given:
        return False
    if given and record.get("cfab_name") and given != record["cfab_name"].get("over"):
        record["cfab_name"] = None
    record["given_name"] = given
    record["name"] = build_name(record)
    return True


def made_name(record: dict) -> str:
    work = work_name(record.get("link")) or os.path.basename(str(record.get("folder") or "").rstrip("/")) or "/"
    return f"{record.get('type') or (record.get('agent') or {}).get('name') or 'session'}: {work}"


def set_type(record: dict, kind: str, now: Optional[str] = None) -> bool:
    """Make *kind* the session's type and remember the one it had."""
    current = record.get("type")
    if current == kind:
        return False
    if current:
        record.setdefault("earlier_types", []).append({"type": current, "until": now or timestamp()})
    record["type"] = kind
    record["name"] = build_name(record)
    return True


def set_link(record: dict, link: Optional[dict], now: Optional[str] = None) -> None:
    """Replace the link, keeping the old one with the time it ended."""
    current = record.get("link")
    if current:
        record.setdefault("earlier_links", []).append({**current, "until": now or timestamp()})
    record["link"] = link
    record["name"] = build_name(record)


def is_live(record: dict) -> bool:
    """The one rule for every reader: a held session lives by its helper, another by its agent."""
    if record.get("ended"):
        return False
    agent = record.get("agent") or {}
    if record.get("connection") == "held":
        helper = record.get("helper") or {}
        return procs.alive({"pid": helper.get("pid"), "start": helper.get("start"), "boot": agent.get("boot")})
    return procs.alive(agent)


class Records:
    """The records of one state directory."""

    def __init__(self, places: Places) -> None:
        self.places = places

    def path(self, session_id: str) -> str:
        if not is_id(session_id):
            raise Missing("not a session's ID")
        return os.path.join(self.places.records, session_id + ".json")

    def exists(self, session_id: str) -> bool:
        return os.path.exists(self.path(session_id))

    def read(self, session_id: str) -> dict:
        return self._load(self.path(session_id), session_id)

    @staticmethod
    def _load(path: str, session_id: str) -> dict:
        try:
            with open(path, encoding="utf-8", errors="surrogateescape") as handle:
                found = json.load(handle)
        except FileNotFoundError:
            raise Missing(f"there is no record {session_id}") from None
        except (OSError, ValueError, RecursionError) as exc:
            raise Unreadable(f"the record {session_id} cannot be read ({type(exc).__name__})") from None
        if not isinstance(found, dict) or found.get("id") != session_id:
            raise Unreadable(f"the record {session_id} is not valid")
        wrong = _misshapen(found)
        if wrong and not _is_newer(found):
            raise Unreadable(f"the record {session_id} is not valid")
        for *above, key in wrong:
            # A later version may mean something else by a name, so what it says there is not known here.
            holder = found[above[0]] if above else found
            holder.pop(key, None)
        return found

    def scan(self) -> tuple[list[dict], list[str]]:
        """Every readable record, and the IDs of those that are not."""
        try:
            names = sorted(os.listdir(self.places.records))
        except OSError:
            return [], []
        found: list[dict] = []
        unreadable: list[str] = []
        for name in names:
            session_id, extension = os.path.splitext(name)
            if extension != ".json" or name.startswith("."):
                continue
            try:
                found.append(self._load(os.path.join(self.places.records, name), session_id))
            except Missing:
                continue
            except Unreadable:
                unreadable.append(session_id)
        return found, unreadable

    def create(self, record: dict) -> None:
        """Write a new record; a link instead of a rename, so one that is there is never replaced."""
        path = self.path(record["id"])
        temporary = places_mod.temporary_file(path, _encode(record))
        try:
            os.link(temporary, path)
        except FileExistsError:
            raise Exists(f"there is a record {record['id']} already") from None
        finally:
            os.unlink(temporary)

    def update(self, session_id: str, change: Callable[[dict], object], wait: float = 0.0) -> dict:
        """Apply *change* to the newest content under the lock; a change that returns False writes nothing."""
        path = self.path(session_id)
        with self._lock(path, wait):
            record = self._load(path, session_id)
            if _is_newer(record):
                raise Newer(f"the record {session_id} was written by a newer version")
            if change(record) is False:
                return record
            revision = record.get("revision")
            record["revision"] = (revision if isinstance(revision, int) else 0) + 1
            record["updated_at"] = timestamp()
            places_mod.write_private(path, _encode(record))
            return record

    def remove(self, session_id: str, wait: float = 0.0, allowed: Optional[Callable[[dict], bool]] = None) -> bool:
        """Delete a record and its lock file, after *allowed* agreed to the newest content."""
        path = self.path(session_id)
        with self._lock(path, wait) as lock_path:
            if allowed is not None and not allowed(self._load(path, session_id)):
                return False
            os.unlink(path)
            os.unlink(lock_path)
        return True

    def settle(self) -> list[str]:
        """Write down the end of every session whose process is gone. Nobody else writes these causes."""
        settled = []
        for record in self.scan()[0]:
            if record.get("ended") or is_live(record) or _is_newer(record):
                continue
            try:
                if self.update(record["id"], _settle).get("ended"):
                    settled.append(record["id"])
            except (RecordError, OSError):
                continue
        return settled

    def _lock(self, path: str, wait: float) -> "Lock":
        if not os.path.exists(path):
            raise Missing(f"there is no record {os.path.basename(path)[:-5]}")
        return Lock(path[:-5] + ".lock", wait)


def _is_newer(record: dict) -> bool:
    version = record.get("record_version")
    return not isinstance(version, int) or version > RECORD_VERSION


def _misshapen(record: dict) -> list[tuple[str, ...]]:
    """The places where a value of another kind stands than the code expects, the inner ones first."""
    wrong = []
    for place, kind in reversed(SHAPES.items()):
        value: object = record
        for key in place:
            value = value.get(key) if isinstance(value, dict) else None
        if value is not None and not isinstance(value, kind):
            wrong.append(place)
    return wrong


def _settle(record: dict) -> bool:
    if record.get("ended") or is_live(record):
        return False
    if (record.get("agent") or {}).get("boot") != procs.boot_id():
        cause = "computer_stopped"
    else:
        cause = "helper_gone" if record.get("connection") == "held" else "gone"
    mark_ended(record, "unexpected", cause)
    return True


def _encode(record: dict) -> bytes:
    return (json.dumps(record, indent=2, ensure_ascii=False) + "\n").encode("utf-8", "surrogateescape")


class Lock:
    """An exclusive lock that gives up after *wait* seconds, at once with none."""

    def __init__(self, path: str, wait: float) -> None:
        self.path = path
        self.wait = wait
        self.handle = -1

    def __enter__(self) -> str:
        self.handle = os.open(self.path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
        limit = time.monotonic() + self.wait
        while True:
            try:
                fcntl.flock(self.handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return self.path
            except OSError as exc:
                if exc.errno not in (errno.EAGAIN, errno.EACCES) or time.monotonic() >= limit:
                    os.close(self.handle)
                    raise Busy("the record is in use") from None
            time.sleep(LOCK_POLL)

    def __exit__(self, *_exc: object) -> None:
        os.close(self.handle)
