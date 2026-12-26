#!/usr/bin/env python3
"""Render/install the terminal Codex adapter; invoked by deploy-cfab-agents.sh.

Only Codex-owned artifacts and a delimited global instruction block are changed.
The Claude sources remain authoritative. No CFAB store or client config is
rewritten. Python 3.11+; no third-party packages required.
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
import tomllib

DEPLOY = Path(__file__).resolve().parent.parent
BEGIN = "<!-- BEGIN CFAB CODEX -->"
END = "<!-- END CFAB CODEX -->"
NAME = re.compile(r"[a-z][a-z0-9-]*\Z")
# The initial index drives parallel Claude Code subagents; skills by directory name, agents by file stem.
CLAUDE_CODE_ONLY = {"skills": ("cfab-index", "cfab-sessions"), "agents": ("index-mapper", "index-finalizer")}
INITIAL_INDEX_SECTION = (
    "### Initial Index\n\n"
    "The initial index of a project runs in Claude Code only. When the store has no "
    "projects, the session's repository is not registered, or the selected project is "
    "not `complete`, say so, tell the user to run the cfab-index skill in a Claude "
    "Code session started in the repository, and do not attempt the index here.\n\n"
)


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def frontmatter(path: Path) -> tuple[dict[str, str], str]:
    """Read the deliberately simple scalar header used by our source files.

    Refuse unsupported name/description syntax instead of silently producing a
    broken agent when a source switches to folded/block YAML. Other metadata is
    retained by Claude's installer, not interpreted as Codex configuration.
    """
    text = path.read_text()
    if not text.startswith("---\n") or "\n---\n" not in text[4:]:
        raise ValueError(f"Missing frontmatter: {path}")
    header, body = text[4:].split("\n---\n", 1)
    fields = {}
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


def expand(text: str, home: Path, codex: Path, skills: Path) -> str:
    for key, value in (("HOME", home), ("CODEX_HOME", codex), ("SKILLS_DIR", skills)):
        text = text.replace(f"@@{key}@@", str(value))
    return text


def translate(text: str, codex: Path, skills: Path) -> str:
    """Translate client mechanics; preserve document bodies and CLI contracts."""
    # Client limits are runtime capabilities, not domain invariants.
    text = re.sub(
        r"\*\*Important \(CFAB convention\):\*\*[^\n]+",
        "**CFAB convention:** planning/knowledge workers run sequentially and "
        "do not delegate further. Factory QC/triage use their prescribed nested "
        "reviews, bounded by the available Codex agent slots.", text,
    )
    text = re.sub(
        r"Nested\s+sub-agents ARE supported \(Claude Code >= [^)]+\):",
        "Use the available native Codex subagent capabilities:", text,
    )
    text = re.sub(
        r"Nested\s+sub-agents\s+are\s+supported(?:\s+\(Claude Code >= [^)]+\))?;\s*"
        r"you\s+run\s+at\s+depth\s+1,\s+so\s+your\s.*?depth-5\s+limit\.",
        "Use bounded native Codex subagent waves as described in the runtime conventions.",
        text, flags=re.S,
    )
    # Replace whole timeout sections, which otherwise forbid Codex's normal
    # yielded-process lifecycle or prescribe a nonexistent tool argument.
    timeout_section = (
        "## Synchronous Execution\n\n"
        "Run each check as a tracked process with a real ten-minute deadline "
        "(`timeout --signal=TERM --kill-after=10s 600s ...`). Poll a yielded "
        "session until it exits; do not detach it. Record `crashed: timeout` "
        "if it exceeds the cap and continue without retrying.\n\n"
        "Where the phase prescribes nested reviews, run lens and checker tasks "
        "in bounded native subagent waves; wait for each wave before the next.\n\n"
    )
    text = re.sub(r"## Synchronous Execution\n.*?(?=\n## |\Z)",
                  lambda _: timeout_section, text, flags=re.S)
    # Execute runs no nested reviews, so its test-timeout section keeps
    # the tracked-process rule without the lens-and-checker paragraph.
    foreground_section = (
        "## Foreground Test Execution\n\n"
        "Run each test command as a tracked process with a real ten-minute "
        "deadline (`timeout --signal=TERM --kill-after=10s 600s ...`). Poll a "
        "yielded session until it exits; do not detach it. Scope a long suite "
        "rather than detaching it. Record `crashed: timeout` in the checkpoint's "
        "`Tests` bullet if a command exceeds the cap and continue without "
        "retrying.\n\n"
    )
    text = re.sub(r"## Foreground Test Execution\n.*?(?=\n## |\Z)",
                  lambda _: foreground_section, text, flags=re.S)
    text = re.sub(
        r"- You MUST NOT call the Bash tool with `run_in_background: true`\..*?"
        r"before\s+the next batch\.",
        "- Track each command until exit with a real ten-minute process timeout. "
        "Poll yielded sessions and never detach checks; run lens and checker tasks "
        "in bounded native subagent waves; wait for each wave before the next.",
        text, flags=re.S,
    )
    text = text.replace(
        "Watch logs with `tail -f` in a background command (use `run_in_background: true`) "
        "and read updates with the Monitor or Read tool.",
        "Watch requested logs with `tail -f` in a tracked shell session and read "
        "updates with Codex's process polling tool.",
    )
    # Derived at call time, so a new phase prompt is rewritten without an edit here.
    for source in sorted((DEPLOY / "cfab/templates/factory/prompt_templates").glob("*.md")):
        text = text.replace(
            f"~/.cfab/templates/factory/prompt_templates/{source.name}",
            str(skills / "cfab-factory/references/prompts" / source.name),
        )
    text = text.replace("~/.cfab/factory/config.json",
                        str(codex / "cfab/factory-config.json"))
    # No usage adapter is registered for this id, so capture records empty and the run completes.
    text = text.replace("--client claude-code", "--client codex")
    text = re.sub(r"^\s*--pid \$\$ \\\n", "", text, flags=re.M)
    text = text.replace(" --pid $$", "")
    text = text.replace('PYTHONPATH="$HOME/.cfab/templates/factory"',
                        'PYTHONPATH="${CFAB_DIR:-$HOME/.cfab}/templates/factory"')
    text = re.sub(r"subagent_type:\s*general-purpose", "general-purpose Codex worker", text)
    for old, new in (
        ("the AskUserQuestion tool", "the available user-input capability"),
        ("the Task tool", "the native Codex subagent tools"),
        ("Task tool error", "Codex subagent error"),
        ("Task responses", "Codex subagent waits"),
        ("Agent-tool calls", "native Codex subagent calls"),
        ("the `Agent` tool", "the native Codex subagent tools"),
        ("`Agent` —", "Native Codex subagent tools —"),
        ("Claude Code's 1M context window lets the plan-writer handle dense single-RD plans cleanly",
         "Keep one RD per feature; use focused context reads to handle dense plans"),
        ("Claude model slug", "Codex model identifier"),
        ("Claude sessions", "Codex sessions"),
        ("Claude Code", "Codex"),
    ):
        text = text.replace(old, new)
    # After the client renaming above, which would turn this section's "Claude Code" into "Codex".
    text = re.sub(r"### Initial Index\n.*?(?=\n#{1,6} |\Z)",
                  lambda _: INITIAL_INDEX_SECTION, text, flags=re.S)
    # Slash workflow mentions become explicit Codex skill invocations. Paths
    # containing cfab are left alone (their slash follows a word character).
    text = re.sub(r"(?<![\w-])/(cfab(?:-[a-z]+)?)\b", r"$\1", text)
    return text


def toml_agent(name: str, description: str, instructions: str) -> bytes:
    encoded = "\n".join(json.dumps(line, ensure_ascii=False)[1:-1]
                        for line in instructions.split("\n"))
    text = (f"name = {json.dumps(name)}\n"
            f"description = {json.dumps(description, ensure_ascii=False)}\n"
            f'developer_instructions = """\n{encoded}"""\n')
    assert tomllib.loads(text)["developer_instructions"] == instructions
    return text.encode()


def render(home: Path, codex: Path, skills: Path) -> tuple[dict[str, bytes], str]:
    runtime = expand((DEPLOY / "codex/runtime.md").read_text(), home, codex, skills)
    outputs: dict[str, bytes] = {}
    skill_sources = [p for p in sorted((DEPLOY / "claude-skills").glob("*/SKILL.md"))
                     if p.parent.name not in CLAUDE_CODE_ONLY["skills"]]
    agent_sources = [p for p in sorted((DEPLOY / "claude-agents").glob("*.md"))
                     if p.stem not in CLAUDE_CODE_ONLY["agents"]]
    if not skill_sources or not agent_sources:
        raise ValueError("Missing CFAB source skills or agents")
    _, gateway = frontmatter(DEPLOY / "claude-skills/cfab/SKILL.md")
    gateway = translate(gateway, codex, skills)
    for source in skill_sources:
        meta, body = frontmatter(source)
        name = meta["name"]
        if source.parent.name != name:
            raise ValueError(f"Skill name and directory differ: {source}")
        workflow = translate(body, codex, skills)
        extra = ""
        if name in ("cfab-factory", "cfab-review"):
            extra = expand((DEPLOY / "codex" / f"{name.removeprefix('cfab-')}.md").read_text(),
                           home, codex, skills)
        entry = ("---\n" + f"name: {name}\n" + "description: " +
                 json.dumps(translate(meta["description"], codex, skills), ensure_ascii=False) +
                 "\n---\n\n" + runtime + "\n" + extra +
                 "\n## Workflow\n\n"
                 "Read [the workflow reference](references/workflow.md) before executing "
                 "this skill. It contains the complete CFAB procedures and CLI contract "
                 "for this workflow. Apply the Codex execution conventions above when "
                 "the reference uses file/shell tool terminology.\n")
        outputs[f"skills/{name}/SKILL.md"] = entry.encode()
        outputs[f"skills/{name}/references/workflow.md"] = workflow.encode()
        implicit = meta.get("disable-model-invocation") != "true"
        outputs[f"skills/{name}/agents/openai.yaml"] = (
            f"policy:\n  allow_implicit_invocation: {str(implicit).lower()}\n".encode()
        )
    for source in sorted((DEPLOY / "cfab/templates/factory/prompt_templates").glob("*.md")):
        outputs[f"skills/cfab-factory/references/prompts/{source.name}"] = (
            runtime + "\n" + translate(source.read_text(), codex, skills)
        ).encode()
    for source in agent_sources:
        meta, body = frontmatter(source)
        instructions = runtime + "\n" + gateway + "\n" + translate(body, codex, skills)
        outputs[f"agents/{meta['name']}.toml"] = toml_agent(
            meta["name"], translate(meta["description"], codex, skills), instructions)
    bootstrap = expand((DEPLOY / "codex/bootstrap.md").read_text(), home, codex, skills)
    return outputs, f"{BEGIN}\n{bootstrap.rstrip()}\n{END}"


def destination(key: str, codex: Path, skills: Path) -> Path:
    parts = PurePosixPath(key).parts
    if len(parts) < 2 or any(p in (".", "..") for p in parts):
        raise ValueError(f"Invalid manifest artifact: {key}")
    if parts[0] == "agents" and len(parts) == 2 and NAME.fullmatch(Path(parts[1]).stem):
        if not parts[1].endswith(".toml"):
            raise ValueError(f"Invalid agent artifact: {key}")
        root = codex / "agents"
    elif parts[0] == "skills" and NAME.fullmatch(parts[1]) and parts[1].startswith("cfab"):
        root = skills
    else:
        raise ValueError(f"Invalid manifest artifact: {key}")
    target = root.joinpath(*parts[1:])
    # Do not write through or prune somebody else's symlinked skill/agent tree.
    if target.is_symlink() or any(p.is_symlink() for p in target.parents if p != root.parent):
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


def patch_bootstrap(text: str, block: str | None) -> str:
    if text.count(BEGIN) != text.count(END) or text.count(BEGIN) > 1:
        raise ValueError("Malformed CFAB instruction block; preserve and repair it first")
    if BEGIN in text:
        start, end = text.index(BEGIN), text.index(END) + len(END)
        if end < start:
            raise ValueError("Malformed CFAB instruction block")
        return text[:start] + (block or "") + text[end:]
    if block is None:
        return text
    return text + ("\n\n" if text and not text.endswith("\n\n") else "") + block + "\n"


def prerequisite(home: Path, run_commands: bool = True) -> None:
    # cfab setup is the CLI itself and has found codex: it skips the version commands and the cfab lookup.
    for command in ("cfab", "codex"):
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
    for relative in ("templates/factory/factory_bookkeeping/__main__.py",
                     "templates/factory/run-state-schema.md",
                     "templates/factory/project-json-contract.md"):
        if not (store / relative).is_file():
            raise ValueError(f"Missing shared terminal asset: {store / relative}. "
                             "Deploy the existing CFAB framework first.")


def skipped_sources() -> list[str]:
    found = [f"skills/{name}" for name in CLAUDE_CODE_ONLY["skills"]
             if (DEPLOY / "claude-skills" / name / "SKILL.md").is_file()]
    found += [f"agents/{name}" for name in CLAUDE_CODE_ONLY["agents"]
              if (DEPLOY / "claude-agents" / f"{name}.md").is_file()]
    return found


def run(args: argparse.Namespace) -> int:
    home = args.home.expanduser().absolute()
    codex = args.codex_home.expanduser().absolute() if args.codex_home else home / ".codex"
    skills = home / ".agents/skills"
    manifest_path = codex / "cfab/deploy-manifest.json"
    if manifest_path.is_symlink():
        raise ValueError(f"Refusing symlinked manifest: {manifest_path}")
    manifest = json.loads(manifest_path.read_text()) if manifest_path.exists() else {}
    if manifest and manifest.get("version") != 1:
        raise ValueError("Unsupported Codex deploy manifest version")
    recorded = manifest.get("artifacts", {})
    expected, block = ({}, "") if args.uninstall else render(home, codex, skills)
    if not args.uninstall:
        for source in skipped_sources():
            print(f"  SKIP {source} (Claude Code only)")
    if not args.check and not args.uninstall:
        prerequisite(home, run_commands=not getattr(args, "skip_prerequisite_commands", False))

    changes: dict[Path, bytes | None] = {}
    retained = {}
    for key in sorted(recorded.keys() | expected.keys()):
        path = destination(key, codex, skills)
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

    active_name = "AGENTS.override.md" if (codex / "AGENTS.override.md").is_file() and (
        codex / "AGENTS.override.md").read_text().strip() else "AGENTS.md"
    old_name = manifest.get("bootstrap", active_name)
    if old_name not in ("AGENTS.md", "AGENTS.override.md"):
        raise ValueError("Invalid bootstrap path in Codex manifest")
    for filename in {old_name, active_name}:
        path = codex / filename
        if path.is_symlink():
            raise ValueError(f"Refusing symlinked global instructions: {path}")
        existing = read_bytes(path)
        before = existing.decode() if existing else ""
        after = patch_bootstrap(before, block if not args.uninstall and filename == active_name else None)
        if after != before:
            # Remove only our block. Preserve all unrelated bytes, including
            # whitespace, unless this entire file was created for our block.
            changes[path] = after.encode() if after.strip() else None

    for path, wanted in changes.items():
        print(f"  {'REMOVE' if wanted is None else 'WRITE '} {path}")
    if args.check:
        drift = bool(changes or retained or not manifest)
        print("  Codex deployment drift detected" if drift else "  Codex deployment matches source")
        return 3 if drift else 0
    if args.dry_run:
        print(f"  DRY RUN: {len(changes)} artifact change(s); no files changed")
        return 0
    if not args.yes and changes:
        if input("Apply these Codex terminal changes? [y/N] ").lower() != "y":
            return 2
    # Preserve the previous bytes outside discovery locations before updating
    # any owned file; backups cannot become accidentally discoverable skills.
    for path, wanted in changes.items():
        existing = read_bytes(path)
        if existing is not None and wanted is not None:
            backup = codex / "cfab/backups" / digest(existing)
            if not backup.exists():
                atomic_write(backup, existing)
        if wanted is None:
            path.unlink(missing_ok=True)
        else:
            atomic_write(path, wanted)
    # Remove empty owned directories only, never the skills or agents parent.
    for path in sorted(changes, key=lambda p: len(p.parts), reverse=True):
        parent = path.parent
        while parent != skills and parent.is_relative_to(skills):
            try:
                parent.rmdir()
            except OSError:
                break
            parent = parent.parent
    if args.uninstall and not retained:
        manifest_path.unlink(missing_ok=True)
    else:
        payload = {"version": 1, "source": str(DEPLOY), "bootstrap": active_name,
                   "artifacts": {**retained, **{k: digest(v) for k, v in expected.items()}}}
        atomic_write(manifest_path, (json.dumps(payload, indent=2) + "\n").encode())
    print(f"  Codex terminal {'uninstall' if args.uninstall else 'deployment'} complete")
    return 3 if retained else 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--uninstall", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--yes", action="store_true")
    parser.add_argument("--home", type=Path, default=Path.home(), help=argparse.SUPPRESS)
    parser.add_argument("--codex-home", type=Path,
                        default=Path(os.environ["CODEX_HOME"]) if os.environ.get("CODEX_HOME") else None)
    try:
        return run(parser.parse_args())
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        print(f"  ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
