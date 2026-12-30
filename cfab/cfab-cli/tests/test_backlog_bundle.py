"""Requirement 9 tests: full backup export/import, format_version 3, tree_swap for backlogs, and isolation."""

from __future__ import annotations

import hashlib
import json
import os
import zipfile
from pathlib import Path

import pytest

from tests.backlog_support import init_git_repo, invoke, register_project_entry, seed_store
from tests.bundle_support import make_epic_bundle, seed_epic_source, tamper, zip_manifest

REPO_ROOT = Path(__file__).resolve().parents[3]


def _seed_full_source(cfab_dir: Path, tmp_path: Path) -> Path:
    from cfab_cli.engine import backlog as bl

    seed_store(cfab_dir)
    repo = tmp_path / "inventory-service"
    init_git_repo(repo, {"src/app.py": "x = 1\n"}, branch="main")
    register_project_entry(cfab_dir, "inventory-service", repo)
    pdir = cfab_dir / "knowledge" / "projects" / "inventory-service"
    pdir.mkdir(parents=True, exist_ok=True)
    (pdir / "overview.md").write_text("# Inventory Service\n", encoding="utf-8")
    # Create an epic so planning has real content
    c_ep, e_ep = invoke(cfab_dir, ["create-epic", "store-ops", "Store Ops", "--description", "Store ops epic"])
    assert c_ep == 0, e_ep
    # Add 2 items to inventory-service (1 open vulnerability)
    bl.write_new_items(
        cfab_dir,
        "inventory-service",
        [
            {"title": "Planted title 4711", "type": "vulnerability", "impact": "high", "uid": "7f3c9a52b1e84d0c9b6a2f1d8e4c7a90"},
            {"title": "Regular bug", "type": "bug", "impact": "medium"},
        ],
        by="factory",
    )
    # Add 1 item to a project that is later unregistered (backlogs/retired-svc stays on disk)
    register_project_entry(cfab_dir, "retired-svc", tmp_path / "retired-svc")
    bl.write_new_items(
        cfab_dir,
        "retired-svc",
        [{"title": "Legacy retired issue", "type": "bug", "impact": "low"}],
        by="factory",
    )
    pj = cfab_dir / "knowledge" / "projects.json"
    pj_data = json.loads(pj.read_text(encoding="utf-8"))
    pj_data["projects"] = [p for p in pj_data["projects"] if p.get("id") != "retired-svc"]
    pj.write_text(json.dumps(pj_data, indent=2) + "\n", encoding="utf-8")
    return repo


def _seed_local_item(cfab_dir: Path, project_id: str, title: str) -> Path:
    from cfab_cli.engine import backlog as bl

    register_project_entry(cfab_dir, project_id)
    bl.write_new_items(cfab_dir, project_id, [{"title": title, "type": "bug", "impact": "low"}], by="user")
    return cfab_dir / "backlogs" / project_id / "items" / "1.json"


def test_R9_T1_export_full_creates_v3_bundle_with_unregistered_backlogs_and_hint(cfab_dir: Path, tmp_path: Path) -> None:
    _seed_full_source(cfab_dir, tmp_path)
    out = tmp_path / "full.zip"
    code, env = invoke(cfab_dir, ["export", "--full", "--out", str(out)])
    assert code == 0, env
    assert out.is_file()

    manifest = zip_manifest(out)
    assert manifest["format_version"] == 3
    assert manifest["content"] == ["knowledge", "planning", "backlogs"]
    bl_sec = manifest["backlogs"]
    assert bl_sec["project_count"] == 2
    assert bl_sec["item_count"] == 3
    assert bl_sec["file_count"] == 5
    assert bl_sec["latest_updated_at"]

    expected_files = [
        "backlogs/inventory-service/backlog.json",
        "backlogs/inventory-service/items/1.json",
        "backlogs/inventory-service/items/2.json",
        "backlogs/retired-svc/backlog.json",
        "backlogs/retired-svc/items/1.json",
    ]
    total_bytes = 0
    with zipfile.ZipFile(out) as zf:
        for rel in expected_files:
            assert rel in zf.namelist()
            disk_bytes = (cfab_dir / rel).read_bytes()
            assert zf.read(rel) == disk_bytes
            total_bytes += len(disk_bytes)
    assert bl_sec["bytes"] == total_bytes

    data = env["data"]
    assert data["holds"] == ["knowledge", "integrations", "planning", "backlogs"]
    assert data["leaves_out"] == ["factory run folders", "settings of this computer"]
    assert data["open_vulnerabilities"] == 1
    assert "--encrypt" in (data.get("hint") or "")


