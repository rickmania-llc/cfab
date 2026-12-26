"""Status-machine definitions for the consistency engine (R4a).

Encodes:
- Quest status machine with valid transitions and shard-auto-advance (D8).
- Feature status machine with valid forward transitions and the two
  auto-computed transitions (``ready`` when all quest_refs complete;
  ``complete`` when all RDs have plans).
- ``created`` feature status is documented-but-dead (D1): ``create-feature``
  writes ``defined`` directly; this machine never emits ``created``.
"""

from __future__ import annotations

from typing import Any

from ..validation.errors import PreconditionError


# ---------------------------------------------------------------------------
# Quest status machine
# ---------------------------------------------------------------------------

QUEST_STATUS_ORDER = {
    "pending": 0,
    "planning": 1,
    "researching": 2,
    "evaluating": 3,
    "synthesizing": 4,
    "complete": 5,
}

QUEST_VALID_TRANSITIONS: dict[str, frozenset[str]] = {
    "pending": frozenset({"planning", "researching"}),
    "planning": frozenset({"researching"}),
    "researching": frozenset({"evaluating"}),
    "evaluating": frozenset({"synthesizing", "complete"}),
    "synthesizing": frozenset({"complete"}),
    "complete": frozenset(),
}


def advance_quest_status(current: str, target: str) -> str:
    """Validate and return the target quest status.

    Raises:
        PreconditionError: If the transition is invalid.
    """
    valid = QUEST_VALID_TRANSITIONS.get(current, frozenset())
    if target not in valid:
        raise PreconditionError(
            f"Invalid quest status transition: '{current}' → '{target}'. "
            f"Valid from '{current}': {sorted(valid) or 'none'}",
            details={"current": current, "target": target},
        )
    return target


def auto_advance_quest_from_shards(
    shard_map: list[dict[str, Any]],
    current_quest_status: str,
) -> str:
    """Compute the auto-advanced quest status based on shard completion (D8).

    Rules:
    - ``pending`` → ``researching`` when the first shard is completed.
    - ``researching`` → ``evaluating`` when ALL shards are completed.

    Returns the new status (may be unchanged).
    """
    if not shard_map:
        return current_quest_status

    completed = [s for s in shard_map if s.get("status") == "complete"]
    all_complete = len(completed) == len(shard_map)
    any_complete = len(completed) > 0

    new_status = current_quest_status

    if any_complete and QUEST_STATUS_ORDER.get(current_quest_status, 0) < QUEST_STATUS_ORDER["researching"]:
        new_status = "researching"

    if all_complete and QUEST_STATUS_ORDER.get(new_status, 0) < QUEST_STATUS_ORDER["evaluating"]:
        new_status = "evaluating"

    return new_status


# ---------------------------------------------------------------------------
# Feature status machine
# ---------------------------------------------------------------------------

FEATURE_STATUS_ORDER = {
    "created": 0,   # documented-but-dead (D1): never emitted
    "defined": 1,
    "ready": 2,
    "rds_complete": 3,
    "planning": 4,
    "complete": 5,
    "executed": 6,
    "dev_frd": -1,  # the pipeline never moves it; only mark-executed does
}

FEATURE_VALID_TRANSITIONS: dict[str, frozenset[str]] = {
    "created": frozenset({"defined"}),
    "defined": frozenset({"ready"}),
    "ready": frozenset({"rds_complete"}),
    "rds_complete": frozenset({"planning", "complete"}),
    "planning": frozenset({"complete"}),
    "complete": frozenset({"executed"}),
    "executed": frozenset(),
    "dev_frd": frozenset({"executed"}),  # only mark-executed makes this move
}


def advance_feature_status(current: str, target: str) -> str:
    """Validate and return the target feature status.

    Raises:
        PreconditionError: If the transition is invalid.
    """
    valid = FEATURE_VALID_TRANSITIONS.get(current, frozenset())
    if target not in valid:
        raise PreconditionError(
            f"Invalid feature status transition: '{current}' → '{target}'. "
            f"Valid from '{current}': {sorted(valid) or 'none'}",
            details={"current": current, "target": target},
        )
    return target


def compute_feature_auto_status(feature_data: dict[str, Any]) -> str:
    """Compute the feature's auto-promoted status based on quest_refs and plans.

    Auto-computed transitions (R4a):
    - → ``ready`` when all ``quest_refs`` have status ``complete``.
    - → ``complete`` when all ``rds`` have a corresponding plan.

    Only promotes; never demotes.
    """
    current = feature_data.get("status", "defined")

    if current in ("executed", "dev_frd"):
        return current

    quest_refs = feature_data.get("quest_refs", [])
    rds = feature_data.get("rds", [])
    plans = feature_data.get("plans", [])

    current_order = FEATURE_STATUS_ORDER.get(current, 0)

    # Auto-promote to ready when all quest_refs complete
    if quest_refs and all(r.get("status") == "complete" for r in quest_refs):
        if current_order < FEATURE_STATUS_ORDER["ready"]:
            current = "ready"
            current_order = FEATURE_STATUS_ORDER["ready"]
    elif not quest_refs and current == "defined":
        # A standard feature with zero quest_refs has no research to wait
        # for — vacuously ready (create-rd gates on 'ready', and nothing
        # else would ever promote it). Dev FRDs never reach this branch:
        # they carry status 'dev_frd' and return early above.
        current = "ready"
        current_order = FEATURE_STATUS_ORDER["ready"]

    # Auto-promote to complete when all RDs have plans
    if rds and plans:
        rd_slugs_with_plans = {p.get("rd_slug") for p in plans}
        rd_slugs = {rd.get("slug") for rd in rds}
        if rd_slugs and rd_slugs == rd_slugs_with_plans:
            if current_order < FEATURE_STATUS_ORDER["complete"]:
                current = "complete"

    return current
