"""Usage adapter for runs orchestrated from the ``agy`` (Antigravity CLI) client.

Antigravity writes one JSONL transcript per conversation at
``<brain>/<conversation_id>/.system_generated/logs/transcript.jsonl``.
Model turns are ``type == "PLANNER_RESPONSE"`` entries carrying ``model``,
``input_tokens``, ``cache_read_tokens``, ``output_tokens``, ``created_at``,
``step_index``, and optional ``tool_calls`` (including ``invoke_subagent``).
Subagent invocations return the spawned child's ``conversationId`` in the
matching ``GENERIC`` tool-result step. That layout is not a published
contract, so every read here is defensive: unreadable files, malformed lines,
and unexpected shapes are skipped, never raised.
"""

from __future__ import annotations

import json
import os
import re
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from ..usage import AGENT_PHASE_KEYS, TOKEN_FIELDS, CaptureDeadlineExceeded, root_role

CLIENT_ID = "agy"
SESSION_SLACK = timedelta(seconds=60)
TRANSCRIPT_REL = Path(".system_generated") / "logs" / "transcript.jsonl"
UUID_RE = re.compile(r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b")
CONV_ID_RE = re.compile(
    r"""(?:conversation[_-]?id|conversationId)["']?\s*[:=]\s*["']?([0-9a-fA-F-]{36})""",
    re.IGNORECASE,
)

CHILD_ROLE_WORDS = (
    ("case agent", "case_agent"),
    ("test checker", "test_checker"),
    ("cross-check", "cross_check"),
    ("checker", "checker"),
    ("lens", "lens"),
    ("skeptic", "skeptic"),
    ("traceab", "traceability"),
)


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


def _decode_arg(value: Any) -> str:
    if not isinstance(value, str):
        return ""
    stripped = value.strip()
    if len(stripped) >= 2 and stripped[0] == '"' and stripped[-1] == '"':
        try:
            decoded = json.loads(stripped)
            if isinstance(decoded, str):
                return decoded
        except ValueError:
            pass
    return value


def _child_role(description: Any) -> str:
    text = description.lower() if isinstance(description, str) else ""
    for word, role in CHILD_ROLE_WORDS:
        if word in text:
            return role
    return "other"


def _extract_conversation_id(text: Any) -> str | None:
    if not isinstance(text, str) or not text:
        return None
    match = CONV_ID_RE.search(text)
    if match:
        return match.group(1)
    fallback = UUID_RE.search(text)
    return fallback.group(0) if fallback else None


def _mtime(path: Path) -> datetime | None:
    try:
        return datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc)
    except OSError:
        return None


def _phase_at(windows: list[tuple[datetime, str]], timestamp: datetime | None) -> str:
    ordered = sorted(windows, key=lambda window: window[0])
    phase = ordered[0][1]
    for started, window_phase in ordered:
        if timestamp is not None and started <= timestamp:
            phase = window_phase
    return phase


class _Spawn:
    def __init__(self, child_id: str, agent_type: str, role_label: str, prompt: str) -> None:
        self.child_id = child_id
        self.agent_type = agent_type
        self.role_label = role_label
        self.prompt = prompt


class _Transcript:
    def __init__(self, conversation_id: str) -> None:
        self.conversation_id = conversation_id
        self.calls: dict[str, dict[str, Any]] = {}
        self.spawns: list[_Spawn] = []
        self.mentions_run = False
        self.first: datetime | None = None
        self.last: datetime | None = None


def _token_counts(entry: dict[str, Any]) -> dict[str, int]:
    return {
        "input": _as_int(entry.get("input_tokens")),
        "cache_write": _as_int(entry.get("cache_write_tokens")),
        "cache_write_long": _as_int(entry.get("cache_write_long_tokens")),
        "cache_read": _as_int(entry.get("cache_read_tokens")),
        "output": _as_int(entry.get("output_tokens")),
    }


