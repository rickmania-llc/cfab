"""``cfab context`` — context-bundle tier (R3).

Provides:
  context quest <epic> <quest> --for shard|synthesize
  context feature <epic> <feature> --for rd|plan
  context epic <epic> --for feature|quest
  context status
  context overview
  context roadmap <epic> <slug> --for planner

Each bundle composes the R1/R2 reader projections and emits them via the gateway
envelope in a single response.  Server-side freshness: every call is computed
fresh; there is no cache.

The ``status``/``overview`` bundle includes server-computed git freshness via
the R4 path resolver + the freshness helper.

SCOPE EXCLUSIONS: no bundle includes schemas.md, templates, mcp-usage.md,
or CLAUDE.md (those reads disappear, R8).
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
from ..test_config import bundle_keys as test_config_bundle_keys
from ..freshness import compute_all_freshness, compute_all_system_staleness, FreshnessResult


def _emit_context(verb: str, data: Any) -> None:
    """Emit a read-only context-bundle envelope and exit 0."""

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


def _get_readers(ctx: click.Context) -> tuple[PlanningReader, KnowledgeReader, Path]:
    cfab_dir: Path = ctx.obj.get("cfab_dir", CFAB_DIR)
    return (
        PlanningReader(planning_dir=cfab_dir / "planning"),
        KnowledgeReader(knowledge_root=cfab_dir / "knowledge"),
        cfab_dir,
    )


# ---------------------------------------------------------------------------
# Group
# ---------------------------------------------------------------------------


@click.group("context", cls=env.GatewayGroup)
def context_group() -> None:
    """Context bundles — exactly what a task needs, in one fresh call (read-only)."""


# ---------------------------------------------------------------------------
# Quest context bundles
# ---------------------------------------------------------------------------


@context_group.command("quest")
@click.argument("epic")
@click.argument("quest")
@click.option(
    "--for",
    "for_target",
    required=True,
    type=click.Choice(["shard", "synthesize"], case_sensitive=False),
    help="Which task's context to load: shard (shard-researcher) or synthesize (grail-synthesizer).",
)
@click.pass_context
def context_quest(ctx: click.Context, epic: str, quest: str, for_target: str) -> None:
    """Load quest context for a specific task.

    --for shard: goal.md + quest.json (shard map) + prior completed shards.
    --for synthesize: goal.md + quest.json + all shards + dependent-feature list.
    """
    pr, _, _ = _get_readers(ctx)

    quest_obj = pr.get_quest(epic, quest)
    if quest_obj is None:
        available = [q.slug for q in pr.list_quests(epic)]
        _not_found(
            f"context quest --for {for_target}",
            f"Quest '{quest}' not found in epic '{epic}'.",
            {"available_quests": available},
        )

    grail = pr.get_grail(epic, quest)
    all_shards = pr.list_shards(epic, quest)

    if for_target == "shard":
        # shard-researcher: goal + shard_map + prior completed shards only
        completed_shards = [
            asdict(s) for s in all_shards if s.status == "complete"
        ]
        bundle = {
            "quest": asdict(quest_obj),
            "completed_shards": completed_shards,
            # grail included for orientation if it exists
            "grail": asdict(grail) if grail.exists else None,
        }
    else:
        # synthesize: goal + quest.json + ALL shards + dependent-feature list
        bundle = {
            "quest": asdict(quest_obj),
            "all_shards": [asdict(s) for s in all_shards],
            "grail": asdict(grail),
        }

    _emit_context(f"context quest --for {for_target}", bundle)


# ---------------------------------------------------------------------------
# Feature context bundles
# ---------------------------------------------------------------------------


@context_group.command("feature")
@click.argument("epic")
@click.argument("feature")
@click.option(
    "--for",
    "for_target",
    required=True,
    type=click.Choice(["rd", "plan", "factory"], case_sensitive=False),
    help="Which task's context to load: rd (rd-writer), plan (plan-writer), or factory (the execution gateway).",
)
@click.option(
    "--rd",
    "rd_slug_opt",
    default=None,
    help="RD slug selector for --for factory (default: the feature's first RD; forward-compatible with multi-RD features).",
)
@click.pass_context
def context_feature(
    ctx: click.Context, epic: str, feature: str, for_target: str, rd_slug_opt: str | None
) -> None:
    """Load feature context for a specific task.

    --for rd (headline bundle): FRD body + every completed grail + related-knowledge refs.
    --for plan: target RD body + feature context (FRD + feature.json metadata).
    --for factory: FRD body + target RD/plan bodies + test_config + factory_runs[]
        + the resolved project path + the project test config, its state, base
        token and testing summary — the /cfab-factory orchestrator's and
        /cfab-review's one-call gateway bundle.
    """
    pr, kr, cfab_dir = _get_readers(ctx)

    feature_obj = pr.get_feature(epic, feature)
    if feature_obj is None:
        available = [f.slug for f in pr.list_features(epic)]
        _not_found(
            f"context feature --for {for_target}",
            f"Feature '{feature}' not found in epic '{epic}'.",
            {"available_features": available},
        )

    if for_target == "rd":
        # rd-writer: FRD body + every COMPLETED grail + related-knowledge refs
        # (RD R3a). Gate inclusion on the quest_ref *completion* status, not
        # merely on grail-file existence: a stale/partial grail.md on a
        # non-complete quest_ref must NOT leak into the headline bundle. The
        # feature's quest_ref status is the authoritative per-feature
        # completion signal (it is what the FRD's "Complete (Grails Available)"
        # section is derived from). A grail is included only when the quest_ref
        # is complete AND a synthesized grail exists.
        completed_grails = []
        for qr in feature_obj.quest_refs:
            if qr.status != "complete":
                continue
            # Confirm the quest exists (it is in the same epic for now).
            quest_obj = pr.get_quest(epic, qr.slug)
            if quest_obj is None:
                continue
            grail = pr.get_grail(epic, qr.slug)
            if grail.exists:
                completed_grails.append(asdict(grail))

        bundle = {
            "feature": asdict(feature_obj),
            "completed_grails": completed_grails,
            "related_knowledge": {
                "systems": feature_obj.related_systems,
                "integrations": feature_obj.related_integrations,
                "projects": feature_obj.related_projects,
            },
        }

    elif for_target == "plan":
        # plan-writer: RD body + feature context (FRD + metadata)
        # Get the first (or only) RD body
        rd_content = None
        if feature_obj.rds:
            rd_summary = feature_obj.rds[0]
            rd_doc = pr.get_rd(epic, feature, rd_summary.slug)
            rd_content = asdict(rd_doc) if rd_doc else None

        bundle = {
            "feature": asdict(feature_obj),
            "rd": rd_content,
        }

    else:
        # The orchestrator's and review's bundle. related_projects[0] supplies both
        # the project path and the project test config, so the factory never reads
        # projects.json or test-config.json itself.
        rd_summary = None
        if rd_slug_opt:
            rd_summary = next((r for r in feature_obj.rds if r.slug == rd_slug_opt), None)
        elif feature_obj.rds:
            rd_summary = feature_obj.rds[0]

        rd_content = None
        plan_content = None
        if rd_summary is not None:
            rd_doc = pr.get_rd(epic, feature, rd_summary.slug)
            rd_content = asdict(rd_doc) if rd_doc else None

            plan_summary = next(
                (p for p in feature_obj.plans if p.rd_slug == rd_summary.slug), None
            )
            if plan_summary is not None:
                plan_doc = pr.get_plan(epic, feature, plan_summary.slug)
                plan_content = asdict(plan_doc) if plan_doc else None

        project_id = feature_obj.related_projects[0] if feature_obj.related_projects else None
        project_path = kr.get_project_path(project_id) if project_id else None

        bundle = {
            "feature": asdict(feature_obj),
            "rd": rd_content,
            "plan": plan_content,
            "project_path": project_path,
            **test_config_bundle_keys(cfab_dir, project_id),
        }

    _emit_context(f"context feature --for {for_target}", bundle)


# ---------------------------------------------------------------------------
# Epic context bundles
# ---------------------------------------------------------------------------


@context_group.command("epic")
@click.argument("epic")
@click.option(
    "--for",
    "for_target",
    required=True,
    type=click.Choice(["feature", "quest"], case_sensitive=False),
    help="Which task's context: feature (feature-creator) or quest (quest-creator).",
)
@click.pass_context
def context_epic(ctx: click.Context, epic: str, for_target: str) -> None:
    """Load epic context for a specific task.

    --for feature: epic.json + description.md + existing-quests scan.
    --for quest: epic.json + description.md + existing quests.
    """
    pr, _, _ = _get_readers(ctx)

    epic_obj = pr.get_epic(epic)
    if epic_obj is None:
        available = [e.slug for e in pr.get_epics()]
        _not_found(
            f"context epic --for {for_target}",
            f"Epic '{epic}' not found.",
            {"available_epics": available},
        )

    if for_target == "feature":
        # feature-creator: epic.json + description + existing-quests scan
        bundle = {
            "epic": asdict(epic_obj),
            "existing_quests": [asdict(q) for q in epic_obj.quests],
            "existing_features": [asdict(f) for f in epic_obj.features],
        }
    else:
        # quest-creator: epic.json + description + existing quests
        bundle = {
            "epic": asdict(epic_obj),
            "existing_quests": [asdict(q) for q in epic_obj.quests],
        }

    _emit_context(f"context epic --for {for_target}", bundle)


# ---------------------------------------------------------------------------
# Status / overview rollups
# ---------------------------------------------------------------------------


@context_group.command("status")
@click.pass_context
def context_status(ctx: click.Context) -> None:
    """Planning + knowledge status rollup with server-computed git freshness.

    Computes fresh on every call (no cache).  Includes:
    - Denormalized epic/quest/feature counters (reuses PlanningService.get_epics() pattern)
    - Per-project git-freshness (SHA-staleness, computed via project path + git call)
    """
    pr, kr, cfab_dir = _get_readers(ctx)

    # Planning rollup
    epics = pr.get_epics()
    planning_rollup = [
        {
            "slug": e.slug,
            "name": e.name,
            "status": e.status,
            "quest_count": e.quest_count,
            "quest_complete": e.quest_complete,
            "feature_count": e.feature_count,
            "feature_complete": e.feature_complete,
            "feature_executed": e.feature_executed,
        }
        for e in epics
    ]

    # Knowledge freshness rollup
    freshness_results = compute_all_freshness(cfab_dir / "knowledge", cfg=kr.machine_config())
    projects_rollup = [asdict(f) for f in freshness_results]

    bundle = {
        "planning": {
            "epics": planning_rollup,
            "total_epics": len(epics),
        },
        "knowledge": {
            "projects": projects_rollup,
            "total_projects": len(projects_rollup),
        },
    }

    _emit_context("context status", bundle)


@context_group.command("overview")
@click.option(
    "--with-staleness",
    "with_staleness",
    is_flag=True,
    default=False,
    help=(
        "Annotate each system with server-computed entry-points-scoped git "
        "staleness (git diff {indexed}..HEAD -- entry_points). Adds one git "
        "call per documented system."
    ),
)
@click.pass_context
def context_overview(ctx: click.Context, with_staleness: bool) -> None:
    """Knowledge overview rollup: projects + systems + integrations + candidates.

    With --with-staleness, each system carries a ``staleness`` object
    ({status: fresh|stale|unknown, changed_files, indexed, reason}) and the
    totals gain ``systems_stale`` / ``systems_staleness_unknown`` counters —
    the orchestrator's at-a-glance dashboard signal.
    """
    pr, kr, cfab_dir = _get_readers(ctx)

    projects = kr.list_projects()
    systems = kr.list_systems()
    integrations = kr.list_integrations()

    # Get freshness for all projects
    freshness_results = compute_all_freshness(cfab_dir / "knowledge", cfg=kr.machine_config())
    freshness_map = {r.project_id: asdict(r) for r in freshness_results}

    # Annotate projects with freshness
    annotated_projects = []
    for p in projects:
        p_with_freshness = dict(p)
        p_with_freshness["freshness"] = freshness_map.get(p["id"])
        annotated_projects.append(p_with_freshness)

    totals = {
        "projects": len(projects),
        "systems": len(systems),
        "integrations": len(integrations),
    }

    if with_staleness:
        staleness_results = compute_all_system_staleness(
            cfab_dir / "knowledge", cfg=kr.machine_config()
        )
        staleness_map = {
            (s.project_id, s.slug): asdict(s) for s in staleness_results
        }
        annotated_systems = []
        for s in systems:
            s_annotated = dict(s)
            s_annotated["staleness"] = staleness_map.get(
                (s.get("project_id"), s.get("slug")),
                # Documented .md with no index.json systems[] entry — the
                # metadata carrying indexed/entry_points is missing.
                {"status": "unknown", "reason": "not-registered", "stale": None},
            )
            annotated_systems.append(s_annotated)
        systems = annotated_systems
        totals["systems_stale"] = sum(
            1 for s in systems if s["staleness"].get("status") == "stale"
        )
        totals["systems_staleness_unknown"] = sum(
            1 for s in systems if s["staleness"].get("status") == "unknown"
        )

    bundle = {
        "projects": annotated_projects,
        "systems": systems,
        "integrations": integrations,
        "totals": totals,
    }

    _emit_context("context overview", bundle)


@context_group.command("roadmap")
@click.argument("epic")
@click.argument("slug")
@click.option(
    "--for",
    "for_target",
    required=True,
    type=click.Choice(["planner"], case_sensitive=False),
    help="Which task's context to load: planner (/cfab-planner roadmap mode).",
)
@click.pass_context
def context_roadmap(ctx: click.Context, epic: str, slug: str, for_target: str) -> None:
    """The planner's roadmap bundle: the roadmap, the recent log, the documents and what changed since."""
    verb = "context roadmap --for planner"
    reader = RoadmapReader(ctx.obj.get("cfab_dir", CFAB_DIR))
    if reader.epic_dir(epic) is None:
        _not_found(verb, f"Epic '{epic}' not found.", {"available_epics": reader.epics()})
    if slug not in reader.slugs(epic):
        _not_found(verb, f"Roadmap '{slug}' not found in epic '{epic}'.", {"available_roadmaps": reader.slugs(epic)})
    try:
        loaded = reader.load(epic, slug)
        if loaded["problems"]:
            env.error(verb, env.EC_INTEGRITY, reader.integrity_message(slug, loaded["problems"]),
                      {"epic": epic, "roadmap": slug, "problems": loaded["problems"]})
        entries, reason = reader.read_log(epic, slug)
        if reason is not None:
            log_failure(verb, epic, slug, reason)
        bundle = reader.planner_bundle(epic, slug, entries, loaded)
    except OSError as exc:
        io_failure(verb, exc)
    _emit_context(verb, bundle)
