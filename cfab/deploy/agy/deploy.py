#!/usr/bin/env python3
"""Render/install the Antigravity (agy) plugin adapter; invoked by cfab setup or deploy-cfab-agents.sh.

Only Antigravity-owned artifacts under <gemini_config>/plugins/cfab/ and
<gemini_config>/cfab/ are changed. The Claude sources remain authoritative.
No CFAB store or client config is rewritten. Python 3.10+; stdlib only.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import sys
import tempfile

DEPLOY = Path(__file__).resolve().parent.parent
NAME = re.compile(r"[a-z][a-z0-9-]*\Z")
PLUGIN_NAME = "cfab"
DEFAULT_PLUGIN_VERSION = "1.0.0"

BASE_TOOLS = (
    "read_file",
    "run_command",
    "manage_task",
    "schedule",
    "search_web",
    "send_message",
    "ask_question",
)
WRITE_TOOLS = ("write_file", "edit_file")
SUBAGENT_TOOLS = ("define_subagent", "invoke_subagent", "manage_subagents")

# Roles barred from direct file-edit tools on the worktree (reports/bookkeeping go via run_command).
NO_FILE_WRITE_AGENTS = frozenset({"factory-qc", "factory-contract-checker", "backlog-checker"})
# Roles that dispatch nested subagents (lenses, checkers, traceability, test checkers).
NESTED_SUBAGENT_AGENTS = frozenset({"factory-qc", "factory-triage", "factory-tester", "factory-fixer"})


def agent_tools(name: str) -> tuple[str, ...]:
    """Explicit tool list for a static Antigravity plugin agent (omitting tools defaults to read-only)."""
    tools = list(BASE_TOOLS)
    if name not in NO_FILE_WRITE_AGENTS:
        tools.extend(WRITE_TOOLS)
    if name in NESTED_SUBAGENT_AGENTS:
        tools.extend(SUBAGENT_TOOLS)
    return tuple(tools)


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _plugin_version() -> str:
    """Derive a semver version from repo VERSION (e.g. '1.0' -> '1.0.0') when present."""
    version_file = DEPLOY.parent.parent / "VERSION"
    try:
        raw = version_file.read_text(encoding="utf-8").strip()
    except OSError:
        return DEFAULT_PLUGIN_VERSION
    if re.fullmatch(r"\d+\.\d+\.\d+", raw):
        return raw
    if re.fullmatch(r"\d+\.\d+", raw):
        return f"{raw}.0"
    return DEFAULT_PLUGIN_VERSION


def frontmatter(path: Path) -> tuple[dict[str, str], str]:
    """Read the simple scalar YAML header used by our source skills and agents."""
    text = path.read_text(encoding="utf-8")
    if not text.startswith("---\n") or "\n---\n" not in text[4:]:
        raise ValueError(f"Missing frontmatter: {path}")
    header, body = text[4:].split("\n---\n", 1)
    fields: dict[str, str] = {}
    for key in ("name", "description", "disable-model-invocation"):
        match = re.search(rf"^{key}: (.+)$", header, re.M)
        if match:
            value = match[1].strip()
            if value.startswith('"'):
                value = json.loads(value)
            elif value.startswith("'") and value.endswith("'"):
                value = value[1:-1].replace("''", "'")
            elif value in ("|", ">", "|-", ">-"):
                raise ValueError(f"Use a scalar {key} in {path}")
            fields[key] = value
    if not NAME.fullmatch(fields.get("name", "")) or not fields.get("description"):
        raise ValueError(f"Invalid name/description in {path}")
    return fields, body.lstrip()


def expand(text: str, home: Path, gemini_config: Path, plugin_dir: Path) -> str:
    for key, value in (
        ("HOME", home),
        ("GEMINI_CONFIG", gemini_config),
        ("PLUGIN_DIR", plugin_dir),
    ):
        text = text.replace(f"@@{key}@@", str(value))
    return text


def translate(text: str, gemini_config: Path, plugin_dir: Path) -> str:
    """Translate Claude Code client mechanics to Antigravity (agy); preserve domain contracts."""
    text = re.sub(
        r"\*\*Important \(CFAB convention\):\*\*[^\n]+",
        "**CFAB convention:** planning/knowledge workers run sequentially and "
        "do not delegate further. Factory QC/triage/tester/fixer use their "
        "prescribed nested subagent reviews in parallel waves of at most 8.",
        text,
    )
    text = re.sub(
        r"Nested\s+sub-agents ARE supported \(Claude Code >= [^)]+\):",
        "Nested sub-agents ARE supported on Antigravity (`invoke_subagent` / `define_subagent`):",
        text,
    )
    text = re.sub(
        r"Nested\s+sub-agents\s+are\s+supported(?:\s+\(Claude Code >= [^)]+\))?;\s*"
        r"you\s+run\s+at\s+depth\s+1,\s+so\s+your\s.*?depth-5\s+limit\.",
        "Use bounded native Antigravity subagent waves (`invoke_subagent`) as described in the runtime conventions.",
        text,
        flags=re.S,
    )
    timeout_section = (
        "## Synchronous Execution\n\n"
        "Run each check via `run_command` with a real ten-minute deadline "
        "(`timeout --signal=TERM --kill-after=10s 600s ...`) and a high "
        "`WaitMsBeforeAsync` (e.g. `10000`) plus `NotificationTimeoutSeconds`. "
        "Never detach checks with `&` or `nohup`, and never poll in a shell loop. "
        "Record `crashed: timeout` if a command exits 124 (exceeds the cap) and "
        "continue without retrying.\n\n"
        "Where the phase prescribes nested reviews, run lens and checker tasks "
        "in parallel `invoke_subagent` waves of at most 8 and wait via reactive "
        "wakeup for each wave to finish before starting the next.\n\n"
    )
    text = re.sub(
        r"## Synchronous Execution\n.*?(?=\n## |\Z)",
        lambda _: timeout_section,
        text,
        flags=re.S,
    )
    foreground_section = (
        "## Foreground Test Execution\n\n"
        "Run each test command via `run_command` with a real ten-minute deadline "
        "(`timeout --signal=TERM --kill-after=10s 600s ...`) and a high "
        "`WaitMsBeforeAsync` (e.g. `10000`) plus `NotificationTimeoutSeconds`. "
        "Scope a long suite rather than detaching it. Never detach checks with "
        "`&` or `nohup`. Record `crashed: timeout` in the checkpoint's `Tests` "
        "bullet if a command exits 124 and continue without retrying.\n\n"
    )
    text = re.sub(
        r"## Foreground Test Execution\n.*?(?=\n## |\Z)",
        lambda _: foreground_section,
        text,
        flags=re.S,
    )
    text = re.sub(
        r"- You MUST NOT call the Bash tool with `run_in_background: true`\..*?"
        r"before\s+the next batch\.",
        "- Run each command to completion with a real ten-minute process timeout "
        "(`timeout --signal=TERM --kill-after=10s 600s ...`). Never detach checks; "
        "run lens and checker tasks in parallel `invoke_subagent` waves of at most "
        "8 and wait via reactive wakeup for each wave before the next.",
        text,
        flags=re.S,
    )
    text = text.replace(
        "Watch logs with `tail -f` in a background command (use `run_in_background: true`) "
        "and read updates with the Monitor or Read tool.",
        "Watch requested logs with `tail -f` using `run_command` with `IsDaemon: true`, "
        "inspect output with `manage_task(Action=\"status\")`, and stop it with `manage_task(Action=\"kill\")`.",
    )
    # Point factory phase prompts at the plugin's translated copies.
    for source in sorted((DEPLOY / "cfab/templates/factory/prompt_templates").glob("*.md")):
        text = text.replace(
            f"~/.cfab/templates/factory/prompt_templates/{source.name}",
            str(plugin_dir / "skills/cfab-factory/references/prompts" / source.name),
        )
    text = text.replace(
        "~/.cfab/factory/config.json",
        str(gemini_config / "cfab/factory-config.json"),
    )
    text = text.replace("--client claude-code", "--client agy")
    text = re.sub(r"^\s*--pid \$\$ \\\n", "", text, flags=re.M)
    text = text.replace(" --pid $$", "")
    text = text.replace(
        'PYTHONPATH="$HOME/.cfab/templates/factory"',
        'PYTHONPATH="${CFAB_DIR:-$HOME/.cfab}/templates/factory"',
    )
    text = re.sub(
        r"subagent_type:\s*general-purpose",
        "read-only subagent (`define_subagent` with `EnableWriteTools: false` or `TypeName: \"self\"`)",
        text,
    )
    for old, new in (
        ("the AskUserQuestion tool", "`ask_question`"),
        ("the Task tool", "`invoke_subagent`"),
        ("Task tool error", "`invoke_subagent` error"),
        ("Task responses", "subagent completion messages"),
        ("Agent-tool calls", "`invoke_subagent` calls"),
        ("the `Agent` tool", "`invoke_subagent`"),
        ("`Agent` —", "`invoke_subagent` —"),
        (
            "Claude Code's 1M context window lets the plan-writer handle dense single-RD plans cleanly",
            "Antigravity's large Gemini context window lets the plan-writer handle dense single-RD plans cleanly",
        ),
        ("Claude model slug", "Antigravity subagent model tier (`inherit`, `pro`, `flash`, or `flash_lite`)"),
        ("Claude sessions", "Antigravity sessions"),
        ("Claude Code", "Antigravity (`agy`)"),
    ):
        text = text.replace(old, new)
    return text


def render_agent(name: str, description: str, runtime: str, body: str) -> bytes:
    tool_lines = "".join(f"  - {tool}\n" for tool in agent_tools(name))
    header = (
        "---\n"
        f"name: {name}\n"
        f"description: {json.dumps(description, ensure_ascii=False)}\n"
        "subagent: true\n"
        "tools:\n"
        f"{tool_lines}"
        "skills:\n"
        "  - cfab\n"
        "---\n\n"
    )
    return (header + runtime.rstrip() + "\n\n" + body.lstrip()).encode("utf-8")


def render(home: Path, gemini_config: Path) -> dict[str, bytes]:
    plugin_dir = gemini_config / "plugins" / PLUGIN_NAME
    runtime = expand((DEPLOY / "agy/runtime.md").read_text(encoding="utf-8"), home, gemini_config, plugin_dir)
    outputs: dict[str, bytes] = {}

    skill_sources = sorted((DEPLOY / "claude-skills").glob("*/SKILL.md"))
    agent_sources = sorted(
        p for p in (DEPLOY / "claude-agents").glob("*.md") if p.name != "README.md"
    )
    if not skill_sources or not agent_sources:
        raise ValueError("Missing CFAB source skills or agents")

    manifest_json = {
        "name": PLUGIN_NAME,
        "version": _plugin_version(),
        "description": "CFAB planning, knowledge, indexing, factory, and review workflows for Antigravity.",
    }
    outputs["plugin.json"] = (json.dumps(manifest_json, indent=2) + "\n").encode("utf-8")

    bootstrap = expand((DEPLOY / "agy/bootstrap.md").read_text(encoding="utf-8"), home, gemini_config, plugin_dir)
    outputs["rules/AGENTS.md"] = (bootstrap.rstrip() + "\n").encode("utf-8")

    extras = {
        "cfab-factory": "factory.md",
        "cfab-review": "review.md",
        "cfab-index": "index.md",
    }

    for source in skill_sources:
        meta, body = frontmatter(source)
        name = meta["name"]
        if source.parent.name != name:
            raise ValueError(f"Skill name and directory differ: {source}")
        workflow = translate(body, gemini_config, plugin_dir)
        extra = ""
        if name in extras:
            extra = "\n" + expand(
                (DEPLOY / "agy" / extras[name]).read_text(encoding="utf-8"),
                home,
                gemini_config,
                plugin_dir,
            ).rstrip() + "\n"
        description = translate(meta["description"], gemini_config, plugin_dir)
        if meta.get("disable-model-invocation") == "true" and "explicit" not in description.lower():
            description = f"{description} Invoke only when explicitly requested by the user."
        entry = (
            "---\n"
            f"name: {name}\n"
            f"description: {json.dumps(description, ensure_ascii=False)}\n"
            "---\n\n"
            + runtime.rstrip()
            + "\n"
            + extra
            + "\n## Workflow\n\n"
            "Read [the workflow reference](references/workflow.md) before executing "
            "this skill. It contains the complete CFAB procedures and CLI contract "
            "for this workflow. Apply the Antigravity execution conventions above when "
            "the reference uses file, shell, or subagent terminology.\n"
        )
        outputs[f"skills/{name}/SKILL.md"] = entry.encode("utf-8")
        outputs[f"skills/{name}/references/workflow.md"] = workflow.encode("utf-8")

    for source in sorted((DEPLOY / "cfab/templates/factory/prompt_templates").glob("*.md")):
        translated = translate(source.read_text(encoding="utf-8"), gemini_config, plugin_dir)
        outputs[f"skills/cfab-factory/references/prompts/{source.name}"] = (
            runtime.rstrip() + "\n\n" + translated.lstrip()
        ).encode("utf-8")

    for source in agent_sources:
        meta, body = frontmatter(source)
        name = meta["name"]
        if source.stem != name:
            raise ValueError(f"Agent name and filename differ: {source}")
        description = translate(meta["description"], gemini_config, plugin_dir)
        outputs[f"agents/{name}.md"] = render_agent(
            name,
            description,
            runtime,
            translate(body, gemini_config, plugin_dir),
        )

    return outputs


def destination(key: str, plugin_dir: Path) -> Path:
    parts = PurePosixPath(key).parts
    if not parts or any(p in (".", "..") for p in parts):
        raise ValueError(f"Invalid manifest artifact: {key}")
    allowed = (
        key == "plugin.json"
        or key == "rules/AGENTS.md"
        or (
            parts[0] == "agents"
            and len(parts) == 2
            and parts[1].endswith(".md")
            and NAME.fullmatch(Path(parts[1]).stem)
        )
        or (
            parts[0] == "skills"
            and len(parts) >= 3
            and NAME.fullmatch(parts[1])
            and parts[1].startswith("cfab")
        )
    )
    if not allowed:
        raise ValueError(f"Invalid manifest artifact: {key}")
    target = plugin_dir.joinpath(*parts)
    if target.is_symlink() or any(
        p.is_symlink() for p in target.parents if p != plugin_dir.parent and p.is_relative_to(plugin_dir.parent)
    ):
        raise ValueError(f"Refusing symlinked target: {target}")
    return target


def read_bytes(path: Path) -> bytes | None:
    return path.read_bytes() if path.exists() else None


def atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp, path)
    finally:
        Path(temp).unlink(missing_ok=True)


def prerequisite(home: Path, run_commands: bool = True) -> None:
    for command in ("cfab", "agy"):
        if not run_commands and command == "cfab":
            continue
        if not shutil.which(command):
            raise ValueError(f"{command} is required on PATH")
        if not run_commands:
            continue
        result = subprocess.run([command, "--version"], capture_output=True, text=True, timeout=15)
        if result.returncode:
            raise ValueError(f"Cannot run {command}: {result.stderr.strip()}")
        print(f"  {result.stdout.strip()}")
    store = Path(os.environ.get("CFAB_DIR", str(home / ".cfab"))).expanduser()
    for relative in (
        "templates/factory/factory_bookkeeping/__main__.py",
        "templates/factory/run-state-schema.md",
        "templates/factory/project-json-contract.md",
    ):
        if not (store / relative).is_file():
            raise ValueError(
                f"Missing shared terminal asset: {store / relative}. "
                "Deploy the existing CFAB framework first."
            )


def _check_codex_skill_collision(home: Path) -> list[Path]:
    codex_skills = home / ".agents" / "skills"
    if not codex_skills.is_dir():
        return []
    return sorted(
        p for p in codex_skills.iterdir()
        if p.is_dir() and p.name.startswith("cfab") and (p / "SKILL.md").is_file()
    )


def run(args: argparse.Namespace) -> int:
    home = args.home.expanduser().absolute()
    gemini_config = (
        args.gemini_config.expanduser().absolute()
        if args.gemini_config
        else home / ".gemini" / "config"
    )
    plugin_dir = gemini_config / "plugins" / PLUGIN_NAME
    state_dir = gemini_config / "cfab"
    manifest_path = state_dir / "deploy-manifest.json"
    if manifest_path.is_symlink():
        raise ValueError(f"Refusing symlinked manifest: {manifest_path}")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.exists() else {}
    if manifest and manifest.get("version") != 1:
        raise ValueError("Unsupported Antigravity deploy manifest version")
    recorded = manifest.get("artifacts", {})
    expected = {} if args.uninstall else render(home, gemini_config)

    if not args.check and not args.uninstall:
        prerequisite(home, run_commands=not getattr(args, "skip_prerequisite_commands", False))

    if not args.uninstall:
        collisions = _check_codex_skill_collision(home)
        if collisions:
            names = ", ".join(p.name for p in collisions)
            print(
                f"  NOTE: Codex skills also exist under {home / '.agents/skills'} ({names}). "
                "If agy resolves Codex skills ahead of the plugin, uninstall the Codex skills "
                "or remove those entries."
            )

    changes: dict[Path, bytes | None] = {}
    retained: dict[str, str] = {}
    for key in sorted(recorded.keys() | expected.keys()):
        path = destination(key, plugin_dir)
        existing, wanted = read_bytes(path), expected.get(key)
        if existing == wanted:
            continue
        if wanted is None and existing is not None and digest(existing) != recorded[key]:
            print(f"  KEEP edited artifact: {path}")
            retained[key] = recorded[key]
            continue
        if wanted is not None and existing is not None and key not in recorded:
            raise ValueError(f"Unmanaged file already exists: {path}; no files changed")
        changes[path] = wanted

    for path, wanted in changes.items():
        print(f"  {'REMOVE' if wanted is None else 'WRITE '} {path}")
    if args.check:
        drift = bool(changes or retained or not manifest)
        print("  Antigravity deployment drift detected" if drift else "  Antigravity deployment matches source")
        return 3 if drift else 0
    if args.dry_run:
        print(f"  DRY RUN: {len(changes)} artifact change(s); no files changed")
        return 0
    if not args.yes and changes:
        if input("Apply these Antigravity plugin changes? [y/N] ").lower() != "y":
            return 2

    for path, wanted in changes.items():
        existing = read_bytes(path)
        if existing is not None and wanted is not None:
            backup = state_dir / "backups" / digest(existing)
            if not backup.exists():
                atomic_write(backup, existing)
        if wanted is None:
            path.unlink(missing_ok=True)
        else:
            atomic_write(path, wanted)

    # Remove empty owned directories inside plugin_dir (and plugin_dir itself if empty),
    # never touching <gemini_config>/plugins or <gemini_config>.
    for path in sorted(changes, key=lambda p: len(p.parts), reverse=True):
        parent = path.parent
        while parent != plugin_dir.parent and parent.is_relative_to(plugin_dir):
            try:
                parent.rmdir()
            except OSError:
                break
            parent = parent.parent

    if args.uninstall and not retained:
        manifest_path.unlink(missing_ok=True)
    else:
        payload = {
            "version": 1,
            "source": str(DEPLOY),
            "plugin": str(plugin_dir),
            "artifacts": {**retained, **{k: digest(v) for k, v in expected.items()}},
        }
        atomic_write(manifest_path, (json.dumps(payload, indent=2) + "\n").encode("utf-8"))
    print(f"  Antigravity plugin {'uninstall' if args.uninstall else 'deployment'} complete")
    return 3 if retained else 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--uninstall", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--yes", action="store_true")
    parser.add_argument("--home", type=Path, default=Path.home(), help=argparse.SUPPRESS)
    parser.add_argument(
        "--gemini-config",
        type=Path,
        default=Path(os.environ["GEMINI_CONFIG_DIR"]) if os.environ.get("GEMINI_CONFIG_DIR") else None,
    )
    try:
        return run(parser.parse_args())
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        print(f"  ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
