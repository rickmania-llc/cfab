"""progress.py — progress.md parser (R-D1, d16-desktop-punch-list).

Mirrors the factory-execute-authored per-requirement checkpoints into the
SAME ``FactoryRequirement[]`` shape the desktop app's
``cfab-desktop/src/shared/types/factory.ts`` already defines
(``id``/``title``/``status``, ``status`` in ``pending | in_progress |
complete | failed``) — so ``run-state.json``'s new ``requirements`` field
(``state.py``) is directly consumable by the desktop's ``RequirementGrid``
with no further desktop-side mapping. R-D2 (desktop-side interim
``progress.md`` parse, ``loaders/factory.ts``) is the FALLBACK for runs
whose ``run-state.json`` predates this module; it targets the same output
shape independently, so either source renders identically once wired.

Format parsed (``deploy/cfab/templates/factory/prompt_templates/init.md``
writes the header; ``.../execute.md`` appends each checkpoint)::

    <!-- requirement_count: N -->

    ## Requirement 1: [Title from plan]

    - **Status**: complete
    - **Files modified**: ...
    - **Notes**: ...

Best-effort by construction (Recipe A discipline, this whole package):
``parse_progress_md`` returns ``None`` on a missing/unreadable/empty
``progress.md`` (the caller must SKIP the run-state update entirely in
that case, never overwrite a previously-known array with an empty one);
never raises.
"""

from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

_REQUIREMENT_COUNT_RE = re.compile(r"<!--\s*requirement_count:\s*(\d+)\s*-->")
_CHECKPOINT_HEADER_RE = re.compile(r"^##\s*Requirement\s+(\d+)\s*:\s*(.+?)\s*$", re.MULTILINE)
_STATUS_RE = re.compile(r"-\s*\*\*Status\*\*:\s*(complete|in_progress|blocked)", re.IGNORECASE)

DISPUTE_RE = r"^-\s*\*\*Dispute\*\*:\s*\[(R[1-9]\d*-T[1-9]\d*)\]\s+(\S.*?)\s*$"
_DISPUTE = re.compile(DISPUTE_RE, re.MULTILINE)

# progress.md's own checkpoint vocabulary (execute.md's "Status values:
# complete, in_progress, blocked") -> the desktop's frozen
# `RequirementStatus` enum. `blocked` has no 1:1 desktop status; `failed`
# is the closest existing semantic (not silently making progress) rather
# than inventing a 5th value the desktop doesn't know how to render.
_STATUS_MAP = {
    "complete": "complete",
    "in_progress": "in_progress",
    "blocked": "failed",
}


def parse_progress_md(run_dir: Path) -> list[dict[str, Any]] | None:
    """Parse ``{run_dir}/progress.md`` into a ``FactoryRequirement[]``-shaped list.

    Args:
        run_dir: The run's own directory (``~/.cfab/factory/runs/{run_id}/``),
            where both ``progress.md`` and ``run-state.json`` live side by
            side.

    Returns:
        ``None`` if the file is missing/unreadable/malformed beyond
        recovery -- the caller must skip the run-state update, never
        overwrite a previously-known array with an empty/wrong one. A
        (possibly empty) list otherwise: one entry per requirement
        mentioned in the file, PLUS a synthetic ``"pending"`` entry for
        every requirement id ``1..N`` (from the ``<!-- requirement_count:
        N -->`` header) that has no checkpoint yet, when that header is
        present and parses as a positive integer. Never raises.
    """
    progress_path = run_dir / "progress.md"
    try:
        text = progress_path.read_text(encoding="utf-8")
    except OSError:
        return None

    count_match = _REQUIREMENT_COUNT_RE.search(text)
    requirement_count: int | None = None
    if count_match:
        try:
            parsed_count = int(count_match.group(1))
            if parsed_count > 0:
                requirement_count = parsed_count
        except ValueError:
            requirement_count = None

    checkpoints: dict[int, dict[str, Any]] = {}
    headers = list(_CHECKPOINT_HEADER_RE.finditer(text))
    for index, header_match in enumerate(headers):
        try:
            req_id = int(header_match.group(1))
        except ValueError:
            continue
        title = header_match.group(2).strip()

        # This checkpoint's own body runs from the end of its header line
        # to the start of the NEXT header (or end of file) -- never let a
        # later requirement's status line bleed backward into an earlier
        # one (or vice versa).
        body_start = header_match.end()
        body_end = headers[index + 1].start() if index + 1 < len(headers) else len(text)
        body = text[body_start:body_end]

        status_match = _STATUS_RE.search(body)
        raw_status = status_match.group(1).lower() if status_match else None
        status = _STATUS_MAP.get(raw_status, "in_progress") if raw_status else "in_progress"

        # A duplicate header (e.g. a re-run appending a fresh checkpoint
        # for a previously-blocked requirement) -- last one in the file
        # wins, matching how a human skimming the file top-to-bottom would
        # read "current status."
        checkpoints[req_id] = {"id": req_id, "title": title, "status": status}

    if requirement_count is not None:
        for req_id in range(1, requirement_count + 1):
            if req_id not in checkpoints:
                checkpoints[req_id] = {"id": req_id, "title": "", "status": "pending"}

    return [checkpoints[req_id] for req_id in sorted(checkpoints)]


def parse_disputes(run_dir: Path) -> list[dict[str, str]]:
    """Each distinct ``- **Dispute**`` bullet in progress.md, in file order, superseded checkpoints included; never raises."""
    try:
        text = (Path(run_dir) / "progress.md").read_text(encoding="utf-8", errors="replace")
    except (OSError, TypeError, ValueError):
        return []
    disputes: list[dict[str, str]] = []
    # Line by line: across a whole file the pattern's \s+ would let an
    # empty-reason bullet borrow the next line as its reason.
    for line in text.splitlines():
        match = _DISPUTE.match(line)
        if not match:
            continue
        entry = {"stub_id": match.group(1), "reason": match.group(2)}
        if entry not in disputes:
            disputes.append(entry)
    return disputes
