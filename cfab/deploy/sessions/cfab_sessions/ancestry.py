"""What stands above a process. The hook asks this for every message, so nothing about records is loaded here."""

from __future__ import annotations

import os
from typing import Mapping, NamedTuple, Optional

from . import adapters, live as live_mod, places as places_mod, procs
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


def nearest_agent() -> Optional[dict]:
    """The agent that runs this process, whatever else stands above it."""
    for above in procs.ancestors(os.getpid()):
        adapter = adapters.of_process(above)
        if adapter is not None:
            return _who(above, adapter.name)
    return None


def held_above(places: Places) -> bool:
    """Whether this process runs in the terminal of a held session, however deep below it."""
    for above in procs.ancestors(os.getpid()):
        start = procs.start_time(above)
        session = live_mod.lookup(places, above, start) if start is not None else None
        live = live_mod.read_live(places, session) if session else None
        if live is not None and live_mod.helper_alive(live):
            return True
    return False


def belongs(places: Places, environ: Mapping[str, str], state_dir: str, store: str) -> bool:
    """A process with another store or another place for records was set apart on purpose, as tests are."""
    return live_mod.same_store(state_dir, places.state) and live_mod.same_store(store, places_mod.store_path(environ))


def own_live(places: Places, environ: Mapping[str, str], session_id: str) -> Optional[dict]:
    """A held session's live file, when the session keeps its records and its store where this process does."""
    live = live_mod.read_live(places, session_id)
    if live is None or not live_mod.helper_alive(live):
        return None
    return live if belongs(places, environ, str(live.get("state_dir")), str(live.get("store"))) else None
