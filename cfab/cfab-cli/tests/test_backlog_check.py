"""Requirement 10 tests: cfab backlog record-check (R10-T2, R10-T8..R10-T10)."""

from __future__ import annotations

import json
from pathlib import Path

from click.testing import CliRunner

from tests.backlog_support import commit_changes, init_git_repo, invoke, register_project_entry, seed_store, snapshot_tree


def _invoke_stdin(cfab_dir: Path, args: list[str], stdin_text: str) -> tuple[int, dict]:
    from cfab_cli.cli import cli

    res = CliRunner().invoke(
        cli,
        args,
        input=stdin_text,
        env={"CFAB_DIR": str(cfab_dir), "CFAB_SESSION_ID": ""},
        catch_exceptions=False,
    )
    return res.exit_code, json.loads(res.stdout)


def test_R10_T2_record_check_applies_all_five_results_type_sure_and_history(cfab_dir: Path, tmp_path: Path) -> None:
    from cfab_cli.engine import backlog as bl

    seed_store(cfab_dir)
    repo = tmp_path / "inventory-service"
    c0 = init_git_repo(
        repo,
        {
            "src/import_rows.py": "\n".join(f"line_{i} = {i}" for i in range(1, 8)) + "\n",
            "src/io/files.py": "\n".join(f"f_{i} = {i}" for i in range(1, 11)) + "\n",
            "src/write.py": "\n".join(f"w_{i} = {i}" for i in range(1, 11)) + "\n",
        },
        branch="main",
    )
    (repo / "src" / "import_rows.py").write_text("\n".join(f"v2_{i} = {i}" for i in range(1, 8)) + "\n", encoding="utf-8")
    c1 = commit_changes(repo, "fix import")
    register_project_entry(cfab_dir, "inventory-service", repo)

    bl.write_new_items(
        cfab_dir,
        "inventory-service",
        [
            {"title": f"Item {i}", "type": "bug", "type_sure": False, "impact": "medium", "place": {"path": "src/write.py", "line": 2, "symbol": None, "commit": c0}}
            for i in range(1, 6)
        ],
        by="factory",
    )

    records = [
        {
            "item": "inventory-service-1", "result": "still_there", "commit": c1, "fixed_in": None,
            "impact": None, "type": "bug",
            "place": {"path": "src/write.py", "line": 6, "symbol": "write_rows"},
            "note": "Still present at shifted line", "evidence": [{"ref": "src/write.py:6", "note": "still there"}],
        },
        {
            "item": "inventory-service-2", "result": "moved", "commit": c1, "fixed_in": None,
            "impact": None, "type": "fix",
            "place": {"path": "src/io/files.py", "line": 4, "symbol": "open_folder"},
            "note": "Moved to io/files.py", "evidence": [{"ref": "src/io/files.py:4", "note": "moved"}],
        },
        {
            "item": "inventory-service-3", "result": "gone", "commit": c1, "fixed_in": c1,
            "impact": None, "type": "bug", "place": None,
            "note": "break replaced by continue",
            "evidence": [{"ref": "src/import_rows.py:5", "note": "continue"}],
        },
        {
            "item": "inventory-service-4", "result": "impact_changed", "commit": c1, "fixed_in": None,
            "impact": "high", "type": "vulnerability", "place": None,
            "note": "now reachable without auth",
            "evidence": [{"ref": "src/write.py:2", "note": "no auth"}],
        },
        {
            "item": "inventory-service-5", "result": "unclear", "commit": c1, "fixed_in": None,
            "impact": None, "type": None, "place": None,
            "note": "ambiguous control flow", "evidence": [],
        },
    ]

    code, env = _invoke_stdin(cfab_dir, ["backlog", "record-check", "--checks-file", "-", "--by", "backlog-checker"], json.dumps(records))
    assert code == 0, env

    loaded = bl.load_backlog(cfab_dir, "inventory-service")
    it1, it2, it3, it4, it5 = (loaded.items[i] for i in range(1, 6))

    assert it1["place"]["line"] == 6 and it1["place"]["symbol"] == "write_rows"
    assert it1["type"] == "bug" and it1["type_sure"] is True and it1["last_check"]["result"] == "still_there"

    assert it2["place"]["path"] == "src/io/files.py" and it2["place"]["line"] == 4
    assert it2["type"] == "fix" and it2["type_sure"] is True

    assert it3["state"] == "fixed" and it3["resolution"]["commit"] == c1
    assert it3["resolution"]["note"] == "break replaced by continue"
    assert it3["last_check"]["evidence"] == [{"ref": "src/import_rows.py:5", "note": "continue"}]
    assert it3["type"] == "bug" and it3["type_sure"] is True
    assert any(h["action"] == "closed" for h in it3["history"])

    assert it4["impact"] == "high" and it4["type"] == "vulnerability" and it4["type_sure"] is True

    assert it5["state"] == "open" and it5["last_check"]["result"] == "unclear"
    assert it5["last_check"]["note"] == "ambiguous control flow" and it5["type_sure"] is False

    for it in (it1, it2, it3, it4, it5):
        assert any(h["action"] == "checked" and h["by"] == "backlog-checker" for h in it["history"])


