"""replace_tree and crash recovery: every checkpoint ends in exactly the old or the new tree."""

from __future__ import annotations

import json
import logging
import time
from pathlib import Path

import pytest

from tests.bundle_support import (  # noqa: F401
    Crash, build_keyword_index, clean_bundle_env, crash_at, envelope, invoke,
    project_dir, put_text, search_hits, set_lock_timeout, tree_bytes, tree_without_locks, write_json_file,
    write_registry,
)

CHECKPOINTS = ["staged", "marker-written", "record-written", "old-moved", "new-moved",
               "registry-committed", "derived", "marker-cleared", "old-removed", "record-cleared"]
EARLY, LATE = CHECKPOINTS[:4], CHECKPOINTS[4:]
ALPHA = "knowledge/projects/alpha"
ENTRY = {"id": "alpha", "path": "alpha-repo", "indexed_at": "2026-06-01T00:00:00Z"}
BETA = {"id": "beta", "path": "beta-repo"}
STAGED = {"overview.md": "zebrafish\n", "systems/new.md": "zebrafish system\n"}
PRESERVED = {"systems/CANDIDATES.json": '{"candidates": []}\n', "DIFF.md": "diff\n", "test-config.json": "{}\n"}
PLANNING_STAGED = {"epics.json": '{"epics": [{"slug": "e1", "name": "E1", "status": "active"}]}\n', "epics/e1/epic.json": '{"slug": "e1", "v": 2}\n'}


@pytest.fixture
def store(cfab_dir: Path, tmp_path: Path) -> Path:
    write_registry(cfab_dir, [{"id": "alpha", "path": "alpha-repo", "indexed_at": "2026-05-01T00:00:00Z"}, BETA])
    alpha = project_dir(cfab_dir, "alpha")
    put_text(alpha / "overview.md", "aardvark\n")
    put_text(alpha / "systems" / "old.md", "aardvark legacy\n")
    for rel, text in PRESERVED.items():
        put_text(alpha / rel, text)
    put_text(alpha / "overview.md.tmp", "tmp\n")
    put_text(alpha / "x.bak", "bak\n")
    put_text(tmp_path / "outside.md", "outside\n")
    (alpha / "systems" / "link.md").symlink_to(tmp_path / "outside.md")
    planning = cfab_dir / "planning"
    put_text(planning / "epics.json", '{"epics": [{"slug": "e1", "name": "E1", "status": "active"}, '
                                       '{"slug": "local-only", "name": "L", "status": "active"}]}\n')
    put_text(planning / "epics" / "e1" / "epic.json", '{"slug": "e1", "v": 1}\n')
    put_text(planning / "epics" / "local-only" / "epic.json", '{"slug": "local-only"}\n')
    put_text(planning / "notes.txt", "notes\n")
    return cfab_dir


def _extract(files):
    def extract(stage: Path) -> None:
        for rel, text in files.items():
            put_text(stage / rel, text)

    return extract


def _swap():
    from cfab_cli.engine import tree_swap

    return tree_swap


def _gate():
    from cfab_cli.engine import store_gate

    return store_gate


def _project_swap(root: Path, target: str = ALPHA, entry=ENTRY, files=STAGED):
    handle = _gate().acquire_exclusive(root)
    try:
        return _swap().replace_tree(root, "project", target, _extract(files), registry_entry=entry)
    finally:
        handle.release()


def _planning_swap(root: Path):
    handle = _gate().acquire_exclusive(root)
    try:
        return _swap().replace_tree(root, "planning", "planning", _extract(PLANNING_STAGED))
    finally:
        handle.release()


def _crash(root: Path, monkeypatch, checkpoint: str, planning: bool = False) -> None:
    crash_at(monkeypatch, checkpoint)
    with pytest.raises(Crash):
        (_planning_swap if planning else _project_swap)(root)
    monkeypatch.setattr(_swap(), "_checkpoint", lambda name: None)


def _recover_with_cli(root: Path) -> None:
    result = invoke(root, ["list", "epics"])
    assert result.exit_code == 0, result.stdout


def _registry(store: Path) -> dict:
    return {p["id"]: p for p in json.loads((store / "knowledge" / "projects.json").read_text())["projects"]}


