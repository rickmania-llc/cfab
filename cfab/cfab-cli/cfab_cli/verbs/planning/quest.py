"""create-quest / refine-quest verbs (R5, §5.1)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import click

from ...config import CFAB_DIR
from ...engine.hooks import now_utc
from ...engine.preconditions import check_epic_exists, check_slug_unique_in_list
from ...engine.state_machines import auto_advance_quest_from_shards
from ...engine.transaction import Transaction
from ...io.json_ops import read_json_optional
from ...validation.errors import PreconditionError
from ... import envelope as env
from ... import error_mapping


@click.command("create-quest")
@click.argument("epic_slug")
@click.argument("quest_slug")
@click.argument("name")
@click.argument("goal_summary")
@click.option("--shards", "shards_json", default="[]", help="JSON array of shard dicts")
@click.option("--created-by-feature", default=None, help="Feature slug that created this quest")
@click.option(
    "--description",
    "description",
    default="",
    help="Extended goal description appended to goal.md (G4).",
)
@click.option(
    "--related-projects",
    "related_projects_csv",
    default="",
    help="Comma-separated project IDs this quest is about (G3).",
)
@click.option(
    "--related-systems",
    "related_systems_csv",
    default="",
    help="Comma-separated system slugs this quest is about (G3).",
)
@click.pass_context
def create_quest(
    ctx: click.Context,
    epic_slug: str,
    quest_slug: str,
    name: str,
    goal_summary: str,
    shards_json: str,
    created_by_feature: str | None,
    description: str,
    related_projects_csv: str,
    related_systems_csv: str,
) -> None:
    """Create a new quest within an epic.

    CASCADE:
      WRITE quest.json (pending, shard_map)
      -> WRITE goal.md [+P4]
      -> EDIT epic.json quests[] append
      -> [hook updated_at + epics.json sync]
    Pass --description for extended prose written into goal.md (G4), and
    --related-projects/--related-systems to record project/system linkage (G3).
    """
    cfab_dir: Path = ctx.obj.get("cfab_dir", CFAB_DIR)
    planning_dir = cfab_dir / "planning"
    epic_dir = planning_dir / "epics" / epic_slug
    epic_file = epic_dir / "epic.json"
    quest_dir = epic_dir / "quests" / quest_slug
    quest_file = quest_dir / "quest.json"
    goal_file = quest_dir / "goal.md"

    try:
        # Preconditions
        epic_data = check_epic_exists(epic_dir, epic_slug, "create-quest")
        check_slug_unique_in_list(epic_data.get("quests", []), quest_slug, "quest", "create-quest")

        # Parse shards
        try:
            shard_map = json.loads(shards_json)
        except json.JSONDecodeError as exc:
            raise PreconditionError(
                f"create-quest: invalid shards JSON: {exc}",
                details={"shards_json": shards_json},
            )

        if created_by_feature:
            # Verify feature exists
            feature_file = epic_dir / "features" / created_by_feature / "feature.json"
            if not feature_file.exists():
                raise PreconditionError(
                    f"create-quest: created_by_feature '{created_by_feature}' not found",
                    details={"feature": created_by_feature},
                )

        now = now_utc()
        # G3: record project/system linkage from comma-separated options.
        related_projects = [p.strip() for p in related_projects_csv.split(",") if p.strip()]
        related_systems = [s.strip() for s in related_systems_csv.split(",") if s.strip()]
        quest_data: dict = {
            "slug": quest_slug,
            "name": name,
            "status": "pending",
            "created_at": now,
            "updated_at": now,
            "goal_summary": goal_summary,
            "shard_map": shard_map,
            "referenced_by_features": [],
            "created_by_feature": created_by_feature,
            "related_projects": related_projects,
            "related_systems": related_systems,
        }

        # G4: optionally append extended description prose to goal.md
        goal_content = (
            f"# {name}\n\n{goal_summary}\n\n{description}\n"
            if description
            else f"# {name}\n\n{goal_summary}\n"
        )

        # Update epic.json
        quest_entry: dict = {"slug": quest_slug, "name": name, "status": "pending"}
        if created_by_feature:
            quest_entry["created_by_feature"] = created_by_feature
        epic_data.setdefault("quests", []).append(quest_entry)
        epic_data["updated_at"] = now

        # epics.json hook
        epics_file = planning_dir / "epics.json"
        registry = read_json_optional(epics_file) or {"version": "1.0", "epics": []}
        for entry in registry.get("epics", []):
            if entry.get("slug") == epic_slug:
                entry["updated_at"] = now
                break

        with Transaction(cfab_dir, lock_files=[epic_file]) as txn:
            txn.write_json(quest_file, quest_data)
            txn.write_markdown(goal_file, goal_content)
            txn.write_json(epic_file, epic_data)
            txn.write_json(epics_file, registry)

    except (PreconditionError,) as exc:
        env.error("create-quest", exc.code, exc.message, exc.details, exit_code=env.EXIT_VALIDATION)
    except Exception as exc:
        env.error("create-quest", env.EC_IO, str(exc), exit_code=env.EXIT_IO)

    env.success(
        "create-quest",
        statuses={quest_slug: "pending"},
        files_touched=[str(quest_file), str(goal_file), str(epic_file)],
    )


# ---------------------------------------------------------------------------
# refine-quest — post-creation quest revision
# ---------------------------------------------------------------------------


@click.command("refine-quest")
@click.argument("epic_slug")
@click.argument("quest_slug")
@click.option("--name", "new_name", default=None, help="New quest display name (syncs epic.json quests[]).")
@click.option("--goal-summary", "goal_summary", default=None, help="New one-line goal_summary for quest.json.")
@click.option(
    "--body-file",
    "body_file",
    default=None,
    help="Path to a full goal.md replacement, or '-' for stdin.",
)
@click.option("--related-projects", "related_projects_csv", default=None,
              help="Comma-separated project IDs (replaces the list; '' clears it).")
@click.option("--related-systems", "related_systems_csv", default=None,
              help="Comma-separated system slugs (replaces the list; '' clears it).")
@click.option(
    "--add-shards",
    "add_shards_json",
    default=None,
    help='JSON array of shard dicts to append, e.g. \'[{"slug":"s3","question":"..."}]\'. New shards start pending.',
)
@click.option(
    "--remove-shards",
    "remove_shards_csv",
    default=None,
    help="Comma-separated shard slugs to remove from the shard_map (their .md files are deleted).",
)
@click.pass_context
def refine_quest(
    ctx: click.Context,
    epic_slug: str,
    quest_slug: str,
    new_name: str | None,
    goal_summary: str | None,
    body_file: str | None,
    related_projects_csv: str | None,
    related_systems_csv: str | None,
    add_shards_json: str | None,
    remove_shards_csv: str | None,
) -> None:
    """Refine an existing quest's goal, metadata, or shard_map.

    Updates only what you pass: name (synced into epic.json quests[]),
    goal_summary, goal.md content (--body-file), related_* linkage, and
    shard_map additions/removals.  Shard_map edits are blocked once the quest
    is complete (the grail is already synthesized — use refine-grail instead).
    Status is never demoted; adding shards to an evaluating quest keeps its
    status until complete-shard re-runs the auto-advance.
    """
    cfab_dir: Path = ctx.obj.get("cfab_dir", CFAB_DIR)
    planning_dir = cfab_dir / "planning"
    epic_dir = planning_dir / "epics" / epic_slug
    epic_file = epic_dir / "epic.json"
    epics_file = planning_dir / "epics.json"
    quest_dir = epic_dir / "quests" / quest_slug
    quest_file = quest_dir / "quest.json"
    goal_file = quest_dir / "goal.md"

    removed_shard_files: list[Path] = []

    try:
        provided = [
            v for v in (
                new_name, goal_summary, body_file,
                related_projects_csv, related_systems_csv,
                add_shards_json, remove_shards_csv,
            )
            if v is not None
        ]
        if not provided:
            raise PreconditionError(
                "refine-quest: nothing to refine — pass at least one of --name, "
                "--goal-summary, --body-file, --related-*, --add-shards, or --remove-shards",
                details={"quest": quest_slug},
                code="VALIDATION_ERROR",
            )

        goal_content: str | None = None
        if body_file is not None:
            if body_file == "-":
                goal_content = sys.stdin.read()
            else:
                bp = Path(body_file)
                if not bp.exists():
                    raise PreconditionError(
                        f"refine-quest: body-file not found: {body_file}",
                        details={"body_file": body_file},
                    )
                goal_content = bp.read_text(encoding="utf-8")

        check_epic_exists(epic_dir, epic_slug, "refine-quest")
        quest_data = read_json_optional(quest_file)
        if quest_data is None:
            raise PreconditionError(
                f"refine-quest: quest '{quest_slug}' not found in epic '{epic_slug}'",
                details={"quest": quest_slug, "epic": epic_slug},
            )

        # Shard_map edits are frozen once the grail exists (G6/G7 guard).
        if (add_shards_json is not None or remove_shards_csv is not None) and (
            quest_data.get("status") == "complete"
        ):
            raise PreconditionError(
                "refine-quest: quest is complete — its grail is already synthesized, so the "
                "shard_map is frozen (editing shards now would desync the grail). "
                "Use refine-grail to revise the synthesis instead.",
                details={"quest": quest_slug, "status": "complete"},
            )

        now = now_utc()
        shard_map: list[dict] = quest_data.get("shard_map", [])

        if remove_shards_csv is not None:
            to_remove = [s.strip() for s in remove_shards_csv.split(",") if s.strip()]
            existing_slugs = {s.get("slug") for s in shard_map}
            missing = [s for s in to_remove if s not in existing_slugs]
            if missing:
                raise PreconditionError(
                    f"refine-quest: shard(s) not found in shard_map: {missing}",
                    details={"missing": missing, "available": sorted(existing_slugs)},
                )
            shard_map = [s for s in shard_map if s.get("slug") not in to_remove]
            removed_shard_files = [
                quest_dir / "shards" / f"{slug}.md" for slug in to_remove
            ]

        if add_shards_json is not None:
            try:
                new_shards = json.loads(add_shards_json)
            except json.JSONDecodeError as exc:
                raise PreconditionError(
                    f"refine-quest: invalid --add-shards JSON: {exc}",
                    details={"add_shards": add_shards_json},
                    code="VALIDATION_ERROR",
                )
            if not isinstance(new_shards, list):
                raise PreconditionError(
                    "refine-quest: --add-shards must be a JSON array of shard dicts",
                    details={"add_shards": add_shards_json},
                    code="VALIDATION_ERROR",
                )
            existing_slugs = {s.get("slug") for s in shard_map}
            for shard in new_shards:
                if not isinstance(shard, dict) or not shard.get("slug") or not shard.get("question"):
                    raise PreconditionError(
                        "refine-quest: each added shard needs at least 'slug' and 'question'",
                        details={"shard": shard},
                        code="VALIDATION_ERROR",
                    )
                if shard["slug"] in existing_slugs:
                    raise PreconditionError(
                        f"refine-quest: shard slug '{shard['slug']}' already exists in shard_map",
                        details={"slug": shard["slug"]},
                    )
                existing_slugs.add(shard["slug"])
                shard_map.append({
                    "slug": shard["slug"],
                    "question": shard["question"],
                    "status": "pending",
                    "priority": shard.get("priority", 1),
                    "depends_on": shard.get("depends_on", []),
                })

        quest_data["shard_map"] = shard_map

        if new_name is not None:
            quest_data["name"] = new_name
        if goal_summary is not None:
            quest_data["goal_summary"] = goal_summary
        if related_projects_csv is not None:
            quest_data["related_projects"] = [p.strip() for p in related_projects_csv.split(",") if p.strip()]
        if related_systems_csv is not None:
            quest_data["related_systems"] = [s.strip() for s in related_systems_csv.split(",") if s.strip()]

        # Promote-only auto-advance after shard_map edits (never demotes).
        old_status = quest_data.get("status", "pending")
        new_status = old_status
        if add_shards_json is not None or remove_shards_csv is not None:
            new_status = auto_advance_quest_from_shards(shard_map, old_status)
            quest_data["status"] = new_status
        quest_data["updated_at"] = now

        touched = [str(quest_file)]
        if goal_content is not None:
            touched.append(str(goal_file))

        # Sync the denormalized epic.json quests[] entry when name/status changed.
        epic_data = None
        registry = None
        if new_name is not None or new_status != old_status:
            epic_data = read_json_optional(epic_file) or {}
            for q in epic_data.get("quests", []):
                if q.get("slug") == quest_slug:
                    if new_name is not None:
                        q["name"] = new_name
                    q["status"] = new_status
                    break
            epic_data["updated_at"] = now
            registry = read_json_optional(epics_file) or {"version": "1.0", "epics": []}
            for entry in registry.get("epics", []):
                if entry.get("slug") == epic_slug:
                    entry["updated_at"] = now
                    break
            touched.extend([str(epic_file), str(epics_file)])

        lock_files = [epic_file] if epic_data is not None else []
        with Transaction(cfab_dir, lock_files=lock_files) as txn:
            txn.write_json(quest_file, quest_data)
            if goal_content is not None:
                txn.write_markdown(goal_file, goal_content)
            if epic_data is not None:
                txn.write_json(epic_file, epic_data)
                txn.write_json(epics_file, registry)

        # Removed shards' .md files go after the commit (best-effort; planning
        # docs are not search-indexed).
        for shard_file in removed_shard_files:
            shard_file.unlink(missing_ok=True)

    except (PreconditionError,) as exc:
        env.error("refine-quest", exc.code, exc.message, exc.details, exit_code=env.EXIT_VALIDATION)
    except Exception as exc:
        env.error("refine-quest", env.EC_IO, str(exc), exit_code=env.EXIT_IO)

    env.success(
        "refine-quest",
        statuses={quest_slug: quest_data.get("status", "pending")},
        files_touched=touched,
    )


# ---------------------------------------------------------------------------
# archive-quest / unarchive-quest (R4 — archive matrix)
# ---------------------------------------------------------------------------


@click.command("archive-quest")
@click.argument("epic_slug")
@click.argument("quest_slug")
@click.pass_context
def archive_quest(ctx: click.Context, epic_slug: str, quest_slug: str) -> None:
    """Archive a quest, cascading into epic.json quests[] (R4).

    CASCADE:
      EDIT quest.json status=archived -> EDIT epic.json quests[] entry
      (identical updated_at — mirrors archive_epic's cascade shape).

    Archiving an already-archived quest is a precondition error (exit 1).
    """
    cfab_dir: Path = ctx.obj.get("cfab_dir", CFAB_DIR)
    planning_dir = cfab_dir / "planning"
    epic_dir = planning_dir / "epics" / epic_slug
    epic_file = epic_dir / "epic.json"
    quest_file = epic_dir / "quests" / quest_slug / "quest.json"

    try:
        check_epic_exists(epic_dir, epic_slug, "archive-quest")
        quest_data = read_json_optional(quest_file)
        if quest_data is None:
            raise PreconditionError(
                f"archive-quest: quest '{quest_slug}' not found in epic '{epic_slug}'",
                details={"quest": quest_slug, "epic": epic_slug},
            )
        if quest_data.get("status") == "archived":
            raise PreconditionError(
                f"archive-quest: quest '{quest_slug}' is already archived",
                details={"quest": quest_slug, "status": "archived"},
            )

        now = now_utc()
        # Record the pre-archive status so unarchive can restore it (R4 edge
        # case: round-trip archive->unarchive restores the prior status, as
        # archive-feature does). Fallback 'pending' only for a store archived
        # before this field existed.
        quest_data["previous_status"] = quest_data.get("status", "pending")
        quest_data["status"] = "archived"
        quest_data["updated_at"] = now

        epic_data = read_json_optional(epic_file) or {}
        for q in epic_data.get("quests", []):
            if q.get("slug") == quest_slug:
                q["status"] = "archived"
                break
        epic_data["updated_at"] = now

        with Transaction(cfab_dir, lock_files=[epic_file]) as txn:
            txn.write_json(quest_file, quest_data)
            txn.write_json(epic_file, epic_data)

    except Exception as exc:
        error_mapping.emit_mapped_error("archive-quest", exc)

    env.success(
        "archive-quest",
        statuses={quest_slug: "archived"},
        files_touched=[str(quest_file), str(epic_file)],
    )


@click.command("unarchive-quest")
@click.argument("epic_slug")
@click.argument("quest_slug")
@click.pass_context
def unarchive_quest(ctx: click.Context, epic_slug: str, quest_slug: str) -> None:
    """Unarchive a quest, restoring its prior status and syncing epic.json quests[] (R4).

    Unarchiving a quest that is not currently archived is a precondition
    error (exit 1), not a silent ok:true. Restores the status recorded by
    archive-quest in `previous_status` (falling back to 'pending' if absent,
    e.g. a store archived before this field existed).
    """
    cfab_dir: Path = ctx.obj.get("cfab_dir", CFAB_DIR)
    planning_dir = cfab_dir / "planning"
    epic_dir = planning_dir / "epics" / epic_slug
    epic_file = epic_dir / "epic.json"
    quest_file = epic_dir / "quests" / quest_slug / "quest.json"

    try:
        check_epic_exists(epic_dir, epic_slug, "unarchive-quest")
        quest_data = read_json_optional(quest_file)
        if quest_data is None:
            raise PreconditionError(
                f"unarchive-quest: quest '{quest_slug}' not found in epic '{epic_slug}'",
                details={"quest": quest_slug, "epic": epic_slug},
            )
        if quest_data.get("status") != "archived":
            raise PreconditionError(
                f"unarchive-quest: quest '{quest_slug}' is not archived (status: "
                f"{quest_data.get('status')!r})",
                details={"quest": quest_slug, "status": quest_data.get("status")},
            )

        now = now_utc()
        # Restore the status recorded at archive time; 'pending' is only a
        # fallback for a legacy store archived before previous_status existed.
        restored_status = quest_data.pop("previous_status", None) or "pending"
        quest_data["status"] = restored_status
        quest_data["updated_at"] = now

        epic_data = read_json_optional(epic_file) or {}
        for q in epic_data.get("quests", []):
            if q.get("slug") == quest_slug:
                q["status"] = restored_status
                break
        epic_data["updated_at"] = now

        with Transaction(cfab_dir, lock_files=[epic_file]) as txn:
            txn.write_json(quest_file, quest_data)
            txn.write_json(epic_file, epic_data)

    except Exception as exc:
        error_mapping.emit_mapped_error("unarchive-quest", exc)

    env.success(
        "unarchive-quest",
        statuses={quest_slug: restored_status},
        files_touched=[str(quest_file), str(epic_file)],
    )


# ---------------------------------------------------------------------------
# status-set — guarded quest status transition (R4)
# ---------------------------------------------------------------------------


@click.command("status-set")
@click.argument("epic_slug")
@click.argument("quest_slug")
@click.argument("target_status")
@click.pass_context
def status_set(ctx: click.Context, epic_slug: str, quest_slug: str, target_status: str) -> None:
    """Guarded quest status transition, routed through advance_quest_status (R4).

    Unlike a free '--status' setter, this rejects illegal transitions via
    the state machine's QUEST_VALID_TRANSITIONS (e.g. 'pending' -> 'complete'
    directly) with a validation error; a legal transition is accepted and
    syncs epic.json quests[] (identical updated_at).
    """
    from ...engine.state_machines import advance_quest_status

    cfab_dir: Path = ctx.obj.get("cfab_dir", CFAB_DIR)
    planning_dir = cfab_dir / "planning"
    epic_dir = planning_dir / "epics" / epic_slug
    epic_file = epic_dir / "epic.json"
    quest_file = epic_dir / "quests" / quest_slug / "quest.json"

    try:
        check_epic_exists(epic_dir, epic_slug, "status-set")
        quest_data = read_json_optional(quest_file)
        if quest_data is None:
            raise PreconditionError(
                f"status-set: quest '{quest_slug}' not found in epic '{epic_slug}'",
                details={"quest": quest_slug, "epic": epic_slug},
            )

        current_status = quest_data.get("status", "pending")
        # advance_quest_status raises PreconditionError on an illegal jump.
        new_status = advance_quest_status(current_status, target_status)

        now = now_utc()
        quest_data["status"] = new_status
        quest_data["updated_at"] = now

        epic_data = read_json_optional(epic_file) or {}
        for q in epic_data.get("quests", []):
            if q.get("slug") == quest_slug:
                q["status"] = new_status
                break
        epic_data["updated_at"] = now

        with Transaction(cfab_dir, lock_files=[epic_file]) as txn:
            txn.write_json(quest_file, quest_data)
            txn.write_json(epic_file, epic_data)

    except Exception as exc:
        error_mapping.emit_mapped_error("status-set", exc)

    env.success(
        "status-set",
        statuses={quest_slug: new_status},
        files_touched=[str(quest_file), str(epic_file)],
    )
