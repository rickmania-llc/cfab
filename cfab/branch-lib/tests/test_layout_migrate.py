"""Migrating a plain store into the branch layout: one rename, refused cleanly when unsafe."""

from __future__ import annotations

import errno
import hashlib
import importlib
import json
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from click.testing import CliRunner

from tests.conftest import make_git_worktree

SHARED = ("templates", "guides", "scripts", "CLAUDE.md")


def _fresh(name: str):
    for mod in list(sys.modules):
        if mod.startswith("cfab_branch"):
            del sys.modules[mod]
    return importlib.import_module(name)


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    h = tmp_path / "home"
    h.mkdir()
    monkeypatch.setenv("HOME", str(h))
    monkeypatch.delenv("CFAB_DIR", raising=False)
    return h


@pytest.fixture
def scan():
    """What the replaced legacy-server scan reports; a test appends processes to it."""
    return []


@pytest.fixture
def lay(home, monkeypatch, scan):
    module = _fresh("cfab_branch.layout")
    import cfab_branch.mcp_notify as mcp_notify

    monkeypatch.setattr(mcp_notify, "find_mcp_processes", lambda: list(scan))
    monkeypatch.setattr(module, "LOCK_WAIT_SECONDS", 0.3)
    return module


class FakeGate:
    def __init__(self, error: Exception | None = None, on_call=None):
        self.error = error
        self.on_call = on_call
        self.calls: list[tuple] = []
        self.released = 0

    def __call__(self, path, timeout=None):
        self.calls.append((Path(path), timeout))
        if self.on_call:
            self.on_call()
        if self.error:
            raise self.error
        return self

    def release(self):
        self.released += 1


def _plain(home: Path, full: bool = False) -> Path:
    store = home / ".cfab"
    (store / "knowledge").mkdir(parents=True)
    (store / "knowledge" / "projects.json").write_text(json.dumps({"projects": [{"id": "p"}]}))
    (store / "planning").mkdir()
    (store / "planning" / "epics.json").write_text(json.dumps({"version": "1.0", "epics": [{"slug": "e"}]}))
    (store / "templates" / "factory-v1").mkdir(parents=True)
    (store / "templates" / "factory-v1" / "x.md").write_text("v1")
    (store / "guides").mkdir()
    (store / "guides" / "g.md").write_text("g")
    (store / "scripts").mkdir()
    (store / "scripts" / "s.sh").write_text("s")
    (store / "CLAUDE.md").write_text("c")
    if full:
        run = store / "factory" / "runs" / "r1"
        run.mkdir(parents=True)
        (run / "run-state.json").write_text(json.dumps({"run_id": "r1", "status": "completed"}))
        (store / "factory" / "config.json").write_text(json.dumps({"model_tiers": {"primary": "x"}}))
        (store / "manifest.json").write_text("{}")
        for name in ("knowledge.db", "knowledge.db-wal", "knowledge.db-shm"):
            (store / name).write_bytes(name.encode())
        (store / "reindex-journal").mkdir()
        (store / "reindex-journal" / "j.json").write_text("j")
        (store / "backups").mkdir()
        (store / "backups" / "b.txt").write_text("b")
        make_git_worktree(home.parent / "src-repo", store / "trees" / "wt1")
    return store


def _hashes(root: Path) -> dict:
    return {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in root.rglob("*") if p.is_file() and not p.is_symlink()}


def _snapshot(root: Path) -> dict:
    found = {}
    for p in sorted(root.rglob("*")):
        st = p.lstat()
        body = os.readlink(p) if p.is_symlink() else p.read_bytes() if p.is_file() else None
        found[str(p.relative_to(root))] = (st.st_mtime_ns if not p.is_dir() else None, body)
    return found


def _tree(root: Path) -> dict:
    found = {}
    for p in sorted(root.rglob("*")):
        rel = str(p.relative_to(root))
        if p.name == ".branch-lock":
            continue
        if p.is_symlink():
            found[rel] = ("link", os.readlink(p).replace(str(root), "<root>"))
        elif p.is_file():
            body = p.read_bytes()
            if p.name == "metadata.json":
                data = json.loads(body)
                for b in data["branches"]:
                    b["created_at"] = "*"
                body = json.dumps(data).encode()
            found[rel] = ("file", body)
        else:
            found[rel] = ("dir", None)
    return found


