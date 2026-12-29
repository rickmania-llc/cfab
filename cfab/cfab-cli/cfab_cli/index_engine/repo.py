"""Read-only git access for the index engine: the only place it starts a process."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

from ..validation.errors import PreconditionError

GIT_TIMEOUT_SECONDS = 30
STDERR_LIMIT = 500


def _spawn(argv: list[str], **kwargs) -> subprocess.CompletedProcess:
    return subprocess.run(argv, **kwargs)


def _git_failed(message: str, stderr: str = "") -> PreconditionError:
    return PreconditionError(
        message, details={"reason": "git_failed", "stderr": stderr[:STDERR_LIMIT]}
    )


def run_git(project_dir: Path, args: list[str], ok_codes: tuple[int, ...] = (0,)) -> subprocess.CompletedProcess:
    """Run ``git -C <dir> <args>`` and return its result as bytes."""
    env = dict(os.environ)
    env["GIT_OPTIONAL_LOCKS"] = "0"
    argv = ["git", "-C", str(project_dir), *args]
    try:
        completed = _spawn(
            argv, capture_output=True, timeout=GIT_TIMEOUT_SECONDS, env=env, shell=False
        )
    except FileNotFoundError as exc:
        raise _git_failed(f"git is not available: {exc}") from exc
    except subprocess.TimeoutExpired as exc:
        raise _git_failed(f"git {' '.join(args)} timed out after {GIT_TIMEOUT_SECONDS}s") from exc
    except OSError as exc:
        raise _git_failed(f"git could not be started: {exc}") from exc
    if completed.returncode not in ok_codes:
        stderr = completed.stderr
        if isinstance(stderr, bytes):
            stderr = stderr.decode("utf-8", errors="replace")
        raise _git_failed(
            f"git {' '.join(args)} exited {completed.returncode}", stderr or ""
        )
    return completed


def _stdout(completed: subprocess.CompletedProcess) -> str:
    out = completed.stdout
    if isinstance(out, bytes):
        out = out.decode("utf-8", errors="replace")
    return (out or "").strip()


def is_work_tree(project_dir: Path) -> bool:
    completed = run_git(project_dir, ["rev-parse", "--is-inside-work-tree"], ok_codes=(0, 128))
    return completed.returncode == 0 and _stdout(completed) == "true"


def head_commit(project_dir: Path) -> str | None:
    """Full sha of ``HEAD``, or None when the repository has no commit yet."""
    completed = run_git(project_dir, ["rev-parse", "--verify", "--quiet", "HEAD^{commit}"], ok_codes=(0, 1))
    return _stdout(completed) or None if completed.returncode == 0 else None


def commit_exists(project_dir: Path, sha: str) -> bool:
    if not isinstance(sha, str) or not sha or sha.startswith("-") or "\x00" in sha:
        return False
    completed = run_git(
        project_dir, ["rev-parse", "--verify", "--quiet", "--end-of-options", f"{sha}^{{commit}}"], ok_codes=(0, 1, 128)
    )
    return completed.returncode == 0


def branch_name(project_dir: Path) -> str:
    """The current branch, or ``HEAD`` when detached or without a commit."""
    completed = run_git(project_dir, ["rev-parse", "--abbrev-ref", "HEAD"], ok_codes=(0, 128))
    if completed.returncode != 0:
        return "HEAD"
    return _stdout(completed) or "HEAD"


def is_ancestor(project_dir: Path, older: str, newer: str) -> bool:
    if (
        not isinstance(older, str) or not older or older.startswith("-") or "\x00" in older
        or not isinstance(newer, str) or not newer or newer.startswith("-") or "\x00" in newer
    ):
        return False
    completed = run_git(
        project_dir, ["merge-base", "--is-ancestor", "--end-of-options", older, newer], ok_codes=(0, 1)
    )
    return completed.returncode == 0


def parse_ls_tree(data: bytes) -> list[tuple[str, str]]:
    """Parse ``ls-tree -r -z`` output into ``(mode, path)``; paths that are not UTF-8 are skipped."""
    entries: list[tuple[str, str]] = []
    for record in data.split(b"\0"):
        if not record:
            continue
        meta, sep, raw_path = record.partition(b"\t")
        if not sep:
            continue
        fields = meta.split(b" ")
        if not fields or not fields[0]:
            continue
        try:
            path = raw_path.decode("utf-8")
            mode = fields[0].decode("ascii")
        except UnicodeDecodeError:
            continue
        entries.append((mode, path))
    return entries


def ls_tree(project_dir: Path, commit: str) -> list[tuple[str, str]]:
    """Tracked entries of *commit*, relative to *project_dir* when it is a subdirectory."""
    if not isinstance(commit, str) or not commit or commit.startswith("-") or "\x00" in commit:
        return []
    completed = run_git(project_dir, ["ls-tree", "-r", "-z", "--end-of-options", commit])
    out = completed.stdout
    if isinstance(out, str):
        out = out.encode("utf-8")
    return parse_ls_tree(out or b"")
