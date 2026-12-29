"""What the agent is doing, from its own reports or, while it sends none, from its output."""

from __future__ import annotations

import base64
import binascii
from typing import Optional

from . import REDRAW_LASTS, SETTLE_AFTER
from .records import timestamp

STATES = {"working": "working", "blocked": "waiting", "idle": "idle", "done": "idle", "error": "idle", "clear": "idle"}
KINDS = ("permission", "question", "auth")


def _fields(body: bytes) -> dict[str, str]:
    fields = {}
    for part in body.decode("utf-8", "replace").split(":"):
        key, equals, value = part.partition("=")
        if not key or not equals:
            return {}
        fields[key] = value
    return fields


def read_child(body: bytes) -> Optional[tuple[str, Optional[str]]]:
    """Whom a report with an ID is about, and its encoded title. It says nothing about the session itself."""
    fields = _fields(body)
    return (fields["id"], fields.get("title")) if fields.get("id") else None


def read_message(body: bytes) -> str:
    """What the agent says with a report, such as what it waits for."""
    try:
        return base64.b64decode(_fields(body).get("msg", ""), validate=True).decode("utf-8", "replace")
    except (binascii.Error, ValueError):
        return ""


def read_report(body: bytes) -> Optional[tuple[str, str, Optional[str]]]:
    """A report as the agent's word, the state and the kind; None for a child's report or a broken one."""
    fields = _fields(body)
    word = fields.get("state", "")
    if word not in STATES or "id" in fields:
        return None
    state = STATES[word]
    kind = fields.get("kind")
    return word, state, (kind if kind in KINDS else "question") if state == "waiting" else None


class Status:
    """The session's status. Every method is given the time, so the waits are testable without waiting."""

    def __init__(self, now: float) -> None:
        self.current = {"state": "idle", "kind": None, "report": None, "source": "none", "since": now}
        self._last_output: Optional[float] = None
        self._redraw_until = float("-inf")

    def report(self, body: bytes, now: float) -> bool:
        """Take a report; whether anything a reader sees has changed."""
        found = read_report(body)
        if found is None:
            return False
        self._last_output = None
        word, state, kind = found
        return self._set(state, kind, word, "agent", now)

    def output(self, now: float) -> bool:
        if self.current["source"] == "agent" or now < self._redraw_until:
            return False
        self._last_output = now
        return self._set("working", None, None, "screen", now)

    def redraw_asked(self, now: float) -> None:
        self._redraw_until = now + REDRAW_LASTS

    def tick(self, now: float) -> bool:
        due = self.deadline()
        if due is None or now < due:
            return False
        self._last_output = None
        return self._set("idle", None, None, "screen", due)

    def deadline(self) -> Optional[float]:
        return None if self._last_output is None else self._last_output + SETTLE_AFTER

    def _set(self, state: str, kind: Optional[str], word: Optional[str], source: str, now: float) -> bool:
        before = self.current
        since = before["since"] if (before["state"], before["kind"]) == (state, kind) else now
        after = {"state": state, "kind": kind, "report": word, "source": source, "since": since}
        if after == before:
            return False
        self.current = after
        return True

    def as_record(self) -> dict:
        return {**self.current, "since": timestamp(self.current["since"])}