def _run_state(store: Path, run_id: str, **fields) -> None:
    run = store / "factory" / "runs" / run_id
    run.mkdir(parents=True)
    (run / "run-state.json").write_text(json.dumps({"run_id": run_id, **fields}))


def _ago(**delta) -> str:
    return (datetime.now(timezone.utc) - timedelta(**delta)).isoformat()


def test_R4_T1_every_file_survives_with_identical_content(home, lay):
    store = _plain(home, full=True)
    before = _hashes(store)
    lay.migrate_plain_store(lay.resolve_layout(), FakeGate())
    root = home / ".cfab-branches"
    for rel, digest in before.items():
        top = rel.split("/", 1)[0]
        base = root / "_shared" if top in SHARED else root / "main"
        assert hashlib.sha256((base / rel).read_bytes()).hexdigest() == digest, rel


def test_R4_T2_inode_of_a_knowledge_file_is_unchanged(home, lay):
    store = _plain(home, full=True)
    inode = (store / "knowledge" / "projects.json").stat().st_ino
    lay.migrate_plain_store(lay.resolve_layout(), FakeGate())
    assert (home / ".cfab-branches" / "main" / "knowledge" / "projects.json").stat().st_ino == inode


def test_R4_T3_store_links_to_main_and_git_works_in_the_worktree(home, lay):
    _plain(home, full=True)
    lay.migrate_plain_store(lay.resolve_layout(), FakeGate())
    store = home / ".cfab"
    assert store.is_symlink()
    assert store.resolve() == (home / ".cfab-branches" / "main").resolve()
    proc = subprocess.run(["git", "status"], cwd=store / "trees" / "wt1", capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr


def test_R4_T4_frozen_pipeline_version_is_in_the_shared_area(home, lay):
    _plain(home)
    lay.migrate_plain_store(lay.resolve_layout(), FakeGate())
    root = home / ".cfab-branches"
    assert (root / "_shared" / "templates" / "factory-v1" / "x.md").read_text() == "v1"
    assert os.readlink(root / "main" / "templates") == "../_shared/templates"


def test_R4_T5_nothing_but_the_branches_root_appears_beside_the_store(home, lay):
    _plain(home)
    before = sorted(p.name for p in home.iterdir())
    lay.migrate_plain_store(lay.resolve_layout(), FakeGate())
    assert sorted(p.name for p in home.iterdir()) == sorted(before + [".cfab-branches"])
    assert not [p for p in home.rglob("*pre-branch*")]


def test_R4_T6_no_moved_file_is_rewritten(home, lay):
    store = _plain(home, full=True)
    recorded = {str(p.relative_to(store)): (p.stat().st_mtime_ns, p.stat().st_ino)
                for p in store.rglob("*") if p.is_file() and not p.is_symlink()
                and str(p.relative_to(store)).split("/", 1)[0] not in SHARED}
    lay.migrate_plain_store(lay.resolve_layout(), FakeGate())
    main = home / ".cfab-branches" / "main"
    for rel, value in recorded.items():
        st = (main / rel).stat()
        assert (st.st_mtime_ns, st.st_ino) == value, rel


def test_R4_T7_no_blockers_for_a_quiet_plain_store(home, lay):
    _plain(home)
    assert lay.migration_blockers(lay.resolve_layout()) == []


def test_R4_T8_legacy_server_blocks_naming_its_process_ids(home, lay, scan):
    _plain(home)
    scan.extend([{"pid": 4242, "cmdline": "cfab-mcp"}, {"pid": 4343, "cmdline": "cfab_mcp"}])
    before = _snapshot(home)
    blockers = lay.migration_blockers(lay.resolve_layout())
    assert [b["code"] for b in blockers] == ["legacy_server_running"]
    assert "4242" in blockers[0]["detail"] and "4343" in blockers[0]["detail"]
    with pytest.raises(lay.MigrationRefused):
        lay.migrate_plain_store(lay.resolve_layout(), FakeGate())
    assert _snapshot(home) == before


def test_R4_T9_running_run_with_fresh_heartbeat_blocks(home, lay):
    store = _plain(home)
    _run_state(store, "abc", status="running", last_heartbeat_at=_ago(minutes=1))
    before = _snapshot(home)
    blockers = lay.migration_blockers(lay.resolve_layout())
    run = [b for b in blockers if b["code"] == "factory_run_in_flight"]
    assert len(run) == 1
    assert "abc" in run[0]["detail"] and "cfab run cancel abc" in run[0]["detail"]
    with pytest.raises(lay.MigrationRefused):
        lay.migrate_plain_store(lay.resolve_layout(), FakeGate())
    assert _snapshot(home) == before


def test_R4_T10_run_paused_in_testing_blocks(home, lay):
    store = _plain(home)
    _run_state(store, "paused1", status="running", last_heartbeat_at=_ago(hours=48),
               testing_pause={"since": _ago(hours=48)})
    before = _snapshot(home)
    with pytest.raises(lay.MigrationRefused) as refused:
        lay.migrate_plain_store(lay.resolve_layout(), FakeGate())
    assert [b["code"] for b in refused.value.blockers] == ["factory_run_in_flight"]
    assert "paused1" in refused.value.blockers[0]["detail"]
    assert _snapshot(home) == before


def test_R4_T11_abandoned_run_is_not_a_blocker(home, lay):
    store = _plain(home)
    _run_state(store, "old", status="running", last_heartbeat_at=_ago(hours=25))
    codes = [b["code"] for b in lay.migration_blockers(lay.resolve_layout())]
    assert "factory_run_in_flight" not in codes


def test_R4_T12_pending_swap_record_blocks_naming_it_and_the_remedy(home, lay):
    store = _plain(home)
    (store / ".import-staging" / "records").mkdir(parents=True)
    (store / ".import-staging" / "records" / "swap-1.json").write_text("{}")
    before = _snapshot(home)
    blockers = lay.migration_blockers(lay.resolve_layout())
    assert [b["code"] for b in blockers] == ["import_unsettled"]
    assert "swap-1.json" in blockers[0]["detail"]
    assert "run any other cfab verb against the store" in blockers[0]["remedy"]
    with pytest.raises(lay.MigrationRefused):
        lay.migrate_plain_store(lay.resolve_layout(), FakeGate())
    assert _snapshot(home) == before


def test_R4_T13_claimed_sibling_blocks(home, lay):
    _plain(home)
    (home / ".cfab-branches" / "main").mkdir(parents=True)
    layout = lay.Layout(home / ".cfab", home / ".cfab-branches", "plain", "built for the test")
    before = _snapshot(home)
    assert [b["code"] for b in lay.migration_blockers(layout)] == ["branches_root_exists"]
    with pytest.raises(lay.MigrationRefused):
        lay.migrate_plain_store(layout, FakeGate())
    assert _snapshot(home) == before


def test_F14_plain_store_beside_shared_only_sibling_migrates(home, lay):
    store = _plain(home)
    root = home / ".cfab-branches"
    (root / "_shared" / "templates").mkdir(parents=True)
    (root / "_shared" / "templates" / "deployed.md").write_text("from the old deploy")
    assert lay.migration_blockers(lay.resolve_layout()) == []
    assert lay.migrate_plain_store(lay.resolve_layout(), FakeGate()) == "migrated"
    assert os.readlink(store) == str(root / "main")
    assert json.loads((root / "main" / "knowledge" / "projects.json").read_text()) == {"projects": [{"id": "p"}]}
    assert (root / "_shared" / "templates" / "deployed.md").read_text() == "from the old deploy"
    assert [p.read_text() for p in root.glob("_setup/backups/*/main/templates/factory-v1/x.md")] == ["v1"]
    assert (root / "_shared" / "guides" / "g.md").read_text() == "g"


def test_F14_undo_keeps_a_shared_area_a_peer_made_in_a_root_this_call_created(home, lay):
    store = _plain(home)
    root = home / ".cfab-branches"
    with pytest.raises(lay.MigrationError):
        lay.migrate_plain_store(lay.resolve_layout(),
                                FakeGate(error=TimeoutError("busy"), on_call=lambda: (root / "_shared").mkdir()))
    assert (root / "_shared").is_dir()
    assert store.is_dir() and not store.is_symlink()


def test_R4_T14_two_conditions_give_two_entries(home, lay, scan):
    store = _plain(home)
    (store / ".import-staging" / "records").mkdir(parents=True)
    (store / ".import-staging" / "records" / "swap-1.json").write_text("{}")
    scan.append({"pid": 4242, "cmdline": "cfab-mcp"})
    codes = [b["code"] for b in lay.migration_blockers(lay.resolve_layout())]
    assert sorted(codes) == ["import_unsettled", "legacy_server_running"]


def test_R4_T15_marker_holds_start_time_and_store_path_during_the_move(home, lay):
    _plain(home)
    seen = {}

    def read_marker():
        seen.update(json.loads((home / ".cfab-branches" / "_setup" / "migration.json").read_text()))

    lay.migrate_plain_store(lay.resolve_layout(), FakeGate(on_call=read_marker))
    assert datetime.fromisoformat(seen["started_at"]).utcoffset() == timedelta(0)
    assert seen["store_path"] == str(home / ".cfab")


def test_R4_T16_gate_is_called_with_the_store_and_the_wait(home, lay):
    _plain(home)
    gate = FakeGate()
    lay.migrate_plain_store(lay.resolve_layout(), gate)
    assert gate.calls == [(home / ".cfab", 0.3)]
    assert gate.released == 1


def _gate_errors():
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "cfab-cli"))
    try:
        from cfab_cli.engine.store_gate import GateUnsupportedError
        from cfab_cli.engine.transaction import LockTimeoutError
    finally:
        sys.path.pop(0)
    return LockTimeoutError, GateUnsupportedError


