"""Gateway-wide post-write hooks (R4c).

Two hooks apply to EVERY epic-affecting write:

1. ``touch_updated_at`` — uniform ``updated_at`` on every JSON mutation.
2. ``sync_epics_registry`` — keep epics.json in sync with epic.json.

These are applied by the engine layer, never duplicated per verb.
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .. import config as _config
from ..io.json_ops import read_json, read_json_optional


def now_utc() -> str:
    """Return the current UTC time as a strict ISO 8601 string (``YYYY-MM-DDTHH:MM:SSZ``)."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def apply_updated_at(data: dict[str, Any]) -> dict[str, Any]:
    """Return a shallow copy of *data* with ``updated_at`` set to now.

    Does NOT mutate the original dict.
    """
    result = dict(data)
    result["updated_at"] = now_utc()
    return result


def build_epics_registry_sync(
    epic_slug: str,
    epic_data: dict[str, Any],
    cfab_dir: Path | None = None,
) -> dict[str, Any]:
    """Build the updated epics.json data dict, syncing the *epic_slug* entry.

    Reads the current epics.json (if it exists), finds or creates the entry
    for *epic_slug*, and updates its ``status`` and ``updated_at`` fields.

    Returns the new epics.json dict (to be written atomically by the
    transaction layer).
    """
    epics_file = (cfab_dir or _config.CFAB_DIR) / "planning" / "epics.json"

    registry = read_json_optional(epics_file) or {"version": "1.0", "epics": []}

    # Find or create the entry
    entry_found = False
    for entry in registry.get("epics", []):
        if entry.get("slug") == epic_slug:
            entry["status"] = epic_data.get("status", entry.get("status", "active"))
            entry["updated_at"] = now_utc()
            entry_found = True
            break

    if not entry_found:
        registry.setdefault("epics", []).append(
            {
                "slug": epic_slug,
                "name": epic_data.get("name", epic_slug),
                "status": epic_data.get("status", "active"),
                "created_at": epic_data.get("created_at", now_utc()),
                "updated_at": now_utc(),
            }
        )

    return registry


def update_project_freshness(
    projects_json_path: Path,
    project_id: str,
    freshness_fields: dict[str, Any],
) -> dict[str, Any]:
    """Shared primitive (D6) for updating projects.json freshness fields.

    This is the single writer for freshness; ``index update-codemap`` funnels
    through here.

    Returns the updated projects.json dict.
    """
    data = read_json_optional(projects_json_path) or {"projects": []}
    for proj in data.get("projects", []):
        if proj.get("id") == project_id:
            proj.update(freshness_fields)
            proj["updated_at"] = now_utc()
            break
    return data
