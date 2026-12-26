"""The store component: shared assets mirrored from the payload, model tiers and DEPLOY.json."""

from __future__ import annotations

import hashlib
import importlib
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from tests.conftest import REPO_DEPLOY_DIR

PAYLOAD_DIRS = ("claude-agents", "claude-skills", "cfab", "codex")
CACHES = shutil.ignore_patterns("__pycache__", "*.pyc", ".pytest_cache")


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.fixture
def store(setup_account):
    """A layout created by ensure_layout, and a helper that applies the store component to it."""
    from cfab_cli.branchlib.layout import ensure_layout
    from cfab_cli.setup import assets, payload, record

    ensure_layout(setup_account.roots().layout)

    class Store:
        account = setup_account

        @staticmethod
        def roots():
            return setup_account.roots()

        @staticmethod
        def plan(payload_root: Path = REPO_DEPLOY_DIR):
            roots = setup_account.roots()
            files = list(payload.enumerate_files(payload_root))
            _, earlier = record.earlier_deployment(roots)
            return assets.plan_store(roots, payload_root, files, payload.identity(payload_root),
                                     {f["dest"]: f for f in earlier})

        @classmethod
        def apply(cls, payload_root: Path = REPO_DEPLOY_DIR):
            plan = cls.plan(payload_root)
            return plan, assets.execute(setup_account.roots(), plan.actions)

    return Store


def _copy_payload(target: Path) -> Path:
    for name in PAYLOAD_DIRS:
        shutil.copytree(REPO_DEPLOY_DIR / name, target / name, ignore=CACHES, symlinks=True)
    return target


def _git(*args, cwd):
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout


@pytest.fixture
def checkout(setup_account, tmp_path):
    setup_account.link_tool("git")
    repo = tmp_path / "repo"
    root = _copy_payload(repo / "deploy")
    (repo / "README.md").write_text("readme\n")
    _git("init", "-q", cwd=repo)
    _git("add", "-A", cwd=repo)
    _git("-c", "user.email=t@example.com", "-c", "user.name=T", "-c", "commit.gpgsign=false",
         "commit", "-q", "-m", "init", cwd=repo)
    return repo, root


def _mtimes(root: Path) -> dict:
    return {str(p): p.stat().st_mtime_ns for p in root.rglob("*") if p.is_file()}


def _paths(plan) -> list[str]:
    return [str(a.dest) for a in plan.actions]


def _deploy_commit(deploy_json: Path):
    sys.path.insert(0, str(REPO_DEPLOY_DIR / "cfab" / "templates" / "factory"))
    try:
        for name in [n for n in sys.modules if n.startswith("factory_bookkeeping")]:
            del sys.modules[name]
        module = importlib.import_module("factory_bookkeeping.__main__")
        return module._deploy_commit(deploy_json)
    finally:
        sys.path.pop(0)
        for name in [n for n in sys.modules if n.startswith("factory_bookkeeping")]:
            del sys.modules[name]


def _pipeline_constant() -> str:
    text = (REPO_DEPLOY_DIR / "cfab/templates/factory/factory_bookkeeping/__main__.py").read_text()
    return re.search(r'^PIPELINE_VERSION = "([^"]+)"', text, re.M).group(1)


def test_R7_T1_first_apply_places_every_shared_file(store):
    from cfab_cli.setup import payload

    store.apply()
    shared = store.roots().shared_dir
    files = [f for f in payload.enumerate_files(REPO_DEPLOY_DIR) if f.kind == "shared"]
    assert files
    for f in files:
        assert _sha(shared / f.dest) == _sha(f.path), f.dest


def test_R7_T2_validate_repo_keeps_its_executable_bit(store):
    assert os.access(REPO_DEPLOY_DIR / "cfab/scripts/validate-repo.sh", os.X_OK)
    store.apply()
    assert (store.roots().shared_dir / "scripts/validate-repo.sh").stat().st_mode & 0o100


