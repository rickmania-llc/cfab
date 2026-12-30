"""Requirement 11 tests: cfab backlog gather and fill (R11-T1..R11-T11)."""

from __future__ import annotations

import json
from pathlib import Path

from tests.backlog_support import commit_changes, init_git_repo, invoke, register_project_entry, seed_store, snapshot_tree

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
