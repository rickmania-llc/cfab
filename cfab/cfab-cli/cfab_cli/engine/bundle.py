"""The export/import bundle format: layout, manifest, hashing, walkers and validation.

Pure over paths and bytes; the verbs own the CLI surface and the envelopes.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import zipfile
import zlib
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Iterator, Literal, NamedTuple, Optional

from pydantic import BaseModel, ConfigDict, model_validator
from pydantic import ValidationError as PydanticValidationError

from ..validation.errors import ValidationError

FORMAT = "cfab-bundle"
FORMAT_VERSION = 3
FULL_FORMAT_VERSION = 3
EPIC_FORMAT_VERSION = 2
BASE_FORMAT_VERSION = 1

SAFE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
_BACKLOG_ITEM_FILE = re.compile(r"^([1-9][0-9]*)\.json$")
_PROPOSAL_FILE = re.compile(r"proposals/p-[0-9a-f]{8}\.json")

DEFAULT_MAX_BUNDLE_BYTES = 1_073_741_824
DEFAULT_MAX_BUNDLE_ENTRIES = 100_000

MAX_BYTES_ENV = "CFAB_BUNDLE_MAX_BYTES"
MAX_ENTRIES_ENV = "CFAB_BUNDLE_MAX_ENTRIES"

MANIFEST_NAME = "manifest.json"
PROJECTS_PREFIX = "projects/"
INTEGRATIONS_PREFIX = "integrations/"
PLANNING_PREFIX = "planning/"
BACKLOGS_PREFIX = "backlogs/"
INTEGRATIONS_INDEX_NAME = "integrations/index.json"
EPIC_PREFIX = "epic/"
EPIC_JSON_NAME = "epic/epic.json"
EPIC_DESCRIPTION_NAME = "epic/description.md"
EPIC_FEATURES_PREFIX = "epic/features/"
EPIC_QUESTS_PREFIX = "epic/quests/"
PROJECT_ENTRY_FILE = "project.json"
KNOWLEDGE_DIR = "knowledge"

RUNTIME_ARTIFACT_SUFFIXES = (".lock", ".tmp", ".bak")

SKIP_NOT_ALLOW_LISTED = "not_allow_listed"
SKIP_SYMLINK = "symlink"
SKIP_RUNTIME_ARTIFACT = "runtime_artifact"


def is_safe_id(value: str) -> bool:
    return bool(SAFE_ID.fullmatch(value or "")) and ".." not in value


class Limits(NamedTuple):
    max_bytes: int
    max_entries: int


def _positive_int_env(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None:
        return default
    if not re.fullmatch(r"[0-9]+", raw) or int(raw) <= 0:
        raise ValidationError(
            f"{name} must be a positive integer, got {raw!r}",
            details={"variable": name, "value": raw},
        )
    return int(raw)


def limits() -> Limits:
    return Limits(
        _positive_int_env(MAX_BYTES_ENV, DEFAULT_MAX_BUNDLE_BYTES),
        _positive_int_env(MAX_ENTRIES_ENV, DEFAULT_MAX_BUNDLE_ENTRIES),
    )


def project_entry_name(project_id: str) -> str:
    return f"{PROJECTS_PREFIX}{project_id}/{PROJECT_ENTRY_FILE}"


def knowledge_entry_name(project_id: str, rel: str) -> str:
    return f"{PROJECTS_PREFIX}{project_id}/{KNOWLEDGE_DIR}/{rel}"


def integrations_index_entry_name() -> str:
    return INTEGRATIONS_INDEX_NAME


def integration_doc_entry_name(integration_id: str) -> str:
    return f"{INTEGRATIONS_PREFIX}{integration_id}.md"


def planning_entry_name(rel: str) -> str:
    return f"{PLANNING_PREFIX}{rel}"


def backlog_entry_name(rel: str) -> str:
    return f"{BACKLOGS_PREFIX}{rel}"


def epic_feature_entry_name(slug: str, rel: str) -> str:
    return f"{EPIC_FEATURES_PREFIX}{slug}/{rel}"


def epic_quest_entry_name(slug: str, rel: str) -> str:
    return f"{EPIC_QUESTS_PREFIX}{slug}/{rel}"


@dataclass(frozen=True)
class EntryRef:
    """Where a zip entry name sits in the bundle layout."""

    section: Literal["project", "integration", "planning", "epic", "backlogs"]
    kind: Literal["registry", "knowledge", "index", "doc", "planning", "epic_file", "feature", "quest", "backlog_meta", "backlog_item"]
    id: Optional[str]
    rel: str


def parse_entry_name(name: str) -> Optional[EntryRef]:
    """Return the layout position of *name*, or ``None`` when it is outside the layout."""
    if name.startswith(PROJECTS_PREFIX):
        project_id, sep, rest = name[len(PROJECTS_PREFIX):].partition("/")
        if not project_id or not sep:
            return None
        if rest == PROJECT_ENTRY_FILE:
            return EntryRef("project", "registry", project_id, rest)
        knowledge_prefix = KNOWLEDGE_DIR + "/"
        if rest.startswith(knowledge_prefix) and len(rest) > len(knowledge_prefix):
            return EntryRef("project", "knowledge", project_id, rest[len(knowledge_prefix):])
        return None
    if name.startswith(INTEGRATIONS_PREFIX):
        rest = name[len(INTEGRATIONS_PREFIX):]
        if "/" in rest:
            return None
        if name == INTEGRATIONS_INDEX_NAME:
            return EntryRef("integration", "index", None, rest)
        if rest.endswith(".md") and len(rest) > len(".md"):
            return EntryRef("integration", "doc", rest[: -len(".md")], rest)
        return None
    if name.startswith(PLANNING_PREFIX) and len(name) > len(PLANNING_PREFIX):
        return EntryRef("planning", "planning", None, name[len(PLANNING_PREFIX):])
    if name.startswith(BACKLOGS_PREFIX):
        return _parse_backlog_entry(name)
    if name.startswith(EPIC_PREFIX):
        return _parse_epic_entry(name)
    return None


def _parse_backlog_entry(name: str) -> Optional[EntryRef]:
    rest = name[len(BACKLOGS_PREFIX):]
    project_id, sep, tail = rest.partition("/")
    if not project_id or not sep or not is_safe_id(project_id):
        return None
    if tail == "backlog.json":
        return EntryRef("backlogs", "backlog_meta", project_id, tail)
    if tail.startswith("items/"):
        fname = tail[len("items/"):]
        if "/" not in fname and _BACKLOG_ITEM_FILE.fullmatch(fname):
            return EntryRef("backlogs", "backlog_item", project_id, tail)
    return None


def _parse_epic_entry(name: str) -> Optional[EntryRef]:
    if name in (EPIC_JSON_NAME, EPIC_DESCRIPTION_NAME):
        return EntryRef("epic", "epic_file", None, name[len(EPIC_PREFIX):])
    for prefix, kind in ((EPIC_FEATURES_PREFIX, "feature"), (EPIC_QUESTS_PREFIX, "quest")):
        if name.startswith(prefix):
            slug, sep, rest = name[len(prefix):].partition("/")
            if slug and sep and rest:
                return EntryRef("epic", kind, slug, rest)
            return None
    return None


_CONTENT_VALUES = (
    ["knowledge"],
    ["planning"],
    ["knowledge", "planning"],
    ["epic"],
    ["planning", "backlogs"],
    ["knowledge", "planning", "backlogs"],
    ["backlogs"],
    ["knowledge", "backlogs"],
)


class _Strict(BaseModel):
    model_config = ConfigDict(extra="ignore")


class ManifestProject(_Strict):
    id: str
    name: str
    indexed_at: Optional[str]
    git_commit: Optional[str]
    branch: Optional[str]
    git_remote: Optional[str]
    content_hash: str
    file_count: int


class ManifestIntegration(_Strict):
    id: str
    projects: list[str]
    updated_at: Optional[str]
    documented_at: Optional[str]
    content_hash: str


class ManifestPlanning(_Strict):
    epic_count: int
    file_count: int
    bytes: int
    latest_updated_at: Optional[str]


class ManifestBacklogs(_Strict):
    project_count: int
    item_count: int
    file_count: int
    bytes: int
    latest_updated_at: Optional[str]


class ManifestEpicFeature(_Strict):
    slug: str
    name: str
    status: str
    updated_at: Optional[str]
    file_count: int
    bytes: int


class ManifestEpicQuest(ManifestEpicFeature):
    required_by: list[str]


class ManifestEpic(_Strict):
    slug: str
    name: str
    features: list[ManifestEpicFeature]
    quests: list[ManifestEpicQuest]


class ManifestFile(_Strict):
    sha256: str
    size: int


class Manifest(_Strict):
    format: str
    format_version: int
    store_schema_version: int
    cfab_version: str
    exported_at: str
    content: list[str]
    projects: list[ManifestProject]
    integrations: list[ManifestIntegration]
    planning: Optional[ManifestPlanning]
    files: dict[str, ManifestFile]
    epic: Optional[ManifestEpic] = None
    backlogs: Optional[ManifestBacklogs] = None

    @model_validator(mode="after")
    def _content_matches_sections(self) -> "Manifest":
        if self.content not in _CONTENT_VALUES:
            raise ValueError(f"content must be one of {_CONTENT_VALUES}, got {self.content}")
        if (self.content == ["epic"]) != (self.epic is not None):
            raise ValueError("content is [\"epic\"] exactly when the epic section is present")
        if self.epic is not None and (self.projects or self.integrations or self.planning is not None or self.backlogs is not None):
            raise ValueError("an epic bundle holds no projects, integrations, planning or backlogs")
        if ("knowledge" in self.content) != bool(self.projects):
            raise ValueError("content lists knowledge exactly when at least one project is present")
        if ("planning" in self.content) != (self.planning is not None):
            raise ValueError("content lists planning exactly when the planning section is present")
        if ("backlogs" in self.content) != (self.backlogs is not None):
            raise ValueError("content lists backlogs exactly when the backlogs section is present")
        return self

    def to_dict(self) -> dict[str, Any]:
        # Omit null optional sections so v1/v2 manifests stay byte-identical for older CLIs.
        data = self.model_dump(mode="json")
        if data["epic"] is None:
            del data["epic"]
        if data["backlogs"] is None:
            del data["backlogs"]
        return data


def _pydantic_message(exc: PydanticValidationError) -> str:
    parts = []
    for err in exc.errors():
        loc = ".".join(str(p) for p in err.get("loc", ())) or "content"
        parts.append(f"{loc}: {err.get('msg', '')}")
    return "Invalid bundle manifest: " + "; ".join(parts)


def parse_manifest(data: Any) -> Manifest:
    try:
        return Manifest.model_validate(data)
    except PydanticValidationError as exc:
        raise ValidationError(_pydantic_message(exc), details={"rule": "manifest_schema"}) from exc


def project_item(entry: dict[str, Any], content_hash: str, file_count: int) -> dict[str, Any]:
    """The manifest's description of one exported registry entry."""
    project_id = entry["id"]
    return {
        "id": project_id,
        "name": entry.get("display_name") or project_id,
        "indexed_at": entry.get("indexed_at"),
        "git_commit": entry.get("git_commit"),
        "branch": entry.get("branch"),
        "git_remote": entry.get("git_remote"),
        "content_hash": content_hash,
        "file_count": file_count,
    }


