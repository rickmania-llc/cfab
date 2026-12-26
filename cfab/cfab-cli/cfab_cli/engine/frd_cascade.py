"""FRD Research-Dependencies table rewrite cascade (P1 — make-or-break).

This implements the prose-only step that schemas.md omits entirely and that
the grail-synthesizer.md (lines 101-142) defines:

For each dependent feature after complete-quest:
  1. Move the quest row from the FRD's Pending (Research Needed) table to
     the Complete (Grails Available) table in the Research-Dependencies
     section.
  2. If ALL of the feature's quests are now complete, flip the FRD header
     ``**Status:** defined`` → ``**Status:** ready``.

The function is called by the complete-quest cascade, operating on the
already-read frd.md content string and returning the modified content.
No disk I/O is done here — the caller stages the write via the transaction.
"""

from __future__ import annotations

import re

from ..validation.errors import PreconditionError


# ---------------------------------------------------------------------------
# Engine-owned FRD region builders (authored-FRD splice contract)
# ---------------------------------------------------------------------------
#
# The FRD has exactly two machine-managed regions:
#   1. The ``**Status:**`` header line (flipped defined→ready by complete-quest).
#   2. The ``## Research Dependencies`` section (its Pending/Complete tables are
#      rewritten by complete-quest via ``rewrite_frd_research_dependencies``).
#
# ``splice_authored_frd`` lets an agent author the full FRD narrative while the
# engine guarantees both regions stay machine-findable: the authored body's
# ``## Research Dependencies`` heading is replaced with the engine-generated
# section, and the Status header is normalized to the computed feature status.


def build_pending_rows(quest_refs: list[dict]) -> str:
    """Build FRD Pending table rows for quest refs that are NOT yet complete."""
    pending = [r for r in quest_refs if r.get("status") != "complete"]
    if not pending:
        return "|--|--|--|"
    rows = []
    for ref in pending:
        rows.append(f"| {ref['slug']} | | {ref.get('provides', '')} |")
    return "\n".join(rows)


def build_complete_rows(quest_refs: list[dict]) -> str:
    """Build FRD Complete table rows for quest refs that are already complete."""
    complete = [r for r in quest_refs if r.get("status") == "complete"]
    if not complete:
        return "|--|--|--|"
    rows = []
    for ref in complete:
        grail_path = ref.get("grail_path", "")
        grail_link = f"[grail.md]({grail_path})" if grail_path else ""
        rows.append(f"| {ref['slug']} | {grail_link} | {ref.get('provides', '')} |")
    return "\n".join(rows)


def build_research_dependencies_section(quest_refs: list[dict]) -> str:
    """Build the full engine-owned ``## Research Dependencies`` section.

    The section headers match exactly what ``rewrite_frd_research_dependencies``
    anchors on (``### Complete (Grails Available)`` / ``### Pending (Research
    Needed)``), so a spliced FRD stays rewritable by the complete-quest cascade.
    """
    return (
        "## Research Dependencies\n"
        "\n"
        "### Complete (Grails Available)\n"
        "\n"
        "| Quest | Grail | Provides |\n"
        "|-------|-------|----------|\n"
        f"{build_complete_rows(quest_refs)}\n"
        "\n"
        "### Pending (Research Needed)\n"
        "\n"
        "| Quest | Goal | Provides |\n"
        "|-------|------|----------|\n"
        f"{build_pending_rows(quest_refs)}\n"
    )


def normalize_frd_status_header(content: str, feature_slug: str, epic_slug: str, status: str) -> str:
    """Ensure the FRD carries a machine-findable ``**Status:**`` header.

    If a ``**Status:**`` line exists in the first 15 lines it is rewritten to
    the computed *status*.  Otherwise a header block (Feature/Epic/Status) is
    injected directly under the first H1 heading (or at the top when no H1
    exists) — within the 15-line window the complete-quest header flip scans.
    """
    lines = content.split("\n")

    for i in range(min(15, len(lines))):
        if "**Status:**" in lines[i]:
            lines[i] = f"**Status:** {status}"
            return "\n".join(lines)

    header_block = [
        "",
        f"**Feature:** {feature_slug}",
        f"**Epic:** {epic_slug}",
        f"**Status:** {status}",
    ]
    for i, line in enumerate(lines):
        if line.startswith("# "):
            return "\n".join(lines[: i + 1] + header_block + lines[i + 1 :])
    return "\n".join(header_block[1:] + [""] + lines)


