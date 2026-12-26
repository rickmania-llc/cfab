"""complete-quest / synthesize verb (R5, §5.1 — keystone verb).

CASCADE (atomic txn [GAP-A]):
  WRITE grail.md
  -> EDIT quest.json complete
  -> EDIT epic.json quests[] complete
  -> READ referenced_by_features
  -> [×feature] EDIT feature.json quest_refs[]=complete + grail_path,
                if all → status ready + updated_at [+P2]
  -> [×feature] EDIT frd.md tables + header flip [+P1 — make-or-break]
  -> [×feature] EDIT epic.json features[]=ready + quest_progress
  -> [hook updated_at + epics.json sync]

P1 detail:
  For each dependent feature, move this quest's row from the FRD's
  Pending (Research Needed) table to the Complete (Grails Available) table,
  and — if ALL the feature's quests are now complete — flip the FRD header
  **Status:** defined → **Status:** ready.
"""

from __future__ import annotations

import sys
from pathlib import Path

import click

from ...config import CFAB_DIR
from ...engine.frd_cascade import rewrite_frd_research_dependencies
from ...engine.hooks import now_utc
from ...engine.preconditions import check_epic_exists, require_quest_status
from ...engine.transaction import Transaction
from ...io.json_ops import read_json_optional
from ...io.markdown_ops import read_markdown_optional
from ...validation.errors import PreconditionError
from ... import envelope as env


@click.command("complete-quest")
@click.argument("epic_slug")
@click.argument("quest_slug")
@click.option(
    "--body-file",
    "body_file",
    default="-",
    help="Path to file containing grail.md content, or '-' for stdin.",
)
@click.pass_context
def complete_quest(
    ctx: click.Context,
    epic_slug: str,
    quest_slug: str,
    body_file: str,
) -> None:
    """Complete a quest by writing the grail and cascading to all dependent features.

    Also registered as the 'synthesize' alias.

    Accepts grail markdown via --body-file <path> or stdin (default).
    """
    cfab_dir: Path = ctx.obj.get("cfab_dir", CFAB_DIR)
    planning_dir = cfab_dir / "planning"
    epic_dir = planning_dir / "epics" / epic_slug
    epic_file = epic_dir / "epic.json"
    quest_dir = epic_dir / "quests" / quest_slug
    quest_file = quest_dir / "quest.json"
    grail_file = quest_dir / "grail.md"
    epics_file = planning_dir / "epics.json"

    # Read grail body
    try:
        if body_file == "-":
            grail_content = sys.stdin.read()
        else:
            bp = Path(body_file)
            if not bp.exists():
                raise PreconditionError(
                    f"complete-quest: body-file not found: {body_file}",
                    details={"body_file": body_file},
                )
            grail_content = bp.read_text(encoding="utf-8")
    except PreconditionError:
        raise
    except Exception as exc:
        env.error("complete-quest", env.EC_IO, f"Failed to read body: {exc}", exit_code=env.EXIT_IO)

    touched: list[str] = []
    statuses: dict[str, str] = {}

    try:
        # Preconditions
        check_epic_exists(epic_dir, epic_slug, "complete-quest")

        quest_data = read_json_optional(quest_file)
        if quest_data is None:
            raise PreconditionError(
                f"complete-quest: quest '{quest_slug}' not found",
                details={"quest": quest_slug, "epic": epic_slug},
            )

        require_quest_status(quest_data, "evaluating", "complete-quest")

        now = now_utc()

        # Build grail_path relative to a feature's frd.md location
        # (../quests/{quest_slug}/grail.md from features/{feature_slug}/)
        grail_rel_path = f"../quests/{quest_slug}/grail.md"

        # Mark quest complete
        quest_data["status"] = "complete"
        quest_data["updated_at"] = now
        statuses[quest_slug] = "complete"
        touched.append(str(quest_file))
        touched.append(str(grail_file))
        touched.append(str(epic_file))  # O3: epic.json is always written by this cascade

        # Update epic.json quests[]
        epic_data = read_json_optional(epic_file) or {}
        for q in epic_data.get("quests", []):
            if q.get("slug") == quest_slug:
                q["status"] = "complete"
                break
        epic_data["updated_at"] = now

        # Process each dependent feature
        referenced_features: list[str] = quest_data.get("referenced_by_features", [])

        feature_frd_rewrites: list[tuple[Path, str]] = []
        feature_json_updates: list[tuple[Path, dict]] = []

        for feature_slug in referenced_features:
            feature_dir = epic_dir / "features" / feature_slug
            feature_file = feature_dir / "feature.json"
            frd_file = feature_dir / "frd.md"

            feature_data = read_json_optional(feature_file)
            if feature_data is None:
                continue  # skip missing features (best-effort)

            # Update quest_refs[] for this quest
            for ref in feature_data.get("quest_refs", []):
                if ref.get("slug") == quest_slug:
                    ref["status"] = "complete"
                    ref["grail_path"] = grail_rel_path
                    break

            # Check if ALL quest_refs are now complete [+P2]
            all_refs_complete = all(
                r.get("status") == "complete"
                for r in feature_data.get("quest_refs", [])
            )

            if all_refs_complete and feature_data.get("status") == "defined":
                feature_data["status"] = "ready"
                statuses[feature_slug] = "ready"

                # Update epic.json features[] [+P2]
                for feat in epic_data.get("features", []):
                    if feat.get("slug") == feature_slug:
                        feat["status"] = "ready"
                        # Update quest_progress
                        total_refs = len(feature_data.get("quest_refs", []))
                        feat["quest_progress"] = f"{total_refs}/{total_refs}"
                        break
            else:
                statuses.setdefault(feature_slug, feature_data.get("status", "defined"))

                # Update quest_progress in epic.json
                total_refs = len(feature_data.get("quest_refs", []))
                complete_refs = sum(
                    1 for r in feature_data.get("quest_refs", [])
                    if r.get("status") == "complete"
                )
                for feat in epic_data.get("features", []):
                    if feat.get("slug") == feature_slug:
                        feat["quest_progress"] = f"{complete_refs}/{total_refs}"
                        break

            feature_data["updated_at"] = now
            feature_json_updates.append((feature_file, feature_data))
            touched.append(str(feature_file))

            # P1 — frd.md Research-Dependencies rewrite (make-or-break)
            frd_content = read_markdown_optional(frd_file)
            if frd_content is not None:
                updated_frd = rewrite_frd_research_dependencies(
                    frd_content=frd_content,
                    quest_slug=quest_slug,
                    grail_path=grail_rel_path,
                    all_quests_complete=all_refs_complete,
                )
                feature_frd_rewrites.append((frd_file, updated_frd))
                touched.append(str(frd_file))

        # epics.json hook
        registry = read_json_optional(epics_file) or {"version": "1.0", "epics": []}
        for entry in registry.get("epics", []):
            if entry.get("slug") == epic_slug:
                entry["updated_at"] = now
                break

        # Atomic commit — all files together
        with Transaction(cfab_dir, lock_files=[epic_file]) as txn:
            txn.write_markdown(grail_file, grail_content)
            txn.write_json(quest_file, quest_data)
            txn.write_json(epic_file, epic_data)
            for feature_file, feature_data in feature_json_updates:
                txn.write_json(feature_file, feature_data)
            for frd_file, frd_content in feature_frd_rewrites:
                txn.write_markdown(frd_file, frd_content)
            txn.write_json(epics_file, registry)

    except (PreconditionError,) as exc:
        env.error("complete-quest", exc.code, exc.message, exc.details, exit_code=env.EXIT_VALIDATION)
    except Exception as exc:
        env.error("complete-quest", env.EC_IO, str(exc), exit_code=env.EXIT_IO)

    env.success("complete-quest", statuses=statuses, files_touched=touched)


