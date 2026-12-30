"""delete-quest / delete-feature / delete-epic verbs (closes the G5 gap).

Deletion order is registry-first: the JSON registries (epic.json / epics.json /
back-refs) are committed atomically via the Transaction, and only then is the
entity's directory removed from disk.  A directory-removal failure after the
commit leaves an *unreferenced* orphan directory (harmless cruft, surfaced by
``validate``), never a dangling registry reference.

Referential-integrity gates:
  delete-quest    — refused while any feature still references the quest
                    (quest_refs / created_by_feature back-refs).
  delete-feature  — allowed; clears its back-refs (referenced_by_features /
                    created_by_feature) from every quest in the epic.
  delete-epic     — refused until the epic has zero quests and zero features
                    (delete those first, or archive-epic instead).

Planning documents are not search-indexed, so no journal/derive is needed.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import click

from ...config import CFAB_DIR
from ...engine import backlog as bl
from ...engine import backlog_trail
from ...engine.hooks import now_utc
from ...engine.preconditions import check_epic_exists
from ...engine.problem_filing import MAX_LOCK_RETRIES, RetryWithFreshFacts
from ...engine.transaction import LockTimeoutError, Transaction
from ...io.json_ops import read_json_optional
from ...validation.errors import PreconditionError
from ... import envelope as env
from ... import error_mapping
from ..session_guard import refuse_reading_session
from .roadmap import roadmap_slugs, unlink_feature


def _rmtree_or_io_error(verb: str, path: Path) -> None:
    """Remove *path* recursively; surface failures as IO_ERROR.

    The registries were already committed, so a failure here leaves only an
    unreferenced directory on disk — the message says so explicitly.
    """
    try:
        if path.exists():
            shutil.rmtree(path)
    except OSError as exc:
        env.error(
            verb,
            env.EC_IO,
            f"{verb}: registries were updated but the directory could not be removed: {exc}",
            details={"path": str(path)},
            exit_code=env.EXIT_IO,
        )


# ---------------------------------------------------------------------------
# delete-quest
# ---------------------------------------------------------------------------


@click.command("delete-quest")
@click.argument("epic_slug")
@click.argument("quest_slug")
@click.pass_context
def delete_quest(ctx: click.Context, epic_slug: str, quest_slug: str) -> None:
    """Delete a quest (quest.json, goal.md, shards/, grail.md) from an epic.

    Refused while any feature references the quest — delete or refine those
    features first so no quest_ref dangles.

    CASCADE:
      EDIT epic.json quests[] (remove entry) -> EDIT epics.json -> RM quest dir.
    """
    cfab_dir: Path = ctx.obj.get("cfab_dir", CFAB_DIR)
    planning_dir = cfab_dir / "planning"
    epic_dir = planning_dir / "epics" / epic_slug
    epic_file = epic_dir / "epic.json"
    epics_file = planning_dir / "epics.json"
    quest_dir = epic_dir / "quests" / quest_slug
    quest_file = quest_dir / "quest.json"

    try:
        epic_data = check_epic_exists(epic_dir, epic_slug, "delete-quest")

        quest_data = read_json_optional(quest_file)
        in_registry = any(
            q.get("slug") == quest_slug for q in epic_data.get("quests", [])
        )
        if quest_data is None and not in_registry:
            available = [q.get("slug") for q in epic_data.get("quests", [])]
            raise PreconditionError(
                f"delete-quest: quest '{quest_slug}' not found in epic '{epic_slug}'",
                details={"quest": quest_slug, "available_quests": available},
            )

        referencing = (quest_data or {}).get("referenced_by_features", [])
        if referencing:
            raise PreconditionError(
                f"delete-quest: quest '{quest_slug}' is referenced by feature(s) "
                f"{referencing} — delete those features first (or leave the quest in place)",
                details={"referenced_by_features": referencing},
            )

        now = now_utc()
        epic_data["quests"] = [
            q for q in epic_data.get("quests", []) if q.get("slug") != quest_slug
        ]
        epic_data["updated_at"] = now

        registry = read_json_optional(epics_file) or {"version": "1.0", "epics": []}
        for entry in registry.get("epics", []):
            if entry.get("slug") == epic_slug:
                entry["updated_at"] = now
                break

        with Transaction(cfab_dir, lock_files=[epic_file]) as txn:
            txn.write_json(epic_file, epic_data)
            txn.write_json(epics_file, registry)

        _rmtree_or_io_error("delete-quest", quest_dir)

    except (PreconditionError,) as exc:
        env.error("delete-quest", exc.code, exc.message, exc.details, exit_code=env.EXIT_VALIDATION)
    except Exception as exc:
        env.error("delete-quest", env.EC_IO, str(exc), exit_code=env.EXIT_IO)

    env.success(
        "delete-quest",
        statuses={quest_slug: "deleted"},
        files_touched=[str(quest_dir), str(epic_file), str(epics_file)],
    )


# ---------------------------------------------------------------------------
# delete-feature
# ---------------------------------------------------------------------------


@click.command("delete-feature")
@click.argument("epic_slug")
@click.argument("feature_slug")
@click.pass_context
def delete_feature(ctx: click.Context, epic_slug: str, feature_slug: str) -> None:
    """Delete a feature (feature.json, frd.md, description.md, rds/, plans/).

    Quests the feature created or referenced are kept (research stays valuable);
    their back-refs (referenced_by_features / created_by_feature) are cleared.

    CASCADE:
      [×quest] EDIT quest.json back-refs
      -> [×backlog item planned for it] back to open
      -> EDIT epic.json features[] (remove entry) -> EDIT epics.json
      -> RM feature dir.
    """
    cfab_dir: Path = ctx.obj.get("cfab_dir", CFAB_DIR)
    refuse_reading_session("delete-feature", cfab_dir)
    planning_dir = cfab_dir / "planning"
    epic_dir = planning_dir / "epics" / epic_slug
    epic_file = epic_dir / "epic.json"
    epics_file = planning_dir / "epics.json"
    feature_dir = epic_dir / "features" / feature_slug
    feature_file = feature_dir / "feature.json"

    try:
        epic_data = check_epic_exists(epic_dir, epic_slug, "delete-feature")

        feature_data = read_json_optional(feature_file)
        in_registry = any(
            f.get("slug") == feature_slug for f in epic_data.get("features", [])
        )
        if feature_data is None and not in_registry:
            available = [f.get("slug") for f in epic_data.get("features", [])]
            raise PreconditionError(
                f"delete-feature: feature '{feature_slug}' not found in epic '{epic_slug}'",
                details={"feature": feature_slug, "available_features": available},
            )

        now = now_utc()
        touched: list[str] = []

        # Clear back-refs on every quest in the epic that references this feature.
        quest_updates: list[tuple[Path, dict]] = []
        quests_root = epic_dir / "quests"
        if quests_root.is_dir():
            for quest_json in sorted(quests_root.glob("*/quest.json")):
                q_data = read_json_optional(quest_json)
                if not q_data:
                    continue
                changed = False
                refs = q_data.get("referenced_by_features", [])
                if feature_slug in refs:
                    q_data["referenced_by_features"] = [r for r in refs if r != feature_slug]
                    changed = True
                if q_data.get("created_by_feature") == feature_slug:
                    q_data["created_by_feature"] = None
                    changed = True
                if changed:
                    q_data["updated_at"] = now
                    quest_updates.append((quest_json, q_data))
                    touched.append(str(quest_json))

        epic_data["features"] = [
            f for f in epic_data.get("features", []) if f.get("slug") != feature_slug
        ]
        epic_data["updated_at"] = now

        registry = read_json_optional(epics_file) or {"version": "1.0", "epics": []}
        for entry in registry.get("epics", []):
            if entry.get("slug") == epic_slug:
                entry["updated_at"] = now
                break

        touched.extend([str(feature_dir), str(epic_file), str(epics_file)])

        note = f"Its feature {(feature_data or {}).get('name') or feature_slug} was deleted"
        for attempt in range(MAX_LOCK_RETRIES + 1):
            concerned, backlogs_skipped = backlog_trail.backlogs_planned_for(cfab_dir, epic_slug, feature_slug)
            locks = [bl.backlog_meta_path(cfab_dir, pid) for pid in concerned]
            reopened_items: list[str] = []
            backlog_files: list[str] = []
            try:
                with Transaction(cfab_dir, lock_files=[epic_file, *locks]) as txn:
                    # An item planned between the scan and the locks would otherwise keep a plan without a feature.
                    now_concerned, _ = backlog_trail.backlogs_planned_for(cfab_dir, epic_slug, feature_slug)
                    if attempt < MAX_LOCK_RETRIES and not set(now_concerned) <= set(concerned):
                        raise RetryWithFreshFacts(feature_slug)
                    for project_id in concerned:
                        names, files = bl.put_back_items_of_feature(
                            txn, cfab_dir, project_id, epic_slug, feature_slug, note=note, by="delete-feature", now=now
                        )
                        reopened_items.extend(names)
                        backlog_files.extend(files)
                    staged, unlinked_items, roadmaps_skipped = unlink_feature(txn, epic_dir, feature_slug, now)
                    for quest_json, q_data in quest_updates:
                        txn.write_json(quest_json, q_data)
                    txn.write_json(epic_file, epic_data)
                    txn.write_json(epics_file, registry)
                break
            except RetryWithFreshFacts:
                continue
            except LockTimeoutError as exc:
                if concerned:
                    error_mapping.emit_mapped_error("delete-feature", exc)
                raise
        touched.extend(str(path) for path in staged)
        touched.extend(backlog_files)

        _rmtree_or_io_error("delete-feature", feature_dir)

    except (PreconditionError,) as exc:
        env.error("delete-feature", exc.code, exc.message, exc.details, exit_code=env.EXIT_VALIDATION)
    except Exception as exc:
        env.error("delete-feature", env.EC_IO, str(exc), exit_code=env.EXIT_IO)

    env.success(
        "delete-feature",
        statuses={feature_slug: "deleted"},
        files_touched=touched,
        extra={
            "extra": {
                "unlinked_items": unlinked_items,
                "roadmaps_skipped": roadmaps_skipped,
                "reopened_items": reopened_items,
                "backlogs_skipped": backlogs_skipped,
            }
        },
    )


# ---------------------------------------------------------------------------
# delete-epic
# ---------------------------------------------------------------------------


@click.command("delete-epic")
@click.argument("slug")
@click.pass_context
def delete_epic(ctx: click.Context, slug: str) -> None:
    """Delete an EMPTY epic (no quests, no features) and its registry entry.

    Refused while the epic still holds quests or features — delete those first
    with delete-quest / delete-feature, or use archive-epic to retire the epic
    without destroying it.

    CASCADE:
      EDIT epics.json (remove entry) -> RM epic dir.
    """
    cfab_dir: Path = ctx.obj.get("cfab_dir", CFAB_DIR)
    planning_dir = cfab_dir / "planning"
    epics_file = planning_dir / "epics.json"
    epic_dir = planning_dir / "epics" / slug
    epic_file = epic_dir / "epic.json"

    try:
        epic_data = read_json_optional(epic_file)
        registry = read_json_optional(epics_file) or {"version": "1.0", "epics": []}
        in_registry = any(e.get("slug") == slug for e in registry.get("epics", []))
        if epic_data is None and not in_registry:
            available = [e.get("slug") for e in registry.get("epics", [])]
            raise PreconditionError(
                f"delete-epic: epic '{slug}' not found",
                details={"slug": slug, "available_epics": available},
            )

        quests = (epic_data or {}).get("quests", [])
        features = (epic_data or {}).get("features", [])
        if quests or features:
            raise PreconditionError(
                f"delete-epic: epic '{slug}' is not empty ({len(quests)} quest(s), "
                f"{len(features)} feature(s)) — delete them first with delete-quest/"
                "delete-feature, or use archive-epic to retire the epic instead",
                details={
                    "quests": [q.get("slug") for q in quests],
                    "features": [f.get("slug") for f in features],
                },
            )

        registry["epics"] = [
            e for e in registry.get("epics", []) if e.get("slug") != slug
        ]

        with Transaction(cfab_dir, lock_files=[epic_file]) as txn:
            roadmaps_removed = roadmap_slugs(epic_dir)
            txn.write_json(epics_file, registry)

        _rmtree_or_io_error("delete-epic", epic_dir)

    except (PreconditionError,) as exc:
        env.error("delete-epic", exc.code, exc.message, exc.details, exit_code=env.EXIT_VALIDATION)
    except Exception as exc:
        env.error("delete-epic", env.EC_IO, str(exc), exit_code=env.EXIT_IO)

    env.success(
        "delete-epic",
        statuses={slug: "deleted"},
        files_touched=[str(epic_dir), str(epics_file)],
        extra={"extra": {"roadmaps_removed": roadmaps_removed}},
    )