def _new_alpha_tree() -> dict:
    return {rel: text.encode() for rel, text in {**STAGED, **PRESERVED}.items()}


def _records(store: Path) -> list:
    records = store / ".import-staging" / "records"
    return sorted(records.glob("*.json")) if records.exists() else []


def test_R15_T1_fr14_project_swap_replaces_the_tree(store: Path):
    _project_swap(store)
    alpha = project_dir(store, "alpha")
    assert (alpha / "overview.md").read_text() == "zebrafish\n"
    assert (alpha / "systems" / "new.md").exists()
    assert not (alpha / "systems" / "old.md").exists()


def test_R15_T2_fr14_not_allow_listed_local_files_survive(store: Path):
    before = {rel: (project_dir(store, "alpha") / rel).read_bytes() for rel in PRESERVED}
    _project_swap(store)
    alpha = project_dir(store, "alpha")
    for rel, data in before.items():
        assert (alpha / rel).read_bytes() == data
    assert tree_bytes(alpha) == _new_alpha_tree()


def test_R15_T3_fr14_runtime_artifacts_and_symlinks_are_not_carried(store: Path):
    _project_swap(store)
    alpha = project_dir(store, "alpha")
    for rel in ("overview.md.tmp", "x.bak", "systems/link.md"):
        assert not (alpha / rel).exists() and not (alpha / rel).is_symlink()


def test_R15_T4_fr14_planning_swap_leaves_exactly_the_staged_files(store: Path):
    _planning_swap(store)
    planning = store / "planning"
    assert tree_bytes(planning) == {rel: text.encode() for rel, text in PLANNING_STAGED.items()}
    assert not (planning / "epics" / "local-only").exists() and not (planning / "notes.txt").exists()


def test_R15_T5_fr14_project_swap_upserts_registry_entry_only(store: Path):
    _project_swap(store)
    registry = _registry(store)
    assert registry["alpha"] == ENTRY
    assert registry["beta"] == BETA


def test_R15_T6_fr14_swap_onto_absent_target_creates_it(store: Path):
    gamma = {"id": "gamma", "path": "gamma-repo"}
    _project_swap(store, "knowledge/projects/gamma", gamma)
    assert tree_bytes(project_dir(store, "gamma")) == {rel: t.encode() for rel, t in STAGED.items()}
    assert _registry(store)["gamma"] == gamma


@pytest.mark.parametrize("checkpoint", EARLY)
def test_R15_T7_fr14_project_crash_early_ends_in_old_tree(store: Path, monkeypatch, checkpoint: str):
    before = tree_without_locks(project_dir(store, "alpha"))
    old_entry = _registry(store)["alpha"]
    _crash(store, monkeypatch, checkpoint)
    _recover_with_cli(store)
    assert tree_without_locks(project_dir(store, "alpha")) == before
    assert _registry(store)["alpha"] == old_entry


@pytest.mark.parametrize("checkpoint", LATE)
def test_R15_T8_fr14_project_crash_late_ends_in_new_tree(store: Path, monkeypatch, checkpoint: str):
    _crash(store, monkeypatch, checkpoint)
    _recover_with_cli(store)
    assert tree_bytes(project_dir(store, "alpha")) == _new_alpha_tree()
    assert _registry(store)["alpha"] == ENTRY


@pytest.mark.parametrize("checkpoint", EARLY)
def test_R15_T9_fr14_planning_crash_early_ends_in_old_planning(store: Path, monkeypatch, checkpoint: str):
    before = tree_without_locks(store / "planning")
    _crash(store, monkeypatch, checkpoint, planning=True)
    _recover_with_cli(store)
    assert tree_without_locks(store / "planning") == before


@pytest.mark.parametrize("checkpoint", LATE)
def test_R15_T10_fr14_planning_crash_late_ends_in_new_planning(store: Path, monkeypatch, checkpoint: str):
    _crash(store, monkeypatch, checkpoint, planning=True)
    _recover_with_cli(store)
    assert tree_bytes(store / "planning") == {rel: text.encode() for rel, text in PLANNING_STAGED.items()}