def test_R4_T17_gate_held_is_store_busy_and_cleans_up(home, lay):
    store = _plain(home)
    before = _snapshot(store)
    held, _ = _gate_errors()
    with pytest.raises(lay.MigrationError) as failed:
        lay.migrate_plain_store(lay.resolve_layout(), FakeGate(error=held("gate held")))
    assert failed.value.code == "store_busy"
    assert not os.path.lexists(home / ".cfab-branches")
    assert store.is_dir() and not store.is_symlink()
    assert _snapshot(store) == before


def test_R4_T18_rejected_directory_lock_is_store_busy_with_its_cause(home, lay):
    _plain(home)
    _, unsupported = _gate_errors()
    with pytest.raises(lay.MigrationError) as failed:
        lay.migrate_plain_store(lay.resolve_layout(), FakeGate(error=unsupported(errno.ENOLCK, "flock not supported")))
    assert failed.value.code == "store_busy"
    assert "flock not supported" in failed.value.detail
    assert not os.path.lexists(home / ".cfab-branches")


def test_R4_T19_failed_rename_is_not_movable_and_cleans_up(home, lay, monkeypatch):
    store = _plain(home)
    before = _snapshot(store)
    gate = FakeGate()

    def fail(src, dst):
        raise OSError(errno.EXDEV, "Invalid cross-device link")

    monkeypatch.setattr(lay, "_rename", fail)
    with pytest.raises(lay.MigrationError) as failed:
        lay.migrate_plain_store(lay.resolve_layout(), gate)
    assert failed.value.code == "not_movable"
    assert "Invalid cross-device link" in failed.value.detail
    assert not os.path.lexists(home / ".cfab-branches")
    assert _snapshot(store) == before
    assert gate.released == 1


