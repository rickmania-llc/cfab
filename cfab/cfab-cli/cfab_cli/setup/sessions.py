"""The sessions component: the runtime files and the hook plugins, written from the payload for one account."""

from __future__ import annotations

import hashlib
import json
import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path
from typing import NamedTuple, Optional

from . import assets
from . import payload as payload_mod
from . import record as record_mod

COMPONENT = "sessions"
SYSTEM_PYTHON = "/usr/bin/python3"
ENTRY_FILES = ("run.py", "hook.py", "shell.sh")
NOT_IN_PAYLOAD = "the payload has no sessions/"
NO_PYTHON = "no Python 3.10 or later was found for the helper to run on"
TEMPLATES = "hooks"

# Template folder and file: where it goes below the plugin's own folder.
CLAUDE_FILES = {"plugin.json": ".claude-plugin/plugin.json", "hooks.json": "hooks/hooks.json"}
AGY_FILES = {"plugin.json": "plugin.json", "hooks.json": "hooks.json", "hook": "hook"}
CLAUDE = ("claude", "cfab-hooks", CLAUDE_FILES)
AGY = (("agy", "cfab-hooks", AGY_FILES), ("agy-fallback", "cfab-hooks-fallback", AGY_FILES))


class HookFile(NamedTuple):
    template: str
    dest: Path
    content: bytes
    executable: bool


def _filled(text: str, name: str, interpreter: str, runtime: str) -> bytes:
    """Fill in the two paths, quoted for the kind of file they stand in."""
    def quoted(value: str) -> str:
        return json.dumps(value)[1:-1] if name.endswith(".json") else shlex.quote(value)

    return text.replace("@INTERPRETER@", quoted(interpreter)).replace("@RUNTIME@", quoted(runtime)).encode("utf-8")


def hook_files(source: Path, claude_dir: Path, gemini_config: Path, interpreter: str, runtime: Path,
               with_agy: bool = True) -> list[HookFile]:
    """Every file of the hook plugins, with its content for this interpreter and this runtime directory."""
    found = []
    for folder, plugin, files in (CLAUDE, *(AGY if with_agy else ())):
        root = claude_dir / "skills" / plugin if folder == "claude" else gemini_config / "plugins" / plugin
        for name, target in files.items():
            template = source / TEMPLATES / folder / name
            found.append(HookFile(f"{TEMPLATES}/{folder}/{name}", root / target,
                                  _filled(template.read_text(encoding="utf-8"), name, interpreter, str(runtime)),
                                  executable=name == "hook"))
    return found


