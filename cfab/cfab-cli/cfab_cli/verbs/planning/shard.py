"""complete-shard verb (R5, §5.1).

CASCADE (single-writer [D3]):
  WRITE shards/{slug}.md
  -> EDIT quest.json shard_map[].status=complete + completed_at
  -> auto-advance quest status (pending→researching first / researching→evaluating all) [D8]
  -> EDIT epic.json quests[].status
  -> [hook updated_at + epics.json sync]
"""

from __future__ import annotations

import sys
from pathlib import Path

import click

from ...config import CFAB_DIR
from ...engine.hooks import now_utc
from ...engine.preconditions import check_epic_exists
from ...engine.state_machines import auto_advance_quest_from_shards
from ...engine.transaction import Transaction
from ...io.json_ops import read_json_optional
from ...io.markdown_ops import read_markdown_optional
from ...validation.errors import PreconditionError
from ... import envelope as env


@click.command("complete-shard")
@click.argument("epic_slug")
@click.argument("quest_slug")
@click.argument("shard_slug")
@click.option(
    "--body-file",
    "body_file",
    default="-",
    help="Path to file containing shard markdown content, or '-' for stdin.",
)
@click.pass_context
def complete_shard(
    ctx: click.Context,
    epic_slug: str,
    quest_slug: str,
    shard_slug: str,
    body_file: str,
) -> None:
    """Mark a shard complete and write its research content.

    Accepts shard markdown via --body-file <path> or stdin (default).
    """
    cfab_dir: Path = ctx.obj.get("cfab_dir", CFAB_DIR)
    planning_dir = cfab_dir / "planning"
    epic_dir = planning_dir / "epics" / epic_slug
    epic_file = epic_dir / "epic.json"
    quest_dir = epic_dir / "quests" / quest_slug
    quest_file = quest_dir / "quest.json"
    shard_file = quest_dir / "shards" / f"{shard_slug}.md"
    epics_file = planning_dir / "epics.json"

    # Read artifact body
    try:
        if body_file == "-":
            shard_content = sys.stdin.read()
        else:
            body_path = Path(body_file)
            if not body_path.exists():
                raise PreconditionError(
                    f"complete-shard: body-file not found: {body_file}",
                    details={"body_file": body_file},
                )
            shard_content = body_path.read_text(encoding="utf-8")
    except PreconditionError:
        raise
    except Exception as exc:
        env.error("complete-shard", env.EC_IO, f"Failed to read body: {exc}", exit_code=env.EXIT_IO)

    try:
        # Preconditions
        check_epic_exists(epic_dir, epic_slug, "complete-shard")

        quest_data = read_json_optional(quest_file)
        if quest_data is None:
            raise PreconditionError(
                f"complete-shard: quest '{quest_slug}' not found in epic '{epic_slug}'",
                details={"quest": quest_slug, "epic": epic_slug},
            )

        # G7 guard: once the quest is complete its grail is already synthesized —
        # silently overwriting a shard now would leave the grail stale with no
        # regeneration path.  Revise the synthesis via refine-grail instead.
        if quest_data.get("status") == "complete":
            raise PreconditionError(
                f"complete-shard: quest '{quest_slug}' is complete — its grail is already "
                "synthesized, so shard content is frozen (overwriting it would desync the "
                "grail). Use refine-grail to revise the synthesis.",
                details={"quest": quest_slug, "status": "complete"},
            )

        # Find shard in shard_map
        shard_entry: dict | None = None
        for shard in quest_data.get("shard_map", []):
            if shard.get("slug") == shard_slug:
                shard_entry = shard
                break

        if shard_entry is None:
            raise PreconditionError(
                f"complete-shard: shard '{shard_slug}' not found in quest '{quest_slug}'",
                details={"shard": shard_slug, "quest": quest_slug},
            )

        now = now_utc()

        # Mark shard complete
        shard_entry["status"] = "complete"
        shard_entry["completed_at"] = now

        # Auto-advance quest status (D8)
        old_quest_status = quest_data["status"]
        new_quest_status = auto_advance_quest_from_shards(
            quest_data["shard_map"], old_quest_status
        )
        quest_data["status"] = new_quest_status
        quest_data["updated_at"] = now

        # Update epic.json quests[] status
        epic_data = read_json_optional(epic_file) or {}
        for q in epic_data.get("quests", []):
            if q.get("slug") == quest_slug:
                q["status"] = new_quest_status
                break
        epic_data["updated_at"] = now

        # epics.json hook
        registry = read_json_optional(epics_file) or {"version": "1.0", "epics": []}
        for entry in registry.get("epics", []):
            if entry.get("slug") == epic_slug:
                entry["updated_at"] = now
                break

        with Transaction(cfab_dir, lock_files=[epic_file]) as txn:
            txn.write_markdown(shard_file, shard_content)
            txn.write_json(quest_file, quest_data)
            txn.write_json(epic_file, epic_data)
            txn.write_json(epics_file, registry)

    except (PreconditionError,) as exc:
        env.error("complete-shard", exc.code, exc.message, exc.details, exit_code=env.EXIT_VALIDATION)
    except Exception as exc:
        env.error("complete-shard", env.EC_IO, str(exc), exit_code=env.EXIT_IO)

    env.success(
        "complete-shard",
        statuses={shard_slug: "complete", quest_slug: new_quest_status},
        files_touched=[str(shard_file), str(quest_file), str(epic_file)],
    )
