"""Unified store manifest / branch marker (R1 — closes C9 + C6).

Owns ``~/.cfab/manifest.json``: a single gateway-maintained JSON file
carrying ``{store_schema_version, cli_version, active_branch, generation}``.

Distinct from:
  - ``cfab_branch/manifest.py``'s ``knowledge-manifest.json`` (a per-branch
    content-hash staleness file).
  - The branch-lib ``~/.cfab-branches/metadata.json`` registry (outside
    the store).

Write discipline: atomic tempfile -> fsync -> os.replace, mirroring
``engine/transaction.py::Transaction._atomic_flush``.  This module is
intentionally standalone (not routed through ``Transaction``) so a manifest
write is never part of the same atomic batch as an entity/registry cascade —
the bump is a best-effort POST-COMMIT step (see ``bump_manifest_best_effort``
in ``engine/transaction.py``): a manifest hiccup must never roll back or
fail an otherwise-valid store mutation, and must never threaten the C8
sub-500ms warm-mutation budget (no branch-registry lookup on the hot path).
"""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Any

from .version import PRODUCT_VERSION

# Bump on any change to the knowledge or planning JSON layout; whatever conversion the change needs must also run on imported bundles, not only on local stores.
STORE_SCHEMA_VERSION: int = 1

CLI_VERSION: str = PRODUCT_VERSION

MANIFEST_FILENAME = "manifest.json"


def _manifest_path(cfab_dir: Path) -> Path:
    return cfab_dir / MANIFEST_FILENAME


def default_manifest(active_branch: str = "main") -> dict[str, Any]:
    """Return the manifest shape for a store that has never been bumped."""
    return {
        "store_schema_version": STORE_SCHEMA_VERSION,
        "cli_version": CLI_VERSION,
        "active_branch": active_branch,
        "generation": 0,
    }


def read_manifest(cfab_dir: Path) -> dict[str, Any] | None:
    """Read the manifest, or return None if absent/unreadable.

    Never raises: a malformed or absent manifest is treated as "no manifest
    yet" so callers can fall back to ``default_manifest()`` rather than the
    gateway crashing on a corrupt marker file.
    """
    path = _manifest_path(cfab_dir)
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return None


def _atomic_write_json(path: Path, data: dict[str, Any]) -> None:
    """Write *data* to *path* via tempfile -> fsync -> os.replace.

    Mirrors ``Transaction._atomic_flush``'s discipline so a concurrent
    reader (e.g. a file watcher) never observes a torn/partial write.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_str = tempfile.mkstemp(
        dir=str(path.parent), suffix=".tmp", prefix=path.name + "."
    )
    tmp = Path(tmp_str)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2)
            fh.write("\n")
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except Exception:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def bump_manifest(cfab_dir: Path, active_branch: str | None = None) -> dict[str, Any]:
    """Atomically bump the manifest's ``generation`` (strictly increasing).

    If *active_branch* is omitted, the existing manifest's ``active_branch``
    is preserved (defaulting to ``"main"`` on a first-ever write) — this
    keeps the generic post-commit hook (``engine/transaction.py``) cheap and
    free of any branch-registry lookup.  ``cfab branch switch`` passes
    *active_branch* explicitly as the final step of the switch cascade (R3).

    Raises on I/O failure — callers on the best-effort path (the Transaction
    post-commit hook) must catch and swallow; ``cfab branch switch``
    (where a raised error genuinely means "the switch itself failed") may let
    it propagate.
    """
    current = read_manifest(cfab_dir) or {}
    generation = current.get("generation", 0)
    if not isinstance(generation, int):
        generation = 0

    resolved_branch = active_branch
    if resolved_branch is None:
        resolved_branch = current.get("active_branch") or "main"

    data = {
        "store_schema_version": STORE_SCHEMA_VERSION,
        "cli_version": CLI_VERSION,
        "active_branch": resolved_branch,
        "generation": generation + 1,
    }
    _atomic_write_json(_manifest_path(cfab_dir), data)
    return data


def bump_manifest_best_effort(
    cfab_dir: Path, active_branch: str | None = None
) -> dict[str, Any] | None:
    """Best-effort wrapper around ``bump_manifest`` — swallows all exceptions.

    Used by the generic write-through post-commit hook (every ``Transaction``
    commit) so a manifest hiccup never fails or rolls back a valid store
    mutation (RD Req #1 / Notes: "the recommendation is a post-commit
    best-effort bump so a manifest hiccup can never roll back a valid store
    write"). Also used by ``cfab branch switch`` (R3) as the final step of
    the switch cascade, passing the newly-active branch name explicitly —
    kept best-effort there too so a manifest-write hiccup never fails an
    otherwise-successful branch switch (the next write-through mutation
    bumps it again regardless).
    """
    try:
        return bump_manifest(cfab_dir, active_branch=active_branch)
    except Exception:  # noqa: BLE001 — best-effort by design
        return None
