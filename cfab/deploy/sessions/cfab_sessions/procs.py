"""Facts about processes. Everything that only Linux offers stands in this module."""

from __future__ import annotations

import os
import socket
import struct
from typing import Iterator, Mapping, NamedTuple, Optional

PROC = "/proc"
MAX_ANCESTORS = 64


class Stat(NamedTuple):
    parent: int
    state: str
    start: int
    group: int
    session: int
    foreground: int


def _read(path: str) -> Optional[bytes]:
    try:
        with open(path, "rb") as handle:
            return handle.read()
    except OSError:
        return None


def read_stat(pid: int) -> Optional[Stat]:
    """One process's facts; its name may hold spaces and brackets, so fields count from the last one."""
    raw = _read(f"{PROC}/{pid}/stat")
    if raw is None or b")" not in raw:
        return None
    fields = raw[raw.rindex(b")") + 1:].split()
    try:
        return Stat(parent=int(fields[1]), state=fields[0].decode(), start=int(fields[19]), group=int(fields[2]),
                    session=int(fields[3]), foreground=int(fields[5]))
    except (IndexError, ValueError):
        return None


def boot_id() -> str:
    raw = _read(f"{PROC}/sys/kernel/random/boot_id")
    return raw.decode("ascii", "replace").strip() if raw else ""


def start_time(pid: int) -> Optional[int]:
    found = read_stat(pid)
    return found.start if found else None


def parent(pid: int) -> Optional[int]:
    found = read_stat(pid)
    return found.parent if found else None


def identity(pid: int) -> Optional[dict]:
    """The three facts that name one process for good."""
    start = start_time(pid)
    return None if start is None else {"pid": pid, "start": start, "boot": boot_id()}


def alive(who: Optional[Mapping]) -> bool:
    """Whether that very process still runs. One that has ended and was not collected yet does not."""
    if not who or not isinstance(who.get("pid"), int) or who["pid"] <= 0:
        return False
    found = read_stat(who["pid"])
    return (found is not None and found.state not in ("Z", "X") and found.start == who.get("start")
            and who.get("boot") == boot_id())


def ancestors(pid: int) -> Iterator[int]:
    """The processes above *pid*, the nearest first, without *pid* itself."""
    for _ in range(MAX_ANCESTORS):
        above = parent(pid)
        if not above or above <= 1:
            return
        yield above
        pid = above


def argv(pid: int) -> list[str]:
    raw = _read(f"{PROC}/{pid}/cmdline")
    if not raw:
        return []
    return [os.fsdecode(part) for part in raw.rstrip(b"\0").split(b"\0")]


def program_name(pid: int) -> str:
    """The name of the file a process runs, or an empty string."""
    try:
        return os.path.basename(os.readlink(f"{PROC}/{pid}/exe"))
    except OSError:
        return ""


def folder(pid: int) -> Optional[str]:
    try:
        return os.readlink(f"{PROC}/{pid}/cwd")
    except OSError:
        return None


def environ(pid: Optional[int] = None) -> Optional[dict[str, str]]:
    """The environment a process was started with; Python may have added to its own since."""
    raw = _read(f"{PROC}/{pid or 'self'}/environ")
    if raw is None:
        return None
    pairs = (part.split(b"=", 1) for part in raw.split(b"\0") if b"=" in part)
    return {os.fsdecode(name): os.fsdecode(value) for name, value in pairs}


def peer_uid(connection: socket.socket) -> int:
    raw = connection.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i"))
    return struct.unpack("3i", raw)[1]
