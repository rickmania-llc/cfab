"""Which session a process belongs to, and how a session gets its record: for the hook, the CLI and bookkeeping."""

from __future__ import annotations

import os
from typing import Callable, Mapping, Optional

from . import CLI_LOCK_WAIT, NOTE_LOCK_WAIT, TELL_WAIT, adapters, links, live as live_mod, places as places_mod, procs
from . import records as records_mod, wire, work
from .ancestry import Above, belongs, look_up
from .places import Places

Change = Callable[[dict], object]


def _record(places: Places, session_id: str) -> Optional[dict]:
    try:
        return records_mod.Records(places).read(session_id)
    except records_mod.RecordError:
        return None


def is_own(places: Places, environ: Mapping[str, str], session_id: str) -> bool:
    """Whether a known session keeps its records and its store where this process does."""
    live = live_mod.read_live(places, session_id)
    if live is not None:
        return belongs(places, environ, str(live.get("state_dir")), str(live.get("store")))
    record = _record(places, session_id)
    if record is None:
        return False
    return _agents_own(places, environ, (record.get("agent") or {}).get("pid") or 0)


def _agents_own(places: Places, environ: Mapping[str, str], pid: int) -> bool:
    theirs = procs.environ(pid) if pid else None
    return theirs is not None and belongs(places, environ, places_mod.resolve(theirs).state,
                                          places_mod.store_path(theirs))


def _by_conversation(places: Places, environ: Mapping[str, str], agent: Optional[dict]) -> Optional[str]:
    """The live session whose present conversation the environment names. *agent* is one that is known to be above."""
    named = {each.name: environ[each.conversation_env] for each in adapters.all_adapters()
             if environ.get(each.conversation_env)}
    if not named:
        return None
    running = [(live["id"], live.get("agent") or {}, live.get("conversation")) for live in live_mod.all_live(places)]
    known = {session for session, _agent, _conversation in running}
    running += [(record["id"], record.get("agent") or {}, (record.get("conversation") or {}).get("id"))
                for record in records_mod.Records(places).scan()[0]
                if record["id"] not in known and records_mod.is_live(record)]
    for session, who, conversation in running:
        if conversation and named.get(who.get("name")) == conversation:
            if agent is None or (who.get("pid"), who.get("start")) == (agent["pid"], agent["start"]):
                return session
    return None


def find(places: Places, environ: Mapping[str, str], pid: Optional[int] = None) -> Above:
    """The caller's session, else the agent above it that has none yet, else nothing."""
    above = look_up(places, pid)
    if above.inside_another:
        return Above()
    session = above.session or _by_conversation(places, environ, above.agent)
    if session is not None:
        return Above(session) if is_own(places, environ, session) else Above()
    if above.agent is not None and not _agents_own(places, environ, above.agent["pid"]):
        return Above()
    return above


def register(places: Places, environ: Mapping[str, str], *, conversation: Optional[str] = None,
             change: Optional[Change] = None, wait: float = 0.0, pid: Optional[int] = None) -> Optional[str]:
    """Give the caller's session its record, and apply *change* to it. None when the caller has no session."""
    above = find(places, environ, pid)
    if above.session is None and above.agent is None:
        return None
    if places_mod.unusable(places):
        return None
    if above.session is not None:
        return _record_held(places, above.session, conversation, change, wait)
    return _record_unconnected(places, environ, above.agent, conversation, change, wait)  # type: ignore[arg-type]


def _record_held(places: Places, session_id: str, conversation: Optional[str], change: Optional[Change],
                 wait: float) -> Optional[str]:
    store = records_mod.Records(places)
    live = live_mod.read_live(places, session_id)
    if live is not None and not store.exists(session_id):
        record = records_mod.from_live(live)
        _adjust(record, conversation, change)
        try:
            store.create(record)
            return session_id
        except records_mod.Exists:
            pass
    _update(store, session_id, conversation, change, wait)
    return session_id