def test_R7_T3_failed_write_keeps_the_old_file_and_leaves_no_temporary(store, monkeypatch):
    from cfab_cli.setup import assets

    small = store.account.small_payload()
    (small / "cfab/guides/g.md").write_text("new")
    store.apply(small)
    guide = store.roots().shared_dir / "guides/g.md"
    guide.write_text("old")
    (small / "cfab/guides/g.md").write_text("newer")

    def fail(src, dst):
        raise OSError("rename failed")

    monkeypatch.setattr(assets, "_replace", fail)
    with pytest.raises(OSError):
        store.apply(small)
    assert guide.read_text() == "old"
    assert sorted(p.name for p in guide.parent.iterdir()) == ["g.md"]


def test_R7_T4_edited_shared_file_is_restored(store):
    small = store.account.small_payload()
    store.apply(small)
    guide = store.roots().shared_dir / "guides/g.md"
    guide.write_text("edited")
    store.apply(small)
    assert guide.read_text() == (small / "cfab/guides/g.md").read_text()


def test_R7_T5_deleted_shared_file_is_restored(store):
    small = store.account.small_payload()
    store.apply(small)
    template = store.roots().shared_dir / "templates/t.md"
    template.unlink()
    store.apply(small)
    assert template.read_text() == (small / "cfab/templates/t.md").read_text()


@pytest.mark.parametrize("entry", ["templates", "guides", "scripts"])
def test_R7_T6_extra_file_and_its_emptied_directory_are_removed(store, entry):
    small = store.account.small_payload()
    store.apply(small)
    extra = store.roots().shared_dir / entry / "extra" / "only.md"
    extra.parent.mkdir()
    extra.write_text("x")
    store.apply(small)
    assert not extra.exists()
    assert not extra.parent.exists()


def test_R7_T7_frozen_versions_are_untouched_and_unplanned(store):
    small = store.account.small_payload()
    frozen = store.roots().shared_dir / "templates/factory-v1/x.md"
    frozen.parent.mkdir(parents=True)
    frozen.write_text("v1")
    mtime = frozen.stat().st_mtime_ns
    assert not any("factory-v1" in p for p in _paths(store.plan(small)))
    store.apply(small)
    assert frozen.read_text() == "v1" and frozen.stat().st_mtime_ns == mtime


def test_R7_T8_caches_are_untouched_and_unplanned(store):
    small = store.account.small_payload()
    shared = store.roots().shared_dir
    caches = [shared / "templates/factory/factory_bookkeeping/__pycache__/m.cpython-312.pyc",
              shared / "templates/stray.pyc"]
    for path in caches:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"cache")
    paths = _paths(store.plan(small))
    assert not any(str(c) in paths for c in caches)
    store.apply(small)
    assert all(c.read_bytes() == b"cache" for c in caches)


def test_R7_T9_factory_v_without_a_digit_is_not_kept(store):
    small = store.account.small_payload()
    odd = store.roots().shared_dir / "templates/factory-vnext/x.md"
    odd.parent.mkdir(parents=True)
    odd.write_text("x")
    store.apply(small)
    assert not odd.parent.exists()


def test_R7_T10_retired_guide_left_by_an_earlier_deploy_is_removed(store):
    guide = store.roots().shared_dir / "guides/mcp-usage.md"
    guide.parent.mkdir(parents=True)
    guide.write_text("retired")
    store.apply()
    assert not guide.exists()


def test_R7_T11_real_payload_no_longer_holds_the_retired_guide():
    from cfab_cli.setup import payload

    assert "guides/mcp-usage.md" not in [f.dest for f in payload.enumerate_files(REPO_DEPLOY_DIR)]
    assert not (REPO_DEPLOY_DIR / "cfab/guides/mcp-usage.md").exists()


def test_R7_T12_computing_the_comparison_writes_nothing(store):
    home = store.account.home
    before = {str(p): (p.lstat().st_mtime_ns, p.read_bytes() if p.is_file() and not p.is_symlink() else None)
              for p in home.rglob("*")}
    plan = store.plan()
    assert any(a.op == "write" for a in plan.actions)
    after = {str(p): (p.lstat().st_mtime_ns, p.read_bytes() if p.is_file() and not p.is_symlink() else None)
             for p in home.rglob("*")}
    assert after == before