def test_R4_T20_unclaimed_sibling_that_existed_survives_a_failure(home, lay):
    _plain(home)
    (home / ".cfab-branches" / "_setup").mkdir(parents=True)
    held, _ = _gate_errors()
    with pytest.raises(lay.MigrationError):
        lay.migrate_plain_store(lay.resolve_layout(), FakeGate(error=held("gate held")))
    assert (home / ".cfab-branches").is_dir()
    assert not (home / ".cfab-branches" / "_setup" / "migration.json").exists()


def test_R4_T21_branch_lock_held_raises_and_moves_nothing(home, lay, monkeypatch):
    store = _plain(home)
    lock = home / ".cfab-branches" / ".branch-lock"
    lock.parent.mkdir()
    lock.write_text(json.dumps({"pid": os.getpid(), "operation": "test", "acquired_at": "now"}))
    monkeypatch.setattr(lay, "LOCK_WAIT_SECONDS", 0.2)
    with pytest.raises(TimeoutError):
        lay.migrate_plain_store(lay.resolve_layout(), FakeGate())
    assert store.is_dir() and not store.is_symlink()
    assert not (home / ".cfab-branches" / "main").exists()


def _uninterrupted(tmp_path: Path, monkeypatch) -> dict:
    ref = tmp_path / "ref-home"
    ref.mkdir()
    with monkeypatch.context() as m:
        m.setenv("HOME", str(ref))
        lay = _fresh("cfab_branch.layout")
        import cfab_branch.mcp_notify as mcp_notify

        m.setattr(mcp_notify, "find_mcp_processes", lambda: [])
        _plain(ref)
        lay.migrate_plain_store(lay.resolve_layout(), FakeGate())
        return _tree(ref)


