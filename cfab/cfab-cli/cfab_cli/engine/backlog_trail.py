"""What a feature, a run and a project say about backlog items, worked out when it is read."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ..validation.errors import PreconditionError
from . import backlog as bl


def belongs_to_feature(item: dict[str, Any], epic: str, feature: str) -> bool:
    """True for an item planned for the feature or closed through it."""
    if bl.is_plan_for(item.get("plan"), epic, feature):
        return True
    resolution = item.get("resolution")
    return (
        item.get("state") == "fixed"
        and isinstance(resolution, dict)
        and bl.is_plan_for(resolution.get("feature"), epic, feature)
    )


def read_all_backlogs(cfab_dir: Path) -> tuple[dict[str, bl.LoadedBacklog], dict[str, PreconditionError]]:
    """Read every backlog without a lock, and keep the reason of each that cannot be read."""
    loaded: dict[str, bl.LoadedBacklog] = {}
    broken: dict[str, PreconditionError] = {}
    for project_id in bl.backlog_project_ids(cfab_dir):
        try:
            loaded[project_id] = bl.read_backlog_unlocked(cfab_dir, project_id)
        except PreconditionError as exc:
            broken[project_id] = exc
    return loaded, broken


def items_of_feature(cfab_dir: Path, epic: str, feature: str) -> list[dict[str, Any]]:
    """List the standing items planned for a feature or closed through it."""
    loaded, _broken = read_all_backlogs(cfab_dir)
    return [
        {
            "item": bl.item_name(project_id, number),
            "title": item.get("title"),
            "impact": item.get("impact"),
            "state": item.get("state"),
        }
        for project_id, backlog in loaded.items()
        for number, item in sorted(backlog.items.items())
        if item.get("merged_into") is None and belongs_to_feature(item, epic, feature)
    ]


def backlogs_planned_for(cfab_dir: Path, epic: str, feature: str) -> tuple[list[str], list[dict[str, str]]]:
    """Name the projects with an item planned for a feature, and those whose backlog cannot be read."""
    loaded, broken = read_all_backlogs(cfab_dir)
    concerned = [
        project_id
        for project_id, backlog in loaded.items()
        if any(bl.is_plan_for(item.get("plan"), epic, feature) for item in backlog.items.values())
    ]
    skipped = [
        {"project_id": project_id, "reason": str(exc.details.get("reason"))} for project_id, exc in broken.items()
    ]
    return concerned, skipped
