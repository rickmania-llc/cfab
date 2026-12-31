"""Keeps a session that read another person's list from writing to a backlog in any other way."""

from __future__ import annotations

import os
from pathlib import Path

from .. import error_mapping
from ..engine import backlog_proposal as bp


def session_id() -> str | None:
    """The session that runs this command, when the setup has that part."""
    return os.environ.get("CFAB_SESSION_ID", "").strip() or None


def refuse_reading_session(verb: str, cfab_dir: Path) -> None:
    """End the command when its session has read a list that is not settled."""
    try:
        bp.require_no_open_list(cfab_dir, session_id())
    except Exception as exc:
        error_mapping.emit_mapped_error(verb, exc)
