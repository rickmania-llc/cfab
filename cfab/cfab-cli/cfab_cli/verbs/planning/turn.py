"""Planning commands take turns: one of them at a time, from its first read to its last write."""

from __future__ import annotations

import functools
import io
import sys
from pathlib import Path
from typing import Any

import click

from ... import error_mapping
from ...config import CFAB_DIR
from ...engine import transaction


def _read_ahead(options: dict[str, Any]) -> None:
    """A text that comes slowly on stdin is read before the turn begins, so that it holds nobody up."""
    source = getattr(sys.stdin, "buffer", None)
    if source is not None and any(name.endswith("_file") and value == "-" for name, value in options.items()):
        sys.stdin = io.TextIOWrapper(io.BytesIO(source.read()), encoding=sys.stdin.encoding, errors=sys.stdin.errors)


def takes_turns(command: click.Command) -> click.Command:
    """A command reads epic.json and epics.json before its Transaction locks them, so the turn has to hold from before that read."""
    run = command.callback
    if run is None or getattr(command, "takes_turns", False):
        return command

    @functools.wraps(run)
    def in_turn(*args: Any, **options: Any) -> Any:
        ctx = click.get_current_context()
        registry = Path(ctx.obj.get("cfab_dir", CFAB_DIR)) / "planning" / "epics.json"
        _read_ahead(options)
        try:
            with transaction.advisory_lock(registry, timeout=transaction._LOCK_TIMEOUT):
                return run(*args, **options)
        except transaction.LockTimeoutError as exc:
            error_mapping.emit_mapped_error(ctx.info_name or command.name or "", exc)

    command.callback = in_turn
    command.takes_turns = True  # type: ignore[attr-defined]
    return command
