"""The user's settings for sessions. A file that cannot be read counts as one that says nothing."""

from __future__ import annotations

import json

from .places import Places
from .typed import DEFAULT_LEAVE_KEY, LEAVE_KEYS


def read(places: Places) -> dict:
    try:
        with open(places.settings, encoding="utf-8") as handle:
            found = json.load(handle)
    except (OSError, ValueError, RecursionError):
        return {}
    return found if isinstance(found, dict) else {}


def leave_key(places: Places) -> str:
    key = read(places).get("leave_key")
    return key if key in LEAVE_KEYS else DEFAULT_LEAVE_KEY


def key_label(key: str) -> str:
    """A key as people write it: Ctrl+] or F5."""
    return key[0].upper() + key[1:]
