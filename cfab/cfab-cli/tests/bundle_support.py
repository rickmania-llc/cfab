"""Shared helpers for the knowledge export/import test files (not collected by pytest)."""

from __future__ import annotations

from typing import Any, Optional

import pytest

from tests.paths_support import build_keyword_index, envelope, invoke, tree_bytes, write_local_config  # noqa: F401

BUNDLE_ENV_VARS = ("CFAB_BUNDLE_PASSWORD", "CFAB_BUNDLE_MAX_BYTES", "CFAB_BUNDLE_MAX_ENTRIES")

HASH_A = "sha256:" + "a" * 64


@pytest.fixture(autouse=True)
def clean_bundle_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in BUNDLE_ENV_VARS:
        monkeypatch.delenv(name, raising=False)


def manifest_project(project_id: str = "alpha", **overrides: Any) -> dict[str, Any]:
    item = {
        "id": project_id,
        "name": project_id.capitalize(),
        "indexed_at": "2026-05-01T10:00:00Z",
        "git_commit": "abc123",
        "branch": "main",
        "git_remote": f"git@example.com:o/{project_id}.git",
        "content_hash": HASH_A,
        "file_count": 2,
    }
    item.update(overrides)
    return item


def manifest_dict(**overrides: Any) -> dict[str, Any]:
    data = {
        "format": "cfab-bundle",
        "format_version": 1,
        "store_schema_version": 1,
        "cfab_version": "0.1.0",
        "exported_at": "2026-05-02T00:00:00Z",
        "content": ["knowledge"],
        "projects": [manifest_project()],
        "integrations": [],
        "planning": None,
        "files": {
            "projects/alpha/project.json": {"sha256": "b" * 64, "size": 10},
            "projects/alpha/knowledge/overview.md": {"sha256": "c" * 64, "size": 5},
        },
    }
    data.update(overrides)
    return data