EPIC_ITEM_FIELDS = ("name", "status", "updated_at")


def epic_item_fields(data: dict[str, Any]) -> dict[str, Any]:
    """The manifest's name, status and updated_at for one bundled feature or quest: its JSON's own values."""
    return {key: data.get(key) for key in EPIC_ITEM_FIELDS}


def unmanifestable_fields(data: dict[str, Any]) -> list[str]:
    """The fields a manifest entry cannot carry as they are; export refuses them so import never sees them."""
    fields = epic_item_fields(data)
    bad = [key for key in ("name", "status") if not isinstance(fields[key], str)]
    if fields["updated_at"] is not None and not isinstance(fields["updated_at"], str):
        bad.append("updated_at")
    return bad


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def build_manifest(
    *,
    projects: list[dict[str, Any]],
    integrations: list[dict[str, Any]],
    planning: Optional[dict[str, Any]],
    files: dict[str, dict[str, Any]],
    exported_at: Optional[str] = None,
    epic: Optional[dict[str, Any]] = None,
    backlogs: Optional[dict[str, Any]] = None,
) -> Manifest:
    """Build and validate a manifest; the version stamps are read from the store manifest module now."""
    from .. import manifest as store_manifest

    if epic is not None:
        content = ["epic"]
        format_version = EPIC_FORMAT_VERSION
    elif backlogs is not None:
        content = (["knowledge"] if projects else []) + (["planning"] if planning is not None else []) + ["backlogs"]
        format_version = FULL_FORMAT_VERSION
    else:
        content = (["knowledge"] if projects else []) + (["planning"] if planning is not None else [])
        format_version = BASE_FORMAT_VERSION
    try:
        return Manifest.model_validate({
            "format": FORMAT,
            "format_version": format_version,
            "store_schema_version": store_manifest.STORE_SCHEMA_VERSION,
            "cfab_version": store_manifest.CLI_VERSION,
            "exported_at": exported_at or _utc_now(),
            "content": content,
            "projects": projects,
            "integrations": integrations,
            "planning": planning,
            "files": files,
            "epic": epic,
            "backlogs": backlogs,
        })
    except PydanticValidationError as exc:
        raise ValidationError(_pydantic_message(exc)) from exc


