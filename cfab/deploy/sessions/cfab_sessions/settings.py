"""The user's settings for sessions. A file that cannot be read counts as one that says nothing."""

from __future__ import annotations

import json
import os

from .places import Places, write_private
from .typed import DEFAULT_LEAVE_KEY, LEAVE_KEYS


def read(places: Places) -> dict:
    try:
        with open(places.settings, encoding="utf-8") as handle:
            found = json.load(handle)
    except (OSError, ValueError, RecursionError):
        return {}
    return found if isinstance(found, dict) else {}


def change(places: Places, **values: object) -> None:
    """Set some settings and keep every other one, also those this version does not know."""
    content = json.dumps({**read(places), **values}, indent=2, ensure_ascii=False) + "\n"
    os.makedirs(places.config, mode=0o700, exist_ok=True)
    write_private(places.settings, content.encode("utf-8", "surrogateescape"))


def leave_key(places: Places) -> str:
    key = read(places).get("leave_key")
    return key if key in LEAVE_KEYS else DEFAULT_LEAVE_KEY


def key_label(key: str) -> str:
    """A key as people write it: Ctrl+] or F5."""
    return key[0].upper() + key[1:]
