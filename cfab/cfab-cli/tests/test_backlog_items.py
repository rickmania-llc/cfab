"""Requirement 2 tests: plain backlog CLI commands, filters, refusals, merging, and session isolation."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.backlog_support import init_git_repo, invoke, register_project_entry, seed_store


def _seed_two_projects(cfab_dir: Path, tmp_path: Path) -> tuple[Path, str]:
    seed_store(cfab_dir)
    repo = tmp_path / "inventory-service"
    sha = init_git_repo(repo)
    register_project_entry(cfab_dir, "inventory-service", repo)
    register_project_entry(cfab_dir, "shop-api", tmp_path / "shop-api")
    return repo, sha


def test_R2_T1_list_filters_sorts_and_reports_unfiltered_counts(cfab_dir: Path, tmp_path: Path) -> None:
    from cfab_cli.engine import backlog as bl
    from cfab_cli.engine.transaction import Transaction

    _seed_two_projects(cfab_dir, tmp_path)
    run_id = "11111111-1111-4111-8111-111111111111"
    # Create 5 items in inventory-service covering all filters
    bl.write_new_items(
        cfab_dir,
        "inventory-service",
        [
            {
                "title": "Low bug in import",
                "type": "bug",
                "impact": "low",
                "place": {"path": "src/import_rows.py", "line": 5, "symbol": "read_rows", "commit": None},
                "last_check": {"at": "2026-01-01T00:00:00Z", "commit": None, "by": "factory", "result": "still_there", "note": None, "evidence": []},
            },
            {
                "title": "Critical vuln in io",
                "type": "vulnerability",
                "impact": "critical",
                "place": {"path": "src/io/files.py", "line": 10, "symbol": None, "commit": None},
                "last_check": {"at": "2026-01-01T00:00:00Z", "commit": None, "by": "factory", "result": "still_there", "note": None, "evidence": []},
            },
            {
                "title": "High fix in io",
                "type": "fix",
                "impact": "high",
                "place": {"path": "src/io/files.py", "line": 20, "symbol": None, "commit": None},
                "maybe_same_as": [2],
                "last_check": None,
                "sightings": [{
                    "at": "2026-01-01T00:00:00Z",
                    "source": {"kind": "run", "run_id": run_id, "finding": "B-1", "epic": "store-ops", "feature": "stock-alerts"},
                    "how": "filed",
                    "check": None,
                    "title": "High fix",
                    "description": "Causes silent Truncation on large files",
                    "impact": "high",
                    "place": {"path": "src/io/files.py", "line": 20, "symbol": None, "commit": None},
                    "evidence": [],
                }],
            },
            {
                "title": "Medium bug dismissed",
                "type": "bug",
                "impact": "medium",
                "place": {"path": "src/import_rows.py", "line": 12, "symbol": None, "commit": None},
            },
            {
                "title": "Merged duplicate",
                "type": "bug",
                "impact": "high",
                "place": {"path": "src/io/files.py", "line": 22, "symbol": None, "commit": None},
            },
        ],
        by="factory",
        now="2026-01-01T00:00:00Z",
    )
    loaded = bl.load_backlog(cfab_dir, "inventory-service")
    bl.plan_item(loaded.items[1], "store-ops", "stock-alerts", by="user", now="2026-01-02T00:00:00Z")
    bl.dismiss_item(loaded.items[4], reason="not real", by="user", now="2026-01-02T00:00:00Z")
    bl.join_items(loaded.items[5], loaded.items[3], by="user", now="2026-01-02T00:00:00Z")
    with Transaction(cfab_dir, lock_files=[bl.backlog_meta_path(cfab_dir, "inventory-service")]) as txn:
        bl.stage_backlog_writes(txn, cfab_dir, "inventory-service", loaded.meta, {1: loaded.items[1], 3: loaded.items[3], 4: loaded.items[4], 5: loaded.items[5]}, now="2026-01-02T00:00:00Z")

    # Add 1 open high item in shop-api
    bl.write_new_items(
        cfab_dir,
        "shop-api",
        [{"title": "Shop API bug", "type": "bug", "impact": "high"}],
        by="user",
        now="2026-01-01T00:00:00Z",
    )

    # Default list: open & planned, non-merged, sorted by impact then number
    code, env = invoke(cfab_dir, ["backlog", "list", "inventory-service"])
    assert code == 0, env
    data = env["data"]
    assert [it["item"] for it in data["items"]] == [
        "inventory-service-2",  # critical open
        "inventory-service-3",  # high open
        "inventory-service-1",  # low planned
    ]
    assert data["shown"] == 3
    counts_all = data["counts"]
    assert counts_all["by_state"]["open"] == 2
    assert counts_all["by_state"]["planned"] == 1
    assert counts_all["by_state"]["dismissed"] == 1
    assert counts_all["by_state"]["fixed"] == 0
    assert counts_all["by_impact"]["critical"] == 1
    assert counts_all["by_type"]["vulnerability"] == 1

    # Individual filters preserve unfiltered counts
    for args, expected in [
        (["--type", "bug,fix", "--state", "all"], ["inventory-service-3", "inventory-service-4", "inventory-service-1"]),
        (["--impact", "high,medium", "--state", "all"], ["inventory-service-3", "inventory-service-4"]),
        (["--file", "src/io"], ["inventory-service-2", "inventory-service-3"]),
        (["--words", "truncation"], ["inventory-service-3"]),
        (["--run", run_id], ["inventory-service-3"]),
        (["--unchecked"], ["inventory-service-3"]),
        (["--maybe"], ["inventory-service-3"]),
        (["--merged", "--state", "all"], ["inventory-service-5"]),
    ]:
        c, e = invoke(cfab_dir, ["backlog", "list", "inventory-service", *args])
        assert c == 0, (args, e)
        assert [it["item"] for it in e["data"]["items"]] == expected, (args, e["data"]["items"])
        assert e["data"]["shown"] == len(expected)
        assert e["data"]["counts"] == counts_all

    # Combined filters
    c, e = invoke(
        cfab_dir,
        [
            "backlog", "list", "inventory-service",
            "--type", "bug,fix", "--impact", "high,medium", "--state", "all",
            "--file", "src/io", "--words", "truncation", "--run", run_id,
            "--unchecked", "--maybe",
        ],
    )
    assert c == 0, e
    assert [it["item"] for it in e["data"]["items"]] == ["inventory-service-3"]
    assert e["data"]["counts"] == counts_all

    # --all-projects includes both projects
    c, e = invoke(cfab_dir, ["backlog", "list", "--all-projects"])
    assert c == 0, e
    names = [it["item"] for it in e["data"]["items"]]
    assert "inventory-service-2" in names and "shop-api-1" in names


def test_R2_T2_show_returns_joined_sightings_and_missing_feature(cfab_dir: Path, tmp_path: Path) -> None:
    from cfab_cli.engine import backlog as bl
    from cfab_cli.engine.transaction import Transaction

    _seed_two_projects(cfab_dir, tmp_path)
    bl.write_new_items(
        cfab_dir,
        "inventory-service",
        [
            {
                "title": "Main item",
                "type": "bug",
                "impact": "high",
                "sightings": [{"at": "2026-01-01T00:00:00Z", "source": {"kind": "person"}, "how": "filed", "check": None, "title": "S1", "description": "", "impact": "high", "place": {"path": None, "line": None, "symbol": None, "commit": None}, "evidence": []}],
            },
            {
                "title": "Merged item",
                "type": "bug",
                "impact": "medium",
                "sightings": [{"at": "2026-01-02T00:00:00Z", "source": {"kind": "person"}, "how": "filed", "check": None, "title": "S2", "description": "", "impact": "medium", "place": {"path": None, "line": None, "symbol": None, "commit": None}, "evidence": []}],
            },
        ],
        by="user",
    )
    loaded = bl.load_backlog(cfab_dir, "inventory-service")
    bl.plan_item(loaded.items[1], "store-ops", "missing-feat", by="user")
    bl.join_items(loaded.items[2], loaded.items[1], by="user")
    with Transaction(cfab_dir, lock_files=[bl.backlog_meta_path(cfab_dir, "inventory-service")]) as txn:
        bl.stage_backlog_writes(txn, cfab_dir, "inventory-service", loaded.meta, {1: loaded.items[1], 2: loaded.items[2]})

    code, env = invoke(cfab_dir, ["backlog", "show", "inventory-service-1", "inventory-service-2"])
    assert code == 0, env
    by_name = {it["item"]: it for it in env["data"]["items"]}
    assert len(by_name["inventory-service-1"]["sightings"]) == 2
    assert by_name["inventory-service-1"]["feature_missing"] is True
    assert by_name["inventory-service-2"]["merged_into"] == 1


def test_R2_T3_add_single_with_stdin_and_batch_items_file(cfab_dir: Path, tmp_path: Path) -> None:
    repo, sha = _seed_two_projects(cfab_dir, tmp_path)
    short_sha = sha[:7]

    code, env = invoke(
        cfab_dir,
        [
            "backlog", "add", "inventory-service",
            "--title", "Empty line stops parser",
            "--type", "bug",
            "--impact", "high",
            "--description-file", "-",
            "--consequence", "Rows lost",
            "--file", "src/import_rows.py",
            "--line", "5",
            "--symbol", "read_rows",
            "--commit", short_sha,
            "--by", "user",
        ],
        stdin="Detailed stdin description.",
    )
    assert code == 0, env
    assert env["post_cascade"]["backlog"]["filed"] == ["inventory-service-1"]

    raw = json.loads((cfab_dir / "backlogs" / "inventory-service" / "items" / "1.json").read_text(encoding="utf-8"))
    assert raw["type_sure"] is True
    assert raw["description"] == "Detailed stdin description."
    assert raw["place"]["commit"] == sha
    assert raw["sightings"][0]["source"] == {"kind": "person"}

    # Batch 40 roadmap items
    batch_file = tmp_path / "batch.json"
    entries = [
        {
            "title": f"Roadmap issue {i}",
            "type": "bug",
            "impact": "medium",
            "description": f"Desc {i}",
            "consequence": f"Cons {i}",
            "source": {"kind": "roadmap", "epic": "store-ops", "roadmap": "q1", "doc": "risks", "entry": f"H-{i}"},
        }
        for i in range(1, 41)
    ]
    batch_file.write_text(json.dumps(entries), encoding="utf-8")

    code2, env2 = invoke(cfab_dir, ["backlog", "add", "inventory-service", "--items-file", str(batch_file)])
    assert code2 == 0, env2
    assert len(env2["post_cascade"]["backlog"]["filed"]) == 40
    item2 = json.loads((cfab_dir / "backlogs" / "inventory-service" / "items" / "2.json").read_text(encoding="utf-8"))
    assert item2["sightings"][0]["source"]["entry"] == "H-1"


def test_R2_T4_change_plan_close_reopen_dismiss_atomically(cfab_dir: Path, tmp_path: Path) -> None:
    repo, sha = _seed_two_projects(cfab_dir, tmp_path)
    assert invoke(cfab_dir, ["create-epic", "store-ops", "Store Ops"])[0] == 0
    assert invoke(cfab_dir, ["create-feature", "store-ops", "stock-alerts", "Stock Alerts", "--related-projects", "inventory-service", "--objective", "Obj", "--scope", "Scope"])[0] == 0

    assert invoke(cfab_dir, ["backlog", "add", "inventory-service", "--title", "One", "--type", "bug", "--impact", "medium"])[0] == 0
    assert invoke(cfab_dir, ["backlog", "add", "inventory-service", "--title", "Two", "--type", "bug", "--impact", "low"])[0] == 0
    assert invoke(cfab_dir, ["backlog", "add", "shop-api", "--title", "Shop one", "--type", "fix", "--impact", "medium"])[0] == 0

    # Plant maybe_same_as [1] on item 2
    p2 = cfab_dir / "backlogs" / "inventory-service" / "items" / "2.json"
    d2 = json.loads(p2.read_text(encoding="utf-8"))
    d2["maybe_same_as"] = [1]
    p2.write_text(json.dumps(d2), encoding="utf-8")

    code, env = invoke(cfab_dir, ["backlog", "change", "inventory-service-2", "--impact", "high", "--not-same-as", "inventory-service-1"])
    assert code == 0, env
    d2_after = json.loads(p2.read_text(encoding="utf-8"))
    assert d2_after["impact"] == "high"
    assert d2_after["type_sure"] is True
    assert d2_after["maybe_same_as"] == []

    code, env = invoke(cfab_dir, ["backlog", "plan", "inventory-service-1", "shop-api-1", "--feature", "store-ops/stock-alerts", "--by", "cfab-review"])
    assert code == 0, env
    for proj in ("inventory-service", "shop-api"):
        raw = json.loads((cfab_dir / "backlogs" / proj / "items" / "1.json").read_text(encoding="utf-8"))
        assert raw["state"] == "planned"
        assert raw["history"][-1]["by"] == "cfab-review"

    code, env = invoke(cfab_dir, ["backlog", "close", "inventory-service-1", "--commit", sha, "--note", "Fixed in loop"])
    assert code == 0, env
    raw1 = json.loads((cfab_dir / "backlogs" / "inventory-service" / "items" / "1.json").read_text(encoding="utf-8"))
    assert raw1["state"] == "fixed" and raw1["plan"] is None
    assert raw1["resolution"]["feature"] == {"epic": "store-ops", "feature": "stock-alerts"}
    assert raw1["history"][-1]["plan"] == {"epic": "store-ops", "feature": "stock-alerts"}

    code, env = invoke(cfab_dir, ["backlog", "reopen", "inventory-service-1", "--note", "Regression"])
    assert code == 0, env
    raw1 = json.loads((cfab_dir / "backlogs" / "inventory-service" / "items" / "1.json").read_text(encoding="utf-8"))
    assert raw1["state"] == "open"

    code, env = invoke(cfab_dir, ["backlog", "dismiss", "inventory-service-1", "--reason", "By design"])
    assert code == 0, env
    raw1 = json.loads((cfab_dir / "backlogs" / "inventory-service" / "items" / "1.json").read_text(encoding="utf-8"))
    assert raw1["state"] == "dismissed"
    assert raw1["resolution"]["reason"] == "By design"
    assert raw1["resolution"]["impact"] == "medium"


def test_R2_T5_merge_and_unmerge_follow_rules(cfab_dir: Path, tmp_path: Path) -> None:
    _seed_two_projects(cfab_dir, tmp_path)
    assert invoke(cfab_dir, ["backlog", "add", "inventory-service", "--title", "Target", "--type", "bug", "--impact", "medium"])[0] == 0
    assert invoke(cfab_dir, ["backlog", "add", "inventory-service", "--title", "Source", "--type", "bug", "--impact", "high"])[0] == 0

    p2 = cfab_dir / "backlogs" / "inventory-service" / "items" / "2.json"
    d2 = json.loads(p2.read_text(encoding="utf-8"))
    d2["maybe_same_as"] = [1]
    p2.write_text(json.dumps(d2), encoding="utf-8")

    code, env = invoke(cfab_dir, ["backlog", "merge", "inventory-service-2", "--into", "inventory-service-1"])
    assert code == 0, env
    assert env["post_cascade"]["impact_notice"]["source_impact"] == "high"
    assert env["post_cascade"]["impact_notice"]["target_impact"] == "medium"

    raw1 = json.loads((cfab_dir / "backlogs" / "inventory-service" / "items" / "1.json").read_text(encoding="utf-8"))
    assert raw1["impact"] == "medium"

    _, lst = invoke(cfab_dir, ["backlog", "list", "inventory-service"])
    assert [it["item"] for it in lst["data"]["items"]] == ["inventory-service-1"]

    _, shown = invoke(cfab_dir, ["backlog", "show", "inventory-service-1"])
    assert len(shown["data"]["items"][0]["sightings"]) == 2

    # Add a sighting to item 1 in between
    p1 = cfab_dir / "backlogs" / "inventory-service" / "items" / "1.json"
    d1 = json.loads(p1.read_text(encoding="utf-8"))
    d1["sightings"].append({"at": "2026-01-05T00:00:00Z", "source": {"kind": "person"}, "how": "like", "check": None, "title": "Middle sighting", "description": "", "impact": "medium", "place": {"path": None, "line": None, "symbol": None, "commit": None}, "evidence": []})
    p1.write_text(json.dumps(d1), encoding="utf-8")

    code, env = invoke(cfab_dir, ["backlog", "unmerge", "inventory-service-2"])
    assert code == 0, env
    _, shown2 = invoke(cfab_dir, ["backlog", "show", "inventory-service-1", "inventory-service-2"])
    by_name = {it["item"]: it for it in shown2["data"]["items"]}
    assert len(by_name["inventory-service-1"]["sightings"]) == 2
    assert len(by_name["inventory-service-2"]["sightings"]) == 1
    assert by_name["inventory-service-2"]["merged_into"] is None
    assert by_name["inventory-service-2"]["maybe_same_as"] == [1]


def test_R2_T6_plain_backlog_verbs_in_unlinked_and_cfab_skill() -> None:
    from cfab_cli.cli import cli
    from cfab_cli.sessionlib import work

    expected = {"list", "show", "add", "change", "dismiss", "close", "reopen", "plan", "merge", "unmerge"}
    assert expected <= set(cli.commands["backlog"].commands)
    for verb in expected:
        assert f"backlog {verb}" in work.UNLINKED

    skill_path = Path(__file__).resolve().parents[2] / "deploy" / "claude-skills" / "cfab" / "SKILL.md"
    skill_text = skill_path.read_text(encoding="utf-8")
    for verb in expected:
        assert f"backlog {verb}" in skill_text


def test_R2_T7_item_lookup_handles_hyphens_digits_and_uids(cfab_dir: Path) -> None:
    from cfab_cli.engine import backlog as bl

    seed_store(cfab_dir)
    register_project_entry(cfab_dir, "site-2-api")
    uid = "0123456789abcdef0123456789abcdef"
    item = bl.make_item(number=14, title="Hyphenated", item_type="bug", impact="medium", type_sure=True, uid=uid)
    p = bl.item_path(cfab_dir, "site-2-api", 14)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(item), encoding="utf-8")
    bl.backlog_meta_path(cfab_dir, "site-2-api").write_text(
        json.dumps({"schema_version": 1, "project_id": "site-2-api", "next_number": 15, "updated_at": "2026-01-01T00:00:00Z"}),
        encoding="utf-8",
    )

    c1, e1 = invoke(cfab_dir, ["backlog", "show", "site-2-api-14"])
    assert c1 == 0 and e1["data"]["items"][0]["number"] == 14
    c2, e2 = invoke(cfab_dir, ["backlog", "show", uid])
    assert c2 == 0 and e2["data"]["items"][0]["item"] == "site-2-api-14"

    c3, e3 = invoke(cfab_dir, ["backlog", "show", "site-2-api-abc"])
    assert c3 == 1 and e3["error"]["details"]["reason"] == "unknown_item"


def test_R2_T8_repeating_state_change_with_same_outcome_is_noop(cfab_dir: Path, tmp_path: Path) -> None:
    _seed_two_projects(cfab_dir, tmp_path)
    assert invoke(cfab_dir, ["backlog", "add", "inventory-service", "--title", "Idempotent", "--type", "bug", "--impact", "medium"])[0] == 0
    assert invoke(cfab_dir, ["backlog", "dismiss", "inventory-service-1", "--reason", "By design"])[0] == 0

    meta_path = cfab_dir / "backlogs" / "inventory-service" / "backlog.json"
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    meta["updated_at"] = "2026-01-01T00:00:00Z"
    meta_path.write_text(json.dumps(meta), encoding="utf-8")
    item_path = cfab_dir / "backlogs" / "inventory-service" / "items" / "1.json"
    before_hist = len(json.loads(item_path.read_text(encoding="utf-8"))["history"])
    assert before_hist == 2

    code, env = invoke(cfab_dir, ["backlog", "dismiss", "inventory-service-1", "--reason", "By design"])
    assert code == 0, env
    assert len(json.loads(item_path.read_text(encoding="utf-8"))["history"]) == 2
    assert json.loads(meta_path.read_text(encoding="utf-8"))["updated_at"] == "2026-01-01T00:00:00Z"


def test_R2_T9_adding_same_roadmap_items_file_twice_counts_already_there(cfab_dir: Path, tmp_path: Path) -> None:
    _seed_two_projects(cfab_dir, tmp_path)
    f = tmp_path / "roadmap.json"
    entries = [
        {
            "title": f"Risk {i}",
            "type": "bug",
            "impact": "medium",
            "source": {"kind": "roadmap", "epic": "store-ops", "roadmap": "q1", "doc": "risks", "entry": f"R-{i}"},
        }
        for i in range(1, 4)
    ]
    f.write_text(json.dumps(entries), encoding="utf-8")

    c1, e1 = invoke(cfab_dir, ["backlog", "add", "inventory-service", "--items-file", str(f)])
    assert c1 == 0 and len(e1["post_cascade"]["backlog"]["filed"]) == 3

    c2, e2 = invoke(cfab_dir, ["backlog", "add", "inventory-service", "--items-file", str(f)])
    assert c2 == 0, e2
    assert e2["post_cascade"]["backlog"]["filed"] == []
    assert e2["post_cascade"]["backlog"]["already_there"] == 3
    assert len(list((cfab_dir / "backlogs" / "inventory-service" / "items").glob("*.json"))) == 3


def test_R2_T10_commit_without_local_repo_accepted_with_commit_checked_false(cfab_dir: Path, tmp_path: Path) -> None:
    seed_store(cfab_dir)
    register_project_entry(cfab_dir, "inventory-service", tmp_path / "does-not-exist")
    assert invoke(cfab_dir, ["backlog", "add", "inventory-service", "--title", "Bug", "--type", "bug", "--impact", "medium"])[0] == 0

    sha = "1234567890abcdef1234567890abcdef12345678"
    code, env = invoke(cfab_dir, ["backlog", "close", "inventory-service-1", "--commit", sha])
    assert code == 0, env
    assert env["post_cascade"]["commit_checked"] is False
    raw = json.loads((cfab_dir / "backlogs" / "inventory-service" / "items" / "1.json").read_text(encoding="utf-8"))
    assert raw["resolution"]["commit"] == sha


def test_R2_T11_archived_projects_and_unregistered_folders(cfab_dir: Path) -> None:
    from cfab_cli.engine import backlog as bl

    seed_store(cfab_dir)
    register_project_entry(cfab_dir, "legacy-api", archived=True)
    bl.write_new_items(cfab_dir, "legacy-api", [{"title": "Old", "type": "bug", "impact": "low"}], by="user")

    # Unregistered folder on disk
    orphan = bl.make_item(number=1, title="Orphan", item_type="bug", impact="low")
    p = bl.item_path(cfab_dir, "orphan-svc", 1)
    p.parent.mkdir(parents=True)
    p.write_text(json.dumps(orphan), encoding="utf-8")
    bl.backlog_meta_path(cfab_dir, "orphan-svc").write_text(
        json.dumps({"schema_version": 1, "project_id": "orphan-svc", "next_number": 2, "updated_at": "2026-01-01T00:00:00Z"}),
        encoding="utf-8",
    )

    c1, e1 = invoke(cfab_dir, ["backlog", "add", "legacy-api", "--title", "X", "--type", "bug", "--impact", "low"])
    assert c1 == 0 and e1["post_cascade"]["backlog"]["filed"] == ["legacy-api-2"]

    assert invoke(cfab_dir, ["backlog", "list", "orphan-svc"])[0] == 0
    assert invoke(cfab_dir, ["backlog", "change", "orphan-svc-1", "--impact", "high"])[0] == 0

    c2, e2 = invoke(cfab_dir, ["backlog", "add", "orphan-svc", "--title", "Y", "--type", "bug", "--impact", "low"])
    assert c2 == 1 and e2["error"]["details"]["reason"] == "unknown_project"


def test_R2_T12_merging_chain_of_three_resolves_to_standing_item(cfab_dir: Path, tmp_path: Path) -> None:
    _seed_two_projects(cfab_dir, tmp_path)
    for title in ("First", "Second", "Third"):
        assert invoke(cfab_dir, ["backlog", "add", "inventory-service", "--title", title, "--type", "bug", "--impact", "medium"])[0] == 0

    assert invoke(cfab_dir, ["backlog", "merge", "inventory-service-2", "--into", "inventory-service-1"])[0] == 0
    assert invoke(cfab_dir, ["backlog", "merge", "inventory-service-3", "--into", "inventory-service-1"])[0] == 0

    _, shown = invoke(cfab_dir, ["backlog", "show", "inventory-service-1"])
    assert len(shown["data"]["items"][0]["sightings"]) == 3

    # Attempting to merge into already-merged item 2 fails with item_is_merged naming inventory-service-1
    assert invoke(cfab_dir, ["backlog", "add", "inventory-service", "--title", "Fourth", "--type", "bug", "--impact", "medium"])[0] == 0
    c, e = invoke(cfab_dir, ["backlog", "merge", "inventory-service-4", "--into", "inventory-service-2"])
    assert c == 1 and e["error"]["details"]["reason"] == "item_is_merged"
    assert "inventory-service-1" in str(e["error"]["details"])


def test_R2_T13_every_pc2_refusal_returns_exact_reason(cfab_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    repo, sha = _seed_two_projects(cfab_dir, tmp_path)
    assert invoke(cfab_dir, ["create-epic", "store-ops", "Store Ops"])[0] == 0
    assert invoke(cfab_dir, ["create-feature", "store-ops", "stock-alerts", "Stock Alerts", "--related-projects", "inventory-service", "--objective", "Obj", "--scope", "Scope"])[0] == 0
    assert invoke(cfab_dir, ["create-feature", "store-ops", "other-feat", "Other Feat", "--related-projects", "inventory-service", "--objective", "Obj", "--scope", "Scope"])[0] == 0

    for i in range(1, 6):
        assert invoke(cfab_dir, ["backlog", "add", "inventory-service", "--title", f"Item {i}", "--type", "bug", "--impact", "medium"])[0] == 0

    assert invoke(cfab_dir, ["backlog", "plan", "inventory-service-2", "--feature", "store-ops/other-feat"])[0] == 0
    assert invoke(cfab_dir, ["backlog", "close", "inventory-service-3", "--commit", sha])[0] == 0
    assert invoke(cfab_dir, ["backlog", "dismiss", "inventory-service-4", "--reason", "nope"])[0] == 0
    assert invoke(cfab_dir, ["backlog", "merge", "inventory-service-5", "--into", "inventory-service-1"])[0] == 0

    def assert_refusal(args: list[str], reason: str) -> dict:
        c, e = invoke(cfab_dir, ["backlog", *args])
        assert c == 1, (args, e)
        assert e["ok"] is False
        assert e["error"]["code"] in ("PRECONDITION_ERROR", "VALIDATION_ERROR")
        assert e["error"]["details"]["reason"] == reason, (args, e)
        return e

    # (a) unknown_project
    assert_refusal(["list", "nonexistent-proj"], "unknown_project")
    # (b) unknown_item naming both 98 and 99
    eb = assert_refusal(["show", "inventory-service-98", "inventory-service-99"], "unknown_item")
    assert "inventory-service-98" in str(eb) and "inventory-service-99" in str(eb)
    # (c) wrong_state
    assert_refusal(["dismiss", "inventory-service-3", "--reason", "x"], "wrong_state")
    assert_refusal(["close", "inventory-service-4", "--feature", "store-ops/stock-alerts"], "wrong_state")
    assert_refusal(["plan", "inventory-service-2", "--feature", "store-ops/stock-alerts"], "wrong_state")
    assert_refusal(["reopen", "inventory-service-1"], "wrong_state")
    # (d) item_is_merged
    ed = assert_refusal(["change", "inventory-service-5", "--impact", "high"], "item_is_merged")
    assert "inventory-service-1" in str(ed)
    # (e) unknown_commit (non-hex rejected before Git, unknown hex rejected by Git)
    assert_refusal(["close", "inventory-service-1", "--commit", "not-hex!"], "unknown_commit")
    assert_refusal(["close", "inventory-service-1", "--commit", "deadbeefdeadbeefdeadbeefdeadbeefdeadbeef"], "unknown_commit")
    # (f) unknown_feature
    assert_refusal(["plan", "inventory-service-1", "--feature", "store-ops/no-such-feat"], "unknown_feature")
    # (g) reason_missing
    assert_refusal(["dismiss", "inventory-service-1", "--reason", "   "], "reason_missing")
    # (h) empty_title
    assert_refusal(["add", "inventory-service", "--title", "  ", "--type", "bug", "--impact", "low"], "empty_title")
    # (i) bad_place
    assert_refusal(["add", "inventory-service", "--title", "x", "--type", "bug", "--impact", "low", "--file", "/etc/passwd"], "bad_place")
    assert_refusal(["add", "inventory-service", "--title", "x", "--type", "bug", "--impact", "low", "--file", "../secret.py"], "bad_place")

    # (j) unreadable_backlog
    item1 = cfab_dir / "backlogs" / "inventory-service" / "items" / "1.json"
    saved1 = item1.read_bytes()
    item1.write_text("{corrupt", encoding="utf-8")
    ej = assert_refusal(["list", "inventory-service"], "unreadable_backlog")
    assert str(item1) in str(ej)
    item1.write_bytes(saved1)

    # (k) newer_backlog
    meta = cfab_dir / "backlogs" / "inventory-service" / "backlog.json"
    meta_data = json.loads(meta.read_text(encoding="utf-8"))
    meta_data["schema_version"] = 2
    meta.write_text(json.dumps(meta_data), encoding="utf-8")
    ek = assert_refusal(["list", "inventory-service"], "newer_backlog")
    assert str(meta) in str(ek)


def test_R2_T14_merge_refuses_self_cycle_closed_and_cross_project(cfab_dir: Path, tmp_path: Path) -> None:
    repo, sha = _seed_two_projects(cfab_dir, tmp_path)
    for title in ("A", "B", "C"):
        assert invoke(cfab_dir, ["backlog", "add", "inventory-service", "--title", title, "--type", "bug", "--impact", "medium"])[0] == 0
    assert invoke(cfab_dir, ["backlog", "add", "shop-api", "--title", "S", "--type", "bug", "--impact", "medium"])[0] == 0
    assert invoke(cfab_dir, ["backlog", "close", "inventory-service-2", "--commit", sha])[0] == 0
    assert invoke(cfab_dir, ["backlog", "merge", "inventory-service-3", "--into", "inventory-service-1"])[0] == 0

    for args, expected_reason in [
        (["merge", "inventory-service-1", "--into", "inventory-service-1"], None),
        (["merge", "inventory-service-1", "--into", "inventory-service-3"], None),
        (["merge", "inventory-service-1", "--into", "inventory-service-2"], "merge_into_closed"),
        (["merge", "inventory-service-1", "--into", "shop-api-1"], None),
    ]:
        c, e = invoke(cfab_dir, ["backlog", *args])
        assert c == 1, (args, e)
        if expected_reason:
            assert e["error"]["details"]["reason"] == expected_reason


def test_R2_T15_add_rejects_missing_fields_and_non_list_items_file(cfab_dir: Path, tmp_path: Path) -> None:
    _seed_two_projects(cfab_dir, tmp_path)
    bad1 = tmp_path / "obj.json"
    bad1.write_text(json.dumps({"title": "x"}), encoding="utf-8")
    c1, e1 = invoke(cfab_dir, ["backlog", "add", "inventory-service", "--items-file", str(bad1)])
    assert c1 == 1 and e1["error"]["code"] == "VALIDATION_ERROR"

    for missing in ("title", "type", "impact"):
        entry = {"title": "T", "type": "bug", "impact": "low"}
        del entry[missing]
        bf = tmp_path / f"missing-{missing}.json"
        bf.write_text(json.dumps([entry]), encoding="utf-8")
        c, e = invoke(cfab_dir, ["backlog", "add", "inventory-service", "--items-file", str(bf)])
        assert c == 1 and e["error"]["code"] == "VALIDATION_ERROR"

    assert not (cfab_dir / "backlogs" / "inventory-service").exists()


def test_R2_T16_single_invalid_item_aborts_multi_project_mutation(cfab_dir: Path, tmp_path: Path) -> None:
    repo, sha = _seed_two_projects(cfab_dir, tmp_path)
    assert invoke(cfab_dir, ["backlog", "add", "inventory-service", "--title", "Open 1", "--type", "bug", "--impact", "medium"])[0] == 0
    assert invoke(cfab_dir, ["backlog", "add", "inventory-service", "--title", "Fixed 2", "--type", "bug", "--impact", "medium"])[0] == 0
    assert invoke(cfab_dir, ["backlog", "add", "shop-api", "--title", "Shop open", "--type", "bug", "--impact", "medium"])[0] == 0
    assert invoke(cfab_dir, ["backlog", "close", "inventory-service-2", "--commit", sha])[0] == 0

    inv1 = cfab_dir / "backlogs" / "inventory-service" / "items" / "1.json"
    shop1 = cfab_dir / "backlogs" / "shop-api" / "items" / "1.json"
    b_inv1 = inv1.read_bytes()
    b_shop1 = shop1.read_bytes()

    c, e = invoke(cfab_dir, ["backlog", "dismiss", "inventory-service-1", "shop-api-1", "inventory-service-2", "--reason", "stale"])
    assert c == 1 and e["error"]["details"]["reason"] == "wrong_state"
    assert inv1.read_bytes() == b_inv1
    assert shop1.read_bytes() == b_shop1


def test_R2_T17_default_by_never_captures_login_name(cfab_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _seed_two_projects(cfab_dir, tmp_path)
    monkeypatch.setenv("USER", "planted-user-9x")
    monkeypatch.setenv("LOGNAME", "planted-user-9x")

    code, env = invoke(
        cfab_dir,
        ["backlog", "add", "inventory-service", "--title", "Leak check", "--type", "bug", "--impact", "low"],
        env_extra={"USER": "planted-user-9x", "LOGNAME": "planted-user-9x"},
    )
    assert code == 0, env
    item_text = (cfab_dir / "backlogs" / "inventory-service" / "items" / "1.json").read_text(encoding="utf-8")
    meta_text = (cfab_dir / "backlogs" / "inventory-service" / "backlog.json").read_text(encoding="utf-8")
    assert json.loads(item_text)["history"][0]["by"] == "user"
    assert "planted-user-9x" not in item_text
    assert "planted-user-9x" not in meta_text


def test_R2_T18_backlog_commands_never_modify_session_link_state(cfab_dir: Path, tmp_path: Path) -> None:
    from cfab_cli.sessionlib import work

    # Every backlog write/read verb is in UNLINKED and absent from VERBS, so join.link_call never relinks.
    for verb in ("backlog add", "backlog list", "backlog dismiss", "backlog change", "backlog close", "backlog reopen", "backlog plan", "backlog merge", "backlog unmerge", "backlog show"):
        assert verb in work.UNLINKED
        assert verb not in work.VERBS


def test_R3_T4_add_uses_likeness_deduplication_and_as_new_forces_new_item(cfab_dir: Path, tmp_path: Path) -> None:
    _seed_two_projects(cfab_dir, tmp_path)
    c1, e1 = invoke(
        cfab_dir,
        [
            "backlog", "add", "inventory-service",
            "--title", "read_rows stops at the first empty line, so every later row is lost",
            "--type", "bug", "--impact", "medium",
            "--file", "src/import_rows.py", "--line", "5",
        ],
    )
    assert c1 == 0 and e1["post_cascade"]["backlog"]["filed"] == ["inventory-service-1"]

    c2, e2 = invoke(
        cfab_dir,
        [
            "backlog", "add", "inventory-service",
            "--title", "read_rows drops each row after the first empty line",
            "--type", "bug", "--impact", "medium",
            "--file", "src/import_rows.py", "--line", "5",
        ],
    )
    assert c2 == 0, e2
    assert e2["post_cascade"]["backlog"]["filed"] == []
    assert e2["post_cascade"]["backlog"]["seen_again"] == ["inventory-service-1"]
    assert not (cfab_dir / "backlogs" / "inventory-service" / "items" / "2.json").exists()
    item1 = json.loads((cfab_dir / "backlogs" / "inventory-service" / "items" / "1.json").read_text(encoding="utf-8"))
    assert len(item1["sightings"]) == 2

    c3, e3 = invoke(
        cfab_dir,
        [
            "backlog", "add", "inventory-service",
            "--title", "read_rows drops each row after the first empty line",
            "--type", "bug", "--impact", "medium",
            "--file", "src/import_rows.py", "--line", "5",
            "--as-new",
        ],
    )
    assert c3 == 0, e3
    assert e3["post_cascade"]["backlog"]["filed"] == ["inventory-service-2"]
    item2 = json.loads((cfab_dir / "backlogs" / "inventory-service" / "items" / "2.json").read_text(encoding="utf-8"))
    assert item2["history"][0]["note"]
