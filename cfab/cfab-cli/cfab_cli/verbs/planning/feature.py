"""create-feature verb (standard + --dev-frd) (R5, §5.1).

Standard CASCADE:
  WRITE feature.json (defined) [D1 — writes defined directly, never created]
  -> WRITE description.md
  -> WRITE frd.md (standard template)
  -> EDIT epic.json features[] append
  -> [×quest_refs] EDIT epic.json quests[] append (created_by_feature),
     WRITE quest.json stub (back-refs), WRITE goal.md [+P3/+P4]
  -> [hook updated_at + epics.json sync]

Dev-FRD CASCADE:
  WRITE feature.json (type=dev_frd, status=dev_frd, empty pipeline arrays)
  -> WRITE description.md
  -> WRITE frd.md (dev-frd template)
  -> EDIT epic.json features[] (dev_frd, NO quest_progress)
  -> creates ZERO quests
  -> [hook]

Back-ref triangle (P3):
  created_by_feature ↔ referenced_by_features ↔ quest_refs[] must be
  written consistently.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import click

from ...config import CFAB_DIR
from ...engine import backlog as bl
from ...engine.backlog_markdown import _is_fence_close, _match_fence_open
from ...engine.frd_cascade import (
    build_complete_rows,
    build_pending_rows,
    splice_authored_frd,
)
from ...engine.hooks import now_utc
from ...engine.preconditions import (
    check_epic_exists,
    check_slug_unique_in_list,
    check_dev_frd_empty_pipeline,
)
from ...engine.state_machines import compute_feature_auto_status
from ...engine.transaction import Transaction
from ...io.json_ops import read_json_optional
from ...io.markdown_ops import read_markdown_optional
from ...validation.errors import PreconditionError, ValidationError
from ... import envelope as env
from ... import error_mapping
from ..backlog.items import resolve_item_refs
from ..session_guard import refuse_reading_session
from .roadmap import check_roadmap_item, link_item

# Feature size estimates persisted to feature.json (legacy sizing restored).
_FEATURE_SIZES = ("S", "M", "L", "XL")

# ---------------------------------------------------------------------------
# FRD templates
# ---------------------------------------------------------------------------

_STANDARD_FRD_TEMPLATE = """\
# Feature Requirements Document: {name}

**Feature:** {slug}
**Epic:** {epic_slug}
**Status:** {status}

---

## Objective

{objective}

---

## Research Dependencies

### Complete (Grails Available)

| Quest | Grail | Provides |
|-------|-------|----------|
{complete_rows}

### Pending (Research Needed)

| Quest | Goal | Provides |
|-------|------|----------|
{pending_rows}

---

## Scope

{scope}
"""

_DEV_FRD_TEMPLATE = """\
# Developer FRD: {name}

**Feature:** {slug}
**Epic:** {epic_slug}
**Type:** dev_frd
**Status:** dev_frd

---

## Overview

<!-- Describe this developer FRD feature -->

---

## Implementation Notes