def interpreter_of(path: str) -> bool:
    """Whether *path* is a Python the runtime can run on; it is asked in isolation, and never for long."""
    if not os.access(path, os.X_OK):
        return False
    env = dict(os.environ)
    if getattr(sys, "frozen", False):
        env.pop("LD_LIBRARY_PATH", None)
    try:
        done = subprocess.run([path, "-I", "-S", "-c", "import sys; print(sys.version_info >= (3, 10))"], env=env,
                              stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return False
    return done.returncode == 0 and done.stdout.strip() == "True"


def choose_interpreter() -> Optional[str]:
    """The system's Python, which no project's PATH can swap; else the CLI's own; else the first good one on PATH."""
    if interpreter_of(SYSTEM_PYTHON):
        return SYSTEM_PYTHON
    if not getattr(sys, "frozen", False) and sys.version_info >= (3, 10):
        return sys.executable
    folders = [each for each in os.environ.get("PATH", "").split(os.pathsep) if os.path.isabs(each)]
    return next((path for path in (os.path.join(each, "python3") for each in folders) if interpreter_of(path)), None)


class Ready(NamedTuple):
    """Whether this payload's runtime can be placed on this computer: the interpreter, or the reason it cannot."""

    interpreter: Optional[str]
    reason: Optional[str] = None


def readiness(payload_root: Path) -> Ready:
    if not (payload_root / "sessions" / "run.py").is_file():
        return Ready(None, NOT_IN_PAYLOAD)
    found = choose_interpreter()
    return Ready(found, None if found else NO_PYTHON)


def _runtime_files(source: Path) -> list[Path]:
    package = [path for path in payload_mod.walk_files(source / "cfab_sessions") if path.suffix == ".py"]
    return [source / name for name in ENTRY_FILES] + package


def plan(roots, payload_root: Path, interpreter: str, with_agy: bool, version: str, recorded: dict) -> assets.Plan:
    """Every runtime and hook file against the disk; files an earlier run placed and this one lacks are removed."""
    source = payload_root / "sessions"
    runtime = roots.sessions_dir
    made = assets.Plan()
    wanted = set()

    def compare(dest: Path, content: bytes, mode: int, payload_path: Optional[str]) -> None:
        wanted.add(str(dest))
        digest = hashlib.sha256(content).hexdigest()
        made.files.append({"component": COMPONENT, "kind": "sessions", "dest": str(dest),
                           "payload_path": payload_path, "sha256": digest})
        there = dest.is_file()
        on_disk = record_mod.sha256_of(dest) if there else None
        if on_disk == digest and (not mode & 0o100 or os.access(dest, os.X_OK)):
            made.unchanged += 1
            return
        was = (recorded.get(str(dest)) or {}).get("sha256")
        reason = assets.MISSING if not there else assets.OUTDATED if was and on_disk == was else assets.MODIFIED
        made.actions.append(assets.Action(assets.WRITE, COMPONENT, "sessions", dest, reason, payload_path,
                                          content=content, mode=mode,
                                          backup=there and on_disk != digest
                                          and record_mod.needs_backup(roots, dest, was)))

    for path in _runtime_files(source):
        name = path.relative_to(source).as_posix()
        compare(runtime / name, path.read_bytes(), 0o600, f"sessions/{name}")
    compare(runtime / "interpreter", f"{interpreter}\n".encode(), 0o600, None)
    compare(runtime / "version", f"{version}\n".encode(), 0o600, None)
    for each in hook_files(source, roots.claude_dir, roots.gemini_config, interpreter, runtime, with_agy):
        compare(each.dest, each.content, assets.deployed_mode(0o755 if each.executable else 0o644),
                f"sessions/{each.template}")

    for dest, entry in sorted(recorded.items()):
        if entry.get("component") != COMPONENT or dest in wanted:
            continue
        if not with_agy and Path(dest).is_relative_to(roots.gemini_config):
            made.files.append(entry)
        elif record_mod.contained(roots, dest) and Path(dest).is_file():
            made.actions.append(assets.Action(assets.REMOVE, COMPONENT, "sessions", Path(dest), assets.OBSOLETE,
                                              backup=record_mod.needs_backup(roots, Path(dest), entry.get("sha256"))))
    return made


def make_private(roots) -> None:
    """The runtime directory and all below it belong to the user alone; the folders above it keep their mode."""
    runtime = roots.sessions_dir
    runtime.parent.mkdir(parents=True, exist_ok=True)
    for path in (runtime, runtime / "cfab_sessions", runtime / "cfab_sessions" / "adapters"):
        path.mkdir(mode=0o700, exist_ok=True)
        if path.stat().st_mode & 0o077:
            path.chmod(0o700)


def running_names() -> list[str]:
    """The held sessions that run now, by name or, before one has a name, by agent and folder."""
    from ..sessionlib import live, places, records

    here = places.resolve()
    store = records.Records(here)
    names = []
    for each in live.all_live(here):
        if not live.helper_alive(each):
            continue
        try:
            names.append(str(store.read(each["id"]).get("name") or each["id"]))
        except records.RecordError:
            names.append(f"{(each.get('agent') or {}).get('name')} in {each.get('folder')}")
    return names


def clear_caches(roots) -> None:
    """What Python compiled in the runtime directory goes with it, and then the folders that are left empty."""
    runtime = roots.sessions_dir
    if runtime.is_symlink() or not runtime.is_dir():
        return
    for folder, _names, _files in os.walk(runtime, topdown=False):
        if os.path.basename(folder) == "__pycache__":
            shutil.rmtree(folder, ignore_errors=True)
            continue
        try:
            os.rmdir(folder)
        except OSError:
            pass
