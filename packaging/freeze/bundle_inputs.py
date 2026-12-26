"""Inputs for cfab.spec, computed from the installed package so nothing is kept by hand.

Standard library only: the unit tests run on a host where PyInstaller is not installed.
"""

from __future__ import annotations

import ast
import os
import sys
from pathlib import Path
from typing import Iterable

PAYLOAD_DEST = "cfab_cli/payload"
BOOKKEEPING = "factory_bookkeeping"
CACHE_DIRS = ("__pycache__", ".pytest_cache")


def _is_cache(name: str) -> bool:
    return name in CACHE_DIRS or name.endswith(".pyc")


def payload_files(payload_root: Path) -> list[Path]:
    """Every file of the payload, Python sources included, with caches left out."""
    found = []
    for dirpath, dirnames, filenames in os.walk(payload_root, followlinks=True):
        dirnames[:] = sorted(d for d in dirnames if not _is_cache(d))
        found.extend(Path(dirpath) / name for name in sorted(filenames) if not _is_cache(name))
    return found


def payload_datas(payload_root: Path, dest: str = PAYLOAD_DEST) -> list[tuple[str, str]]:
    """PyInstaller (source file, destination folder) pairs placing the payload as plain data."""
    root = Path(payload_root)
    datas = []
    for path in payload_files(root):
        parent = path.parent.relative_to(root).as_posix()
        datas.append((str(path), dest if parent == "." else f"{dest}/{parent}"))
    return datas


def payload_sources(payload_root: Path) -> list[Path]:
    """The payload Python the frozen CLI runs in its own interpreter: bookkeeping and the client adapters."""
    root = Path(payload_root)
    bookkeeping = root / "cfab" / "templates" / "factory" / BOOKKEEPING
    sources = [p for p in payload_files(bookkeeping) if p.suffix == ".py"] if bookkeeping.is_dir() else []
    for name in ("codex", "agy"):
        adapter = root / name / "deploy.py"
        if adapter.is_file():
            sources.append(adapter)
    return sources


def _imported_names(tree: ast.AST) -> Iterable[str]:
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            yield from (alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            yield node.module


def hidden_imports(sources: Iterable[Path]) -> list[str]:
    """tomllib plus every standard-library module the sources import anywhere, sorted and unique."""
    names = {"tomllib"}
    for source in sources:
        tree = ast.parse(Path(source).read_text(encoding="utf-8"), filename=str(source))
        for name in _imported_names(tree):
            top = name.split(".", 1)[0]
            if top != BOOKKEEPING and top in sys.stdlib_module_names:
                names.add(name)
    return sorted(names)
