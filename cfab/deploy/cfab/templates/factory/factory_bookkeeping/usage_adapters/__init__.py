"""Client usage adapters, keyed by the client id the orchestrator passes as ``--client``.

Each value is a zero-argument factory returning an object with a
``client_id`` string and a ``collect(*, run_id, started_at, deadline)``
method. Adapters import ``factory_bookkeeping.usage``; that module reaches
this registry only lazily, so neither imports the other at load time.
"""

from __future__ import annotations

from typing import Any, Callable

from .agy import AgyAdapter
from .claude_code import ClaudeCodeAdapter

ADAPTERS: dict[str, Callable[[], Any]] = {
    ClaudeCodeAdapter.client_id: ClaudeCodeAdapter,
    AgyAdapter.client_id: AgyAdapter,
}
