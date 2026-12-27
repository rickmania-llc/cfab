"""The hook's part that touches records: typed commands, and events of sessions without a helper."""

from __future__ import annotations

import socket
import time
from typing import Mapping, Optional

from . import HOOK_LIST_SOON, HOOK_LIST_WAIT, HOOK_LOCK_WAIT, join, links, places, records, wire, work
from .adapters import Adapter
from .commands import Command
from .hooking import STAYS, event_message
from .places import Places

OPENED = "CFAB: session list opened."
NO_WINDOW = ("No window shows this session, so the list cannot be opened in it. Open a session from a terminal with: "
             "cfab sessions open NAME")
NO_ANSWER = ("The helper of this session does not answer, so the list cannot be opened here. Run cfab sessions in "
             "another terminal, and cfab doctor to see what is wrong.")
LIST_LINES = 20


def answer(here: Places, env: Mapping[str, str], adapter: Adapter, form: str, event: dict,
           command: Optional[Command]) -> Optional[str]:
    if command is None:
        _unconnected(here, env, event)
        return None
    if command.name == "sessions":
        note = _open_list(here, env, event)
        return adapter.block(note, form) if note else None

    # Looked up before the record is locked, and only for a command that may use it.
    target = None if work.only_looks(command, False) else links.Work(places.store_path(env)).of_command(command)

    def change(record: dict) -> bool:
        kind = work.command_type(command, record.get("type"))
        if kind is None:
            return False
        changed = records.set_type(record, kind)
        return bool(target and links.place(record, target, "command")) or changed

    session_id = join.register(here, env, conversation=event["conversation"], change=change, wait=HOOK_LOCK_WAIT)
    if session_id is not None:
        connection = join.tell(here, env, session_id, event_message(event), wire.message("record_changed", "control"))
        if connection is not None:
            connection.close()
    return None


def _open_list(here: Places, env: Mapping[str, str], event: dict) -> Optional[str]:
    """Have a window show the list; the note for the agent, which is the list itself when no window can."""
    session_id = join.register(here, env, conversation=event["conversation"], wait=HOOK_LOCK_WAIT)
    if session_id is None:
        return None
    record = records.Records(here).read(session_id)
    if record.get("connection") != "held":
        from . import listing

        return _as_text(here, listing.not_connected(record))
    connection = join.tell(here, env, session_id, event_message(event), wire.message("record_changed", "control"),
                           wire.message("list_requested", "control"))
    text = None
    opened = None
    if connection is not None:
        with connection:
            end, until = wire.WindowEnd(), time.monotonic() + HOOK_LIST_WAIT
            opened = _is_opened(connection, end, time.monotonic() + HOOK_LIST_SOON)
            if opened is None:
                # Making the text takes time too, so it is made while the helper may still answer.
                text = _as_text(here, NO_ANSWER)
                opened = _is_opened(connection, end, until)
    if opened:
        return OPENED
    return text if text and opened is None else _as_text(here, NO_ANSWER if opened is None else NO_WINDOW)


def _is_opened(connection: socket.socket, end: wire.WindowEnd, until: float) -> Optional[bool]:
    """Whether a window took the list, or None when the helper has not said."""
    while not end.closed and (left := until - time.monotonic()) > 0:
        connection.settimeout(left)
        try:
            data = connection.recv(65536)
        except OSError:
            return None
        if not data:
            return None
        for _kind, message in end.feed(data):
            if isinstance(message, dict) and message["t"] == "list_opened":
                return message.get("opened") is True
    return None


def _as_text(here: Places, reason: str) -> str:
    from . import listing

    now = time.time()
    lines = listing.plain(listing.running(here, now), now)[:LIST_LINES]
    return "\n".join([*lines, listing.clean(reason)])


def _unconnected(here: Places, env: Mapping[str, str], event: dict) -> None:
    """Keep the record of a session that has no helper to do it; one that is not registered stays so."""
    session_id = join.find(here, env).session
    if session_id is None:
        return
    store = records.Records(here)

    def change(record: dict) -> bool:
        if record.get("connection") == "held":
            return False
        if event["event"] == "SessionEnd":
            if event["source"] in STAYS:
                return False
            records.mark_ended(record, "ended", "exit")
            return True
        changed = records.revive(record)
        if event["conversation"]:
            changed = records.set_conversation(record, event["conversation"]) or changed
        return changed

    store.update(session_id, change, HOOK_LOCK_WAIT)