@pytest.mark.parametrize("checkpoint", CHECKPOINTS)
def test_R15_T11_fr14_planning_is_never_missing_after_recovery(store: Path, monkeypatch, checkpoint: str):
    _crash(store, monkeypatch, checkpoint, planning=True)
    _recover_with_cli(store)
    assert (store / "planning" / "epics.json").is_file()


@pytest.mark.parametrize("planning", [False, True])
@pytest.mark.parametrize("checkpoint", ["staged", "marker-written"])
def test_R15_T12_fr14_crash_before_record_leaves_no_record(store: Path, monkeypatch, checkpoint, planning):
    target = store / "planning" if planning else project_dir(store, "alpha")
    before = tree_without_locks(target)
    _crash(store, monkeypatch, checkpoint, planning=planning)
    _recover_with_cli(store)
    assert _records(store) == []
    assert tree_without_locks(target) == before


@pytest.mark.parametrize("planning", [False, True])
@pytest.mark.parametrize("checkpoint", CHECKPOINTS[2:])
def test_R15_T13_fr14_recovery_from_record_on_leaves_no_staging(store: Path, monkeypatch, checkpoint, planning):
    _crash(store, monkeypatch, checkpoint, planning=planning)
    _recover_with_cli(store)
    assert _records(store) == []
    staging = store / ".import-staging"
    assert not staging.exists() or [p.name for p in staging.iterdir()] == []


def test_R15_T14_fr14_record_holds_store_relative_paths(store: Path, monkeypatch):
    _crash(store, monkeypatch, "record-written")
    [record_path] = _records(store)
    record = json.loads(record_path.read_text())
    assert set(record) == {"version", "swap_id", "kind", "target", "staged", "old", "registry_entry",
                           "created_at", "pid"}
    assert record["version"] == 1 and record["kind"] == "project" and record["target"] == ALPHA
    assert not [record[k] for k in ("target", "staged", "old") if record[k].startswith("/")]


def _alpha_hits(root: Path, query: str) -> list:
    return [h for h in search_hits(root, query) if h.get("project_id") == "alpha"]


def test_R15_T15_fr14_search_reflects_a_swap_without_rebuild(store: Path):
    build_keyword_index(store)
    assert _alpha_hits(store, "aardvark")
    _project_swap(store)
    assert _alpha_hits(store, "zebrafish")
    assert not [h for h in search_hits(store, "aardvark") if "old.md" in json.dumps(h)]


def test_R15_T16_fr14_search_reflects_new_tree_after_late_crash(store: Path, monkeypatch):
    build_keyword_index(store)
    _crash(store, monkeypatch, "new-moved")
    _recover_with_cli(store)
    assert _alpha_hits(store, "zebrafish")
    assert search_hits(store, '"aardvark legacy"') == []


def test_R15_T17_fr14_search_reflects_old_tree_after_crash_at_old_moved(store: Path, monkeypatch):
    build_keyword_index(store)
    _crash(store, monkeypatch, "old-moved")
    _recover_with_cli(store)
    assert _alpha_hits(store, "aardvark")
    assert search_hits(store, "zebrafish") == []


def test_R15_T18_fr14_search_reconciled_through_symlinked_root(store: Path, tmp_path: Path, monkeypatch):
    link = tmp_path / "link"
    link.symlink_to(store, target_is_directory=True)
    monkeypatch.setenv("CFAB_DIR", str(link))
    build_keyword_index(link)
    _crash(link, monkeypatch, "derived")
    _recover_with_cli(link)
    assert _alpha_hits(link, "zebrafish")
    assert search_hits(link, '"aardvark legacy"') == []


def test_R15_T19_fr14_marker_entries_are_spelled_under_given_root(store: Path, tmp_path: Path, monkeypatch):
    link = tmp_path / "link"
    link.symlink_to(store, target_is_directory=True)
    _crash(link, monkeypatch, "marker-written")
    markers = list((store / "reindex-journal").glob("*.json"))
    assert len(markers) == 1
    entries = json.loads(markers[0].read_text())["entries"]
    assert entries
    for entry in entries:
        assert entry["path"].startswith(f"{link}/knowledge/")
        assert not entry["path"].startswith(str(store.resolve()))
        assert entry["kind"] == "upsert"


