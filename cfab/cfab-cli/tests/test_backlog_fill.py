"""Requirement 11 tests: cfab backlog gather and fill (R11-T1..R11-T11)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.backlog_support import commit_changes, init_git_repo, invoke, register_project_entry, seed_store, snapshot_tree
from tests.bundle_support import set_lock_timeout
from tests.index_engine_support import Held
from tests.shop_support import Shop, fail_rename, tree_bytes

REPO_ROOT = Path(__file__).resolve().parents[3]


def _seed_recorded_run(
    cfab_dir: Path,
    *,
    epic_slug: str,
    feature_slug: str,
    run_id: str,
    findings_items: list[dict],
    schema_version: int = 2,
    epic_archived: bool = False,
    related_projects: list[str] | None = None,
    diff_project_line: str | None = None,
    include_findings: bool = True,
    corrupt_findings: bool = False,
    recorded_at: str = "2026-01-10T00:00:00Z",
) -> Path:
    epics_file = cfab_dir / "planning" / "epics.json"
    epics_data = json.loads(epics_file.read_text(encoding="utf-8"))
    if not any(e.get("slug") == epic_slug for e in epics_data.get("epics", [])):
        epics_data["epics"].append({
            "slug": epic_slug,
            "name": epic_slug.replace("-", " ").title(),
            "status": "archived" if epic_archived else "active",
            "updated_at": recorded_at,
        })
        epics_file.write_text(json.dumps(epics_data, indent=2) + "\n", encoding="utf-8")

    epic_dir = cfab_dir / "planning" / "epics" / epic_slug
    epic_dir.mkdir(parents=True, exist_ok=True)
    epic_json_path = epic_dir / "epic.json"
    if not epic_json_path.exists():
        epic_json_path.write_text(json.dumps({
            "slug": epic_slug, "name": epic_slug.title(),
            "status": "archived" if epic_archived else "active",
            "features": [], "quests": [], "updated_at": recorded_at,
        }, indent=2) + "\n", encoding="utf-8")

    feat_dir = epic_dir / "features" / feature_slug
    feat_dir.mkdir(parents=True, exist_ok=True)
    feat_json_path = feat_dir / "feature.json"
    if feat_json_path.exists():
        feat_data = json.loads(feat_json_path.read_text(encoding="utf-8"))
    else:
        feat_data = {
            "slug": feature_slug, "name": feature_slug.title(), "status": "complete",
            "related_projects": list(related_projects or []),
            "factory_runs": [], "updated_at": recorded_at,
        }
    feat_data.setdefault("factory_runs", []).append({
        "run_id": run_id, "plan": "1-plan", "recorded_at": recorded_at, "source": "cli",
    })
    feat_json_path.write_text(json.dumps(feat_data, indent=2) + "\n", encoding="utf-8")

    run_dir = feat_dir / "factory-runs" / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    if diff_project_line is not None:
        (run_dir / "DIFF.md").write_text(f"# Diff\n- **Project:** `{diff_project_line}`\n", encoding="utf-8")
    if include_findings:
        if corrupt_findings:
            (run_dir / "findings.json").write_text("{bad json", encoding="utf-8")
        else:
            doc = {
                "schema_version": schema_version,
                "run_id": run_id,
                "written_at": recorded_at,
                "stages": {"qc": recorded_at, "contract": None, "triage": None},
                "qc": {"qc_status": "clean", "lens_waves": 1, "sweep": {"ran": False, "reason": "none"}, "agents": [], "checks": [], "traceability": []},
                "triage": None,
                "items": findings_items,
            }
            (run_dir / "findings.json").write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
    return run_dir


def _pre_existing_item(
    fid: str,
    title: str,
    *,
    path: str | None = "src/import_rows.py",
    line: int | None = 5,
    impact: str = "medium",
    outcome: dict | None = None,
    kind: str = "finding",
    check_type: str | None = None,
    consequence: str | None = None,
) -> dict:
    chk: dict = {
        "verdict": "real", "origin": "pre-existing", "impact": impact, "confidence": "high",
        "evidence": [{"ref": f"{path}:{line}" if path and line else (path or "n/a"), "note": "ev"}],
        "checker": "checker M-1",
    }
    if check_type is not None:
        chk["type"] = check_type
    if consequence is not None:
        chk["consequence"] = consequence
    return {
        "id": fid, "key": "M-1", "stage": "qc", "kind": kind,
        "title": title, "location": {"path": path, "line": line, "end_line": line},
        "description": f"Desc for {title}", "found_by": ["lens-A"], "lens_impact_guess": impact,
        "check": chk, "rule": "R4", "route": "backlog", "decision_type": None, "routed_from": None,
        "marks": [], "recommendation": None, "if_unfixed": None, "triage": None, "outcome": outcome,
    }


def test_R11_T1_gather_scans_active_and_archived_epics_and_writes_grouped_json(cfab_dir: Path, tmp_path: Path) -> None:
    seed_store(cfab_dir)
    repo = tmp_path / "inventory-service"
    init_git_repo(repo, {"src/import_rows.py": "def read_rows():\n    pass\n"})
    register_project_entry(cfab_dir, "inventory-service", repo)

    _seed_recorded_run(
        cfab_dir, epic_slug="store-ops", feature_slug="feat-a",
        run_id="11111111-1111-4111-8111-111111111111",
        schema_version=1,
        diff_project_line="/other-machine/work/inventory-service",
        recorded_at="2026-01-05T00:00:00Z",
        findings_items=[_pre_existing_item("F-1", "readRows stops at the first empty line, so every later row is lost", path="/other-machine/work/inventory-service/src/import_rows.py", line=5)],
    )
    _seed_recorded_run(
        cfab_dir, epic_slug="old-ops", feature_slug="feat-b",
        run_id="22222222-2222-4222-8222-222222222222",
        schema_version=2, epic_archived=True,
        related_projects=["inventory-service"],
        diff_project_line=None,
        recorded_at="2026-01-12T00:00:00Z",
        findings_items=[_pre_existing_item("B-1", "readRows drops each row after the first empty line", path="src/import_rows.py", line=5, consequence="Rows lost.")],
    )

    out = tmp_path / "gathered.json"
    code, env = invoke(cfab_dir, ["backlog", "gather", "inventory-service", "--out", str(out)])
    assert code == 0, env
    assert out.is_file()
    gathered = json.loads(out.read_text(encoding="utf-8"))
    assert len(gathered["groups"]) == 1
    g1 = gathered["groups"][0]
    assert g1["group"] == "G-1"
    assert len(g1["members"]) == 2
    assert g1["proposed"]["title"] == "readRows drops each row after the first empty line"
    assert g1["proposed"]["place"]["path"] == "src/import_rows.py"
    assert g1["proposed"]["place"]["commit"] is None
    assert g1["maybe"] == []
    assert "reviews" in g1


def test_R11_T2_gather_groups_six_wordings_across_three_services_with_maybe_links(cfab_dir: Path, tmp_path: Path) -> None:
    seed_store(cfab_dir)
    repo = tmp_path / "inventory-service"
    init_git_repo(repo)
    register_project_entry(cfab_dir, "inventory-service", repo)

    runs = [
        ("core-service/.eslintrc.json", 'lint: core-service/.eslintrc.json: ESLint couldn\'t find the plugin "eslint-plugin-acme"'),
        ("core-service/.eslintrc.json", 'lint: core-service/.eslintrc.json: plugin "eslint-plugin-acme" is missing'),
        ("user-service/.eslintrc.json", 'lint: user-service/.eslintrc.json: ESLint couldn\'t find the plugin "eslint-plugin-acme"'),
        ("user-service/.eslintrc.json", 'lint: user-service/.eslintrc.json: missing "eslint-plugin-acme" plugin'),
        ("billing-service/.eslintrc.json", 'lint: billing-service/.eslintrc.json: ESLint couldn\'t find the plugin "eslint-plugin-acme"'),
        ("billing-service/.eslintrc.json", 'lint: billing-service/.eslintrc.json: cannot load "eslint-plugin-acme"'),
    ]
    for idx, (path, title) in enumerate(runs, start=1):
        _seed_recorded_run(
            cfab_dir, epic_slug="store-ops", feature_slug=f"f{idx}",
            run_id=f"{idx}0000000-0000-4000-8000-00000000000{idx}",
            related_projects=["inventory-service"],
            recorded_at=f"2026-01-0{idx}T00:00:00Z",
            findings_items=[_pre_existing_item("B-1", title, path=path, line=3, kind="check_failure")],
        )

    out = tmp_path / "gathered.json"
    code, env = invoke(cfab_dir, ["backlog", "gather", "inventory-service", "--out", str(out)])
    assert code == 0, env
    gathered = json.loads(out.read_text(encoding="utf-8"))
    groups = gathered["groups"]
    assert len(groups) == 3
    assert all(len(g["members"]) == 2 for g in groups)
    all_keys = {g["group"] for g in groups}
    for g in groups:
        assert set(g["maybe"]) == all_keys - {g["group"]}


def test_R11_T3_fill_writes_open_fixed_dismissed_atomically_and_second_gather_clean(cfab_dir: Path, tmp_path: Path) -> None:
    from cfab_cli.engine import backlog as bl

    seed_store(cfab_dir)
    repo = tmp_path / "inventory-service"
    c1 = init_git_repo(repo, {"src/a.py": "a = 1\nb = 2\n", "src/b.py": "c = 3\nd = 4\n", "src/c.py": "e = 5\n", "src/d.py": "f = 6\n"})
    register_project_entry(cfab_dir, "inventory-service", repo)

    for idx, (fname, title) in enumerate([
        ("src/a.py", "Alpha parser overflow"),
        ("src/b.py", "Beta cache stale lock"),
        ("src/c.py", "Gamma header mismatch"),
        ("src/d.py", "Delta retry jitter"),
    ], start=1):
        _seed_recorded_run(
            cfab_dir, epic_slug="store-ops", feature_slug=f"f{idx}",
            run_id=f"{idx}1111111-1111-4111-8111-11111111111{idx}",
            related_projects=["inventory-service"],
            recorded_at=f"2026-01-0{idx}T00:00:00Z",
            findings_items=[_pre_existing_item("B-1", title, path=fname, line=1)],
        )

    g1_path = tmp_path / "g1.json"
    assert invoke(cfab_dir, ["backlog", "gather", "inventory-service", "--out", str(g1_path)])[0] == 0
    gathered = json.loads(g1_path.read_text(encoding="utf-8"))
    assert len(gathered["groups"]) == 4

    decisions = [
        {
            "group": "G-1", "decision": "open", "type": "bug", "impact": "medium",
            "check": {"result": "still_there", "commit": c1, "note": "confirmed", "evidence": [{"ref": "src/a.py:1", "note": "here"}]},
        },
        {
            "group": "G-2", "decision": "fixed", "type": "fix", "impact": "medium",
            "check": {"result": "gone", "commit": c1, "fixed_in": c1, "note": "fixed already", "evidence": [{"ref": "src/b.py:2", "note": "patched"}]},
        },
        {
            "group": "G-3", "decision": "dismissed", "type": "bug", "impact": "medium",
            "reason": "All reviews dismissed: intentional",
        },
        {
            "group": "G-4", "decision": "leave_out",
        },
    ]
    dec_path = tmp_path / "dec.json"
    dec_path.write_text(json.dumps(decisions), encoding="utf-8")

    cf, ef = invoke(cfab_dir, ["backlog", "fill", "inventory-service", "--gathered", str(g1_path), "--input", str(dec_path)])
    assert cf == 0, ef

    loaded = bl.load_backlog(cfab_dir, "inventory-service")
    assert len(loaded.items) == 3
    by_title = {it["title"]: it for it in loaded.items.values()}
    it_open = by_title["Alpha parser overflow"]
    it_fixed = by_title["Beta cache stale lock"]
    it_dism = by_title["Gamma header mismatch"]
    assert it_open["state"] == "open" and it_open["type_sure"] is True and it_open["last_check"]["commit"] == c1
    assert it_fixed["state"] == "fixed" and it_fixed["resolution"]["commit"] == c1 and it_fixed["type"] == "fix"
    assert it_dism["state"] == "dismissed" and it_dism["resolution"]["reason"] == "All reviews dismissed: intentional"
    assert "Delta retry jitter" not in by_title

    # Second gather has only G-4 and counts the 3 members in already_there
    g2_path = tmp_path / "g2.json"
    assert invoke(cfab_dir, ["backlog", "gather", "inventory-service", "--out", str(g2_path)])[0] == 0
    g2 = json.loads(g2_path.read_text(encoding="utf-8"))
    assert len(g2["groups"]) == 1
    assert g2["groups"][0]["proposed"]["title"] == "Delta retry jitter"
    assert g2["already_there"] == 3


def test_R11_T4_gather_and_fill_registered_in_unlinked_and_skill() -> None:
    from cfab_cli.sessionlib import work

    assert "backlog gather" in work.UNLINKED
    assert "backlog fill" in work.UNLINKED
    skill = (REPO_ROOT / "cfab" / "deploy" / "claude-skills" / "cfab" / "SKILL.md").read_text(encoding="utf-8")
    assert "backlog gather" in skill
    assert "backlog fill" in skill


def test_R11_T5_gather_supports_also_and_rename_after_stripping_foreign_root(cfab_dir: Path, tmp_path: Path) -> None:
    seed_store(cfab_dir)
    repo = tmp_path / "inventory-service"
    init_git_repo(repo)
    register_project_entry(cfab_dir, "inventory-service", repo)

    _seed_recorded_run(
        cfab_dir, epic_slug="store-ops", feature_slug="legacy-feat",
        run_id="11111111-1111-4111-8111-111111111111",
        diff_project_line="/home/other/inv-old",
        findings_items=[_pre_existing_item("B-1", "Legacy path bug", path="/home/other/inv-old/legacy/import_rows.py", line=10)],
    )
    out = tmp_path / "gathered.json"
    code, env = invoke(
        cfab_dir,
        ["backlog", "gather", "inventory-service", "--also", "inv-old", "--rename", "legacy/=src/", "--out", str(out)],
    )
    assert code == 0, env
    gathered = json.loads(out.read_text(encoding="utf-8"))
    assert len(gathered["groups"]) == 1
    assert gathered["groups"][0]["proposed"]["place"]["path"] == "src/import_rows.py"


def test_R11_T6_fill_preview_unclear_and_review_notes(cfab_dir: Path, tmp_path: Path) -> None:
    from cfab_cli.engine import backlog as bl

    seed_store(cfab_dir)
    repo = tmp_path / "inventory-service"
    c1 = init_git_repo(repo, {"src/a.py": "a = 1\n", "src/b.py": "b = 2\n"})
    register_project_entry(cfab_dir, "inventory-service", repo)

    _seed_recorded_run(
        cfab_dir, epic_slug="store-ops", feature_slug="f1",
        run_id="11111111-1111-4111-8111-111111111111",
        related_projects=["inventory-service"],
        findings_items=[
            _pre_existing_item("B-1", "Dismissed alpha parser issue", path="src/a.py", line=1, outcome={"value": "dismissed", "by": "cfab-review", "note": "false alarm", "at": "2026-01-10T00:00:00Z"}),
            _pre_existing_item("B-2", "readRows skips trailing beta records on flush", path="src/b.py", line=1, outcome={"value": "dismissed", "by": "cfab-review", "note": "maybe ok", "at": "2026-01-10T00:00:00Z"}),
        ],
    )
    _seed_recorded_run(
        cfab_dir, epic_slug="store-ops", feature_slug="f2",
        run_id="22222222-2222-4222-8222-222222222222",
        related_projects=["inventory-service"],
        findings_items=[
            _pre_existing_item("B-1", "readRows skips trailing beta records on flush", path="src/b.py", line=1, outcome={"value": "filed", "by": "factory", "note": None, "at": "2026-01-11T00:00:00Z"}),
        ],
    )

    gpath = tmp_path / "g.json"
    assert invoke(cfab_dir, ["backlog", "gather", "inventory-service", "--out", str(gpath)])[0] == 0
    gathered = json.loads(gpath.read_text(encoding="utf-8"))
    by_title = {g["proposed"]["title"]: g for g in gathered["groups"]}
    assert by_title["Dismissed alpha parser issue"]["reviews"]["dismissed"] == 1
    assert "false alarm" in by_title["Dismissed alpha parser issue"]["reviews"]["notes"]
    assert by_title["readRows skips trailing beta records on flush"]["reviews"]["dismissed"] == 1
    assert by_title["readRows skips trailing beta records on flush"]["reviews"]["filed"] == 1

    decisions = [
        {"group": by_title["Dismissed alpha parser issue"]["group"], "decision": "dismissed", "type": "bug", "impact": "medium", "reason": "false alarm"},
        {"group": by_title["readRows skips trailing beta records on flush"]["group"], "decision": "open", "type": "bug", "impact": "medium",
         "check": {"result": "unclear", "commit": c1, "note": "needs runtime check", "evidence": []}},
    ]
    dpath = tmp_path / "d.json"
    dpath.write_text(json.dumps(decisions), encoding="utf-8")

    # --preview writes nothing
    cp, ep = invoke(cfab_dir, ["backlog", "fill", "inventory-service", "--gathered", str(gpath), "--input", str(dpath), "--preview"])
    assert cp == 0, ep
    assert not (cfab_dir / "backlogs" / "inventory-service").exists()

    # Apply without --preview
    ca, ea = invoke(cfab_dir, ["backlog", "fill", "inventory-service", "--gathered", str(gpath), "--input", str(dpath)])
    assert ca == 0, ea
    loaded = bl.load_backlog(cfab_dir, "inventory-service")
    it_beta = next(it for it in loaded.items.values() if it["title"] == "readRows skips trailing beta records on flush")
    assert it_beta["state"] == "open"
    assert it_beta["last_check"]["result"] == "unclear"
    assert it_beta["last_check"]["note"] == "needs runtime check"


def test_R11_T7_fill_skips_members_filed_after_gather(cfab_dir: Path, tmp_path: Path) -> None:
    from cfab_cli.engine import backlog as bl

    seed_store(cfab_dir)
    repo = tmp_path / "inventory-service"
    c1 = init_git_repo(repo, {"src/import_rows.py": "def read_rows():\n    pass\n"})
    register_project_entry(cfab_dir, "inventory-service", repo)

    run_a = "11111111-1111-4111-8111-111111111111"
    run_b = "22222222-2222-4222-8222-222222222222"
    _seed_recorded_run(cfab_dir, epic_slug="store-ops", feature_slug="f1", run_id=run_a, related_projects=["inventory-service"], recorded_at="2026-01-01T00:00:00Z",
                       findings_items=[_pre_existing_item("B-1", "readRows stops at empty line", path="src/import_rows.py", line=1)])
    _seed_recorded_run(cfab_dir, epic_slug="store-ops", feature_slug="f2", run_id=run_b, related_projects=["inventory-service"], recorded_at="2026-01-02T00:00:00Z",
                       findings_items=[_pre_existing_item("B-1", "readRows stops at empty line", path="src/import_rows.py", line=1)])

    gpath = tmp_path / "g.json"
    assert invoke(cfab_dir, ["backlog", "gather", "inventory-service", "--out", str(gpath)])[0] == 0

    # Meanwhile run A B-1 gets filed into item 1
    bl.write_new_items(
        cfab_dir, "inventory-service",
        [{
            "title": "readRows stops at empty line", "type": "bug", "impact": "medium",
            "place": {"path": "src/import_rows.py", "line": 1, "symbol": None, "commit": c1},
            "sightings": [{
                "at": "2026-01-03T00:00:00Z", "source": {"kind": "run", "run_id": run_a, "finding": "B-1"},
                "how": "filed", "check": None, "title": "readRows stops at empty line", "description": "",
                "impact": "medium", "place": {"path": "src/import_rows.py", "line": 1, "symbol": None, "commit": c1}, "evidence": [],
            }],
        }],
        by="factory",
    )

    dpath = tmp_path / "d.json"
    dpath.write_text(json.dumps([
        {"group": "G-1", "decision": "open", "type": "bug", "impact": "medium",
         "check": {"result": "still_there", "commit": c1, "note": "ok", "evidence": [{"ref": "src/import_rows.py:1", "note": "x"}]}},
    ]), encoding="utf-8")

    cf, ef = invoke(cfab_dir, ["backlog", "fill", "inventory-service", "--gathered", str(gpath), "--input", str(dpath)])
    assert cf == 0, ef
    assert ef["post_cascade"]["backlog"]["already_there"] >= 1
    loaded = bl.load_backlog(cfab_dir, "inventory-service")
    assert len(loaded.items) == 1
    run_ids = [s["source"]["run_id"] for s in loaded.items[1]["sightings"]]
    assert run_ids.count(run_a) == 1
    assert run_ids.count(run_b) == 1


def test_R11_T8_gather_records_problematic_runs_in_left_out_without_aborting(cfab_dir: Path, tmp_path: Path) -> None:
    seed_store(cfab_dir)
    repo = tmp_path / "inventory-service"
    init_git_repo(repo)
    register_project_entry(cfab_dir, "inventory-service", repo)
    register_project_entry(cfab_dir, "shop-api", tmp_path / "shop-api")

    r1 = "11111111-1111-4111-8111-111111111111"
    r2 = "22222222-2222-4222-8222-222222222222"
    r3 = "33333333-3333-4333-8333-333333333333"
    r4 = "44444444-4444-4444-8444-444444444444"
    _seed_recorded_run(cfab_dir, epic_slug="store-ops", feature_slug="f1", run_id=r1, related_projects=["inventory-service"], include_findings=False, findings_items=[])
    _seed_recorded_run(cfab_dir, epic_slug="store-ops", feature_slug="f2", run_id=r2, related_projects=["inventory-service"], corrupt_findings=True, findings_items=[])
    _seed_recorded_run(cfab_dir, epic_slug="store-ops", feature_slug="f3", run_id=r3, related_projects=["inventory-service", "shop-api"], findings_items=[_pre_existing_item("B-1", "Ambiguous")])
    _seed_recorded_run(cfab_dir, epic_slug="store-ops", feature_slug="f4", run_id=r4, related_projects=["inventory-service"], findings_items=[_pre_existing_item("B-1", "Valid problem")])

    out = tmp_path / "g.json"
    code, env = invoke(cfab_dir, ["backlog", "gather", "inventory-service", "--out", str(out)])
    assert code == 0, env
    gathered = json.loads(out.read_text(encoding="utf-8"))
    assert len(gathered["groups"]) == 1
    left_by_id = {entry["run_id"]: entry["reason"] for entry in gathered["left_out"]}
    assert r1 in left_by_id and r2 in left_by_id and r3 in left_by_id


def test_gather_does_not_name_the_runs_of_other_projects(cfab_dir: Path, tmp_path: Path) -> None:
    seed_store(cfab_dir)
    for name in ("inventory-service", "shop-api"):
        register_project_entry(cfab_dir, name, tmp_path / name)
    runs = {name: f"{number}" * 8 + "-1111-4111-8111-" + f"{number}" * 12 for number, name in enumerate(("mine", "other", "others", "nobody"), 1)}
    related = {"mine": ["inventory-service"], "other": ["shop-api"], "others": ["shop-api", "billing"], "nobody": []}
    for name, run_id in runs.items():
        _seed_recorded_run(cfab_dir, epic_slug="store-ops", feature_slug=name, run_id=run_id, related_projects=related[name],
                           include_findings=False, findings_items=[])

    out = tmp_path / "g.json"
    code, env = invoke(cfab_dir, ["backlog", "gather", "inventory-service", "--out", str(out)])
    assert code == 0, env
    left = {entry["run_id"] for entry in json.loads(out.read_text(encoding="utf-8"))["left_out"]}
    assert left == {runs["mine"], runs["nobody"]}


def test_R11_T9_fill_refuses_group_missing_not_checked_no_evidence_and_missing_repo(cfab_dir: Path, tmp_path: Path) -> None:
    seed_store(cfab_dir)
    repo = tmp_path / "inventory-service"
    c1 = init_git_repo(repo, {"src/a.py": "a = 1\n", "src/b.py": "b = 2\n"})
    register_project_entry(cfab_dir, "inventory-service", repo)

    _seed_recorded_run(cfab_dir, epic_slug="store-ops", feature_slug="f1", run_id="11111111-1111-4111-8111-111111111111", related_projects=["inventory-service"],
                       findings_items=[_pre_existing_item("B-1", "Alpha one", path="src/a.py", line=1), _pre_existing_item("B-2", "Beta two", path="src/b.py", line=1)])
    gpath = tmp_path / "g.json"
    assert invoke(cfab_dir, ["backlog", "gather", "inventory-service", "--out", str(gpath)])[0] == 0

    # (a) group_missing
    fa = tmp_path / "a.json"
    fa.write_text(json.dumps([{"group": "G-1", "decision": "leave_out"}]), encoding="utf-8")
    ca, ea = invoke(cfab_dir, ["backlog", "fill", "inventory-service", "--gathered", str(gpath), "--input", str(fa)])
    assert ca == 1 and ea["error"]["details"]["reason"] == "group_missing"

    # (b) not_checked (missing check or unknown commit)
    fb = tmp_path / "b.json"
    fb.write_text(json.dumps([
        {"group": "G-1", "decision": "open", "type": "bug", "impact": "medium"},
        {"group": "G-2", "decision": "leave_out"},
    ]), encoding="utf-8")
    cb, eb = invoke(cfab_dir, ["backlog", "fill", "inventory-service", "--gathered", str(gpath), "--input", str(fb)])
    assert cb == 1 and eb["error"]["details"]["reason"] == "not_checked"

    fb2 = tmp_path / "b2.json"
    fb2.write_text(json.dumps([
        {"group": "G-1", "decision": "open", "type": "bug", "impact": "medium", "check": {"result": "still_there", "commit": "deadbeefdeadbeefdeadbeefdeadbeefdeadbeef", "note": "x", "evidence": []}},
        {"group": "G-2", "decision": "leave_out"},
    ]), encoding="utf-8")
    cb2, eb2 = invoke(cfab_dir, ["backlog", "fill", "inventory-service", "--gathered", str(gpath), "--input", str(fb2)])
    assert cb2 == 1 and eb2["error"]["details"]["reason"] == "not_checked"

    # (c) no_evidence
    fc = tmp_path / "c.json"
    fc.write_text(json.dumps([
        {"group": "G-1", "decision": "fixed", "type": "fix", "impact": "medium", "check": {"result": "gone", "commit": c1, "note": "gone", "evidence": []}},
        {"group": "G-2", "decision": "leave_out"},
    ]), encoding="utf-8")
    cc, ec = invoke(cfab_dir, ["backlog", "fill", "inventory-service", "--gathered", str(gpath), "--input", str(fc)])
    assert cc == 1 and ec["error"]["details"]["reason"] == "no_evidence"

    # (d) missing local repository
    register_project_entry(cfab_dir, "no-repo-svc", tmp_path / "missing-repo")
    fd = tmp_path / "d.json"
    fd.write_text(json.dumps([{"group": "G-1", "decision": "leave_out"}, {"group": "G-2", "decision": "leave_out"}]), encoding="utf-8")
    cd, _ed = invoke(cfab_dir, ["backlog", "fill", "no-repo-svc", "--gathered", str(gpath), "--input", str(fd)])
    assert cd == 1
    assert not (cfab_dir / "backlogs" / "inventory-service").exists()


def test_R11_T10_gather_never_modifies_backlogs_or_planning(cfab_dir: Path, tmp_path: Path) -> None:
    seed_store(cfab_dir)
    repo = tmp_path / "inventory-service"
    init_git_repo(repo)
    register_project_entry(cfab_dir, "inventory-service", repo)
    _seed_recorded_run(cfab_dir, epic_slug="store-ops", feature_slug="f1", run_id="11111111-1111-4111-8111-111111111111", related_projects=["inventory-service"],
                       findings_items=[_pre_existing_item("B-1", "Read-only check")])

    planning_before = snapshot_tree(cfab_dir / "planning")
    out = tmp_path / "g.json"
    assert invoke(cfab_dir, ["backlog", "gather", "inventory-service", "--out", str(out)])[0] == 0
    assert not (cfab_dir / "backlogs" / "inventory-service").exists()
    assert snapshot_tree(cfab_dir / "planning") == planning_before


def test_R11_T11_leave_out_and_preview_never_write_backlog_items(cfab_dir: Path, tmp_path: Path) -> None:
    seed_store(cfab_dir)
    repo = tmp_path / "inventory-service"
    init_git_repo(repo, {"src/a.py": "a = 1\n"})
    register_project_entry(cfab_dir, "inventory-service", repo)
    _seed_recorded_run(cfab_dir, epic_slug="store-ops", feature_slug="f1", run_id="11111111-1111-4111-8111-111111111111", related_projects=["inventory-service"],
                       findings_items=[_pre_existing_item("B-1", "Leave me out", path="src/a.py", line=1)])
    gpath = tmp_path / "g.json"
    assert invoke(cfab_dir, ["backlog", "gather", "inventory-service", "--out", str(gpath)])[0] == 0

    dpath = tmp_path / "d.json"
    dpath.write_text(json.dumps([{"group": "G-1", "decision": "leave_out"}]), encoding="utf-8")
    assert invoke(cfab_dir, ["backlog", "fill", "inventory-service", "--gathered", str(gpath), "--input", str(dpath)])[0] == 0
    assert not (cfab_dir / "backlogs" / "inventory-service" / "items" / "1.json").exists()


SHOP_RUNS = ("33333333-3333-4333-8333-333333333333", "44444444-4444-4444-8444-444444444444")
PROBLEMS = (
    ("F-1", "export_orders stops after a thousand orders", "src/export.py", 1),
    ("F-2", "use_coupon takes the same coupon twice", "src/coupon.py", 2),
    ("F-3", "render_total prints a blank label", "src/total.py", 1),
    ("F-4", "search ignores upper case letters", "src/search.py", 1),
)


@pytest.fixture
def shop(cfab_dir, tmp_path):
    """A shop whose two past runs left five problems, one of them twice."""
    store = Shop(cfab_dir, tmp_path)
    found = [_pre_existing_item(fid, title, path=path, line=line) for fid, title, path, line in PROBLEMS]
    _seed_recorded_run(cfab_dir, epic_slug="shop-upkeep", feature_slug="old-a", run_id=SHOP_RUNS[0], related_projects=["shop-api"],
                       findings_items=found[:3], recorded_at="2026-01-05T00:00:00Z")
    _seed_recorded_run(cfab_dir, epic_slug="shop-upkeep", feature_slug="old-b", run_id=SHOP_RUNS[1], related_projects=["shop-api"],
                       findings_items=[found[0], found[3]], recorded_at="2026-01-06T00:00:00Z")
    return store


def _group_check(shop, result: str, **more) -> dict:
    return {"result": result, "commit": shop.git("rev-parse", "HEAD"), "note": "Looked at it.",
            "evidence": [{"ref": "src/export.py:2", "note": "seen"}], **more}


def _group_verdicts(shop) -> list[dict]:
    """Still there, fixed, not a problem, and one that nobody is sure of."""
    return [
        {"group": "G-1", "decision": "open", "type": "bug", "check": _group_check(shop, "still_there")},
        {"group": "G-2", "decision": "fixed", "type": "bug", "check": _group_check(shop, "gone", fixed_in=shop.start)},
        {"group": "G-3", "decision": "dismissed", "type": "fix", "reason": "The label is blank on purpose"},
        {"group": "G-4", "decision": "open", "type": "bug", "check": _group_check(shop, "unclear"), "same_as": None},
    ]


def _fill(shop, *extra: str) -> str:
    return shop.ok("backlog", "gather", "shop-api", "--propose", *extra)["id"]


def _ready_fill(shop) -> str:
    made = _fill(shop)
    shop.propose(made, *_group_verdicts(shop))
    return made


def _refused_verdicts(shop, made: str, *verdicts: dict) -> list:
    before = shop.stored(made)
    error = shop.refused("backlog", "propose", "shop-api", made, "--input", "-", stdin=json.dumps({"verdicts": list(verdicts)}))
    assert shop.stored(made) == before
    return [fault["entry"] for fault in error["details"]["faults"]]


def _items(shop) -> list[dict]:
    folder = shop.dir / "backlogs" / "shop-api" / "items"
    return [json.loads(p.read_text("utf-8")) for p in sorted(folder.glob("*.json"))]


def _item_with(shop, fid: str) -> dict | None:
    return next((i for i in _items(shop) if any(s["source"].get("finding") == fid for s in i["sightings"])), None)


def test_R9_T1_gather_needs_one_of_three(shop):
    shop.refused("backlog", "gather", "shop-api", code="VALIDATION_ERROR")


def test_R9_T2_gather_takes_only_one_of_three(shop):
    out = shop.tmp / "g.json"
    before = tree_bytes(shop.dir)
    for args in (["--out", str(out), "--propose"], ["--out", str(out), "--count"], ["--propose", "--count"]):
        shop.refused("backlog", "gather", "shop-api", *args, code="VALIDATION_ERROR")
    assert not out.exists() and tree_bytes(shop.dir) == before


def test_R9_T3_gather_with_a_file(shop):
    from cfab_cli.engine import problem_filing as pf

    out = shop.tmp / "g.json"
    shop.ok("backlog", "gather", "shop-api", "--out", str(out))
    data = json.loads(out.read_text("utf-8"))
    assert data == pf.gather_project_runs(shop.dir, "shop-api")
    assert set(data) == {"schema_version", "project_id", "already_there", "left_out", "groups"}
    assert [len(g["members"]) for g in data["groups"]] == [2, 1, 1, 1] and shop.proposal_files() == []


def test_R9_T4_gather_counts(shop):
    counts = shop.ok("backlog", "gather", "shop-api", "--count")
    assert (counts["runs"], counts["problems"], counts["groups"]) == (2, 5, 4)


def test_R9_T5_counting_leaves_no_trace_and_waits_for_nobody(shop, monkeypatch):
    before = tree_bytes(shop.dir)
    shop.ok("backlog", "gather", "shop-api", "--count")
    assert not (shop.dir / "backlogs" / "shop-api").exists() and tree_bytes(shop.dir) == before
    shop.add_six()
    set_lock_timeout(monkeypatch, 0.2)
    held = Held(shop.dir / "backlogs" / "shop-api" / "backlog.json")
    try:
        before = tree_bytes(shop.dir)
        assert shop.ok("backlog", "gather", "shop-api", "--count")["groups"] == 4
    finally:
        held.release()
    assert tree_bytes(shop.dir) == before


def test_R9_T6_no_past_runs(cfab_dir, tmp_path):
    counts = Shop(cfab_dir, tmp_path).ok("backlog", "gather", "shop-api", "--count")
    assert (counts["runs"], counts["problems"], counts["groups"]) == (0, 0, 0)


def test_R9_T7_gather_proposes_a_fill(shop):
    out = shop.tmp / "g.json"
    shop.ok("backlog", "gather", "shop-api", "--out", str(out))
    answer = shop.ok("backlog", "gather", "shop-api", "--propose")
    data = shop.stored(answer["id"])
    assert (data["kind"], answer["state"]) == ("fill", "waiting") and data["gathered"] == json.loads(out.read_text("utf-8"))
    assert _items(shop) == []


def test_R9_T8_one_fill_at_a_time(shop):
    made = _fill(shop)
    before = shop.stored(made)
    shop.refused("backlog", "gather", "shop-api", "--propose", reason="fill_waiting")
    assert shop.stored(made) == before and len(shop.proposal_files()) == 1


def test_R9_T9_replace(shop):
    old, new = _fill(shop), _fill(shop, "--replace")
    assert old != new and [p.stem for p in shop.proposal_files()] == [new]


def test_R9_T10_a_comparison_is_not_in_the_way(shop):
    shop.compare("- a")
    _fill(shop)
    assert len(shop.proposal_files()) == 2


def test_R9_T11_one_verdict_for_each_group(shop):
    made = _fill(shop)
    assert shop.propose(made, *_group_verdicts(shop))["state"] == "ready"
    rows = {r["group"]: r["label"] for r in shop.shown(made)["groups"]}
    assert rows == {"G-1": "Still there", "G-2": "Already fixed", "G-3": "Not a problem", "G-4": "Not sure"}


def test_R9_T12_a_group_without_a_verdict(shop):
    made = _fill(shop)
    shop.propose(made, *_group_verdicts(shop)[:3])
    assert shop.ok("backlog", "proposals", "shop-api")["proposals"][0]["state"] == "waiting"
    assert [g["group"] for g in shop.shown(made, "--for-bot")["groups"]] == ["G-4"]


def test_R9_T13_an_unknown_group(shop):
    made = _fill(shop)
    good, stranger = _group_verdicts(shop)[0], {**_group_verdicts(shop)[0], "group": "G-9"}
    assert _refused_verdicts(shop, made, good, stranger) == ["G-9"]


def test_R9_T14_fixed_needs_evidence(shop):
    made = _fill(shop)
    assert _refused_verdicts(shop, made, {"group": "G-2", "decision": "fixed", "check": _group_check(shop, "gone", evidence=[])}) == ["G-2"]


def test_R9_T15_not_ready(shop):
    made = _fill(shop)
    shop.propose(made, *_group_verdicts(shop)[:3])
    shop.refused("backlog", "accept", "shop-api", made, reason="not_ready")
    assert _items(shop) == []


def test_R9_T16_accept_keeps_what_the_verdicts_say(shop):
    shop.accept(_ready_fill(shop))
    kept = {i["state"]: i for i in _items(shop)}
    assert len(_items(shop)) == 3 and set(kept) == {"open", "fixed", "dismissed"}
    assert kept["fixed"]["resolution"]["commit"] == shop.start
    assert kept["dismissed"]["resolution"]["reason"] == "The label is blank on purpose"


def test_R9_T17_not_sure_is_left_out(shop):
    made = _ready_fill(shop)
    shop.accept(made)
    assert _item_with(shop, "F-4") is None and shop.stored(made)["done"]["G-4"]["did"] == "leave_out"


def test_R9_T18_the_user_keeps_one_that_is_not_sure(shop):
    made = _ready_fill(shop)
    shop.decide(made, {"group": "G-4", "do": "open"})
    shop.accept(made)
    item = _item_with(shop, "F-4")
    assert item["state"] == "open" and item["last_check"]["result"] == "unclear"


def test_R9_T19_the_user_leaves_a_group_out(shop):
    made = _ready_fill(shop)
    shop.decide(made, {"group": "G-1", "do": "leave_out"})
    shop.accept(made)
    assert _item_with(shop, "F-1") is None and len(_items(shop)) == 2


def test_R9_T20_items_and_proposal_together(shop, monkeypatch):
    made = _ready_fill(shop)
    before = shop.stored(made)
    fail_rename(monkeypatch, shop.item_file("shop-api-2"))
    shop.refused("backlog", "accept", "shop-api", made)
    assert _items(shop) == [] and shop.stored(made) == before


def test_R9_T21_accepted_once(shop):
    made = _ready_fill(shop)
    assert shop.accept(made)["state"] == "settled"
    before = tree_bytes(shop.dir / "backlogs")
    shop.accept(made)
    assert tree_bytes(shop.dir / "backlogs") == before


def test_R9_T22_preview_of_a_fill(shop):
    made = _ready_fill(shop)
    before = tree_bytes(shop.dir / "backlogs")
    answer = shop.accept(made, "--preview")
    assert {d["group"]: d["did"] for d in answer["done"]} == {"G-1": "open", "G-2": "fixed", "G-3": "dismissed", "G-4": "leave_out"}
    assert tree_bytes(shop.dir / "backlogs") == before


def test_R9_T23_filed_since_the_gathering(shop):
    from cfab_cli.engine import backlog as bl

    made = _ready_fill(shop)
    sources = [{"at": "2026-01-07T00:00:00Z", "how": "filed", "title": "x", "description": "", "impact": "medium", "place": None,
                "source": {"kind": "run", "run_id": run, "finding": "F-1"}} for run in SHOP_RUNS]
    bl.write_new_items(shop.dir, "shop-api", [{"title": PROBLEMS[0][1], "type": "bug", "impact": "medium", "sightings": sources}])
    shop.accept(made)
    holders = [i for i in _items(shop) if any(s["source"].get("finding") == "F-1" for s in i["sightings"])]
    assert len(holders) == 1 and len(holders[0]["sightings"]) == 2
    assert shop.stored(made)["done"]["G-1"]["item"] == "shop-api-1"


def test_R9_T24_fill_with_a_file(shop):
    out = shop.tmp / "g.json"
    shop.ok("backlog", "gather", "shop-api", "--out", str(out))
    answer = shop.ok("backlog", "fill", "shop-api", "--gathered", str(out), "--input", "-", stdin=json.dumps(_group_verdicts(shop)))
    assert set(answer) == {"statuses", "files_touched", "backlog", "counts"}
    assert answer["counts"] == {"open": 2, "fixed": 1, "dismissed": 1, "leave_out": 0}
    assert [i["state"] for i in _items(shop)] == ["open", "fixed", "dismissed", "open"] and shop.proposal_files() == []


def test_all_faults_of_a_fill_come_back_together(shop):
    made = _fill(shop)
    bad = [{"group": "G-1", "decision": "perhaps"}, {"group": "G-3", "decision": "open", "check": _group_check(shop, "gone")}]
    assert _refused_verdicts(shop, made, *bad, _group_verdicts(shop)[1]) == ["G-1", "G-3"]


def test_a_group_goes_with_the_one_it_is_the_same_as(shop):
    made = _fill(shop)
    verdicts = _group_verdicts(shop)
    verdicts[3] = {**verdicts[3], "check": _group_check(shop, "still_there"), "same_as": "G-1"}
    shop.propose(made, *verdicts)
    shop.decide(made, {"group": "G-1", "do": "leave_out"})
    shop.accept(made)
    assert _item_with(shop, "F-1") is None and _item_with(shop, "F-4") is None


def test_a_decision_about_a_group_that_cannot_be_taken_changes_nothing(shop):
    made = _ready_fill(shop)
    before = shop.stored(made)
    for sent, reason in (({"group": "G-9", "do": "leave_out"}, "unknown_entry"), ({"group": "G-1", "do": "same_as"}, "not_offered")):
        shop.refused("backlog", "decide", "shop-api", made, "--input", "-", stdin=json.dumps({"decisions": [sent]}), reason=reason)
    assert shop.stored(made) == before
    shop.decide(made, {"group": "G-1", "do": "leave_out"})
    shop.decide(made, {"group": "G-1", "do": None})
    assert shop.stored(made)["decisions"] == before["decisions"]


def test_a_first_fill_is_not_accepted_in_parts(shop):
    made = _ready_fill(shop)
    shop.refused("backlog", "accept", "shop-api", made, "--entries", "1", reason="bad_input")
    assert _items(shop) == []


def test_nothing_gathered_makes_no_proposal(shop):
    shop.second_project()
    code, env = shop.run("backlog", "gather", "cart-web", "--propose")
    assert code != 0 and "left no problem" in env["error"]["message"]
    assert shop.proposal_files("cart-web") == []


def _set(verdict: dict, path: str, value) -> dict:
    """The verdict with one field changed, or taken out by an Ellipsis."""
    changed = json.loads(json.dumps(verdict))
    *way, last = path.split(".")
    holder = changed
    for key in way:
        holder = holder.setdefault(key, {})
    if value is ...:
        holder.pop(last, None)
    else:
        holder[last] = value
    return changed


@pytest.mark.parametrize("path, value", [
    ("check", "looked at it"), ("check.result", 3), ("check.note", ["x"]), ("check.evidence", [{"ref": 5}]), ("check.evidence", "src/export.py:2"),
    ("check.place", {"path": "src/export.py", "line": "2"}), ("reason", 5), ("title", 5), ("description", []), ("consequence", {}),
    ("place", "src/export.py"), ("place", {"path": "../x"}), ("place", {"path": "src/export.py", "line": "2"}),
])
@pytest.mark.parametrize("number", [0, 2])
def test_a_verdict_of_a_wrong_form_is_refused(shop, number, path, value):
    made = _fill(shop)
    good = _group_verdicts(shop)[number]
    if number == 2:
        good = {**good, "check": _group_check(shop, "unclear")}
    assert set(_refused_verdicts(shop, made, _set(good, path, value))) == {good["group"]}


def test_a_check_without_a_result_on_a_group_that_is_no_problem_is_refused(shop):
    good = {**_group_verdicts(shop)[2], "check": _group_check(shop, "unclear")}
    assert _refused_verdicts(shop, _fill(shop), _set(good, "check.result", ...)) == ["G-3"]


def test_what_a_verdict_leaves_out_is_filled_in(shop):
    made = _fill(shop)
    verdicts = _group_verdicts(shop)
    verdicts[0] = _set(_set(verdicts[0], "check.result", ...), "place", {"path": "src/export.py"})
    verdicts[1] = _set(verdicts[1], "check.result", ...)
    shop.propose(made, *verdicts)
    first, second = shop.shown(made)["groups"][:2]
    assert first["place"] == {"path": "src/export.py", "line": None, "symbol": None, "commit": None}
    assert (first["check"]["result"], second["check"]["result"]) == ("still_there", "gone")


def test_a_follower_is_shown_as_what_an_accept_makes_of_it(shop):
    made = _fill(shop)
    verdicts = _group_verdicts(shop)
    verdicts[3] = {**verdicts[3], "check": _group_check(shop, "still_there"), "same_as": "G-1"}
    shop.propose(made, *verdicts)

    def follower() -> dict:
        return shop.shown(made)["groups"][3]

    assert follower()["default"] == {"do": "open"}
    shop.decide(made, {"group": "G-1", "do": "leave_out"})
    assert follower()["default"] == {"do": "leave_out"} and {"do": "open"} in follower()["offers"]
    done = {each["group"]: each["did"] for each in shop.accept(made, "--preview")["done"]}
    assert done["G-4"] == "leave_out"
    shop.decide(made, {"group": "G-4", "do": "open"})
    shop.accept(made)
    assert _item_with(shop, "F-4")["state"] == "open"