def test_R10_T8_record_check_deleted_file_evidence_and_reopens(cfab_dir: Path, tmp_path: Path) -> None:
    from cfab_cli.engine import backlog as bl
    from cfab_cli.engine.transaction import Transaction

    seed_store(cfab_dir)
    repo = tmp_path / "inventory-service"
    c0 = init_git_repo(repo, {"src/app.py": "x = 1\n", "src/deleted.py": "y = 2\n"}, branch="main")
    (repo / "src" / "deleted.py").unlink()
    c1 = commit_changes(repo, "delete src/deleted.py")
    register_project_entry(cfab_dir, "inventory-service", repo)

    bl.write_new_items(
        cfab_dir,
        "inventory-service",
        [
            {"title": "Fixed item", "type": "bug", "impact": "medium", "place": {"path": "src/app.py", "line": 1, "symbol": None, "commit": c0}},
            {"title": "Dismissed item", "type": "bug", "impact": "medium", "place": {"path": "src/app.py", "line": 1, "symbol": None, "commit": c0}},
            {"title": "Open deleted item", "type": "bug", "impact": "medium", "place": {"path": "src/deleted.py", "line": 1, "symbol": None, "commit": c0}},
        ],
        by="factory",
    )
    loaded = bl.load_backlog(cfab_dir, "inventory-service")
    bl.close_item(loaded.items[1], commit=c1, feature=None, by="user")
    bl.dismiss_item(loaded.items[2], reason="acceptable", by="user")
    with Transaction(cfab_dir, lock_files=[bl.backlog_meta_path(cfab_dir, "inventory-service")]) as txn:
        bl.stage_backlog_writes(txn, cfab_dir, "inventory-service", loaded.meta, {1: loaded.items[1], 2: loaded.items[2]})

    checks = [
        {"item": "inventory-service-1", "result": "still_there", "commit": c1, "fixed_in": None, "impact": None, "type": None, "place": None, "note": "still present", "evidence": [{"ref": "src/app.py:1", "note": "x"}]},
        {"item": "inventory-service-2", "result": "impact_changed", "commit": c1, "fixed_in": None, "impact": "high", "type": None, "place": None, "note": "worse now", "evidence": [{"ref": "src/app.py:1", "note": "x"}]},
        {"item": "inventory-service-3", "result": "gone", "commit": c1, "fixed_in": None, "impact": None, "type": None, "place": None, "note": "file removed", "evidence": [{"ref": "src/deleted.py", "note": "removed"}]},
    ]
    f = tmp_path / "checks.json"
    f.write_text(json.dumps(checks), encoding="utf-8")
    code, env = invoke(cfab_dir, ["backlog", "record-check", "--checks-file", str(f)])
    assert code == 0, env

    after = bl.load_backlog(cfab_dir, "inventory-service")
    assert after.items[1]["state"] == "open"
    assert after.items[2]["state"] == "open" and after.items[2]["impact"] == "high"
    assert after.items[3]["state"] == "fixed"


