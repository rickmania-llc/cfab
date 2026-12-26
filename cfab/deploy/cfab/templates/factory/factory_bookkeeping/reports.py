"""reports.py — Manual-test counting + verdict-parsing helpers.

After the QC and Triage sub-agents complete, their reports live directly
in the run directory at::

    ~/.cfab/factory/runs/{run_id}/qc-report.md
    ~/.cfab/factory/runs/{run_id}/triage-report.md
    ~/.cfab/factory/runs/{run_id}/e2e.md

Agents write directly to the run-dir via the ``{factory_dir}``
placeholder, so the run-dir IS the source — bookkeeping only reads these
files to patch the RUN-LOCAL ``project.json``/``run-state.json``
(``qc_status``, ``triage_status``, ``manual_test_count``). It no longer
mirrors them anywhere: the planning-store crossing (feature-dir mirror +
``feature.json`` updates) now goes exclusively through the
``cfab record-factory-run`` gateway verb (execution-gateway-surface R5),
which carries its own authoritative copy of the parsing contracts below.
Keep the two contracts textually identical.

Manual test counting parses the e2e.md for ``### Test Case M-N``
headings — the count is emitted in ``post_triage``'s stdout envelope
(and re-parsed independently by ``cfab record-factory-run`` when the
run is recorded against the planning store).
"""

from __future__ import annotations

import logging
import re
from pathlib import Path

logger = logging.getLogger(__name__)


# Matches headings like "### Test Case M-1", "### Test Case M-12",
# "### Test Case M-001" — anchored at line start.
MANUAL_TEST_HEADING_RE = re.compile(r"(?m)^###\s+Test Case M-\d+")


def count_manual_tests(e2e_path: Path | str) -> int:
    """Count ``### Test Case M-N`` headings in ``e2e.md``.

    Returns 0 if the file does not exist or contains no matching
    headings — never raises, since this is a best-effort metric stored
    in the feature.json factory_runs[] entry.

    Args:
        e2e_path: Absolute path to the e2e.md (worktree or mirror).

    Returns:
        Integer count of matching headings.
    """
    e2e_path = Path(e2e_path)
    if not e2e_path.exists():
        return 0

    try:
        text = e2e_path.read_text(encoding="utf-8")
    except OSError as exc:
        logger.warning(
            "count_manual_tests: failed to read %s: %s", e2e_path, exc
        )
        return 0

    return len(MANUAL_TEST_HEADING_RE.findall(text))


def parse_verdict_heading(
    report_path: Path | str,
    *,
    allowed_values: tuple[str, ...],
) -> str | None:
    """Extract the ``## Verdict: <value>`` token from a report.

    QC reports use heading ``## Verdict: clean|warnings|blockers``.
    Triage reports use ``## Verdict: clean|partial|unresolved``.

    The forked phase prompts MAY also emit the value on the
    "Overall status:" line (Section 1 Executive Summary). This helper
    looks at both forms and returns the first match.

    Returns None if the file doesn't exist or no recognized verdict is
    present.
    """
    report_path = Path(report_path)
    if not report_path.exists():
        return None

    try:
        text = report_path.read_text(encoding="utf-8")
    except OSError as exc:
        logger.warning(
            "parse_verdict_heading: failed to read %s: %s",
            report_path,
            exc,
        )
        return None

    patterns = [
        re.compile(
            r"(?m)^##\s*Verdict\s*:\s*(" + "|".join(allowed_values) + r")\s*$",
            re.IGNORECASE,
        ),
        re.compile(
            r"(?m)^\*\*Overall status:\*\*\s*("
            + "|".join(allowed_values)
            + r")\s*$",
            re.IGNORECASE,
        ),
    ]

    for pat in patterns:
        match = pat.search(text)
        if match:
            return match.group(1).lower()
    return None
