"""What the hook does with one event of an agent. Record code is loaded only when a record is concerned."""

from __future__ import annotations

import hashlib
import json
import os
from typing import Mapping, Optional

from . import HOOK_LOCK_WAIT, adapters, ancestry, commands, live as live_mod, places as places_mod, wire
from .ancestry import Above
from .places import Places

MESSAGES = ("UserPromptSubmit", "PreInvocation")
EVENTS = (*MESSAGES, "SessionStart", "SessionEnd")
# The form of the hook that stands in where an agent's better event does not arrive.
FALLBACK = "native"
STAYS = ("clear", "resume")


def answer(agent: str, form: str, raw: bytes, environ: Optional[Mapping[str, str]] = None) -> Optional[str]:
    """Handle one event; the text that stops the message, or None to say nothing."""
    env = os.environ if environ is None else environ
    adapter = adapters.by_name(agent)
    if adapter is None or env.get("CFAB_SESSIONS_RECORD") == "off":
        return None
    given = json.loads(raw)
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
