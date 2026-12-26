"""The sessions component: the hook plugins, written from the payload's templates for one account."""

from __future__ import annotations

import json
import shlex
from pathlib import Path
from typing import NamedTuple

TEMPLATES = "hooks"

# Template folder and file: where it goes below the plugin's own folder.
CLAUDE_FILES = {"plugin.json": ".claude-plugin/plugin.json", "hooks.json": "hooks/hooks.json"}
AGY_FILES = {"plugin.json": "plugin.json", "hooks.json": "hooks.json", "hook": "hook"}
CLAUDE = ("claude", "cfab-hooks", CLAUDE_FILES)
AGY = (("agy", "cfab-hooks", AGY_FILES), ("agy-fallback", "cfab-hooks-fallback", AGY_FILES))


class HookFile(NamedTuple):
    template: str
    dest: Path
    content: bytes
    executable: bool


def _filled(text: str, name: str, interpreter: str, runtime: str) -> bytes:
    """Fill in the two paths, quoted for the kind of file they stand in."""
    def quoted(value: str) -> str:
        return json.dumps(value)[1:-1] if name.endswith(".json") else shlex.quote(value)

    return text.replace("@INTERPRETER@", quoted(interpreter)).replace("@RUNTIME@", quoted(runtime)).encode("utf-8")


def hook_files(source: Path, claude_dir: Path, gemini_config: Path, interpreter: str, runtime: Path,
               with_agy: bool = True) -> list[HookFile]:
    """Every file of the hook plugins, with its content for this interpreter and this runtime directory."""
    found = []
    for folder, plugin, files in (CLAUDE, *(AGY if with_agy else ())):
        root = claude_dir / "skills" / plugin if folder == "claude" else gemini_config / "plugins" / plugin
        for name, target in files.items():
            template = source / TEMPLATES / folder / name
            found.append(HookFile(f"{TEMPLATES}/{folder}/{name}", root / target,
                                  _filled(template.read_text(encoding="utf-8"), name, interpreter, str(runtime)),
                                  executable=name == "hook"))
    return found
