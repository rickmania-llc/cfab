"""The account roots one setup run acts on, read from the environment when the run starts."""

from __future__ import annotations

import os
import shutil
from dataclasses import dataclass
from pathlib import Path

PREREQUISITES = ("claude", "codex", "agy", "git", "python3")


@dataclass(frozen=True)
class Roots:
    home: Path
    store_path: Path
    layout: object
    claude_dir: Path
    codex_skills: Path
    codex_home: Path
    gemini_config: Path
    sessions_dir: Path

    @property
    def branches_root(self) -> Path:
        return self.layout.branches_root

    @property
    def shared_dir(self) -> Path:
        return self.layout.shared_dir

    @property
    def setup_dir(self) -> Path:
        return self.layout.setup_dir

    def allowed(self) -> tuple[Path, ...]:
        """The only directories setup ever writes, removes or backs up under."""
        return (self.branches_root, self.claude_dir / "agents", self.claude_dir / "skills",
                self.codex_skills, self.codex_home, self.gemini_config, self.sessions_dir)


def _absolute(value: str) -> Path:
    return Path(os.path.abspath(os.path.expanduser(value)))


def resolve_roots(environ=None) -> Roots:
    """Resolve the roots from HOME, CFAB_DIR, CODEX_HOME, GEMINI_CONFIG_DIR and XDG_DATA_HOME as they are now."""
    from ..branchlib.layout import resolve_layout
    from ..sessionlib import places

    env = os.environ if environ is None else environ
    home = _absolute(env.get("HOME") or os.path.expanduser("~"))
    store = _absolute(env.get("CFAB_DIR") or str(home / ".cfab"))
    codex_home = _absolute(env.get("CODEX_HOME") or str(home / ".codex"))
    gemini_config = _absolute(env.get("GEMINI_CONFIG_DIR") or str(home / ".gemini" / "config"))
    return Roots(
        home=home,
        store_path=store,
        layout=resolve_layout(store),
        claude_dir=home / ".claude",
        codex_skills=home / ".agents" / "skills",
        codex_home=codex_home,
        gemini_config=gemini_config,
        sessions_dir=_absolute(places.resolve({**env, "HOME": str(home)}).data),
    )


def find_tool(name: str) -> str | None:
    """An executable of that name on PATH; it is looked up, never run."""
    return shutil.which(name)


def prerequisites() -> dict[str, dict]:
    found = {}
    for name in PREREQUISITES:
        path = find_tool(name)
        found[name] = {"present": path is not None, "path": path}
    return found