def _read_transcript(
    conversation_id: str,
    path: Path,
    *,
    needle: str | None = None,
    main_window: tuple[datetime, datetime] | None = None,
) -> _Transcript:
    """Parse one Antigravity conversation transcript defensively."""
    transcript = _Transcript(conversation_id)
    pending_tool_calls: list[dict[str, Any]] = []
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            for idx, line in enumerate(fh):
                if needle is not None and not transcript.mentions_run and needle in line:
                    transcript.mentions_run = True
                try:
                    entry = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(entry, dict):
                    continue
                entry_type = entry.get("type")
                if entry_type == "PLANNER_RESPONSE":
                    _record_planner_response(transcript, entry, idx, main_window)
                    tool_calls = entry.get("tool_calls")
                    if isinstance(tool_calls, list):
                        pending_tool_calls = [tc for tc in tool_calls if isinstance(tc, dict)]
                    else:
                        pending_tool_calls = []
                elif entry_type == "GENERIC" and pending_tool_calls:
                    call = pending_tool_calls.pop(0)
                    if call.get("name") == "invoke_subagent":
                        args = call.get("args") if isinstance(call.get("args"), dict) else {}
                        child_id = _extract_conversation_id(entry.get("content"))
                        if child_id and child_id != conversation_id:
                            transcript.spawns.append(
                                _Spawn(
                                    child_id=child_id,
                                    agent_type=_decode_arg(args.get("TypeName")),
                                    role_label=_decode_arg(args.get("Role")),
                                    prompt=_decode_arg(args.get("Prompt")),
                                )
                            )
    except OSError:
        return _Transcript(conversation_id)
    return transcript


def _record_planner_response(
    transcript: _Transcript,
    entry: dict[str, Any],
    line_idx: int,
    main_window: tuple[datetime, datetime] | None,
) -> None:
    counts = _token_counts(entry)
    if not any(counts.values()):
        return
    timestamp = _parse_timestamp(entry.get("created_at"))
    if main_window is not None:
        if timestamp is None or not (main_window[0] <= timestamp <= main_window[1]):
            return
    model = entry.get("model") if isinstance(entry.get("model"), str) and entry.get("model") else None
    step_index = entry.get("step_index")
    key = f"step:{step_index}" if isinstance(step_index, int) and not isinstance(step_index, bool) else f"line:{line_idx}"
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


def _agent_rows(
    rows: list[dict[str, Any]], agent_id: str | None, agent_type: str | None, description: str | None
) -> list[dict[str, Any]]:
    return [
        {
            "agent_id": agent_id,
            "agent_type": agent_type,
            "description": description,
            **row,
        }
        for row in rows
    ]


def _phase_spans(windows: list[tuple[str, datetime, datetime]]) -> dict[str, dict[str, Any]]:
    spans: dict[str, dict[str, Any]] = {}
    for phase, first, last in windows:
        span = spans.setdefault(phase, {"started": first, "elapsed_ms": 0})
        span["started"] = min(span["started"], first)
        span["elapsed_ms"] += int((last - first).total_seconds() * 1000)
    return {
        phase: {"started_at": span["started"].isoformat(), "elapsed_ms": span["elapsed_ms"]}
        for phase, span in spans.items()
    }


