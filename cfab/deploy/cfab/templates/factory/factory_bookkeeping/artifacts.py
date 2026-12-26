"""artifacts.py — the run-state ``artifacts`` map: every top-level run file with its kind.

The map is rebuilt from a directory listing on every run-state write, so
it fills in as reports appear and forgets files that were removed. The
evidence folder is listed as two entries, the folder and its index;
individual evidence files are listed by the index, never by the map.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

RUN_STATE_FILENAME = "run-state.json"

KINDS: dict[str, str] = {
    "run-state.json": "run_state",
    "project.json": "project",
    "progress.md": "progress",
    "test-contract.md": "test_contract",
    "qc-report.md": "qc_report",
    "findings.json": "findings",
    "triage-report.md": "triage_report",
    "triage-state.md": "triage_state",
    "e2e.md": "manual_tests",
    "DIFF.md": "diff_markdown",
    "diff.html": "diff_html",
    "run-metrics.json": "run_metrics",
    "e2e-results.json": "e2e_results",
    "test-report.md": "test_report",
    "review-checklist.md": "review_checklist",
    "review-reruns.json": "review_reruns",
    "backlog-handoff.md": "backlog_handoff",
    "evidence/": "evidence_dir",
    "evidence/index.json": "evidence_index",
}

EVIDENCE_DIRNAME = "evidence"
EVIDENCE_ENTRIES = ("evidence/", "evidence/index.json")

OTHER_KIND = "other"
EXCLUDED_SUFFIXES = (".tmp", ".lock")


def kind_of(name: str) -> str:
    """Return the artifact kind for a run-dir filename."""
    return KINDS.get(name, OTHER_KIND)


def _sort_key(name: str) -> tuple[int, str]:
    order = list(KINDS)
    return (order.index(name), "") if name in KINDS else (len(order), name)


def build_artifacts(run_dir: Path | str) -> dict[str, dict[str, Any]]:
    """Map each top-level regular file in ``run_dir`` to ``{path, kind}``.

    ``run-state.json`` is always listed, because every caller is about to write it.
    """
    run_dir = Path(run_dir)
    names = {RUN_STATE_FILENAME}
    try:
        for entry in run_dir.iterdir():
            if entry.is_file() and not entry.name.endswith(EXCLUDED_SUFFIXES):
                names.add(entry.name)
            elif entry.name == EVIDENCE_DIRNAME and entry.is_dir():
                names.update(EVIDENCE_ENTRIES)
    except OSError:
        pass
    return {name: {"path": name, "kind": kind_of(name)} for name in sorted(names, key=_sort_key)}
