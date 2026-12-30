"""Requirement 1 tests: backlog storage, state transitions, joining, validation, branches, setup."""

from __future__ import annotations

import fcntl
import json
import os
import re
from pathlib import Path

import pytest

from tests.backlog_support import invoke, register_project_entry, seed_store, snapshot_tree


def test_R1_T1_absent_backlog_folder_returns_empty_without_creating_files(cfab_dir: Path) -> None:
    from cfab_cli.engine import backlog as bl

    seed_store(cfab_dir)
    register_project_entry(cfab_dir, "inventory-service")

    loaded = bl.load_backlog(cfab_dir, "inventory-service")
    assert loaded.items == {}
    assert loaded.exists is False
    assert not (cfab_dir / "backlogs" / "inventory-service").exists()


def test_R1_T2_first_item_initializes_backlog_json_and_item_file(cfab_dir: Path) -> None:
    from cfab_cli.engine import backlog as bl

    seed_store(cfab_dir)
    register_project_entry(cfab_dir, "inventory-service")

    created, touched = bl.write_new_items(
        cfab_dir,
        "inventory-service",
        [{
            "title": "read_rows drops trailing rows",
            "type": "bug",
            "type_sure": True,
            "impact": "medium",
            "description": "The loop exits early.",
            "consequence": "Trailing rows are lost.",
        }],
        by="factory",
        now="2026-01-15T10:00:00Z",
    )
    assert len(created) == 1
    assert len(touched) == 2

    meta_path = cfab_dir / "backlogs" / "inventory-service" / "backlog.json"
    item_path = cfab_dir / "backlogs" / "inventory-service" / "items" / "1.json"
    assert meta_path.is_file()
    assert item_path.is_file()

    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    assert meta["schema_version"] == 1
    assert meta["project_id"] == "inventory-service"
    assert meta["next_number"] == 2
    assert meta["updated_at"] == "2026-01-15T10:00:00Z"

    item = json.loads(item_path.read_text(encoding="utf-8"))
    assert item["schema_version"] == 1
    assert item["number"] == 1
    assert re.fullmatch(r"[0-9a-f]{32}", item["uid"])
    assert item["state"] == "open"
    assert item["plan"] is None
    assert item["resolution"] is None
    assert item["merged_into"] is None
    assert item["type_sure"] is True
    assert item["history"] == [{
        "at": "2026-01-15T10:00:00Z",
        "by": "factory",
        "action": "filed",
        "from": None,
        "to": "open",
        "note": None,
    }]