def test_R15_T20_fr14_recover_pending_with_no_records_does_nothing(store: Path):
    before = tree_bytes(store)
    assert _swap().recover_pending(store, wait=False) is False
    assert tree_bytes(store) == before
    assert not (store / ".import-staging").exists()


def test_R15_T21_fr14_recover_pending_with_gate_held_returns_true(store: Path, monkeypatch):
    _crash(store, monkeypatch, "old-moved")
    [record] = _records(store)
    record_bytes = record.read_bytes()
    swap_id = json.loads(record_bytes)["swap_id"]
    holder = _gate().acquire_shared(store)
    try:
        assert _swap().recover_pending(store, wait=False) is True
    finally:
        holder.release()
    assert record.read_bytes() == record_bytes
    assert not project_dir(store, "alpha").exists()
    assert (store / ".import-staging" / swap_id / "old").is_dir()


def test_R15_T22_fr14_root_callback_skips_replay_while_pending(store: Path, monkeypatch):
    _crash(store, monkeypatch, "old-moved")
    markers = list((store / "reindex-journal").glob("*.json"))
    assert markers
    holder = _gate().acquire_shared(store)
    try:
        result = invoke(store, ["list", "epics"])
    finally:
        holder.release()
    assert result.exit_code == 0
    assert all(m.exists() for m in markers)


def test_R15_T23_fr14_unreadable_record_is_set_aside(store: Path, caplog):
    records = store / ".import-staging" / "records"
    records.mkdir(parents=True)
    (records / "abc.json").write_bytes(b"{not json")
    with caplog.at_level(logging.WARNING):
        result = invoke(store, ["create-epic", "e9", "Epic"])
    assert (records / "abc.json.unreadable").exists() and not (records / "abc.json").exists()
    assert any("unreadable" in r.getMessage() for r in caplog.records)
    assert result.exit_code == 0, result.stdout
    assert (store / "planning" / "epics" / "e9").is_dir()


def test_R15_T24_fr14_recovery_is_idempotent_across_a_crash_inside_it(store: Path, monkeypatch):
    before = tree_without_locks(project_dir(store, "alpha"))
    _crash(store, monkeypatch, "old-moved")
    tree_swap = _swap()
    real_rename = tree_swap._rename
    calls = []

    def crashing_rename(src, dst):
        real_rename(src, dst)
        calls.append(dst)
        raise Crash("inside recovery")

    monkeypatch.setattr(tree_swap, "_rename", crashing_rename)
    with pytest.raises(Crash):
        tree_swap.recover_pending(store, wait=False)
    assert calls
    monkeypatch.setattr(tree_swap, "_rename", real_rename)
    _recover_with_cli(store)
    after = tree_without_locks(project_dir(store, "alpha"))
    assert after in (before, _new_alpha_tree())
    assert _records(store) == []


def _generation(store: Path) -> int:
    from cfab_cli import manifest

    return (manifest.read_manifest(store) or {}).get("generation", 0)


def test_R15_T25_fr14_settling_recovery_bumps_manifest(store: Path, monkeypatch):
    _crash(store, monkeypatch, "new-moved")
    generation = _generation(store)
    _recover_with_cli(store)
    assert _generation(store) > generation


def test_R15_T26_fr14_recovery_with_nothing_to_settle_does_not_bump(store: Path):
    generation = _generation(store)
    _swap().recover_pending(store, wait=False)
    assert _generation(store) == generation


def _without_planning(store: Path) -> None:
    import shutil

    shutil.rmtree(store / "planning")


def test_R15_T27_fr14_pending_records_with_exclusive_gate_held_time_out(store: Path, monkeypatch):
    _without_planning(store)
    _crash(store, monkeypatch, "old-moved")
    set_lock_timeout(monkeypatch, 0.3)
    holder = _gate().acquire_exclusive(store)
    try:
        result = invoke(store, ["create-epic", "e1", "Epic"])
    finally:
        holder.release()
    assert result.exit_code == 4
    assert envelope(result)["error"]["code"] == "LOCK_TIMEOUT"
    assert not (store / "planning" / "epics" / "e1").exists()


