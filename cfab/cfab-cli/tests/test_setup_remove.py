"""``cfab setup --remove``: undo what the record lists, and nothing else."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path

import pytest
from click.testing import CliRunner

from tests.conftest import hold_branch_lock, setup_engine


def _invoke(args):
    from cfab_cli.cli import cli

    return CliRunner().invoke(cli, args, obj={})


def _files(root: Path) -> dict:
    return {str(p): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file() and not p.is_symlink()} \
        if root.exists() else {}


def _snapshot(root: Path) -> dict:
    return {str(p): (None if p.is_dir() and not p.is_symlink() else p.lstat().st_mtime_ns,
                     os.readlink(p) if p.is_symlink() else p.read_bytes() if p.is_file() else None)
            for p in sorted(root.rglob("*"))}


class Account:
    def __init__(self, base):
        self.base = base
        self.home = base.home
        self.payload = base.small_payload()

    def run(self, *args, payload=None, code=0) -> dict:
        result = _invoke(["setup", "--payload", str(payload or self.payload), *args])
        assert result.exit_code == code, result.output
        return json.loads(result.stdout)

    def setup(self, *args, payload=None):
        return self.run(*args, payload=payload)["post_cascade"]

    def remove(self, *args, payload=None, code=0) -> dict:
        return self.run("--remove", *args, payload=payload, code=code)

    @property
    def root(self) -> Path:
        return self.home / ".cfab-branches"

    @property
    def shared(self) -> Path:
        return self.root / "_shared"

    @property
    def claude(self) -> Path:
        return self.home / ".claude"

    @property
    def record_file(self) -> Path:
        return self.root / "_setup" / "record.json"

    def record(self) -> dict:
        return json.loads(self.record_file.read_text())

    def in_flight(self) -> None:
        run = self.home / ".cfab" / "factory" / "runs" / "abc"
        run.mkdir(parents=True)
        (run / "run-state.json").write_text(json.dumps({"run_id": "abc", "status": "running",
                                                        "last_heartbeat_at": datetime.now(timezone.utc).isoformat()}))


@pytest.fixture
def acct(setup_account) -> Account:
    return Account(setup_account)


def test_R13_T1_remove_deletes_every_recorded_file_deploy_json_and_the_record(acct):
    real = acct.base.real_payload
    acct.setup("--components", "store,claude", payload=real)
    dests = [f["dest"] for f in acct.record()["files"]]
    data = acct.remove(payload=real)
    assert data["ok"] is True
    assert not [d for d in dests if Path(d).exists()]
    assert list((acct.claude / "skills").iterdir()) == []
    assert not (acct.shared / "templates/factory/DEPLOY.json").exists()
    assert not acct.record_file.exists()


def test_R13_T2_branch_data_registry_links_config_and_frozen_versions_stay(acct):
    acct.setup("--components", "store,claude")
    main = acct.root / "main"
    (main / "factory" / "runs" / "r1").mkdir(parents=True)
    (main / "factory" / "runs" / "r1" / "run-state.json").write_text("{}")
    (main / "trees" / "wt1").mkdir(parents=True)
    (main / "trees" / "wt1" / "f.txt").write_text("f")
    (acct.shared / "templates/factory-v1").mkdir(parents=True)
    (acct.shared / "templates/factory-v1/x.md").write_text("v1")
    kept = [main / "knowledge", main / "planning", main / "factory" / "runs", main / "trees",
            main / "factory" / "config.json", acct.root / "metadata.json", acct.shared / "templates/factory-v1"]
    before = {str(p): _files(p) if p.is_dir() else p.read_bytes() for p in kept}
    link = os.readlink(acct.home / ".cfab")
    acct.remove()
    assert {str(p): _files(p) if p.is_dir() else p.read_bytes() for p in kept} == before
    assert os.readlink(acct.home / ".cfab") == link
    for entry in ("templates", "guides", "scripts", "CLAUDE.md"):
        assert os.path.lexists(main / entry)


def test_R13_T3_unrelated_skills_agents_and_earlier_backups_stay(acct):
    acct.setup()
    others = [acct.claude / "skills/other-tool/SKILL.md", acct.claude / "agents/mine.md",
              acct.root / "_setup/backups/20260101T000000Z/agents/a.md"]
    for p in others:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(p.name)
    before = {p: p.read_bytes() for p in others}
    acct.remove()
    assert {p: p.read_bytes() for p in others} == before


def test_R13_T4_no_empty_directory_remains_in_the_mirrored_directories(acct):
    acct.setup()
    (acct.shared / "templates/factory-v1").mkdir(parents=True)
    (acct.shared / "templates/factory-v1/x.md").write_text("v1")
    acct.remove()
    for entry in ("templates", "guides", "scripts"):
        top = acct.shared / entry
        for d in (p for p in top.rglob("*") if p.is_dir()):
            assert any(d.iterdir()), d
    assert (acct.shared / "templates/factory-v1/x.md").exists()


def test_R13_T5_repeated_cycles_leave_nothing_behind(acct):
    from cfab_cli.setup import payload

    for _ in range(3):
        acct.setup()
        acct.remove()
    names = {f.dest for f in payload.enumerate_files(acct.payload)}
    left = [p for base in (acct.claude / "agents", acct.claude / "skills") if base.exists()
            for p in base.rglob("*") if p.is_file()]
    assert left == []
    for entry in ("templates", "guides", "scripts"):
        top = acct.shared / entry
        assert not [p for p in top.rglob("*") if p.is_file() and str(p.relative_to(acct.shared)) in names]


def test_R13_T6_malformed_record_entries_are_dropped(acct):
    acct.setup()
    record = acct.record()
    loose = [acct.claude / "agents/no-kind.md", acct.claude / "agents/no-dest.md"]
    for p in loose:
        p.write_text("loose")
    record["files"] += [{"component": "claude", "dest": str(loose[0]), "sha256": "x"},
                        {"component": "claude", "kind": "agent", "payload_path": str(loose[1]), "sha256": "x"}]
    acct.record_file.write_text(json.dumps(record))
    acct.remove()
    assert all(p.read_text() == "loose" for p in loose)
    assert not (acct.claude / "agents/a.md").exists()


def test_R13_T7_record_entry_outside_the_roots_is_refused(acct, tmp_path):
    acct.setup()
    victim = tmp_path / "outside" / "victim.md"
    victim.parent.mkdir()
    victim.write_text("keep")
    record = acct.record()
    record["files"].append({"component": "claude", "kind": "agent", "dest": str(victim), "sha256": "x"})
    acct.record_file.write_text(json.dumps(record))
    post = acct.remove()["post_cascade"]
    assert victim.read_text() == "keep"
    assert any(str(victim) in w for w in post["warnings"])


def test_R13_T8_edited_skill_is_backed_up_in_the_setup_folder(acct):
    acct.setup()
    skill = acct.claude / "skills/s1/SKILL.md"
    skill.write_text("edited")
    post = acct.remove()["post_cascade"]
    copies = [p for p in (acct.root / "_setup/backups").rglob("*") if p.is_file()]
    assert len(copies) == 1 and str(copies[0]).endswith("skills/s1/SKILL.md")
    assert copies[0].read_text() == "edited"
    assert not list(acct.claude.rglob("*.bak"))
    assert str(copies[0]) in post["backups"]


def test_R13_T9_dry_run_changes_nothing_and_predicts_the_removal(acct):
    acct.setup()
    before = _snapshot(acct.home)
    planned = acct.remove("--dry-run")
    assert "data" in planned
    assert _snapshot(acct.home) == before
    real = acct.remove()["post_cascade"]
    assert set(planned["data"]["files_touched"]) == set(real["files_touched"])


def test_R13_T10_remove_claude_keeps_shared_files_and_their_entries(acct):
    acct.setup("--components", "store,claude")
    shared = [f["dest"] for f in acct.record()["files"] if f["component"] == "store"]
    acct.remove("--components", "claude")
    assert all(Path(d).exists() for d in shared)
    record = acct.record()
    assert sorted(f["dest"] for f in record["files"]) == sorted(shared)
    assert not [f for f in record["files"] if f["component"] == "claude"]


def test_R13_T11_no_record_and_no_manifest_is_a_precondition_error(acct):
    from cfab_cli.branchlib.layout import ensure_layout, resolve_layout

    ensure_layout(resolve_layout())
    assert acct.remove(code=1)["error"]["code"] == "PRECONDITION_ERROR"


def test_R13_T12_legacy_manifest_serves_as_the_list_and_is_deleted(acct):
    from cfab_cli.branchlib.layout import ensure_layout, resolve_layout

    ensure_layout(resolve_layout())
    agent = acct.claude / "agents/a.md"
    skill = acct.claude / "skills/s1/SKILL.md"
    for p in (agent, skill):
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("deployed")
    manifest = acct.root / "main" / ".deploy-manifest.json"
    manifest.write_text(json.dumps({"artifacts": [
        {"dest": str(agent), "src": "x", "kind": "agent", "src_sha256": "x"},
        {"dest": str(skill), "src": "y", "kind": "skill", "src_sha256": "y"}]}))
    acct.remove()
    assert not agent.exists() and not skill.exists()
    assert not manifest.exists()


def test_R13_T13_run_in_flight_refuses_the_store_component(acct):
    acct.setup()
    acct.in_flight()
    before = _snapshot(acct.home)
    assert acct.remove(code=1)["error"]["code"] == "PRECONDITION_ERROR"
    assert _snapshot(acct.home) == before


def test_R13_T14_run_in_flight_does_not_stop_the_claude_component(acct):
    acct.setup()
    acct.in_flight()
    acct.remove("--components", "claude")
    assert not (acct.claude / "agents/a.md").exists() and not (acct.claude / "agents/b.md").exists()


def test_R13_T15_envelope_lists_removed_paths_kept_and_backups(acct):
    acct.setup()
    post = acct.remove()["post_cascade"]
    assert str(acct.claude / "agents/a.md") in post["files_touched"]
    for key in ("removed", "kept", "backups"):
        assert key in post
    assert set(post["removed"]) <= set(post["files_touched"])


def test_R13_T16_codex_remove_keeps_an_edited_artifact_under_kept(acct, monkeypatch):
    monkeypatch.setenv("CODEX_HOME", str(acct.home / "codex-home"))
    acct.base.add_stub("codex")
    acct.base.add_stub("cfab")
    real = acct.base.real_payload
    acct.setup(payload=real)
    skills = sorted((acct.home / ".agents" / "skills").glob("*/SKILL.md"))
    edited = skills[0]
    edited.write_text("edited")
    post = acct.remove("--components", "codex", payload=real)["post_cascade"]
    assert edited.exists()
    assert str(edited) in post["kept"]
    assert not [p for p in skills[1:] if p.exists()]


def test_R13_T17_remove_over_an_other_origin_record(acct):
    acct.base.link_tool("git")
    repo = acct.base.tmp_path / "repo"
    shutil.copytree(acct.payload, repo / "deploy")
    for args in (["init", "-q"], ["add", "-A"],
                 ["-c", "user.email=t@e.com", "-c", "user.name=T", "-c", "commit.gpgsign=false", "commit", "-q", "-m", "i"]):
        subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True)
    acct.setup(payload=repo / "deploy")
    dests = [f["dest"] for f in acct.record()["files"]]
    acct.remove(payload=acct.payload)
    assert not [d for d in dests if Path(d).exists()]


def test_R13_T18_user_data_is_identical_after_remove(acct):
    acct.setup()
    main = acct.root / "main"
    (main / "factory" / "runs" / "r1").mkdir(parents=True)
    (main / "factory" / "runs" / "r1" / "run-state.json").write_text('{"status": "completed"}')
    (main / "trees" / "wt1").mkdir(parents=True)
    (main / "trees" / "wt1" / "f.txt").write_text("f")
    (main / "knowledge" / "k.json").write_text("k")
    trees = [main / n for n in ("knowledge", "planning", "factory/runs", "trees")]
    before = [_files(t) for t in trees]
    acct.remove()
    assert [_files(t) for t in trees] == before


def test_R13_T19_shared_claude_md_goes_and_the_branch_link_stays(acct):
    acct.setup()
    acct.remove()
    assert not (acct.shared / "CLAUDE.md").exists()
    assert (acct.root / "main" / "CLAUDE.md").is_symlink()


@pytest.mark.parametrize("other", ["--dry-run", "--remove"])
def test_R13_T20_check_with_dry_run_or_remove_is_a_validation_error(acct, other):
    data = acct.run("--check", other, code=1)
    assert data["error"]["code"] == "VALIDATION_ERROR"
    assert list(acct.home.iterdir()) == []


def test_R13_T21_options_are_exactly_these(setup_account):
    from cfab_cli.verbs.setup import setup_cmd

    names = {opt for p in setup_cmd.params for opt in p.opts}
    assert names == {"--check", "--remove", "--dry-run", "--payload", "--components", "--startup-line"}


def test_R13_T22_there_is_no_force_option(acct):
    result = _invoke(["setup", "--force"])
    assert result.exit_code != 0
    assert list(acct.home.iterdir()) == []


FAKE_ADAPTER = (
    "def run(args):\n"
    "    target = args.home / '.agents' / 'skills' / 'x' / 'SKILL.md'\n"
    "    if args.uninstall:\n"
    "        if (args.home / 'adapter-fails').exists():\n"
    "            raise ValueError('cannot remove')\n"
    "        if target.exists():\n"
    "            print(f'  REMOVE {target}')\n"
    "            if not args.dry_run:\n"
    "                target.unlink()\n"
    "        return 0\n"
    "    if not target.exists():\n"
    "        print(f'  WRITE  {target}')\n"
    "        target.parent.mkdir(parents=True, exist_ok=True)\n"
    "        target.write_text('x')\n"
    "    return 0\n"
)


@pytest.fixture
def with_codex(acct):
    (acct.payload / "codex/deploy.py").write_text(FAKE_ADAPTER)
    acct.base.add_stub("codex")
    acct.setup("--components", "store,claude,codex")
    return acct


def test_R13_T23_removing_store_and_claude_keeps_the_record_of_a_deployed_codex(with_codex):
    post = with_codex.remove("--components", "store,claude")["post_cascade"]
    assert post["statuses"]["record"] == "written"
    record = with_codex.record()
    assert record["files"] == [] and record["components"]["codex"]["status"] == "deployed"
    with_codex.remove("--components", "codex")
    assert not (with_codex.home / ".agents/skills/x/SKILL.md").exists()
    assert not with_codex.record_file.exists()


def test_R13_T24_remove_without_codex_on_path_still_runs_the_adapter_uninstall(with_codex):
    (with_codex.base.stubs / "codex").unlink()
    post = with_codex.remove()["post_cascade"]
    assert post["statuses"]["codex"] == "removed"
    assert not (with_codex.home / ".agents/skills/x/SKILL.md").exists()
    assert not with_codex.record_file.exists()


def test_R13_T25_a_failed_codex_uninstall_keeps_the_component_recorded_and_warns(with_codex):
    (with_codex.home / "adapter-fails").write_text("")
    post = with_codex.remove()["post_cascade"]
    assert post["statuses"]["codex"] == "skipped"
    assert any("not removed" in w for w in post["warnings"])
    assert with_codex.record()["components"]["codex"]["status"] == "deployed"
    assert (with_codex.home / ".agents/skills/x/SKILL.md").exists()


def test_R13_T26_partial_remove_from_a_manifest_records_the_other_components(acct):
    acct.setup()
    acct.record_file.unlink()
    agent = acct.claude / "agents" / "a.md"
    shared = acct.shared / "guides" / "g.md"
    manifest = {"artifacts": [
        {"kind": "agent", "dest": str(agent), "src_sha256": None},
        {"kind": "shared-file", "dest": str(shared), "src_sha256": None},
    ]}
    (acct.root / "main" / ".deploy-manifest.json").write_text(json.dumps(manifest))
    acct.remove("--components", "store")
    assert not shared.exists() and agent.exists()
    assert not (acct.root / "main" / ".deploy-manifest.json").exists()
    record = acct.record()
    assert [f["dest"] for f in record["files"]] == [str(agent)]
    assert record["components"]["claude"]["status"] == "deployed"
    acct.remove("--components", "claude")
    assert not agent.exists() and not acct.record_file.exists()


def test_R13_T27_remove_skips_a_recorded_file_that_is_already_gone(edge_env):
    env = edge_env
    engine = setup_engine()
    engine.apply(env.payload, explicit=True)
    (env.home / ".claude/agents/a.md").unlink()
    result = engine.remove(env.payload, explicit=True)
    assert str(env.home / ".claude/agents/a.md") not in result["removed"]


def test_R13_T28_remove_with_the_lock_held_is_a_lock_timeout(edge_env):
    env = edge_env
    engine = setup_engine()
    engine.apply(env.payload, explicit=True)
    hold_branch_lock(env.home / ".cfab-branches" / ".branch-lock")
    with pytest.raises(engine.SetupLockTimeout):
        engine.remove(env.payload, explicit=True)


def test_R13_T29_remove_on_a_file_system_failure_is_an_io_error(edge_env, monkeypatch):
    env = edge_env
    from cfab_cli.setup import record

    engine = setup_engine()
    engine.apply(env.payload, explicit=True, components=["store", "claude"])

    def fail(*args):
        raise OSError("read-only")

    monkeypatch.setattr(record, "write_record", fail)
    with pytest.raises(engine.SetupIOError):
        engine.remove(env.payload, explicit=True, components=["claude"])
