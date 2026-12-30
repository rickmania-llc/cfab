"""Backlog items as a feature's view shows them."""

from __future__ import annotations

from pathlib import Path


def items_of_feature(cfab_dir: Path, epic: str, feature: str) -> list[dict]:
    """List a feature's items; the import is lazy so that the other views load without the engine."""
    from ..engine import backlog_trail

    return backlog_trail.items_of_feature(cfab_dir, epic, feature)
