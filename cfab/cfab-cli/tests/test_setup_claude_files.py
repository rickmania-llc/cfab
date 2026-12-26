"""The claude component: agents and skills in the Claude directory, removed only when recorded."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
from pathlib import Path

import pytest

from tests.conftest import REPO_DEPLOY_DIR


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.fixture
def claude(setup_account):
    """The claude component applied through its own functions; each apply records what it placed."""
    from cfab_cli.branchlib.layout import ensure_layout
    from cfab_cli.setup import assets, payload, record

    ensure_layout(setup_account.roots().layout)

    class Claude:
        account = setup_account

        @staticmethod
        def roots():
            return setup_account.roots()

        @staticmethod
        def apply(payload_root: Path, keep_record: bool = True):
            roots = setup_account.roots()
            _, earlier = record.earlier_deployment(roots)
            plan = assets.plan_claude(roots, list(payload.enumerate_files(payload_root)),
                                      {f["dest"]: f for f in earlier})
            outcome = assets.execute(roots, plan.actions)
            if keep_record:
                record.write_record(roots, {"record_version": 1, "files": plan.files})
            return plan, outcome

    return Claude


def _mtimes(*dirs: Path) -> dict:
    return {str(p): p.stat().st_mtime_ns for d in dirs if d.exists() for p in d.rglob("*") if p.is_file()}


def test_R8_T1_first_apply_places_every_agent_and_skill(claude):
    from cfab_cli.setup import payload

    claude.apply(REPO_DEPLOY_DIR)
    base = claude.roots().claude_dir
    files = list(payload.enumerate_files(REPO_DEPLOY_DIR))
    agents = [f for f in files if f.kind == "agent"]
    assert len(agents) == 20
    for f in agents:
        assert _sha(base / "agents" / f.dest) == _sha(f.path)
    skill_dirs = {p.name for p in (base / "skills").iterdir()}
    assert len(skill_dirs) == 6
    for f in files:
        if f.kind == "skill":
            assert _sha(base / "skills" / f.dest) == _sha(f.path)


def test_R14_T2_first_apply_places_the_index_skill_and_its_agents(claude):
    claude.apply(REPO_DEPLOY_DIR)
    base = claude.roots().claude_dir
    sources = {
        base / "skills" / "cfab-index" / "SKILL.md": REPO_DEPLOY_DIR / "claude-skills" / "cfab-index" / "SKILL.md",
        base / "agents" / "index-mapper.md": REPO_DEPLOY_DIR / "claude-agents" / "index-mapper.md",
        base / "agents" / "index-finalizer.md": REPO_DEPLOY_DIR / "claude-agents" / "index-finalizer.md",
    }
    for placed, source in sources.items():
        assert placed.is_file(), placed
        assert placed.read_bytes() == source.read_bytes()


def test_R8_T2_skill_files_keep_their_relative_paths(claude):
    small = claude.account.small_payload()
    claude.apply(small)
    skills = claude.roots().claude_dir / "skills"
    assert (skills / "s1/SKILL.md").read_bytes() == (small / "claude-skills/s1/SKILL.md").read_bytes()
    assert (skills / "s1/ref/x.md").read_bytes() == (small / "claude-skills/s1/ref/x.md").read_bytes()


def test_R8_T3_second_apply_rewrites_nothing(claude):
    small = claude.account.small_payload()
    claude.apply(small)
    base = claude.roots().claude_dir
    before = _mtimes(base / "agents", base / "skills")
    claude.apply(small)
    assert _mtimes(base / "agents", base / "skills") == before


def test_R8_T4_edited_agent_is_repaired_after_a_backup(claude):
    small = claude.account.small_payload()
    claude.apply(small)
    agent = claude.roots().claude_dir / "agents/a.md"
    agent.write_text("edited")
    claude.apply(small)
    assert agent.read_bytes() == (small / "claude-agents/a.md").read_bytes()
    backups = claude.roots().setup_dir / "backups"
    assert [p.read_text() for p in backups.rglob("*") if p.is_file()] == ["edited"]


def test_R8_T5_deleted_agent_is_restored(claude):
    small = claude.account.small_payload()
    claude.apply(small)
    agent = claude.roots().claude_dir / "agents/a.md"
    agent.unlink()
    claude.apply(small)
    assert agent.read_bytes() == (small / "claude-agents/a.md").read_bytes()


def test_R8_T6_unrelated_files_survive_apply_and_repair(claude):
    small = claude.account.small_payload()
    base = claude.roots().claude_dir
    other = base / "skills/other-tool/SKILL.md"
    mine = base / "agents/mine.md"
    for path, text in ((other, "other"), (mine, "mine")):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    before = {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in (other, mine)}
    claude.apply(small)
    (base / "agents/a.md").write_text("edited")
    claude.apply(small)
    assert {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in (other, mine)} == before


def test_R8_T7_agent_removed_from_the_payload_is_removed(claude):
    small = claude.account.small_payload()
    claude.apply(small)
    (small / "claude-agents/b.md").unlink()
    claude.apply(small)
    agents = claude.roots().claude_dir / "agents"
    assert not (agents / "b.md").exists()
    assert (agents / "a.md").exists()


def test_R8_T8_unrecorded_agent_is_left(claude):
    stray = claude.roots().claude_dir / "agents/stray.md"
    stray.parent.mkdir(parents=True)
    stray.write_text("stray")
    claude.apply(claude.account.small_payload())
    assert stray.read_text() == "stray"


def test_R8_T9_removed_skill_loses_its_files_and_directory(claude):
    small = claude.account.small_payload()
    claude.apply(small)
    shutil.rmtree(small / "claude-skills/s2")
    claude.apply(small)
    assert not (claude.roots().claude_dir / "skills/s2").exists()


def test_R8_T10_removed_skill_with_an_unrecorded_file_keeps_its_directory(claude):
    small = claude.account.small_payload()
    claude.apply(small)
    mine = claude.roots().claude_dir / "skills/s2/notes-mine.md"
    mine.write_text("mine")
    shutil.rmtree(small / "claude-skills/s2")
    claude.apply(small)
    assert not (claude.roots().claude_dir / "skills/s2/SKILL.md").exists()
    assert mine.read_text() == "mine"


def test_R8_T11_frozen_version_names_are_untouched(claude):
    base = claude.roots().claude_dir
    frozen = [base / "skills/cfab-factory-v1/SKILL.md", base / "agents/factory-qc-v1.md"]
    for path in frozen:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("v1")
    before = {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in frozen}
    claude.apply(claude.account.small_payload())
    assert {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in frozen} == before


def test_R8_T12_command_files_are_untouched(claude):
    command = claude.roots().claude_dir / "commands/x.md"
    command.parent.mkdir(parents=True)
    command.write_text("cmd")
    mtime = command.stat().st_mtime_ns
    claude.apply(claude.account.small_payload())
    assert command.read_text() == "cmd" and command.stat().st_mtime_ns == mtime


def test_R8_T13_files_are_placed_without_claude_on_path(claude):
    assert os.environ["PATH"] == str(claude.account.stubs)
    claude.apply(claude.account.small_payload())
    base = claude.roots().claude_dir
    assert (base / "agents/a.md").exists() and (base / "skills/s1/SKILL.md").exists()


def test_R8_T14_adopted_manifest_drives_removal(claude):
    base = claude.roots().claude_dir
    old = base / "agents/old.md"
    old.parent.mkdir(parents=True)
    old.write_text("old")
    manifest = claude.roots().branches_root / "main" / ".deploy-manifest.json"
    manifest.write_text(json.dumps({"artifacts": [{"dest": str(old), "src": "x", "kind": "agent",
                                                   "src_sha256": _sha(old)}]}))
    claude.apply(claude.account.small_payload(), keep_record=False)
    assert not old.exists()
    backups = claude.roots().setup_dir / "backups"
    assert not backups.exists() or not [p for p in backups.rglob("old.md")]


def test_R8_T15_failed_agent_write_keeps_the_old_file(claude, monkeypatch):
    from cfab_cli.setup import assets

    small = claude.account.small_payload()
    agents = claude.roots().claude_dir / "agents"
    agents.mkdir(parents=True)
    (agents / "a.md").write_text("old")
    before = sorted(p.name for p in agents.iterdir())

    def fail(src, dst):
        raise OSError("rename failed")

    monkeypatch.setattr(assets, "_replace", fail)
    with pytest.raises(OSError):
        claude.apply(small)
    assert (agents / "a.md").read_text() == "old"
    assert sorted(p.name for p in agents.iterdir()) == before
