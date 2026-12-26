"""Write-quiescence lockfile for CFAB branch operations.

Provides a file-based lock that prevents concurrent branch operations.
The lockfile contains JSON with the owning PID, operation name, and
acquisition timestamp. Stale locks from dead processes are automatically
detected and removed.
"""

import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path

from .config import LOCK_FILE


class BranchLock:
    """File-based lock for serializing branch operations.

    Uses a JSON lockfile that records the owning PID, operation name,
    and acquisition time. Stale locks (from crashed processes) are
    detected by checking if the owning PID is alive.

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

    def is_locked(self) -> bool:
        """Check if the lock is currently held by a live process.

        If the lockfile exists but the owning PID is dead, removes the
        stale lockfile and returns False.

        Returns:
            True if the lock is held by a live process, False otherwise.
        """
        if not self.lock_path.exists():
            return False

        try:
            with open(self.lock_path, "r") as f:
                data = json.load(f)

            pid = data.get("pid")
            if pid is None:
                # Malformed lockfile — remove it
                self._remove_lock()
                return False

            # Check if the process is alive
            os.kill(pid, 0)
            return True

        except ProcessLookupError:
            # PID is dead — stale lock
            self._remove_lock()
            return False
        except PermissionError:
            # Process exists but we can't signal it (different user)
            # Treat as locked — the process is alive
            return True
        except (json.JSONDecodeError, OSError):
            # Corrupted or unreadable lockfile — remove it
            self._remove_lock()
            return False

    def _acquire(self) -> None:
        """Write the lockfile with current process info.

        Creates the lockfile containing the current PID, operation name,
        and acquisition timestamp as JSON.
        """
        data = {
            "pid": os.getpid(),
            "operation": self.operation,
            "acquired_at": datetime.now(timezone.utc).isoformat(),
        }
        # Ensure parent directory exists
        self.lock_path.parent.mkdir(parents=True, exist_ok=True)

        with open(self.lock_path, "w") as f:
            json.dump(data, f, indent=2)
            f.write("\n")

    def _remove_lock(self) -> None:
        """Remove the lockfile, ignoring if already removed."""
        try:
            self.lock_path.unlink()
        except FileNotFoundError:
            pass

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

        while self.is_locked():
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

        self._acquire()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        """Release the lock by removing the lockfile.

        Always removes the lockfile, even if an exception occurred.
        Does not suppress exceptions.
        """
        self._remove_lock()
