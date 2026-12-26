"""Which session a process belongs to: asked by the hook, the CLI and factory bookkeeping."""

from __future__ import annotations

import os
from typing import Mapping, NamedTuple, Optional

from . import adapters, live as live_mod, places as places_mod, procs, records as records_mod
from .places import Places


class Above(NamedTuple):
    """What stands above a process: the session's own process, or an agent that no session is known of."""

    session: Optional[str] = None
    agent: Optional[dict] = None
    inside_another: bool = False


def _who(pid: int, name: str) -> Optional[dict]:
    found = procs.identity(pid)
    return None if found is None else {"name": name, **found}


def look_up(places: Places, pid: Optional[int] = None) -> Above:
    """Walk up to the nearest known process. An agent between it and the caller has a session of its own, or none.

    A script in the agent's place is no agent itself, so the first agent below it is still the session's.
    """
    between: list[tuple[int, str]] = []
    for above in procs.ancestors(os.getpid() if pid is None else pid):
        start = procs.start_time(above)
        session = live_mod.lookup(places, above, start) if start is not None else None
        adapter = adapters.of_process(above)
        if session is not None:
            return Above(session, inside_another=len(between) > (0 if adapter else 1))
        if adapter is not None:
            between.append((above, adapter.name))
    return Above(agent=_who(*between[0])) if between else Above()


def held_above(places: Places) -> bool:
    """Whether this process runs in the terminal of a held session, however deep below it."""
    for above in procs.ancestors(os.getpid()):
        start = procs.start_time(above)
        session = live_mod.lookup(places, above, start) if start is not None else None
        live = live_mod.read_live(places, session) if session else None
        if live is not None and live_mod.helper_alive(live):
            return True
    return False


def _belongs(places: Places, environ: Mapping[str, str], state_dir: str, store: str) -> bool:
    """A process with another store or another place for records was set apart on purpose, as tests are."""
    return live_mod.same_store(state_dir, places.state) and live_mod.same_store(store, places_mod.store_path(environ))


def _record(places: Places, session_id: str) -> Optional[dict]:
    try:
        return records_mod.Records(places).read(session_id)
    except records_mod.RecordError:
        return None


def is_own(places: Places, environ: Mapping[str, str], session_id: str) -> bool:
    """Whether a known session keeps its records and its store where this process does."""
    live = live_mod.read_live(places, session_id)
    if live is not None:
        return _belongs(places, environ, str(live.get("state_dir")), str(live.get("store")))
    record = _record(places, session_id)
    if record is None:
        return False
    theirs = procs.environ((record.get("agent") or {}).get("pid") or 0)
    return theirs is not None and _belongs(places, environ, places_mod.resolve(theirs).state,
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
    if session is None:
        return above
    return Above(session) if is_own(places, environ, session) else Above()