def test_R9_T2_import_preview_replace_all_replace_newer_and_decisions(cfab_dir: Path, tmp_path: Path) -> None:
    from cfab_cli.engine import backlog as bl

    src = tmp_path / "src_store"
    src.mkdir()
    _seed_full_source(src, tmp_path / "repos")
    bundle_zip = tmp_path / "full.zip"
    assert invoke(src, ["export", "--full", "--out", str(bundle_zip)])[0] == 0

    # Target store with 1 local project / 1 item
    seed_store(cfab_dir)
    local_item_path = _seed_local_item(cfab_dir, "local-svc", "Local only")
    local_bytes = local_item_path.read_bytes()

    # --preview
    cp, ep = invoke(cfab_dir, ["import", str(bundle_zip), "--preview"])
    assert cp == 0, ep
    assert ep["data"]["backlogs"] == {
        "incoming": {"projects": 2, "items": 3},
        "local": {"projects": 1, "items": 1},
    }

    # --replace-newer skips backlogs
    cn, en = invoke(cfab_dir, ["import", str(bundle_zip), "--replace-newer"])
    assert cn == 0, en
    assert en["post_cascade"]["backlogs"] == "skipped"
    assert local_item_path.read_bytes() == local_bytes

    # --decisions omitting backlogs skips backlogs
    cd1, ed1 = invoke(cfab_dir, ["import", str(bundle_zip), "--decisions", "{}"])
    assert cd1 == 0, ed1
    assert ed1["post_cascade"]["backlogs"] == "skipped"
    assert local_item_path.read_bytes() == local_bytes

    # --decisions '{"backlogs": "replace"}' replaces backlogs byte-for-byte
    cd2, ed2 = invoke(cfab_dir, ["import", str(bundle_zip), "--decisions", json.dumps({"backlogs": "replace"})])
    assert cd2 == 0, ed2
    assert ed2["post_cascade"]["backlogs"] == "replaced"
    assert not local_item_path.exists()
    assert (cfab_dir / "backlogs" / "inventory-service" / "items" / "1.json").read_bytes() == (
        src / "backlogs" / "inventory-service" / "items" / "1.json"
    ).read_bytes()
    assert (cfab_dir / "backlogs" / "retired-svc" / "items" / "1.json").read_bytes() == (
        src / "backlogs" / "retired-svc" / "items" / "1.json"
    ).read_bytes()

    # --replace-all into a fresh store
    dst2 = tmp_path / "dst2"
    dst2.mkdir()
    seed_store(dst2)
    ca, ea = invoke(dst2, ["import", str(bundle_zip), "--replace-all"])
    assert ca == 0, ea
    assert ea["post_cascade"]["backlogs"] == "replaced"
    assert (dst2 / "backlogs" / "inventory-service" / "items" / "2.json").read_bytes() == (
        src / "backlogs" / "inventory-service" / "items" / "2.json"
    ).read_bytes()


