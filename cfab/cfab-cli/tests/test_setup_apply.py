"""Apply and dry run in the setup engine, with adoption of a script-deployed account."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from tests.conftest import hold_branch_lock, setup_engine

STORE_CLAUDE = ("store", "claude")


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _snapshot(root: Path) -> dict:
    found = {}
    if not root.exists():
        return found
    for p in sorted(root.rglob("*")):
        if p.name == ".branch-lock":
            continue
        st = p.lstat()
        if p.is_symlink():
            found[str(p)] = ("link", os.readlink(p))
        elif p.is_file():
            found[str(p)] = ("file", p.read_bytes(), st.st_mtime_ns)
        else:
            found[str(p)] = ("dir",)
    return found


def _content(root: Path) -> dict:
    return {str(p.relative_to(root)): p.read_bytes() for p in sorted(root.rglob("*"))
            if p.is_file() and not p.is_symlink()}


def _ago(**delta) -> str:
    return (datetime.now(timezone.utc) - timedelta(**delta)).isoformat()


class Env:
    def __init__(self, account, monkeypatch):
        import cfab_cli.branchlib.layout as layout
        from cfab_cli.setup import engine

        self.account = account
        self.engine = engine
        self.layout = layout
        self.mp = monkeypatch
        monkeypatch.setattr(layout, "LOCK_WAIT_SECONDS", 0.3)
        self.payload = account.small_payload()
        self.home = account.home

    def roots(self):
        return self.account.roots()

    def apply(self, payload=None, components=STORE_CLAUDE, explicit=True):
        return self.engine.apply(payload or self.payload, explicit=explicit, components=components)

    def dry(self, payload=None, components=STORE_CLAUDE):
        return self.engine.dry_run(payload or self.payload, explicit=True, components=components)

    def record(self) -> dict:
        return json.loads((self.roots().setup_dir / "record.json").read_text())

    def plain(self, **files) -> Path:
        store = self.home / ".cfab"
        store.mkdir()
        (store / "knowledge").mkdir()
        (store / "knowledge" / "projects.json").write_text('{"projects": [{"id": "p"}]}')
        for rel, text in files.items():
            path = store / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        return store

    def run(self, store: Path, run_id: str, **fields) -> None:
        run = store / "factory" / "runs" / run_id
        run.mkdir(parents=True)
        (run / "run-state.json").write_text(json.dumps({"run_id": run_id, **fields}))

    def registry(self, names, active):
        root = self.roots().branches_root
        data = {"version": 1, "active_branch": active,
                "branches": [{"name": n, "created_at": "x", "description": None} for n in names]}
        (root / "metadata.json").write_text(json.dumps(data))

    def worktree(self, target: Path) -> None:
        self.account.link_tool("git")
        source = self.account.tmp_path / "src-repo"
        source.mkdir()

        def git(*args, cwd=source):
            subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)

        git("init", "-q")
        (source / "a.txt").write_text("1")
        git("add", "a.txt")
        git("-c", "user.email=t@e.com", "-c", "user.name=T", "-c", "commit.gpgsign=false", "commit", "-q", "-m", "i")
        target.parent.mkdir(parents=True, exist_ok=True)
        git("worktree", "add", "-q", "-B", "dev", str(target))


@pytest.fixture
def env(setup_account, monkeypatch) -> Env:
    return Env(setup_account, monkeypatch)


def _user_data(main: Path) -> dict:
    return {f"{name}/{rel}": body for name in ("knowledge", "planning", "factory/runs", "trees")
            for rel, body in _content(main / name).items()}


def _kept(before: dict, after: dict) -> bool:
    """Every file that was there is there with the same bytes; the layout may only add missing stubs."""
    return all(after.get(rel) == body for rel, body in before.items())


def _seed_user_data(env: Env, main: Path) -> None:
    (main / "knowledge" / "k.json").parent.mkdir(parents=True, exist_ok=True)
    (main / "knowledge" / "k.json").write_text("k")
    (main / "planning").mkdir(exist_ok=True)
    (main / "planning" / "epics.json").write_text('{"version": "1.0", "epics": [{"slug": "e"}]}')
    env.run(main, "r1", status="completed")
    env.worktree(main / "trees" / "wt1")


def test_R10_T1_absent_store_is_created(env):
    result = env.apply()
    assert result["statuses"]["store"] == "created"
    assert result["state_before"] == "never_set_up"
    store = env.home / ".cfab"
    assert store.is_symlink() and store.resolve() == (env.home / ".cfab-branches" / "main").resolve()
    assert (env.home / ".cfab-branches" / "_setup" / "record.json").is_file()


def test_new_store_starts_with_a_manifest_naming_its_branch(env):
    result = env.apply()
    manifest = env.home / ".cfab" / "manifest.json"
    assert json.loads(manifest.read_text())["active_branch"] == "main"
    assert str(manifest) in result["files_touched"]


def test_store_that_lost_its_manifest_gets_one_as_its_dry_run_plans(env):
    env.apply()
    manifest = env.home / ".cfab" / "manifest.json"
    manifest.unlink()
    assert env.dry()["files_touched"] == [str(manifest)]
    assert env.apply()["files_touched"] == [str(manifest)]
    assert manifest.is_file()


def test_existing_store_manifest_is_left_alone(env):
    env.apply()
    manifest = env.home / ".cfab" / "manifest.json"
    manifest.write_text('{"active_branch": "main", "generation": 41}')
    env.apply()
    assert manifest.read_text() == '{"active_branch": "main", "generation": 41}'


def test_run_without_the_store_component_writes_no_manifest(env):
    env.apply()
    manifest = env.home / ".cfab" / "manifest.json"
    manifest.unlink()
    env.apply(components=("claude",))
    assert not manifest.exists()


def test_R10_T2_plain_store_is_migrated(env):
    env.plain()
    result = env.apply()
    assert result["statuses"]["store"] == "migrated"
    assert datetime.fromisoformat(env.record()["store"]["migrated_at"]).utcoffset() == timedelta(0)


def test_R10_T3_interrupted_layout_is_completed(env):
    root = env.home / ".cfab-branches"
    (root / "main").mkdir(parents=True)
    (root / "_setup").mkdir()
    (root / "_setup" / "migration.json").write_text("{}")
    (env.home / ".cfab").symlink_to(root / "main")
    result = env.apply()
    assert result["statuses"]["store"] == "completed"
    assert not (root / "_setup" / "migration.json").exists()


def test_R10_T4_stale_assets_on_a_branch_store_are_refreshed(env):
    env.apply()
    guide = env.roots().shared_dir / "guides/g.md"
    guide.write_text("edited")
    result = env.apply()
    assert result["statuses"]["store"] == "refreshed"
    assert str(guide) in result["files_touched"]


def test_R10_T5_nothing_to_do_is_unchanged(env):
    env.apply()
    record = env.roots().setup_dir / "record.json"
    mtime = record.stat().st_mtime_ns
    result = env.apply()
    assert result["statuses"]["store"] == "unchanged"
    assert result["statuses"]["record"] == "unchanged"
    assert result["files_touched"] == []
    assert record.stat().st_mtime_ns == mtime


def test_R10_T6_unsupported_store_is_refused_and_nothing_changes(env):
    (env.home / ".cfab").write_text("x")
    before = _snapshot(env.home)
    with pytest.raises(env.engine.SetupRefused) as refused:
        env.apply()
    assert refused.value.details["store_state"] == "unsupported"
    assert refused.value.details["reason"]
    assert _snapshot(env.home) == before


def test_R10_T7_blocked_plain_store_is_refused_with_left_undone(env):
    store = env.plain()
    (store / ".import-staging" / "records").mkdir(parents=True)
    (store / ".import-staging" / "records" / "swap-1.json").write_text("{}")
    (env.home / ".claude").mkdir()
    before = _snapshot(env.home)
    with pytest.raises(env.engine.SetupRefused) as refused:
        env.apply()
    details = refused.value.details
    assert [b["code"] for b in details["blockers"]] == ["import_unsettled"]
    for item in ("the store layout", "the shared assets", "the Claude files", "the record"):
        assert item in details["left_undone"]
    assert _snapshot(env.home) == before


def test_R10_T8_dry_run_on_absent_matches_the_apply(env):
    before = _snapshot(env.home)
    planned = env.dry()
    assert _snapshot(env.home) == before
    applied = env.apply()
    assert set(planned["files_touched"]) == set(applied["files_touched"])


def test_R10_T9_dry_run_on_plain_plans_the_migration(env):
    env.plain()
    before = _snapshot(env.home)
    planned = env.dry()
    assert planned["statuses"]["store"] == "migrated"
    assert _snapshot(env.home) == before
    applied = env.apply()
    assert set(planned["files_touched"]) == set(applied["files_touched"])


def test_F14_plain_store_beside_shared_only_sibling_migrates_as_its_dry_run_plans(env):
    env.plain(**{"templates/own.md": "mine"})
    shared = env.home / ".cfab-branches" / "_shared"
    (shared / "templates").mkdir(parents=True)
    (shared / "templates" / "old-deploy.md").write_text("old")
    before = _snapshot(env.home)
    planned = env.dry()
    assert planned["statuses"]["store"] == "migrated"
    assert any("moves this store's own templates" in w for w in planned["warnings"])
    assert _snapshot(env.home) == before
    applied = env.apply()
    assert applied["statuses"]["store"] == "migrated"
    assert set(planned["files_touched"]) == set(applied["files_touched"])
    main = env.home / ".cfab-branches" / "main"
    assert json.loads((main / "knowledge" / "projects.json").read_text()) == {"projects": [{"id": "p"}]}
    assert [p.read_text() for p in env.roots().setup_dir.glob("backups/*/main/templates/own.md")] == ["mine"]


def test_R10_T10_dry_run_on_drift_plans_the_repair(env):
    env.apply()
    agent = env.roots().claude_dir / "agents/a.md"
    agent.unlink()
    before = _snapshot(env.home)
    planned = env.dry()
    assert str(agent) in [a["path"] for a in planned["actions"] if a["op"] == "write"]
    assert _snapshot(env.home) == before
    assert set(planned["files_touched"]) == set(env.apply()["files_touched"])


def test_R10_T11_dry_run_on_blocked_plain_holds_the_refusal(env):
    store = env.plain()
    env.run(store, "abc", status="running", last_heartbeat_at=_ago(minutes=1))
    before = _snapshot(env.home)
    planned = env.dry()
    assert [b["code"] for b in planned["refusal"]["details"]["blockers"]] == ["factory_run_in_flight"]
    assert planned["actions"] == []
    assert _snapshot(env.home) == before


def test_R10_T12_run_in_flight_on_a_branch_store_is_a_warning(env):
    env.apply()
    env.run(env.home / ".cfab", "abc", status="running", last_heartbeat_at=_ago(minutes=1))
    result = env.apply()
    assert any("abc" in w for w in result["warnings"])


def test_R10_T13_record_holds_every_field(env):
    from cfab_cli.manifest import CLI_VERSION
    from cfab_cli.setup import payload

    env.apply()
    record = env.record()
    assert record["record_version"] == 1
    assert record["cli_version"] == CLI_VERSION
    assert datetime.fromisoformat(record["deployed_at"]).utcoffset() == timedelta(0)
    assert set(record["payload"]) == {"origin", "commit", "dirty", "digest", "file_count"}
    assert record["payload"]["file_count"] == len(list(payload.enumerate_files(env.payload)))
    roots = env.roots()
    assert record["store"]["store_path"] == str(roots.store_path)
    assert record["store"]["branches_root"] == str(roots.branches_root)
    assert record["store"]["layout_created_at"]
    assert record["store"]["migrated_at"] is None
    assert set(record["components"]) == {"store", "claude", "codex", "agy", "sessions"}
    assert all("status" in c for c in record["components"].values())


def test_R10_T14_record_files_match_the_disk(env):
    from cfab_cli.setup import payload

    env.apply()
    files = env.record()["files"]
    assert len(files) == len(list(payload.enumerate_files(env.payload)))
    for entry in files:
        assert set(entry) >= {"component", "kind", "dest", "payload_path", "sha256"}
        assert entry["sha256"] == _sha(Path(entry["dest"]))


def _fail_record(env):
    from cfab_cli.setup import record

    def fail(*a, **k):
        raise OSError("record write failed")

    env.mp.setattr(record, "write_record", fail)


def test_R10_T15_record_is_written_last(env):
    _fail_record(env)
    with pytest.raises(env.engine.SetupIOError):
        env.apply()
    roots = env.roots()
    assert not (roots.setup_dir / "record.json").exists()
    assert (roots.shared_dir / "guides/g.md").exists()
    assert (roots.claude_dir / "agents/a.md").exists()


def test_R10_T16_next_apply_writes_the_record_without_rewriting(env):
    from cfab_cli.setup import record

    original = record.write_record
    _fail_record(env)
    with pytest.raises(env.engine.SetupIOError):
        env.apply()
    env.mp.setattr(record, "write_record", original)
    roots = env.roots()
    deployed = {**_snapshot(roots.claude_dir)}
    env.apply()
    assert (roots.setup_dir / "record.json").exists()
    assert _snapshot(roots.claude_dir) == deployed


def _legacy_deploy(env: Env) -> list[Path]:
    from cfab_cli.setup import payload

    env.layout.ensure_layout(env.roots().layout)
    roots = env.roots()
    placed = []
    artifacts = []
    for item in payload.enumerate_files(env.payload):
        if item.kind == "agent":
            dest = roots.claude_dir / "agents" / item.dest
        elif item.kind == "shared":
            dest = roots.shared_dir / item.dest
        else:
            continue
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(item.path, dest)
        placed.append(dest)
        kind = "agent" if item.kind == "agent" else "shared-file"
        artifacts.append({"dest": str(dest), "src": str(item.path), "kind": kind, "src_sha256": _sha(item.path)})
    manifest = {"manifest_version": "1.0", "artifacts": artifacts}
    (roots.branches_root / "main" / ".deploy-manifest.json").write_text(json.dumps(manifest))
    return placed


def test_R10_T17_adoption_records_without_rewriting(env):
    placed = _legacy_deploy(env)
    mtimes = {p: p.stat().st_mtime_ns for p in placed}
    env.apply()
    dests = {f["dest"] for f in env.record()["files"]}
    assert {str(p) for p in placed} <= dests
    assert {p: p.stat().st_mtime_ns for p in placed} == mtimes


def test_R10_T18_adopted_manifest_is_deleted_and_other_branch_copy_kept(env):
    _legacy_deploy(env)
    roots = env.roots()
    (roots.branches_root / "dev").mkdir()
    env.registry(["main", "dev"], "main")
    copy = roots.branches_root / "dev" / ".deploy-manifest.json"
    copy.write_text('{"artifacts": []}')
    env.apply()
    assert not (roots.branches_root / "main" / ".deploy-manifest.json").exists()
    assert copy.read_text() == '{"artifacts": []}'


def _gone(env: Env, text: str, deployed: str) -> Path:
    env.layout.ensure_layout(env.roots().layout)
    roots = env.roots()
    gone = roots.claude_dir / "agents/gone.md"
    gone.parent.mkdir(parents=True)
    gone.write_text(text)
    manifest = {"artifacts": [{"dest": str(gone), "src": "x", "kind": "agent",
                               "src_sha256": hashlib.sha256(deployed.encode()).hexdigest()}]}
    (roots.branches_root / "main" / ".deploy-manifest.json").write_text(json.dumps(manifest))
    return gone


def test_R10_T19_adopted_unedited_obsolete_agent_is_removed_without_backup(env):
    gone = _gone(env, "orig", "orig")
    env.apply()
    assert not gone.exists()
    backups = env.roots().setup_dir / "backups"
    assert not backups.exists() or not [p for p in backups.rglob("*") if p.is_file() and p.read_text() == "orig"]


def test_R10_T20_adopted_edited_obsolete_agent_is_backed_up_then_removed(env):
    gone = _gone(env, "mine", "orig")
    result = env.apply()
    assert not gone.exists()
    copies = [p for p in (env.roots().setup_dir / "backups").rglob("*") if p.is_file()]
    assert len(copies) == 1 and str(copies[0]).endswith("agents/gone.md") and copies[0].read_text() == "mine"
    assert str(copies[0]) in result["backups"]


def test_R10_T21_edited_recorded_file_is_backed_up_and_replaced(env):
    env.apply()
    agent = env.roots().claude_dir / "agents/a.md"
    agent.write_text("edited")
    env.apply()
    copies = [p for p in (env.roots().setup_dir / "backups").rglob("*") if p.is_file()]
    assert [str(p).endswith("agents/a.md") and p.read_text() for p in copies] == ["edited"]
    assert agent.read_bytes() == (env.payload / "claude-agents/a.md").read_bytes()


def test_R10_T22_unedited_file_replaced_by_newer_payload_has_no_backup(env):
    env.apply()
    (env.payload / "claude-agents/a.md").write_text("newer\n")
    env.apply()
    assert (env.roots().claude_dir / "agents/a.md").read_text() == "newer\n"
    backups = env.roots().setup_dir / "backups"
    assert not backups.exists() or not list(backups.rglob("a.md"))


def test_R10_T23_recorded_path_outside_the_roots_is_skipped(env, tmp_path):
    env.apply()
    victim = tmp_path / "outside" / "victim.md"
    victim.parent.mkdir()
    victim.write_text("keep")
    path = env.roots().setup_dir / "record.json"
    record = json.loads(path.read_text())
    record["files"].append({"component": "claude", "kind": "agent", "dest": str(victim),
                            "payload_path": "claude-agents/victim.md", "sha256": "x"})
    path.write_text(json.dumps(record))
    result = env.apply()
    assert victim.read_text() == "keep"
    assert any(str(victim) in w for w in result["warnings"])


def _set_origin(env: Env, origin: str) -> None:
    path = env.roots().setup_dir / "record.json"
    record = json.loads(path.read_text())
    record["payload"]["origin"] = origin
    path.write_text(json.dumps(record))


def test_R10_T24_package_over_checkout_record_replaces_what_differs(env):
    from cfab_cli.setup import payload

    env.apply()
    _set_origin(env, "checkout")
    (env.payload / "claude-agents/a.md").write_text("package\n")
    (env.payload / "BUILD.json").write_text('{"commit": "p1", "dirty": false}')
    env.apply()
    assert (env.roots().claude_dir / "agents/a.md").read_text() == "package\n"
    record = env.record()["payload"]
    ident = payload.identity(env.payload)
    assert (record["origin"], record["commit"], record["digest"]) == ("package", "p1", ident["digest"])


def test_R10_T25_checkout_over_package_record_behaves_the_same(env):
    env.account.link_tool("git")
    repo = env.account.tmp_path / "repo"
    shutil.copytree(env.payload, repo / "deploy")
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
    subprocess.run(["git", "-c", "user.email=t@e.com", "-c", "user.name=T", "-c", "commit.gpgsign=false",
                    "commit", "-q", "-m", "i"], cwd=repo, check=True)
    env.apply()
    assert env.record()["payload"]["origin"] == "package"
    (repo / "deploy/cfab/guides/g.md").write_text("checkout\n")
    env.apply(repo / "deploy")
    assert (env.roots().shared_dir / "guides/g.md").read_text() == "checkout\n"
    assert env.record()["payload"]["origin"] == "checkout"


def test_R10_T26_other_origin_apply_backs_up_only_the_edited_file(env):
    env.apply()
    _set_origin(env, "checkout")
    (env.payload / "claude-agents/a.md").write_text("new a\n")
    (env.payload / "claude-agents/b.md").write_text("new b\n")
    (env.roots().claude_dir / "agents/b.md").write_text("hand edit")
    env.apply()
    copies = [p for p in (env.roots().setup_dir / "backups").rglob("*") if p.is_file()]
    assert [p.name for p in copies] == ["b.md"]
    assert copies[0].read_text() == "hand edit"


def test_R10_T27_dry_run_over_other_origin_plans_replacements_without_refusal(env):
    env.apply()
    _set_origin(env, "checkout")
    (env.payload / "claude-agents/a.md").write_text("new a\n")
    planned = env.dry()
    assert planned["refusal"] is None
    assert str(env.roots().claude_dir / "agents/a.md") in [a["path"] for a in planned["actions"] if a["op"] == "write"]


def test_R10_T28_tiers_dry_run_reports_and_writes_nothing(env):
    env.apply()
    config = env.home / ".cfab" / "factory" / "config.json"
    config.write_text('{"model_tiers": {}}')
    planned = env.dry()
    assert str(config) in [a["path"] for a in planned["actions"]]
    assert config.read_text() == '{"model_tiers": {}}'
    assert not list(config.parent.glob("*.bak"))


def test_R10_T29_second_apply_leaves_the_record_alone(env):
    env.apply()
    record = env.roots().setup_dir / "record.json"
    mtime = record.stat().st_mtime_ns
    env.apply()
    assert record.stat().st_mtime_ns == mtime


def test_R10_T30_store_only_creates_nothing_under_claude(env):
    result = env.apply(components=("store",))
    assert not (env.home / ".claude").exists()
    assert result["statuses"]["claude"] == "not_selected"


def test_R10_T31_unselected_component_keeps_its_record_entries(env):
    (env.payload / "claude-agents/b.md").unlink()
    (env.payload / "claude-skills/s1/ref/x.md").unlink()
    env.apply()
    before = [f for f in env.record()["files"] if f["component"] == "claude"]
    assert len(before) == 3
    env.apply(components=("store",))
    record = env.record()
    assert record["components"]["claude"]["status"] == "deployed"
    assert [f for f in record["files"] if f["component"] == "claude"] == before


def test_R10_T32_component_no_run_deployed_is_not_selected(env):
    env.apply()
    assert env.record()["components"]["codex"]["status"] == "not_selected"


def test_R10_T33_adapter_failure_still_records_store_and_claude(env):
    env.account.add_stub("codex")
    (env.payload / "codex/deploy.py").write_text("def run(args):\n    raise ValueError('boom')\n")
    result = env.apply(components=("store", "claude", "codex"))
    assert result["statuses"]["codex"] == "skipped"
    record = env.record()
    assert "boom" in record["components"]["codex"]["reason"]
    assert record["components"]["store"]["status"] == "deployed"
    assert record["components"]["claude"]["status"] == "deployed"


def test_R10_T34_identity_change_alone_refreshes_and_rewrites_the_record(env):
    (env.payload / "BUILD.json").write_text('{"commit": "c1", "dirty": false}')
    env.apply()
    (env.payload / "BUILD.json").write_text('{"commit": "c2", "dirty": false}')
    result = env.apply()
    assert result["statuses"]["store"] == "refreshed"
    assert result["statuses"]["record"] == "written"
    assert env.record()["payload"]["commit"] == "c2"
    deploy = json.loads((env.roots().shared_dir / "templates/factory/DEPLOY.json").read_text())
    assert deploy["commit"] == "c2"


def test_R10_T35_invalid_payload_is_refused_before_any_write(env):
    from cfab_cli.setup import payload

    shutil.rmtree(env.payload / "claude-agents")
    with pytest.raises(payload.PayloadError) as failed:
        env.apply()
    assert failed.value.code == "VALIDATION_ERROR"
    assert not (env.home / ".cfab-branches").exists()
    assert not os.path.lexists(env.home / ".cfab")


def test_R10_T36_library_blocker_and_tree_swap_name_the_same_record(env):
    from cfab_cli.engine import tree_swap

    store = env.plain()
    records = tree_swap.records_dir(store)
    records.mkdir(parents=True)
    (records / "swap-7.json").write_text("{}")
    blockers = env.layout.migration_blockers(env.roots().layout)
    pending = tree_swap.pending_records(store)
    assert len(pending) == 1
    assert blockers[0]["records"] == [pending[0].name]
    assert pending[0].name in blockers[0]["detail"]


def test_R10_T37_user_data_is_identical_after_a_fresh_apply(env):
    root = env.home / ".cfab-branches"
    main = root / "main"
    main.mkdir(parents=True)
    (root / "_setup").mkdir()
    (root / "_setup" / "migration.json").write_text("{}")
    (env.home / ".cfab").symlink_to(main)
    _seed_user_data(env, main)
    before = _user_data(main)
    env.apply()
    assert _kept(before, _user_data(main))


def test_R10_T38_user_data_is_identical_after_a_repair_apply(env):
    env.apply()
    main = env.roots().branches_root / "main"
    _seed_user_data(env, main)
    (env.roots().claude_dir / "agents/a.md").write_text("edited")
    before = _user_data(main)
    env.apply()
    assert _user_data(main) == before


def test_R10_T39_user_data_is_identical_after_a_migration(env):
    store = env.plain()
    _seed_user_data(env, store)
    before = _user_data(store)
    env.apply()
    assert _kept(before, _user_data(env.home / ".cfab-branches" / "main"))


@pytest.mark.parametrize("blocker", ["legacy_server_running", "factory_run_in_flight", "import_unsettled",
                                     "branches_root_exists"])
def test_R10_T40_each_blocker_refuses_cleanly_then_clears(env, blocker):
    import cfab_cli.branchlib.mcp_notify as mcp_notify

    store = env.plain()
    if blocker == "legacy_server_running":
        env.mp.setattr(mcp_notify, "find_mcp_processes", lambda: [{"pid": 4242, "cmdline": "cfab-mcp"}])
    elif blocker == "factory_run_in_flight":
        env.run(store, "abc", status="running", last_heartbeat_at=_ago(minutes=1))
    elif blocker == "import_unsettled":
        (store / ".import-staging" / "records").mkdir(parents=True)
        (store / ".import-staging" / "records" / "swap-1.json").write_text("{}")
    else:
        (env.home / ".cfab-branches" / "main").mkdir(parents=True)
    before = _snapshot(env.home)
    with pytest.raises(env.engine.SetupRefused) as refused:
        env.apply()
    assert blocker in [b["code"] for b in refused.value.details["blockers"]]
    assert _snapshot(env.home) == before
    if blocker == "legacy_server_running":
        env.mp.setattr(mcp_notify, "find_mcp_processes", lambda: [])
    elif blocker == "factory_run_in_flight":
        shutil.rmtree(store / "factory" / "runs" / "abc")
    elif blocker == "import_unsettled":
        shutil.rmtree(store / ".import-staging")
    else:
        shutil.rmtree(env.home / ".cfab-branches")
    assert env.apply()["statuses"]["store"] == "migrated"


def test_R10_T41_three_branches_keep_registry_active_branch_and_contents(env):
    env.layout.ensure_layout(env.roots().layout)
    roots = env.roots()
    root = roots.branches_root
    from cfab_cli.branchlib.paths import create_shared_symlinks

    for name in ("dev", "exp"):
        (root / name / "knowledge").mkdir(parents=True)
        (root / name / "planning").mkdir()
        (root / name / "backlogs").mkdir()
        create_shared_symlinks(root / name)
    for name in ("main", "dev", "exp"):
        (root / name / "knowledge" / f"{name}.json").write_text(name)
        (root / name / "planning" / f"{name}.md").write_text(name)
    env.registry(["main", "dev", "exp"], "dev")
    (env.home / ".cfab").unlink()
    (env.home / ".cfab").symlink_to(root / "dev")
    before = {name: _snapshot(root / name) for name in ("main", "dev", "exp")}
    registry = (root / "metadata.json").read_bytes()
    env.apply()
    assert (root / "metadata.json").read_bytes() == registry
    after = {name: _snapshot(root / name) for name in ("main", "dev", "exp")}
    for name in ("main", "exp"):
        assert after[name] == before[name]
    changed = {k for k in set(after["dev"]) | set(before["dev"]) if after["dev"].get(k) != before["dev"].get(k)}
    manifest = env.home / ".cfab-branches" / "dev" / "manifest.json"
    assert json.loads(manifest.read_text())["active_branch"] == "dev"
    assert all("/dev/factory" in k or k == str(manifest) for k in changed), changed


def _frozen(env: Env, shared: Path, claude: Path) -> dict:
    files = {shared / "templates/factory-v1/x.md": "v1", claude / "agents/factory-qc-v1.md": "qc",
             claude / "skills/cfab-factory-v1/SKILL.md": "skill"}
    for path, text in files.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    return {p: p.read_bytes() for p in files}


def _config_ok(path: Path) -> None:
    data = json.loads(path.read_text())
    assert data["model_tiers"]["primary"] == "opus" and data["model_tiers"]["cross_check"] == "y"
    assert data["x"] == 1
    assert data["model_tiers"]["lens"] == "default" and data["model_tiers"]["verify"] == "default"
    assert data["lens_waves"] == 1


def test_R10_T42_frozen_versions_and_config_keys_survive_apply_repair_and_migration(env):
    config_text = json.dumps({"model_tiers": {"primary": "opus", "cross_check": "y"}, "x": 1})
    env.layout.ensure_layout(env.roots().layout)
    roots = env.roots()
    frozen = _frozen(env, roots.shared_dir, roots.claude_dir)
    config = roots.store_path / "factory" / "config.json"
    config.parent.mkdir(parents=True)
    config.write_text(config_text)
    env.apply()
    assert {p: p.read_bytes() for p in frozen} == frozen
    _config_ok(config)
    (roots.claude_dir / "agents/a.md").write_text("edited")
    env.apply()
    assert {p: p.read_bytes() for p in frozen} == frozen
    _config_ok(config)

    other = env.account.tmp_path / "other-home"
    other.mkdir()
    env.mp.setenv("HOME", str(other))
    store = other / ".cfab"
    (store / "factory").mkdir(parents=True)
    (store / "factory" / "config.json").write_text(config_text)
    (store / "templates" / "factory-v1").mkdir(parents=True)
    (store / "templates" / "factory-v1" / "x.md").write_text("v1")
    claude_frozen = _frozen(env, other / "unused-shared", other / ".claude")
    env.apply()
    shared = other / ".cfab-branches" / "_shared"
    assert (shared / "templates/factory-v1/x.md").read_text() == "v1"
    assert {p: p.read_bytes() for p in claude_frozen if ".claude" in str(p)} == {
        p: v for p, v in claude_frozen.items() if ".claude" in str(p)}
    _config_ok(other / ".cfab" / "factory" / "config.json")


def test_R10_T43_lock_timeout_and_file_system_failure_are_distinct(env):
    from cfab_cli.setup import assets

    env.apply()
    lock = env.roots().layout.lock_file
    lock.write_text(json.dumps({"pid": os.getpid(), "operation": "test", "acquired_at": "now"}))
    with pytest.raises(env.engine.SetupLockTimeout) as timed_out:
        env.apply()
    lock.unlink()
    shutil.rmtree(env.roots().claude_dir / "agents")
    real = assets._replace

    def fail(src, dst):
        if "/agents/" in str(dst):
            raise OSError("disk full")
        real(src, dst)

    env.mp.setattr(assets, "_replace", fail)
    with pytest.raises(env.engine.SetupIOError) as failed:
        env.apply()
    assert type(timed_out.value) is not type(failed.value)


def test_R10_T44_second_apply_after_a_file_system_failure_completes(env):
    from cfab_cli.setup import assets

    real = assets._replace

    def fail(src, dst):
        if "/agents/" in str(dst):
            raise OSError("disk full")
        real(src, dst)

    env.mp.setattr(assets, "_replace", fail)
    with pytest.raises(env.engine.SetupIOError):
        env.apply()
    env.mp.setattr(assets, "_replace", real)
    env.apply()
    agents = env.roots().claude_dir / "agents"
    assert sorted(p.name for p in agents.iterdir()) == ["a.md", "b.md"]


def test_R10_T45_gate_held_during_migration_is_a_lock_timeout(env):
    from cfab_cli.engine import store_gate

    store = env.plain()
    handle = store_gate.acquire_exclusive(store, timeout=1)
    try:
        with pytest.raises(env.engine.SetupLockTimeout):
            env.apply()
    finally:
        handle.release()
    assert store.is_dir() and not store.is_symlink()
    assert not (env.home / ".cfab-branches").exists()


FAKE_ADAPTER = (
    "import os\n"
    "def run(args):\n"
    "    target = args.home / '.agents' / 'skills' / 'x' / 'SKILL.md'\n"
    "    if args.uninstall:\n"
    "        print(f'  REMOVE {target}')\n"
    "        if not args.dry_run:\n"
    "            target.unlink(missing_ok=True)\n"
    "        return 0\n"
    "    if not target.exists():\n"
    "        print(f'  WRITE  {target}')\n"
    "        if not args.dry_run:\n"
    "            target.parent.mkdir(parents=True, exist_ok=True)\n"
    "            target.write_text('x')\n"
    "    return 0\n"
)


def test_R10_T46_a_run_without_codex_keeps_a_recorded_codex_deployment(env):
    (env.payload / "codex/deploy.py").write_text(FAKE_ADAPTER)
    env.account.add_stub("codex")
    env.apply(components=("store", "claude", "codex"))
    assert env.record()["components"]["codex"]["status"] == "deployed"
    (env.account.stubs / "codex").unlink()
    env.apply(components=None)
    env.apply(components=("store", "claude", "codex"))
    assert env.record()["components"]["codex"]["status"] == "deployed"


def test_R10_T47_auto_without_codex_selects_store_and_claude_and_reports_codex_skipped(env):
    result = env.apply(components=None)
    assert result["components"] == ["store", "claude", "sessions"]
    assert result["statuses"]["codex"] == "skipped"
    assert env.record()["components"]["codex"] == {"status": "skipped", "reason": "codex not found on PATH"}
    env.account.add_stub("codex")
    assert env.dry(components=None)["components"] == ["store", "claude", "codex", "sessions"]


def test_R10_T48_fresh_account_dry_run_plans_the_codex_changes_apply_makes(env, monkeypatch):
    monkeypatch.setenv("CODEX_HOME", str(env.home / "codex-home"))
    env.account.add_stub("codex")
    env.account.add_stub("cfab")
    real = env.account.real_payload
    planned = env.dry(payload=real, components=None)
    assert planned["statuses"]["codex"] == "deployed"
    assert not any("Missing shared terminal asset" in w for w in planned["warnings"])
    planned_codex = {p for p in planned["files_touched"] if ".agents" in p or "codex-home" in p}
    applied = env.apply(payload=real, components=None)
    assert applied["statuses"]["codex"] == "deployed"
    assert planned_codex and planned_codex == {p for p in applied["files_touched"]
                                               if ".agents" in p or "codex-home" in p}


def test_R10_T49_plain_dry_run_plans_against_the_store_it_will_migrate(env):
    from cfab_cli.setup import payload

    shared = {f"{item.dest}": item.path.read_text() for item in payload.enumerate_files(env.payload)
              if item.kind == "shared"}
    env.plain(**shared, **{"templates/mine.md": "the user's own"})
    planned = env.dry()
    shared_dir = env.home / ".cfab-branches" / "_shared"
    writes = {a["path"] for a in planned["actions"] if a["op"] == "write" and a["kind"] == "shared"}
    removes = {a["path"] for a in planned["actions"] if a["op"] == "remove"}
    assert writes == set()
    assert removes == {str(shared_dir / "templates" / "mine.md")}
    applied = env.apply()
    assert str(shared_dir / "templates" / "mine.md") in applied["files_touched"]
    assert not (shared_dir / "templates" / "mine.md").exists()


def test_R10_T50_partial_adoption_keeps_the_manifest_entries_of_the_other_components(env):
    placed = _legacy_deploy(env)
    agents = [str(p) for p in placed if "/.claude/agents/" in str(p)]
    env.apply(components=("store",))
    record = env.record()
    assert sorted(f["dest"] for f in record["files"] if f["component"] == "claude") == sorted(agents)
    assert record["components"]["claude"]["status"] == "deployed"
    assert not (env.roots().branches_root / "main" / ".deploy-manifest.json").exists()


def test_R10_T51_apply_reads_the_record_under_the_branch_lock(env, monkeypatch):
    env.apply()
    record_file = env.roots().setup_dir / "record.json"
    real_lock = env.layout.branch_lock

    class PeerWritesFirst:
        def __init__(self, inner):
            self.inner = inner

        def __enter__(self):
            data = json.loads(record_file.read_text())
            data["components"]["codex"] = {"status": "deployed"}
            record_file.write_text(json.dumps(data))
            return self.inner.__enter__()

        def __exit__(self, *exc):
            return self.inner.__exit__(*exc)

    monkeypatch.setattr(env.layout, "branch_lock", lambda layout, *a, **k: PeerWritesFirst(real_lock(layout, *a, **k)))
    (env.payload / "claude-agents/b.md").write_text("# agent b, changed\n")
    env.apply()
    assert env.record()["components"]["codex"]["status"] == "deployed"


def test_R10_T52_deployed_modes_follow_the_umask_without_setuid_or_world_write(env):
    script = env.payload / "cfab/scripts/validate-repo.sh"
    script.chmod(0o4777)
    agent = env.payload / "claude-agents/a.md"
    agent.chmod(0o666)
    old = os.umask(0o022)
    try:
        env.apply()
    finally:
        os.umask(old)
    shared = env.roots().shared_dir
    assert (shared / "scripts/validate-repo.sh").stat().st_mode & 0o7777 == 0o755
    assert (env.home / ".claude/agents/a.md").stat().st_mode & 0o7777 == 0o644
    assert (env.home / ".cfab/factory/config.json").stat().st_mode & 0o777 == 0o644
    assert (shared / "templates/factory/DEPLOY.json").stat().st_mode & 0o777 == 0o644


def test_R10_T53_adopted_manifest_dest_spelled_with_a_doubled_slash_is_not_removed(env):
    placed = _legacy_deploy(env)
    manifest_file = env.roots().branches_root / "main" / ".deploy-manifest.json"
    manifest = json.loads(manifest_file.read_text())
    for artifact in manifest["artifacts"]:
        artifact["dest"] = artifact["dest"].replace("/.claude/", "//.claude/")
    manifest_file.write_text(json.dumps(manifest))
    result = env.apply()
    assert result["removed"] == 0
    assert all(p.exists() for p in placed)


def test_R10_T54_recorded_store_path_outside_the_roots_is_warned_about(env, tmp_path):
    env.apply()
    outside = tmp_path / "elsewhere" / "t.md"
    outside.parent.mkdir()
    outside.write_text("x")
    record_file = env.roots().setup_dir / "record.json"
    data = json.loads(record_file.read_text())
    data["files"].append({"component": "store", "kind": "shared", "dest": str(outside),
                          "payload_path": "cfab/templates/gone.md", "sha256": "0" * 64})
    record_file.write_text(json.dumps(data))
    result = env.apply()
    assert any(str(outside) in w and "outside" in w for w in result["warnings"])
    assert outside.exists()


def test_R10_T55_dry_run_of_a_migration_names_the_export_backup(env):
    env.plain()
    planned = env.dry()
    assert planned["statuses"]["store"] == "migrated"
    assert any("cfab export --all-projects --include-planning" in n for n in planned["notes"])


def test_R10_T56_in_flight_runs_of_a_store_that_does_not_exist_are_none(edge_env):
    env = edge_env
    assert setup_engine()._in_flight(env.roots()) == []


def test_R10_T57_dry_run_lists_codex_changes_and_the_adopted_manifest(edge_env, monkeypatch):
    env = edge_env
    monkeypatch.setenv("CODEX_HOME", str(env.home / "codex-home"))
    engine = setup_engine()
    engine.apply(env.real_payload, explicit=True, components=["store", "claude"])
    manifest = env.home / ".cfab-branches" / "main" / ".deploy-manifest.json"
    (env.home / ".cfab-branches" / "_setup" / "record.json").unlink()
    manifest.write_text('{"artifacts": []}')
    env.add_stub("codex")
    env.add_stub("cfab")
    planned = engine.dry_run(env.real_payload, explicit=True)
    assert str(manifest) in planned["files_touched"]
    assert any(".agents" in p for p in planned["files_touched"])


def test_R10_T58_lock_held_while_the_layout_is_created_is_a_lock_timeout(edge_env):
    env = edge_env
    hold_branch_lock(env.home / ".cfab-branches" / ".branch-lock")
    with pytest.raises(setup_engine().SetupLockTimeout):
        setup_engine().apply(env.payload, explicit=True)


def test_R10_T59_a_migration_refused_after_the_first_check_is_a_refusal(edge_env, monkeypatch):
    env = edge_env
    (env.home / ".cfab").mkdir()
    layout = env.layout

    def refuse(*args):
        raise layout.MigrationRefused([{"code": "legacy_server_running", "detail": "late"}])

    monkeypatch.setattr(layout, "migrate_plain_store", refuse)
    with pytest.raises(setup_engine().SetupRefused):
        setup_engine().apply(env.payload, explicit=True)


def test_R10_T60_a_store_that_cannot_be_moved_is_an_io_error(edge_env, monkeypatch):
    env = edge_env
    (env.home / ".cfab").mkdir()

    def fail(src, dst):
        raise OSError("cross-device")

    monkeypatch.setattr(env.layout, "_rename", fail)
    with pytest.raises(setup_engine().SetupIOError) as failed:
        setup_engine().apply(env.payload, explicit=True)
    assert failed.value.details["code"] == "not_movable"


def test_R10_T61_a_layout_step_that_fails_is_an_io_error(edge_env, monkeypatch):
    env = edge_env
    def fail(layout):
        raise OSError("read-only")

    monkeypatch.setattr(env.layout, "_step_registry", fail)
    with pytest.raises(setup_engine().SetupIOError):
        setup_engine().apply(env.payload, explicit=True)


def test_R10_T62_a_blocked_migration_names_the_export_backup(env):
    store = env.plain()
    env.run(store, "abc", status="running", last_heartbeat_at=_ago(minutes=1))
    assert "cfab export --all-projects --include-planning" in env.dry()["refusal"]["message"]
    with pytest.raises(env.engine.SetupRefused) as refused:
        env.apply()
    assert "cfab export --all-projects --include-planning" in refused.value.message
