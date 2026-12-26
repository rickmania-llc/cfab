"""``cfab show`` — one entity, full curated detail (R2/R8).

Provides:
  show epic <epic>
  show quest <epic> <quest>
  show feature <epic> <feature>
  show grail <epic> <quest>
  show rd <epic> <feature> <rd>
  show plan <epic> <feature> <plan>
  show system <project> <slug>
  show integration <id>
  show code-map <project> [<path>]
  show index-status <project>
  show test-config <project>
  show roadmap <epic> <slug>
  show roadmap-doc <epic> <roadmap> <doc>
  show roadmap-log <epic> <roadmap> [--limit N]

All views return a gateway-envelope JSON with a ``data`` key containing the
curated, schema-shaped projection.  Not-found surfaces through the structured
error contract with helpful ``available_*`` / ``sample_paths`` fields.
"""

from __future__ import annotations

import dataclasses
import json
import sys
from dataclasses import asdict
from pathlib import Path
from typing import Any

import click

from ... import envelope as env
from ...config import CFAB_DIR
from ..knowledge_reader import KnowledgeReader
from ..planning_reader import PlanningReader
from ..roadmap_reader import RoadmapReader, io_failure, log_failure
from ..run_reader import RunReader
from ..test_config import project_test_config


def _emit_show(verb: str, data: Any) -> None:
    """Emit a read-only show envelope and exit 0."""

    def _serial(obj):
        if dataclasses.is_dataclass(obj) and not isinstance(obj, type):
            return asdict(obj)
        if hasattr(obj, "model_dump"):
            return obj.model_dump()
        return str(obj)

    payload = {
        "ok": True,
        "verb": verb,
        "data": data if isinstance(data, dict) else _serial(data),
    }
    sys.stdout.write(json.dumps(payload, indent=2, default=_serial))
    sys.stdout.write("\n")
    sys.stdout.flush()
    sys.exit(0)


def _not_found(verb: str, message: str, details: dict | None = None) -> None:
    env.error(verb=verb, code=env.EC_VALIDATION, message=message, details=details)


def _get_readers(ctx: click.Context) -> tuple[PlanningReader, KnowledgeReader]:
    cfab_dir: Path = ctx.obj.get("cfab_dir", CFAB_DIR)
    return (
        PlanningReader(planning_dir=cfab_dir / "planning"),
        KnowledgeReader(knowledge_root=cfab_dir / "knowledge"),
    )


def _get_run_reader(ctx: click.Context) -> RunReader:
    cfab_dir: Path = ctx.obj.get("cfab_dir", CFAB_DIR)
    return RunReader(runs_dir=cfab_dir / "factory" / "runs")


# ---------------------------------------------------------------------------
# Group
# ---------------------------------------------------------------------------


@click.group("show", cls=env.GatewayGroup)
def show_group() -> None:
    """Show one entity in full curated detail (read-only)."""


# ---------------------------------------------------------------------------
# Planning — epic / quest / feature / grail / rd / plan
# ---------------------------------------------------------------------------


@show_group.command("epic")
@click.argument("epic")
@click.pass_context
def show_epic(ctx: click.Context, epic: str) -> None:
    """Show full epic details: metadata, quests[], features[], timestamps (R8).

    Parallel to `show quest`/`show feature` — the previously-missing read
    verb the desktop epic-detail pane needs (only `list epics` existed
    before this). Read-only; returns the full curated `Epic` projection so
    the detail pane needs no second call.
    """
    pr, _ = _get_readers(ctx)
    result = pr.get_epic(epic)
    if result is None:
        available = [e.slug for e in pr.get_epics()]
        _not_found(
            "show epic",
            f"Epic '{epic}' not found.",
            {"available_epics": available},
        )
    _emit_show("show epic", result)


@show_group.command("quest")
@click.argument("epic")
@click.argument("quest")
@click.pass_context
def show_quest(ctx: click.Context, epic: str, quest: str) -> None:
    """Show full quest details: metadata, shard_map, referenced_by_features."""
    pr, _ = _get_readers(ctx)
    result = pr.get_quest(epic, quest)
    if result is None:
        available = [q.slug for q in pr.list_quests(epic)]
        _not_found(
            "show quest",
            f"Quest '{quest}' not found in epic '{epic}'.",
            {"available_quests": available},
        )
    _emit_show("show quest", result)