# ---------------------------------------------------------------------------
# refine-grail — status-preserving grail revision (closes the G6 write-once gap)
# ---------------------------------------------------------------------------


@click.command("refine-grail")
@click.argument("epic_slug")
@click.argument("quest_slug")
@click.option(
    "--body-file",
    "body_file",
    default="-",
    help="Path to the revised grail.md content, or '-' for stdin.",
)
@click.pass_context
def refine_grail(
    ctx: click.Context,
    epic_slug: str,
    quest_slug: str,
    body_file: str,
) -> None:
    """Refine (rewrite) a completed quest's grail.md. Status-preserving.

    Precondition: the quest must be 'complete' (the grail exists — it is
    written by complete-quest).  Rewrites grail.md and touches quest.json's
    updated_at only; no epic.json, no feature fan-out (the quest_refs and FRD
    tables already point at the same grail path).
    """
    cfab_dir: Path = ctx.obj.get("cfab_dir", CFAB_DIR)
    planning_dir = cfab_dir / "planning"
    epic_dir = planning_dir / "epics" / epic_slug
    quest_dir = epic_dir / "quests" / quest_slug
    quest_file = quest_dir / "quest.json"
    grail_file = quest_dir / "grail.md"

    # Read grail body
    try:
        if body_file == "-":
            grail_content = sys.stdin.read()
        else:
            bp = Path(body_file)
            if not bp.exists():
                raise PreconditionError(
                    f"refine-grail: body-file not found: {body_file}",
                    details={"body_file": body_file},
                )
            grail_content = bp.read_text(encoding="utf-8")
    except PreconditionError:
        raise
    except Exception as exc:
        env.error("refine-grail", env.EC_IO, f"Failed to read body: {exc}", exit_code=env.EXIT_IO)

    try:
        check_epic_exists(epic_dir, epic_slug, "refine-grail")

        quest_data = read_json_optional(quest_file)
        if quest_data is None:
            raise PreconditionError(
                f"refine-grail: quest '{quest_slug}' not found",
                details={"quest": quest_slug, "epic": epic_slug},
            )

        require_quest_status(quest_data, "complete", "refine-grail")

        if not grail_file.exists():
            raise PreconditionError(
                f"refine-grail: grail.md not found at {grail_file} "
                "(complete-quest writes it — a complete quest should always have one)",
                details={"path": str(grail_file)},
            )

        quest_data["updated_at"] = now_utc()

        with Transaction(cfab_dir) as txn:
            txn.write_markdown(grail_file, grail_content)
            txn.write_json(quest_file, quest_data)

    except (PreconditionError,) as exc:
        env.error("refine-grail", exc.code, exc.message, exc.details, exit_code=env.EXIT_VALIDATION)
    except Exception as exc:
        env.error("refine-grail", env.EC_IO, str(exc), exit_code=env.EXIT_IO)

    env.success(
        "refine-grail",
        statuses={quest_slug: "refined"},
        files_touched=[str(grail_file), str(quest_file)],
    )
