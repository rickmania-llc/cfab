"""``cfab list`` — enumeration views with summary fields (R1).

Provides:
  list epics
  list quests --epic <slug>
  list features --epic <slug>
  list projects
  list systems [--project <id>]
  list integrations
  list candidates --project <id>
  list roadmaps [--epic <slug>]

Each view returns a gateway JSON envelope with a ``data`` array of summary
records.  No full artifact bodies are returned — that is the ``show`` tier.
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
from ..planning_reader import PlanningReader, EpicSummary
from ..roadmap_reader import RoadmapReader, io_failure
from ..run_reader import RunReader


def _emit_list(verb: str, data: list[Any]) -> None:
    """Emit a read-only list envelope and exit 0."""

    def _serial(obj):
        if dataclasses.is_dataclass(obj) and not isinstance(obj, type):
            return asdict(obj)
        if hasattr(obj, "model_dump"):
            return obj.model_dump()
        return str(obj)

    payload = {
        "ok": True,
        "verb": verb,
        "data": data,
    }
    sys.stdout.write(json.dumps(payload, indent=2, default=_serial))
    sys.stdout.write("\n")
    sys.stdout.flush()
    sys.exit(0)


def _not_found(verb: str, message: str, details: dict | None = None) -> None:
    env.error(verb=verb, code=env.EC_VALIDATION, message=message, details=details)


def _get_readers(ctx: click.Context) -> tuple[PlanningReader, KnowledgeReader]:
    cfab_dir: Path = ctx.obj.get("cfab_dir", CFAB_DIR)
    planning_reader = PlanningReader(planning_dir=cfab_dir / "planning")
    knowledge_reader = KnowledgeReader(knowledge_root=cfab_dir / "knowledge")
    return planning_reader, knowledge_reader


def _get_run_reader(ctx: click.Context) -> RunReader:
    cfab_dir: Path = ctx.obj.get("cfab_dir", CFAB_DIR)
    return RunReader(runs_dir=cfab_dir / "factory" / "runs")


# ---------------------------------------------------------------------------
# Group
# ---------------------------------------------------------------------------


@click.group("list", cls=env.GatewayGroup)
def list_group() -> None:
    """Enumerate entities with summary fields (read-only)."""


# ---------------------------------------------------------------------------
# Planning views
# ---------------------------------------------------------------------------


@list_group.command("epics")
@click.pass_context
def list_epics(ctx: click.Context) -> None:
    """List all epics with denormalized progress counters."""
    pr, _ = _get_readers(ctx)
    summaries = pr.get_epics()

    def _summary_to_dict(s: EpicSummary) -> dict:
        return {
            "slug": s.slug,
            "name": s.name,
            "status": s.status,
            "quest_count": s.quest_count,
            "quest_complete": s.quest_complete,
            "feature_count": s.feature_count,
            "feature_complete": s.feature_complete,
            "feature_executed": s.feature_executed,
            "feature_dev_frd": s.feature_dev_frd,
            "feature_dev_frd_executed": s.feature_dev_frd_executed,
            "related_projects": s.related_projects,
            "created_at": s.created_at,
            "updated_at": s.updated_at,
        }

    _emit_list("list epics", [_summary_to_dict(s) for s in summaries])


@list_group.command("quests")
@click.option("--epic", required=True, help="Epic slug to scope quests to.")
@click.pass_context
def list_quests(ctx: click.Context, epic: str) -> None:
    """List quests scoped to an epic."""
    pr, _ = _get_readers(ctx)

    # Verify epic exists
    cfab_dir: Path = ctx.obj.get("cfab_dir", CFAB_DIR)
    epic_file = cfab_dir / "planning" / "epics" / epic / "epic.json"
    if not epic_file.exists():
        _not_found(
            "list quests",
            f"Epic '{epic}' not found.",
            {"available_epics": [
                e.slug for e in pr.get_epics()
            ]},
        )

    quests = pr.list_quests(epic)
    _emit_list("list quests", [
        {
            "slug": q.slug,
            "name": q.name,
            "status": q.status,
            "created_by_feature": q.created_by_feature,
            "epic": epic,
        }
        for q in quests
    ])


@list_group.command("features")
@click.option("--epic", required=True, help="Epic slug to scope features to.")
@click.pass_context
def list_features(ctx: click.Context, epic: str) -> None:
    """List features scoped to an epic."""
    pr, _ = _get_readers(ctx)

    # Verify epic exists
    cfab_dir: Path = ctx.obj.get("cfab_dir", CFAB_DIR)
    epic_file = cfab_dir / "planning" / "epics" / epic / "epic.json"
    if not epic_file.exists():
        _not_found(
            "list features",
            f"Epic '{epic}' not found.",
            {"available_epics": [e.slug for e in pr.get_epics()]},
        )

    features = pr.list_features(epic)
    _emit_list("list features", [
        {
            "slug": f.slug,
            "name": f.name,
            "status": f.status,
            "type": f.type,
            "quest_progress": f.quest_progress,
            "rd_progress": f.rd_progress,
            "epic": epic,
        }
        for f in features
    ])


# ---------------------------------------------------------------------------
# Knowledge views
# ---------------------------------------------------------------------------


@list_group.command("projects")
@click.pass_context
def list_projects(ctx: click.Context) -> None:
    """List all indexed projects."""
    _, kr = _get_readers(ctx)
    projects = kr.list_projects()
    _emit_list("list projects", projects)


@list_group.command("systems")
@click.option("--project", default=None, help="Project id to scope systems to.")
@click.pass_context
def list_systems(ctx: click.Context, project: str | None) -> None:
    """List systems, optionally scoped to a project."""
    _, kr = _get_readers(ctx)
    systems = kr.list_systems(project_id=project)
    _emit_list("list systems", systems)


@list_group.command("integrations")
@click.pass_context
def list_integrations(ctx: click.Context) -> None:
    """List all integrations."""
    _, kr = _get_readers(ctx)
    integrations = kr.list_integrations()
    _emit_list("list integrations", integrations)


@list_group.command("candidates")
@click.option("--project", required=True, help="Project id to scope candidates to.")
@click.pass_context
def list_candidates(ctx: click.Context, project: str) -> None:
    """List knowledge candidates for a project."""
    _, kr = _get_readers(ctx)
    candidates = kr.list_candidates(project_id=project)
    _emit_list("list candidates", candidates)


# ---------------------------------------------------------------------------
# Factory run views (execution-gateway-surface R4) — read-only projections
# over the agent-owned factory/runs/ workspace. No run write verbs.
# ---------------------------------------------------------------------------


@list_group.command("runs")
@click.option(
    "--status",
    default=None,
    type=click.Choice(["running", "completed", "failed", "cancelled"]),
    help="Filter runs by status.",
)
@click.pass_context
def list_runs(ctx: click.Context, status: str | None) -> None:
    """List factory runs from run-state.json (read-only).

    A run dir with no run-state.json is skipped, not an error.
    """
    reader = _get_run_reader(ctx)
    runs = reader.list_runs(status=status)
    _emit_list("list runs", [asdict(r) for r in runs])


@list_group.command("roadmaps")
@click.option("--epic", default=None, help="Only this epic's roadmaps.")
@click.pass_context
def list_roadmaps(ctx: click.Context, epic: str | None) -> None:
    """Roadmap summaries by registry epic, then slug; a roadmap that fails to load is listed as invalid."""
    reader = RoadmapReader(ctx.obj.get("cfab_dir", CFAB_DIR))
    if epic is not None and reader.epic_dir(epic) is None:
        _not_found("list roadmaps", f"Epic '{epic}' not found.", {"available_epics": reader.epics()})
    epics = [epic] if epic is not None else reader.epics()
    data = []
    try:
        for e in epics:
            for slug in reader.slugs(e):
                try:
                    data.append(reader.summary(e, slug))
                except FileNotFoundError:
                    continue  # deleted after the listing
    except OSError as exc:
        io_failure("list roadmaps", exc)
    _emit_list("list roadmaps", data)