def test_R9_T3_export_full_encrypt_force_and_round_trip(cfab_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    src = tmp_path / "src_store"
    src.mkdir()
    _seed_full_source(src, tmp_path / "repos")
    out = tmp_path / "enc.zip"
    out.write_bytes(b"existing-placeholder")

    ce, ee = invoke(src, ["export", "--full", "--encrypt", "--force", "--out", str(out)])
    assert ce == 0, ee
    assert ee["data"]["encrypted"] is True
    password = ee["data"]["password"]
    assert password
    assert "--encrypt" not in (ee["data"].get("hint") or "")

    seed_store(cfab_dir)
    monkeypatch.setenv("CFAB_BUNDLE_PASSWORD", password)
    ci, ei = invoke(cfab_dir, ["import", str(out), "--replace-all"])
    assert ci == 0, ei
    assert ei["post_cascade"]["backlogs"] == "replaced"
    assert (cfab_dir / "backlogs" / "inventory-service" / "items" / "1.json").read_bytes() == (
        src / "backlogs" / "inventory-service" / "items" / "1.json"
    ).read_bytes()


def test_R9_T4_backup_docs_and_setup_hint_name_export_full() -> None:
    from cfab_cli.setup import engine as setup_engine

    assert "cfab export --full" in setup_engine.BACKUP_HINT
    assert "--all-projects --include-planning" not in setup_engine.BACKUP_HINT

    skill = (REPO_ROOT / "cfab" / "deploy" / "claude-skills" / "cfab" / "SKILL.md").read_text(encoding="utf-8")
    deploy_readme = (REPO_ROOT / "cfab" / "deploy" / "README.md").read_text(encoding="utf-8")
    branch_readme = (REPO_ROOT / "cfab" / "branch-lib" / "README.md").read_text(encoding="utf-8")

    assert "cfab export --full" in skill
    assert "cfab export --full" in deploy_readme
    assert "--all-projects --include-planning" not in deploy_readme
    assert "cfab export --full" in branch_readme
    assert "--all-projects --include-planning" not in branch_readme


def test_R9_T5_export_full_zero_projects_empty_backlogs_and_absent_backlogs_dir(cfab_dir: Path, tmp_path: Path) -> None:
    src = tmp_path / "empty_src"
    src.mkdir()
    seed_store(src)
    # Remove backlogs/ dir completely from empty_src
    bl_dir = src / "backlogs"
    if bl_dir.exists():
        bl_dir.rmdir()
    out = tmp_path / "empty-full.zip"
    ce, ee = invoke(src, ["export", "--full", "--out", str(out)])
    assert ce == 0, ee
    manifest = zip_manifest(out)
    assert manifest["format_version"] == 3
    assert manifest["content"] == ["planning", "backlogs"]
    assert manifest["backlogs"]["item_count"] == 0

    # Import into target store that has NO backlogs/ directory
    seed_store(cfab_dir)
    if (cfab_dir / "backlogs").exists():
        (cfab_dir / "backlogs").rmdir()
    ci, ei = invoke(cfab_dir, ["import", str(out), "--replace-all"])
    assert ci == 0, ei
    assert ei["post_cascade"]["backlogs"] == "replaced"


def test_R9_T6_export_full_skips_locks_symlinks_and_unexpected_files(cfab_dir: Path, tmp_path: Path) -> None:
    seed_store(cfab_dir)
    _seed_local_item(cfab_dir, "inventory-service", "Real item")
    pdir = cfab_dir / "backlogs" / "inventory-service"
    (pdir / "backlog.json.lock").write_text("", encoding="utf-8")
    (pdir / "items" / "2.json").symlink_to(pdir / "items" / "1.json")
    (pdir / "notes.txt").write_text("stray", encoding="utf-8")

    out = tmp_path / "clean-full.zip"
    ce, ee = invoke(cfab_dir, ["export", "--full", "--out", str(out)])
    assert ce == 0, ee
    with zipfile.ZipFile(out) as zf:
        bl_entries = sorted(n for n in zf.namelist() if n.startswith("backlogs/"))
    assert bl_entries == [
        "backlogs/inventory-service/backlog.json",
        "backlogs/inventory-service/items/1.json",
    ]
    skipped_paths = {s["path"] for s in ee["data"]["skipped_files"]}
    assert "backlogs/inventory-service/backlog.json.lock" in skipped_paths
    assert "backlogs/inventory-service/items/2.json" in skipped_paths
    assert "backlogs/inventory-service/notes.txt" in skipped_paths


def test_R9_T7_importing_v1_and_v2_bundles_leaves_backlogs_untouched(cfab_dir: Path, tmp_path: Path) -> None:
    from cfab_cli.engine import backlog as bl

    src = tmp_path / "src_old"
    src.mkdir()
    _seed_full_source(src, tmp_path / "repos")
    v1_zip = tmp_path / "v1.zip"
    assert invoke(src, ["export", "--all-projects", "--include-planning", "--out", str(v1_zip)])[0] == 0

    epic_src = tmp_path / "epic_src"
    epic_src.mkdir()
    seed_epic_source(epic_src)
    v2_zip = make_epic_bundle(epic_src, tmp_path / "v2.zip")

    seed_store(cfab_dir)
    local_file = _seed_local_item(cfab_dir, "inventory-service", "Local preserved")
    orig_bytes = local_file.read_bytes()

    c1, e1 = invoke(cfab_dir, ["import", str(v1_zip), "--replace-all"])
    assert c1 == 0, e1
    assert e1["post_cascade"]["backlogs"] == "not_in_bundle"
    assert local_file.read_bytes() == orig_bytes

    c2, e2 = invoke(cfab_dir, ["import", str(v2_zip), "--replace-all"])
    assert c2 == 0, e2
    assert local_file.read_bytes() == orig_bytes


def test_R9_T8_crash_recovery_and_partial_failure_reporting_during_backlogs_swap(
    cfab_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from cfab_cli.engine import backlog as bl, tree_swap

    src = tmp_path / "src_store"
    src.mkdir()
    _seed_full_source(src, tmp_path / "repos")
    full_zip = tmp_path / "full.zip"
    assert invoke(src, ["export", "--full", "--out", str(full_zip)])[0] == 0

    seed_store(cfab_dir)
    _seed_local_item(cfab_dir, "local-svc", "Local")

    # (a) Inject crash at "old-moved" during backlogs swap (after planning commits)
    swap_calls = {"count": 0}
    real_replace = tree_swap.replace_tree

    def crashing_checkpoint(name: str) -> None:
        if name == "old-moved" and swap_calls["in_backlogs"]:
            raise RuntimeError("injected crash at old-moved")

    def wrapped_replace(cfab_d, kind, target_rel, *args, **kwargs):
        swap_calls["in_backlogs"] = (kind == tree_swap.KIND_BACKLOGS)
        return real_replace(cfab_d, kind, target_rel, *args, **kwargs)

    swap_calls["in_backlogs"] = False
    monkeypatch.setattr(tree_swap, "replace_tree", wrapped_replace)
    monkeypatch.setattr(tree_swap, "_checkpoint", crashing_checkpoint)

    cf, ef = invoke(cfab_dir, ["import", str(full_zip), "--replace-all"])
    assert cf != 0
    details = ef["error"]["details"]
    assert details["committed"]["planning"] is True
    assert details["not_applied"]["backlogs"] is True

    # Next call settles cleanly with no broken partial backlogs/
    monkeypatch.setattr(tree_swap, "_checkpoint", lambda _name: None)
    monkeypatch.setattr(tree_swap, "replace_tree", real_replace)
    tree_swap.settle_pending(cfab_dir.resolve())
    assert (cfab_dir / "backlogs" / "local-svc" / "items" / "1.json").is_file()


def test_R9_T9_export_full_refuses_incompatible_scope_flags(cfab_dir: Path, tmp_path: Path) -> None:
    _seed_full_source(cfab_dir, tmp_path / "repos")
    for extra in (
        ["--projects", "inventory-service"],
        ["--all-projects"],
        ["--include-planning"],
        ["--epic", "store-ops"],
    ):
        out = tmp_path / f"bad-{extra[0].lstrip('-')}.zip"
        code, env = invoke(cfab_dir, ["export", "--full", *extra, "--out", str(out)])
        assert code != 0, f"expected refusal for {extra}, got {env}"
        assert not out.exists()


def test_R9_T10_import_refuses_invalid_backlog_entries_before_writing(cfab_dir: Path, tmp_path: Path) -> None:
    from cfab_cli.engine import backlog as bl

    src = tmp_path / "src_store"
    src.mkdir()
    _seed_full_source(src, tmp_path / "repos")
    full_zip = tmp_path / "full.zip"
    assert invoke(src, ["export", "--full", "--out", str(full_zip)])[0] == 0

    seed_store(cfab_dir)
    safe_file = _seed_local_item(cfab_dir, "local-svc", "Safe")
    safe_bytes = safe_file.read_bytes()

    # (a) unexpected entry
    bad_a = tamper(
        full_zip,
        tmp_path / "bad_a.zip",
        add=[("backlogs/inventory-service/evil.txt", b"nope")],
    )
    assert invoke(cfab_dir, ["import", str(bad_a), "--replace-all"])[0] == 1
    assert safe_file.read_bytes() == safe_bytes

    # (b) number mismatch in items/1.json
    with zipfile.ZipFile(full_zip) as zf:
        item1 = json.loads(zf.read("backlogs/inventory-service/items/1.json").decode("utf-8"))
    item1["number"] = 9
    bad_b = tamper(
        full_zip,
        tmp_path / "bad_b.zip",
        replace={"backlogs/inventory-service/items/1.json": (json.dumps(item1) + "\n").encode("utf-8")},
    )
    assert invoke(cfab_dir, ["import", str(bad_b), "--replace-all"])[0] == 1
    assert safe_file.read_bytes() == safe_bytes

    # (c) corrupt JSON in items/1.json
    bad_c = tamper(
        full_zip,
        tmp_path / "bad_c.zip",
        replace={"backlogs/inventory-service/items/1.json": b"{corrupt json"},
    )
    assert invoke(cfab_dir, ["import", str(bad_c), "--replace-all"])[0] == 1
    assert safe_file.read_bytes() == safe_bytes


def test_R9_T11_import_refuses_backlogs_when_run_active_or_lock_held(
    cfab_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import fcntl
    from cfab_cli.engine import backlog as bl, transaction

    src = tmp_path / "src_store"
    src.mkdir()
    _seed_full_source(src, tmp_path / "repos")
    full_zip = tmp_path / "full.zip"
    assert invoke(src, ["export", "--full", "--out", str(full_zip)])[0] == 0

    seed_store(cfab_dir)
    local_file = _seed_local_item(cfab_dir, "inventory-service", "Local")
    local_bytes = local_file.read_bytes()

    # (a) running factory run
    run_id = "11111111-1111-4111-8111-111111111111"
    run_dir = cfab_dir / "factory" / "runs" / run_id
    run_dir.mkdir(parents=True)
    (run_dir / "run-state.json").write_text(
        json.dumps({"run_id": run_id, "status": "running", "phase": "executing", "project_name": "inventory-service"}),
        encoding="utf-8",
    )
    ca, ea = invoke(cfab_dir, ["import", str(full_zip), "--decisions", json.dumps({"backlogs": "replace"})])
    assert ca == 1 and ea["error"]["code"] == "PRECONDITION_ERROR"
    assert run_id in ea["error"]["message"]
    assert local_file.read_bytes() == local_bytes
    (run_dir / "run-state.json").unlink()

    # (b) held exclusive lock on backlog.json.lock
    from tests.bundle_support import set_lock_timeout
    set_lock_timeout(monkeypatch, 0.2)
    lock_path = cfab_dir / "backlogs" / "inventory-service" / "backlog.json.lock"
    with open(lock_path, "wb") as lf:
        fcntl.flock(lf.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            cb, eb = invoke(cfab_dir, ["import", str(full_zip), "--decisions", json.dumps({"backlogs": "replace"})])
            assert cb == 4 and eb["error"]["code"] == "LOCK_TIMEOUT"
            assert local_file.read_bytes() == local_bytes
        finally:
            fcntl.flock(lf.fileno(), fcntl.LOCK_UN)


def test_R9_T12_manifest_format_version_4_refused_with_update_message(cfab_dir: Path, tmp_path: Path) -> None:
    src = tmp_path / "src_store"
    src.mkdir()
    _seed_full_source(src, tmp_path / "repos")
    full_zip = tmp_path / "full.zip"
    assert invoke(src, ["export", "--full", "--out", str(full_zip)])[0] == 0

    v4_zip = tamper(full_zip, tmp_path / "v4.zip", manifest=lambda m: m.update(format_version=4))
    seed_store(cfab_dir)
    for flag in ("--preview", "--replace-all"):
        c, e = invoke(cfab_dir, ["import", str(v4_zip), flag])
        assert c == 1
        assert "update cfab" in e["error"]["message"].lower()


def test_R9_T13_non_full_exports_never_include_backlog_data(cfab_dir: Path, tmp_path: Path) -> None:
    _seed_full_source(cfab_dir, tmp_path / "repos")
    # Also create a feature in store-ops so --epic can export it
    frd_file = tmp_path / "frd.md"
    frd_file.write_text("# Stock Alerts\n", encoding="utf-8")
    cf, ef = invoke(cfab_dir, ["create-feature", "store-ops", "stock-alerts", "Stock Alerts", "--frd-file", str(frd_file)])
    assert cf == 0, ef

    z_proj = tmp_path / "proj.zip"
    z_plan = tmp_path / "plan.zip"
    z_epic = tmp_path / "epic.zip"
    assert invoke(cfab_dir, ["export", "--projects", "inventory-service", "--out", str(z_proj)])[0] == 0
    assert invoke(cfab_dir, ["export", "--all-projects", "--include-planning", "--out", str(z_plan)])[0] == 0
    assert invoke(cfab_dir, ["export", "--epic", "store-ops", "--features", "stock-alerts", "--out", str(z_epic)])[0] == 0

    needles = (b"7f3c9a52b1e84d0c9b6a2f1d8e4c7a90", b"Planted title 4711", b"inventory-service-1")
    for zpath, expected_ver in ((z_proj, 1), (z_plan, 1), (z_epic, 2)):
        m = zip_manifest(zpath)
        assert m["format_version"] == expected_ver
        assert "backlogs" not in m
        with zipfile.ZipFile(zpath) as zf:
            for name in zf.namelist():
                assert not name.startswith("backlogs/")
                raw = zf.read(name)
                for needle in needles:
                    assert needle not in raw, f"{needle!r} leaked into {zpath.name}:{name}"


def _with_proposals(cfab_dir: Path, tmp_path: Path, count: int) -> Path:
    _seed_full_source(cfab_dir, tmp_path)
    for n in range(count):
        code, env = invoke(cfab_dir, ["backlog", "compare", "inventory-service", "--from", "Lee", "--list-file", "-"], f"- thing {n}")
        assert code == 0, env
    return cfab_dir / "backlogs" / "inventory-service" / "proposals"


def test_R5_T77_full_bundle_holds_no_proposal(cfab_dir: Path, tmp_path: Path) -> None:
    _with_proposals(cfab_dir, tmp_path, 1)
    out = tmp_path / "full.zip"
    code, env = invoke(cfab_dir, ["export", "--full", "--out", str(out)])
    assert code == 0, env
    assert not any("proposals" in name for name in zipfile.ZipFile(out).namelist())
    assert env["data"]["proposals_left_out"] == 1
    assert "proposals/" not in json.dumps(env["data"].get("skipped", [])) + json.dumps(zip_manifest(out))


def test_R5_T78_other_bundles_hold_no_proposal(tmp_path: Path) -> None:
    src = tmp_path / "source"
    src.mkdir()
    seed_epic_source(src)
    register_project_entry(src, "inventory-service", tmp_path)
    (src / "knowledge" / "projects" / "inventory-service").mkdir(parents=True)
    (src / "knowledge" / "projects" / "inventory-service" / "overview.md").write_text("# Inventory\n", encoding="utf-8")
    code, env = invoke(src, ["backlog", "compare", "inventory-service", "--from", "Lee", "--list-file", "-"], "- thing")
    assert code == 0, env
    outs = [make_epic_bundle(src, tmp_path / "epic.zip")]
    for name, flags in (("knowledge", ["--all-projects"]), ("planning", ["--include-planning"])):
        outs.append(tmp_path / f"{name}.zip")
        code, env = invoke(src, ["export", *flags, "--out", str(outs[-1])])
        assert code == 0, env
    for out in outs:
        assert not any("proposals" in name for name in zipfile.ZipFile(out).namelist())


def test_R5_T79_import_drops_the_present_proposals(cfab_dir: Path, tmp_path: Path) -> None:
    src = tmp_path / "source"
    src.mkdir()
    _seed_full_source(src, tmp_path / "a")
    out = tmp_path / "full.zip"
    assert invoke(src, ["export", "--full", "--out", str(out)])[0] == 0
    folder = _with_proposals(cfab_dir, tmp_path / "b", 2)
    code, env = invoke(cfab_dir, ["import", str(out), "--preview"])
    assert code == 0, env
    assert env["data"]["backlogs"]["proposals_dropped"] == 2
    code, env = invoke(cfab_dir, ["import", str(out), "--replace-all"])
    assert code == 0, env
    assert not list(folder.glob("*.json")) if folder.exists() else True
