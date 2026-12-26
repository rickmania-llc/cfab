"""One module per agent. A new agent needs its module here and nothing else."""

from __future__ import annotations

import pkgutil
from importlib import import_module
from typing import Optional

from ._base import Adapter

__all__ = ["Adapter", "all_adapters", "by_name", "by_program", "of_process"]


def _load() -> dict[str, Adapter]:
    # A frozen program may not be able to list its own folder; the two known agents are then named.
    names = sorted(each.name for each in pkgutil.iter_modules(__path__) if not each.name.startswith("_"))
    modules = (import_module(f".{name}", __name__) for name in names or ("agy", "claude"))
    return {module.adapter.name: module.adapter for module in modules}


_ADAPTERS = _load()


def all_adapters() -> list[Adapter]:
    return list(_ADAPTERS.values())


def by_name(name: object) -> Optional[Adapter]:
    return _ADAPTERS.get(name) if isinstance(name, str) else None


def by_program(program: str) -> Optional[Adapter]:
    return next((each for each in _ADAPTERS.values() if each.program == program), None)


def of_process(pid: int) -> Optional[Adapter]:
    return next((each for each in _ADAPTERS.values() if each.is_agent(pid)), None)
