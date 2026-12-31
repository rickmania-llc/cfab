"""Copy a factory run's files into ``{feature}/factory-runs/{run_id}/``.

``record-factory-run`` and ``record-sign-off`` both mirror through here.
Reports are read as text and staged with ``write_markdown``; the evidence
index and every file it lists are copied byte for byte with
``write_bytes``. A file whose mirror copy already has the same sha256 is
not staged again.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Iterable

from ..validation.errors import PreconditionError
from .transaction import Transaction

RUN_RECORD_FILES = ("findings.json", "e2e-results.json", "test-report.md", "backlog-items.json")
SIGN_OFF_FILES = (
    "review-checklist.md",
    "review-reruns.json",
    "backlog-handoff.md",
    "findings.json",
    "run-metrics.json",
    "backlog-items.json",
)
# A damaged one must not stop a run from being recorded or signed off, so it is copied without being read as text.
BYTE_FILES = ("backlog-items.json",)
EVIDENCE_DIR = "evidence"
EVIDENCE_INDEX = "evidence/index.json"


@dataclass
class MirrorPlan:
    """The writes one mirror call stages, plus what the caller reports back."""

    text_writes: list[tuple[Path, str]] = field(default_factory=list)
    byte_writes: list[tuple[Path, bytes]] = field(default_factory=list)
    mirrored: list[str] = field(default_factory=list)
    evidence_bytes: int = 0
    texts: dict[str, str] = field(default_factory=dict)

    def stage(self, txn: Transaction) -> None:
        for target, content in self.text_writes:
            txn.write_markdown(target, content)
        for target, data in self.byte_writes:
            txn.write_bytes(target, data)

    @property
    def files_touched(self) -> list[str]:
        return [str(target) for target, _ in self.text_writes] + [
            str(target) for target, _ in self.byte_writes
        ]


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _unchanged(target: Path, data: bytes) -> bool:
    try:
        return target.is_file() and _sha256(target.read_bytes()) == _sha256(data)
    except OSError:
        return False


def _refuse(path: object, why: str) -> PreconditionError:
    return PreconditionError(
        f"evidence index path '{path}' {why}; the run dir was altered, nothing was mirrored",
        details={"path": path, "reason": why},
    )


def _evidence_paths(reports_path: Path) -> list[str]:
    """The index's listed paths, each checked to stay inside the run's evidence folder."""
    index_file = reports_path / EVIDENCE_INDEX
    try:
        index = json.loads(index_file.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise PreconditionError(
            f"{EVIDENCE_INDEX} cannot be read: {exc}; nothing was mirrored",
            details={"path": EVIDENCE_INDEX},
        ) from exc
    entries = index.get("entries") if isinstance(index, dict) else None
    if not isinstance(entries, list):
        raise PreconditionError(
            f"{EVIDENCE_INDEX} has no entries list; nothing was mirrored",
            details={"path": EVIDENCE_INDEX},
        )
    evidence_root = (reports_path / EVIDENCE_DIR).resolve()
    paths: list[str] = []
    for entry in entries:
        raw = entry.get("path") if isinstance(entry, dict) else None
        if not isinstance(raw, str) or not raw:
            raise _refuse(raw, "is not a relative path string")
        pure = PurePosixPath(raw)
        if pure.is_absolute() or raw.startswith("~") or ".." in pure.parts or pure.parts[:1] != (EVIDENCE_DIR,):
            raise _refuse(raw, "escapes the evidence folder")
        source = reports_path / raw
        if not (source.is_symlink() or source.exists()):
            continue
        if not source.resolve().is_relative_to(evidence_root):
            raise _refuse(raw, "escapes the evidence folder")
        if raw not in paths:
            paths.append(raw)
    return paths


def plan_mirror(
    reports_path: Path, run_dir: Path, names: Iterable[str], include_evidence: bool = True
) -> MirrorPlan:
    """Read and check what to mirror; raises ``PreconditionError`` before anything is staged."""
    plan = MirrorPlan()
    for name in dict.fromkeys(names):
        source = reports_path / name
        if not source.exists():
            continue
        if name in BYTE_FILES:
            data = source.read_bytes()
            plan.mirrored.append(name)
            if not _unchanged(run_dir / name, data):
                plan.byte_writes.append((run_dir / name, data))
            continue
        content = source.read_text(encoding="utf-8")
        plan.texts[name] = content
        plan.mirrored.append(name)
        target = run_dir / name
        if not _unchanged(target, content.encode("utf-8")):
            plan.text_writes.append((target, content))

    if not include_evidence or not (reports_path / EVIDENCE_INDEX).is_file():
        return plan
    listed = _evidence_paths(reports_path)
    index_bytes = (reports_path / EVIDENCE_INDEX).read_bytes()
    plan.mirrored.append(EVIDENCE_INDEX)
    if not _unchanged(run_dir / EVIDENCE_INDEX, index_bytes):
        plan.byte_writes.append((run_dir / EVIDENCE_INDEX, index_bytes))
    for rel in listed:
        source = reports_path / rel
        if not source.is_file():
            continue
        data = source.read_bytes()
        plan.mirrored.append(rel)
        target = run_dir / rel
        if not _unchanged(target, data):
            plan.byte_writes.append((target, data))
            plan.evidence_bytes += len(data)
    return plan