def _resume(home: Path) -> dict:
    lay = sys.modules["cfab_branch.layout"]
    layout = lay.resolve_layout()
    assert layout.state == "interrupted"
    lay.ensure_layout(layout)
    return _tree(home)


def test_R4_T22_interrupted_after_the_rename_completes_on_the_next_run(home, tmp_path, monkeypatch):
    expected = _uninterrupted(tmp_path, monkeypatch)
    lay = _fresh("cfab_branch.layout")
    import cfab_branch.mcp_notify as mcp_notify

    monkeypatch.setattr(mcp_notify, "find_mcp_processes", lambda: [])
    _plain(home)

    def stop(_layout):
        raise RuntimeError("stop")

    with monkeypatch.context() as m:
        m.setattr(lay, "_link_store", stop)
        with pytest.raises(RuntimeError):
            lay.migrate_plain_store(lay.resolve_layout(), FakeGate())
    assert _resume(home) == expected


def test_R4_T23_interrupted_after_the_link_completes_on_the_next_run(home, tmp_path, monkeypatch):
    expected = _uninterrupted(tmp_path, monkeypatch)
    lay = _fresh("cfab_branch.layout")
    import cfab_branch.mcp_notify as mcp_notify

    monkeypatch.setattr(mcp_notify, "find_mcp_processes", lambda: [])
    _plain(home)

    def stop(_layout):
        raise RuntimeError("stop")

    with monkeypatch.context() as m:
        m.setattr(lay, "_step_shared_entries", stop)
        with pytest.raises(RuntimeError):
            lay.migrate_plain_store(lay.resolve_layout(), FakeGate())
    assert _resume(home) == expected


@pytest.mark.parametrize("failing", range(4))
def test_R4_T24_interrupted_after_each_shared_entry_completes_on_the_next_run(home, tmp_path, monkeypatch, failing):
    expected = _uninterrupted(tmp_path, monkeypatch)
    lay = _fresh("cfab_branch.layout")
    import cfab_branch.mcp_notify as mcp_notify

    monkeypatch.setattr(mcp_notify, "find_mcp_processes", lambda: [])
    _plain(home)
    real = lay._rename
    calls = []

    def counted(src, dst):
        calls.append(src)
        if len(calls) == failing + 2:
            raise OSError("stop")
        real(src, dst)

    with monkeypatch.context() as m:
        m.setattr(lay, "_rename", counted)
        with pytest.raises(OSError):
            lay.migrate_plain_store(lay.resolve_layout(), FakeGate())
    assert _resume(home) == expected
    shared = home / ".cfab-branches" / "_shared"
    assert sorted(p.read_text() for p in shared.rglob("*") if p.is_file()) == ["c", "g", "s", "v1"]


def test_R4_T25_leftover_marker_beside_a_real_store_migrates(home, lay):
    _plain(home)
    (home / ".cfab-branches" / "_setup").mkdir(parents=True)
    (home / ".cfab-branches" / "_setup" / "migration.json").write_text("{}")
    assert lay.migrate_plain_store(lay.resolve_layout(), FakeGate()) == "migrated"
    assert (home / ".cfab").resolve() == (home / ".cfab-branches" / "main").resolve()


def test_R4_T26_marker_gone_and_main_active_after_success(home, lay):
    _plain(home)
    lay.migrate_plain_store(lay.resolve_layout(), FakeGate())
    root = home / ".cfab-branches"
    assert not (root / "_setup" / "migration.json").exists()
    assert json.loads((root / "metadata.json").read_text())["active_branch"] == "main"


