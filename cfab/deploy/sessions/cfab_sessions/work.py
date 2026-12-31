"""What CFAB's typed commands and CLI calls say about a session's work: the tables, and nothing that acts."""

from __future__ import annotations

from typing import Optional

from .commands import Command

# The first word after a command that only looks at something.
_LOOKS = {
    "planner": {"status", "show", "list", "validate"},
    "knowledge": {"status", "show", "list", "validate", "diff"},
    "index": set(),
    "factory": {"status", "cleanup", "list", "show"},
    "review": {"status", "list", "show"},
    "backlog": {"list", "markdown", "answer"},
}
# Commands whose job has another name than they have.
_JOBS = {"backlog": "review"}
_AREA_LOOKS = {"status", "diff", "list"}


def only_looks(command: Command, has_type: bool) -> bool:
    """Whether a command leaves the session's type and work as they are."""
    if command.name not in _LOOKS:
        return True
    words = [word.lower() for word in command.words[:2]]
    if not words:
        return command.name == "factory" and has_type
    if words[0] in _LOOKS[command.name]:
        return True
    return command.name == "knowledge" and len(words) > 1 and words[1] in _AREA_LOOKS


def command_type(command: Command, current: Optional[str]) -> Optional[str]:
    """The type a command gives a session, or None when it only looks."""
    return None if only_looks(command, current is not None) else _JOBS.get(command.name, command.name)


# Verb: the kind of work it is about, and the type it gives a session that has none.
VERBS: dict[str, tuple[str, str]] = {}
TYPES = ("planner", "knowledge", "index", "factory", "review")


def _fill(kind: str, session_type: str, names: str, group: str = "") -> None:
    for name in names.split():
        VERBS[f"{group} {name}".strip()] = (kind, session_type)


_fill("epic", "planner", "create-epic refine-epic archive-epic unarchive-epic create-quest refine-quest status-set "
      "complete-shard complete-quest synthesize refine-grail archive-quest unarchive-quest delete-quest")
_fill("feature", "planner", "create-feature refine-feature refine-frd create-rd refine-rd create-plan refine-plan "
      "mark-executed mark-hand-off-handled archive-feature unarchive-feature")
_fill("roadmap", "planner", "create-roadmap refine-roadmap write-roadmap-doc delete-roadmap-doc append-roadmap-log")
_fill("gone", "planner", "delete-epic delete-feature delete-roadmap")
_fill("project", "knowledge", "register-project archive-project unarchive-project")
_fill("project", "knowledge", "add delete refine sync", "system")
_fill("project", "knowledge", "explore remove", "candidate")
_fill("project", "knowledge", "set", "testconfig")
_fill("project", "knowledge", "update-codemap refine-codemap prune-codemap", "index")
_fill("integration", "knowledge", "add delete refine sync", "integration")
_fill("project", "index", "orient configure write-node finalize reset fail", "index")
_fill("run", "factory", "record-factory-run")
_fill("run", "factory", "resume cancel", "run")
_fill("run", "review", "record-sign-off")

# Calls that register a session and say nothing about its work.
UNLINKED = frozenset(
    "run cleanup|branch create|branch current|branch delete|branch list|branch rename|branch switch|import|export|"
    "rebuild|migrate-paths|store migrate|store status|index next|index progress|project path|search|"
    "context epic|context feature|context overview|context quest|context roadmap|context status|"
    "list candidates|list epics|list features|list integrations|list projects|list quests|list roadmaps|list runs|"
    "list systems|show code-map|show epic|show feature|show grail|show index-status|show integration|show plan|"
    "show quest|show rd|show roadmap|show roadmap-doc|show roadmap-log|show run|show system|"
    "show test-config|"
    "backlog list|backlog show|backlog add|backlog change|backlog dismiss|backlog close|backlog reopen|"
    "backlog plan|backlog merge|backlog unmerge|backlog file-run|backlog file-review|backlog known|"
    "backlog changes|backlog record-check|backlog gather|backlog fill|backlog markdown|"
    "backlog confirm|backlog trail|backlog counts|backlog compare|backlog proposals|backlog proposal|backlog discard|backlog propose|"
    "backlog decide|backlog accept|backlog answer".split("|"))