<!-- Add implementation notes here -->
"""


# Row builders are engine-owned (frd_cascade) so create-feature, refine-frd,
# and the complete-quest cascade all generate identical table shapes.
_build_pending_rows = build_pending_rows
_build_complete_rows = build_complete_rows


def _read_optional_body(verb: str, body_file: str | None) -> str | None:
    """Read an optional artifact body: None when the flag was not provided."""
    if body_file is None:
        return None
    try:
        if body_file == "-":
            return sys.stdin.read()
        bp = Path(body_file)
        if not bp.exists():
            raise PreconditionError(
                f"{verb}: body-file not found: {body_file}",
                details={"body_file": body_file},
            )
        return bp.read_text(encoding="utf-8")
    except PreconditionError:
        raise
    except Exception as exc:
        env.error(verb, env.EC_IO, f"Failed to read body: {exc}", exit_code=env.EXIT_IO)


def _parse_size_details(verb: str, size_details_json: str | None) -> dict | None:
    """Parse --size-details JSON into a dict (None when not provided)."""
    if size_details_json is None:
        return None
    try:
        parsed = json.loads(size_details_json)
    except json.JSONDecodeError as exc:
        raise PreconditionError(
            f"{verb}: invalid --size-details JSON: {exc}",
            details={"size_details": size_details_json},
            code="VALIDATION_ERROR",
        )
    if not isinstance(parsed, dict):
        raise PreconditionError(
            f"{verb}: --size-details must be a JSON object",
            details={"size_details": size_details_json},
            code="VALIDATION_ERROR",
        )
    return parsed


_HEADING_RE = re.compile(r"^ {0,3}(#{1,6})\s+(.*?)\s*#*\s*$")
_ITEM_SECTIONS = ("Requirements", "Acceptance Criteria")


def _section_text(body: str, title: str) -> str:
    """Return the text of every section with *title*, up to the next heading of its level or higher."""
    kept: list[str] = []
    level = 0
    fence: tuple[str, int] | None = None
    for line in body.splitlines():
        if fence is not None:
            if _is_fence_close(line, *fence):
                fence = None
        else:
            fence = _match_fence_open(line)
            heading = _HEADING_RE.match(line) if fence is None else None
            if heading:
                depth = len(heading.group(1))
                name = re.sub(r"^\d+(\.\d+)*[.)]?\s+", "", heading.group(2)).rstrip(":").strip()
                if name.casefold() == title.casefold():
                    level = min(level or depth, depth)
                elif level and depth <= level:
                    level = 0
        if level:
            kept.append(line)
    return "\n".join(kept)


def _check_items_named(body: str, names: list[str]) -> None:
    """Refuse an FRD that leaves an item out of its requirements or its acceptance criteria."""
    missing = []
    for section in _ITEM_SECTIONS:
        text = _section_text(body, section)
        for name in names:
            if not re.search(rf"(?<![A-Za-z0-9-]){re.escape(name)}(?![A-Za-z0-9-])", text):
                missing.append({"item": name, "section": section})
    if missing:
        listed = "; ".join(f"{m['item']} in \"{m['section']}\"" for m in missing)
        raise PreconditionError(
            f"create-feature: the FRD does not name {listed}",
            details={"reason": "item_not_named", "missing": missing},
        )


def _check_backlog_items(cfab_dir: Path, csv: str, *, is_dev_frd: bool, frd: str | None) -> list[tuple[str, int]]:
    """Resolve --backlog-items and refuse whatever cannot be planned; states are read again under the lock."""
    refs = list(dict.fromkeys(r.strip() for r in csv.split(",") if r.strip()))
    if not refs:
        raise ValidationError("create-feature: --backlog-items names no item", details={"reason": "bad_input", "option": "--backlog-items"})
    if is_dev_frd:
        raise ValidationError(
            "create-feature: --backlog-items does not go with --dev-frd",
            details={"reason": "bad_input", "option": "--backlog-items"},
        )
    if frd is None:
        raise PreconditionError(
            "create-feature: --backlog-items needs --frd-file, because the FRD has to name each item",
            details={"reason": "frd_file_needed"},
        )
    resolved, cache = resolve_item_refs(cfab_dir, refs)
    items = list(dict.fromkeys(resolved))
    for project_id, number in items:
        bl.require_open_item(project_id, cache[project_id].items, number)
    _check_items_named(frd, [bl.item_name(*ref) for ref in items])
    return items


@click.command("create-feature")
@click.argument("epic_slug")
@click.argument("feature_slug")
@click.argument("name")
@click.option("--dev-frd", "is_dev_frd", is_flag=True, default=False, help="Create a dev_frd terminal feature")
@click.option("--quest-refs", "quest_refs_json", default="[]", help="JSON array of quest-ref dicts")
@click.option(
    "--description",
    "description",
    default="",
    help="Feature description prose written to description.md.",
)
@click.option(
    "--objective",
    "objective",
    default="",
    help="FRD Objective prose written into frd.md (G2).",
)
@click.option(
    "--scope",
    "scope",
    default="",
    help="FRD Scope prose written into frd.md (G2).",
)
@click.option(
    "--related-projects",
    "related_projects_csv",
    default="",
    help="Comma-separated project IDs this feature touches (G17).",
)
@click.option(
    "--related-systems",
    "related_systems_csv",
    default="",
    help="Comma-separated system slugs this feature touches (G17).",
)
@click.option(
    "--related-integrations",
    "related_integrations_csv",
    default="",
    help="Comma-separated integration ids this feature touches (G17).",
)
@click.option(
    "--frd-file",
    "frd_body_file",
    default=None,
    help=(
        "Path to the authored FRD markdown body, or '-' for stdin. The engine "
        "splices its managed regions in: the Status header is normalized and the "
        "'## Research Dependencies' section (required when --quest-refs is "
        "non-empty; a placeholder heading is fine) is replaced with the generated "
        "Pending/Complete tables. Mutually exclusive with --objective/--scope. "
        "For --dev-frd features the body is written verbatim."
    ),
)
@click.option(
    "--size",
    "size",
    default=None,
    type=click.Choice(list(_FEATURE_SIZES)),
    help="Feature size estimate persisted to feature.json (S/M/L/XL).",
)
@click.option(
    "--size-details",
    "size_details_json",
    default=None,
    help='JSON object with the scope behind the size, e.g. \'{"requirements": 12, "codebases": ["cfab-cli"], "test_surface": "e2e-local"}\'.',
)
@click.option(
    "--roadmap-item",
    "roadmap_item",
    default=None,
    help="Link this roadmap item (<roadmap>/<item>) to the new feature in the same write.",
)
@click.option(
    "--backlog-items",
    "backlog_items_csv",
    default=None,
    help=(
        "Comma-separated open backlog items (names or unique IDs) that this feature fixes. They become planned "
        "in the same write. The FRD has to name each in its Requirements and its Acceptance Criteria."
    ),
)
@click.pass_context
def create_feature(
    ctx: click.Context,
    epic_slug: str,
    feature_slug: str,
    name: str,
    is_dev_frd: bool,
    quest_refs_json: str,
    description: str,
    objective: str,
    scope: str,
    related_projects_csv: str,
    related_systems_csv: str,
    related_integrations_csv: str,
    frd_body_file: str | None,
    size: str | None,
    size_details_json: str | None,
    roadmap_item: str | None,
    backlog_items_csv: str | None,
) -> None:
    """Create a new feature (standard or --dev-frd).

    For standard features, provide quest refs as a JSON array:
      --quest-refs '[{"slug":"my-quest","provides":"..."}]'
    Pass --description for description.md prose, --frd-file for the full
    authored FRD narrative (the engine splices the managed Status header and
    Research-Dependencies tables), --objective/--scope for template-based FRD
    prose (G2), --size/--size-details for the persisted sizing estimate, and
    --related-projects/--related-systems/--related-integrations for
    feature.json linkage (G17).
    """
    cfab_dir: Path = ctx.obj.get("cfab_dir", CFAB_DIR)
    if backlog_items_csv:
        refuse_reading_session("create-feature", cfab_dir)
    planning_dir = cfab_dir / "planning"
    epic_dir = planning_dir / "epics" / epic_slug
    epic_file = epic_dir / "epic.json"
    feature_dir = epic_dir / "features" / feature_slug
    feature_file = feature_dir / "feature.json"
    description_file = feature_dir / "description.md"
    frd_file = feature_dir / "frd.md"
    epics_file = planning_dir / "epics.json"

    try:
        # Authored FRD body is exclusive with the template prose flags.
        if frd_body_file is not None and (objective or scope):
            raise PreconditionError(
                "create-feature: --frd-file is mutually exclusive with --objective/--scope "
                "(the authored body owns the narrative sections)",
                details={"frd_file": frd_body_file},
                code="VALIDATION_ERROR",
            )
        authored_frd = _read_optional_body("create-feature", frd_body_file)
        size_details = _parse_size_details("create-feature", size_details_json)

        # Parse quest_refs
        try:
            quest_refs: list[dict] = json.loads(quest_refs_json)
        except json.JSONDecodeError as exc:
            raise PreconditionError(
                f"create-feature: invalid quest-refs JSON: {exc}",
                details={"quest_refs_json": quest_refs_json},
            )

        if is_dev_frd and quest_refs:
            raise PreconditionError(
                "create-feature --dev-frd: dev_frd features must have empty quest_refs (INV-34)",
                details={"quest_refs": quest_refs},
            )

        # Preconditions
        epic_data = check_epic_exists(epic_dir, epic_slug, "create-feature")
        check_slug_unique_in_list(epic_data.get("features", []), feature_slug, "feature", "create-feature")
        link = check_roadmap_item(epic_dir, epic_slug, roadmap_item, "create-feature") if roadmap_item is not None else None
        linked: dict | None = None
        items: list[tuple[str, int]] = []
        if backlog_items_csv is not None:
            items = _check_backlog_items(cfab_dir, backlog_items_csv, is_dev_frd=is_dev_frd, frd=authored_frd)

        now = now_utc()
        touched: list[str] = []

        # G17: project/system/integration linkage from comma-separated options.
        related_projects = [p.strip() for p in related_projects_csv.split(",") if p.strip()]
        related_projects = list(dict.fromkeys([*related_projects, *(pid for pid, _ in items)])) if items else related_projects
        related_systems = [s.strip() for s in related_systems_csv.split(",") if s.strip()]
        related_integrations = [i.strip() for i in related_integrations_csv.split(",") if i.strip()]

        if is_dev_frd:
            # --- Dev-FRD path ---
            feature_data: dict = {
                "slug": feature_slug,
                "name": name,
                "status": "dev_frd",
                "type": "dev_frd",
                "created_at": now,
                "updated_at": now,
                "quest_refs": [],
                "rds": [],
                "plans": [],
                "related_projects": related_projects,
                "related_systems": related_systems,
                "related_integrations": related_integrations,
            }

            # Dev FRDs have no engine-managed regions (terminal, zero quests) —
            # an authored body is written verbatim, restoring the fully-authored
            # dev FRD (Summary/Prerequisites/Research topics/Requirements).
            if authored_frd is not None:
                frd_content = authored_frd
            else:
                frd_content = _DEV_FRD_TEMPLATE.format(
                    name=name,
                    slug=feature_slug,
                    epic_slug=epic_slug,
                )

            # epic.json features[] — NO quest_progress for dev_frd
            epic_feature_entry: dict = {
                "slug": feature_slug,
                "name": name,
                "status": "dev_frd",
                "type": "dev_frd",
            }

        else:
            # --- Standard path ---
            # Build quest_refs with live status from quest.json (R1/G8).
            # If a referenced quest already exists and is complete, carry its
            # real status and grail_path so the feature can auto-promote to ready.
            full_quest_refs = []
            for ref in quest_refs:
                quest_slug_ref = ref["slug"]
                quest_json_path = epic_dir / "quests" / quest_slug_ref / "quest.json"
                quest_status = "pending"
                grail_path = ""
                if quest_json_path.exists():
                    existing_quest_data = read_json_optional(quest_json_path)
                    if existing_quest_data:
                        quest_status = existing_quest_data.get("status", "pending")
                        if quest_status == "complete":
                            grail_path = f"../quests/{quest_slug_ref}/grail.md"
                ref_entry: dict = {
                    "slug": quest_slug_ref,
                    "status": quest_status,
                    "provides": ref.get("provides", ""),
                }
                if grail_path:
                    ref_entry["grail_path"] = grail_path
                full_quest_refs.append(ref_entry)

            # Compute auto-promoted status: ready when all quest_refs complete (R1/G8).
            _proto_feature: dict = {
                "status": "defined",
                "quest_refs": full_quest_refs,
                "rds": [],
                "plans": [],
            }
            feature_status = compute_feature_auto_status(_proto_feature)

            feature_data = {
                "slug": feature_slug,
                "name": name,
                "status": feature_status,  # D1 base is defined; auto-promoted to ready when warranted
                "type": "standard",
                "created_at": now,
                "updated_at": now,
                "quest_refs": full_quest_refs,
                "rds": [],
                "plans": [],
                "related_projects": related_projects,
                "related_systems": related_systems,
                "related_integrations": related_integrations,
            }

            if authored_frd is not None:
                # Authored FRD narrative with engine-managed regions spliced in
                # (Status header + Research-Dependencies tables).
                frd_content = splice_authored_frd(
                    authored_frd,
                    feature_slug=feature_slug,
                    epic_slug=epic_slug,
                    status=feature_status,
                    quest_refs=full_quest_refs,
                )
            else:
                complete_rows = _build_complete_rows(full_quest_refs)
                pending_rows = _build_pending_rows(full_quest_refs)
                # G2: author the FRD Objective/Scope prose, or fall back to placeholders.
                objective_text = objective if objective else "<!-- Describe the feature's goal here -->"
                scope_text = scope if scope else "<!-- Define what is in scope and out of scope -->"
                frd_content = _STANDARD_FRD_TEMPLATE.format(
                    name=name,
                    slug=feature_slug,
                    epic_slug=epic_slug,
                    status=feature_status,
                    complete_rows=complete_rows,
                    pending_rows=pending_rows,
                    objective=objective_text,
                    scope=scope_text,
                )

            total_quests = len(quest_refs)
            complete_count = sum(1 for r in full_quest_refs if r.get("status") == "complete")
            epic_feature_entry = {
                "slug": feature_slug,
                "name": name,
                "status": feature_status,
                "type": "standard",
                "quest_progress": f"{complete_count}/{total_quests}",
            }

        # Persisted sizing estimate (size/size_details restored to feature.json).
        if size is not None:
            feature_data["size"] = size
        if size_details is not None:
            feature_data["size_details"] = size_details

        # G2: use provided description prose or fall back to placeholder
        description_content = (
            f"# {name}\n\n{description}\n"
            if description
            else f"# {name}\n\n<!-- Describe this feature here -->\n"
        )

        # Append to epic.json
        epic_data.setdefault("features", []).append(epic_feature_entry)
        epic_data["updated_at"] = now

        # epics.json hook
        registry = read_json_optional(epics_file) or {"version": "1.0", "epics": []}
        for entry in registry.get("epics", []):
            if entry.get("slug") == epic_slug:
                entry["updated_at"] = now
                break

        touched = [str(feature_file), str(description_file), str(frd_file), str(epic_file)]

        backlog_locks = [bl.backlog_meta_path(cfab_dir, pid) for pid in sorted({pid for pid, _ in items})]
        with Transaction(cfab_dir, lock_files=[epic_file, *backlog_locks]) as txn:
            if items:
                touched.extend(
                    bl.link_items_to_feature(txn, cfab_dir, items, epic_slug, feature_slug, by="create-feature", now=now)
                )
            if link is not None:
                roadmap_path, linked = link_item(txn, epic_dir, *link, feature_slug, now, "create-feature")
                touched.append(str(roadmap_path))
            txn.write_json(feature_file, feature_data)
            txn.write_markdown(description_file, description_content)
            txn.write_markdown(frd_file, frd_content)
            txn.write_json(epic_file, epic_data)
            txn.write_json(epics_file, registry)

            if not is_dev_frd:
                # Write quest stubs for back-ref triangle (P3/P4)
                for ref in quest_refs:
                    quest_slug = ref["slug"]
                    quest_dir = epic_dir / "quests" / quest_slug
                    quest_file = quest_dir / "quest.json"
                    goal_file = quest_dir / "goal.md"

                    # Only create stub if quest doesn't exist
                    if not quest_file.exists():
                        quest_stub: dict = {
                            "slug": quest_slug,
                            "name": ref.get("name", quest_slug),
                            "status": "pending",
                            "created_at": now,
                            "updated_at": now,
                            "goal_summary": ref.get("provides", ""),
                            "shard_map": [],
                            "referenced_by_features": [feature_slug],
                            "created_by_feature": feature_slug,
                        }
                        txn.write_json(quest_file, quest_stub)
                        txn.write_markdown(
                            goal_file,
                            f"# {ref.get('name', quest_slug)}\n\n{ref.get('provides', '')}\n",
                        )
                        touched.extend([str(quest_file), str(goal_file)])

                        # Add quest to epic.json quests[]
                        epic_data.setdefault("quests", []).append(
                            {
                                "slug": quest_slug,
                                "name": ref.get("name", quest_slug),
                                "status": "pending",
                                "created_by_feature": feature_slug,
                            }
                        )
                    else:
                        # Quest exists — update referenced_by_features back-ref
                        existing_quest = read_json_optional(quest_file)
                        if existing_quest:
                            refs = existing_quest.get("referenced_by_features", [])
                            if feature_slug not in refs:
                                refs.append(feature_slug)
                                existing_quest["referenced_by_features"] = refs
                                existing_quest["updated_at"] = now
                                txn.write_json(quest_file, existing_quest)
                                touched.append(str(quest_file))

                # Re-write epic.json with the new quests[] appended
                txn.write_json(epic_file, epic_data)

    except ValidationError as exc:
        env.error("create-feature", exc.code, exc.message, exc.details, exit_code=env.EXIT_VALIDATION)
    except Exception as exc:
        if backlog_items_csv is not None:
            error_mapping.emit_mapped_error("create-feature", exc)
        env.error("create-feature", env.EC_IO, str(exc), exit_code=env.EXIT_IO)

    links: dict = {}
    if roadmap_item is not None:
        links["roadmap_item"] = linked
    if backlog_items_csv is not None:
        links["backlog_items"] = [bl.item_name(*ref) for ref in items]
    env.success(
        "create-feature",
        statuses={feature_slug: "dev_frd" if is_dev_frd else feature_data.get("status", "defined")},
        files_touched=touched,
        extra={"extra": links} if links else None,
    )


# ---------------------------------------------------------------------------
# refine-frd — status-preserving FRD narrative rewrite
# ---------------------------------------------------------------------------


@click.command("refine-frd")
@click.argument("epic_slug")
@click.argument("feature_slug")
@click.option(
    "--body-file",
    "body_file",
    default="-",
    help="Path to the revised FRD markdown body, or '-' for stdin.",
)
@click.pass_context
def refine_frd(
    ctx: click.Context,
    epic_slug: str,
    feature_slug: str,
    body_file: str,
) -> None:
    """Refine (rewrite) a feature's frd.md narrative. Status-preserving.

    The engine re-derives its managed regions from feature.json (the
    authoritative state): the Status header is set to the live feature status
    and the '## Research Dependencies' section is regenerated from the live
    quest_refs — so a refine also re-syncs a stale FRD header (O10).  For
    dev_frd features the body is written verbatim.  Does NOT change feature
    status or touch epic.json.
    """
    cfab_dir: Path = ctx.obj.get("cfab_dir", CFAB_DIR)
    planning_dir = cfab_dir / "planning"
    feature_dir = planning_dir / "epics" / epic_slug / "features" / feature_slug
    feature_file = feature_dir / "feature.json"
    frd_file_path = feature_dir / "frd.md"

    body = _read_optional_body("refine-frd", body_file)

    try:
        feature_data = read_json_optional(feature_file)
        if feature_data is None:
            raise PreconditionError(
                f"refine-frd: feature '{feature_slug}' not found",
                details={"feature": feature_slug, "epic": epic_slug},
            )
        if not frd_file_path.exists():
            raise PreconditionError(
                f"refine-frd: frd.md not found at {frd_file_path}",
                details={"path": str(frd_file_path)},
            )

        if feature_data.get("type") == "dev_frd":
            frd_content = body
        else:
            frd_content = splice_authored_frd(
                body,
                feature_slug=feature_slug,
                epic_slug=epic_slug,
                status=feature_data.get("status", "defined"),
                quest_refs=feature_data.get("quest_refs", []),
            )

        # Status-preserving: only the FRD body and the feature timestamp change.
        feature_data["updated_at"] = now_utc()

        with Transaction(cfab_dir) as txn:
            txn.write_markdown(frd_file_path, frd_content)
            txn.write_json(feature_file, feature_data)

    except (PreconditionError,) as exc:
        env.error("refine-frd", exc.code, exc.message, exc.details, exit_code=env.EXIT_VALIDATION)
    except Exception as exc:
        env.error("refine-frd", env.EC_IO, str(exc), exit_code=env.EXIT_IO)

    env.success(
        "refine-frd",
        statuses={feature_slug: "refined"},
        files_touched=[str(frd_file_path), str(feature_file)],
    )


# ---------------------------------------------------------------------------
# refine-feature — status-preserving metadata / description revision
# ---------------------------------------------------------------------------


@click.command("refine-feature")
@click.argument("epic_slug")
@click.argument("feature_slug")
@click.option("--name", "new_name", default=None, help="New feature display name (syncs epic.json).")
@click.option(
    "--description",
    "description",
    default=None,
    help="Short description prose; description.md becomes '# {name}' + this text.",
)
@click.option(
    "--body-file",
    "body_file",
    default=None,
    help="Path to a full description.md replacement, or '-' for stdin. Mutually exclusive with --description.",
)
@click.option(
    "--size",
    "size",
    default=None,
    type=click.Choice(list(_FEATURE_SIZES)),
    help="Feature size estimate persisted to feature.json (S/M/L/XL).",
)
@click.option(
    "--size-details",
    "size_details_json",
    default=None,
    help='JSON object with the scope behind the size, e.g. \'{"requirements": 12, "codebases": ["cfab-cli"], "test_surface": "e2e-local"}\'.',
)
@click.option("--related-projects", "related_projects_csv", default=None,
              help="Comma-separated project IDs (replaces the list; '' clears it).")
@click.option("--related-systems", "related_systems_csv", default=None,
              help="Comma-separated system slugs (replaces the list; '' clears it).")
@click.option("--related-integrations", "related_integrations_csv", default=None,
              help="Comma-separated integration ids (replaces the list; '' clears it).")
@click.pass_context
def refine_feature(
    ctx: click.Context,
    epic_slug: str,
    feature_slug: str,
    new_name: str | None,
    description: str | None,
    body_file: str | None,
    size: str | None,
    size_details_json: str | None,
    related_projects_csv: str | None,
    related_systems_csv: str | None,
    related_integrations_csv: str | None,
) -> None:
    """Refine a feature's metadata and/or description.md. Status-preserving.

    Updates only the fields you pass: name (synced into epic.json features[]),
    description.md content, size/size_details, and the related_* linkage
    lists.  Never changes feature status; frd.md is owned by refine-frd.
    """
    cfab_dir: Path = ctx.obj.get("cfab_dir", CFAB_DIR)
    planning_dir = cfab_dir / "planning"
    epic_dir = planning_dir / "epics" / epic_slug
    epic_file = epic_dir / "epic.json"
    epics_file = planning_dir / "epics.json"
    feature_dir = epic_dir / "features" / feature_slug
    feature_file = feature_dir / "feature.json"
    description_file = feature_dir / "description.md"

    try:
        provided = [
            v for v in (
                new_name, description, body_file, size, size_details_json,
                related_projects_csv, related_systems_csv, related_integrations_csv,
            )
            if v is not None
        ]
        if not provided:
            raise PreconditionError(
                "refine-feature: nothing to refine — pass at least one of --name, "
                "--description/--body-file, --size, --size-details, or a --related-* option",
                details={"feature": feature_slug},
                code="VALIDATION_ERROR",
            )
        if description is not None and body_file is not None:
            raise PreconditionError(
                "refine-feature: --description and --body-file are mutually exclusive",
                details={"feature": feature_slug},
                code="VALIDATION_ERROR",
            )

        body = _read_optional_body("refine-feature", body_file)
        size_details = _parse_size_details("refine-feature", size_details_json)

        feature_data = read_json_optional(feature_file)
        if feature_data is None:
            raise PreconditionError(
                f"refine-feature: feature '{feature_slug}' not found",
                details={"feature": feature_slug, "epic": epic_slug},
            )

        now = now_utc()
        touched = [str(feature_file)]

        if new_name is not None:
            feature_data["name"] = new_name
        if size is not None:
            feature_data["size"] = size
        if size_details is not None:
            feature_data["size_details"] = size_details
        if related_projects_csv is not None:
            feature_data["related_projects"] = [p.strip() for p in related_projects_csv.split(",") if p.strip()]
        if related_systems_csv is not None:
            feature_data["related_systems"] = [s.strip() for s in related_systems_csv.split(",") if s.strip()]
        if related_integrations_csv is not None:
            feature_data["related_integrations"] = [i.strip() for i in related_integrations_csv.split(",") if i.strip()]
        feature_data["updated_at"] = now

        description_content: str | None = None
        if body is not None:
            description_content = body
        elif description is not None:
            description_content = f"# {feature_data.get('name', feature_slug)}\n\n{description}\n"
        if description_content is not None:
            touched.append(str(description_file))

        # Name changes sync the denormalized epic.json features[] entry.
        epic_data = None
        registry = None
        if new_name is not None:
            epic_data = read_json_optional(epic_file) or {}
            for feat in epic_data.get("features", []):
                if feat.get("slug") == feature_slug:
                    feat["name"] = new_name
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
            txn.write_json(feature_file, feature_data)
            if description_content is not None:
                txn.write_markdown(description_file, description_content)
            if epic_data is not None:
                txn.write_json(epic_file, epic_data)
                txn.write_json(epics_file, registry)

    except (PreconditionError,) as exc:
        env.error("refine-feature", exc.code, exc.message, exc.details, exit_code=env.EXIT_VALIDATION)
    except Exception as exc:
        env.error("refine-feature", env.EC_IO, str(exc), exit_code=env.EXIT_IO)

    env.success(
        "refine-feature",
        statuses={feature_slug: "refined"},
        files_touched=touched,
    )


# ---------------------------------------------------------------------------
# archive-feature / unarchive-feature (R4 — archive matrix)
# ---------------------------------------------------------------------------


@click.command("archive-feature")
@click.argument("epic_slug")
@click.argument("feature_slug")
@click.pass_context
def archive_feature(ctx: click.Context, epic_slug: str, feature_slug: str) -> None:
    """Archive a feature, cascading into epic.json features[] (R4).

    CASCADE:
      EDIT feature.json status=archived -> EDIT epic.json features[] entry
      (identical updated_at — mirrors archive_epic's cascade shape).

    Archiving an already-archived feature is a precondition error (exit 1).
    """
    cfab_dir: Path = ctx.obj.get("cfab_dir", CFAB_DIR)
    planning_dir = cfab_dir / "planning"
    epic_dir = planning_dir / "epics" / epic_slug
    epic_file = epic_dir / "epic.json"
    feature_file = epic_dir / "features" / feature_slug / "feature.json"

    try:
        check_epic_exists(epic_dir, epic_slug, "archive-feature")
        feature_data = read_json_optional(feature_file)
        if feature_data is None:
            raise PreconditionError(
                f"archive-feature: feature '{feature_slug}' not found in epic '{epic_slug}'",
                details={"feature": feature_slug, "epic": epic_slug},
            )
        if feature_data.get("status") == "archived":
            raise PreconditionError(
                f"archive-feature: feature '{feature_slug}' is already archived",
                details={"feature": feature_slug, "status": "archived"},
            )

        now = now_utc()
        previous_status = feature_data.get("status", "defined")
        feature_data["previous_status"] = previous_status
        feature_data["status"] = "archived"
        feature_data["updated_at"] = now

        epic_data = read_json_optional(epic_file) or {}
        for f in epic_data.get("features", []):
            if f.get("slug") == feature_slug:
                f["status"] = "archived"
                break
        epic_data["updated_at"] = now

        with Transaction(cfab_dir, lock_files=[epic_file]) as txn:
            txn.write_json(feature_file, feature_data)
            txn.write_json(epic_file, epic_data)

    except Exception as exc:
        error_mapping.emit_mapped_error("archive-feature", exc)

    env.success(
        "archive-feature",
        statuses={feature_slug: "archived"},
        files_touched=[str(feature_file), str(epic_file)],
    )


@click.command("unarchive-feature")
@click.argument("epic_slug")
@click.argument("feature_slug")
@click.pass_context
def unarchive_feature(ctx: click.Context, epic_slug: str, feature_slug: str) -> None:
    """Unarchive a feature, restoring its prior status and syncing epic.json features[] (R4).

    Unarchiving a feature that is not currently archived is a precondition
    error (exit 1), not a silent ok:true. Restores the status recorded by
    archive-feature in `previous_status` (falling back to 'defined' if
    absent, e.g. a store archived before this field existed).
    """
    cfab_dir: Path = ctx.obj.get("cfab_dir", CFAB_DIR)
    planning_dir = cfab_dir / "planning"
    epic_dir = planning_dir / "epics" / epic_slug
    epic_file = epic_dir / "epic.json"
    feature_file = epic_dir / "features" / feature_slug / "feature.json"

    try:
        check_epic_exists(epic_dir, epic_slug, "unarchive-feature")
        feature_data = read_json_optional(feature_file)
        if feature_data is None:
            raise PreconditionError(
                f"unarchive-feature: feature '{feature_slug}' not found in epic '{epic_slug}'",
                details={"feature": feature_slug, "epic": epic_slug},
            )
        if feature_data.get("status") != "archived":
            raise PreconditionError(
                f"unarchive-feature: feature '{feature_slug}' is not archived (status: "
                f"{feature_data.get('status')!r})",
                details={"feature": feature_slug, "status": feature_data.get("status")},
            )

        now = now_utc()
        restored_status = feature_data.pop("previous_status", None) or "defined"
        feature_data["status"] = restored_status
        feature_data["updated_at"] = now

        epic_data = read_json_optional(epic_file) or {}
        for f in epic_data.get("features", []):
            if f.get("slug") == feature_slug:
                f["status"] = restored_status
                break
        epic_data["updated_at"] = now

        with Transaction(cfab_dir, lock_files=[epic_file]) as txn:
            txn.write_json(feature_file, feature_data)
            txn.write_json(epic_file, epic_data)

    except Exception as exc:
        error_mapping.emit_mapped_error("unarchive-feature", exc)

    env.success(
        "unarchive-feature",
        statuses={feature_slug: restored_status},
        files_touched=[str(feature_file), str(epic_file)],
    )