def test_R4_T27_refusal_never_calls_the_gate(home, lay, scan):
    _plain(home)
    scan.append({"pid": 4242, "cmdline": "cfab-mcp"})
    gate = FakeGate()
    with pytest.raises(lay.MigrationRefused):
        lay.migrate_plain_store(lay.resolve_layout(), gate)
    assert gate.calls == []
    assert not os.path.lexists(home / ".cfab-branches")


def test_R4_T28_init_branching_and_backup_constant_are_gone(home):
    package = _fresh("cfab_branch")
    operations = importlib.import_module("cfab_branch.operations")
    assert not hasattr(package, "init_branching")
    assert "init_branching" not in package.__all__
    assert not hasattr(operations, "init_branching")
    assert not hasattr(operations, "PRE_BRANCH_BACKUP")


def test_R4_T29_branch_init_exits_1_names_setup_and_changes_nothing(home):
    _plain(home)
    before = _snapshot(home)
    cli = _fresh("cfab_branch.cli")
    result = CliRunner().invoke(cli.main, ["init"])
    assert result.exit_code == 1
    assert "cfab setup" in result.output
    assert _snapshot(home) == before


def test_R4_T30_not_initialised_handler_names_setup(home):
    _plain(home)
    cli = _fresh("cfab_branch.cli")
    result = CliRunner().invoke(cli.main, ["list"])
    assert "cfab setup" in result.output
    assert "cfab-branch init" not in result.output


def test_R4_T33_existing_empty_sibling_loses_only_the_setup_folder_it_was_given(home, lay):
    _plain(home)
    (home / ".cfab-branches").mkdir()
    held, _ = _gate_errors()
    with pytest.raises(lay.MigrationError):
        lay.migrate_plain_store(lay.resolve_layout(), FakeGate(error=held("gate held")))
    assert (home / ".cfab-branches").is_dir()
    assert not (home / ".cfab-branches" / "_setup").exists()


def test_R4_T34_a_sibling_that_is_a_file_makes_the_store_unsupported(home, lay):
    _plain(home)
    (home / ".cfab-branches").write_text("x")
    assert lay.resolve_layout().state == "unsupported"


def test_R4_T31_a_peer_that_migrated_first_leaves_the_moved_store_intact(home, lay, monkeypatch):
    store = _plain(home)
    before = _hashes(store)
    real_lock = lay.branch_lock
    peer_ran = []

    class PeerFirst:
        def __init__(self, inner):
            self.inner = inner

        def __enter__(self):
            if not peer_ran:
                peer_ran.append(True)
                monkeypatch.setattr(lay, "branch_lock", real_lock)
                assert lay.migrate_plain_store(lay.resolve_layout(), FakeGate()) == lay.MIGRATED
            return self.inner.__enter__()

        def __exit__(self, *exc):
            return self.inner.__exit__(*exc)

    monkeypatch.setattr(lay, "branch_lock", lambda layout, *a, **k: PeerFirst(real_lock(layout, *a, **k)))
    assert lay.migrate_plain_store(lay.resolve_layout(), FakeGate()) == lay.UNCHANGED
    assert store.is_symlink() and store.resolve() == (home / ".cfab-branches" / "main").resolve()
    moved = _hashes(home / ".cfab-branches" / "main")
    kept = {k: v for k, v in before.items() if k.split("/")[0] in ("knowledge", "planning")}
    assert kept and {k: moved.get(k) for k in kept} == kept


def test_R4_T32_a_lock_timeout_leaves_what_the_lock_holder_put_in_the_root(home, lay, monkeypatch):
    store = _plain(home)
    marker = home / ".cfab-branches" / "_setup" / "migration.json"

    class HeldByPeer:
        def __enter__(self):
            marker.parent.mkdir(parents=True, exist_ok=True)
            marker.write_text("{}")
            raise TimeoutError("branch lock held")

        def __exit__(self, *exc):
            return False

    monkeypatch.setattr(lay, "branch_lock", lambda layout, *a, **k: HeldByPeer())
    with pytest.raises(TimeoutError):
        lay.migrate_plain_store(lay.resolve_layout(), FakeGate())
    assert marker.is_file()
    assert store.is_dir() and not store.is_symlink()
