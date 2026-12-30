"""Transactionality + concurrency engine (R3).

Design
------
Transactionality model
~~~~~~~~~~~~~~~~~~~~~~
All writes inside a cascade are accumulated as (path, content) pairs.
When the transaction commits, every staged file is first written to a
sibling temp file (write → flush → fsync), and only then are the temp
files renamed onto their targets via ``os.replace`` (mirroring
``factory_bookkeeping.locking.atomic_write_json``).

Zero-partial-state guarantee
~~~~~~~~~~~~~~~~~~~~~~~~~~~~
* If an exception is raised *inside* the ``with`` block (validation /
  precondition / any cascade error), the accumulated writes are discarded
  — nothing is flushed to disk.
* If a failure occurs *during* the commit's rename loop (e.g. an
  ``os.replace`` raises after one or more targets were already replaced),
  the loop is rolled back: previously-replaced targets are restored from
  their backups (or removed if they did not exist before), so the store is
  byte-for-byte identical to its pre-commit state.

Either way, zero partial state is observable on disk.

Concurrency / locking model
~~~~~~~~~~~~~~~~~~~~~~~~~~~
Multi-writer files (``epic.json`` and ``index.json``) are protected by an
advisory ``fcntl.flock`` on a ``{file}.lock`` sidecar.  The lock is
acquired *before* the cascade mutations begin and released *after* all
files have been atomically replaced.  The lock-acquisition order is
deterministic (``epic.json`` before ``index.json`` when both are in scope)
to prevent deadlock.

Usage
-----
::

    with Transaction(cfab_dir) as txn:
        txn.write_json(epic_json_path, updated_epic)
        txn.write_markdown(grail_path, grail_content)
        # raises ValidationError? → nothing is written
    # outside the `with` block → all files atomically committed

The ``with`` block raises ``TransactionError`` on commit failure.
``ValidationError`` / ``PreconditionError`` raised *inside* the block
propagate out and the transaction is automatically rolled back (nothing
written).
"""

from __future__ import annotations

import contextlib
import errno
import fcntl
import json
import os
import tempfile
import threading
import time
from pathlib import Path
from typing import Any


# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------


class TransactionError(Exception):
    """Raised when an atomic commit step fails after all validation passed."""


class LockTimeoutError(Exception):
    """Raised when an advisory lock cannot be acquired within the timeout."""


# ---------------------------------------------------------------------------
# Lock acquisition helpers
# ---------------------------------------------------------------------------

_LOCK_TIMEOUT = 30.0  # seconds
_POLL_INTERVAL = 0.05  # seconds
_THREAD_LOCKS = threading.local()


def _held_ex_locks() -> dict[str, int]:
    held = getattr(_THREAD_LOCKS, "ex_locks", None)
    if held is None:
        held = {}
        _THREAD_LOCKS.ex_locks = held
    return held


def _lock_key(lock_path: Path) -> str:
    return os.path.realpath(str(lock_path))


