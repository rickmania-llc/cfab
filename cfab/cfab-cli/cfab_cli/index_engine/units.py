"""Unit forming: a static, bottom-up partition of a plan into groups one worker maps."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

DEFAULT_UNIT_MAX_DIRS = 12
DEFAULT_UNIT_MAX_FILES = 80


@dataclass(frozen=True)
class Unit:
    id: str
    roots: tuple[str, ...]
    members: tuple[str, ...]
    file_count: int


@dataclass
class _Group:
    roots: list[str]
    members: list[str]
    files: int

    def fits_with(self, other: "_Group", max_dirs: int, max_files: int) -> bool:
        return (
            len(self.members) + len(other.members) <= max_dirs
            and self.files + other.files <= max_files
        )

    def absorb(self, other: "_Group", as_sibling: bool = False) -> None:
        if as_sibling:
            self.roots.extend(other.roots)
        self.members.extend(other.members)
        self.files += other.files


def _depth(path: str) -> int:
    return 0 if path == "." else path.count("/") + 1


def _seal(group: _Group) -> Unit:
    roots = tuple(sorted(group.roots))
    return Unit(id=roots[0], roots=roots, members=tuple(sorted(group.members)), file_count=group.files)


def form_units(plan, max_dirs: int, max_files: int) -> list[Unit]:
    """Partition every plan directory into units, ordered by id; a pure function of its inputs."""
    directories = plan.directories
    open_groups: dict[str, _Group] = {}
    sealed: list[Unit] = []
    for directory in sorted(directories, key=lambda d: (-_depth(d), d)):
        node = directories[directory]
        group = _Group(roots=[directory], members=[directory], files=len(node.files))
        aside: list[_Group] = []
        for child in sorted(node.children):
            child_group = open_groups.pop(child)
            if group.fits_with(child_group, max_dirs, max_files):
                group.absorb(child_group)
            else:
                aside.append(child_group)
        bundle: _Group | None = None
        for child_group in aside:
            if bundle is not None and bundle.fits_with(child_group, max_dirs, max_files):
                bundle.absorb(child_group, as_sibling=True)
                continue
            if bundle is not None:
                sealed.append(_seal(bundle))
            bundle = _Group(list(child_group.roots), list(child_group.members), child_group.files)
        if bundle is not None:
            sealed.append(_seal(bundle))
        open_groups[directory] = group
    sealed.extend(_seal(g) for g in open_groups.values())
    return sorted(sealed, key=lambda u: u.id)


def remaining(unit: Unit, documented: set[str] | frozenset[str]) -> list[str]:
    """Members without a node, deepest first, so every directory follows its children."""
    return sorted((m for m in unit.members if m not in documented), key=lambda d: (-_depth(d), d))


def is_done(unit: Unit, documented: set[str] | frozenset[str]) -> bool:
    return all(m in documented for m in unit.members)


def waiting_on(unit: Unit, plan, documented: set[str] | frozenset[str]) -> list[str]:
    """Undocumented plan children, outside the unit, of its members."""
    members = set(unit.members)
    waiting = {
        child
        for member in unit.members
        for child in plan.directories[member].children
        if child not in members and child not in documented
    }
    return sorted(waiting)


def is_ready(unit: Unit, plan, documented: set[str] | frozenset[str]) -> bool:
    return not is_done(unit, documented) and not waiting_on(unit, plan, documented)


def child_nodes(unit: Unit, plan, documented: set[str] | frozenset[str]) -> list[str]:
    """Documented plan children of the remaining directories that do not remain themselves."""
    left = set(remaining(unit, documented))
    found = {
        child
        for directory in left
        for child in plan.directories[directory].children
        if child in documented and child not in left
    }
    return sorted(found)


def ready_units(units: Iterable[Unit], plan, documented: set[str] | frozenset[str]) -> list[Unit]:
    return sorted((u for u in units if is_ready(u, plan, documented)), key=lambda u: u.id)
