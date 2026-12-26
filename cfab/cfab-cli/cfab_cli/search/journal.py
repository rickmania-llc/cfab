"""Filesystem-anchored recovery journal for write-through durability (R3).

The recovery journal lives at ``CFAB_DIR / "reindex-journal"`` alongside
``knowledge.db``.  Each pending operation is stored as one small JSON marker
file inside that directory.  A marker records the document paths and operation
kind (``upsert`` | ``delete``) for a logical written-set.

Durability ordering
~~~~~~~~~~~~~~~~~~~
A marker must be on disk (fsync'd) for **any committed file whose SQLite
derive is not yet confirmed**, and cleared **only after** the derive commits.
The write primitive mirrors ``Transaction._atomic_flush``:
temp-file → flush → fsync → ``os.replace``.

Idempotent replay
~~~~~~~~~~~~~~~~~
``replay(derive_fn)`` iterates all pending markers and calls ``derive_fn``
for each.  It can be run twice over the same marker and will converge:

* ``upsert`` marker → re-read the committed ``.md`` from disk and re-upsert
  (or delete if the file is now absent).
* ``delete`` marker → ensure the ``documents`` row is gone.

A marker is cleared **only after** its re-derivation commits.  If the derive
fails, the marker is kept so the next replay retries.

Multi-file written-set
~~~~~~~~~~~~~~~~~~~~~~
A single verb that writes N indexable docs in one transaction (e.g.
``index update-codemap``) stores them as one marker carrying a list of
``{path, kind}`` entries.  The list is replayed atomically as a unit.

Usage
~~~~~
::

    from cfab_cli.search.journal import write_marker, replay, clear_all

    # After Transaction commits the .md file(s):
    write_marker(cfab_dir, written_paths=[(abs_path, "upsert")], deleted_paths=[])

    # On CLI startup / next op:
    replay(cfab_dir, derive_fn=derive_from_disk)

    # After cfab rebuild:
    clear_all(cfab_dir)
"""

from __future__ import annotations

import json
import logging
import os
import tempfile
import time
from pathlib import Path
from typing import Callable, List, Optional, Tuple

logger = logging.getLogger("cfab.search.journal")

# ---------------------------------------------------------------------------
# Journal directory resolution
# ---------------------------------------------------------------------------

JOURNAL_DIR_NAME = "reindex-journal"


def _journal_dir(cfab_dir: Path) -> Path:
    """Return the journal directory path (not guaranteed to exist)."""
    return cfab_dir / JOURNAL_DIR_NAME


# ---------------------------------------------------------------------------
# Marker format
# ---------------------------------------------------------------------------

# A marker file is a JSON document with this structure:
#
#   {
#     "version": 1,
#     "entries": [
#       {"path": "<rel_path_str>", "kind": "upsert"|"delete"},
#       ...
#     ],
#     "written_at": "<iso8601>"
#   }
#
# ``path`` is the absolute filesystem path to the .md file (as a string).
# ``kind`` is "upsert" or "delete".

_MARKER_VERSION = 1


def _make_marker_name() -> str:
    """Return a unique marker filename (monotonic nanoseconds + pid)."""
    return f"{time.monotonic_ns()}-{os.getpid()}.json"


# ---------------------------------------------------------------------------
# Write a durable marker
# ---------------------------------------------------------------------------


def write_marker(
    cfab_dir: Path,
    written_paths: Optional[List[Tuple[Path, str]]] = None,
    deleted_paths: Optional[List[Path]] = None,
) -> Optional[Path]:
    """Write a durable recovery marker for the given written-set.

    Uses temp → flush → fsync → ``os.replace`` so the marker is durable even
    if the process dies immediately after the call returns.  This must be
    called **after** the ``Transaction`` commits the ``.md`` file(s) and
    **before** the SQLite derive begins.

    Args:
        cfab_dir:    Root of the ``~/.cfab/`` store.
        written_paths: List of ``(absolute_path, kind)`` pairs where ``kind``
                       is ``"upsert"`` (the file was written/updated).
        deleted_paths: List of absolute paths of files being deleted
                       (``kind`` is implicitly ``"delete"``).

    Returns:
        The absolute ``Path`` of the written marker file, or ``None`` if
        there were no indexable entries (nothing to journal).
    """
    written_paths = written_paths or []
    deleted_paths = deleted_paths or []

    entries = []
    for path, kind in written_paths:
        entries.append({"path": str(path), "kind": kind})
    for path in deleted_paths:
        entries.append({"path": str(path), "kind": "delete"})

    if not entries:
        return None

    from datetime import datetime, timezone

    journal_dir = _journal_dir(cfab_dir)
    journal_dir.mkdir(parents=True, exist_ok=True)

    marker_data = {
        "version": _MARKER_VERSION,
        "entries": entries,
        "written_at": datetime.now(timezone.utc).isoformat(),
    }
    encoded = json.dumps(marker_data, indent=2).encode("utf-8")

    marker_name = _make_marker_name()
    marker_path = journal_dir / marker_name

    # Durable write: temp → flush → fsync → os.replace
    fd, tmp_str = tempfile.mkstemp(
        dir=str(journal_dir), suffix=".tmp", prefix=marker_name + "."
    )
    tmp = Path(tmp_str)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(encoded)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, marker_path)
    except Exception:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        raise

    logger.debug("journal: wrote marker %s (%d entries)", marker_name, len(entries))
    return marker_path


