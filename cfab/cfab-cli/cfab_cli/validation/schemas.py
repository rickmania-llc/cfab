"""Pydantic models + validators enforcing the frozen schemas.md v1.6 contract.

Design notes
------------
* The data model is FROZEN — these models validate existing on-disk JSON
  without introducing schema changes.
* GAP-V1: The deployed schemas.md footer reads "v1.5" while the header says
  "1.6".  We do NOT surface this as a validation failure.
* GAP-V2: The stale ``ref/`` copy of schemas.md uses ``plans[].stories``.
  The live contract uses ``plans[].requirements``.  These models enforce
  ``requirements`` and never recognise ``stories``.
* Timestamps: strict ISO 8601 ``YYYY-MM-DDTHH:MM:SSZ``, hours 00-23 only.
  ``T24:00:00Z`` is INVALID.

Validation is run *pre-commit* (inside the transaction boundary) so a
failure leaves the store unchanged.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field, field_validator, model_validator

from .errors import ValidationError

# ---------------------------------------------------------------------------
# Timestamp validator
# ---------------------------------------------------------------------------

_TS_PATTERN = re.compile(
    r"^\d{4}-\d{2}-\d{2}T(\d{2}):\d{2}:\d{2}Z$"
)


def validate_timestamp(value: str, field_name: str = "timestamp") -> str:
    """Validate a strict ISO 8601 timestamp string.

    Rules (from schemas.md):
    - Must match YYYY-MM-DDTHH:MM:SSZ exactly.
    - Hours must be 00-23.  T24:00:00Z is INVALID.
    - Z suffix is required.

    Returns the value unchanged if valid.
    Raises ValidationError otherwise.
    """
    if not isinstance(value, str):
        raise ValidationError(
            f"{field_name}: expected a string timestamp, got {type(value).__name__}",
            details={"field": field_name, "value": value},
        )
    m = _TS_PATTERN.match(value)
    if not m:
        raise ValidationError(
            f"{field_name}: '{value}' does not match YYYY-MM-DDTHH:MM:SSZ",
            details={"field": field_name, "value": value},
        )
    hour = int(m.group(1))
    if hour > 23:
        raise ValidationError(
            f"{field_name}: hour '{hour}' is out of range (00-23). "
            f"T24:00:00Z is invalid — use T00:00:00Z on the next day.",
            details={"field": field_name, "value": value},
        )
    return value


# ---------------------------------------------------------------------------
# RD slug validator
# ---------------------------------------------------------------------------

_RD_SLUG_PATTERN = re.compile(r"^\d+-[a-z][a-z0-9-]*$")


def validate_rd_slug(slug: str) -> str:
    """Validate an RD slug against ^[0-9]+-[a-z][a-z0-9-]*$.

    Raises ValidationError if the slug is invalid.
    """
    if not _RD_SLUG_PATTERN.match(slug):
        raise ValidationError(
            f"RD slug '{slug}' does not match pattern ^[0-9]+-[a-z][a-z0-9-]*$",
            details={"slug": slug},
        )
    return slug


# ---------------------------------------------------------------------------
# Enum values
# ---------------------------------------------------------------------------

FEATURE_TYPES = frozenset({"standard", "dev_frd"})
FEATURE_STATUSES = frozenset({
    "created", "defined", "ready", "rds_complete",
    "planning", "complete", "executed", "dev_frd",
})
QUEST_STATUSES = frozenset({
    "pending", "planning", "researching", "evaluating", "synthesizing", "complete",
})
SHARD_STATUSES = frozenset({"pending", "researching", "complete"})
RD_STATUSES = frozenset({"draft", "complete"})
RD_LAYERS = frozenset({"backend", "frontend", "full-stack"})
PLAN_STATUSES = frozenset({"draft", "complete"})
EPIC_STATUSES = frozenset({"active", "archived"})


# ---------------------------------------------------------------------------
# Pydantic models (strict: only validate, never transform shape)
# ---------------------------------------------------------------------------

class _StrictBase(BaseModel):
    """Base model with strict extra-field handling."""

    model_config = {"extra": "allow"}  # tolerate extra fields (frozen schema)


class EpicSummaryModel(_StrictBase):
    """Entry in epics.json epics[] array."""

    slug: str
    name: str
    status: str
    created_at: str
    updated_at: str

    @field_validator("status")
    @classmethod
    def _status(cls, v: str) -> str:
        if v not in EPIC_STATUSES:
            raise ValueError(f"Invalid epic status '{v}'. Must be one of {sorted(EPIC_STATUSES)}")
        return v

    @field_validator("created_at", "updated_at")
    @classmethod
    def _timestamps(cls, v: str, info: Any) -> str:
        validate_timestamp(v, info.field_name)
        return v


class EpicsRegistryModel(_StrictBase):
    """Root schema for epics.json."""

    version: str
    epics: list[EpicSummaryModel] = Field(default_factory=list)


class QuestSummaryInEpicModel(_StrictBase):
    """Quests[] entry inside epic.json."""

    slug: str
    name: str
    status: str

    @field_validator("status")
    @classmethod
    def _status(cls, v: str) -> str:
        if v not in QUEST_STATUSES:
            raise ValueError(f"Invalid quest status '{v}'")
        return v


class FeatureSummaryInEpicModel(_StrictBase):
    """Features[] entry inside epic.json."""

    slug: str
    name: str
    status: str
    type: Optional[str] = "standard"

    @field_validator("status")
    @classmethod
    def _status(cls, v: str) -> str:
        if v not in FEATURE_STATUSES:
            raise ValueError(f"Invalid feature status '{v}'")
        return v

    @field_validator("type")
    @classmethod
    def _type(cls, v: Optional[str]) -> Optional[str]:
        if v is not None and v not in FEATURE_TYPES:
            raise ValueError(f"Invalid feature type '{v}'")
        return v


class EpicModel(_StrictBase):
    """Root schema for epic.json."""

    slug: str
    name: str
    status: str
    created_at: str
    updated_at: str
    quests: list[QuestSummaryInEpicModel] = Field(default_factory=list)
    features: list[FeatureSummaryInEpicModel] = Field(default_factory=list)

    @field_validator("status")
    @classmethod
    def _status(cls, v: str) -> str:
        if v not in EPIC_STATUSES:
            raise ValueError(f"Invalid epic status '{v}'")
        return v

    @field_validator("created_at", "updated_at")
    @classmethod
    def _timestamps(cls, v: str, info: Any) -> str:
        validate_timestamp(v, info.field_name)
        return v


class ShardModel(_StrictBase):
    """shard_map[] entry inside quest.json."""

    slug: str
    question: str
    status: str
    priority: Optional[int] = None
    depends_on: list[str] = Field(default_factory=list)
    completed_at: Optional[str] = None

    @field_validator("status")
    @classmethod
    def _status(cls, v: str) -> str:
        if v not in SHARD_STATUSES:
            raise ValueError(f"Invalid shard status '{v}'")
        return v

    @field_validator("completed_at")
    @classmethod
    def _completed_at(cls, v: Optional[str]) -> Optional[str]:
        if v is not None:
            validate_timestamp(v, "completed_at")
        return v


class QuestModel(_StrictBase):
    """Root schema for quest.json."""

    slug: str
    name: str
    status: str
    created_at: str
    updated_at: str
    goal_summary: str
    shard_map: list[ShardModel] = Field(default_factory=list)
    referenced_by_features: list[str] = Field(default_factory=list)
    created_by_feature: Optional[str] = None

    @field_validator("status")
    @classmethod
    def _status(cls, v: str) -> str:
        if v not in QUEST_STATUSES:
            raise ValueError(f"Invalid quest status '{v}'")
        return v

    @field_validator("created_at", "updated_at")
    @classmethod
    def _timestamps(cls, v: str, info: Any) -> str:
        validate_timestamp(v, info.field_name)
        return v


class QuestRefModel(_StrictBase):
    """quest_refs[] entry inside feature.json."""

    slug: str
    status: str
    provides: str
    grail_path: Optional[str] = None

    @field_validator("status")
    @classmethod
    def _status(cls, v: str) -> str:
        if v not in QUEST_STATUSES:
            raise ValueError(f"Invalid quest status in quest_ref '{v}'")
        return v


class RdEntryModel(_StrictBase):
    """rds[] entry inside feature.json."""

    slug: str
    name: str
    scope: str
    layer: Optional[str] = None
    status: str
    path: str
    created_at: str
    updated_at: str

    @field_validator("status")
    @classmethod
    def _status(cls, v: str) -> str:
        if v not in RD_STATUSES:
            raise ValueError(f"Invalid RD status '{v}'")
        return v

    @field_validator("layer")
    @classmethod
    def _layer(cls, v: Optional[str]) -> Optional[str]:
        if v is not None and v not in RD_LAYERS:
            raise ValueError(f"Invalid RD layer '{v}'. Must be one of {sorted(RD_LAYERS)}")
        return v

    @field_validator("created_at", "updated_at")
    @classmethod
    def _timestamps(cls, v: str, info: Any) -> str:
        validate_timestamp(v, info.field_name)
        return v


class PlanEntryModel(_StrictBase):
    """plans[] entry inside feature.json.

    Uses ``requirements`` (not ``stories`` — GAP-V2).
    """

    slug: str
    name: str
    rd_slug: str
    status: str
    path: str
    requirements: Optional[int] = None
    created_at: str
    updated_at: str

    @field_validator("status")
    @classmethod
    def _status(cls, v: str) -> str:
        if v not in PLAN_STATUSES:
            raise ValueError(f"Invalid plan status '{v}'")
        return v

    @field_validator("created_at", "updated_at")
    @classmethod
    def _timestamps(cls, v: str, info: Any) -> str:
        validate_timestamp(v, info.field_name)
        return v


class FeatureModel(_StrictBase):
    """Root schema for feature.json."""

    slug: str
    name: str
    status: str
    type: Optional[str] = "standard"
    created_at: str
    updated_at: str
    quest_refs: list[QuestRefModel] = Field(default_factory=list)
    rds: list[RdEntryModel] = Field(default_factory=list)
    plans: list[PlanEntryModel] = Field(default_factory=list)
    executed_at: Optional[str] = None

    @field_validator("status")
    @classmethod
    def _status(cls, v: str) -> str:
        if v not in FEATURE_STATUSES:
            raise ValueError(f"Invalid feature status '{v}'")
        return v

    @field_validator("type")
    @classmethod
    def _type(cls, v: Optional[str]) -> Optional[str]:
        if v is not None and v not in FEATURE_TYPES:
            raise ValueError(f"Invalid feature type '{v}'")
        return v

    @field_validator("created_at", "updated_at")
    @classmethod
    def _timestamps(cls, v: str, info: Any) -> str:
        validate_timestamp(v, info.field_name)
        return v

    @field_validator("executed_at")
    @classmethod
    def _executed_at(cls, v: Optional[str]) -> Optional[str]:
        if v is not None:
            validate_timestamp(v, "executed_at")
        return v

    @model_validator(mode="after")
    def _rd_order_unique(self) -> "FeatureModel":
        """Enforce order-uniqueness within rds[]."""
        orders = [int(rd.slug.split("-")[0]) for rd in self.rds if rd.slug]
        if len(orders) != len(set(orders)):
            raise ValueError("rds[] contains duplicate order numbers")
        return self

    @model_validator(mode="after")
    def _plan_rd_slug_fk(self) -> "FeatureModel":
        """Enforce 1-RD-1-Plan FK: each plan's rd_slug must resolve to exactly one RD."""
        rd_slugs = {rd.slug for rd in self.rds}
        seen_rd_slugs: set[str] = set()
        for plan in self.plans:
            if plan.rd_slug not in rd_slugs:
                raise ValueError(
                    f"plans[] entry '{plan.slug}' references rd_slug '{plan.rd_slug}' "
                    f"which does not exist in rds[]"
                )
            if plan.rd_slug in seen_rd_slugs:
                raise ValueError(
                    f"1-RD-1-Plan FK violation: rd_slug '{plan.rd_slug}' has more than one plan"
                )
            seen_rd_slugs.add(plan.rd_slug)
        return self


