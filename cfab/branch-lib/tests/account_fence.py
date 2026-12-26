"""Keep a pytest process away from the real home, store and agent-client directories.

Loaded by path from both pytest suites (the CLI's and the branch library's),
standard library only. ``install()`` runs once per process: it records the
launching locations, registers an audit hook that refuses file-system calls
under them, and redirects the process environment to a throwaway home.
"""

from __future__ import annotations

import contextlib
import os
import pwd
import site
import sys
import tempfile
import threading
from pathlib import Path
from typing import Iterable, Iterator, Mapping, Optional

HOME_NAMES = (".cfab", ".cfab-branches", ".claude", ".agents", ".codex", ".gemini", ".bashrc", ".zshrc",
              ".config/cfab", ".local/share/cfab/sessions", ".local/state/cfab")
SCRUBBED_VARS = ("CFAB_DIR", "CODEX_HOME", "CLAUDE_CONFIG_DIR")
SESSION_VARS = ("CFAB_SESSION_ID", "CFAB_SESSIONS", "GEMINI_CONFIG_DIR")
AGENT_PREFIXES = ("CLAUDE", "ANTIGRAVITY")
DROPPED_MODULE_PREFIXES = ("cfab_cli", "cfab_branch")

# The repository the tests run from: <repo>/cfab/branch-lib/tests/account_fence.py.
REPO_ROOT = Path(os.path.abspath(__file__)).parents[3]

# Audit events whose leading string arguments are file-system paths.
_PATH_EVENTS: dict[str, int] = {
    "open": 1,
    "os.listdir": 1,
    "os.scandir": 1,
    "os.mkdir": 1,
    "os.rmdir": 1,
    "os.remove": 1,
    "os.chmod": 1,
    "os.chown": 1,
    "os.utime": 1,
    "os.truncate": 1,
    "os.chflags": 1,
    "os.setxattr": 1,
    "os.removexattr": 1,
    "os.mkfifo": 1,
    "os.mknod": 1,
    "os.fwalk": 1,
    "os.rename": 2,
    "os.replace": 2,
    "os.link": 2,
    "shutil.copyfile": 2,
    "shutil.copymode": 2,
    "shutil.copystat": 2,
    "shutil.copytree": 2,
    "shutil.move": 2,
    "shutil.rmtree": 1,
    "shutil.chown": 1,
    "shutil.unpack_archive": 2,
    "sqlite3.connect": 1,
}


def session_variables(environ: Mapping[str, str]) -> list[str]:
    """The names in *environ* that say which agent session a process runs in."""
    return [name for name in environ if name in SESSION_VARS or name.startswith(AGENT_PREFIXES)]


class FenceViolation(PermissionError):
    """A test reached a path under a protected root."""


def _text(value: object) -> Optional[str]:
    if isinstance(value, (str, bytes, os.PathLike)):
        try:
            return os.fsdecode(value)
        except TypeError:
            return None
    return None


def _under(path: str, root: str) -> bool:
    return path == root or path.startswith(root.rstrip(os.sep) + os.sep)


def _forms(path: str) -> tuple[str, ...]:
    written = os.path.abspath(os.path.expanduser(path))
    resolved = os.path.realpath(written)
    return (written,) if resolved == written else (written, resolved)


