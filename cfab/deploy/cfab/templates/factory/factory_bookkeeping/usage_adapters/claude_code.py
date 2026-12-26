"""Usage adapter for runs orchestrated from the ``claude-code`` client.

The client keeps one JSONL transcript per session at
``<projects>/<project>/<session>.jsonl`` and, per dispatched agent,
``<projects>/<project>/<session>/subagents/agent-<id>.jsonl`` beside an
``agent-<id>.meta.json`` (``agentType``, ``description``,
``parentAgentId``). That layout is not a published contract, so every read
here is defensive: an unreadable file, a malformed line or an unexpected
shape is skipped, never raised.
"""

from __future__ import annotations

import json
import os
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from ..usage import AGENT_PHASE_KEYS, TOKEN_FIELDS, CaptureDeadlineExceeded, root_role

CLIENT_ID = "claude-code"
AGENT_PREFIX = "agent-"
META_SUFFIX = ".meta.json"
SESSION_SLACK = timedelta(seconds=60)
SYNTHETIC_MODEL = "<synthetic>"


def _check_deadline(deadline: float | None) -> None:
    if deadline is not None and time.monotonic() > deadline:
        raise CaptureDeadlineExceeded()


def _parse_timestamp(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    text = value[:-1] + "+00:00" if value.endswith("Z") else value
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def _as_int(value: Any) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else 0


def _token_counts(usage: dict[str, Any]) -> dict[str, int]:
    counts = {
        "input": _as_int(usage.get("input_tokens")),
        "cache_write": 0,
        "cache_write_long": 0,
        "cache_read": _as_int(usage.get("cache_read_input_tokens")),
        "output": _as_int(usage.get("output_tokens")),
    }
    split = usage.get("cache_creation")
    if isinstance(split, dict) and (
        "ephemeral_5m_input_tokens" in split or "ephemeral_1h_input_tokens" in split
    ):
        counts["cache_write"] = _as_int(split.get("ephemeral_5m_input_tokens"))
        counts["cache_write_long"] = _as_int(split.get("ephemeral_1h_input_tokens"))
    else:
        counts["cache_write"] = _as_int(usage.get("cache_creation_input_tokens"))
    return counts


class _Transcript:
    """Unique assistant calls in one transcript, and whether it mentions the run."""

    def __init__(self) -> None:
        self.calls: dict[str, dict[str, Any]] = {}
        self.mentions_run = False
        self.first: datetime | None = None
        self.last: datetime | None = None


def _read_transcript(
    path: Path,
    *,
    needle: str | None = None,
    main_window: tuple[datetime, datetime] | None = None,
) -> _Transcript:
    """Streamed responses repeat a message id with growing output, so keep the largest record per id."""
    transcript = _Transcript()
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                if needle is not None and not transcript.mentions_run and needle in line:
                    transcript.mentions_run = True
                try:
                    entry = json.loads(line)
                except ValueError:
                    continue
                _record_call(transcript, entry, main_window)
    except OSError:
        return _Transcript()
    return transcript


def _record_call(
    transcript: _Transcript, entry: Any, main_window: tuple[datetime, datetime] | None
) -> None:
    if not isinstance(entry, dict) or entry.get("type") != "assistant":
        return
    message = entry.get("message")
    if not isinstance(message, dict) or message.get("model") == SYNTHETIC_MODEL:
        return
    usage = message.get("usage")
    key = message.get("id") or entry.get("uuid")
    if not isinstance(usage, dict) or not isinstance(key, str) or not key:
        return
    timestamp = _parse_timestamp(entry.get("timestamp"))
    if main_window is not None:
        if entry.get("isSidechain") or timestamp is None:
            return
        if not main_window[0] <= timestamp <= main_window[1]:
            return
    counts = _token_counts(usage)
    model = message.get("model") if isinstance(message.get("model"), str) else None
    prior = transcript.calls.get(key)
    if prior is None:
        transcript.calls[key] = {"counts": counts, "model": model, "timestamp": timestamp}
    elif counts["output"] > prior["counts"]["output"]:
        prior.update(counts=counts, model=model or prior["model"])
    if timestamp is not None:
        transcript.first = timestamp if transcript.first is None else min(transcript.first, timestamp)
        transcript.last = timestamp if transcript.last is None else max(transcript.last, timestamp)


def _rows(calls: list[dict[str, Any]], phase_of, role: str) -> list[dict[str, Any]]:
    grouped: dict[tuple[str, str | None], dict[str, Any]] = {}
    for call in calls:
        phase = phase_of(call)
        row = grouped.setdefault(
            (phase, call["model"]),
            {"phase": phase, "role": role, "model": call["model"], **{f: 0 for f in TOKEN_FIELDS}, "calls": 0},
        )
        for field in TOKEN_FIELDS:
            row[field] += call["counts"][field]
        row["calls"] += 1
    return list(grouped.values())


CHILD_ROLE_WORDS = (
    ("case agent", "case_agent"),
    ("test checker", "test_checker"),
    ("cross-check", "cross_check"),
    ("checker", "checker"),
    ("lens", "lens"),
    ("skeptic", "skeptic"),
    ("traceab", "traceability"),
)


def _child_role(description: Any) -> str:
    """The first word in ``CHILD_ROLE_WORDS`` order wins, so "checker for lens A" is a checker."""
    text = description.lower() if isinstance(description, str) else ""
    for word, role in CHILD_ROLE_WORDS:
        if word in text:
            return role
    return "other"


def _agent_rows(rows: list[dict[str, Any]], agent_id: str | None, meta: dict[str, Any]) -> list[dict[str, Any]]:
    description = meta.get("description")
    agent_type = meta.get("agentType")
    return [
        {
            "agent_id": agent_id,
            "agent_type": agent_type if isinstance(agent_type, str) else None,
            "description": description if isinstance(description, str) else None,
            **row,
        }
        for row in rows
    ]


def _root_of(agent_id: str, agents: dict[str, dict[str, Any]]) -> str | None:
    """Follow ``parentAgentId`` to the agent that has none; a cycle or a missing parent has no root."""
    seen: set[str] = set()
    current = agent_id
    while current not in seen:
        seen.add(current)
        meta = agents.get(current)
        if meta is None:
            return None
        parent = meta.get("parentAgentId")
        if not parent:
            return current
        if not isinstance(parent, str):
            return None
        current = parent
    return None


def _phase_at(windows: list[tuple[datetime, str]], timestamp: datetime | None) -> str:
    """The phase whose window most recently started at or before ``timestamp``; else the first one."""
    ordered = sorted(windows, key=lambda window: window[0])
    phase = ordered[0][1]
    for started, window_phase in ordered:
        if timestamp is not None and started <= timestamp:
            phase = window_phase
    return phase


def _mtime(path: Path) -> datetime | None:
    try:
        return datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc)
    except OSError:
        return None


