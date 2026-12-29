"""The helper agents that run for a session, and the files its agents touched. Kept in memory only."""

from __future__ import annotations

import base64
import binascii
import re
import unicodedata
from typing import Optional

from . import FILES_KEPT, REQUESTS_LIMIT, TITLE_LENGTH
from .requests import size_of

NAMES_KEPT = 200
ANNOUNCED_KEPT = 20
_SEQUENCE = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\)?|.)?")


def plain_title(text: str) -> str:
    """One line that cannot do anything where it is shown."""
    text = "".join(" " if char.isspace() else char for char in _SEQUENCE.sub("", text))
    return " ".join("".join(char for char in text if unicodedata.category(char)[0] != "C").split())[:TITLE_LENGTH]


def read_title(encoded: object) -> Optional[str]:
    """A title as the agent reports it, in base64; None for anything else."""
    try:
        return plain_title(base64.b64decode(str(encoded), validate=True).decode("utf-8", "replace"))
    except (binascii.Error, ValueError):
        return None


class Helpers:
    """Who works for the main agent. Only a hook makes one: a background command has a title too."""

    def __init__(self) -> None:
        self._running: dict[str, dict] = {}
        self._titles: dict[str, str] = {}
        self._announced: list[dict] = []

    def announced(self, given: object) -> None:
        """Who is about to start, where the start itself does not say."""
        if isinstance(given, dict) and is_agent({"id": "x", "type": given.get("type")}):
            self._announced = [*self._announced, given][-ANNOUNCED_KEPT:]

    def started(self, of: object, now: float) -> None:
        if not is_agent(of):
            return
        if self._announced:
            given = self._announced.pop(0)
            of = {**of, "type": given["type"]}  # type: ignore[dict-item]
            self._titles[of["id"]] = plain_title(str(given.get("title") or given["type"]))
        self._running.pop(of["id"], None)  # type: ignore[index]
        self._running[of["id"]] = {"id": of["id"], "type": of["type"], "since": now}  # type: ignore[index]

    def stopped(self, name: str) -> None:
        self._running.pop(name, None)
        self._titles.pop(name, None)

    def titled(self, name: str, encoded: object) -> None:
        """Its title comes before its start or after it."""
        title = read_title(encoded)
        if title is None:
            return
        self._titles.pop(name, None)
        self._titles[name] = title
        while len(self._titles) > NAMES_KEPT:
            del self._titles[next(iter(self._titles))]

    def only(self, names: object) -> None:
        """What the main agent says still runs at the end of its turn; a stop may have been missed."""
        if isinstance(names, list):
            self._running = {name: each for name, each in self._running.items() if name in names}

    def clear(self) -> None:
        self._running.clear()
        self._announced.clear()

    def listed(self) -> list[dict]:
        return [{**each, "title": self._titles.get(name, "")} for name, each in self._running.items()]


def is_agent(of: object) -> bool:
    return (isinstance(of, dict) and isinstance(of.get("id"), str) and bool(of["id"])
            and isinstance(of.get("type"), str) and bool(of["type"]))


class Files:
    """The latest files that were written, each once with how often."""

    def __init__(self) -> None:
        self._touched: dict[str, dict] = {}

    def touched(self, path: object, at: str) -> None:
        if not isinstance(path, str) or not path:
            return
        count = self._touched.pop(path, {"count": 0})["count"] + 1
        self._touched[path] = {"path": path, "count": count, "at": at}
        if len(self._touched) > FILES_KEPT:
            del self._touched[next(iter(self._touched))]

    def listed(self) -> list[dict]:
        """The latest last, and only as many as fit into one message."""
        room, found = REQUESTS_LIMIT, []
        for each in reversed(self._touched.values()):
            room -= size_of(each) + 2
            if room < 0:
                break
            found.append(each)
        return found[::-1]
