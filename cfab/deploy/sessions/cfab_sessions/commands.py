"""Whether a message is a CFAB command. Light, because the hook asks this about every message."""

from __future__ import annotations

import re
from typing import NamedTuple, Optional

NAMES = ("", "planner", "knowledge", "index", "factory", "review", "backlog", "sessions")
_FORM = re.compile(r"(?:cfab:)?cfab(?:-([a-z]+))?(?=\s|\Z)")


class Command(NamedTuple):
    name: str
    words: list[str]


def read(message: Optional[str], prefix: str = "/") -> Optional[Command]:
    if not message or not message.startswith(prefix):
        return None
    match = _FORM.match(message, len(prefix))
    if match is None or (match[1] or "") not in NAMES:
        return None
    return Command(match[1] or "", message[match.end():].split())