def _adjust(record: dict, conversation: Optional[str], change: Optional[Change]) -> bool:
    """Everything a caller knows about a session, in one write. Whoever calls from a session shows that it lives."""
    changed = record.get("connection") != "held" and records_mod.revive(record)
    if conversation:
        changed = records_mod.set_conversation(record, conversation) or changed
    if change is not None:
        changed = change(record) is not False or changed
    return changed


def _update(store: records_mod.Records, session_id: str, conversation: Optional[str], change: Optional[Change],
            wait: float) -> None:
    """Change a record, but do not wait for its lock when there is nothing to write."""
    if _adjust(store.read(session_id), conversation, change):
        store.update(session_id, lambda record: _adjust(record, conversation, change), wait)


def _record_unconnected(places: Places, environ: Mapping[str, str], agent: dict, conversation: Optional[str],
                        change: Optional[Change], wait: float) -> Optional[str]:
    """A record for an agent that runs without a helper. Its lock keeps two callers from making one each."""
    adapter = adapters.by_name(agent["name"])
    arguments = adapter.arguments_of(agent["pid"]) if adapter else None
    if adapter is None or arguments is None or not adapter.is_session(arguments):
        return None
    store = records_mod.Records(places)
    conversation = conversation or environ.get(adapter.conversation_env) or None
    with records_mod.Lock(live_mod.index_path(places, agent) + ".lock", wait):
        session_id = live_mod.lookup(places, agent["pid"], agent["start"])
        if session_id is None or not store.exists(session_id):
            session_id = records_mod.new_id()
            record = records_mod.new_record(
                session_id, agent, procs.folder(agent["pid"]) or "/", connection="not_connected",
                conversation=conversation, start_options=adapter.kept_options(arguments, procs.environ(agent["pid"])),
                started_at=records_mod.timestamp(procs.started_at(agent["start"])))
            if change is not None:
                change(record)
            store.create(record)
            live_mod.write_index(places, agent, session_id)
            return session_id
    _update(store, session_id, conversation, change, wait)
    return session_id


def tell(places: Places, environ: Mapping[str, str], session_id: str, *messages: bytes, timeout: float = TELL_WAIT):
    """Send a helper commands without waiting for an answer. The open connection, or None without a helper."""
    live = live_mod.read_live(places, session_id)
    if live is None:
        return None
    return wire.command(str((live.get("helper") or {}).get("socket")), timeout, *messages)


def register_call(environ: Mapping[str, str]) -> None:
    """What every counting call of the CLI does before its own work."""
    _change_own(environ, lambda _record: False, CLI_LOCK_WAIT)


def link_call(environ: Mapping[str, str], verb: str, names: Mapping[str, object], *, wrote: bool) -> None:
    """Link the caller's session to what a verb of the CLI has just written."""
    if verb not in work.VERBS:
        return
    kind, session_type = work.VERBS[verb]
    if not wrote and kind != "run":
        return
    store = links.Work(places_mod.store_path(environ))

    def change(record: dict) -> bool:
        target = store.of_call(kind, names, record.get("link"))
        did = "run" if verb == "run resume" else verb
        changed = links.place(record, target, "cli", did) if target else kind == "gone" and links.add_did(record, did)
        return (not record.get("type") and records_mod.set_type(record, session_type)) or changed

    _change_own(environ, change, CLI_LOCK_WAIT)


def note_run(environ: Mapping[str, str], run_id: str, epic: Optional[str], feature: Optional[str]) -> None:
    """Make the caller's session a factory session of this run."""
    target = links.Work(places_mod.store_path(environ)).run(run_id, epic, feature, trusted=True)

    def change(record: dict) -> bool:
        changed = records_mod.set_type(record, "factory")
        return bool(target and links.place(record, target, "run", "run")) or changed

    _change_own(environ, change, NOTE_LOCK_WAIT)


def _change_own(environ: Mapping[str, str], change: Change, wait: float) -> None:
    places = places_mod.resolve(environ)
    session_id = register(places, environ, change=change, wait=wait)
    if session_id is not None:
        _close(tell(places, environ, session_id, wire.message("record_changed", "control")))


def _close(connection: Optional[object]) -> None:
    if connection is not None:
        connection.close()  # type: ignore[attr-defined]
