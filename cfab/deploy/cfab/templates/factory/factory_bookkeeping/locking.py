"""locking.py — Atomic JSON writes and advisory file locking.

Two primitives:

- ``atomic_write_json(path, data, *, trailing_newline=False)`` writes a
  JSON document to a sibling ``.tmp`` file then ``os.replace``s it onto
  the target path. Replace is atomic on POSIX filesystems so a concurrent
  reader sees either the old contents or the new contents — never a torn
  partial write.

- ``acquire_advisory_lock(target_path, *, timeout=30.0)`` is a context
  manager that obtains an exclusive ``fcntl.flock`` on a sibling
  ``{target}.lock`` file. The lock is non-blocking so we can implement a
  bounded wait — the manager polls until either the lock is acquired or
  the timeout elapses. Acquiring the lock on a sidecar (rather than the
  data file itself) lets the atomic-rename swap proceed without invalidating
  the lock holder's file descriptor.
"""

from __future__ import annotations

import contextlib
import errno
import fcntl
import json
import logging
import os
import time
from pathlib import Path
from typing import Any, Iterator

logger = logging.getLogger(__name__)


DEFAULT_LOCK_TIMEOUT = 30.0
"""Maximum seconds to wait for an advisory lock before giving up."""


def atomic_write_json(
    path: Path,
    data: Any,
    *,
    trailing_newline: bool = False,
    indent: int = 2,
) -> None:
    """Write ``data`` as JSON to ``path`` atomically.

    The payload is rendered with ``json.dumps(data, indent=indent,
    default=str)``, optionally followed by a trailing newline, then
    written to ``{path}.tmp`` and ``os.replace``-d onto ``path``. The
    replace is atomic on POSIX — a concurrent reader sees either the
    previous file or the new one, never a half-written state.

    Args:
        path: Absolute path to the JSON file.
        data: Any JSON-serializable Python object.
        trailing_newline: If True, append ``"\\n"`` to the encoded text
            (feature.json requires this; run-state.json and
            project.json must NOT have it).
        indent: ``json.dumps`` indent. Defaults to 2.

    Raises:
        OSError: Underlying filesystem write/rename failure.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)

    encoded = json.dumps(data, indent=indent, default=str)
    if trailing_newline:
        encoded += "\n"

    tmp_path = path.with_suffix(path.suffix + ".tmp")
    with open(tmp_path, "w", encoding="utf-8") as fh:
        fh.write(encoded)
        fh.flush()
        os.fsync(fh.fileno())

    os.replace(tmp_path, path)


@contextlib.contextmanager
def acquire_advisory_lock(
    target_path: Path,
    *,
    timeout: float = DEFAULT_LOCK_TIMEOUT,
) -> Iterator[bool]:
    """Acquire an exclusive advisory lock on ``{target_path}.lock``.

    Uses ``fcntl.flock`` with ``LOCK_EX | LOCK_NB`` and polls until the
    lock is obtained or ``timeout`` elapses. Yields True on success and
    False on timeout — the caller decides whether to proceed best-effort
    or abort.

    Args:
        target_path: The data file path the lock protects (e.g.
            ``feature.json``). The sidecar lock file is
            ``{target_path}.lock``.
        timeout: Seconds to wait before giving up. Defaults to 30s.

    Yields:
        bool — True if the lock was acquired and is held inside the
        ``with`` block, False if the timeout elapsed without acquisition.

    Notes:
        Best-effort design: a False yield is recoverable. The caller
        typically logs a warning and skips the bookkeeping step rather
        than failing the run.
    """
    target_path = Path(target_path)
    lock_path = target_path.with_name(target_path.name + ".lock")
    lock_path.parent.mkdir(parents=True, exist_ok=True)

    fh = None
    acquired = False
    deadline = time.monotonic() + timeout
    poll_interval = 0.1

    try:
        fh = open(lock_path, "w", encoding="utf-8")
        while True:
            try:
                fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                acquired = True
                break
            except OSError as exc:
                if exc.errno not in (errno.EWOULDBLOCK, errno.EAGAIN):
                    logger.warning(
                        "acquire_advisory_lock: unexpected error on %s: %s",
                        lock_path,
                        exc,
                    )
                    break
                if time.monotonic() >= deadline:
                    logger.warning(
                        "acquire_advisory_lock: timed out after %.1fs waiting "
                        "on %s",
                        timeout,
                        lock_path,
                    )
                    break
                time.sleep(poll_interval)
        yield acquired
    finally:
        if fh is not None:
            try:
                if acquired:
                    fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
            except OSError:
                pass
            try:
                fh.close()
            except OSError:
                pass
