"""Synchronous planning reader for the cfab CLI read layer.

This is a port of the async ``PlanningService`` from cfab-ui/backend into a
synchronous form suitable for the CLI subprocess model.  The projection shapes
are compatible with the cfab-ui second consumer (no reshaping needed).

All methods are read-only — no write path is touched.
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from .backlog_reader import items_of_feature
from .roadmap_reader import RoadmapReader

logger = logging.getLogger("cfab.views.planning_reader")


# ---------------------------------------------------------------------------
# Data models (compatible with cfab_ui models/planning.py shapes)
# ---------------------------------------------------------------------------


@dataclass
class EpicSummary:
    """Epic summary for list view."""
    slug: str
    name: str
    status: str
    quest_count: int = 0
    quest_complete: int = 0
    feature_count: int = 0
    feature_complete: int = 0
    feature_executed: int = 0
    feature_dev_frd: int = 0
    feature_dev_frd_executed: int = 0
    related_projects: list[str] = field(default_factory=list)
    created_at: Optional[str] = None
    updated_at: Optional[str] = None


@dataclass
class QuestSummary:
    """Quest summary within epic."""
    slug: str
    name: str
    status: str
    created_by_feature: Optional[str] = None


@dataclass
class FeatureSummary:
    """Feature summary within epic."""
    slug: str
    name: str
    status: str
    type: Optional[str] = None
    quest_progress: Optional[str] = None
    rd_progress: Optional[str] = None


@dataclass
class Epic:
    """Full epic details."""
    slug: str
    name: str
    status: str
    description: str
    related_projects: list[str] = field(default_factory=list)
    quests: list[QuestSummary] = field(default_factory=list)
    features: list[FeatureSummary] = field(default_factory=list)
    created_at: Optional[str] = None
    updated_at: Optional[str] = None


@dataclass
class ShardSummary:
    """Shard within quest."""
    slug: str
    question: str
    status: str
    priority: int = 1
    depends_on: list[str] = field(default_factory=list)
    completed_at: Optional[str] = None


@dataclass
class Quest:
    """Full quest details."""
    slug: str
    name: str
    status: str
    goal_summary: str = ""
    goal_content: str = ""
    shard_map: list[ShardSummary] = field(default_factory=list)
    referenced_by_features: list[str] = field(default_factory=list)
    related_projects: list[str] = field(default_factory=list)
    related_systems: list[str] = field(default_factory=list)
    created_at: Optional[str] = None
    updated_at: Optional[str] = None


@dataclass
class GrailDocument:
    """Quest grail (synthesis) document."""
    quest_slug: str
    content: str
    exists: bool


@dataclass
class ShardDocument:
    """Individual shard document."""
    slug: str
    question: str
    status: str
    content: str
    exists: bool


@dataclass
class QuestRef:
    """Quest reference in feature."""
    slug: str
    status: str = ""
    provides: str = ""
    grail_path: str = ""


@dataclass
class RDSummary:
    """Requirements Document summary."""
    slug: str
    name: str
    scope: str = ""
    layer: str = ""
    status: str = ""
    path: str = ""


@dataclass
class PlanSummary:
    """Implementation Plan summary."""
    slug: str
    name: str
    rd_slug: str = ""
    status: str = ""
    path: str = ""
    requirements: Optional[int] = None  # O5: live contract field (GAP-V2); stories was legacy
    executed: bool = False


@dataclass
class Feature:
    """Full feature details."""
    slug: str
    name: str
    status: str
    type: Optional[str] = None
    size: Optional[str] = None
    size_details: Optional[dict] = None
    frd_content: str = ""
    quest_refs: list[QuestRef] = field(default_factory=list)
    related_projects: list[str] = field(default_factory=list)
    related_systems: list[str] = field(default_factory=list)
    related_integrations: list[str] = field(default_factory=list)
    rds: list[RDSummary] = field(default_factory=list)
    plans: list[PlanSummary] = field(default_factory=list)
    created_at: Optional[str] = None
    updated_at: Optional[str] = None
    executed_at: Optional[str] = None  # O5: populated by mark-executed
    # execution-gateway-surface R3: surfaced for the `--for factory` bundle.
    test_config: Optional[dict] = None
    factory_runs: list[dict] = field(default_factory=list)
    roadmap_items: list[dict] = field(default_factory=list)
    roadmap_issues: list[dict] = field(default_factory=list)
    backlog_items: list[dict] = field(default_factory=list)


@dataclass
class DocumentContent:
    """Generic markdown document response."""
    path: str
    content: str
    exists: bool


# ---------------------------------------------------------------------------
# Reader
# ---------------------------------------------------------------------------

_T24_RE = re.compile(r"(\d{4}-\d{2}-\d{2})T24:00:00")


def _fix_t24(match: re.Match) -> str:
    from datetime import date, timedelta
    d = date.fromisoformat(match.group(1))
    return (d + timedelta(days=1)).isoformat() + "T00:00:00"


def _sanitize_timestamps(obj):
    if isinstance(obj, str):
        return _T24_RE.sub(_fix_t24, obj)
    if isinstance(obj, dict):
        return {k: _sanitize_timestamps(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_sanitize_timestamps(item) for item in obj]
    return obj


class PlanningReader:
    """Synchronous read-only view of the planning layer.

    Instantiate with a ``planning_dir`` path (the ``planning/`` sub-directory
    of ``~/.cfab/``).
    """

    def __init__(self, planning_dir: Path) -> None:
        self.planning_dir = planning_dir

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    def _read_json(self, path: Path) -> Optional[dict]:
        if not path.exists():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return _sanitize_timestamps(data)
        except (json.JSONDecodeError, OSError) as exc:
            logger.error("Failed to read JSON %s: %s", path, exc)
            return None

    def _read_markdown(self, path: Path) -> str:
        if not path.exists():
            return ""
        try:
            return path.read_text(encoding="utf-8")
        except OSError as exc:
            logger.error("Failed to read markdown %s: %s", path, exc)
            return ""

    # ------------------------------------------------------------------
    # Epics
    # ------------------------------------------------------------------

    def get_epics(self) -> list[EpicSummary]:
        """List all epics with denormalized counters."""
        epics_file = self.planning_dir / "epics.json"
        data = self._read_json(epics_file)
        if not data:
            return []

        summaries: list[EpicSummary] = []
        for e in data.get("epics", []):
            detail_file = self.planning_dir / "epics" / e["slug"] / "epic.json"
            detail = self._read_json(detail_file)

            quest_count = 0
            quest_complete = 0
            feature_count = 0
            feature_complete = 0
            feature_executed = 0
            feature_dev_frd = 0
            feature_dev_frd_executed = 0
            related_projects: list[str] = []

            if detail:
                quests = detail.get("quests", [])
                quest_count = len(quests)
                quest_complete = sum(1 for q in quests if q.get("status") == "complete")

                features = detail.get("features", [])
                feature_dev_frd = sum(1 for f in features if f.get("type") == "dev_frd")
                feature_dev_frd_executed = sum(
                    1 for f in features
                    if f.get("type") == "dev_frd" and f.get("status") == "executed"
                )
                feature_count = sum(1 for f in features if f.get("type") != "dev_frd")
                feature_complete = sum(
                    1 for f in features
                    if f.get("type") != "dev_frd"
                    and f.get("status") in ("complete", "executed")
                )
                feature_executed = sum(
                    1 for f in features
                    if f.get("type") != "dev_frd" and f.get("status") == "executed"
                )
                related_projects = detail.get("related_projects", [])

            summaries.append(EpicSummary(
                slug=e["slug"],
                name=e["name"],
                status=e.get("status", "active"),
                quest_count=quest_count,
                quest_complete=quest_complete,
                feature_count=feature_count,
                feature_complete=feature_complete,
                feature_executed=feature_executed,
                feature_dev_frd=feature_dev_frd,
                feature_dev_frd_executed=feature_dev_frd_executed,
                related_projects=related_projects,
                created_at=e.get("created_at"),
                updated_at=e.get("updated_at"),
            ))

        return summaries

    def get_epic(self, slug: str) -> Optional[Epic]:
        """Get full epic details."""
        epic_dir = self.planning_dir / "epics" / slug
        data = self._read_json(epic_dir / "epic.json")
        if not data:
            return None

        description = self._read_markdown(epic_dir / "description.md")

        quests = [
            QuestSummary(
                slug=q["slug"],
                name=q["name"],
                status=q.get("status", "pending"),
                created_by_feature=q.get("created_by_feature"),
            )
            for q in data.get("quests", [])
        ]
        features = [
            FeatureSummary(
                slug=f["slug"],
                name=f["name"],
                status=f.get("status", "draft"),
                type=f.get("type"),
                quest_progress=f.get("quest_progress"),
                rd_progress=f.get("rd_progress"),
            )
            for f in data.get("features", [])
        ]

        return Epic(
            slug=data["slug"],
            name=data["name"],
            status=data.get("status", "active"),
            description=description,
            related_projects=data.get("related_projects", []),
            quests=quests,
            features=features,
            created_at=data.get("created_at"),
            updated_at=data.get("updated_at"),
        )

    def list_quests(self, epic_slug: str) -> list[QuestSummary]:
        """List quests for an epic from the denormalized epic.json."""
        epic_dir = self.planning_dir / "epics" / epic_slug
        data = self._read_json(epic_dir / "epic.json")
        if not data:
            return []
        return [
            QuestSummary(
                slug=q["slug"],
                name=q["name"],
                status=q.get("status", "pending"),
                created_by_feature=q.get("created_by_feature"),
            )
            for q in data.get("quests", [])
        ]

    def list_features(self, epic_slug: str) -> list[FeatureSummary]:
        """List features for an epic from the denormalized epic.json."""
        epic_dir = self.planning_dir / "epics" / epic_slug
        data = self._read_json(epic_dir / "epic.json")
        if not data:
            return []
        return [
            FeatureSummary(
                slug=f["slug"],
                name=f["name"],
                status=f.get("status", "draft"),
                type=f.get("type"),
                quest_progress=f.get("quest_progress"),
                rd_progress=f.get("rd_progress"),
            )
            for f in data.get("features", [])
        ]

    # ------------------------------------------------------------------
    # Quests
    # ------------------------------------------------------------------

    def get_quest(self, epic_slug: str, quest_slug: str) -> Optional[Quest]:
        """Get full quest details."""
        quest_dir = self.planning_dir / "epics" / epic_slug / "quests" / quest_slug
        data = self._read_json(quest_dir / "quest.json")
        if not data:
            return None

        goal_content = self._read_markdown(quest_dir / "goal.md")

        shard_map = [
            ShardSummary(
                slug=s["slug"],
                question=s["question"],
                status=s.get("status", "pending"),
                priority=s.get("priority", 1),
                depends_on=s.get("depends_on", []),
                completed_at=s.get("completed_at"),
            )
            for s in data.get("shard_map", [])
        ]

        return Quest(
            slug=data["slug"],
            name=data["name"],
            status=data.get("status", "pending"),
            goal_summary=data.get("goal_summary", ""),
            goal_content=goal_content,
            shard_map=shard_map,
            referenced_by_features=data.get("referenced_by_features", []),
            related_projects=data.get("related_projects", []),
            related_systems=data.get("related_systems", []),
            created_at=data.get("created_at"),
            updated_at=data.get("updated_at"),
        )

    def get_grail(self, epic_slug: str, quest_slug: str) -> GrailDocument:
        """Get quest grail document."""
        grail_file = (
            self.planning_dir / "epics" / epic_slug / "quests" / quest_slug / "grail.md"
        )
        content = self._read_markdown(grail_file)
        return GrailDocument(
            quest_slug=quest_slug,
            content=content,
            exists=grail_file.exists(),
        )

    def get_shard(
        self, epic_slug: str, quest_slug: str, shard_slug: str
    ) -> Optional[ShardDocument]:
        """Get individual shard document."""
        quest_dir = self.planning_dir / "epics" / epic_slug / "quests" / quest_slug
        shard_file = quest_dir / "shards" / f"{shard_slug}.md"

        quest = self.get_quest(epic_slug, quest_slug)
        if not quest:
            return None

        shard_info = next((s for s in quest.shard_map if s.slug == shard_slug), None)
        if not shard_info:
            return None

        content = self._read_markdown(shard_file)
        return ShardDocument(
            slug=shard_slug,
            question=shard_info.question,
            status=shard_info.status,
            content=content,
            exists=shard_file.exists(),
        )

    def list_shards(self, epic_slug: str, quest_slug: str) -> list[ShardDocument]:
        """List all shards for a quest with their content."""
        quest = self.get_quest(epic_slug, quest_slug)
        if not quest:
            return []
        shards = []
        for shard_info in quest.shard_map:
            shard_file = (
                self.planning_dir
                / "epics" / epic_slug / "quests" / quest_slug
                / "shards" / f"{shard_info.slug}.md"
            )
            content = self._read_markdown(shard_file)
            shards.append(ShardDocument(
                slug=shard_info.slug,
                question=shard_info.question,
                status=shard_info.status,
                content=content,
                exists=shard_file.exists(),
            ))
        return shards

    # ------------------------------------------------------------------
    # Features
    # ------------------------------------------------------------------

    def get_feature(self, epic_slug: str, feature_slug: str) -> Optional[Feature]:
        """Get full feature details."""
        feature_dir = (
            self.planning_dir / "epics" / epic_slug / "features" / feature_slug
        )
        data = self._read_json(feature_dir / "feature.json")
        if not data:
            return None

        frd_content = self._read_markdown(feature_dir / "frd.md")

        quest_refs = [
            QuestRef(
                slug=qr["slug"],
                status=qr.get("status", ""),
                provides=qr.get("provides", ""),
                grail_path=qr.get("grail_path", ""),
            )
            for qr in data.get("quest_refs", [])
        ]
        rds = [
            RDSummary(
                slug=rd["slug"],
                name=rd["name"],
                scope=rd.get("scope", ""),
                layer=rd.get("layer", ""),
                status=rd.get("status", ""),
                path=rd.get("path", ""),
            )
            for rd in data.get("rds", [])
        ]
        plans = [
            PlanSummary(
                slug=p["slug"],
                name=p["name"],
                rd_slug=p.get("rd_slug", ""),
                status=p.get("status", ""),
                path=p.get("path", ""),
                # O5: use 'requirements' (live contract field, GAP-V2); 'stories' was legacy
                requirements=p.get("requirements"),
                executed=p.get("executed", False),
            )
            for p in data.get("plans", [])
        ]

        roadmap_items, roadmap_issues = RoadmapReader(self.planning_dir.parent).items_for_feature(
            epic_slug, feature_slug, data
        )

        return Feature(
            slug=data["slug"],
            name=data["name"],
            status=data.get("status", "draft"),
            type=data.get("type"),
            size=data.get("size"),
            size_details=data.get("size_details"),
            frd_content=frd_content,
            quest_refs=quest_refs,
            related_projects=data.get("related_projects", []),
            related_systems=data.get("related_systems", []),
            related_integrations=data.get("related_integrations", []),
            rds=rds,
            plans=plans,
            created_at=data.get("created_at"),
            updated_at=data.get("updated_at"),
            executed_at=data.get("executed_at"),  # O5: surfaced from feature.json
            test_config=data.get("test_config"),
            factory_runs=data.get("factory_runs", []),
            roadmap_items=roadmap_items,
            roadmap_issues=roadmap_issues,
            backlog_items=items_of_feature(self.planning_dir.parent, epic_slug, feature_slug),
        )

    # ------------------------------------------------------------------
    # Documents (RD, Plan)
    # ------------------------------------------------------------------

    def get_rd(
        self, epic_slug: str, feature_slug: str, rd_slug: str
    ) -> DocumentContent:
        """Get RD markdown document."""
        rd_file = (
            self.planning_dir
            / "epics" / epic_slug / "features" / feature_slug
            / "rds" / f"{rd_slug}.md"
        )
        content = self._read_markdown(rd_file)
        return DocumentContent(
            path=str(rd_file.relative_to(self.planning_dir)),
            content=content,
            exists=rd_file.exists(),
        )

    def get_plan(
        self, epic_slug: str, feature_slug: str, plan_slug: str
    ) -> DocumentContent:
        """Get plan markdown document."""
        plan_file = (
            self.planning_dir
            / "epics" / epic_slug / "features" / feature_slug
            / "plans" / f"{plan_slug}.md"
        )
        content = self._read_markdown(plan_file)
        return DocumentContent(
            path=str(plan_file),
            content=content,
            exists=plan_file.exists(),
        )