def _config(store, data) -> Path:
    config = store.roots().store_path / "factory" / "config.json"
    config.parent.mkdir(parents=True, exist_ok=True)
    config.write_text(data if isinstance(data, str) else json.dumps(data))
    return config


def test_R7_T13_absent_tiers_become_default(store):
    config = _config(store, {"model_tiers": {}})
    store.apply(store.account.small_payload())
    data = json.loads(config.read_text())
    assert data["model_tiers"] == {"primary": "default", "lens": "default", "verify": "default"}
    assert data["lens_waves"] == 1


def test_R7_T14_set_tiers_are_kept(store):
    config = _config(store, {"model_tiers": {"primary": "opus", "lens": "default"}, "lens_waves": 2})
    store.apply(store.account.small_payload())
    data = json.loads(config.read_text())
    assert data["model_tiers"] == {"primary": "opus", "lens": "default", "verify": "default"}
    assert data["lens_waves"] == 2


def test_R7_T15_cross_check_and_unknown_keys_are_untouched(store):
    config = _config(store, {"model_tiers": {"cross_check": "x", "custom": 7}, "other": True})
    store.apply(store.account.small_payload())
    data = json.loads(config.read_text())
    assert data["model_tiers"]["cross_check"] == "x" and data["model_tiers"]["custom"] == 7
    assert data["other"] is True


def _baks(config: Path) -> list[Path]:
    return sorted(config.parent.glob("config.json.*.bak"))


def test_R7_T16_config_is_backed_up_beside_itself_before_it_changes(store):
    config = _config(store, {"model_tiers": {}})
    original = config.read_bytes()
    store.apply(store.account.small_payload())
    baks = _baks(config)
    assert len(baks) == 1
    assert re.fullmatch(r"config\.json\.\d{8}-\d{6}\.bak", baks[0].name)
    assert baks[0].read_bytes() == original


def test_R7_T17_second_apply_changes_no_tier_and_writes_no_new_backup(store):
    small = store.account.small_payload()
    config = _config(store, {"model_tiers": {}})
    store.apply(small)
    mtime = config.stat().st_mtime_ns
    store.apply(small)
    assert config.stat().st_mtime_ns == mtime
    assert len(_baks(config)) == 1


def test_R7_T18_missing_config_is_created_with_the_four_keys(store):
    config = store.roots().store_path / "factory" / "config.json"
    assert not config.exists()
    store.apply(store.account.small_payload())
    assert json.loads(config.read_text()) == {
        "model_tiers": {"primary": "default", "lens": "default", "verify": "default"}, "lens_waves": 1}
    assert _baks(config) == []


def test_R7_T19_unparseable_config_is_left_with_a_warning(store):
    config = _config(store, "{not json")
    plan, _ = store.apply(store.account.small_payload())
    assert config.read_text() == "{not json"
    assert _baks(config) == []
    assert any(str(config) in w for w in plan.warnings)


def test_R7_T20_model_tiers_not_an_object_is_left_with_a_warning(store):
    config = _config(store, {"model_tiers": ["primary"]})
    before = config.read_bytes()
    plan, _ = store.apply(store.account.small_payload())
    assert config.read_bytes() == before
    assert any(str(config) in w for w in plan.warnings)


def test_R7_T21_deploy_json_holds_four_keys_and_the_pipeline_version(store):
    store.apply()
    data = json.loads((store.roots().shared_dir / "templates/factory/DEPLOY.json").read_text())
    assert set(data) == {"pipeline_version", "commit", "dirty", "deployed_at"}
    assert data["pipeline_version"] == _pipeline_constant()


def test_R7_T22_checkout_payload_records_the_head_commit(store, checkout):
    repo, root = checkout
    store.apply(root)
    data = json.loads((store.roots().shared_dir / "templates/factory/DEPLOY.json").read_text())
    assert data["commit"] == _git("rev-parse", "HEAD", cwd=repo).strip()
    assert re.fullmatch(r"[0-9a-f]{40}", data["commit"])
    assert data["dirty"] is False


