"""Store-wide shared/exclusive gate: a flock on a descriptor opened on the store root.

Locking the directory itself creates no file, and the lock follows a symlinked
store root to the real directory, so each branch store has its own gate.
"""

from __future__ import annotations

import errno
import fcntl
import os
import time
from pathlib import Path
from typing import Optional

from .transaction import LockTimeoutError

_WOULD_BLOCK = (errno.EWOULDBLOCK, errno.EAGAIN)


class GateUnsupportedError(OSError):
    """The filesystem holding the store rejects directory locks."""


class GateHandle:
    """A held gate; ``release`` is idempotent."""

    def __init__(self, fd: int, mode: str) -> None:
        self._fd: Optional[int] = fd
        self.mode = mode

    @property
    def held(self) -> bool:
        return self._fd is not None

    def release(self) -> None:
        fd, self._fd = self._fd, None
        if fd is None:
            return
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        except OSError:
            pass
        finally:
            os.close(fd)


def _resolve_timeout(timeout: Optional[float]) -> float:
    if timeout is not None:
        return timeout
    from . import transaction

    return transaction._LOCK_TIMEOUT


def _acquire(cfab_dir: Path, operation: int, mode: str, timeout: Optional[float], blocking: bool) -> GateHandle:
    from . import transaction

    wait = _resolve_timeout(timeout)
    deadline = time.monotonic() + wait
    fd = os.open(str(cfab_dir), os.O_RDONLY | os.O_DIRECTORY)
    try:
        while True:
            try:
                fcntl.flock(fd, operation | fcntl.LOCK_NB)
                return GateHandle(fd, mode)
            except OSError as exc:
                if exc.errno not in _WOULD_BLOCK:
                    raise GateUnsupportedError(exc.errno, f"directory lock rejected on {cfab_dir}: {exc}") from exc
            if not blocking or time.monotonic() >= deadline:
                raise LockTimeoutError(
                    f"Could not acquire the {mode} store gate on {cfab_dir} within {0 if not blocking else wait}s"
                )
            time.sleep(transaction._POLL_INTERVAL)
    except BaseException:
        os.close(fd)
        raise


def acquire_shared(cfab_dir: Path, timeout: Optional[float] = None) -> GateHandle:
    return _acquire(Path(cfab_dir), fcntl.LOCK_SH, "shared", timeout, blocking=True)


def acquire_exclusive(cfab_dir: Path, timeout: Optional[float] = None, blocking: bool = True) -> GateHandle:
    return _acquire(Path(cfab_dir), fcntl.LOCK_EX, "exclusive", timeout, blocking=blocking)