@show_group.command("feature")
@click.argument("epic")
@click.argument("feature")
@click.pass_context
def show_feature(ctx: click.Context, epic: str, feature: str) -> None:
    """Show full feature details: metadata, quest_refs, rds, plans."""
    pr, _ = _get_readers(ctx)
    result = pr.get_feature(epic, feature)
    if result is None:
        available = [f.slug for f in pr.list_features(epic)]
        _not_found(
            "show feature",
            f"Feature '{feature}' not found in epic '{epic}'.",
            {"available_features": available},
        )
    _emit_show("show feature", result)


@show_group.command("grail")
@click.argument("epic")
@click.argument("quest")
@click.pass_context
def show_grail(ctx: click.Context, epic: str, quest: str) -> None:
    """Show quest grail document.  Returns exists=false when absent (not an error)."""
    pr, _ = _get_readers(ctx)
    # Verify quest exists first
    quest_obj = pr.get_quest(epic, quest)
    if quest_obj is None:
        available = [q.slug for q in pr.list_quests(epic)]
        _not_found(
            "show grail",
            f"Quest '{quest}' not found in epic '{epic}'.",
            {"available_quests": available},
        )
    result = pr.get_grail(epic, quest)
    _emit_show("show grail", result)


@show_group.command("rd")
@click.argument("epic")
@click.argument("feature")
@click.argument("rd")
@click.pass_context
def show_rd(ctx: click.Context, epic: str, feature: str, rd: str) -> None:
    """Show RD markdown document."""
    pr, _ = _get_readers(ctx)
    result = pr.get_rd(epic, feature, rd)
    _emit_show("show rd", result)


@show_group.command("plan")
@click.argument("epic")
@click.argument("feature")
@click.argument("plan")
@click.pass_context
def show_plan(ctx: click.Context, epic: str, feature: str, plan: str) -> None:
    """Show plan markdown document."""
    pr, _ = _get_readers(ctx)
    result = pr.get_plan(epic, feature, plan)
    _emit_show("show plan", result)


# ---------------------------------------------------------------------------
# Knowledge — system / integration / code-map / index-status
# ---------------------------------------------------------------------------


@show_group.command("system")
@click.argument("project")
@click.argument("slug")
@click.pass_context
def show_system(ctx: click.Context, project: str, slug: str) -> None:
    """Show full system documentation."""
    _, kr = _get_readers(ctx)
    result = kr.get_system(project, slug)
    if result is None:
        available = [s["slug"] for s in kr.list_systems(project_id=project)]
        _not_found(
            "show system",
            f"System '{slug}' not found in project '{project}'.",
            {"available_systems": available},
        )
    _emit_show("show system", result)


@show_group.command("integration")
@click.argument("id_")
@click.pass_context
def show_integration(ctx: click.Context, id_: str) -> None:
    """Show full integration documentation."""
    _, kr = _get_readers(ctx)
    result = kr.get_integration(id_)
    if result is None:
        available = [i["id"] for i in kr.list_integrations()]
        _not_found(
            "show integration",
            f"Integration '{id_}' not found.",
            {"available_integrations": available},
        )
    _emit_show("show integration", result)


@show_group.command("code-map")
@click.argument("project")
@click.argument("source_path", default="")
@click.pass_context
def show_code_map(ctx: click.Context, project: str, source_path: str) -> None:
    """Show code-map for a directory.  Returns parent/children navigation."""
    _, kr = _get_readers(ctx)
    result = kr.get_code_map(project, source_path)
    if result is None:
        toc = kr.get_code_map_toc(project)
        sample_paths = list(toc.keys())[:5]
        _not_found(
            "show code-map",
            f"Code-map for path '{source_path}' not found in project '{project}'.",
            {"sample_paths": sample_paths},
        )
    _emit_show("show code-map", result)


@show_group.command("index-status")
@click.argument("project")
@click.pass_context
def show_index_status(ctx: click.Context, project: str) -> None:
    """Show project indexing state (status, indexed_at, git_commit, partitions)."""
    _, kr = _get_readers(ctx)
    result = kr.get_project(project)
    if result is None:
        available = [p["id"] for p in kr.list_projects()]
        _not_found(
            "show index-status",
            f"Project '{project}' not found.",
            {"available_projects": available},
        )
    # Return a curated index-status projection (not the full project object)
    import dataclasses as dc
    d = dc.asdict(result)
    # Flatten for index-status view
    index_status = {
        "project_id": d["id"],
        "name": d["name"],
        "path": d["path"],
        "branch": d["branch"],
        "status": d["status"],
        "indexed_at": d["indexed_at"],
        "git_commit": d["git_commit"],
        "partition_summary": {
            "systems": len(d.get("systems", [])),
            "components": len(d.get("components", [])),
        },
    }
    _emit_show("show index-status", index_status)