# ---------------------------------------------------------------------------
# Public validation helpers
# ---------------------------------------------------------------------------


def validate_artifact(model_class: type, data: dict[str, Any], context: str = "") -> Any:
    """Validate *data* against *model_class*, raising ``ValidationError`` on failure.

    Args:
        model_class: A Pydantic model class (e.g. ``FeatureModel``).
        data: Raw dict to validate.
        context: Optional context string for error messages.

    Returns:
        The validated model instance.

    Raises:
        ValidationError: If validation fails.
    """
    from pydantic import ValidationError as PydanticValidationError  # local import

    try:
        return model_class.model_validate(data)
    except PydanticValidationError as exc:
        messages = "; ".join(
            f"{'.'.join(str(l) for l in e['loc'])}: {e['msg']}" for e in exc.errors()
        )
        prefix = f"{context}: " if context else ""
        raise ValidationError(
            f"{prefix}Schema validation failed — {messages}",
            details={"errors": exc.errors()},
        ) from exc


def validate_rd_slug_and_path(slug: str, path: str) -> None:
    """Validate RD slug regex and path correspondence.

    The slug must match ^[0-9]+-[a-z][a-z0-9-]*$ and the path must equal
    ``rds/{slug}.md``.

    Raises:
        ValidationError: If either check fails.
    """
    validate_rd_slug(slug)
    expected_path = f"rds/{slug}.md"
    if path != expected_path:
        raise ValidationError(
            f"RD path '{path}' does not match expected 'rds/{slug}.md' for slug '{slug}'",
            details={"slug": slug, "path": path, "expected": expected_path},
        )
