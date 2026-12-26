"""The assets setup deploys: where they are, whether they are whole, what they are, and where they came from.

Standard library only. Every comparison setup makes reads the payload through
enumerate_files() and identity(), so caches pip leaves inside an installed
payload never count.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator, Optional

PAYLOAD_DIRS = ("claude-agents", "claude-skills", "cfab", "codex", "agy", "sessions")
SHARED_ENTRIES = ("templates", "guides", "scripts", "CLAUDE.md")
MIRRORED_DIRS = ("templates", "guides", "scripts")
BOOKKEEPING_MAIN = ("cfab", "templates", "factory", "factory_bookkeeping", "__main__.py")
BUILD_FILE = "BUILD.json"

AGENT = "agent"
SKILL = "skill"
SHARED = "shared"


class PayloadError(Exception):
    """A payload that cannot be deployed; ``code`` is the gateway error code."""

    def __init__(self, code: str, message: str, details: dict) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details


@dataclass(frozen=True)
class PayloadFile:
    kind: str
    payload_path: str
    dest: str
    path: Path


def package_root() -> Path:
    """The directory of the installed cfab_cli package's own modules."""
    return Path(os.path.abspath(__file__)).parent.parent


def locate(explicit: Optional[str | os.PathLike]) -> Path:
    """The payload root: the given directory, else the package's own payload folder; nothing is fetched."""
    if explicit is not None:
        return Path(os.path.abspath(os.path.expanduser(os.fspath(explicit))))
    return package_root() / "payload"


def is_cache(parts: tuple[str, ...]) -> bool:
    return any(p in ("__pycache__", ".pytest_cache") for p in parts) or (bool(parts) and parts[-1].endswith(".pyc"))


def walk_files(top: Path) -> list[Path]:
    found = []
    for dirpath, dirnames, filenames in os.walk(top):
        dirnames[:] = sorted(d for d in dirnames if not is_cache((d,)))
        for name in filenames:
            if not is_cache((name,)):
                found.append(Path(dirpath) / name)
    return sorted(found)


def validate(root: Path, explicit: bool) -> None:
    """Fail before anything is written when the payload lacks what every deployment needs."""
    code = "VALIDATION_ERROR" if explicit else "INTEGRITY_ERROR"
    if not root.is_dir():
        raise PayloadError(code, f"payload directory {root} does not exist", {"payload": str(root)})
    problems = []
    if not _agents(root):
        problems.append("claude-agents holds no agent (*.md other than README.md)")
    if not _skill_dirs(root):
        problems.append("claude-skills holds no skill directory with a SKILL.md")
    for entry in SHARED_ENTRIES:
        if not os.path.lexists(root / "cfab" / entry):
            problems.append(f"cfab/{entry} is missing")
    if not root.joinpath(*BOOKKEEPING_MAIN).is_file():
        problems.append("factory_bookkeeping/__main__.py is missing from cfab/templates/factory")
    if problems:
        origin = "--payload directory" if explicit else "the CLI package's payload"
        raise PayloadError(code, f"{origin} {root} cannot be deployed: " + "; ".join(problems),
                           {"payload": str(root), "problems": problems})


def _agents(root: Path) -> list[Path]:
    agents = root / "claude-agents"
    if not agents.is_dir():
        return []
    return sorted(p for p in agents.iterdir() if p.is_file() and p.suffix == ".md" and p.name != "README.md")


def _skill_dirs(root: Path) -> list[Path]:
    skills = root / "claude-skills"
    if not skills.is_dir():
        return []
    return sorted(p for p in skills.iterdir() if p.is_dir() and (p / "SKILL.md").is_file())


def enumerate_files(root: Path) -> Iterator[PayloadFile]:
    """What setup deploys, in a stable order: agents, then skill files, then shared files."""
    for path in _agents(root):
        yield PayloadFile(AGENT, f"claude-agents/{path.name}", path.name, path)
    for skill in _skill_dirs(root):
        for path in walk_files(skill):
            rel = path.relative_to(skill.parent).as_posix()
            yield PayloadFile(SKILL, f"claude-skills/{rel}", rel, path)
    scaffold = root / "cfab"
    shared = []
    for entry in MIRRORED_DIRS:
        if (scaffold / entry).is_dir():
            shared.extend(walk_files(scaffold / entry))
    if (scaffold / "CLAUDE.md").is_file():
        shared.append(scaffold / "CLAUDE.md")
    for path in sorted(shared):
        rel = path.relative_to(scaffold).as_posix()
        yield PayloadFile(SHARED, f"cfab/{rel}", rel, path)


def codex_sources(root: Path) -> list[Path]:
    codex = root / "codex"
    return walk_files(codex) if codex.is_dir() else []


def agy_sources(root: Path) -> list[Path]:
    agy = root / "agy"
    return walk_files(agy) if agy.is_dir() else []


def sessions_sources(root: Path) -> list[Path]:
    sessions = root / "sessions"
    return walk_files(sessions) if sessions.is_dir() else []


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 16), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _work_tree(path: Path) -> Optional[Path]:
    for candidate in (path, *path.parents):
        if (candidate / ".git").exists():
            return candidate
    return None


def _git(args: list[str], cwd: Path) -> Optional[str]:
    git = shutil.which("git")
    if git is None:
        return None
    try:
        proc = subprocess.run([git, *args], cwd=str(cwd), capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return None
    return proc.stdout if proc.returncode == 0 else None


def identity(root: Path) -> dict:
    """origin, commit, dirty, digest and file_count of a payload; the digest ignores caches."""
    files = list(enumerate_files(root))
    lines = [f"{f.payload_path}\0{sha256_file(f.path)}\n" for f in files]
    lines += [f"{p.relative_to(root).as_posix()}\0{sha256_file(p)}\n" for p in codex_sources(root)]
    lines += [f"{p.relative_to(root).as_posix()}\0{sha256_file(p)}\n" for p in agy_sources(root)]
    lines += [f"{p.relative_to(root).as_posix()}\0{sha256_file(p)}\n" for p in sessions_sources(root)]
    digest = hashlib.sha256("".join(sorted(lines)).encode("utf-8")).hexdigest()

    resolved = root.resolve()
    tree = _work_tree(resolved)
    commit = dirty = None
    if tree is not None:
        origin = "checkout"
        head = _git(["rev-parse", "HEAD"], tree)
        dirs = [str((root / d).resolve()) for d in PAYLOAD_DIRS if (root / d).exists()]
        status = _git(["status", "--porcelain", "--", *dirs], tree) if head else None
        if head is not None and status is not None:
            commit, dirty = head.strip(), bool(status.strip())
    else:
        origin = "package"
        try:
            build = json.loads((root / BUILD_FILE).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            build = {}
        if isinstance(build, dict):
            commit = build.get("commit") if isinstance(build.get("commit"), str) else None
            dirty = build.get("dirty") if isinstance(build.get("dirty"), bool) else None
    return {"origin": origin, "commit": commit, "dirty": dirty, "digest": digest, "file_count": len(files)}


def pipeline_version(root: Path) -> Optional[str]:
    """The PIPELINE_VERSION bookkeeping declares, read from its source without importing it."""
    import re

    try:
        text = root.joinpath(*BOOKKEEPING_MAIN).read_text(encoding="utf-8")
    except OSError:
        return None
    match = re.search(r"^PIPELINE_VERSION\s*=\s*['\"]([^'\"]+)['\"]", text, re.MULTILINE)
    return match.group(1) if match else None
