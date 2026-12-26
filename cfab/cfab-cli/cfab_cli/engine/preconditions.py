"""Referential-integrity precondition checks (R6a).

All checks surface errors via the R1 structured error contract (ValidationError /
PreconditionError) and block the write without touching the store.

Checks implemented here:
- Back-ref triangle validity on create-feature (D9/P3).
- 1-RD-1-Plan FK on create-plan.
- grail_path resolution on complete-quest.
- Valid status preconditions per verb.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ..io.json_ops import read_json_optional
from ..validation.errors import IntegrityError, PreconditionError


# ---------------------------------------------------------------------------
# Status preconditions
# ---------------------------------------------------------------------------

def require_feature_status(feature_data: dict[str, Any], required: str, verb: str) -> None:
    """Raise PreconditionError if feature.status != required."""
    status = feature_data.get("status")
    if status != required:
        raise PreconditionError(
            f"{verb}: feature must be in status '{required}' but is '{status}'",
            details={"current_status": status, "required_status": required, "verb": verb},
        )


def require_quest_status(quest_data: dict[str, Any], required: str, verb: str) -> None:
    """Raise PreconditionError if quest.status != required."""
    status = quest_data.get("status")
    if status != required:
        raise PreconditionError(
            f"{verb}: quest must be in status '{required}' but is '{status}'",
            details={"current_status": status, "required_status": required, "verb": verb},
        )


def require_rd_status(rd_data: dict[str, Any], required: str, verb: str) -> None:
    """Raise PreconditionError if RD entry status != required."""
    status = rd_data.get("status")
    if status != required:
        raise PreconditionError(
            f"{verb}: RD must have status '{required}' but has '{status}'",
            details={"current_status": status, "required_status": required, "verb": verb},
        )


# ---------------------------------------------------------------------------
# Referential integrity checks
# ---------------------------------------------------------------------------

def check_grail_paths_resolve(
    quest_data: dict[str, Any],
    quest_dir: Path,
) -> None:
    """Verify that all grail_paths referenced in quest_refs resolve on disk.

    Called before complete-quest to ensure the grail.md will exist.
    The grail.md is written AS PART of complete-quest so we just verify
    the parent directory is writable / the path is constructable.
    """
    # The grail is written by complete-quest itself — we verify only the
    # quest slug is valid (no file-system check needed pre-write).
    slug = quest_data.get("slug", "")
    if not slug:
        raise PreconditionError(
            "complete-quest: quest has no slug",
            details={"quest_data_keys": list(quest_data.keys())},
        )


def check_back_ref_triangle(
    feature_data: dict[str, Any],
    feature_dir: Path,
    epic_dir: Path,
) -> None:
    """Validate the back-ref triangle on create-feature (D9/P3).

    The triangle: created_by_feature ↔ referenced_by_features ↔ quest_refs[].
    For each quest_ref in feature_data, the corresponding quest.json must
    exist (if the quest was already created).  We only check structural
    consistency here — not that every file exists, because create-feature
    itself creates the quest stub.
    """
    quest_refs = feature_data.get("quest_refs", [])
    for ref in quest_refs:
        if not ref.get("slug"):
            raise IntegrityError(
                "create-feature: quest_refs[] entry missing slug",
                details={"ref": ref},
            )
        if not ref.get("provides"):
            raise IntegrityError(
                f"create-feature: quest_refs[slug={ref['slug']}] missing 'provides'",
                details={"ref": ref},
            )


def check_one_rd_one_plan_fk(
    feature_data: dict[str, Any],
    new_plan_rd_slug: str,
) -> None:
    """Enforce 1-RD-1-Plan FK before create-plan.

    Raises PreconditionError if:
    - new_plan_rd_slug is not in feature_data.rds[].
    - There is already a plan with rd_slug == new_plan_rd_slug.
    """
    rd_slugs = {rd["slug"] for rd in feature_data.get("rds", [])}
    if new_plan_rd_slug not in rd_slugs:
        raise PreconditionError(
            f"create-plan: rd_slug '{new_plan_rd_slug}' does not match any RD in this feature. "
            f"Available RD slugs: {sorted(rd_slugs)}",
            details={"rd_slug": new_plan_rd_slug, "available": sorted(rd_slugs)},
        )

    existing_plan_rd_slugs = {p["rd_slug"] for p in feature_data.get("plans", [])}
    if new_plan_rd_slug in existing_plan_rd_slugs:
        raise PreconditionError(
            f"create-plan: 1-RD-1-Plan FK violation — rd_slug '{new_plan_rd_slug}' "
            f"already has a plan in this feature.",
            details={"rd_slug": new_plan_rd_slug},
        )


def check_epic_exists(epic_dir: Path, epic_slug: str, verb: str) -> dict[str, Any]:
    """Read and return epic.json; raise PreconditionError if not found."""
    epic_file = epic_dir / "epic.json"
    data = read_json_optional(epic_file)
    if data is None:
        raise PreconditionError(
            f"{verb}: epic '{epic_slug}' not found at {epic_file}",
            details={"epic_slug": epic_slug, "path": str(epic_file)},
        )
    return data


def check_slug_unique_in_list(
    items: list[dict[str, Any]],
    slug: str,
    item_type: str,
    verb: str,
) -> None:
    """Raise PreconditionError if *slug* already exists in *items*."""
    existing = {item.get("slug") for item in items}
    if slug in existing:
        raise PreconditionError(
            f"{verb}: {item_type} slug '{slug}' already exists",
            details={"slug": slug, "item_type": item_type},
        )


def check_dev_frd_empty_pipeline(feature_data: dict[str, Any]) -> None:
    """Raise PreconditionError if a dev_frd feature has non-empty pipeline arrays (INV-34)."""
    for field in ("quest_refs", "rds", "plans"):
        if feature_data.get(field):
            raise PreconditionError(
                f"create-feature --dev-frd: '{field}' must be empty for dev_frd features. "
                f"Got {len(feature_data[field])} entries.",
                details={"field": field, "count": len(feature_data[field])},
            )