# ---------------------------------------------------------------------------
# List pending markers
# ---------------------------------------------------------------------------


def list_pending(cfab_dir: Path) -> List[Path]:
    """Return a sorted list of pending marker file paths.

    Returns an empty list if the journal directory does not exist or is empty.
    Skips non-``.json`` files (e.g. stale ``.tmp`` files from a prior crash).
    """
    journal_dir = _journal_dir(cfab_dir)
    if not journal_dir.exists():
        return []
    return sorted(
        p for p in journal_dir.iterdir()
        if p.suffix == ".json" and p.is_file()
    )


# ---------------------------------------------------------------------------
# Clear a single marker
# ---------------------------------------------------------------------------


def clear(marker_path: Path) -> None:
    """Remove a single marker file (after its derive has committed).

    Silently ignores ``FileNotFoundError`` (idempotent).
    """
    try:
        marker_path.unlink()
        logger.debug("journal: cleared marker %s", marker_path.name)
    except FileNotFoundError:
        pass
    except OSError as exc:
        logger.warning("journal: failed to clear marker %s: %s", marker_path.name, exc)


# ---------------------------------------------------------------------------
# Clear all markers (used by cfab rebuild)
# ---------------------------------------------------------------------------


def clear_all(cfab_dir: Path) -> int:
    """Remove all marker files in the journal directory.

    Called by ``cfab rebuild`` to establish a clean derived baseline.
    Returns the number of markers removed.  Does nothing if the journal
    directory does not exist.
    """
    journal_dir = _journal_dir(cfab_dir)
    if not journal_dir.exists():
        return 0
    count = 0
    for marker_path in journal_dir.iterdir():
        if marker_path.is_file():
            try:
                marker_path.unlink()
                count += 1
            except OSError as exc:
                logger.warning(
                    "journal: clear_all failed to remove %s: %s",
                    marker_path.name,
                    exc,
                )
    logger.debug("journal: clear_all removed %d markers", count)
    return count


# ---------------------------------------------------------------------------
# Load a marker (with error handling)
# ---------------------------------------------------------------------------


def _load_marker(marker_path: Path) -> Optional[dict]:
    """Load and validate a marker file.  Returns ``None`` on any parse error."""
    try:
        data = json.loads(marker_path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError("marker is not a JSON object")
        if "entries" not in data or not isinstance(data["entries"], list):
            raise ValueError("marker missing 'entries' list")
        return data
    except Exception as exc:
        logger.warning(
            "journal: skipping malformed marker %s: %s", marker_path.name, exc
        )
        return None


# ---------------------------------------------------------------------------
# Replay
# ---------------------------------------------------------------------------

# Type alias for the derive callback.
# Signature: derive_fn(cfab_dir, written_paths, deleted_paths)
#   where written_paths is a list of absolute Paths to re-derive (upsert)
#   and   deleted_paths is a list of absolute Paths to remove from the index.
DeriveCallable = Callable[[Path, List[Path], List[Path]], None]


def replay(cfab_dir: Path, derive_fn: DeriveCallable) -> int:
    """Replay all pending markers by calling ``derive_fn`` for each.

    For each marker:
      - ``upsert`` entries whose file still exists on disk → re-derive (upsert).
      - ``upsert`` entries whose file is now absent → treat as delete.
      - ``delete`` entries → ensure the row is gone.

    A marker is cleared **only after** ``derive_fn`` returns without raising.
    If ``derive_fn`` raises, the marker is kept for the next replay.

    Malformed markers are skipped (without crashing CLI startup) and logged.

    Args:
        cfab_dir:  Root of the ``~/.cfab/`` store.
        derive_fn:   Callable matching ``DeriveCallable``.

    Returns:
        Number of markers successfully replayed and cleared.
    """
    pending = list_pending(cfab_dir)
    if not pending:
        return 0

    replayed = 0
    for marker_path in pending:
        data = _load_marker(marker_path)
        if data is None:
            # Malformed marker — skip without crashing; leave it for manual
            # inspection rather than silently deleting it.
            continue

        written_paths: List[Path] = []
        deleted_paths: List[Path] = []

        for entry in data.get("entries", []):
            try:
                abs_path = Path(entry["path"])
                kind = entry.get("kind", "upsert")
            except (KeyError, TypeError) as exc:
                logger.warning(
                    "journal: malformed entry in %s: %s", marker_path.name, exc
                )
                continue

            if kind == "delete":
                deleted_paths.append(abs_path)
            else:
                # upsert — but if the file is absent, treat as delete
                if abs_path.exists():
                    written_paths.append(abs_path)
                else:
                    logger.debug(
                        "journal: upsert entry %s not on disk — treating as delete",
                        abs_path,
                    )
                    deleted_paths.append(abs_path)

        try:
            derive_fn(cfab_dir, written_paths, deleted_paths)
            clear(marker_path)
            replayed += 1
        except Exception as exc:
            logger.warning(
                "journal: replay of %s failed — marker kept for retry: %s",
                marker_path.name,
                exc,
            )

    logger.debug("journal: replay processed %d/%d markers", replayed, len(pending))
    return replayed
