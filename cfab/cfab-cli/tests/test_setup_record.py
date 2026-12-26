"""The deployment record file, the earlier deployment, the backup rule and containment."""

from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime
from pathlib import Path

import pytest


@pytest.fixture
def roots(setup_account):
    r = setup_account.roots()
    r.setup_dir.mkdir(parents=True)
    return r


@pytest.fixture
def record_mod(setup_account):
    from cfab_cli.setup import record

    return record


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def _record(dest: str) -> dict:
    return {"record_version": 1, "files": [{"component": "claude", "kind": "agent", "dest": dest,
                                             "payload_path": "claude-agents/a.md", "sha256": _sha("A")}]}


def _registry(roots, names, active):
    roots.branches_root.mkdir(parents=True, exist_ok=True)
    data = {"version": 1, "active_branch": active,
            "branches": [{"name": n, "created_at": "x", "description": None} for n in names]}
    roots.layout.registry_file.write_text(json.dumps(data))
    for n in names:
        (roots.branches_root / n).mkdir(exist_ok=True)


def _manifest(path: Path, artifacts: list[dict]) -> None:
    path.write_text(json.dumps({"manifest_version": "1.0", "artifacts": artifacts}))


def test_R6_T12_record_round_trips(roots, record_mod):
    value = _record(str(roots.claude_dir / "agents" / "a.md"))
    assert record_mod.write_record(roots, value) is True
    assert record_mod.read_record(roots) == value


def test_R6_T13_equal_record_leaves_the_file_alone(roots, record_mod):
    value = _record(str(roots.claude_dir / "agents" / "a.md"))
    record_mod.write_record(roots, value)
    path = roots.setup_dir / "record.json"
    os.utime(path, ns=(1_000_000_000, 1_000_000_000))
    assert record_mod.write_record(roots, json.loads(json.dumps(value))) is False
    assert path.stat().st_mtime_ns == 1_000_000_000


def test_R6_T14_failed_write_leaves_the_old_record_and_no_temporary(roots, record_mod, monkeypatch):
    first = _record(str(roots.claude_dir / "agents" / "a.md"))
    record_mod.write_record(roots, first)

    def fail(src, dst):
        raise OSError("rename failed")

    monkeypatch.setattr(record_mod, "_replace", fail)
    with pytest.raises(OSError):
        record_mod.write_record(roots, _record(str(roots.claude_dir / "agents" / "b.md")))
    assert record_mod.read_record(roots) == first
    assert sorted(p.name for p in roots.setup_dir.iterdir()) == ["record.json"]


def test_R6_T15_paths_inside_each_root_pass(roots, record_mod):
    for path in (roots.branches_root / "_shared" / "guides" / "g.md", roots.claude_dir / "agents" / "a.md",
                 roots.claude_dir / "skills" / "s1" / "SKILL.md", roots.home / ".agents" / "skills" / "x" / "SKILL.md",
                 roots.codex_home / "AGENTS.md"):
        assert record_mod.contained(roots, path), path


def test_R6_T16_outside_relative_and_dotdot_paths_fail(roots, record_mod, tmp_path):
    for path in (tmp_path / "elsewhere" / "x.md", "agents/a.md", f"{roots.claude_dir}/agents/../settings.json",
                 roots.home / ".claude" / "settings.json"):
        assert not record_mod.contained(roots, path), path


def test_R6_T17_unedited_file_is_not_backed_up(roots, record_mod):
    agent = roots.claude_dir / "agents" / "a.md"
    agent.parent.mkdir(parents=True)
    agent.write_text("A")
    assert record_mod.needs_backup(roots, agent, _sha("A")) is False
    assert not (roots.setup_dir / "backups").exists()


def test_R6_T18_edited_file_is_copied_under_a_timestamp(roots, record_mod):
    agent = roots.claude_dir / "agents" / "a.md"
    agent.parent.mkdir(parents=True)
    agent.write_text("edited")
    assert record_mod.needs_backup(roots, agent, _sha("A")) is True
    record_mod.back_up(roots, agent, record_mod.utc_stamp())
    stamps = list((roots.setup_dir / "backups").iterdir())
    assert len(stamps) == 1
    copies = [p for p in stamps[0].rglob("*") if p.is_file()]
    assert len(copies) == 1 and str(copies[0]).endswith("agents/a.md")
    assert copies[0].read_text() == "edited"
    assert datetime.strptime(stamps[0].name, "%Y%m%dT%H%M%S%fZ")