def test_R1_T3_subsequent_item_increments_next_number_and_stages_backlog_first(cfab_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from cfab_cli.engine import backlog as bl
    from cfab_cli.engine.transaction import Transaction

    seed_store(cfab_dir)
    register_project_entry(cfab_dir, "inventory-service")
    bl.write_new_items(
        cfab_dir,
        "inventory-service",
        [{"title": "First", "type": "bug", "type_sure": True, "impact": "medium"}],
        by="user",
        now="2026-01-01T00:00:00Z",
    )

    staged_order: list[str] = []
    orig_write_json = Transaction.write_json

    def spy_write_json(self, path: Path, data: dict, indent: int = 2) -> None:
        staged_order.append(path.name)
        orig_write_json(self, path, data, indent=indent)

    monkeypatch.setattr(Transaction, "write_json", spy_write_json)
    created, _ = bl.write_new_items(
        cfab_dir,
        "inventory-service",
        [{"title": "Second", "type": "fix", "type_sure": True, "impact": "high"}],
        by="user",
        now="2026-01-02T00:00:00Z",
    )
    assert created[0]["number"] == 2
    assert staged_order == ["backlog.json", "2.json"]

    meta = json.loads((cfab_dir / "backlogs" / "inventory-service" / "backlog.json").read_text(encoding="utf-8"))
    assert meta["next_number"] == 3
    assert meta["updated_at"] == "2026-01-02T00:00:00Z"


def test_R1_T4_valid_state_transitions_maintain_plan_resolution_and_history(cfab_dir: Path) -> None:
    from cfab_cli.engine import backlog as bl

    seed_store(cfab_dir)
    register_project_entry(cfab_dir, "inventory-service")
    created, _ = bl.write_new_items(
        cfab_dir,
        "inventory-service",
        [{"title": "Parser issue", "type": "bug", "type_sure": True, "impact": "medium"}],
        by="factory",
        now="2026-01-01T00:00:00Z",
    )
    item = created[0]

    assert bl.plan_item(item, "store-ops", "stock-alerts", by="user", now="2026-01-02T00:00:00Z") is True
    assert item["state"] == "planned"
    assert item["plan"] == {"epic": "store-ops", "feature": "stock-alerts"}
    assert item["resolution"] is None

    sha = "a" * 40
    assert bl.close_item(item, commit=sha, feature=None, by="user", note="fixed loop", now="2026-01-03T00:00:00Z") is True
    assert item["state"] == "fixed"
    assert item["plan"] is None
    assert item["resolution"] == {
        "kind": "fixed",
        "commit": sha,
        "feature": {"epic": "store-ops", "feature": "stock-alerts"},
        "by": "user",
        "at": "2026-01-03T00:00:00Z",
        "note": "fixed loop",
    }

    assert bl.reopen_item(item, by="factory", note="found again", now="2026-01-04T00:00:00Z", found_again=True) is True
    assert item["state"] == "open"
    assert item["plan"] is None
    assert item["resolution"] is None

    assert bl.dismiss_item(item, reason="wontfix", by="user", now="2026-01-05T00:00:00Z") is True
    assert item["state"] == "dismissed"
    assert item["plan"] is None
    assert item["resolution"] == {
        "kind": "dismissed",
        "reason": "wontfix",
        "impact": "medium",
        "by": "user",
        "at": "2026-01-05T00:00:00Z",
    }

    assert bl.reopen_item(item, by="user", note=None, now="2026-01-06T00:00:00Z") is True
    assert item["state"] == "open"
    assert item["plan"] is None
    assert item["resolution"] is None

    actions = [(h["action"], h["from"], h["to"]) for h in item["history"]]
    assert actions == [
        ("filed", None, "open"),
        ("planned", "open", "planned"),
        ("closed", "planned", "fixed"),
        ("reopened", "fixed", "open"),
        ("dismissed", "open", "dismissed"),
        ("reopened", "dismissed", "open"),
    ]


def test_R1_T5_joining_and_unmerging_preserves_file_and_toggles_maybe_visibility(cfab_dir: Path) -> None:
    from cfab_cli.engine import backlog as bl
    from cfab_cli.engine.transaction import Transaction

    seed_store(cfab_dir)
    register_project_entry(cfab_dir, "inventory-service")
    created, _ = bl.write_new_items(
        cfab_dir,
        "inventory-service",
        [
            {
                "title": "Item one",
                "type": "bug",
                "type_sure": True,
                "impact": "medium",
                "sightings": [{"at": "2026-01-01T00:00:00Z", "source": {"kind": "person"}, "how": "filed", "check": None, "title": "Item one", "description": "", "impact": "medium", "place": {"path": None, "line": None, "symbol": None, "commit": None}, "evidence": []}],
            },
            {
                "title": "Item two",
                "type": "bug",
                "type_sure": True,
                "impact": "medium",
                "maybe_same_as": [1],
                "sightings": [{"at": "2026-01-02T00:00:00Z", "source": {"kind": "person"}, "how": "filed", "check": None, "title": "Item two", "description": "", "impact": "medium", "place": {"path": None, "line": None, "symbol": None, "commit": None}, "evidence": []}],
            },
        ],
        by="user",
        now="2026-01-02T00:00:00Z",
    )
    loaded = bl.load_backlog(cfab_dir, "inventory-service")
    loaded.items[1]["maybe_same_as"] = [2]
    assert bl.join_items(loaded.items[2], loaded.items[1], by="user", now="2026-01-03T00:00:00Z") is True
    with Transaction(cfab_dir, lock_files=[bl.backlog_meta_path(cfab_dir, "inventory-service")]) as txn:
        bl.stage_backlog_writes(txn, cfab_dir, "inventory-service", loaded.meta, {1: loaded.items[1], 2: loaded.items[2]}, now="2026-01-03T00:00:00Z")

    raw2 = json.loads(bl.item_path(cfab_dir, "inventory-service", 2).read_text(encoding="utf-8"))
    assert raw2["merged_into"] == 1
    assert raw2["maybe_same_as"] == [1]
    assert len(raw2["sightings"]) == 1

    reloaded = bl.load_backlog(cfab_dir, "inventory-service")
    view1 = bl.resolved_item_view(cfab_dir, "inventory-service", reloaded.items, 1)
    assert len(view1["sightings"]) == 2
    assert 2 not in view1["maybe_same_as"]

    assert bl.unmerge_item(reloaded.items[2], reloaded.items[1], by="user", now="2026-01-04T00:00:00Z") is True
    with Transaction(cfab_dir, lock_files=[bl.backlog_meta_path(cfab_dir, "inventory-service")]) as txn:
        bl.stage_backlog_writes(txn, cfab_dir, "inventory-service", reloaded.meta, {1: reloaded.items[1], 2: reloaded.items[2]}, now="2026-01-04T00:00:00Z")

    final = bl.load_backlog(cfab_dir, "inventory-service")
    assert final.items[2]["merged_into"] is None
    view2 = bl.resolved_item_view(cfab_dir, "inventory-service", final.items, 2)
    assert view2["maybe_same_as"] == [1]
    assert [h["action"] for h in final.items[1]["history"][-2:]] == ["merged", "unmerged"]
    assert [h["action"] for h in final.items[2]["history"][-2:]] == ["merged", "unmerged"]


def test_R1_T6_validate_clean_with_orphaned_plan_and_unregistered_project(cfab_dir: Path) -> None:
    from cfab_cli.engine import backlog as bl
    from cfab_cli.engine.transaction import Transaction

    seed_store(cfab_dir)
    register_project_entry(cfab_dir, "inventory-service")
    bl.write_new_items(
        cfab_dir,
        "inventory-service",
        [{"title": "Planned item", "type": "bug", "type_sure": True, "impact": "high"}],
        by="user",
        now="2026-01-01T00:00:00Z",
    )
    loaded = bl.load_backlog(cfab_dir, "inventory-service")
    bl.plan_item(loaded.items[1], "store-ops", "deleted-feat", by="user", now="2026-01-02T00:00:00Z")
    with Transaction(cfab_dir, lock_files=[bl.backlog_meta_path(cfab_dir, "inventory-service")]) as txn:
        bl.stage_backlog_writes(txn, cfab_dir, "inventory-service", loaded.meta, {1: loaded.items[1]}, now="2026-01-02T00:00:00Z")

    # Add an unregistered project backlog directly on disk
    retired_item = bl.make_item(number=1, title="Legacy bug", item_type="bug", impact="low", type_sure=True, by="user", now="2026-01-01T00:00:00Z")
    retired_dir = cfab_dir / "backlogs" / "retired-service" / "items"
    retired_dir.mkdir(parents=True)
    (cfab_dir / "backlogs" / "retired-service" / "backlog.json").write_text(
        json.dumps({"schema_version": 1, "project_id": "retired-service", "next_number": 2, "updated_at": "2026-01-01T00:00:00Z"}),
        encoding="utf-8",
    )
    (retired_dir / "1.json").write_text(json.dumps(retired_item), encoding="utf-8")

    code, env = invoke(cfab_dir, ["validate"])
    assert code == 0, env
    assert env["result"] == {"clean": True, "issues": []}


def test_R1_T7_branches_and_setup_include_backlogs(setup_account, monkeypatch: pytest.MonkeyPatch) -> None:
    from cfab_cli.setup import engine as setup_engine

    payload = setup_account.small_payload()
    res1 = setup_engine.apply(payload, components=["store"], roots=setup_account.roots())
    assert res1["statuses"]["store"] in ("created", "migrated", "refreshed")
    store = setup_account.roots().store_path
    assert (store / "backlogs").is_dir()

    # Second setup run changes nothing
    res2 = setup_engine.apply(payload, components=["store"], roots=setup_account.roots())
    assert res2["written"] == 0
    assert res2["files_touched"] == []

    # Add a backlog item on active branch and create a second branch
    item_file = store / "backlogs" / "inventory-service" / "items" / "1.json"
    item_file.parent.mkdir(parents=True, exist_ok=True)
    item_file.write_text('{"schema_version": 1, "number": 1}\n', encoding="utf-8")

    import cfab_cli.branchlib.operations as ops
    import cfab_cli.branchlib.config as bcfg

    assert "backlogs" in bcfg.VERSIONED_CONTENT_DIRS
    second = ops.create_branch("second")
    assert (second / "backlogs" / "inventory-service" / "items" / "1.json").read_text(encoding="utf-8") == '{"schema_version": 1, "number": 1}\n'


def test_R1_T8_numbering_recovers_from_missing_or_stale_backlog_json(cfab_dir: Path) -> None:
    from cfab_cli.engine import backlog as bl

    seed_store(cfab_dir)
    register_project_entry(cfab_dir, "inventory-service")
    items_dir = cfab_dir / "backlogs" / "inventory-service" / "items"
    items_dir.mkdir(parents=True)
    for num in (2, 5):
        item = bl.make_item(number=num, title=f"Item {num}", item_type="bug", impact="medium", type_sure=True, by="user", now="2026-01-01T00:00:00Z")
        (items_dir / f"{num}.json").write_text(json.dumps(item), encoding="utf-8")

    # Missing backlog.json
    created, _ = bl.write_new_items(
        cfab_dir,
        "inventory-service",
        [{"title": "Recovered A", "type": "bug", "type_sure": True, "impact": "low"}],
        by="user",
        now="2026-01-02T00:00:00Z",
    )
    assert created[0]["number"] == 6
    meta = json.loads((cfab_dir / "backlogs" / "inventory-service" / "backlog.json").read_text(encoding="utf-8"))
    assert meta["next_number"] == 7

    # Stale next_number (3 < 6)
    meta["next_number"] = 3
    (cfab_dir / "backlogs" / "inventory-service" / "backlog.json").write_text(json.dumps(meta), encoding="utf-8")
    created2, _ = bl.write_new_items(
        cfab_dir,
        "inventory-service",
        [{"title": "Recovered B", "type": "bug", "type_sure": True, "impact": "low"}],
        by="user",
        now="2026-01-03T00:00:00Z",
    )
    assert created2[0]["number"] == 7
    meta2 = json.loads((cfab_dir / "backlogs" / "inventory-service" / "backlog.json").read_text(encoding="utf-8"))
    assert meta2["next_number"] == 8


def test_R1_T9_unknown_keys_survive_writes_untouched(cfab_dir: Path) -> None:
    from cfab_cli.engine import backlog as bl
    from cfab_cli.engine.transaction import Transaction

    seed_store(cfab_dir)
    register_project_entry(cfab_dir, "inventory-service")
    created, _ = bl.write_new_items(
        cfab_dir,
        "inventory-service",
        [{
            "title": "Original",
            "type": "bug",
            "type_sure": True,
            "impact": "medium",
            "place": {"path": "src/a.py", "line": 4, "symbol": "fn", "commit": None},
            "sightings": [{"at": "2026-01-01T00:00:00Z", "source": {"kind": "person"}, "how": "filed", "check": None, "title": "Original", "description": "", "impact": "medium", "place": {"path": "src/a.py", "line": 4, "symbol": "fn", "commit": None}, "evidence": []}],
        }],
        by="user",
        now="2026-01-01T00:00:00Z",
    )
    loaded = bl.load_backlog(cfab_dir, "inventory-service")
    item = loaded.items[1]
    bl.dismiss_item(item, reason="wontfix", by="user", now="2026-01-02T00:00:00Z")
    item["desktop_pin"] = True
    item["place"]["extra_loc"] = "x"
    item["sightings"][0]["extra_sight"] = 42
    item["resolution"]["extra_res"] = "y"
    with Transaction(cfab_dir, lock_files=[bl.backlog_meta_path(cfab_dir, "inventory-service")]) as txn:
        bl.stage_backlog_writes(txn, cfab_dir, "inventory-service", loaded.meta, {1: item}, now="2026-01-02T00:00:00Z")

    # Mutate title while dismissed -> resolution.extra_res preserved
    loaded2 = bl.load_backlog(cfab_dir, "inventory-service")
    bl.change_item(loaded2.items[1], title="Renamed", by="user", now="2026-01-03T00:00:00Z")
    with Transaction(cfab_dir, lock_files=[bl.backlog_meta_path(cfab_dir, "inventory-service")]) as txn:
        bl.stage_backlog_writes(txn, cfab_dir, "inventory-service", loaded2.meta, {1: loaded2.items[1]}, now="2026-01-03T00:00:00Z")

    raw = json.loads(bl.item_path(cfab_dir, "inventory-service", 1).read_text(encoding="utf-8"))
    assert raw["desktop_pin"] is True
    assert raw["place"]["extra_loc"] == "x"
    assert raw["sightings"][0]["extra_sight"] == 42
    assert raw["resolution"]["extra_res"] == "y"

    # Reopen -> top-level, place, and sightings unknown keys still survive
    loaded3 = bl.load_backlog(cfab_dir, "inventory-service")
    bl.reopen_item(loaded3.items[1], by="user", now="2026-01-04T00:00:00Z")
    with Transaction(cfab_dir, lock_files=[bl.backlog_meta_path(cfab_dir, "inventory-service")]) as txn:
        bl.stage_backlog_writes(txn, cfab_dir, "inventory-service", loaded3.meta, {1: loaded3.items[1]}, now="2026-01-04T00:00:00Z")
    raw2 = json.loads(bl.item_path(cfab_dir, "inventory-service", 1).read_text(encoding="utf-8"))
    assert raw2["desktop_pin"] is True
    assert raw2["place"]["extra_loc"] == "x"
    assert raw2["sightings"][0]["extra_sight"] == 42


def test_R1_T10_reopened_flag_is_computed_and_excludes_manual_reopen(cfab_dir: Path) -> None:
    from cfab_cli.engine import backlog as bl
    from cfab_cli.engine.transaction import Transaction

    seed_store(cfab_dir)
    register_project_entry(cfab_dir, "inventory-service")
    bl.write_new_items(
        cfab_dir,
        "inventory-service",
        [
            {"title": "Found again item", "type": "bug", "type_sure": True, "impact": "medium"},
            {"title": "Manually reopened item", "type": "bug", "type_sure": True, "impact": "medium"},
        ],
        by="factory",
        now="2026-01-01T00:00:00Z",
    )
    loaded = bl.load_backlog(cfab_dir, "inventory-service")
    sha = "b" * 40
    bl.close_item(loaded.items[1], commit=sha, feature=None, by="user", note=None, now="2026-01-02T00:00:00Z")
    bl.reopen_item(loaded.items[1], by="factory", note="found again", now="2026-01-03T00:00:00Z", found_again=True)
    bl.close_item(loaded.items[2], commit=sha, feature=None, by="user", note=None, now="2026-01-02T00:00:00Z")
    bl.reopen_item(loaded.items[2], by="user", note=None, now="2026-01-03T00:00:00Z", found_again=False)
    with Transaction(cfab_dir, lock_files=[bl.backlog_meta_path(cfab_dir, "inventory-service")]) as txn:
        bl.stage_backlog_writes(txn, cfab_dir, "inventory-service", loaded.meta, {1: loaded.items[1], 2: loaded.items[2]}, now="2026-01-03T00:00:00Z")

    raw1 = json.loads(bl.item_path(cfab_dir, "inventory-service", 1).read_text(encoding="utf-8"))
    assert "reopened" not in raw1

    reloaded = bl.load_backlog(cfab_dir, "inventory-service")
    assert bl.resolved_item_view(cfab_dir, "inventory-service", reloaded.items, 1)["reopened"] is True
    assert bl.resolved_item_view(cfab_dir, "inventory-service", reloaded.items, 2)["reopened"] is False

    # After a subsequent change, reopened becomes False
    bl.change_item(reloaded.items[1], impact="high", by="user", now="2026-01-04T00:00:00Z")
    assert bl.resolved_item_view(cfab_dir, "inventory-service", reloaded.items, 1)["reopened"] is False


def test_R1_T12_older_branch_without_backlogs_remains_valid_and_switchable(setup_account) -> None:
    import shutil
    from cfab_cli.setup import engine as setup_engine
    import cfab_cli.branchlib.operations as ops

    payload = setup_account.small_payload()
    setup_engine.apply(payload, components=["store"], roots=setup_account.roots())

    legacy_dir = ops.create_branch("legacy", empty=True)
    if (legacy_dir / "backlogs").exists():
        shutil.rmtree(legacy_dir / "backlogs")
    assert not (legacy_dir / "backlogs").exists()

    sw = ops.switch_branch("legacy")
    assert sw["current"] == "legacy"

    code, env = invoke(setup_account.roots().store_path, ["validate"])
    assert code == 0, env
    assert env["result"]["clean"] is True


def test_R1_T13_setup_remove_preserves_backlogs(setup_account) -> None:
    from cfab_cli.setup import engine as setup_engine

    payload = setup_account.small_payload()
    setup_engine.apply(payload, components=["store"], roots=setup_account.roots())
    store = setup_account.roots().store_path
    item_file = store / "backlogs" / "inventory-service" / "items" / "1.json"
    item_file.parent.mkdir(parents=True, exist_ok=True)
    raw = b'{"schema_version": 1, "number": 1, "uid": "0123456789abcdef0123456789abcdef"}\n'
    item_file.write_bytes(raw)

    setup_engine.remove(payload, components=["store"], roots=setup_account.roots())
    assert item_file.read_bytes() == raw


def test_R1_T14_higher_schema_version_refused_without_writes(cfab_dir: Path) -> None:
    from cfab_cli.engine import backlog as bl
    from cfab_cli.validation.errors import PreconditionError

    seed_store(cfab_dir)
    register_project_entry(cfab_dir, "inventory-service")
    bdir = cfab_dir / "backlogs" / "inventory-service"
    (bdir / "items").mkdir(parents=True)
    meta_path = bdir / "backlog.json"
    meta_bytes = json.dumps({"schema_version": 2, "project_id": "inventory-service", "next_number": 2, "updated_at": "2026-01-01T00:00:00Z"}).encode("utf-8")
    meta_path.write_bytes(meta_bytes)

    with pytest.raises(PreconditionError) as exc_info:
        bl.load_backlog(cfab_dir, "inventory-service")
    assert exc_info.value.details.get("reason") == "newer_backlog"
    assert "Update cfab on this machine" in exc_info.value.message
    assert str(meta_path) in exc_info.value.details.get("path", "")
    assert meta_path.read_bytes() == meta_bytes

    # Also test newer schema_version on item file
    meta_path.write_text(json.dumps({"schema_version": 1, "project_id": "inventory-service", "next_number": 2, "updated_at": "2026-01-01T00:00:00Z"}), encoding="utf-8")
    item_path = bdir / "items" / "1.json"
    item_bytes = json.dumps({"schema_version": 2, "number": 1}).encode("utf-8")
    item_path.write_bytes(item_bytes)
    with pytest.raises(PreconditionError) as exc_info2:
        bl.write_new_items(cfab_dir, "inventory-service", [{"title": "X", "type": "bug", "type_sure": True, "impact": "low"}], by="user")
    assert exc_info2.value.details.get("reason") == "newer_backlog"
    assert "Update cfab on this machine" in exc_info2.value.message
    assert str(item_path) in exc_info2.value.details.get("path", "")
    assert item_path.read_bytes() == item_bytes


def test_R1_T15_held_lock_fails_with_lock_timeout(cfab_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from cfab_cli.engine import backlog as bl
    from cfab_cli.engine import transaction as txn_mod
    from cfab_cli import error_mapping, envelope

    seed_store(cfab_dir)
    register_project_entry(cfab_dir, "inventory-service")
    lock_path = cfab_dir / "backlogs" / "inventory-service" / "backlog.json.lock"
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(txn_mod, "_LOCK_TIMEOUT", 0.15)

    with open(lock_path, "w", encoding="utf-8") as fh:
        fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            with pytest.raises(txn_mod.LockTimeoutError) as exc_info:
                bl.write_new_items(
                    cfab_dir,
                    "inventory-service",
                    [{"title": "Blocked", "type": "bug", "type_sure": True, "impact": "low"}],
                    by="user",
                )
            code, _, _, exit_code = error_mapping.classify(exc_info.value)
            assert code == envelope.EC_LOCK_TIMEOUT
            assert exit_code == envelope.EXIT_LOCK_TIMEOUT
            assert not (cfab_dir / "backlogs" / "inventory-service" / "items").exists()
        finally:
            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)


def test_R1_T16_mid_transaction_io_fault_rolls_back_cleanly(cfab_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from cfab_cli.engine import backlog as bl
    from cfab_cli.engine.transaction import Transaction, TransactionError

    seed_store(cfab_dir)
    register_project_entry(cfab_dir, "inventory-service")
    bl.write_new_items(
        cfab_dir,
        "inventory-service",
        [{"title": "original", "type": "bug", "type_sure": True, "impact": "medium"}],
        by="user",
        now="2026-01-01T00:00:00Z",
    )
    meta_path = bl.backlog_meta_path(cfab_dir, "inventory-service")
    item_path = bl.item_path(cfab_dir, "inventory-service", 1)
    before_meta = meta_path.read_bytes()
    before_item = item_path.read_bytes()

    real_replace = os.replace
    calls = {"n": 0}

    def failing_replace(src, dst):
        # First target gets backed up (1), then replaced (2); second target backed up (3), then fail on replace (4)
        calls["n"] += 1
        if calls["n"] == 4:
            raise OSError("injected disk error")
        return real_replace(src, dst)

    monkeypatch.setattr(os, "replace", failing_replace)
    loaded = bl.load_backlog(cfab_dir, "inventory-service")
    bl.change_item(loaded.items[1], title="mutated", by="user", now="2026-01-02T00:00:00Z")
    with pytest.raises(TransactionError):
        with Transaction(cfab_dir, lock_files=[meta_path]) as txn:
            bl.stage_backlog_writes(txn, cfab_dir, "inventory-service", loaded.meta, {1: loaded.items[1]}, now="2026-01-02T00:00:00Z")

    monkeypatch.setattr(os, "replace", real_replace)
    assert meta_path.read_bytes() == before_meta
    assert item_path.read_bytes() == before_item


def _write_valid_item(cfab_dir: Path, project_id: str, file_number: int, **overrides) -> Path:
    from cfab_cli.engine import backlog as bl

    item = bl.make_item(number=file_number, title=f"Item {file_number}", item_type="bug", impact="medium", type_sure=True, by="user", now="2026-01-01T00:00:00Z")
    item.update(overrides)
    path = bl.item_path(cfab_dir, project_id, file_number)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(item, indent=2) + "\n", encoding="utf-8")
    meta_path = bl.backlog_meta_path(cfab_dir, project_id)
    if not meta_path.exists():
        meta_path.write_text(json.dumps({"schema_version": 1, "project_id": project_id, "next_number": file_number + 1, "updated_at": "2026-01-01T00:00:00Z"}), encoding="utf-8")
    else:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        if meta.get("next_number", 1) <= file_number:
            meta["next_number"] = file_number + 1
            meta_path.write_text(json.dumps(meta), encoding="utf-8")
    return path


def test_R1_T17_validate_detects_every_class_of_backlog_corruption(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def fresh_store(name: str) -> Path:
        store = tmp_path / name
        store.mkdir()
        seed_store(store)
        register_project_entry(store, "inventory-service")
        register_project_entry(store, "shop-api")
        return store

    # (a) unreadable JSON
    s = fresh_store("case-a")
    p = _write_valid_item(s, "inventory-service", 1)
    p.write_text("{broken", encoding="utf-8")
    code, env = invoke(s, ["validate"])
    assert code == 1 and env["result"]["clean"] is False
    assert any("inventory-service" in i and "1" in i for i in env["result"]["issues"])

    # (b) number differs from filename
    s = fresh_store("case-b")
    _write_valid_item(s, "inventory-service", 2, number=9)
    code, env = invoke(s, ["validate"])
    assert code == 1 and any("inventory-service" in i and "2" in i for i in env["result"]["issues"])

    # (c) duplicate uid across projects
    s = fresh_store("case-c")
    dup_uid = "a" * 32
    _write_valid_item(s, "inventory-service", 1, uid=dup_uid)
    _write_valid_item(s, "shop-api", 1, uid=dup_uid)
    code, env = invoke(s, ["validate"])
    assert code == 1 and any("uid" in i.lower() and ("shop-api" in i or "inventory-service" in i) for i in env["result"]["issues"])

    # (d) invalid type / impact / state
    for field, bad_val in (("type", "chore"), ("impact", "urgent"), ("state", "archived")):
        s = fresh_store(f"case-d-{field}")
        _write_valid_item(s, "inventory-service", 1, **{field: bad_val})
        code, env = invoke(s, ["validate"])
        assert code == 1 and any("inventory-service" in i and "1" in i for i in env["result"]["issues"])

    # (e) plan/resolution state mismatch
    for label, overrides in (
        ("planned-no-plan", {"state": "planned", "plan": None}),
        ("open-with-res", {"state": "open", "resolution": {"kind": "fixed"}}),
        ("fixed-no-res", {"state": "fixed", "resolution": None}),
    ):
        s = fresh_store(f"case-e-{label}")
        _write_valid_item(s, "inventory-service", 1, **overrides)
        code, env = invoke(s, ["validate"])
        assert code == 1 and any("inventory-service" in i and "1" in i for i in env["result"]["issues"])

    # (f) merged_into missing or cycle
    s = fresh_store("case-f-missing")
    _write_valid_item(s, "inventory-service", 1, merged_into=99)
    code, env = invoke(s, ["validate"])
    assert code == 1 and any("inventory-service" in i and "1" in i for i in env["result"]["issues"])

    s = fresh_store("case-f-cycle")
    _write_valid_item(s, "inventory-service", 1, merged_into=2)
    _write_valid_item(s, "inventory-service", 2, merged_into=1)
    code, env = invoke(s, ["validate"])
    assert code == 1 and any("inventory-service" in i and ("1" in i or "2" in i) for i in env["result"]["issues"])

    # (g) next_number not higher than highest number
    s = fresh_store("case-g")
    _write_valid_item(s, "inventory-service", 2)
    meta_path = s / "backlogs" / "inventory-service" / "backlog.json"
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    meta["next_number"] = 2
    meta_path.write_text(json.dumps(meta), encoding="utf-8")
    code, env = invoke(s, ["validate"])
    assert code == 1 and any("inventory-service" in i and "next_number" in i for i in env["result"]["issues"])

    # (h) duplicate sighting (run_id, finding) across items in one backlog + combined across two projects
    s = fresh_store("case-h")
    sighting = {
        "at": "2026-01-01T00:00:00Z",
        "source": {"kind": "run", "run_id": "11111111-1111-4111-8111-111111111111", "finding": "B-1", "epic": "store-ops", "feature": "stock-alerts"},
        "how": "filed",
        "check": None,
        "title": "dup",
        "description": "",
        "impact": "medium",
        "place": {"path": None, "line": None, "symbol": None, "commit": None},
        "evidence": [],
    }
    _write_valid_item(s, "inventory-service", 1, sightings=[sighting])
    _write_valid_item(s, "inventory-service", 2, sightings=[sighting])
    _write_valid_item(s, "shop-api", 1, type="chore")
    code, env = invoke(s, ["validate"])
    assert code == 1
    assert any("inventory-service" in i and ("1" in i or "2" in i) for i in env["result"]["issues"])
    assert any("shop-api" in i and "1" in i for i in env["result"]["issues"])


def test_R1_T18_refused_or_noop_writes_never_create_folder_or_lock(cfab_dir: Path) -> None:
    from cfab_cli.engine import backlog as bl
    from cfab_cli.validation.errors import PreconditionError

    seed_store(cfab_dir)
    register_project_entry(cfab_dir, "inventory-service")

    with pytest.raises(PreconditionError) as exc_info:
        bl.write_new_items(cfab_dir, "ghost-project", [{"title": "X", "type": "bug", "type_sure": True, "impact": "low"}], by="user")
    assert exc_info.value.details.get("reason") == "unknown_project"

    created, touched = bl.write_new_items(cfab_dir, "inventory-service", [], by="user")
    assert created == [] and touched == []

    assert not (cfab_dir / "backlogs" / "ghost-project").exists()
    assert not (cfab_dir / "backlogs" / "inventory-service").exists()
    assert list((cfab_dir / "backlogs").rglob("*.lock")) if (cfab_dir / "backlogs").exists() else [] == []


def test_R1_T19_unrelated_verbs_never_touch_backlogs_and_search_excludes_it(cfab_dir: Path, tmp_path: Path) -> None:
    from cfab_cli.engine import backlog as bl

    seed_store(cfab_dir)
    repo_dir = tmp_path / "inv-repo"
    repo_dir.mkdir()
    register_project_entry(cfab_dir, "inventory-service", repo_dir)
    (cfab_dir / "knowledge" / "projects" / "inventory-service").mkdir(parents=True, exist_ok=True)

    # Create epic + feature via CLI
    assert invoke(cfab_dir, ["create-epic", "store-ops", "Store Ops"])[0] == 0
    assert invoke(cfab_dir, ["create-feature", "store-ops", "stock-alerts", "Stock Alerts", "--related-projects", "inventory-service", "--objective", "Obj", "--scope", "Scope"])[0] == 0

    bl.write_new_items(
        cfab_dir,
        "inventory-service",
        [{"title": "quasarflux glitch", "type": "bug", "type_sure": True, "impact": "high", "description": "quasarflux appears here"}],
        by="user",
        now="2026-01-01T00:00:00Z",
    )
    before = snapshot_tree(cfab_dir / "backlogs" / "inventory-service")
    assert before

    # archive-feature, delete-feature, archive-epic, delete-epic, archive-project, index reset, rebuild, search
    assert invoke(cfab_dir, ["archive-feature", "store-ops", "stock-alerts"])[0] == 0
    assert invoke(cfab_dir, ["delete-feature", "store-ops", "stock-alerts"])[0] == 0
    assert invoke(cfab_dir, ["archive-epic", "store-ops"])[0] == 0
    assert invoke(cfab_dir, ["delete-epic", "store-ops"])[0] == 0
    assert invoke(cfab_dir, ["archive-project", "inventory-service"])[0] == 0
    invoke(cfab_dir, ["index", "reset", "inventory-service", "--confirm"])
    assert invoke(cfab_dir, ["rebuild", "--fts-only"])[0] == 0
    code, search_env = invoke(cfab_dir, ["search", "quasarflux", "--mode", "keyword"])
    assert code == 0, search_env
    assert search_env["result_count"] == 0

    after = snapshot_tree(cfab_dir / "backlogs" / "inventory-service")
    assert after == before


def test_R5_T80_a_store_branch_has_the_proposals(setup_account) -> None:
    from cfab_cli.branchlib import operations as ops
    from cfab_cli.setup import engine as setup_engine

    setup_engine.apply(setup_account.small_payload(), components=["store"], roots=setup_account.roots())
    source = setup_account.roots().store_path / "backlogs" / "shop-api" / "proposals" / "p-4be19c27.json"
    source.parent.mkdir(parents=True)
    source.write_text('{"schema_version": 1, "id": "p-4be19c27"}\n', encoding="utf-8")
    copied = ops.create_branch("second") / "backlogs" / "shop-api" / "proposals" / "p-4be19c27.json"
    assert copied.read_bytes() == source.read_bytes()


def test_R11_T8_names_as_the_desktop_judges_them() -> None:
    from cfab_cli.engine.backlog import parse_item_ref
    from cfab_cli.engine.backlog_proposal import _ID_RE

    names = json.loads((Path(__file__).parent / "fixtures/backlog_names_1.json").read_text("utf-8"))
    assert {name: parse_item_ref(name) is not None for name in names["items"]} == names["items"]
    assert {name: _ID_RE.fullmatch(name) is not None for name in names["proposals"]} == names["proposals"]
