"""Where session files are kept, and the rule that they are private to the user."""

from __future__ import annotations

import os
import secrets
import stat
from dataclasses import dataclass
from typing import Mapping, Optional

# The system's per-user runtime directories; one name, so a test can put another root here.
SYSTEM_RUNTIME_ROOT = "/run/user"
SOCKET_PATH_LIMIT = 107


class NotPrivate(Exception):
    """A session directory that is a link, someone else's or open to others."""

    def __init__(self, path: str, fault: str) -> None:
        super().__init__(f"{path} {fault}")
        self.path = path
        self.fault = fault


class CannotStart(Exception):
    """A reason no helper can run here."""


@dataclass(frozen=True)
class Places:
    """The directories one environment points at."""

    data: str
    state: str
    runtime: str
    config: str

    @property
    def records(self) -> str:
        return os.path.join(self.state, "records")

    @property
    def agents(self) -> str:
        return os.path.join(self.state, "agents")

    @property
    def log(self) -> str:
        return os.path.join(self.state, "helper.log")

    @property
    def live(self) -> str:
        return os.path.join(self.runtime, "live")

    @property
    def procs(self) -> str:
        return os.path.join(self.runtime, "procs")

    @property
    def claims(self) -> str:
        return os.path.join(self.runtime, "claims")

    @property
    def settings(self) -> str:
        return os.path.join(self.config, "sessions.json")

    @property
    def off(self) -> str:
        return os.path.join(self.config, "sessions.off")

    def socket(self, session_id: str) -> str:
        return os.path.join(self.runtime, session_id + ".sock")


def home(environ: Mapping[str, str]) -> str:
    return environ.get("HOME") or os.path.expanduser("~")


def _xdg(environ: Mapping[str, str], name: str, default: str) -> str:
    return environ.get(name) or os.path.join(home(environ), default)


def _is_private_dir(path: str) -> bool:
    try:
        found = os.stat(path)
    except OSError:
        return False
    return stat.S_ISDIR(found.st_mode) and found.st_uid == os.getuid() and stat.S_IMODE(found.st_mode) == 0o700


def resolve(environ: Optional[Mapping[str, str]] = None) -> Places:
    """The places *environ* names, falling back when its runtime directory is not a private one."""
    env = os.environ if environ is None else environ
    state = os.path.join(_xdg(env, "XDG_STATE_HOME", ".local/state"), "cfab", "sessions")
    candidates = (env.get("XDG_RUNTIME_DIR") or "", os.path.join(SYSTEM_RUNTIME_ROOT, str(os.getuid())))
    root = next((path for path in candidates if path and _is_private_dir(path)), None)
    return Places(
        data=os.path.join(_xdg(env, "XDG_DATA_HOME", ".local/share"), "cfab", "sessions"),
        state=state,
        runtime=os.path.join(root, "cfab", "sessions") if root else os.path.join(state, "live"),
        config=os.path.join(_xdg(env, "XDG_CONFIG_HOME", ".config"), "cfab"),
    )


def store_path(environ: Optional[Mapping[str, str]] = None) -> str:
    """The configured store, made absolute and never resolved: it is a link that follows the branch."""
    env = os.environ if environ is None else environ
    configured = env.get("CFAB_DIR")
    if not configured:
        return os.path.join(home(env), ".cfab")
    if configured == "~" or configured.startswith("~/"):
        configured = home(env) + configured[1:]
    return os.path.abspath(configured)


def privacy_fault(path: str) -> Optional[str]:
    """What is wrong with an existing session directory, or None for a private or a missing one."""
    try:
        found = os.lstat(path)
    except FileNotFoundError:
        return None
    except OSError as exc:
        return f"cannot be read ({exc.strerror})"
    if stat.S_ISLNK(found.st_mode):
        return "is a symbolic link"
    if not stat.S_ISDIR(found.st_mode):
        return "is not a directory"
    if found.st_uid != os.getuid():
        return "belongs to another user"
    if stat.S_IMODE(found.st_mode) & 0o077:
        return "is open to other users"
    return None


def make_private(path: str) -> str:
    """Create *path* as a private directory, or refuse one that is there and is not."""
    fault = privacy_fault(path)
    if fault:
        raise NotPrivate(path, fault)
    if not os.path.isdir(path):
        os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
        try:
            os.mkdir(path, 0o700)
        except FileExistsError:
            fault = privacy_fault(path)
            if fault:
                raise NotPrivate(path, fault) from None
    return path


def prepare(places: Places) -> None:
    """Make the state and runtime directories ready; both are checked before either is written in."""
    for path in (places.state, places.runtime):
        fault = privacy_fault(path)
        if fault:
            raise NotPrivate(path, fault)
    for path in (places.state, places.records, places.agents, places.runtime, places.live, places.procs,
                 places.claims):
        make_private(path)


def unusable(places: Places) -> Optional[str]:
    """Prepare the directories and say why they cannot be used, for callers that must not fail."""
    try:
        prepare(places)
    except (NotPrivate, OSError) as exc:
        return str(exc)
    return None


def check_socket_path(path: str) -> str:
    length = len(os.fsencode(path))
    if length > SOCKET_PATH_LIMIT:
        raise CannotStart(f"the socket's path is {length} bytes long, and the system allows {SOCKET_PATH_LIMIT}")
    return path


def write_private(path: str, content: bytes) -> None:
    """Swap *content* in by a rename; a failure leaves the old file and no temporary one."""
    temporary = temporary_file(path, content)
    try:
        os.rename(temporary, path)
    except OSError:
        os.unlink(temporary)
        raise


def temporary_file(path: str, content: bytes) -> str:
    """A private file with *content* beside *path*, under a name no reader takes for a finished file."""
    folder, name = os.path.split(path)
    temporary = os.path.join(folder, f".{name}.{secrets.token_hex(6)}")
    handle = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    try:
        with os.fdopen(handle, "wb") as out:
            out.write(content)
    except OSError:
        os.unlink(temporary)
        raise
    return temporary