def atomic_write_text(path: Path, text: str) -> None:
    """Write UTF-8 text atomically via a unique sibling temp file, fsync, and os.replace."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_str = tempfile.mkstemp(dir=str(path.parent), prefix=f".{path.name}.", suffix=".tmp")
    tmp = Path(tmp_str)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def atomic_write_json(path: Path, payload: Any) -> None:
    """Write indented JSON atomically via a unique sibling temp file, fsync, and os.replace."""
    atomic_write_text(path, json.dumps(payload, indent=2, default=str) + "\n")


@contextlib.contextmanager
def advisory_lock(path: Path, timeout: float = _LOCK_TIMEOUT):
    """Exclusive advisory flock on ``{path}.lock`` sidecar.

    Yields once the lock is held.  Raises ``LockTimeoutError`` if the lock
    cannot be acquired within *timeout* seconds.
    """
    lock_path = path.with_name(path.name + ".lock")
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    deadline = time.monotonic() + timeout
    key = _lock_key(lock_path)

    fh = open(lock_path, "w", encoding="utf-8")  # noqa: WPS515
    try:
        while True:
            try:
                fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                break  # lock acquired
            except OSError as exc:
                if exc.errno not in (errno.EWOULDBLOCK, errno.EAGAIN):
                    raise
                if time.monotonic() >= deadline:
                    fh.close()
                    raise LockTimeoutError(
                        f"Could not acquire lock on {lock_path} within {timeout}s"
                    )
                time.sleep(_POLL_INTERVAL)
        held = _held_ex_locks()
        held[key] = held.get(key, 0) + 1
        try:
            yield
        finally:
            remaining = held.get(key, 1) - 1
            if remaining <= 0:
                held.pop(key, None)
            else:
                held[key] = remaining
            try:
                fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
            except OSError:
                pass
    finally:
        try:
            fh.close()
        except OSError:
            pass


@contextlib.contextmanager
def shared_advisory_lock(path: Path, timeout: float | None = None):
    """Shared advisory flock on an existing ``{path}.lock`` sidecar without creating files.

    Re-entrant when the current thread already holds the exclusive lock.
    """
    timeout = _LOCK_TIMEOUT if timeout is None else timeout
    lock_path = path.with_name(path.name + ".lock")
    key = _lock_key(lock_path)
    if _held_ex_locks().get(key, 0) > 0:
        yield True
        return
    try:
        fh = open(lock_path, "rb")
    except FileNotFoundError:
        yield False
        return
    deadline = time.monotonic() + timeout
    try:
        while True:
            try:
                fcntl.flock(fh.fileno(), fcntl.LOCK_SH | fcntl.LOCK_NB)
                break
            except OSError as exc:
                if exc.errno not in (errno.EWOULDBLOCK, errno.EAGAIN):
                    raise
                if time.monotonic() >= deadline:
                    raise LockTimeoutError(
                        f"Could not acquire shared lock on {lock_path} within {timeout}s"
                    )
                time.sleep(_POLL_INTERVAL)
        try:
            yield True
        finally:
            try:
                fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
            except OSError:
                pass
    finally:
        try:
            fh.close()
        except OSError:
            pass


_advisory_lock = advisory_lock


# ---------------------------------------------------------------------------
# Transaction
# ---------------------------------------------------------------------------

# Files that require exclusive locking before the cascade begins.
_LOCK_REQUIRED_SUFFIXES: tuple[str, ...] = ("epic.json", "index.json")


class Transaction:
    """Accumulate writes and commit them atomically.

    Locking design
    ~~~~~~~~~~~~~~
    Locks for ``lock_files`` are acquired at ``__enter__`` time and held
    until ``__exit__`` (success or exception).  This means any reads
    performed *inside* the ``with`` block after entering are protected by
    the lock.  Any additional paths added via ``write_json`` that match
    ``_LOCK_REQUIRED_SUFFIXES`` (epic.json, index.json) are also locked,
    but only if they are provided to ``lock_files`` at construction time —
    auto-detect is disabled for simplicity.

    Params
    ------
    cfab_dir:
        Root of the ~/.cfab/ store (used for lock-path resolution).
    lock_files:
        Explicit list of paths to lock at ``__enter__``.
    """

    def __init__(
        self,
        cfab_dir: Path,
        lock_files: list[Path] | None = None,
    ) -> None:
        self._cfab_dir = cfab_dir
        self._lock_files: list[Path] = sorted(
            lock_files or [],
            key=lambda p: (p.name, str(p)),  # deterministic order
        )
        # Ordered list of (path, encoded_bytes) to write at commit time.
        self._json_writes: list[tuple[Path, bytes]] = []
        self._byte_writes: list[tuple[Path, bytes]] = []
        self._md_writes: list[tuple[Path, str]] = []
        self._committed = False
        self._lock_fhs: list = []  # open file handles for acquired locks
        self._lock_keys: list[str] = []

    # ------------------------------------------------------------------
    # Accumulation API
    # ------------------------------------------------------------------

    def write_json(self, path: Path, data: dict[str, Any], indent: int = 2) -> None:
        """Stage a JSON write.  The file is NOT written to disk until commit."""
        encoded = json.dumps(data, indent=indent, default=str) + "\n"
        self._json_writes.append((path, encoded.encode("utf-8")))

    def write_markdown(self, path: Path, content: str) -> None:
        """Stage a markdown write.  The file is NOT written to disk until commit."""
        self._md_writes.append((path, content))

    def write_bytes(self, path: Path, data: bytes) -> None:
        """Stage a binary write.  The file is NOT written to disk until commit."""
        self._byte_writes.append((path, bytes(data)))

    # ------------------------------------------------------------------
    # Context-manager protocol
    # ------------------------------------------------------------------

    def __enter__(self) -> "Transaction":
        """Acquire all advisory locks before the cascade begins."""
        try:
            self._acquire_locks()
        except BaseException:
            # __exit__ never runs when __enter__ raises; free the locks already held.
            self._release_locks()
            raise
        return self

    def __exit__(self, exc_type: type | None, exc_val: BaseException | None, exc_tb: object) -> bool:
        try:
            if exc_type is not None:
                # Exception inside the with block — discard staged writes (rollback)
                self._json_writes.clear()
                self._byte_writes.clear()
                self._md_writes.clear()
                return False  # re-raise
            self._commit()
            self._bump_manifest_best_effort()
            return False
        finally:
            self._release_locks()

    # ------------------------------------------------------------------
    # Lock management
    # ------------------------------------------------------------------

    def _acquire_locks(self) -> None:
        """Acquire exclusive advisory locks for all lock_files in order."""
        deadline = time.monotonic() + _LOCK_TIMEOUT
        held = _held_ex_locks()
        try:
            for lock_path_target in self._lock_files:
                lock_path = lock_path_target.with_name(lock_path_target.name + ".lock")
                lock_path.parent.mkdir(parents=True, exist_ok=True)
                key = _lock_key(lock_path)
                fh = open(lock_path, "w", encoding="utf-8")
                acquired = False
                try:
                    while True:
                        try:
                            fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                            acquired = True
                            break
                        except OSError as exc:
                            if exc.errno not in (errno.EWOULDBLOCK, errno.EAGAIN):
                                raise
                            if time.monotonic() >= deadline:
                                raise LockTimeoutError(
                                    f"Could not acquire lock on {lock_path} within {_LOCK_TIMEOUT}s"
                                )
                            time.sleep(_POLL_INTERVAL)
                    self._lock_fhs.append(fh)
                    self._lock_keys.append(key)
                    held[key] = held.get(key, 0) + 1
                except BaseException:
                    if not acquired:
                        try:
                            fh.close()
                        except OSError:
                            pass
                    raise
        except BaseException:
            self._release_locks()
            raise

    def _release_locks(self) -> None:
        """Release all held advisory locks."""
        held = _held_ex_locks()
        for key in reversed(self._lock_keys):
            remaining = held.get(key, 1) - 1
            if remaining <= 0:
                held.pop(key, None)
            else:
                held[key] = remaining
        self._lock_keys.clear()
        for fh in reversed(self._lock_fhs):
            try:
                fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
            except OSError:
                pass
            try:
                fh.close()
            except OSError:
                pass
        self._lock_fhs.clear()

    # ------------------------------------------------------------------
    # Internal commit
    # ------------------------------------------------------------------

    def _commit(self) -> None:
        """Atomically write all staged files (locks already held)."""
        if self._committed:
            raise TransactionError("Transaction already committed")
        self._atomic_flush()
        self._committed = True

    def _bump_manifest_best_effort(self) -> None:
        """R1 post-commit hook: bump ``manifest.json``'s generation.

        Best-effort and non-widening: this runs AFTER ``_atomic_flush`` has
        already committed the cascade's own files, so a manifest-write
        failure can never roll back or fail an otherwise-valid store
        mutation (see ``manifest.bump_manifest_best_effort``). Applies to
        every ``Transaction`` commit (i.e. every write-through mutation),
        satisfying the "generation advances on every write-through mutation"
        acceptance criterion without touching each verb individually.
        """
        try:
            from .. import manifest as _manifest

            _manifest.bump_manifest_best_effort(self._cfab_dir)
        except Exception:  # noqa: BLE001 — defense-in-depth: this hook must
            # NEVER let a manifest-bump fault escape __exit__ and roll back
            # (or appear to fail) an already-committed cascade, even if the
            # inner best-effort helper itself is unavailable/broken.
            pass

    def _atomic_flush(self) -> None:
        """Write all staged files via temp→rename.

        Each staged write gets a unique temp file name (using a counter) so
        that multiple staged writes to the same target path do not collide.
        The last staged write for each target wins (last-write-wins semantic).
        """
        import tempfile as _tempfile

        tmp_paths: list[tuple[Path, Path]] = []  # (target, tmp_path)

        try:
            # Write all content to sibling .tmp files first
            # Use mkstemp in the target directory for a guaranteed-unique name.
            for target, encoded_bytes in self._json_writes + self._byte_writes:
                target.parent.mkdir(parents=True, exist_ok=True)
                fd, tmp_str = _tempfile.mkstemp(
                    dir=str(target.parent), suffix=".tmp", prefix=target.name + "."
                )
                tmp = Path(tmp_str)
                try:
                    with os.fdopen(fd, "wb") as fh:
                        fh.write(encoded_bytes)
                        fh.flush()
                        os.fsync(fh.fileno())
                except Exception:
                    try:
                        tmp.unlink(missing_ok=True)
                    except OSError:
                        pass
                    raise
                tmp_paths.append((target, tmp))

            for target, content in self._md_writes:
                target.parent.mkdir(parents=True, exist_ok=True)
                fd, tmp_str = _tempfile.mkstemp(
                    dir=str(target.parent), suffix=".tmp", prefix=target.name + "."
                )
                tmp = Path(tmp_str)
                try:
                    with os.fdopen(fd, "w", encoding="utf-8") as fh:
                        fh.write(content)
                        fh.flush()
                        os.fsync(fh.fileno())
                except Exception:
                    try:
                        tmp.unlink(missing_ok=True)
                    except OSError:
                        pass
                    raise
                tmp_paths.append((target, tmp))

            # Atomically rename all .tmp files onto their targets.
            #
            # The rename loop is made all-or-nothing: before replacing a
            # target that already exists, we move the current contents aside
            # to a unique ``.bak`` sidecar.  If a *later* ``os.replace`` in the
            # loop fails, we roll the loop back so that ZERO partial state is
            # observable (the RD's "an injected mid-cascade failure leaves zero
            # partial state on disk" guarantee for in-commit aborts):
            #   * targets we had already replaced are restored from their
            #     backups (or removed, if the target did not previously exist);
            #   * the failing/unprocessed temp files are cleaned up.
            #
            # Last-write-wins: if two staged writes target the same path, the
            # second rename overwrites the first.  Backups key off the target
            # path, so a path that appears twice keeps the ORIGINAL pre-commit
            # contents as its single backup (correct for rollback).
            backups: list[tuple[Path, Path | None]] = []  # (target, backup_or_None)
            done: list[Path] = []  # targets successfully replaced this loop
            backed_up: set[Path] = set()
            try:
                for target, tmp in tmp_paths:
                    if target not in backed_up:
                        if target.exists():
                            bak = target.with_name(
                                f"{target.name}.{os.getpid()}.{id(target)}.bak"
                            )
                            os.replace(target, bak)
                            backups.append((target, bak))
                        else:
                            backups.append((target, None))
                        backed_up.add(target)
                    os.replace(tmp, target)
                    done.append(target)
            except Exception:
                # Roll back every replacement performed in THIS loop so the
                # store is byte-for-byte identical to its pre-commit state.
                for target, bak in reversed(backups):
                    try:
                        if bak is not None:
                            # Restore the original contents.
                            os.replace(bak, target)
                        elif target.exists():
                            # Target did not exist before; remove what we wrote.
                            target.unlink()
                    except OSError:
                        # Best-effort; continue restoring the remaining targets.
                        pass
                raise

            # Success — discard the backups (originals no longer needed).
            for _, bak in backups:
                if bak is not None:
                    try:
                        bak.unlink(missing_ok=True)
                    except OSError:
                        pass

        except Exception as exc:
            # Best-effort cleanup of any leftover .tmp / .bak files on failure.
            for _, tmp in tmp_paths:
                try:
                    tmp.unlink(missing_ok=True)
                except OSError:
                    pass
            for target, _t in tmp_paths:
                for stale in target.parent.glob(
                    f"{target.name}.{os.getpid()}.*.bak"
                ):
                    try:
                        stale.unlink()
                    except OSError:
                        pass
            raise TransactionError(f"Commit failed: {exc}") from exc


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _tmp_path(target: Path) -> Path:
    """Return a unique sibling temp path for atomic rename.

    Uses os.getpid() + id(target) to make each temp path unique so that
    multiple staged writes to the same target don't collide.
    """
    return target.with_name(f"{target.name}.{os.getpid()}.{id(target)}.tmp")


@contextlib.contextmanager
def _multi_lock(paths: list[Path]):
    """Acquire advisory locks for all *paths* in order, then release all."""
    if not paths:
        yield
        return

    head, *tail = paths
    with _advisory_lock(head):
        with _multi_lock(tail):
            yield