def _meta_files(subagents: Path) -> list[Path]:
    try:
        return sorted(
            p for p in subagents.iterdir() if p.name.startswith(AGENT_PREFIX) and p.name.endswith(META_SUFFIX)
        )
    except OSError:
        return []


class ClaudeCodeAdapter:
    client_id = CLIENT_ID

    def __init__(self, transcript_root: Path | str | None = None) -> None:
        self._transcript_root = Path(transcript_root) if transcript_root else None

    def transcript_root(self) -> Path:
        if self._transcript_root is not None:
            return self._transcript_root
        config_dir = os.environ.get("CLAUDE_CONFIG_DIR")
        if config_dir:
            return Path(config_dir).expanduser() / "projects"
        return Path.home() / ".claude" / "projects"

    def collect(
        self,
        *,
        run_id: str,
        started_at: str | None,
        deadline: float | None,
        needle: str | None = None,
        per_agent: bool = False,
    ) -> dict[str, Any]:
        """``needle`` replaces the run-dir match; ``per_agent`` adds an ``agents`` list of rows labelled by agent."""
        _check_deadline(deadline)
        started = _parse_timestamp(started_at)
        cutoff = started - SESSION_SLACK if started else None
        needle = needle or f"factory/runs/{run_id}"
        rows: list[dict[str, Any]] = []
        agents: list[dict[str, Any]] = []
        root_windows: list[tuple[str, datetime, datetime]] = []
        for session_dir in self._candidate_sessions(cutoff, deadline):
            session_rows, session_agents, session_windows = self._collect_session(session_dir, needle, deadline)
            rows.extend(session_rows)
            agents.extend(session_agents)
            root_windows.extend(session_windows)
        result: dict[str, Any] = {"rows": rows, "spans": _phase_spans(root_windows)}
        if per_agent:
            result["agents"] = agents
        return result

    def _candidate_sessions(self, cutoff: datetime | None, deadline: float | None) -> list[Path]:
        root = self.transcript_root()
        try:
            subagent_dirs = sorted(root.glob("*/*/subagents"))
        except OSError:
            return []
        sessions: list[Path] = []
        for subagents in subagent_dirs:
            _check_deadline(deadline)
            if not subagents.is_dir():
                continue
            for meta_path in _meta_files(subagents):
                modified = _mtime(meta_path)
                if modified is not None and (cutoff is None or modified >= cutoff):
                    sessions.append(subagents.parent)
                    break
        return sessions

    def _collect_session(
        self, session_dir: Path, needle: str, deadline: float | None
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[tuple[str, datetime, datetime]]]:
        subagents = session_dir / "subagents"
        agents: dict[str, dict[str, Any]] = {}
        for meta_path in _meta_files(subagents):
            _check_deadline(deadline)
            try:
                meta = json.loads(meta_path.read_text(encoding="utf-8", errors="replace"))
            except (OSError, ValueError):
                continue
            if isinstance(meta, dict):
                agents[meta_path.name[len(AGENT_PREFIX): -len(META_SUFFIX)]] = meta

        rows: list[dict[str, Any]] = []
        agent_rows: list[dict[str, Any]] = []
        windows: list[tuple[str, datetime, datetime]] = []
        run_roots: dict[str, str] = {}
        for agent_id, meta in agents.items():
            agent_type = meta.get("agentType")
            phase = AGENT_PHASE_KEYS.get(agent_type) if isinstance(agent_type, str) else None
            if phase is None or meta.get("parentAgentId"):
                continue
            _check_deadline(deadline)
            transcript = _read_transcript(subagents / f"{AGENT_PREFIX}{agent_id}.jsonl", needle=needle)
            # Another run can share this session; only a transcript naming this run's directory is ours.
            if not transcript.mentions_run:
                continue
            run_roots[agent_id] = phase
            own = _rows(list(transcript.calls.values()), lambda _call, p=phase: p, root_role(agent_type, phase))
            rows += own
            agent_rows += _agent_rows(own, agent_id, meta)
            if transcript.first is not None and transcript.last is not None:
                windows.append((phase, transcript.first, transcript.last))

        for agent_id, meta in agents.items():
            root = _root_of(agent_id, agents)
            if root is None or root == agent_id or root not in run_roots:
                continue
            _check_deadline(deadline)
            transcript = _read_transcript(subagents / f"{AGENT_PREFIX}{agent_id}.jsonl")
            phase = run_roots[root]
            own = _rows(list(transcript.calls.values()), lambda _call, p=phase: p, _child_role(meta.get("description")))
            rows += own
            agent_rows += _agent_rows(own, agent_id, meta)

        if windows:
            _check_deadline(deadline)
            window = (min(w[1] for w in windows), max(w[2] for w in windows))
            starts = [(w[1], w[0]) for w in windows]
            main = _read_transcript(session_dir.parent / f"{session_dir.name}.jsonl", main_window=window)
            own = _rows(list(main.calls.values()), lambda call: _phase_at(starts, call["timestamp"]), "main_session")
            rows += own
            agent_rows += _agent_rows(own, None, {})
        return rows, agent_rows, windows


def _phase_spans(windows: list[tuple[str, datetime, datetime]]) -> dict[str, dict[str, Any]]:
    """Per phase: the earliest root start, and the summed active time of its roots (idle gaps excluded)."""
    spans: dict[str, dict[str, Any]] = {}
    for phase, first, last in windows:
        span = spans.setdefault(phase, {"started": first, "elapsed_ms": 0})
        span["started"] = min(span["started"], first)
        span["elapsed_ms"] += int((last - first).total_seconds() * 1000)
    return {
        phase: {"started_at": span["started"].isoformat(), "elapsed_ms": span["elapsed_ms"]}
        for phase, span in spans.items()
    }