def test_R6_T19_kept_paths_are_never_candidates(roots, record_mod):
    frozen = roots.shared_dir / "templates" / "factory-v1" / "x.md"
    cache = roots.shared_dir / "templates" / "factory" / "__pycache__" / "m.cpython-312.pyc"
    for path in (frozen, cache):
        path.parent.mkdir(parents=True)
        path.write_text("other")
        assert record_mod.needs_backup(roots, path, _sha("A")) is False
    assert not (roots.setup_dir / "backups").exists()


def test_R6_T20_legacy_manifest_of_the_active_branch_is_the_earlier_deployment(roots, record_mod):
    _registry(roots, ["main"], "main")
    a = str(roots.claude_dir / "agents" / "a.md")
    s = str(roots.claude_dir / "skills" / "s1" / "SKILL.md")
    _manifest(roots.branches_root / "main" / ".deploy-manifest.json", [
        {"dest": a, "src": "x", "kind": "agent", "src_sha256": "S1"},
        {"dest": s, "src": "y", "kind": "skill", "src_sha256": "S2"},
    ])
    source, files = record_mod.earlier_deployment(roots)
    assert source == "manifest"
    assert {(f["dest"], f["sha256"]) for f in files} == {(a, "S1"), (s, "S2")}


def test_R6_T21_malformed_manifest_entries_are_dropped(roots, record_mod):
    _registry(roots, ["main"], "main")
    a = str(roots.claude_dir / "agents" / "a.md")
    _manifest(roots.branches_root / "main" / ".deploy-manifest.json", [
        {"dest": a, "src": "x", "kind": "agent", "src_sha256": "S1"},
        {"dest": str(roots.claude_dir / "agents" / "b.md"), "src": "x", "src_sha256": "S2"},
        {"src": "x", "kind": "agent", "src_sha256": "S3"},
    ])
    _, files = record_mod.earlier_deployment(roots)
    assert [f["dest"] for f in files] == [a]


def test_R6_T22_manifest_in_another_branch_is_ignored(roots, record_mod):
    _registry(roots, ["main", "dev"], "main")
    _manifest(roots.branches_root / "dev" / ".deploy-manifest.json", [
        {"dest": str(roots.claude_dir / "agents" / "a.md"), "src": "x", "kind": "agent", "src_sha256": "S1"}])
    assert record_mod.earlier_deployment(roots) == ("none", [])


def test_R6_T23_record_takes_precedence_over_a_manifest(roots, record_mod):
    _registry(roots, ["main"], "main")
    a = str(roots.claude_dir / "agents" / "a.md")
    record_mod.write_record(roots, _record(a))
    _manifest(roots.branches_root / "main" / ".deploy-manifest.json", [
        {"dest": str(roots.claude_dir / "agents" / "b.md"), "src": "x", "kind": "agent", "src_sha256": "S1"}])
    source, files = record_mod.earlier_deployment(roots)
    assert source == "record"
    assert [f["dest"] for f in files] == [a]


def test_R6_T24_record_helpers_on_missing_and_broken_files(edge_env, monkeypatch):
    env = edge_env
    from cfab_cli.setup import record

    roots = env.roots()
    assert record.remove_record(roots) is False
    assert record.sha256_of(env.home / "nothing") is None
    env.layout.ensure_layout(roots.layout)
    roots = env.roots()
    manifest = roots.branches_root / "main" / ".deploy-manifest.json"
    manifest.write_text("{not json")
    assert record.read_legacy_manifest(roots) == []
    manifest.write_text(json.dumps({"artifacts": ["not an object"]}))
    assert record.read_legacy_manifest(roots) == []

    def fail(src, dst):
        raise OSError("rename failed")

    monkeypatch.setattr(record, "_replace", fail)
    monkeypatch.setattr(os, "unlink", lambda path: (_ for _ in ()).throw(OSError("unlink failed")))
    with pytest.raises(OSError):
        record.write_json_atomic(roots.setup_dir / "x.json", {"a": 1})