def test_R15_T28_fr14_gated_verb_recovers_first_then_runs(store: Path, monkeypatch):
    _without_planning(store)
    before = tree_without_locks(project_dir(store, "alpha"))
    _crash(store, monkeypatch, "old-moved")
    result = invoke(store, ["create-epic", "e1", "Epic"])
    assert result.exit_code == 0, result.stdout
    assert tree_without_locks(project_dir(store, "alpha")) == before
    assert _records(store) == []
    assert (store / "planning" / "epics" / "e1").is_dir()


def test_R15_T29_fr14_lock_only_target_counts_as_absent(store: Path):
    before = tree_bytes(project_dir(store, "alpha"))
    base = store / ".import-staging" / "s1"
    base.mkdir(parents=True)
    project_dir(store, "alpha").rename(base / "old")
    put_text(project_dir(store, "alpha") / "index.json.lock", "")
    write_json_file(store / ".import-staging" / "records" / "s1.json", {
        "version": 1, "swap_id": "s1", "kind": "project", "target": ALPHA,
        "staged": ".import-staging/s1/new", "old": ".import-staging/s1/old", "registry_entry": ENTRY,
        "created_at": "2026-06-01T00:00:00Z", "pid": 1,
    })
    _swap().recover_pending(store, wait=True)
    assert tree_bytes(project_dir(store, "alpha")) == before
    assert not (project_dir(store, "alpha") / "index.json.lock").exists()


def test_R15_T30_fr14_inner_registry_transaction_does_not_self_block(store: Path, monkeypatch):
    set_lock_timeout(monkeypatch, 2)
    start = time.monotonic()
    _project_swap(store)
    assert time.monotonic() - start < 2


def test_R15_T31_fr14_ordinary_extract_failure_leaves_old_tree(store: Path):
    before = tree_bytes(project_dir(store, "alpha"))

    def failing(stage: Path) -> None:
        put_text(stage / "overview.md", "partial\n")
        raise RuntimeError("bad entry")

    handle = _gate().acquire_exclusive(store)
    try:
        with pytest.raises(RuntimeError, match="bad entry"):
            _swap().replace_tree(store, "project", ALPHA, failing, registry_entry=ENTRY)
    finally:
        handle.release()
    assert tree_bytes(project_dir(store, "alpha")) == before
    assert _records(store) == []


def test_R15_T32_fr14_completed_swap_removes_staging(store: Path):
    _project_swap(store)
    assert not (store / ".import-staging").exists()


def test_fr14_ordinary_failure_after_record_settles_to_old_tree(store: Path, monkeypatch):
    before = tree_without_locks(project_dir(store, "alpha"))
    tree_swap = _swap()

    def boom(name):
        if name == "old-moved":
            raise OSError("rename went wrong")

    monkeypatch.setattr(tree_swap, "_checkpoint", boom)
    with pytest.raises(OSError):
        _project_swap(store)
    assert tree_without_locks(project_dir(store, "alpha")) == before
    assert _records(store) == []


def _record_for(store: Path, swap_id: str) -> Path:
    path = store / ".import-staging" / "records" / f"{swap_id}.json"
    write_json_file(path, {
        "version": 1, "swap_id": swap_id, "kind": "project", "target": ALPHA,
        "staged": f".import-staging/{swap_id}/new", "old": f".import-staging/{swap_id}/old", "registry_entry": ENTRY,
        "created_at": "2026-06-01T00:00:00Z", "pid": 1,
    })
    return path


def test_R15_T29_fr14_a_target_holding_a_directory_symlink_is_not_absent(store: Path, tmp_path: Path):
    outside = tmp_path / "keep-me"
    put_text(outside / "precious.md", "precious\n")
    base = store / ".import-staging" / "s1"
    base.mkdir(parents=True)
    project_dir(store, "alpha").rename(base / "old")
    project_dir(store, "alpha").mkdir()
    (project_dir(store, "alpha") / "link").symlink_to(outside, target_is_directory=True)
    _record_for(store, "s1")
    _swap().recover_pending(store, wait=True)
    assert (project_dir(store, "alpha") / "link").is_symlink()
    assert (outside / "precious.md").read_text() == "precious\n"


