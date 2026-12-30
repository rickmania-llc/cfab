"""Write-quiescence lockfile for CFAB branch operations.

Provides a file-based lock that prevents concurrent branch operations.
The lockfile contains JSON with the owning PID, operation name, and
acquisition timestamp. The kernel's lock on that file decides who holds it, so
two processes that start together cannot both get it, and a dead one lets go.
"""

import fcntl
import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from .config import LOCK_FILE


class BranchLock:
    """File-based lock for serializing branch operations.

    Uses a JSON lockfile that records the owning PID, operation name,
    and acquisition time. A file that names a live process counts as held even
    without the kernel's lock: an older version only writes the file.

    Usage as a context manager:
        lock = BranchLock()
        lock.operation = "switch"
        with lock:
            # ... perform branch operation ...

    Args:
        lock_path: Path to the lockfile. Defaults to LOCK_FILE.
        timeout: Maximum seconds to wait for lock acquisition.
    """

    def __init__(self, lock_path: Path = LOCK_FILE, timeout: int = 30):
        self.lock_path = lock_path
        self.timeout = timeout
        self.operation = "unknown"
        self._fd: Optional[int] = None

    def _open_locked(self, flags: int) -> Optional[int]:
        """The lockfile, open and locked, or None while another holds it or has just removed it."""
        fd = os.open(self.lock_path, flags | os.O_RDWR | os.O_CLOEXEC, 0o644)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            if self._is_current(fd):
                return fd
        except BlockingIOError:
            pass
        except BaseException:
            os.close(fd)
            raise
        os.close(fd)
        return None

    def _is_current(self, fd: int) -> bool:
        # A file that its holder removed can still be locked, but no longer keeps anybody out.
        try:
            return os.path.samestat(os.fstat(fd), os.stat(self.lock_path))
        except FileNotFoundError:
            return False

    @staticmethod
    def _names_live_process(fd: int) -> bool:
        try:
            pid = json.loads(os.pread(fd, 65536, 0)).get("pid")
            os.kill(pid, 0)
        except PermissionError:
            return True
        except (ValueError, TypeError, AttributeError, OverflowError, ProcessLookupError):
            return False
        return True

    def is_locked(self) -> bool:
        """Whether a live process holds the lock; what a dead one left behind is removed."""
        try:
            fd = self._open_locked(0)
        except FileNotFoundError:
            return False
        if fd is None:
            return self.lock_path.exists()
        try:
            if self._names_live_process(fd):
                return True
            self.lock_path.unlink()
            return False
        finally:
            os.close(fd)

    def _acquire(self) -> bool:
        """Take the lock if nobody has it, and write who holds it."""
        self.lock_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            fd = self._open_locked(os.O_CREAT)
        except FileNotFoundError:
            return False
        if fd is None:
            return False
        try:
            if self._names_live_process(fd):
                os.close(fd)
                return False
            data = {
                "pid": os.getpid(),
                "operation": self.operation,
                "acquired_at": datetime.now(timezone.utc).isoformat(),
            }
            os.ftruncate(fd, 0)
            os.pwrite(fd, (json.dumps(data, indent=2) + "\n").encode("utf-8"), 0)
        except OSError:
            os.close(fd)
            raise
        self._fd = fd
        return True

    def __enter__(self) -> "BranchLock":
        """Acquire the lock, waiting up to timeout seconds.

        Polls every 0.5 seconds until the lock can be acquired or
        the timeout is exceeded.

        Returns:
            self

        Raises:
            TimeoutError: If the lock cannot be acquired within timeout.
        """
        deadline = time.monotonic() + self.timeout

        while not self._acquire():
            if time.monotonic() >= deadline:
                # Read lock info for error message
                holder_info = ""
                try:
                    with open(self.lock_path, "r") as f:
                        data = json.load(f)
                    holder_info = (
                        f" (held by PID {data.get('pid')}"
                        f" for '{data.get('operation', 'unknown')}'"
                        f" since {data.get('acquired_at', 'unknown')})"
                    )
                except (OSError, json.JSONDecodeError):
                    pass

                raise TimeoutError(
                    f"Could not acquire branch lock within {self.timeout} seconds{holder_info}"
                )
            time.sleep(0.5)

        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        """Release the lock and remove its file, unless another's file stands there now."""
        fd, self._fd = self._fd, None
        if fd is None:
            return
        try:
            if self._is_current(fd):
                self.lock_path.unlink()
        finally:
            os.close(fd)