def file_digest(path: str, data: bytes) -> str:
    """Hex sha256 of *data*, with parseable JSON normalized first."""
    if path.endswith(".json"):
        try:
            obj = json.loads(data.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            pass
        else:
            data = json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(data).hexdigest()


def hash_digests(digests: Iterable[tuple[str, str]]) -> str:
    outer = hashlib.sha256()
    for path, digest in sorted(digests):
        outer.update(path.encode("utf-8") + b"\x00" + digest.encode("ascii") + b"\n")
    return "sha256:" + outer.hexdigest()


def content_hash(files: Iterable[tuple[str, bytes]]) -> str:
    return hash_digests((path, file_digest(path, data)) for path, data in files)


def project_hash(project_dir: Path) -> str:
    """Hash of a store project's allow-listed files, relative to its knowledge directory."""
    files, _skipped = walk_project(project_dir)
    return content_hash((rel, (project_dir / rel).read_bytes()) for rel in files)


def bundle_project_pairs(entries: dict[str, bytes], project_id: str) -> list[tuple[str, bytes]]:
    """A bundled project's knowledge files as (path relative to its knowledge directory, bytes)."""
    prefix = knowledge_entry_name(project_id, "")
    return [(name[len(prefix):], data) for name, data in entries.items() if name.startswith(prefix)]


def bundle_project_hash(entries: dict[str, bytes], project_id: str) -> str:
    return content_hash(bundle_project_pairs(entries, project_id))


def integration_hash(integration_id: str, entry: dict[str, Any], doc: Optional[bytes]) -> str:
    pairs = [("entry.json", json.dumps(entry, sort_keys=True).encode("utf-8"))]
    if doc is not None:
        pairs.append((f"{integration_id}.md", doc))
    return content_hash(pairs)


def is_runtime_artifact(rel: str) -> bool:
    return rel.endswith(RUNTIME_ARTIFACT_SUFFIXES)


def is_allow_listed(rel: str) -> bool:
    """Whether a path relative to a project's knowledge directory is exportable knowledge."""
    if rel in ("index.json", "overview.md", "tech-stack.md"):
        return True
    parts = rel.split("/")
    if any(part in ("", ".", "..") for part in parts):
        return False
    if parts[0] == "code-map":
        return len(parts) >= 2 and rel.endswith(".md")
    if parts[0] == "systems":
        return len(parts) == 2 and parts[1].endswith(".md") and not parts[1].startswith("CANDIDATES")
    return False


def _walk(root: Path, classify) -> tuple[list[str], list[dict[str, str]]]:
    files: list[str] = []
    skipped: list[dict[str, str]] = []
    if root.is_symlink() or not root.is_dir():
        return files, skipped
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        here = Path(dirpath)
        for name in list(dirnames):
            if (here / name).is_symlink():
                dirnames.remove(name)
                skipped.append({"path": (here / name).relative_to(root).as_posix(), "reason": SKIP_SYMLINK})
        dirnames.sort()
        for name in sorted(filenames):
            full = here / name
            rel = full.relative_to(root).as_posix()
            mode = os.lstat(full).st_mode
            if stat.S_ISLNK(mode):
                skipped.append({"path": rel, "reason": SKIP_SYMLINK})
            elif is_runtime_artifact(rel):
                skipped.append({"path": rel, "reason": SKIP_RUNTIME_ARTIFACT})
            elif not stat.S_ISREG(mode) or not classify(rel):
                skipped.append({"path": rel, "reason": SKIP_NOT_ALLOW_LISTED})
            else:
                files.append(rel)
    files.sort()
    return files, skipped


def walk_project(project_dir: Path) -> tuple[list[str], list[dict[str, str]]]:
    """Allow-listed knowledge files under *project_dir*, and everything else with its reason."""
    return _walk(Path(project_dir), is_allow_listed)


def is_allow_listed_backlog(rel: str) -> bool:
    """Whether a path relative to backlogs/ is a valid backlog.json or items/<n>.json file."""
    parts = rel.split("/")
    if len(parts) == 2:
        return is_safe_id(parts[0]) and parts[1] == "backlog.json"
    if len(parts) == 3:
        return is_safe_id(parts[0]) and parts[1] == "items" and bool(_BACKLOG_ITEM_FILE.fullmatch(parts[2]))
    return False


def count_proposals(backlogs_dir: Path, project_id: str) -> int:
    """Proposals wait for a decision on this computer, so no bundle holds them."""
    folder = Path(backlogs_dir) / project_id / "proposals"
    if folder.is_symlink() or not folder.is_dir():
        return 0
    return sum(1 for path in folder.iterdir() if _PROPOSAL_FILE.fullmatch(f"proposals/{path.name}"))


def walk_planning(planning_dir: Path) -> tuple[list[str], list[dict[str, str]]]:
    """Every regular planning file, minus runtime artifacts and symlinks."""
    return _walk(Path(planning_dir), lambda rel: True)


def walk_backlogs(backlogs_dir: Path) -> tuple[list[str], list[dict[str, str]]]:
    """Valid backlog metadata and item files under backlogs/, skipping locks, symlinks and stray files."""
    return _walk(Path(backlogs_dir), is_allow_listed_backlog)


def walk_project_backlog(backlogs_dir: Path, project_id: str) -> tuple[list[str], list[dict[str, str]]]:
    """Walk only one project's folder under backlogs/, returning paths relative to backlogs/."""
    proj_dir = Path(backlogs_dir) / project_id
    if not is_safe_id(project_id) or proj_dir.is_symlink() or not proj_dir.is_dir():
        return [], []
    rel_files, rel_skipped = _walk(proj_dir, lambda rel: is_allow_listed_backlog(f"{project_id}/{rel}"))
    # Left out on purpose and counted by count_proposals, so they are no skipped files.
    rel_skipped = [s for s in rel_skipped if not _PROPOSAL_FILE.fullmatch(s["path"])]
    return (
        [f"{project_id}/{rel}" for rel in rel_files],
        [{"path": f"{project_id}/{s['path']}", "reason": s["reason"]} for s in rel_skipped],
    )


READ_CHUNK = 64 * 1024
_DRIVE_LETTER = re.compile(r"^[A-Za-z]:")


def _reject(message: str, rule: str, **details: Any) -> ValidationError:
    return ValidationError(message, details={"rule": rule, **details})


class _ByteBudget:
    """One running total of bytes actually read from a bundle, checked against the cap."""

    def __init__(self, max_bytes: int) -> None:
        self.max_bytes = max_bytes
        self.total = 0

    def spend(self, count: int) -> None:
        self.total += count
        if self.total > self.max_bytes:
            raise _reject(
                f"The bundle holds more than {self.max_bytes} uncompressed bytes; raise {MAX_BYTES_ENV} to import it",
                "byte_cap", max_bytes=self.max_bytes,
            )


def stream_entry(zf: zipfile.ZipFile, info: zipfile.ZipInfo, budget: _ByteBudget) -> Iterator[bytes]:
    """Yield one entry in chunks, charging every byte to *budget*."""
    try:
        with zf.open(info) as fh:
            while chunk := fh.read(READ_CHUNK):
                budget.spend(len(chunk))
                yield chunk
    except ValidationError:
        raise
    except (zipfile.BadZipFile, zlib.error, EOFError, OSError, RuntimeError, NotImplementedError) as exc:
        raise _reject(f"Bundle entry {info.filename} cannot be read: {exc}", "unreadable_entry",
                      entry=info.filename) from exc


def read_entry(zf: zipfile.ZipFile, info: zipfile.ZipInfo, budget: _ByteBudget) -> bytes:
    return b"".join(stream_entry(zf, info, budget))


def _hash_entry(zf: zipfile.ZipFile, info: zipfile.ZipInfo, budget: _ByteBudget) -> tuple[str, int]:
    digest, size = hashlib.sha256(), 0
    for chunk in stream_entry(zf, info, budget):
        digest.update(chunk)
        size += len(chunk)
    return digest.hexdigest(), size


def _check_name(info: zipfile.ZipInfo) -> None:
    name = info.filename
    if name.startswith("/") or _DRIVE_LETTER.match(name) or "\\" in name:
        raise _reject(f"Bundle entry name {name!r} is absolute or not a POSIX path", "unsafe_name", entry=name)
    if any(part in ("", ".", "..") for part in name.split("/")):
        raise _reject(f"Bundle entry name {name!r} has an empty, '.' or '..' segment", "unsafe_name", entry=name)
    if stat.S_ISLNK(info.external_attr >> 16):
        raise _reject(f"Bundle entry {name!r} is a symlink", "symlink_entry", entry=name)


def _check_newer(raw: Any) -> None:
    """A newer bundle may not fit this CLI's manifest schema, so its version is checked before the schema."""
    if not isinstance(raw, dict) or raw.get("format") != FORMAT:
        return
    versions = [raw.get("format_version"), raw.get("store_schema_version")]
    if all(isinstance(v, int) and not isinstance(v, bool) for v in versions):
        _check_version_numbers(*versions)


def _check_versions(manifest: Manifest) -> None:
    if manifest.format != FORMAT:
        raise _reject(f"Not a cfab bundle: format is {manifest.format!r}", "format")
    _check_version_numbers(manifest.format_version, manifest.store_schema_version)
    if manifest.content == ["epic"] and manifest.format_version < EPIC_FORMAT_VERSION:
        raise _reject(
            f"An epic bundle needs format version {EPIC_FORMAT_VERSION} or later, "
            f"but this one has {manifest.format_version}",
            "version", bundle_version=manifest.format_version, required_version=EPIC_FORMAT_VERSION,
        )
    if "backlogs" in manifest.content and manifest.format_version < FULL_FORMAT_VERSION:
        raise _reject(
            f"A full backup bundle needs format version {FULL_FORMAT_VERSION} or later, "
            f"but this one has {manifest.format_version}",
            "version", bundle_version=manifest.format_version, required_version=FULL_FORMAT_VERSION,
        )


def _check_version_numbers(format_version: int, store_schema_version: int) -> None:
    from .. import manifest as store_manifest

    for label, theirs, ours in (
        ("format version", format_version, FORMAT_VERSION),
        ("store schema version", store_schema_version, store_manifest.STORE_SCHEMA_VERSION),
    ):
        if theirs > ours:
            raise _reject(
                f"This bundle has {label} {theirs}, but this cfab supports up to {ours}. "
                "Update cfab on this machine to import it.",
                "version", bundle_version=theirs, supported_version=ours,
            )


def _check_ids(manifest: Manifest) -> None:
    groups = [("project", [p.id for p in manifest.projects]), ("integration", [i.id for i in manifest.integrations])]
    if manifest.epic is not None:
        groups += [("epic", [manifest.epic.slug]), ("feature", [f.slug for f in manifest.epic.features]),
                   ("quest", [q.slug for q in manifest.epic.quests])]
    for kind, ids in groups:
        seen: set[str] = set()
        for item_id in ids:
            if not is_safe_id(item_id):
                raise _reject(f"Bundle {kind} id {item_id!r} is not a safe id", "unsafe_id", id=item_id)
            if item_id in seen:
                raise _reject(f"Bundle lists {kind} {item_id!r} twice", "duplicate_id", id=item_id)
            seen.add(item_id)


def _check_layout(manifest: Manifest, names: list[str]) -> None:
    project_ids = {p.id for p in manifest.projects}
    integration_ids = {i.id for i in manifest.integrations}
    for name in names:
        ref = parse_entry_name(name)
        if ref is None:
            raise _reject(f"Bundle entry {name!r} lies outside the bundle layout", "layout", entry=name)
        if ref.section == "project":
            if ref.id not in project_ids:
                raise _reject(f"Bundle entry {name!r} belongs to no listed project", "layout", entry=name)
            if ref.kind == "knowledge" and not is_allow_listed(ref.rel):
                raise _reject(f"Bundle entry {name!r} is not allow-listed knowledge", "allow_list", entry=name)
        elif ref.section == "integration":
            if ref.kind == "doc" and ref.id not in integration_ids:
                raise _reject(f"Bundle entry {name!r} belongs to no listed integration", "layout", entry=name)
        elif is_runtime_artifact(ref.rel):
            raise _reject(f"Bundle entry {name!r} is a runtime artifact", "runtime_artifact", entry=name)
        if ref.section == "planning" and manifest.planning is None:
            raise _reject("The bundle holds planning entries but its content omits planning", "content", entry=name)
        if ref.section == "backlogs" and manifest.backlogs is None:
            raise _reject("The bundle holds backlogs entries but its content omits backlogs", "content", entry=name)
        if ref.section == "epic":
            _check_epic_entry(manifest, ref, name)
    for project_id in project_ids:
        if project_entry_name(project_id) not in names:
            raise _reject(f"Bundle project {project_id!r} has no project.json", "layout", project_id=project_id)
    if bool(integration_ids) != (INTEGRATIONS_INDEX_NAME in names):
        raise _reject("The bundle's integrations index disagrees with its manifest", "layout")
    if manifest.epic is not None:
        _check_epic_files(manifest.epic, set(names))


def _check_epic_entry(manifest: Manifest, ref: EntryRef, name: str) -> None:
    if manifest.epic is None:
        raise _reject("The bundle holds epic entries but its manifest has no epic section", "content", entry=name)
    listed = {"feature": {f.slug for f in manifest.epic.features}, "quest": {q.slug for q in manifest.epic.quests}}
    if ref.kind in listed and ref.id not in listed[ref.kind]:
        raise _reject(f"Bundle entry {name!r} belongs to no listed {ref.kind}", "layout", entry=name)


def _check_epic_files(epic: ManifestEpic, names: set[str]) -> None:
    required = [(EPIC_JSON_NAME, "epic")]
    required += [(epic_feature_entry_name(f.slug, "feature.json"), f.slug) for f in epic.features]
    required += [(epic_quest_entry_name(q.slug, "quest.json"), q.slug) for q in epic.quests]
    for name, owner in required:
        if name not in names:
            raise _reject(f"The epic bundle has no {name}", "layout", entry=name, id=owner)


@dataclass
class ValidatedBundle:
    """A bundle that passed every rejection rule; entries are re-verified when read again."""

    path: Path
    manifest: Manifest
    names: list[str]
    limits: Limits

    def names_with_prefix(self, prefix: str) -> list[str]:
        return [name for name in self.names if name.startswith(prefix)]

    def read(self, name: str) -> bytes:
        return self.read_many([name])[name]

    def read_many(self, names: Iterable[str]) -> dict[str, bytes]:
        wanted = list(names)
        budget = _ByteBudget(self.limits.max_bytes)
        out: dict[str, bytes] = {}
        with zipfile.ZipFile(self.path) as zf:
            for name in wanted:
                data = read_entry(zf, zf.getinfo(name), budget)
                expected = self.manifest.files[name]
                if hashlib.sha256(data).hexdigest() != expected.sha256 or len(data) != expected.size:
                    raise _reject(f"Bundle entry {name} changed since it was validated", "checksum", entry=name)
                out[name] = data
        return out

    def extract(self, prefix: str, dest: Path) -> list[str]:
        """Write every entry under *prefix* below *dest*, verifying each one again while it is written."""
        written = []
        budget = _ByteBudget(self.limits.max_bytes)
        with zipfile.ZipFile(self.path) as zf:
            for name in self.names_with_prefix(prefix):
                rel = name[len(prefix):]
                target = dest / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                digest, size = hashlib.sha256(), 0
                with open(target, "wb") as fh:
                    for chunk in stream_entry(zf, zf.getinfo(name), budget):
                        digest.update(chunk)
                        size += len(chunk)
                        fh.write(chunk)
                    fh.flush()
                    os.fsync(fh.fileno())
                expected = self.manifest.files[name]
                if digest.hexdigest() != expected.sha256 or size != expected.size:
                    raise _reject(f"Bundle entry {name} changed since it was validated", "checksum", entry=name)
                written.append(rel)
        return written

    def json_entry(self, name: str) -> Any:
        return json.loads(self.read(name).decode("utf-8"))


def open_bundle(path: Path, limits: Optional[Limits] = None) -> ValidatedBundle:
    """Validate an untrusted bundle without extracting or writing anything."""
    caps = limits or globals()["limits"]()
    try:
        zf = zipfile.ZipFile(path)
    except (zipfile.BadZipFile, OSError, ValueError) as exc:
        raise _reject(f"{path} is not a readable zip file: {exc}", "not_a_zip") from exc
    with zf:
        infos = [info for info in zf.infolist() if not info.is_dir()]
        if len(infos) > caps.max_entries:
            raise _reject(f"The bundle holds {len(infos)} entries, more than the cap of {caps.max_entries}; "
                          f"raise {MAX_ENTRIES_ENV} to import it", "entry_cap", max_entries=caps.max_entries)
        if sum(info.file_size for info in infos) > caps.max_bytes:
            raise _reject(f"The bundle declares more than {caps.max_bytes} uncompressed bytes; "
                          f"raise {MAX_BYTES_ENV} to import it", "byte_cap", max_bytes=caps.max_bytes)
        seen: set[str] = set()
        for info in infos:
            _check_name(info)
            if info.filename in seen:
                raise _reject(f"Bundle entry {info.filename!r} appears twice", "duplicate_entry", entry=info.filename)
            seen.add(info.filename)
        if MANIFEST_NAME not in seen:
            raise _reject(f"The bundle has no {MANIFEST_NAME}", "manifest_missing")
        budget = _ByteBudget(caps.max_bytes)
        try:
            raw_manifest = json.loads(read_entry(zf, zf.getinfo(MANIFEST_NAME), budget).decode("utf-8"))
        except (UnicodeDecodeError, ValueError) as exc:
            raise _reject(f"The bundle's {MANIFEST_NAME} is not valid JSON: {exc}", "manifest_schema") from exc
        _check_newer(raw_manifest)
        manifest = parse_manifest(raw_manifest)
        _check_versions(manifest)
        _check_ids(manifest)
        names = [info.filename for info in infos if info.filename != MANIFEST_NAME]
        unlisted = sorted(set(names) - set(manifest.files))
        missing = sorted(set(manifest.files) - set(names))
        if unlisted or missing:
            raise _reject("The bundle's entries do not match its manifest files table", "files_table",
                          unlisted=unlisted[:20], missing=missing[:20])
        _check_layout(manifest, names)
        digests: dict[str, str] = {}
        contents: dict[str, bytes] = {}
        for info in infos:
            if info.filename == MANIFEST_NAME:
                continue
            expected = manifest.files[info.filename]
            keep = _keeps_content(parse_entry_name(info.filename))
            if keep or info.filename.endswith(".json"):
                data = read_entry(zf, info, budget)
                sha, size = hashlib.sha256(data).hexdigest(), len(data)
            else:
                data = None
                sha, size = _hash_entry(zf, info, budget)
            if size != expected.size or sha != expected.sha256:
                raise _reject(f"Bundle entry {info.filename} does not match its sha256 or size", "checksum",
                              entry=info.filename)
            digests[info.filename] = sha if data is None else file_digest(info.filename, data)
            if keep:
                contents[info.filename] = data
    _check_hashes(manifest, digests, contents)
    _check_project_entries(manifest, contents)
    _check_planning(manifest, contents)
    _check_backlogs(manifest, contents)
    _check_slugs(contents)
    _check_epic(manifest, contents)
    return ValidatedBundle(Path(path), manifest, names, caps)


PLANNING_REGISTRY_FILES = ("epics.json", "epic.json", "feature.json", "quest.json")


def _keeps_content(ref: EntryRef) -> bool:
    """The entries later checks parse: registry entries, index files, planning registries and backlogs."""
    if ref.section in ("integration", "backlogs"):
        return True
    if ref.section == "project":
        return ref.kind == "registry" or ref.rel == "index.json"
    return is_planning_registry(ref.rel)


def is_planning_registry(rel: str) -> bool:
    return rel.rsplit("/", 1)[-1] in PLANNING_REGISTRY_FILES


def parsed_json(data: Optional[bytes]) -> Any:
    if data is None:
        return None
    try:
        return json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return None


def _check_project_entries(manifest: Manifest, contents: dict[str, bytes]) -> None:
    """Each project.json must be the registry entry the manifest describes, so preview shows what apply writes."""
    for project in manifest.projects:
        entry = parsed_json(contents.get(project_entry_name(project.id)))
        if not isinstance(entry, dict) or entry.get("id") != project.id:
            raise _reject(f"Bundle project {project.id!r} has a project.json that is not its registry entry",
                          "project_entry", project_id=project.id)
        if entry.get("path") is not None and not isinstance(entry["path"], str):
            raise _reject(f"Bundle project {project.id!r} has a project.json whose path is not a string",
                          "project_entry", project_id=project.id)
        described = project_item(entry, project.content_hash, project.file_count)
        differing = [key for key in ("name", "indexed_at", "git_commit", "branch", "git_remote")
                     if described[key] != getattr(project, key)]
        if differing:
            raise _reject(f"Bundle project {project.id!r}'s project.json disagrees with its manifest entry "
                          f"on {', '.join(differing)}", "project_entry", project_id=project.id, fields=differing)
        index = parsed_json(contents.get(knowledge_entry_name(project.id, "index.json")))
        if isinstance(index, dict) and "path" in index:
            raise _reject(f"Bundle project {project.id!r} has an index.json that carries a machine path",
                          "project_entry", project_id=project.id)


def _check_planning(manifest: Manifest, contents: dict[str, bytes]) -> None:
    if manifest.planning is None:
        return
    entries = {name: f for name, f in manifest.files.items() if name.startswith(PLANNING_PREFIX)}
    epics_name = planning_entry_name("epics.json")
    if epics_name not in entries:
        raise _reject(f"The bundle's content includes planning but it has no {epics_name}", "content")
    data = parsed_json(contents.get(epics_name))
    epics = data.get("epics") if isinstance(data, dict) else None
    epic_count = len([e for e in epics if isinstance(e, dict)]) if isinstance(epics, list) else 0
    declared = manifest.planning
    if (declared.file_count, declared.bytes, declared.epic_count) != (
        len(entries), sum(f.size for f in entries.values()), epic_count
    ):
        raise _reject("The bundle's planning section disagrees with its planning entries", "content")


def validate_backlog_entry(name: str, raw: bytes | None) -> tuple[EntryRef, dict[str, Any]]:
    """Validate one serialized backlog file against bundle import rules, returning (ref, parsed_dict)."""
    from . import backlog as bl
    from ..validation.errors import ValidationError as _ValidationError

    ref = parse_entry_name(name)
    if ref is None or ref.section != "backlogs" or ref.id is None or not is_safe_id(ref.id):
        raise _reject(f"Bundle entry {name!r} is not a valid backlog file", "backlog_entry", entry=name)
    data = parsed_json(raw)
    if not isinstance(data, dict):
        raise _reject(f"Bundle backlog file {name!r} is not a JSON object", "backlog_entry", entry=name)
    schema_ver = data.get("schema_version")
    if isinstance(schema_ver, bool) or not isinstance(schema_ver, int) or schema_ver < 1:
        raise _reject(f"Bundle backlog file {name!r} has an invalid schema_version", "backlog_entry", entry=name)
    if schema_ver > bl.SCHEMA_VERSION:
        raise _reject(
            f"Bundle backlog file {name!r} has schema_version {schema_ver}; update cfab on this machine",
            "version", entry=name,
        )
    if ref.kind == "backlog_meta":
        if data.get("project_id") not in (None, ref.id):
            raise _reject(f"Bundle backlog meta {name!r} disagrees with folder {ref.id!r}", "backlog_entry", entry=name)
        nxt = data.get("next_number")
        if nxt is not None and (isinstance(nxt, bool) or not isinstance(nxt, int) or nxt < 1):
            raise _reject(f"Bundle backlog meta {name!r} has an invalid next_number", "backlog_entry", entry=name)
    elif ref.kind == "backlog_item":
        m = _BACKLOG_ITEM_FILE.fullmatch(ref.rel.split("/", 1)[1])
        expected_num = int(m.group(1)) if m else -1
        raw_num = data.get("number")
        if isinstance(raw_num, bool) or not isinstance(raw_num, int) or raw_num != expected_num:
            raise _reject(
                f"Bundle backlog item {name!r} has number {raw_num!r}, expected {expected_num}",
                "backlog_entry", entry=name,
            )
        if not isinstance(data.get("uid"), str) or not bl.UID_RE.fullmatch(data["uid"]):
            raise _reject(f"Bundle backlog item {name!r} has an invalid uid", "backlog_entry", entry=name)
        if data.get("type") not in bl.TYPES or data.get("impact") not in bl.IMPACTS or data.get("state") not in bl.STATES:
            raise _reject(f"Bundle backlog item {name!r} has an invalid type, impact, or state", "backlog_entry", entry=name)
        if "type_sure" in data and not isinstance(data.get("type_sure"), bool):
            raise _reject(f"Bundle backlog item {name!r} has a non-boolean type_sure", "backlog_entry", entry=name)
        if not isinstance(data.get("title"), str) or not data["title"].strip():
            raise _reject(f"Bundle backlog item {name!r} is missing a title", "backlog_entry", entry=name)
        merged_into = data.get("merged_into")
        if merged_into is not None and (isinstance(merged_into, bool) or not isinstance(merged_into, int) or merged_into < 1):
            raise _reject(f"Bundle backlog item {name!r} has an invalid merged_into", "backlog_entry", entry=name)
        state = data.get("state")
        plan = data.get("plan")
        if state == "planned":
            if (
                not isinstance(plan, dict)
                or not isinstance(plan.get("epic"), str)
                or not is_safe_id(plan["epic"])
                or not isinstance(plan.get("feature"), str)
                or not is_safe_id(plan["feature"])
            ):
                raise _reject(f"Bundle backlog item {name!r} has an invalid plan reference", "backlog_entry", entry=name)
        elif plan is not None:
            raise _reject(f"Bundle backlog item {name!r} in state {state!r} must have plan null", "backlog_entry", entry=name)

        resolution = data.get("resolution")
        if state in ("fixed", "dismissed"):
            if not isinstance(resolution, dict) or resolution.get("kind") != state:
                raise _reject(f"Bundle backlog item {name!r} in state {state!r} requires resolution with kind {state!r}", "backlog_entry", entry=name)
            res_feat = resolution.get("feature")
            if res_feat is not None:
                if (
                    not isinstance(res_feat, dict)
                    or not isinstance(res_feat.get("epic"), str)
                    or not is_safe_id(res_feat["epic"])
                    or not isinstance(res_feat.get("feature"), str)
                    or not is_safe_id(res_feat["feature"])
                ):
                    raise _reject(f"Bundle backlog item {name!r} has an invalid resolution.feature", "backlog_entry", entry=name)
            res_commit = resolution.get("commit")
            if res_commit is not None and (not isinstance(res_commit, str) or not bl.HEX_SHA_RE.fullmatch(res_commit)):
                raise _reject(f"Bundle backlog item {name!r} has an invalid resolution.commit", "backlog_entry", entry=name)
            res_imp = resolution.get("impact")
            if res_imp is not None and res_imp not in bl.IMPACTS:
                raise _reject(f"Bundle backlog item {name!r} has an invalid resolution.impact", "backlog_entry", entry=name)
        elif resolution is not None:
            raise _reject(f"Bundle backlog item {name!r} in state {state!r} must have resolution null", "backlog_entry", entry=name)

        def _check_place_obj(place_obj: Any, label: str) -> None:
            if place_obj is None:
                return
            if not isinstance(place_obj, dict):
                raise _reject(f"Bundle backlog item {name!r} has an invalid {label}", "backlog_entry", entry=name)
            p_path = place_obj.get("path")
            if p_path is not None:
                try:
                    bl.validate_place_path(p_path)
                except _ValidationError:
                    raise _reject(f"Bundle backlog item {name!r} has an invalid {label}.path", "backlog_entry", entry=name)
            p_line = place_obj.get("line")
            if p_line is not None and (isinstance(p_line, bool) or not isinstance(p_line, int) or p_line < 1):
                raise _reject(f"Bundle backlog item {name!r} has an invalid {label}.line", "backlog_entry", entry=name)
            p_sym = place_obj.get("symbol")
            if p_sym is not None and not isinstance(p_sym, str):
                raise _reject(f"Bundle backlog item {name!r} has an invalid {label}.symbol", "backlog_entry", entry=name)
            p_commit = place_obj.get("commit")
            if p_commit is not None and (not isinstance(p_commit, str) or not bl.HEX_SHA_RE.fullmatch(p_commit)):
                raise _reject(f"Bundle backlog item {name!r} has an invalid {label}.commit", "backlog_entry", entry=name)

        _check_place_obj(data.get("place"), "place")

        last_check = data.get("last_check")
        if last_check is not None:
            if not isinstance(last_check, dict):
                raise _reject(f"Bundle backlog item {name!r} has an invalid last_check", "backlog_entry", entry=name)
            if last_check.get("result") not in bl.CHECK_RESULTS:
                raise _reject(f"Bundle backlog item {name!r} has an invalid last_check.result", "backlog_entry", entry=name)
            lc_commit = last_check.get("commit")
            if lc_commit is not None and (not isinstance(lc_commit, str) or not bl.HEX_SHA_RE.fullmatch(lc_commit)):
                raise _reject(f"Bundle backlog item {name!r} has an invalid last_check.commit", "backlog_entry", entry=name)

        if "maybe_same_as" in data:
            msa = data.get("maybe_same_as")
            if not isinstance(msa, list) or any(isinstance(x, bool) or not isinstance(x, int) or x < 1 for x in msa):
                raise _reject(f"Bundle backlog item {name!r} has an invalid maybe_same_as", "backlog_entry", entry=name)

        if "history" in data:
            hist = data.get("history")
            if not isinstance(hist, list):
                raise _reject(f"Bundle backlog item {name!r} has an invalid history", "backlog_entry", entry=name)
            for h_entry in hist:
                if not isinstance(h_entry, dict) or h_entry.get("action") not in bl.HISTORY_ACTIONS:
                    raise _reject(f"Bundle backlog item {name!r} has an invalid history entry", "backlog_entry", entry=name)

        if "sightings" in data:
            sightings = data.get("sightings")
            if not isinstance(sightings, list):
                raise _reject(f"Bundle backlog item {name!r} has an invalid sightings list", "backlog_entry", entry=name)
            for sighting in sightings:
                if not isinstance(sighting, dict):
                    raise _reject(f"Bundle backlog item {name!r} has a non-object sighting", "backlog_entry", entry=name)
                if sighting.get("how") not in bl.HOW_VALUES:
                    raise _reject(f"Bundle backlog item {name!r} has an invalid sighting.how", "backlog_entry", entry=name)
                s_chk = sighting.get("check")
                if s_chk is not None and s_chk not in bl.CHECKS:
                    raise _reject(f"Bundle backlog item {name!r} has an invalid sighting.check", "backlog_entry", entry=name)
                s_src = sighting.get("source")
                if not isinstance(s_src, dict) or s_src.get("kind") not in bl.SOURCE_KINDS:
                    raise _reject(f"Bundle backlog item {name!r} has an invalid sighting.source", "backlog_entry", entry=name)
                s_imp = sighting.get("impact")
                if s_imp is not None and s_imp not in bl.IMPACTS:
                    raise _reject(f"Bundle backlog item {name!r} has an invalid sighting.impact", "backlog_entry", entry=name)
                _check_place_obj(sighting.get("place"), "sighting.place")
    return ref, data


def _check_backlogs(manifest: Manifest, contents: dict[str, bytes]) -> None:
    if manifest.backlogs is None:
        return
    entries = {name: f for name, f in manifest.files.items() if name.startswith(BACKLOGS_PREFIX)}
    projects_seen: set[str] = set()
    item_count = 0
    for name in sorted(entries):
        ref, _data = validate_backlog_entry(name, contents.get(name))
        assert ref.id is not None
        projects_seen.add(ref.id)
        if ref.kind == "backlog_item":
            item_count += 1
    declared = manifest.backlogs
    if (declared.project_count, declared.item_count, declared.file_count, declared.bytes) != (
        len(projects_seen), item_count, len(entries), sum(f.size for f in entries.values())
    ):
        raise _reject("The bundle's backlogs section disagrees with its backlogs entries", "content")


def _epic_object(contents: dict[str, bytes], name: str) -> dict[str, Any]:
    data = parsed_json(contents.get(name))
    if not isinstance(data, dict):
        raise _reject(f"Bundle entry {name} is not a JSON object", "epic_entry", entry=name)
    return data


def _listed_slugs(epic_json: dict[str, Any], key: str) -> list[str]:
    entries = epic_json.get(key)
    if not isinstance(entries, list):
        raise _reject(f"The bundle's {EPIC_JSON_NAME} {key} is not a list", "epic_entry", key=key)
    slugs = [entry.get("slug") if isinstance(entry, dict) else None for entry in entries]
    if not all(isinstance(slug, str) for slug in slugs):
        raise _reject(f"The bundle's {EPIC_JSON_NAME} {key} hold an entry without a text slug", "epic_entry", key=key)
    return slugs


def _quest_ref_slugs(feature: dict[str, Any]) -> list[str]:
    refs = feature.get("quest_refs")
    if not isinstance(refs, list):
        return []
    return [r["slug"] for r in refs if isinstance(r, dict) and isinstance(r.get("slug"), str)]


def _check_epic(manifest: Manifest, contents: dict[str, bytes]) -> None:
    """An epic's JSON must match its manifest and close over its quests, so preview shows what apply writes."""
    epic = manifest.epic
    if epic is None:
        return
    epic_json = _epic_object(contents, EPIC_JSON_NAME)
    if epic_json.get("slug") != epic.slug or epic_json.get("name") != epic.name:
        raise _reject(f"The bundle's {EPIC_JSON_NAME} is not epic {epic.slug!r} as the manifest names it",
                      "epic_entry", entry=EPIC_JSON_NAME)
    items = [("feature", f, epic_feature_entry_name) for f in epic.features]
    items += [("quest", q, epic_quest_entry_name) for q in epic.quests]
    parsed: dict[str, dict[str, Any]] = {}
    for kind, item, name_of in items:
        name = name_of(item.slug, f"{kind}.json")
        data = _epic_object(contents, name)
        if data.get("slug") != item.slug:
            raise _reject(f"Bundle entry {name} has slug {data.get('slug')!r}, not its folder {item.slug!r}",
                          "epic_entry", entry=name)
        described = epic_item_fields(data)
        differing = [key for key in EPIC_ITEM_FIELDS if described[key] != getattr(item, key)]
        if differing:
            raise _reject(f"Bundle {kind} {item.slug!r} disagrees with its manifest entry on {', '.join(differing)}",
                          "manifest_entry", id=item.slug, fields=differing)
        if kind == "feature":
            parsed[item.slug] = data
    for key, bundled in (("features", [f.slug for f in epic.features]), ("quests", [q.slug for q in epic.quests])):
        listed = _listed_slugs(epic_json, key)
        if len(listed) != len(set(listed)) or set(listed) != set(bundled):
            raise _reject(f"The bundle's {EPIC_JSON_NAME} {key} are not exactly the bundled {key}",
                          "epic_entry", key=key)
    quest_slugs = {q.slug for q in epic.quests}
    for feature in epic.features:
        missing = [q for q in dict.fromkeys(_quest_ref_slugs(parsed[feature.slug])) if q not in quest_slugs]
        if missing:
            raise _reject(f"Bundle feature {feature.slug!r} needs quests the bundle does not hold: "
                          f"{', '.join(missing)}", "quest_closure", feature=feature.slug, missing=missing)
    for kind, item, name_of in items:
        prefix = name_of(item.slug, "")
        sizes = [f.size for name, f in manifest.files.items() if name.startswith(prefix)]
        if (item.file_count, item.bytes) != (len(sizes), sum(sizes)):
            raise _reject(f"Bundle {kind} {item.slug!r}'s file_count or bytes disagree with its entries", "content",
                          id=item.slug)


def _unsafe_slugs(value: Any) -> Iterator[str]:
    if isinstance(value, list):
        for item in value:
            yield from _unsafe_slugs(item)
    elif isinstance(value, dict):
        for key, item in value.items():
            is_slug = key == "slug" or (key.endswith("_slug") and item != "")
            if is_slug and isinstance(item, str) and not is_safe_id(item):
                yield item
            yield from _unsafe_slugs(item)


def unsafe_slug(value: Any) -> Optional[str]:
    return next(_unsafe_slugs(value), None)


def _check_slugs(contents: dict[str, bytes]) -> None:
    """Stored slugs become path segments for later verbs, so one that could leave its directory is refused."""
    for name, data in contents.items():
        ref = parse_entry_name(name)
        if ref.section in ("integration", "backlogs"):
            continue
        bad = unsafe_slug(parsed_json(data))
        if bad is not None:
            raise _reject(f"Bundle entry {name} holds the unsafe slug {bad!r}", "unsafe_slug", entry=name, slug=bad)


def _check_hashes(manifest: Manifest, digests: dict[str, str], contents: dict[str, bytes]) -> None:
    for project in manifest.projects:
        prefix = knowledge_entry_name(project.id, "")
        pairs = [(name[len(prefix):], digest) for name, digest in digests.items() if name.startswith(prefix)]
        if hash_digests(pairs) != project.content_hash or len(pairs) != project.file_count:
            raise _reject(f"Project {project.id}'s content_hash or file_count does not match its files",
                          "content_hash", project_id=project.id)
    if not manifest.integrations:
        return
    try:
        index = json.loads(contents[INTEGRATIONS_INDEX_NAME].decode("utf-8"))
        entries = {e["id"]: e for e in index["integrations"] if isinstance(e, dict) and "id" in e}
    except (KeyError, TypeError, UnicodeDecodeError, ValueError) as exc:
        raise _reject(f"The bundle's {INTEGRATIONS_INDEX_NAME} is malformed: {exc}", "layout") from exc
    for integration in manifest.integrations:
        entry = entries.get(integration.id)
        doc = contents.get(integration_doc_entry_name(integration.id))
        if entry is None or integration_hash(integration.id, entry, doc) != integration.content_hash:
            raise _reject(f"Integration {integration.id}'s content_hash does not match its files",
                          "content_hash", integration_id=integration.id)