@show_group.command("test-config")
@click.argument("project")
@click.pass_context
def show_test_config(ctx: click.Context, project: str) -> None:
    """Show a project's test config with its state, base token and testing summary."""
    cfab_dir: Path = ctx.obj.get("cfab_dir", CFAB_DIR)
    # Same existence rule as `testconfig set`: the project directory, not projects.json.
    if not (cfab_dir / "knowledge" / "projects" / project).is_dir():
        _, kr = _get_readers(ctx)
        _not_found(
            "show test-config",
            f"Project '{project}' not found.",
            {"available_projects": [p["id"] for p in kr.list_projects()]},
        )
    _emit_show("show test-config", {"project_id": project, **project_test_config(cfab_dir, project)})


# ---------------------------------------------------------------------------
# Factory run view (execution-gateway-surface R4) — read-only projection
# over the agent-owned factory/runs/ workspace. No run write verb.
# ---------------------------------------------------------------------------


@show_group.command("run")
@click.argument("run_id")
@click.pass_context
def show_run(ctx: click.Context, run_id: str) -> None:
    """Show full run projection: run-state.json + project.json fields."""
    reader = _get_run_reader(ctx)
    result = reader.get_run(run_id)
    if result is None:
        _not_found(
            "show run",
            f"Run '{run_id}' not found.",
            {"run_id": run_id},
        )
    _emit_show("show run", result)


@show_group.command("roadmap")
@click.argument("epic")
@click.argument("slug")
@click.pass_context
def show_roadmap(ctx: click.Context, epic: str, slug: str) -> None:
    """Show a roadmap with every item's derived status, its counts, documents and latest log entry."""
    try:
        reader, loaded = _load_roadmap(ctx, "show roadmap", epic, slug)
        data = reader.show(epic, slug, loaded)
    except OSError as exc:
        io_failure("show roadmap", exc)
    _emit_show("show roadmap", data)


@show_group.command("roadmap-doc")
@click.argument("epic")
@click.argument("roadmap")
@click.argument("doc")
@click.pass_context
def show_roadmap_doc(ctx: click.Context, epic: str, roadmap: str, doc: str) -> None:
    """Show one roadmap document with its body; the roadmap.json need not be valid."""
    try:
        reader = _roadmap_reader(ctx, "show roadmap-doc", epic, roadmap)
        path = reader.document_path(epic, roadmap, doc)
        data = reader.document(path) if path is not None else None
    except FileNotFoundError:
        data = None
    except OSError as exc:
        io_failure("show roadmap-doc", exc)
    if data is None:
        _not_found("show roadmap-doc", f"Document '{doc}' not found in roadmap '{roadmap}'.",
                   {"available_docs": [d["name"] for d in reader.documents(epic, roadmap)]})
    _emit_show("show roadmap-doc", data)


@show_group.command("roadmap-log")
@click.argument("epic")
@click.argument("roadmap")
@click.option("--limit", type=click.IntRange(min=1), default=None, help="Only the N newest entries.")
@click.pass_context
def show_roadmap_log(ctx: click.Context, epic: str, roadmap: str, limit: int | None) -> None:
    """Show a roadmap's log entries, newest first; the roadmap.json need not be valid."""
    try:
        reader = _roadmap_reader(ctx, "show roadmap-log", epic, roadmap)
        data, reason = reader.log(epic, roadmap, limit)
    except OSError as exc:
        io_failure("show roadmap-log", exc)
    if reason is not None:
        log_failure("show roadmap-log", epic, roadmap, reason)
    _emit_show("show roadmap-log", data)


def _roadmap_reader(ctx: click.Context, verb: str, epic: str, slug: str) -> RoadmapReader:
    """The reader for an existing roadmap; an unknown epic or roadmap exits as a not-found."""
    reader = RoadmapReader(ctx.obj.get("cfab_dir", CFAB_DIR))
    if reader.epic_dir(epic) is None:
        _not_found(verb, f"Epic '{epic}' not found.", {"available_epics": reader.epics()})
    if slug not in reader.slugs(epic):
        _not_found(verb, f"Roadmap '{slug}' not found in epic '{epic}'.",
                   {"available_roadmaps": reader.slugs(epic)})
    return reader


def _load_roadmap(ctx: click.Context, verb: str, epic: str, slug: str) -> tuple[RoadmapReader, dict]:
    reader = _roadmap_reader(ctx, verb, epic, slug)
    loaded = reader.load(epic, slug)
    if loaded["problems"]:
        env.error(verb, env.EC_INTEGRITY, reader.integrity_message(slug, loaded["problems"]),
                  {"epic": epic, "roadmap": slug, "problems": loaded["problems"]})
    return reader, loaded