def test_R15_T24_fr14_one_failing_record_does_not_stop_the_others(store: Path, monkeypatch):
    tree_swap = _swap()
    _crash(store, monkeypatch, "old-moved")
    [good] = _records(store)
    bad = _record_for(store, "0-first")
    real = tree_swap._settle

    def settle(root, record):
        if record["swap_id"] == "0-first":
            raise PermissionError(13, "Permission denied")
        return real(root, record)

    monkeypatch.setattr(tree_swap, "_settle", settle)
    with pytest.raises(tree_swap.SettleError) as info:
        tree_swap.recover_pending(store, wait=True)
    assert info.value.details == {"records": ["0-first.json"]}
    assert not good.exists() and bad.exists()
    assert (project_dir(store, "alpha") / "overview.md").read_text() == "aardvark\n"


def test_R15_T27_fr14_an_unsettleable_record_is_an_io_error_not_a_lock_timeout(store: Path, monkeypatch):
    tree_swap = _swap()
    _without_planning(store)
    _crash(store, monkeypatch, "old-moved")
    monkeypatch.setattr(tree_swap, "_rename", lambda src, dst: (_ for _ in ()).throw(PermissionError(13, "denied")))
    result = invoke(store, ["create-epic", "e1", "Epic"])
    assert result.exit_code == 2, result.stdout
    error = envelope(result)["error"]
    assert error["code"] == "IO_ERROR"
    assert error["details"]["records"] == [path.name for path in _records(store)]
    assert not (store / "planning" / "epics" / "e1").exists()


def test_R15_T32_fr14_an_old_tree_that_resists_removal_does_not_keep_the_record(store: Path, monkeypatch):
    tree_swap = _swap()
    real = tree_swap._rmtree

    def rmtree(path):
        if path.name == "old":
            raise PermissionError(13, "denied")
        return real(path)

    monkeypatch.setattr(tree_swap, "_rmtree", rmtree)
    _project_swap(store)
    assert _records(store) == []
    assert (project_dir(store, "alpha") / "overview.md").read_text() == "zebrafish\n"


def test_R15_T32_fr14_the_leftover_sweep_removes_set_aside_records(store: Path):
    from cfab_cli.verbs.bundle_import import remove_leftovers

    put_text(store / ".import-staging" / "records" / "x.json.unreadable", "{")
    put_text(store / ".import-staging" / "s9" / "new" / "overview.md", "stale\n")
    remove_leftovers(store)
    assert not (store / ".import-staging").exists()


@pytest.mark.parametrize("verb", ["export", "preview"])
def test_R15_T28_fr14_export_and_preview_wait_for_a_pending_swap_to_settle(store: Path, tmp_path: Path, monkeypatch,
                                                                         verb: str):
    from tests.bundle_support import export, preview, read_zip, release_later

    before = tree_without_locks(project_dir(store, "alpha"))
    _crash(store, monkeypatch, "old-moved")
    set_lock_timeout(monkeypatch, 5)
    holder = _gate().acquire_shared(store)
    timer = release_later(holder, 0.3)
    try:
        if verb == "export":
            out = tmp_path / "out.zip"
            result = export(store, out, "--projects", "alpha")
            assert result.exit_code == 0, result.stdout
            assert "projects/alpha/knowledge/overview.md" in read_zip(out)
        else:
            result = preview(store, tmp_path / "missing.zip")
            assert envelope(result)["error"]["code"] == "VALIDATION_ERROR"
    finally:
        timer.join()
    assert _records(store) == []
    assert tree_without_locks(project_dir(store, "alpha")) == before


def test_R15_T25_fr14_a_settle_that_fails_with_nothing_settled_does_not_bump(store: Path, monkeypatch):
    from cfab_cli import manifest

    tree_swap = _swap()
    _crash(store, monkeypatch, "old-moved")
    monkeypatch.setattr(tree_swap, "_settle", lambda root, record: (_ for _ in ()).throw(PermissionError(13, "no")))
    bumps = []
    monkeypatch.setattr(manifest, "bump_manifest_best_effort", lambda *a, **k: bumps.append(a))
    with pytest.raises(tree_swap.SettleError):
        tree_swap.recover_pending(store, wait=True)
    assert bumps == []