class AgyAdapter:
    client_id = CLIENT_ID

    def __init__(self, transcript_root: Path | str | None = None) -> None:
        self._transcript_root = Path(transcript_root) if transcript_root else None

    def transcript_root(self) -> Path:
        if self._transcript_root is not None:
            return self._transcript_root
        override = os.environ.get("AGY_BRAIN_DIR")
        if override:
            return Path(override).expanduser()
        return Path.home() / ".gemini" / "antigravity-cli" / "brain"

    def _transcript_path(self, conversation_id: str) -> Path:
        return self.transcript_root() / conversation_id / TRANSCRIPT_REL

    def collect(
        self,
        *,
        run_id: str,
        started_at: str | None,
        deadline: float | None,
        needle: str | None = None,
        per_agent: bool = False,
    ) -> dict[str, Any]:
        _check_deadline(deadline)
        started = _parse_timestamp(started_at)
        cutoff = started - SESSION_SLACK if started else None
        needle = needle or f"factory/runs/{run_id}"

        candidates = self._candidate_transcripts(cutoff, deadline)
        parsed: dict[str, _Transcript] = {}
        for conv_id, path in candidates:
            _check_deadline(deadline)
            parsed[conv_id] = _read_transcript(conv_id, path, needle=needle)

        rows: list[dict[str, Any]] = []
        agents: list[dict[str, Any]] = []
        root_windows: list[tuple[str, datetime, datetime]] = []
        seen_agents: set[str] = set()

        for conv_id, parent in parsed.items():
            _check_deadline(deadline)
            session_windows: list[tuple[str, datetime, datetime]] = []
            for spawn in parent.spawns:
                phase = AGENT_PHASE_KEYS.get(spawn.agent_type)
                if phase is None or spawn.child_id in seen_agents:
                    continue
                child = parsed.get(spawn.child_id)
                if child is None:
                    child_path = self._transcript_path(spawn.child_id)
                    if not child_path.is_file():
                        continue
                    child = _read_transcript(spawn.child_id, child_path, needle=needle)
                    parsed[spawn.child_id] = child
                if not child.mentions_run and needle not in spawn.prompt:
                    continue
                seen_agents.add(spawn.child_id)
                own = _rows(list(child.calls.values()), lambda _call, p=phase: p, root_role(spawn.agent_type, phase))
                rows += own
                agents += _agent_rows(own, spawn.child_id, spawn.agent_type, spawn.role_label or None)
                if child.first is not None and child.last is not None:
                    session_windows.append((phase, child.first, child.last))
                self._collect_descendants(child, phase, parsed, seen_agents, rows, agents, deadline)

            if session_windows:
                root_windows.extend(session_windows)
                window = (min(w[1] for w in session_windows), max(w[2] for w in session_windows))
                starts = [(w[1], w[0]) for w in session_windows]
                main = _read_transcript(conv_id, self._transcript_path(conv_id), main_window=window)
                own = _rows(list(main.calls.values()), lambda call: _phase_at(starts, call["timestamp"]), "main_session")
                rows += own
                agents += _agent_rows(own, None, None, None)

        result: dict[str, Any] = {"rows": rows, "spans": _phase_spans(root_windows)}
        if per_agent:
            result["agents"] = agents
        return result

    def _collect_descendants(
        self,
        parent: _Transcript,
        phase: str,
        parsed: dict[str, _Transcript],
        seen_agents: set[str],
        rows: list[dict[str, Any]],
        agents: list[dict[str, Any]],
        deadline: float | None,
    ) -> None:
        stack = list(parent.spawns)
        while stack:
            _check_deadline(deadline)
            spawn = stack.pop(0)
            if spawn.child_id in seen_agents:
                continue
            child = parsed.get(spawn.child_id)
            if child is None:
                child_path = self._transcript_path(spawn.child_id)
                if not child_path.is_file():
                    continue
                child = _read_transcript(spawn.child_id, child_path)
                parsed[spawn.child_id] = child
            seen_agents.add(spawn.child_id)
            label = spawn.role_label or spawn.agent_type or ""
            own = _rows(list(child.calls.values()), lambda _call, p=phase: p, _child_role(label))
            rows += own
            agents += _agent_rows(own, spawn.child_id, spawn.agent_type or None, spawn.role_label or None)
            stack.extend(child.spawns)

    def _candidate_transcripts(
        self, cutoff: datetime | None, deadline: float | None
    ) -> list[tuple[str, Path]]:
        root = self.transcript_root()
        if not root.is_dir():
            return []
        try:
            entries = sorted(root.iterdir())
        except OSError:
            return []
        found: list[tuple[str, Path]] = []
        for entry in entries:
            _check_deadline(deadline)
            if not entry.is_dir():
                continue
            transcript_path = entry / TRANSCRIPT_REL
            if not transcript_path.is_file():
                continue
            modified = _mtime(transcript_path)
            if modified is not None and (cutoff is None or modified >= cutoff):
                found.append((entry.name, transcript_path))
        return found