def splice_authored_frd(
    body: str,
    feature_slug: str,
    epic_slug: str,
    status: str,
    quest_refs: list[dict],
) -> str:
    """Splice the engine-managed regions into an agent-authored FRD body.

    The authored body owns every narrative section (Summary, Prerequisites,
    Requirements, Acceptance Criteria, Related Knowledge, ...).  The engine
    replaces the section under the ``## Research Dependencies`` heading with
    its generated Pending/Complete tables and normalizes the Status header.

    Raises:
        PreconditionError: when *quest_refs* is non-empty but the body has no
            ``## Research Dependencies`` heading to splice into (the section
            is required for the complete-quest cascade to have an anchor).
    """
    lines = body.split("\n")

    section_start: int | None = None
    for i, line in enumerate(lines):
        if line.strip().startswith("## Research Dependencies"):
            section_start = i
            break

    if section_start is None:
        if quest_refs:
            raise PreconditionError(
                "authored FRD body must contain a '## Research Dependencies' heading "
                "(placeholder is fine) — the engine replaces that section with the "
                "generated Pending/Complete tables so complete-quest can rewrite them",
                details={"quest_refs": [r.get("slug") for r in quest_refs]},
                code="VALIDATION_ERROR",
            )
        # No quest refs and no placeholder section — nothing for the engine to
        # manage beyond the Status header.
        return normalize_frd_status_header(body, feature_slug, epic_slug, status)

    # Section ends at the next H2 heading (exclusive).
    section_end = len(lines)
    for i in range(section_start + 1, len(lines)):
        if lines[i].startswith("## "):
            section_end = i
            break

    # Preserve a trailing ``---`` separator if the authored section carried one.
    trailing_sep = False
    for i in range(section_end - 1, section_start, -1):
        stripped = lines[i].strip()
        if not stripped:
            continue
        trailing_sep = stripped == "---"
        break

    replacement = build_research_dependencies_section(quest_refs).split("\n")
    if trailing_sep:
        replacement += ["---", ""]

    spliced = "\n".join(lines[:section_start] + replacement + lines[section_end:])
    return normalize_frd_status_header(spliced, feature_slug, epic_slug, status)


def rewrite_frd_research_dependencies(
    frd_content: str,
    quest_slug: str,
    grail_path: str,
    all_quests_complete: bool,
) -> str:
    """Rewrite the Research-Dependencies tables in *frd_content*.

    Args:
        frd_content: The full text of the feature's frd.md.
        quest_slug: The quest slug whose row is moving Pending→Complete.
        grail_path: The relative path to the quest's grail.md.
        all_quests_complete: Whether all quests for this feature are now
            complete (if True, flip the FRD header status defined→ready).

    Returns:
        The updated frd.md content string.  If the quest row is not found
        in the Pending table (e.g. already moved) the content is returned
        unchanged.
    """
    lines = frd_content.split("\n")

    # Locate section boundaries
    complete_header_idx: int | None = None
    pending_header_idx: int | None = None
    for i, line in enumerate(lines):
        stripped = line.strip()
        if stripped.startswith("### Complete") and "Grails Available" in stripped:
            complete_header_idx = i
        elif stripped.startswith("### Pending") and "Research Needed" in stripped:
            pending_header_idx = i

    if complete_header_idx is None or pending_header_idx is None:
        # Section structure not found — return unchanged
        return frd_content

    # Find the quest row in the Pending table
    pending_row_idx: int | None = None
    pending_provides: str = ""
    for i in range(pending_header_idx + 1, len(lines)):
        line = lines[i].strip()
        if line.startswith("###") or line.startswith("---"):
            break
        if line.startswith("|") and quest_slug in line:
            # Extract the "Provides" column
            parts = [p.strip() for p in line.split("|")]
            # Format: | Quest | Goal | Provides |  → parts[0]='' parts[1]=quest parts[2]=goal parts[3]=provides parts[4]=''
            if len(parts) >= 4:
                pending_provides = parts[3] if len(parts) > 3 else ""
            pending_row_idx = i
            break

    if pending_row_idx is None:
        # Quest not in Pending table — may already have been moved
        return frd_content

    # Remove the row from the Pending table
    lines.pop(pending_row_idx)

    # Build the Complete table row
    complete_row = (
        f"| {quest_slug} "
        f"| [grail.md]({grail_path}) "
        f"| {pending_provides} |"
    )

    # Recalculate pending_header_idx (shifted -1 after removal)
    pending_header_idx -= 1

    # Find the insertion point: end of the Complete table data rows
    insert_idx: int | None = None
    for i in range(complete_header_idx + 1, pending_header_idx):
        line = lines[i].strip()
        if line.startswith("|") and not line.startswith("|--") and not line.startswith("| Quest"):
            insert_idx = i + 1
        elif line.startswith("|--") and insert_idx is None:
            insert_idx = i + 1

    if insert_idx is None:
        insert_idx = complete_header_idx + 3  # fallback

    lines.insert(insert_idx, complete_row)

    # Recalculate pending_header_idx (shifted +1 after insertion)
    pending_header_idx += 1

    # Check if Pending table still has data rows
    has_pending_data = False
    for i in range(pending_header_idx + 1, len(lines)):
        line = lines[i].strip()
        if line.startswith("###") or line.startswith("---"):
            break
        if line.startswith("|") and not line.startswith("|--") and not line.startswith("| Quest"):
            has_pending_data = True
            break

    # Flip header status if all quests complete and no pending rows remain
    if all_quests_complete and not has_pending_data:
        for i in range(min(15, len(lines))):
            if "**Status:**" in lines[i] and "defined" in lines[i]:
                lines[i] = lines[i].replace("defined", "ready")
                break

    return "\n".join(lines)
