"""What the hook does with one event of an agent. Record code is loaded only when a record is concerned."""

from __future__ import annotations

import hashlib
import json
import os
import select
import signal
import socket
from typing import Mapping, Optional

from . import (HOOK_LIMIT, HOOK_LOCK_WAIT, INPUT_LIMIT, PARENT_EVERY, REQUESTS, adapters, ancestry, commands,
               live as live_mod, places as places_mod, wire)
from .ancestry import Above
from .places import Places

MESSAGES = ("UserPromptSubmit", "PreInvocation")
EVENTS = (*MESSAGES, "SessionStart", "SessionEnd")
# The form of the hook that stands in where an agent's better event does not arrive.
FALLBACK = "native"
STAYS = ("clear", "resume")
PLAN = "ExitPlanMode"


def answer(agent: str, form: str, raw: bytes, environ: Optional[Mapping[str, str]] = None) -> Optional[str]:
    """Handle one event; the text that stops the message, or None to say nothing."""
    env = os.environ if environ is None else environ
    adapter = adapters.by_name(agent)
    if adapter is None or env.get("CFAB_SESSIONS_RECORD") == "off":
        return None
    given = json.loads(raw)
    # What is no message must not come near the code that registers, nor must a helper agent's own events.
    if _event_name(given) in adapter.asking_events:
        return _ask(env, adapter, given)
    if _event_name(given) in adapter.work_events:
        return _tell_work(env, adapter, given)
    if adapter.is_from_helper(given):
        return None
    event = adapter.read_event(given)
    if event["event"] not in EVENTS:
        return None
    here = places_mod.resolve(env)
    above = ancestry.look_up(here)
    if above.inside_another or (above.session is None and above.agent is None):
        return None
    if form == FALLBACK and not _is_needed(here, given, event["prompt"] or ""):
        return None
    if form and form != FALLBACK:
        _remember(here, {"first": True})
    command = commands.read(event["prompt"], adapter.command_prefix) if event["event"] in MESSAGES else None
    if command is None and _only_tells(here, env, above, event):
        return None
    from . import registering

    return registering.answer(here, env, adapter, form, event, command)


def _event_name(given: object) -> object:
    return given.get("hook_event_name") or given.get("hookEventName") if isinstance(given, dict) else None


def _ask(env: Mapping[str, str], adapter: adapters.Adapter, given: dict) -> Optional[str]:
    """Give a request to the helper and wait for the user's answer; None lets the agent ask in its terminal."""
    request = adapter.read_request(given)
    live = _live_above(env)
    if request is None or live is None:
        return None
    connection = wire.command(live["helper"]["socket"], HOOK_LOCK_WAIT)
    if connection is None:
        return None
    with connection:
        connection.settimeout(HOOK_LIMIT)
        end = wire.WindowEnd()
        while end.welcome is None:
            if end.closed or not (data := connection.recv(65536)):
                return None
            end.feed(data)
        if REQUESTS not in end.welcome["features"]:
            return None
        if request["tool"] == PLAN:
            connection.sendall(wire.message("work", "control", event="tool", of=request["of"], tool=PLAN))
            return None
        name = os.urandom(8).hex()
        connection.sendall(_request_message(name, request, given))
        answer = _wait_for_answer(connection, end, name)
    return None if answer is None else adapter.decide(given, answer)


def _tell_work(env: Mapping[str, str], adapter: adapters.Adapter, given: dict) -> None:
    """News for the helper, without waiting whether it reads them."""
    from .requests import size_of

    work = adapter.read_work(given)
    if work is not None and size_of(work) > INPUT_LIMIT:
        work.pop("input", None)
    live = _live_above(env) if work is not None else None
    if live is not None:
        connection = wire.command(live["helper"]["socket"], HOOK_LOCK_WAIT, wire.message("work", "control", **work))
        if connection is not None:
            connection.close()


def _live_above(env: Mapping[str, str]) -> Optional[dict]:
    """The live file of the session this hook runs in, when that has a helper of the same account and store."""
    here = places_mod.resolve(env)
    above = ancestry.look_up(here)
    if above.inside_another or above.session is None:
        return None
    return ancestry.own_live(here, env, above.session)


def _request_message(name: str, request: dict, given: dict) -> bytes:
    from .requests import size_of

    fits = size_of(request["input"]) <= INPUT_LIMIT
    conversation = given.get("session_id")
    return wire.message("request", "control", request=name, kind=request["kind"], tool=request["tool"],
                        input=request["input"] if fits else None, of=request["of"],
                        conversation=conversation if isinstance(conversation, str) else None)


def _wait_for_answer(connection: socket.socket, end: wire.WindowEnd, name: str) -> Optional[dict]:
    """The answer, or None for every other end. The hook's own time limit counts until the helper holds the request."""
    parent = os.getppid()
    while True:
        # A parent that is gone sends no signal, so it is looked for.
        if select.select([connection], [], [], PARENT_EVERY)[0]:
            data = connection.recv(65536)
            if not data:
                return None
            for _kind, message in end.feed(data):
                if not isinstance(message, dict) or message.get("request") != name:
                    continue
                if message["t"] == "held":
                    signal.setitimer(signal.ITIMER_REAL, 0)
                elif message["t"] == "decision":
                    answer = message.get("answer")
                    return answer if isinstance(answer, dict) else None
        if os.getppid() != parent:
            return None


def _only_tells(here: Places, env: Mapping[str, str], above: Above, event: dict) -> bool:
    """An ordinary event is news for a helper and for nobody else. False when a record is without a helper."""
    if above.session is None:
        return True
    live = live_mod.read_live(here, above.session)
    if live is None:
        return False
    if ancestry.own_live(here, env, above.session) is not None:
        connection = wire.command(live["helper"]["socket"], HOOK_LOCK_WAIT, event_message(event))
        if connection is not None:
            connection.close()
    return True


def event_message(event: dict) -> bytes:
    return wire.message("event", "control", event=event["event"], conversation=event["conversation"],
                        source=event["source"])


def _memory_path(here: Places) -> Optional[str]:
    """Where the hook remembers something about the agent above it, for as long as that runs."""
    who = ancestry.nearest_agent()
    return os.path.join(here.live, f"{who['pid']}-{who['start']}.hook") if who else None


def _recall(path: str) -> dict:
    try:
        with open(path, encoding="utf-8") as handle:
            found = json.load(handle)
    except (OSError, ValueError):
        return {}
    return found if isinstance(found, dict) else {}


def _remember(here: Places, facts: dict) -> None:
    path = _memory_path(here)
    if path is None:
        return
    known = _recall(path)
    if not facts.items() <= known.items() and not places_mod.unusable(here):
        places_mod.write_private(path, json.dumps({**known, **facts}).encode())


def _is_needed(here: Places, given: dict, text: str) -> bool:
    """Whether the stand-in has a message of the user that no other hook has seen.

    The agent repeats the last message for turns it starts itself, so the same text again is no new message.
    """
    path = _memory_path(here)
    if path is None or given.get("invocationNum") != 0:
        return False
    digest = hashlib.sha256(text.encode("utf-8", "surrogatepass")).hexdigest()[:32]
    known = _recall(path)
    if known.get("first") or known.get("digest") == digest:
        return False
    _remember(here, {"digest": digest})
    return True
