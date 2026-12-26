"""Machine-local cfab config: project roots, per-project path overrides and the exclusion list.

The file lives at ``$XDG_CONFIG_HOME/cfab/local.json`` (``~/.config`` when
unset), outside the store, so it is branch-independent and never shared.
Its location never depends on ``CFAB_DIR``.  The module stays free of
click/rich so the standalone search reader can import it.
"""

from __future__ import annotations

import json
import os
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

from .engine.transaction import advisory_lock
from .index_engine.exclusions import STARTER_EXCLUDED_NAMES, normalize_patterns
from .validation.errors import ValidationError

CONFIG_VERSION = 1


@dataclass(frozen=True)
class LocalConfig:
    """Loaded machine config; roots are kept as written (``~`` unexpanded)."""

    project_roots: list[str] = field(default_factory=list)
    overrides: dict[str, str] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    index_excludes: Optional[list[str]] = None


def config_path() -> Path:
    """Return the config file path, read from the environment on every call."""
    base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / "cfab" / "local.json"


def load() -> LocalConfig:
    """Load the config; a missing or bad file degrades to defaults and never raises."""
    path = config_path()
    if not path.exists():
        return LocalConfig()
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return LocalConfig(warnings=[f"{path}: unreadable or malformed ({exc}); using defaults"])
    if not isinstance(raw, dict):
        return LocalConfig(warnings=[f"{path}: top-level value is not a JSON object; using defaults"])

    warnings: list[str] = []
    roots = raw.get("project_roots", [])
    if not isinstance(roots, list) or not all(isinstance(r, str) for r in roots):
        warnings.append(f"{path}: project_roots must be a list of strings; ignoring it")
        roots = []
    overrides = raw.get("overrides", {})
    if not isinstance(overrides, dict) or not all(isinstance(v, str) for v in overrides.values()):
        warnings.append(f"{path}: overrides must map project ids to path strings; ignoring it")
        overrides = {}
    index_excludes = _load_index_excludes(raw, path, warnings)
    return LocalConfig(
        project_roots=list(roots),
        overrides=dict(overrides),
        warnings=warnings,
        index_excludes=index_excludes,
    )


def _load_index_excludes(raw: dict, path: Path, warnings: list[str]) -> Optional[list[str]]:
    if "index_excludes" not in raw:
        return None
    value = raw["index_excludes"]
    if not isinstance(value, list) or not all(isinstance(p, str) for p in value):
        warnings.append(f"{path}: index_excludes must be a list of strings; ignoring it")
        return None
    try:
        return normalize_patterns(value)
    except ValidationError as exc:
        warnings.append(f"{path}: index_excludes holds an invalid pattern ({exc.message}); ignoring it")
        return None


def effective_index_excludes(cfg: LocalConfig) -> tuple[list[str], str]:
    """The machine exclusion list and its source: the user's own, or the starter."""
    if cfg.index_excludes is not None:
        return list(cfg.index_excludes), "machine"
    return list(STARTER_EXCLUDED_NAMES), "starter"


def effective_roots(cfg: LocalConfig) -> list[Path]:
    """Return the roots ``~``-expanded in order; an empty list means the home directory."""
    return [Path(os.path.expanduser(r)) for r in cfg.project_roots] or [Path.home()]


def _write(path: Path, cfg: LocalConfig) -> None:
    payload = {
        "version": CONFIG_VERSION,
        "project_roots": list(cfg.project_roots),
        "overrides": dict(cfg.overrides),
    }
    if cfg.index_excludes is not None:
        payload["index_excludes"] = list(cfg.index_excludes)
    fd, tmp_name = tempfile.mkstemp(dir=str(path.parent), prefix=path.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, indent=2)
            fh.write("\n")
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_name, path)
    except BaseException:
        Path(tmp_name).unlink(missing_ok=True)
        raise


def save(cfg: LocalConfig) -> Path:
    """Atomically write *cfg* (warnings are not persisted) under the sidecar lock."""
    path = config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with advisory_lock(path):
        _write(path, cfg)
    return path


def update(mutate: Callable[[LocalConfig], LocalConfig]) -> LocalConfig:
    """Load, mutate and save under one lock hold so concurrent writers never lose an update.

    An exception from *mutate* aborts with nothing written, and an unchanged
    result leaves the file (and its formatting) untouched.
    """
    path = config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with advisory_lock(path):
        current = load()
        updated = mutate(current)
        if updated != current or not path.exists():
            _write(path, updated)
    return updated
