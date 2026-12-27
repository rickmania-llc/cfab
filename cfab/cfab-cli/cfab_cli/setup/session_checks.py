"""What ``cfab doctor`` finds wrong with the session helper. It only reads: no lock, no record settled."""

from __future__ import annotations

import json
import os
import re
import shlex
from pathlib import Path
from typing import Any, NamedTuple, Optional

from . import record as record_mod
from . import startup_line
from .roots import Roots, resolve_roots
from ..sessionlib import RECORD_VERSION, adapters, live, places as places_mod, records

SETUP_AGAIN = "Run cfab setup"
CLAUDE_PLUGIN = "cfab-hooks@skills-dir"
HOOK_SETTINGS = {
    "claude": "Look for disableAllHooks and enabledPlugins in Claude Code's settings, and start the agent again",
    "agy": "Look at the hook and plugin settings of Antigravity, and start the agent again. A setting outside your "
           "control, such as one of your organisation, may have switched plugin hooks off",
}


class Finding(NamedTuple):
    code: str
    message: str
    remedy: str


def _part(value: Any, *keys: str) -> dict:
    """A nested object of a file that may hold anything."""
    for key in keys:
        value = value.get(key) if isinstance(value, dict) else None
    return value if isinstance(value, dict) else {}


def _names(paths: list[Path]) -> str:
    return ", ".join(str(path) for path in paths[:3]) + (f" and {len(paths) - 3} more" if len(paths) > 3 else "")


def _bypasses(data: bytes, program: str) -> bool:
    """Whether an alias or a function of the agent's name is made below the block."""
    text = data.decode("utf-8", "replace").rpartition(startup_line.CLOSING.decode())[2]
    function = re.compile(rf"\s*(function\s+{program}\b|{program}\s*\(\s*\))")
    for line in text.splitlines():
        if function.match(line):
            return True
        try:
            words = shlex.split(line, comments=True)
        except ValueError:
            words = line.split()
        if words[:1] == ["alias"] and any(word.startswith(program + "=") for word in words[1:]):
            return True
    return False


def _start_up_line(roots: Roots, entry: dict) -> list[Finding]:
    path = entry.get("file")
    # A setup that finds the line changed takes the yes back and leaves the line; it is still not what was added.
    asked = {**entry, "answer": "yes"} if path and not entry.get("answer") else entry
    kind = startup_line.difference(roots.sessions_dir, asked)
    again = "Run cfab sessions on to put it right"
    if kind == "missing":
        return [Finding("startup_line_missing", f"the line of cfab sessions is no longer in {path}", again)]
    if kind is not None:
        return [Finding("startup_line_changed", f"the line of cfab sessions in {path} is not as it was added", again)]
    if entry.get("answer") != "yes" or not path:
        return []
    data = startup_line.read(Path(path)) or b""
    found = [each.program for each in adapters.all_adapters() if _bypasses(data, each.program)]
    if not found:
        return []
    return [Finding("startup_line_bypassed",
                    f"{path} makes its own {' and '.join(found)} after the line of cfab sessions, so new sessions may "
                    "not be held", f"Move the alias or function above the line of cfab sessions in {path}")]


def _placed_files(roots: Roots, entries: list) -> list[Finding]:
    """Compare the runtime files and the hook plugins with what setup wrote down."""
    missing: dict[bool, list[Path]] = {True: [], False: []}
    changed: dict[bool, list[Path]] = {True: [], False: []}
    for entry in entries:
        if not isinstance(entry, dict) or entry.get("component") != "sessions" or not entry.get("dest"):
            continue
        path = Path(entry["dest"])
        runtime = path.is_relative_to(roots.sessions_dir)
        if not path.is_file():
            missing[runtime].append(path)
        elif record_mod.sha256_of(path) != entry.get("sha256"):
            changed[runtime].append(path)
    found = []
    for runtime, name, what in ((True, "runtime", "of the session helper"), (False, "hooks", "of the CFAB hooks")):
        if missing[runtime]:
            found.append(Finding(f"{name}_missing", f"files {what} are gone: {_names(missing[runtime])}", SETUP_AGAIN))
        if changed[runtime]:
            found.append(Finding(f"{name}_changed", f"files {what} are not as they were set up: "
                                 f"{_names(changed[runtime])}", SETUP_AGAIN))
    return found