def put_bytes(path, data: bytes = b"x"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


STORE_ARTIFACTS = (
    "knowledge/.path-migration.json", "knowledge.db", "embeddings.npz", "reindex-journal/1-2.json", "manifest.json",
    "planning/epics.json", "planning/epics/e1/overview.md", "factory/runs/r1/run-state.json", "trees/cfab-1/x.md",
    ".import-staging/records/s1.json", ".import-staging/s1/new/overview.md", "systems/index.json.lock",
)


def seed_walker_project(root):
    """A project directory holding every kind of file the knowledge walker must sort."""
    project = root / "knowledge" / "projects" / "alpha"
    for rel in (
        "index.json", "overview.md", "tech-stack.md", "code-map/index.md", "code-map/src/api/index.md",
        "code-map/a/b/c/d/index.md", "systems/search.md", "systems/CANDIDATES.json",
        "systems/CANDIDATES-old.md", "systems/sub/deep.md", "DIFF.md", "test-config.json",
        "code-map/notes.txt", "index.json.lock", "overview.md.tmp", "systems/search.md.bak",
    ):
        put_bytes(project / rel, f"content of {rel}".encode())
    for rel in STORE_ARTIFACTS:
        put_bytes(root / rel, f"store artifact {rel}".encode())
        put_bytes(project / rel, f"store artifact {rel}".encode())
    outside_file = put_bytes(root / "outside" / "secret.md", b"SECRET-OUTSIDE")
    put_bytes(root / "outside-dir" / "x.md", b"SECRET-OUTSIDE")
    (project / "systems" / "evil.md").symlink_to(outside_file)
    (project / "code-map" / "link").symlink_to(root / "outside-dir", target_is_directory=True)
    return project


def seed_walker_planning(root):
    """A planning directory with an archived epic, a factory run, runtime artifacts and symlinks."""
    planning = root / "planning"
    for rel in (
        "epics.json", "epics/e1/epic.json", "epics/e1/features/f1/feature.json",
        "epics/e1/features/f1/factory-runs/run1/qc-report.md", "epics/e1/features/f1/notes.bin",
        "epics/e1/features/f1/feature.json.lock", "epics/e1/x.tmp", "epics/e1/epic.json.bak",
    ):
        put_bytes(planning / rel, f"content of {rel}".encode())
    put_bytes(planning / "epics" / "old" / "epic.json", b'{"slug": "old", "status": "archived"}\n')
    put_bytes(root / "knowledge" / "projects.json", b'{"projects": []}\n')
    outside_file = put_bytes(root / "outside" / "o.md", b"OUTSIDE")
    put_bytes(root / "outside-dir" / "y.md", b"OUTSIDE")
    (planning / "epics" / "e1" / "link.md").symlink_to(outside_file)
    (planning / "epics" / "linkdir").symlink_to(root / "outside-dir", target_is_directory=True)
    return planning


def set_lock_timeout(monkeypatch: pytest.MonkeyPatch, seconds: float) -> None:
    from cfab_cli.engine import transaction

    monkeypatch.setattr(transaction, "_LOCK_TIMEOUT", seconds)


def release_later(handle, delay: float, before_release=None):
    """Release *handle* from a timer thread after *delay*, running *before_release* while it is still held."""
    import threading

    def run():
        if before_release is not None:
            before_release()
        handle.release()

    timer = threading.Timer(delay, run)
    timer.start()
    return timer


def body_file(tmp_path, text: str = "# Doc\n\nBody.\n", name: str = "body.md"):
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return str(path)


MARKER = {
    "version": 1,
    "migrated_at": "2026-01-01T00:00:00Z",
    "legacy_roots": {},
    "git_remotes_captured": [],
    "overrides_written": [],
    "missing_locally": [],
}


def write_json_file(path, data) -> None:
    import json

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def write_registry(cfab_dir, entries, legacy_roots=None) -> None:
    write_json_file(cfab_dir / "knowledge" / "projects.json", {"projects": entries})
    write_json_file(cfab_dir / "knowledge" / ".path-migration.json",
                    {**MARKER, "legacy_roots": legacy_roots or {}})


def project_dir(cfab_dir, project_id):
    return cfab_dir / "knowledge" / "projects" / project_id


def put_text(path, text: str):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def seed_export_store(cfab_dir) -> None:
    """alpha (active, three allow-listed files and a CANDIDATES.json) and beta (archived, one file)."""
    write_registry(cfab_dir, [
        {"id": "alpha", "display_name": "Alpha", "path": "alpha-repo", "status": "active",
         "indexed_at": "2026-05-01T10:00:00Z", "git_commit": "abc123", "branch": "main"},
        {"id": "beta", "display_name": "Beta", "path": "beta-repo", "status": "archived",
         "indexed_at": "2026-05-01T10:00:00Z"},
    ])
    alpha = project_dir(cfab_dir, "alpha")
    put_text(alpha / "overview.md", "# Alpha\n\nOverview.\n")
    write_json_file(alpha / "index.json", {"files": [], "components": []})
    put_text(alpha / "code-map" / "index.md", "# Code map\n")
    write_json_file(alpha / "systems" / "CANDIDATES.json", {"candidates": []})
    put_text(project_dir(cfab_dir, "beta") / "overview.md", "# Beta\n")


def read_zip(path) -> dict:
    import zipfile

    with zipfile.ZipFile(path) as zf:
        return {info.filename: zf.read(info.filename) for info in zf.infolist()}


def zip_manifest(path) -> dict:
    import json

    return json.loads(read_zip(path)["manifest.json"])


def export(cfab_dir, out, *flags):
    return invoke(cfab_dir, ["export", *flags, "--out", str(out)])


SHARD_TOKEN = "/home/stranger/elsewhere/file.py:12"


def seed_planning(cfab_dir) -> None:
    """epics.json listing e1 and archived old, a shard with an unmappable path, a factory run and a lock sidecar."""
    planning = cfab_dir / "planning"
    write_json_file(planning / "epics.json", {"version": "1.0", "epics": [
        {"slug": "e1", "name": "Epic One", "status": "active", "updated_at": "2026-01-02T00:00:00Z"},
        {"slug": "old", "name": "Old", "status": "archived", "updated_at": "2026-03-01T00:00:00Z"},
    ]})
    write_json_file(planning / "epics" / "e1" / "epic.json", {"slug": "e1", "status": "active"})
    put_text(planning / "epics" / "e1" / "quests" / "q1" / "shards" / "s1.md", f"# Shard\n\nSee {SHARD_TOKEN}\n")
    put_text(planning / "epics" / "e1" / "features" / "f1" / "factory-runs" / "run1" / "qc-report.md", "# QC\n")
    write_json_file(planning / "epics" / "old" / "epic.json", {"slug": "old", "status": "archived"})
    put_text(planning / "epics" / "e1" / "features" / "f1" / "feature.json.lock", "")


def seed_integration(cfab_dir, integration_id, projects, doc="# Integration\n", **fields) -> None:
    import json

    index = cfab_dir / "knowledge" / "integrations" / "index.json"
    data = json.loads(index.read_text()) if index.exists() else {"integrations": []}
    data["integrations"].append({
        "id": integration_id, "name": integration_id, "projects": projects, "type": "rest_api",
        "status": "active", "updated_at": "2026-05-01T00:00:00Z", "documented_at": "2026-04-01T00:00:00Z",
        **fields,
    })
    write_json_file(index, data)
    put_text(cfab_dir / "knowledge" / "integrations" / f"{integration_id}.md", doc)


def seed_bundle_store(cfab_dir, with_integration: bool = False) -> None:
    """alpha (overview.md, index.json), beta when an integration is wanted, and a planning tree."""
    entries = [{"id": "alpha", "display_name": "Alpha", "path": "alpha-repo", "indexed_at": "2026-05-01T10:00:00Z"}]
    if with_integration:
        entries.append({"id": "beta", "display_name": "Beta", "path": "beta-repo", "indexed_at": "2026-05-01T10:00:00Z"})
    write_registry(cfab_dir, entries)
    put_text(project_dir(cfab_dir, "alpha") / "overview.md", "# Alpha\n\nOverview of alpha.\n")
    write_json_file(project_dir(cfab_dir, "alpha") / "index.json", {"files": [], "components": []})
    if with_integration:
        put_text(project_dir(cfab_dir, "beta") / "overview.md", "# Beta\n")
        seed_integration(cfab_dir, "alpha-beta", ["alpha", "beta"], doc="# Alpha-Beta\n")
    seed_planning(cfab_dir)


def make_bundle(cfab_dir, out, *flags, with_integration: bool = False, planning: bool = True):
    """Seed the bundle store and export it to *out* (a real, valid bundle)."""
    seed_bundle_store(cfab_dir, with_integration=with_integration)
    projects = "alpha,beta" if with_integration else "alpha"
    args = ["--projects", projects, *(["--include-planning"] if planning else []), *flags]
    result = export(cfab_dir, out, *args)
    assert result.exit_code == 0, result.stdout
    return out


def zip_items(path) -> list:
    """Every (ZipInfo, bytes) pair of a zip, in order."""
    import zipfile

    with zipfile.ZipFile(path) as zf:
        return [(info, zf.read(info.filename)) for info in zf.infolist()]


def build_zip(path, items) -> None:
    """Write (name or ZipInfo, bytes) pairs into a zip, duplicates and odd names included."""
    import warnings
    import zipfile

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
            for name, data in items:
                if isinstance(name, zipfile.ZipInfo):
                    zf.writestr(name, data)
                else:
                    zf.writestr(name, data)


def file_item(data: bytes) -> dict:
    import hashlib

    return {"sha256": hashlib.sha256(data).hexdigest(), "size": len(data)}


def tamper(src, dst, *, manifest=None, drop=(), add=(), replace=None, list_added: bool = True):
    """Copy a bundle with one change: edit the manifest, drop entries, add (name, bytes) or replace bytes."""
    import json

    items = [(info.filename, data) for info, data in zip_items(src)]
    manifest_data = json.loads(dict(items)["manifest.json"])
    items = [(n, d) for n, d in items if n != "manifest.json" and n not in drop]
    if replace:
        items = [(n, replace.get(n, d)) for n, d in items]
    for name, data in add:
        items.append((name, data))
        entry_name = name.filename if hasattr(name, "filename") else name
        if list_added and not entry_name.endswith("/"):
            manifest_data["files"][entry_name] = file_item(data)
    if manifest is not None:
        manifest_data = manifest(manifest_data) or manifest_data
    build_zip(dst, items + [("manifest.json", json.dumps(manifest_data, indent=2).encode())])
    return dst


def lie_about_size(src, dst, name: str, real: bytes, declared: int):
    """Store *real* under *name* while the zip headers and the files table declare *declared* bytes."""
    import struct

    tamper(src, dst, replace={name: real},
           manifest=lambda m: m["files"].__setitem__(name, {"sha256": file_item(real)["sha256"], "size": declared}))
    blob = bytearray(dst.read_bytes())
    encoded = name.encode()
    for signature, size_offset, name_len_offset, header_len in ((b"PK\x03\x04", 22, 26, 30), (b"PK\x01\x02", 24, 28, 46)):
        start = 0
        while (index := blob.find(signature, start)) >= 0:
            name_len = struct.unpack_from("<H", blob, index + name_len_offset)[0]
            if bytes(blob[index + header_len:index + header_len + name_len]) == encoded:
                struct.pack_into("<I", blob, index + size_offset, declared)
            start = index + 4
    dst.write_bytes(bytes(blob))
    return dst


class Crash(BaseException):
    """Stands in for a kill: the verb's ordinary-exception settle path never sees it."""


def crash_at(monkeypatch, checkpoint: str) -> None:
    from cfab_cli.engine import tree_swap

    def fake(name):
        if name == checkpoint:
            raise Crash(name)

    monkeypatch.setattr(tree_swap, "_checkpoint", fake)


def tree_without_locks(root) -> dict:
    """tree_bytes minus lock sidecars, which in-tree locking may leave behind."""
    return {rel: data for rel, data in tree_bytes(root).items() if not rel.endswith(".lock")}


def search_hits(cfab_dir, query: str) -> list:
    import json

    result = invoke(cfab_dir, ["search", query])
    return json.loads(result.stdout).get("results", [])


def seed_store(root, projects: dict, legacy_roots=None) -> None:
    """A store whose registry holds *projects* ({id: {entry fields..., "overview": text}})."""
    entries = []
    for project_id, spec in projects.items():
        spec = dict(spec)
        overview = spec.pop("overview", f"# {project_id}\n")
        entries.append({"id": project_id, "path": f"{project_id}-repo", **spec})
        if overview is not None:
            put_text(project_dir(root, project_id) / "overview.md", overview)
    write_registry(root, entries, legacy_roots=legacy_roots)


def seed_epics(root, epics: list) -> None:
    write_json_file(root / "planning" / "epics.json", {"version": "1.0", "epics": epics})
    for epic in epics:
        write_json_file(root / "planning" / "epics" / epic["slug"] / "epic.json", {"slug": epic["slug"]})


def export_bundle(source, out, projects=None, planning: bool = False):
    args = (["--projects", ",".join(projects)] if projects else []) + (["--include-planning"] if planning else [])
    result = export(source, out, *args)
    assert result.exit_code == 0, result.stdout
    return out


def preview(cfab_dir, bundle_path, flag: str = "--preview", **kwargs):
    return invoke(cfab_dir, ["import", str(bundle_path), flag], **kwargs)


def write_run(cfab_dir, run_id: str, status: str, **fields) -> None:
    write_json_file(cfab_dir / "factory" / "runs" / run_id / "run-state.json",
                    {"run_id": run_id, "status": status, **fields})


def add_integration_to_bundle(src, dst, integration_id: str, projects: list, doc: bytes = b"# I\n", **fields):
    """A valid bundle with one more integration, its hash and files table consistent."""
    import json

    from cfab_cli.engine import bundle

    entries = read_zip(src)
    index = json.loads(entries.get("integrations/index.json", b'{"integrations": []}'))
    entry = {"id": integration_id, "projects": projects, "type": "rest_api", "status": "active",
             "updated_at": "2026-05-01T00:00:00Z", "documented_at": "2026-04-01T00:00:00Z", **fields}
    index["integrations"].append(entry)
    index_bytes = (json.dumps(index, indent=2) + "\n").encode()
    doc_name = f"integrations/{integration_id}.md"

    def edit(m):
        m["integrations"].append({"id": integration_id, "projects": projects, "updated_at": entry["updated_at"],
                                  "documented_at": entry["documented_at"],
                                  "content_hash": bundle.integration_hash(integration_id, entry, doc)})
        m["files"]["integrations/index.json"] = file_item(index_bytes)

    drop = ["integrations/index.json"] if "integrations/index.json" in entries else []
    return tamper(src, dst, drop=drop, add=[("integrations/index.json", index_bytes), (doc_name, doc)], manifest=edit)


def _newer_format_version() -> int:
    from cfab_cli.engine import bundle

    return bundle.FORMAT_VERSION + 1


def bad_bundle_variants() -> dict:
    """One tampered copy per rejection rule, built from a valid bundle: name -> fn(valid, dst)."""
    import json
    import zipfile

    overview = "projects/alpha/knowledge/overview.md"

    def not_a_zip(valid, dst):
        dst.write_bytes(b"hello, not a zip")
        return dst

    def no_manifest(valid, dst):
        build_zip(dst, [(i.filename, d) for i, d in zip_items(valid) if i.filename != "manifest.json"])
        return dst

    def symlink(valid, dst):
        info = zipfile.ZipInfo(overview)
        info.external_attr = 0o120777 << 16
        return tamper(valid, dst, drop=[overview], add=[(info, read_zip(valid)[overview])])

    def flipped(valid, dst):
        data = bytearray(read_zip(valid)[overview])
        data[0] ^= 1
        return tamper(valid, dst, replace={overview: bytes(data)})

    def grow(valid, dst):
        return tamper(valid, dst, manifest=lambda m: m["files"][overview].__setitem__("size", m["files"][overview]["size"] + 1))

    def unsafe_project(valid, dst):
        items = [(i.filename, d) for i, d in zip_items(valid)]
        manifest = json.loads(dict(items)["manifest.json"])
        manifest["projects"][0]["id"] = ".hidden"
        manifest["files"] = {n.replace("projects/alpha/", "projects/.hidden/", 1): v for n, v in manifest["files"].items()}
        build_zip(dst, [(n.replace("projects/alpha/", "projects/.hidden/", 1), d) for n, d in items if n != "manifest.json"]
                  + [("manifest.json", json.dumps(manifest).encode())])
        return dst

    return {
        "not_a_zip": not_a_zip,
        "no_manifest": no_manifest,
        "schema": lambda v, d: tamper(v, d, manifest=lambda m: m.pop("files") and None),
        "format": lambda v, d: tamper(v, d, manifest=lambda m: m.update(format="other-bundle")),
        "store_schema": lambda v, d: tamper(v, d, manifest=lambda m: m.update(store_schema_version=2)),
        "format_version": lambda v, d: tamper(v, d, manifest=lambda m: m.update(format_version=_newer_format_version())),
        "absolute": lambda v, d: tamper(v, d, add=[("/etc/evil", b"evil")]),
        "drive": lambda v, d: tamper(v, d, add=[("C:/evil.md", b"evil")]),
        "backslash": lambda v, d: tamper(v, d, add=[("projects\\alpha\\knowledge\\x.md", b"evil")]),
        "dotdot": lambda v, d: tamper(v, d, add=[("projects/alpha/knowledge/../../../escape.md", b"evil")]),
        "symlink": symlink,
        "duplicate": lambda v, d: tamper(v, d, add=[(overview, read_zip(v)[overview])]),
        "unlisted": lambda v, d: tamper(v, d, add=[("projects/alpha/knowledge/systems/extra.md", b"# x\n")], list_added=False),
        "missing": lambda v, d: tamper(v, d, drop=[overview]),
        "sha": flipped,
        "size": grow,
        "unsafe_project": unsafe_project,
        "twice": lambda v, d: tamper(v, d, manifest=lambda m: m["projects"].append(dict(m["projects"][0]))),
        "outside_layout": lambda v, d: tamper(v, d, add=[("extras/readme.txt", b"hi")]),
        "planning_lock": lambda v, d: tamper(v, d, add=[("planning/epics/e1/epic.json.lock", b"")]),
        "content_hash": lambda v, d: tamper(v, d, manifest=lambda m: m["projects"][0].update(content_hash="sha256:" + "0" * 64)),
    }


def apply(cfab_dir, bundle_path, *flags, stdin=None):
    from click.testing import CliRunner

    from cfab_cli.cli import cli

    return CliRunner().invoke(cli, ["import", str(bundle_path), *flags], obj={"cfab_dir": cfab_dir}, input=stdin)


def post_cascade(result) -> dict:
    import json

    env = json.loads(result.stdout)
    assert env["ok"] is True, env
    return env["post_cascade"]


UUID4 = r"^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$"


def seed_crypto_store(cfab_dir) -> None:
    write_registry(cfab_dir, [{"id": "alpha", "path": "alpha-repo", "indexed_at": "2026-05-01T00:00:00Z"}])
    put_text(project_dir(cfab_dir, "alpha") / "overview.md", "# Alpha\n\nOverview.\n")
    write_json_file(cfab_dir / "planning" / "epics.json",
                    {"version": "1.0", "epics": [{"slug": "e1", "name": "E1", "status": "active"}]})
    write_json_file(cfab_dir / "planning" / "epics" / "e1" / "epic.json", {"slug": "e1"})


def decrypt_inner(path, password: str, dst):
    import pyzipper

    with pyzipper.AESZipFile(path) as zf:
        zf.setpassword(password.encode("ascii"))
        dst.write_bytes(zf.read("bundle.zip"))
    return dst


def encrypt_wrap(members, dst, password: str):
    """An AES-256 zip holding (arcname, bytes) members, the way an encrypted export is written."""
    import pyzipper

    with pyzipper.AESZipFile(dst, "w", compression=pyzipper.ZIP_STORED, encryption=pyzipper.WZ_AES) as zf:
        zf.setencryption(pyzipper.WZ_AES, nbits=256)
        zf.setpassword(password.encode("ascii"))
        for name, data in members:
            zf.writestr(name, data)
    return dst


def ok(result):
    import json

    env = json.loads(result.stdout)
    assert env["ok"] is True, result.stdout
    return env


def epic_path(root, epic: str = "E"):
    return root / "planning" / "epics" / epic


def edit_json(path, change) -> None:
    """Rewrite a JSON file after *change* mutates (or returns a replacement for) its parsed value."""
    import json

    data = json.loads(path.read_text(encoding="utf-8"))
    replaced = change(data)
    write_json_file(path, data if replaced is None else replaced)


def quest_refs_json(*quests: str) -> str:
    import json

    return json.dumps([{"slug": quest, "provides": f"findings of {quest}"} for quest in quests])


def create_quest(root, epic: str, quest: str, name: Optional[str] = None) -> None:
    import json

    ok(invoke(root, ["create-quest", epic, quest, name or quest.upper(), f"Goal of {quest}",
                     "--shards", json.dumps([{"slug": "s1", "question": f"What about {quest}?"}])]))


def create_feature(root, epic: str, feature: str, *quests: str, name: Optional[str] = None) -> None:
    args = ["create-feature", epic, feature, name or feature.upper()]
    if quests:
        args += ["--quest-refs", quest_refs_json(*quests)]
    ok(invoke(root, args))


def complete_quest(root, epic: str, quest: str) -> None:
    """Finish a quest's one shard and synthesize it, so the real cascade marks its features."""
    body = root.parent / f"body-{root.name}-{quest}.md"
    body.write_text(f"# {quest}\n\nFindings.\n", encoding="utf-8")
    ok(invoke(root, ["complete-shard", epic, quest, "s1", "--body-file", str(body)]))
    ok(invoke(root, ["complete-quest", epic, quest, "--body-file", str(body)]))


EPIC_DESCRIPTION = "# Epic E\n\nBody.\n"


def seed_epic_source(root) -> None:
    """Epic E: quests q1, q2, q3; feature f refs q1 and q2, feature g refs q1, nothing refs q3; f has run files."""
    ok(invoke(root, ["create-epic", "E", "Epic E"]))
    for quest in ("q1", "q2", "q3"):
        create_quest(root, "E", quest)
    create_feature(root, "E", "f", "q1", "q2", name="F")
    create_feature(root, "E", "g", "q1", name="G")
    epic = epic_path(root)
    put_text(epic / "description.md", EPIC_DESCRIPTION)
    put_text(epic / "features" / "f" / "factory-runs" / "r1" / "qc-report.md", "# QC\n\nAll good.\n")
    put_text(epic / "features" / "f" / "rds" / "1-x.md", "# Requirements x\n")
    put_text(epic / "features" / "f" / "plans" / "1-x-plan.md", "# Plan x\n")


def export_epic(source, out, *flags):
    return invoke(source, ["export", "--epic", "E", *flags, "--out", str(out)])


def make_epic_bundle(source, out, *flags):
    """Export epic E of *source* to *out* (a real, valid epic bundle); default selection --features f."""
    result = export_epic(source, out, *(flags or ("--features", "f")))
    assert result.exit_code == 0, result.stdout
    return out


def seeded_epic_source(tmp_path, name: str = "source"):
    root = tmp_path / name
    root.mkdir()
    seed_epic_source(root)
    return root


def validate_clean(root) -> None:
    import json

    env = json.loads(invoke(root, ["validate"]).stdout)
    assert env["result"]["clean"] is True, env["result"]["issues"]


def fix_now(monkeypatch, value: str) -> None:
    from cfab_cli.engine import hooks

    monkeypatch.setattr(hooks, "now_utc", lambda: value)


def read_json_file(path):
    import json

    return json.loads(path.read_text(encoding="utf-8"))
