"""Read-only reader over the factory workspace (RD execution-gateway-surface R4).

Follows the ``knowledge_reader.KnowledgeReader.list_candidates``
view-over-workspace precedent: this reader projects an agent-owned
workspace (``factory/runs/*/run-state.json`` + sibling ``project.json``)
read-only. It is a VIEW, not a gate — ``factory/runs/`` stays an
agent-owned workspace; these are read-only projections, not write
verbs, and do not imply gating of the workspace writes.
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

logger = logging.getLogger("cfab.views.run_reader")

# run_id is joined into the runs path — same identifier shape as
# record-factory-run's traversal guard (UUIDs/slugs only, no separators).
_RUN_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")


@dataclass
class RunSummary:
    """Summary projection for ``list runs``."""
    run_id: str
    status: str
    phase: Optional[str] = None
    project_name: Optional[str] = None
    plan_path: Optional[str] = None
    started_at: Optional[str] = None
    completed_at: Optional[str] = None
    last_heartbeat_at: Optional[str] = None
    source: Optional[str] = None


@dataclass
class RunDetail:
    """Full projection for ``show run`` — run-state.json + project.json."""
    run_id: str
    run_state: dict = field(default_factory=dict)
    project: Optional[dict] = None


class RunReader:
    """Reads the agent-owned factory workspace (``factory/runs/``).

    Instantiate with ``runs_dir`` (``{cfab_dir}/factory/runs``). All
    methods are read-only and synchronous.
    """

    def __init__(self, runs_dir: Path) -> None:
        self.runs_dir = runs_dir

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    def _read_json(self, path: Path) -> Optional[dict]:
        if not path.exists():
            return None
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError) as exc:
            logger.error("Failed to read JSON %s: %s", path, exc)
            return None

    # ------------------------------------------------------------------
    # Reader API
    # ------------------------------------------------------------------

    def list_runs(self, status: Optional[str] = None) -> list[RunSummary]:
        """Enumerate run dirs with a valid ``run-state.json``.

        A run dir with no ``run-state.json`` (missing or unparseable) is
        skipped, not an error. Filters by ``status`` when supplied.
        """
        if not self.runs_dir.exists():
            return []

        summaries: list[RunSummary] = []
        for run_dir in sorted(self.runs_dir.iterdir()):
            if not run_dir.is_dir():
                continue
            data = self._read_json(run_dir / "run-state.json")
            if data is None:
                continue
            if status is not None and data.get("status") != status:
                continue
            summaries.append(RunSummary(
                run_id=data.get("run_id", run_dir.name),
                status=data.get("status", ""),
                phase=data.get("phase"),
                project_name=data.get("project_name"),
                plan_path=data.get("plan_path"),
                started_at=data.get("started_at"),
                completed_at=data.get("completed_at"),
                last_heartbeat_at=data.get("last_heartbeat_at"),
                source=data.get("source"),
            ))
        return summaries

    def get_run(self, run_id: str) -> Optional[RunDetail]:
        """Full projection: ``run-state.json`` + sibling ``project.json``.

        Returns ``None`` when ``run-state.json`` is missing or
        unparseable — the caller surfaces this as a structured
        not-found, never a crash. A ``run_id`` that isn't a plain
        identifier (path separators, dots, empty) is treated the same
        way — never joined into a path.
        """
        if not _RUN_ID_RE.fullmatch(run_id):
            return None
        run_dir = self.runs_dir / run_id
        run_state = self._read_json(run_dir / "run-state.json")
        if run_state is None:
            return None
        project = self._read_json(run_dir / "project.json")
        return RunDetail(run_id=run_id, run_state=run_state, project=project)