def _interpreter(roots: Roots) -> list[Finding]:
    try:
        path = (roots.sessions_dir / "interpreter").read_text(encoding="utf-8").strip()
    except (OSError, ValueError):
        return []
    if os.access(path, os.X_OK) and os.path.isfile(path):
        return []
    return [Finding("interpreter_missing", f"the Python the session helper runs on is gone: {path}",
                    f"{SETUP_AGAIN}, which looks for another one")]


def _hooks_disabled() -> list[Finding]:
    home = places_mod.home(os.environ)
    path = Path(os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(home, ".claude")) / "settings.json"
    try:
        settings = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):
        return []
    if not isinstance(settings, dict):
        return []
    for off, name in ((settings.get("disableAllHooks") is True, "disableAllHooks"),
                      (_part(settings, "enabledPlugins").get(CLAUDE_PLUGIN) is False, CLAUDE_PLUGIN)):
        if off:
            return [Finding("hooks_disabled", f"{path} switches the CFAB hooks off ({name}), so typed commands do not "
                            "register a session", f"Take {name} out of {path}")]
    return []


def _hooks_silent(places: places_mod.Places) -> list[Finding]:
    found = []
    for adapter in adapters.all_adapters():
        since = live.silent_since(places, adapter.name)
        if since:
            found.append(Finding(
                "hooks_silent", f"{adapter.label} has run sessions without its hook reaching CFAB, last at {since}",
                HOOK_SETTINGS.get(adapter.name, f"Look at the hook settings of {adapter.label}")))
    return found


def _records(places: places_mod.Places) -> list[Finding]:
    readable, unreadable = records.Records(places).scan()
    found = []
    for record in readable:
        version = record.get("record_version")
        if not isinstance(version, int) or version > RECORD_VERSION:
            unreadable.append(record["id"])
        elif not record.get("ended") and not records.is_live(record):
            found.append(Finding("record_stale", f"the session {record['id']} ({record.get('name')}) is noted as "
                                 "running, and its process is gone", "Run cfab sessions, which writes down its end"))
    return found + [Finding("record_unreadable", f"the record {os.path.join(places.records, each + '.json')} cannot be "
                            "read by this version", "Install the latest CFAB, or delete the file if it is damaged")
                    for each in sorted(unreadable)]


def _leftovers(places: places_mod.Places) -> list[Finding]:
    # The small notes of the hooks may outlive their agent; they are swept with the rest and harm nobody.
    paths = [Path(path) for path in live.leftovers(places) if path.endswith((".sock", ".json"))]
    if not paths:
        return []
    return [Finding("leftover_files", f"files of helpers that are gone: {_names(paths)}",
                    "Run cfab sessions, which removes them")]


def _privacy(places: places_mod.Places) -> list[Finding]:
    found = []
    for path in (places.data, places.state, places.records, places.agents, places.runtime, places.live, places.procs,
                 places.claims):
        fault = places_mod.privacy_fault(path)
        if fault:
            found.append(Finding("not_private", f"{path} {fault}, so sessions are not held",
                                 f"Make it a folder of your own that only you can open: chmod 700 {shlex.quote(path)}"))
    return found


def findings() -> list[Finding]:
    roots = resolve_roots()
    places = places_mod.resolve()
    record = record_mod.read_record(roots)
    part = _part(record, "components", "sessions")
    found: list[Finding] = []
    if part.get("status") == "deployed":
        entries = (record or {}).get("files")
        found += _start_up_line(roots, _part(part, "startup_line"))
        found += _placed_files(roots, entries if isinstance(entries, list) else [])
        found += _interpreter(roots) + _hooks_disabled()
    return found + _hooks_silent(places) + _records(places) + _leftovers(places) + _privacy(places)
