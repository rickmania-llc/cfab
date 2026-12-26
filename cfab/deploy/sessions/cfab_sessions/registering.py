"""The hook's part that touches records: typed commands, and events of sessions without a helper."""

from __future__ import annotations

from typing import Mapping, Optional

from . import HOOK_LOCK_WAIT, join, links, places, records, wire, work
from .adapters import Adapter
from .commands import Command
from .hooking import STAYS, event_message
from .places import Places


def answer(here: Places, env: Mapping[str, str], adapter: Adapter, form: str, event: dict,
           command: Optional[Command]) -> Optional[str]:
    if command is None:
        _unconnected(here, env, event)
        return None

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