def test_R10_T9_record_check_validates_all_before_locking_and_reports_all_faults(cfab_dir: Path, tmp_path: Path) -> None:
    from cfab_cli.engine import backlog as bl

    seed_store(cfab_dir)
    repo = tmp_path / "inventory-service"
    c1 = init_git_repo(repo, {"src/import_rows.py": "\n".join(f"l{i}" for i in range(1, 8)) + "\n"}, branch="main")
    register_project_entry(cfab_dir, "inventory-service", repo)
    register_project_entry(cfab_dir, "shop-api", tmp_path / "shop-api")

    bl.write_new_items(
        cfab_dir,
        "inventory-service",
        [
            {"title": f"Item {i}", "type": "bug", "impact": "medium", "place": {"path": "src/import_rows.py", "line": 1, "symbol": None, "commit": c1}}
            for i in range(1, 4)
        ],
        by="factory",
    )
    before = snapshot_tree(cfab_dir / "backlogs")

    bad_single_cases = [
        {"item": "inventory-service-1", "result": "moved", "commit": c1, "place": None, "note": "x", "evidence": []},
        {"item": "inventory-service-1", "result": "moved", "commit": c1, "place": {"path": "src/missing.py", "line": 1}, "note": "x", "evidence": []},
        {"item": "inventory-service-1", "result": "gone", "commit": c1, "note": "x", "evidence": []},
        {"item": "inventory-service-1", "result": "gone", "commit": c1, "note": "x", "evidence": [{"ref": "src/missing.py:1", "note": "x"}]},
        {"item": "inventory-service-1", "result": "gone", "commit": c1, "note": "x", "evidence": [{"ref": "src/import_rows.py:99", "note": "eof"}]},
        {"item": "inventory-service-1", "result": "gone", "commit": c1, "note": "x", "evidence": [{"ref": "shop-api:src/other.py:1", "note": "other"}]},
        {"item": "inventory-service-1", "result": "impact_changed", "commit": c1, "impact": None, "note": "x", "evidence": []},
        {"item": "inventory-service-1", "result": "impact_changed", "commit": c1, "impact": "medium", "note": "same", "evidence": []},
        {"item": "inventory-service-1", "result": "unclear", "commit": c1, "note": "", "evidence": []},
        {"item": "inventory-service-1", "result": "unclear", "commit": c1, "note": "   ", "evidence": []},
        {"item": "inventory-service-1", "result": "still_there", "commit": "deadbeefdeadbeefdeadbeefdeadbeefdeadbeef", "note": "bad sha", "evidence": []},
    ]
    for idx, rec in enumerate(bad_single_cases):
        f = tmp_path / f"bad_{idx}.json"
        f.write_text(json.dumps([rec]), encoding="utf-8")
        c, e = invoke(cfab_dir, ["backlog", "record-check", "--checks-file", str(f)])
        assert c == 1, f"case {idx} unexpectedly succeeded: {e}"
        assert snapshot_tree(cfab_dir / "backlogs") == before

    # Batch of 3: 1 valid + 2 invalid -> reports BOTH faults and writes nothing
    batch = [
        {"item": "inventory-service-1", "result": "still_there", "commit": c1, "note": "valid", "evidence": []},
        {"item": "inventory-service-2", "result": "unclear", "commit": c1, "note": "  ", "evidence": []},
        {"item": "inventory-service-3", "result": "gone", "commit": c1, "note": "x", "evidence": [{"ref": "src/import_rows.py:99", "note": "eof"}]},
    ]
    fb = tmp_path / "batch.json"
    fb.write_text(json.dumps(batch), encoding="utf-8")
    cb, eb = invoke(cfab_dir, ["backlog", "record-check", "--checks-file", str(fb)])
    assert cb == 1, eb
    faults = eb["error"]["details"].get("faults") or []
    fault_items = {ft.get("item") for ft in faults}
    assert "inventory-service-2" in fault_items and "inventory-service-3" in fault_items
    assert snapshot_tree(cfab_dir / "backlogs") == before


def test_R10_T10_record_check_validates_against_commit_snapshot_not_working_tree(cfab_dir: Path, tmp_path: Path) -> None:
    from cfab_cli.engine import backlog as bl

    seed_store(cfab_dir)
    repo = tmp_path / "inventory-service"
    c1 = init_git_repo(repo, {"src/import_rows.py": "\n".join(f"l{i}" for i in range(1, 8)) + "\n"}, branch="main")
    register_project_entry(cfab_dir, "inventory-service", repo)

    bl.write_new_items(
        cfab_dir,
        "inventory-service",
        [{"title": "Snapshot test", "type": "bug", "impact": "medium", "place": {"path": "src/import_rows.py", "line": 3, "symbol": None, "commit": c1}}],
        by="factory",
    )
    before = snapshot_tree(cfab_dir / "backlogs")

    # Add 20 uncommitted lines and an untracked file in working tree
    (repo / "src" / "import_rows.py").write_text("\n".join(f"l{i}" for i in range(1, 28)) + "\n", encoding="utf-8")
    (repo / "src" / "untracked.py").write_text("u = 1\n", encoding="utf-8")

    f1 = tmp_path / "gone_wt.json"
    f1.write_text(json.dumps([{"item": "inventory-service-1", "result": "gone", "commit": c1, "note": "fixed", "evidence": [{"ref": "src/import_rows.py:15", "note": "new line"}]}]), encoding="utf-8")
    assert invoke(cfab_dir, ["backlog", "record-check", "--checks-file", str(f1)])[0] == 1

    f2 = tmp_path / "moved_wt.json"
    f2.write_text(json.dumps([{"item": "inventory-service-1", "result": "moved", "commit": c1, "place": {"path": "src/untracked.py", "line": 1}, "note": "moved", "evidence": []}]), encoding="utf-8")
    assert invoke(cfab_dir, ["backlog", "record-check", "--checks-file", str(f2)])[0] == 1

    assert snapshot_tree(cfab_dir / "backlogs") == before
