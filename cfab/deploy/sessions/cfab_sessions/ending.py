"""Ending sessions on request: what to say before it, and the end itself."""

from __future__ import annotations

import os
import signal
import time
from concurrent.futures import ThreadPoolExecutor
from typing import NamedTuple, Optional, Sequence

from . import (CLI_LOCK_WAIT, END_ANSWER_WAIT, GONE_WAIT, KILL_WAIT, LAST_OUTPUT_WAIT, LOOK_EVERY, adapters,
               links, listing, procs, records as records_mod, wire)
from .places import Places

AT_ONCE = 8


class Result(NamedTuple):
    """``how`` is ``ended``, ``forced`` or ``failed``, the last with a reason."""

    id: str
    name: str
    how: str
    reason: Optional[str] = None


def question(entries: Sequence[dict], store: str) -> list[str]:
    """What the user should know before saying yes, one question for all of them."""
    lines = ["End this session?" if len(entries) == 1 else f"End these {len(entries)} sessions?"]
    for entry in entries:
        status = entry.get("status") or {}
        state = status.get("state")
        doing = {"waiting": f", waiting for {status.get('kind') or 'an answer'}", "working": ", working"}
        lines.append(f"  {entry.get('name')}{doing.get(state, '')}")
        lines += [f"    {line}" for line in _active_runs(entry, store)]
        programs = procs.programs_below((entry.get("agent") or {}).get("pid"))
        if programs:
            lines.append(f"    Still running in it: {', '.join(programs)}.")
        if state == "working":
            lines.append("    Subagents inside the agent cannot be seen from here.")
    return [listing.clean(line) for line in lines]


def _active_runs(record: dict, store: str) -> list[str]:
    """The factory runs that go on in this session, by the run's own word or by the session's link."""
    link = record.get("link") or {}
    found = {}
    for place in dict.fromkeys(each for each in (store, link.get("store")) if isinstance(each, str) and each):
        work = links.Work(place)
        try:
            names = sorted(os.listdir(work.runs))
        except OSError:
            continue
        for run_id in names:
            state = links.read_json(os.path.join(work.runs, run_id, "run-state.json"))
            if state.get("status") != "running" or not (run_id == link.get("run_id") or _is_from(record, state)):
                continue
            feature = (work.run(run_id) or {}).get("feature")
            found[run_id] = (f"factory run {run_id[:8]}{f' of {feature}' if feature else ''} ({state.get('phase')}) is "
                             f"still going. It is not cancelled; continue it later with /cfab-factory resume {run_id}.")
    return list(found.values())


def _is_from(record: dict, state: dict) -> bool:
    session = state.get("session")
    if not isinstance(session, dict):
        return False
    if session.get("id"):
        return session["id"] == record["id"]
    talks = record.get("conversation") or {}
    return (session.get("agent") == (record.get("agent") or {}).get("name") and bool(session.get("conversation_id"))
            and session["conversation_id"] in (talks.get("id"), *(talks.get("earlier") or [])))


def end(places: Places, entries: Sequence[dict]) -> list[Result]:
    """End sessions at the same time, each on its own: one that fails does not stop the others."""
    if not entries:
        return []
    with ThreadPoolExecutor(max_workers=min(AT_ONCE, len(entries))) as pool:
        return list(pool.map(lambda entry: _end_safely(places, entry), entries))


def _end_safely(places: Places, entry: dict) -> Result:
    try:
        how, reason = _end(places, entry)
    except (OSError, records_mod.RecordError) as exc:
        how, reason = "failed", str(exc)
    return Result(entry["id"], str(entry.get("name")), how, reason)


def _end(places: Places, entry: dict) -> tuple[str, Optional[str]]:
    store = records_mod.Records(places)
    record = store.read(entry["id"])
    if record.get("connection") != "held":
        return "failed", listing.not_connected(record)
    if record.get("ended"):
        return "failed", f"{record.get('name')} has already ended"
    if _ask_helper(str((record.get("helper") or {}).get("socket"))):
        if not _wait(lambda: store.read(entry["id"]).get("ended"), KILL_WAIT + LAST_OUTPUT_WAIT + GONE_WAIT):
            return "failed", f"{record.get('name')} did not end; its helper goes on trying"
        ended = store.read(entry["id"])["ended"]
        return ("forced" if ended.get("signal") == "SIGKILL" else "ended"), None
    return _end_directly(store, record)


def _ask_helper(path: str) -> bool:
    """Whether the helper has taken it on."""
    connection = wire.command(path, END_ANSWER_WAIT, wire.message("end", "control", by="cli"))
    if connection is None:
        return False
    with connection:
        end, until = wire.WindowEnd(), time.monotonic() + END_ANSWER_WAIT
        while not end.closed and (left := until - time.monotonic()) > 0:
            connection.settimeout(left)
            try:
                data = connection.recv(65536)
            except OSError:
                return False
            if not data:
                return False
            if any(isinstance(message, dict) and message["t"] == "ending" for _kind, message in end.feed(data)):
                return True
    return False


def _end_directly(store: records_mod.Records, record: dict) -> tuple[str, Optional[str]]:
    """Do the helper's work, on the process the record names and on no other that has its number now."""
    agent = record.get("agent")
    if not procs.alive(agent):
        store.settle()
        return "failed", f"{record.get('name')} was not ended by this command: its agent does not run any more"
    adapter = adapters.by_name(agent.get("name"))
    if adapter is None:
        procs.signal_exact(agent, signal.SIGTERM)
    else:
        adapter.ask_to_stop(agent["pid"])
    forced = False
    if not _wait(lambda: not procs.alive(agent), KILL_WAIT):
        forced = procs.signal_exact(agent, signal.SIGKILL, group=True)
        if not _wait(lambda: not procs.alive(agent), GONE_WAIT):
            return "failed", f"{record.get('name')} did not end"

    def change(found: dict) -> bool:
        if (found.get("ended") or {}).get("cause") == "end":
            return False
        records_mod.mark_ended(found, "ended", "end", signal="SIGKILL" if forced else None)
        return True

    store.update(record["id"], change, CLI_LOCK_WAIT)
    return ("forced" if forced else "ended"), None


def _wait(probe, seconds: float) -> bool:
    until = time.monotonic() + seconds
    while not probe():
        if time.monotonic() >= until:
            return False
        time.sleep(LOOK_EVERY)
    return True
