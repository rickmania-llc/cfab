"""What a feature, a run and a project say about backlog items, worked out when it is read."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ..validation.errors import PreconditionError
from . import backlog as bl

NOT_CONFIRMED = "Not confirmed by the approved run"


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


def _maybe_pairs(items: dict[int, dict[str, Any]]) -> int:
    """Count pairs of live items; filing writes the pointer into one of the two only."""
    live = {n for n, item in items.items() if item.get("merged_into") is None and item.get("state") in ("open", "planned")}
    pairs = set()
    for number in live:
        for other in items[number].get("maybe_same_as") or []:
            standing = bl.standing_number(items, other)
            if standing in live and standing != number:
                pairs.add(frozenset((number, standing)))
    return len(pairs)


def project_counts(cfab_dir: Path, project_id: str) -> dict[str, Any]:
    """The numbers of one project, or what is wrong with its backlog."""
    from .backlog_proposal import summaries

    try:
        items = bl.read_backlog_unlocked(cfab_dir, project_id).items
        proposals = summaries(cfab_dir, project_id, items)
    except PreconditionError as exc:
        return {"project_id": project_id, "problem": exc.message}
    standing = [item for item in items.values() if item.get("merged_into") is None]
    by_state = {state: sum(item.get("state") == state for item in standing) for state in bl.STATES}
    return {
        "project_id": project_id,
        **by_state,
        "all": len(standing),
        "open_by_impact": {
            impact: sum(item.get("state") == "open" and item.get("impact") == impact for item in standing)
            for impact in bl.IMPACTS
        },
        "maybe_pairs": _maybe_pairs(items),
        "proposals": [{key: p[key] for key in ("id", "kind", "sender", "state", "read_by")} for p in proposals],
    }


def counts(cfab_dir: Path, project_ids: list[str]) -> list[dict[str, Any]]:
    """Count the named projects, or every registered one and every one with a backlog."""
    for project_id in project_ids:
        if not bl.project_exists_for_read(cfab_dir, project_id):
            raise PreconditionError(
                f"Unknown project '{project_id}'", details={"reason": "unknown_project", "project_id": project_id}
            )
    everything = bl.registered_project_ids(cfab_dir) | set(bl.backlog_project_ids(cfab_dir))
    return [project_counts(cfab_dir, project_id) for project_id in list(dict.fromkeys(project_ids)) or sorted(everything)]


def _row(project_id: str, items: dict[int, dict[str, Any]], number: int, **more: Any) -> dict[str, Any]:
    item = items[number]
    keys = ("title", "impact", "type", "state", "place")
    return {"item": bl.item_name(project_id, number), **{key: item.get(key) for key in keys}, **more}


def _done_by_run(item: dict[str, Any], run_id: str, record: dict[str, Any] | None) -> dict[str, Any] | None:
    """What the run's sign-off made of an item, or None when it did nothing to it."""
    entry = next((e for e in reversed(item.get("history") or []) if isinstance(e, dict) and e.get("run_id") == run_id), None)
    if entry is None:
        return None
    if entry.get("to") == "fixed":
        resolution = item.get("resolution")
        if isinstance(resolution, dict) and resolution.get("run_id") == run_id:
            return {"did": "fixed", "commit": resolution.get("commit")}
        return {"did": "fixed", "commit": (record or {}).get("fixed_in") or (record or {}).get("commit")}
    return {"did": "not_confirmed", "why": str(entry.get("note") or "").removeprefix(f"{NOT_CONFIRMED}: ")}


def _sightings_of_run(items: dict[int, dict[str, Any]], number: int, run_id: str) -> tuple[str, dict[str, Any]] | None:
    """Say whether the run filed an item or saw it again, with the finding and all sightings counted."""
    sightings = list(items[number].get("sightings") or [])
    for joined in bl.joined_numbers(items, number):
        sightings.extend(items[joined].get("sightings") or [])
    sources = [s.get("source") if isinstance(s, dict) and isinstance(s.get("source"), dict) else {} for s in sightings]
    ours = [n for n, source in enumerate(sources) if source.get("kind") == "run" and source.get("run_id") == run_id]
    if not ours:
        return None
    did = "filed" if ours[0] == 0 else "seen"
    return did, {"did": did, "finding": sources[ours[0]].get("finding"), "times": len(sightings)}


def _answer(rows: dict[str, list[dict[str, Any]]], projects: set[str], broken: dict[str, PreconditionError]) -> dict[str, Any]:
    answer: dict[str, Any] = {"project_ids": sorted(projects), **rows}
    if broken:
        answer["problem"] = f"The backlog of {', '.join(sorted(broken))} cannot be read"
    return answer


def trail_of_feature(cfab_dir: Path, epic: str, feature: str) -> dict[str, Any]:
    """The items planned for a feature or closed through it."""
    loaded, broken = read_all_backlogs(cfab_dir)
    planned, projects = [], set()
    for project_id, backlog in loaded.items():
        for number, item in sorted(backlog.items.items()):
            if item.get("merged_into") is None and belongs_to_feature(item, epic, feature):
                fixed = item.get("state") == "fixed"
                more = {"did": "fixed", "commit": item["resolution"].get("commit")} if fixed else {"did": "planned"}
                planned.append(_row(project_id, backlog.items, number, **more))
                projects.add(project_id)
    return _answer({"planned": planned, "filed": [], "seen": []}, projects, broken)


def trail_of_run(
    cfab_dir: Path, run_id: str, epic: str | None, feature: str | None, records: dict[str, dict[str, Any]], approved: bool
) -> dict[str, Any]:
    """What a run did to the items of its feature, and which items its problems became."""
    loaded, broken = read_all_backlogs(cfab_dir)
    rows: dict[str, list[dict[str, Any]]] = {"planned": [], "filed": [], "seen": []}
    projects = set()
    for project_id, backlog in loaded.items():
        items = backlog.items
        for number, item in sorted(items.items()):
            if item.get("merged_into") is not None:
                continue
            record = records.get(item.get("uid"))
            done = next(
                (d for n in (number, *bl.joined_numbers(items, number))
                 if (d := _done_by_run(items[n], run_id, records.get(items[n].get("uid"))))),
                None,
            )
            # After the approval an item without a record was planned for a later run.
            if done is None and epic and feature and bl.is_plan_for(item.get("plan"), epic, feature) and (record or not approved):
                done = {"did": "planned", "result": record["result"] if record else None}
            if done is not None:
                rows["planned"].append(_row(project_id, items, number, **done))
            sighted = _sightings_of_run(items, number, run_id)
            if sighted is not None:
                rows[sighted[0]].append(_row(project_id, items, number, **sighted[1]))
            if done is not None or sighted is not None:
                projects.add(project_id)
    return _answer(rows, projects, broken)