def test_R7_T23_uncommitted_payload_change_is_dirty(store, checkout):
    _, root = checkout
    guide = root / "cfab/guides/factory-cli-usage.md"
    guide.write_bytes(guide.read_bytes() + b"x")
    store.apply(root)
    data = json.loads((store.roots().shared_dir / "templates/factory/DEPLOY.json").read_text())
    assert data["dirty"] is True


def test_R7_T24_change_outside_the_payload_is_not_dirty(store, checkout):
    repo, root = checkout
    (repo / "README.md").write_text("changed\n")
    store.apply(root)
    data = json.loads((store.roots().shared_dir / "templates/factory/DEPLOY.json").read_text())
    assert data["dirty"] is False


def test_R7_T25_bookkeeping_reads_the_commit_back_dirty(store, checkout):
    _, root = checkout
    guide = root / "cfab/guides/factory-cli-usage.md"
    guide.write_bytes(guide.read_bytes() + b"x")
    store.apply(root)
    deploy_json = store.roots().shared_dir / "templates/factory/DEPLOY.json"
    commit = json.loads(deploy_json.read_text())["commit"]
    assert _deploy_commit(deploy_json) == f"{commit}-dirty"


def test_R7_T26_package_payload_without_build_json_has_no_commit(store, tmp_path):
    root = _copy_payload(tmp_path / "pkg")
    store.apply(root)
    deploy_json = store.roots().shared_dir / "templates/factory/DEPLOY.json"
    assert json.loads(deploy_json.read_text())["commit"] is None
    assert _deploy_commit(deploy_json) is None


def test_R7_T27_deploy_json_is_never_pruned(store):
    store.apply()
    removes = [str(a.dest) for a in store.plan().actions if a.op == "remove"]
    assert not any(p.endswith("templates/factory/DEPLOY.json") for p in removes)


def test_R7_T28_second_apply_rewrites_nothing(store):
    small = store.account.small_payload()
    store.apply(small)
    before = _mtimes(store.roots().shared_dir)
    store.apply(small)
    assert _mtimes(store.roots().shared_dir) == before
    assert not (store.roots().setup_dir / "backups").exists()


def test_R7_T29_deploy_json_follows_a_commit_change_alone(store, small_payload):
    small = store.account.small_payload()
    (small / "BUILD.json").write_text('{"commit": "c1", "dirty": false}')
    store.apply(small)
    shared = store.roots().shared_dir
    before = {k: v for k, v in _mtimes(shared).items() if not k.endswith("DEPLOY.json")}
    (small / "BUILD.json").write_text('{"commit": "c2", "dirty": false}')
    store.apply(small)
    assert json.loads((shared / "templates/factory/DEPLOY.json").read_text())["commit"] == "c2"
    assert {k: v for k, v in _mtimes(shared).items() if not k.endswith("DEPLOY.json")} == before


def test_R7_T30_missing_branch_directories_are_created_and_existing_ones_untouched(store):
    main = store.roots().branches_root / "main"
    shutil.rmtree(main / "knowledge")
    epics = main / "planning" / "epics.json"
    epics.write_text(json.dumps({"version": "1.0", "epics": [{"slug": "e"}]}))
    before = epics.read_bytes(), epics.stat().st_mtime_ns
    store.apply(store.account.small_payload())
    assert (main / "knowledge").is_dir()
    assert (epics.read_bytes(), epics.stat().st_mtime_ns) == before


def test_R7_T31_write_atomic_survives_a_failed_cleanup(edge_env, monkeypatch):
    env = edge_env
    from cfab_cli.setup import assets

    def fail(src, dst):
        raise OSError("rename failed")

    monkeypatch.setattr(assets, "_replace", fail)
    monkeypatch.setattr(os, "unlink", lambda path: (_ for _ in ()).throw(OSError("unlink failed")))
    with pytest.raises(OSError, match="rename failed"):
        assets.write_atomic(env.home / "x.txt", b"x")


def test_R7_T32_executing_a_removal_of_a_vanished_file_is_quiet(edge_env):
    env = edge_env
    from cfab_cli.setup import assets

    roots = env.roots()
    action = assets.Action(assets.REMOVE, "claude", "agent", roots.claude_dir / "agents/gone.md", "obsolete")
    assert assets.execute(roots, [action]).removed == []