class AccountFence:
    """The protected roots of one recorded launching environment, and the audit check over them."""

    def __init__(self, recorded: Mapping[str, Optional[str]], exempt: Iterable[str] = ()) -> None:
        self.recorded = dict(recorded)
        self._roots: list[str] = []
        self._exempt: list[str] = []
        self._probe_roots: set[str] = set()
        self.violations: list[str] = []
        self._local = threading.local()
        homes = {h for h in (self.recorded.get("home_env"), self.recorded.get("home_pwd")) if h}
        for home in sorted(homes):
            for name in HOME_NAMES:
                self.protect(os.path.join(home, name))
        if self.recorded.get("uid") is not None:
            self.protect(f"/run/user/{self.recorded['uid']}/cfab")
        store = self.recorded.get("CFAB_DIR")
        if store:
            self.protect(store)
            self.protect(os.path.abspath(os.path.expanduser(store)).rstrip(os.sep) + "-branches")
        for key in ("CODEX_HOME", "CLAUDE_CONFIG_DIR"):
            if self.recorded.get(key):
                self.protect(self.recorded[key])
        for path in exempt:
            self.exempt(path)

    @classmethod
    def from_environment(cls, environ: Mapping[str, str] = os.environ,
                         pwd_home: Optional[str] = None, uid: Optional[int] = None) -> "AccountFence":
        """Record the launching locations from an environment, before anything redirects them."""
        if pwd_home is None:
            try:
                pwd_home = pwd.getpwuid(os.getuid()).pw_dir
            except KeyError:
                pwd_home = None
        recorded = {
            "home_env": environ.get("HOME"),
            "home_pwd": pwd_home,
            "CFAB_DIR": environ.get("CFAB_DIR") or None,
            "CODEX_HOME": environ.get("CODEX_HOME") or None,
            "CLAUDE_CONFIG_DIR": environ.get("CLAUDE_CONFIG_DIR") or None,
            "user_base": site.getuserbase(),
            "uid": str(os.getuid() if uid is None else uid),
        }
        return cls(recorded, exempt=[str(REPO_ROOT)])

    @property
    def protected_roots(self) -> list[str]:
        return list(self._roots)

    @property
    def exempt_roots(self) -> list[str]:
        return list(self._exempt)

    def protect(self, path: str) -> None:
        for form in _forms(path):
            if form not in self._roots:
                self._roots.append(form)

    def unprotect(self, path: str) -> None:
        for form in _forms(path):
            if form in self._roots:
                self._roots.remove(form)

    def exempt(self, path: str) -> None:
        for form in _forms(path):
            if form not in self._exempt:
                self._exempt.append(form)

    def unexempt(self, path: str) -> None:
        for form in _forms(path):
            if form in self._exempt:
                self._exempt.remove(form)

    def blocked_root(self, path: str) -> Optional[str]:
        """Return the protected root *path* falls under, or None when it is free or exempt."""
        written = os.path.abspath(path)
        hit = next((r for r in self._roots if _under(written, r)), None)
        resolved = os.path.realpath(written)
        if hit is None:
            hit = next((r for r in self._roots if _under(resolved, r)), None)
            if hit is None:
                return None
        if any(_under(resolved, e) for e in self._exempt):
            return None
        return hit

    def check(self, event: str, args: tuple) -> None:
        count = _PATH_EVENTS.get(event)
        if count is None or getattr(self._local, "busy", False):
            return
        self._local.busy = True
        try:
            paths = [_text(a) for a in args[:count]]
            if event == "sqlite3.connect":
                paths = [_sqlite_path(paths[0])]
            for path in paths:
                if not path:
                    continue
                root = self.blocked_root(path)
                if root is not None:
                    if root not in self._probe_roots:
                        self.violations.append(os.path.abspath(path))
                    raise FenceViolation(13, f"account fence: {event} under protected root {root}",
                                         os.path.abspath(path))
        finally:
            self._local.busy = False

    def check_symlink(self, args: tuple) -> None:
        src, dst = _text(args[0]), _text(args[1])
        if not src or not dst:
            return
        target = src if os.path.isabs(src) else os.path.join(os.path.dirname(os.path.abspath(dst)), src)
        self.check("os.link", (target, dst))

    def take_violations(self) -> list[str]:
        """Return the recorded violations and clear the list, so the next test starts clean."""
        found, self.violations[:] = list(self.violations), []
        return found

    def teardown_check(self) -> None:
        found = self.take_violations()
        if found:
            import pytest

            pytest.fail("account fence: the test reached protected paths: " + ", ".join(found),
                        pytrace=False)

    @contextlib.contextmanager
    def stand_in(self, root: Path, exempt: Iterable[Path] = ()) -> Iterator[Path]:
        """Protect a stand-in directory for a probe; the denials it expects are not violations."""
        exempt = list(exempt)
        forms = _forms(str(root))
        self.protect(str(root))
        self._probe_roots.update(forms)
        for path in exempt:
            self.exempt(str(path))
        try:
            yield root
        finally:
            for path in exempt:
                self.unexempt(str(path))
            self._probe_roots.difference_update(forms)
            self.unprotect(str(root))


def _sqlite_path(database: Optional[str]) -> Optional[str]:
    if not database or database == ":memory:":
        return None
    if database.startswith("file:"):
        database = database[5:].split("?", 1)[0]
        if not database or database == ":memory:":
            return None
    return database


_FENCE: Optional[AccountFence] = None


def _hook(event: str, args: tuple) -> None:
    fence = _FENCE
    if fence is None:
        return
    if event == "os.symlink":
        fence.check_symlink(args)
    else:
        fence.check(event, args)


def redirect_process(fence: AccountFence) -> str:
    """Point this process, and every child it starts, at a new throwaway home."""
    home = tempfile.mkdtemp(prefix="cfab-test-home-")
    os.environ["HOME"] = home
    for key in (*SCRUBBED_VARS, *session_variables(os.environ)):
        os.environ.pop(key, None)
    os.environ["CFAB_SESSIONS_RECORD"] = "off"
    if fence.recorded.get("user_base"):
        os.environ["PYTHONUSERBASE"] = fence.recorded["user_base"]
    _prune_import_path(fence)
    for name in list(sys.modules):
        if name.startswith(DROPPED_MODULE_PREFIXES):
            del sys.modules[name]
    return home


def _prune_import_path(fence: AccountFence) -> None:
    """Drop import-path entries under a protected root, so the import system never lists them."""
    sys.path[:] = [p for p in sys.path if not p or fence.blocked_root(p) is None]
    raw = os.environ.get("PYTHONPATH")
    if raw is not None:
        kept = [p for p in raw.split(os.pathsep) if p and fence.blocked_root(p) is None]
        if kept:
            os.environ["PYTHONPATH"] = os.pathsep.join(kept)
        else:
            os.environ.pop("PYTHONPATH", None)


def install() -> AccountFence:
    """Record, fence and redirect, once per process; later calls return the same fence."""
    global _FENCE
    if _FENCE is not None:
        return _FENCE
    fence = AccountFence.from_environment()
    _FENCE = fence
    sys.addaudithook(_hook)
    fence.throwaway_home = redirect_process(fence)
    return fence


def current() -> Optional[AccountFence]:
    return _FENCE


def _fail_on_violations() -> None:
    fence = _FENCE
    if fence is not None:
        fence.teardown_check()


try:
    import pytest as _pytest
except ImportError:  # pragma: no cover - the fence is only loaded by pytest suites
    _pytest = None

if _pytest is not None:
    @_pytest.hookimpl(wrapper=True)
    def pytest_runtest_call(item):
        """Fail the test itself when its body reached a protected path, even if it swallowed the error."""
        try:
            return (yield)
        finally:
            _fail_on_violations()
