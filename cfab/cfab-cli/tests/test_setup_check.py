"""``cfab setup --check``: read-only, lock-free, exit 0 in every state."""

from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from click.testing import CliRunner

from tests.conftest import setup_engine


def _invoke(args):
    from cfab_cli.cli import cli

    return CliRunner().invoke(cli, args, obj={})


def _snapshot(root: Path) -> dict:
    """Every path with its content and, for files and links, its modification time."""
    return {str(p): (None if p.is_dir() and not p.is_symlink() else p.lstat().st_mtime_ns,
                     os.readlink(p) if p.is_symlink() else p.read_bytes() if p.is_file() else None)
            for p in sorted(root.rglob("*"))}


class Account:
    def __init__(self, base, monkeypatch):
        import cfab_cli.branchlib.layout as layout

        monkeypatch.setattr(layout, "LOCK_WAIT_SECONDS", 0.2)
        self.base = base
        self.home = base.home
        self.payload = base.small_payload()
        self.mp = monkeypatch

    def setup(self, *extra, payload=None):
        result = _invoke(["setup", "--payload", str(payload or self.payload), *extra])
        assert result.exit_code == 0, result.output
        return json.loads(result.stdout)["post_cascade"]

    def check(self, *extra, payload=None, code=0) -> dict:
        result = _invoke(["setup", "--check", "--payload", str(payload or self.payload), *extra])
        assert result.exit_code == code, result.output
        return json.loads(result.stdout)["data"]

    @property
    def shared(self) -> Path:
        return self.home / ".cfab-branches" / "_shared"

    @property
    def agents(self) -> Path:
        return self.home / ".claude" / "agents"

    def plain(self) -> Path:
        store = self.home / ".cfab"
        (store / "knowledge").mkdir(parents=True)
        return store


@pytest.fixture
def acct(setup_account, monkeypatch) -> Account:
    return Account(setup_account, monkeypatch)


def _diff(data: dict, suffix: str) -> list[dict]:
    return [d for d in data["differences"] if d["path"].endswith(suffix)]


def test_R12_T1_no_store_is_never_set_up_and_nothing_is_created(acct):
    before = _snapshot(acct.home)
    data = acct.check()
    assert data["state"] == "never_set_up"
    assert data["store"]["state"] == "absent" and data["record"] is None
    assert _snapshot(acct.home) == before


def test_R12_T2_plain_store_needs_a_migration_with_no_blockers(acct):
    acct.plain()
    data = acct.check()
    assert data["state"] == "never_set_up"
    assert data["store"]["migration"] == {"needed": True, "blockers": []}


def test_R12_T3_plain_store_names_a_seeded_blocker(acct):
    store = acct.plain()
    (store / ".import-staging" / "records").mkdir(parents=True)
    (store / ".import-staging" / "records" / "swap-1.json").write_text("{}")
    data = acct.check()
    assert [b["code"] for b in data["store"]["migration"]["blockers"]] == ["import_unsettled"]


def test_R12_T4_after_an_apply_check_is_current(acct):
    acct.setup()
    data = acct.check()
    assert data["state"] == "current" and data["differences"] == []


def test_R12_T5_deleted_file_is_missing(acct):
    acct.setup()
    (acct.agents / "a.md").unlink()
    data = acct.check()
    assert data["state"] == "drifted"
    assert [(d["component"], d["kind"]) for d in _diff(data, "agents/a.md")] == [("claude", "missing")]


def test_R12_T6_edited_file_is_modified(acct):
    acct.setup()
    (acct.shared / "guides/g.md").write_text("edited")
    assert [(d["component"], d["kind"]) for d in _diff(acct.check(), "guides/g.md")] == [("store", "modified")]


def test_R12_T7_payload_change_after_deploy_is_outdated(acct):
    acct.setup()
    (acct.payload / "claude-agents/a.md").write_text("newer\n")
    assert [d["kind"] for d in _diff(acct.check(), "agents/a.md")] == ["outdated"]


def test_R12_T8_payload_file_removed_after_deploy_is_obsolete(acct):
    acct.setup()
    (acct.payload / "cfab/templates/t.md").unlink()
    assert [d["kind"] for d in _diff(acct.check(), "templates/t.md")] == ["obsolete"]


def test_R12_T9_unrecorded_extra_guide_is_obsolete(acct):
    acct.setup()
    (acct.shared / "guides/extra.md").write_text("x")
    assert [d["kind"] for d in _diff(acct.check(), "guides/extra.md")] == ["obsolete"]


def test_R12_T10_deploy_json_with_another_commit_is_modified(acct):
    acct.setup()
    path = acct.shared / "templates/factory/DEPLOY.json"
    data = json.loads(path.read_text())
    data["commit"] = "0000000"
    path.write_text(json.dumps(data))
    assert [d["kind"] for d in _diff(acct.check(), "templates/factory/DEPLOY.json")] == ["modified"]


def test_R12_T11_payload_identity_change_alone_stays_current(acct):
    (acct.payload / "BUILD.json").write_text('{"commit": "c1", "dirty": false}')
    acct.setup()
    (acct.payload / "BUILD.json").write_text('{"commit": "c2", "dirty": false}')
    data = acct.check()
    assert data["state"] == "current"
    assert data["payload"]["commit"] == "c2" and data["record"]["payload"]["commit"] == "c1"


def test_R12_T12_old_style_deploy_is_never_set_up_with_legacy_deploy(acct):
    from cfab_cli.branchlib.layout import ensure_layout, resolve_layout

    ensure_layout(resolve_layout())
    for rel in ("templates/t.md", "guides/g.md"):
        dest = acct.shared / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(acct.payload / "cfab" / rel, dest)
    (acct.shared / "guides/g.md").write_text("older")
    (acct.home / ".cfab-branches" / "main" / ".deploy-manifest.json").write_text('{"artifacts": []}')
    data = acct.check()
    assert data["state"] == "never_set_up" and data["legacy_deploy"] is True
    assert _diff(data, "guides/g.md")


def test_R12_T13_in_flight_runs_are_listed(acct):
    acct.setup()
    run = acct.home / ".cfab" / "factory" / "runs" / "abc"
    run.mkdir(parents=True)
    (run / "run-state.json").write_text(json.dumps({"run_id": "abc", "status": "running",
                                                    "last_heartbeat_at": datetime.now(timezone.utc).isoformat()}))
    assert acct.check()["in_flight_runs"] == ["abc"]


def _lock(acct, pid: int) -> Path:
    lock = acct.home / ".cfab-branches" / ".branch-lock"
    lock.write_text(json.dumps({"pid": pid, "operation": "test", "acquired_at": "now"}))
    return lock


def test_R12_T14_check_answers_while_the_branch_lock_is_held(acct):
    acct.setup()
    _lock(acct, os.getpid())
    assert acct.check()["state"] == "current"


def _dead_pid() -> int:
    proc = subprocess.Popen(["/bin/sh", "-c", "exit 0"])
    proc.wait()
    return proc.pid


def test_R12_T15_check_keeps_a_stale_lock_and_writes_nothing(acct):
    acct.setup()
    _lock(acct, _dead_pid())
    (acct.agents / "a.md").write_text("drift")
    before = _snapshot(acct.home)
    acct.check()
    assert _snapshot(acct.home) == before


def test_R12_T16_unsupported_store_exits_0(acct):
    (acct.home / ".cfab").symlink_to(acct.home / "gone")
    assert acct.check()["store"]["state"] == "unsupported"


def test_R12_T17_would_deploy_follows_codex_presence(acct):
    acct.setup()
    assert acct.check()["components"]["codex"]["would_deploy"] is False
    acct.base.add_stub("codex")
    assert acct.check()["components"]["codex"]["would_deploy"] is True


def test_R12_T18_recorded_status_per_component(acct):
    acct.setup("--components", "store,claude")
    components = acct.check()["components"]
    assert components["store"]["recorded"] == "deployed"
    assert components["claude"]["recorded"] == "deployed"
    assert components["codex"]["recorded"] == "not_selected"


def _checkout(acct) -> Path:
    acct.base.link_tool("git")
    repo = acct.base.tmp_path / "repo"
    shutil.copytree(acct.payload, repo / "deploy")
    for args in (["init", "-q"], ["add", "-A"],
                 ["-c", "user.email=t@e.com", "-c", "user.name=T", "-c", "commit.gpgsign=false", "commit", "-q", "-m", "i"]):
        subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True)
    return repo / "deploy"


def test_R12_T19_other_origin_record_is_checked_against_this_payload(acct):
    checkout = _checkout(acct)
    acct.setup(payload=checkout)
    package = acct.base.tmp_path / "package"
    shutil.copytree(checkout, package)
    (package / "claude-agents/a.md").write_text("package\n")
    data = acct.check(payload=package)
    assert data["record"]["payload"]["origin"] == "checkout" and data["payload"]["origin"] == "package"
    assert data["record"]["payload"]["commit"] and data["payload"]["commit"] is None
    assert data["record"]["payload"]["digest"] != data["payload"]["digest"]
    assert [d["kind"] for d in _diff(data, "agents/a.md")] == ["outdated"]


def test_R12_T20_other_origin_with_identical_files_is_current(acct):
    checkout = _checkout(acct)
    acct.setup(payload=checkout)
    package = acct.base.tmp_path / "package"
    shutil.copytree(checkout, package)
    assert acct.check(payload=package)["state"] == "current"


def test_R12_T21_payload_caches_leave_check_current(acct):
    acct.setup()
    for where in ("cfab/templates/factory/factory_bookkeeping", "codex"):
        (acct.payload / where / "__pycache__").mkdir()
        (acct.payload / where / "__pycache__" / "x.cpython-312.pyc").write_bytes(b"c")
    data = acct.check()
    assert data["state"] == "current" and data["differences"] == []
    assert data["payload"]["digest"] == data["record"]["payload"]["digest"]


def test_R12_T22_frozen_versions_and_caches_are_not_differences(acct):
    acct.setup()
    for rel in ("templates/factory-v1/x.md", "templates/factory/__pycache__/y.pyc"):
        (acct.shared / rel).parent.mkdir(parents=True, exist_ok=True)
        (acct.shared / rel).write_text("k")
    data = acct.check()
    assert data["state"] == "current"
    assert not [d for d in data["differences"] if "factory-v1" in d["path"] or "__pycache__" in d["path"]]


def test_R12_T23_check_covers_the_codex_artifacts(acct, monkeypatch):
    monkeypatch.setenv("CODEX_HOME", str(acct.home / "codex-home"))
    acct.base.add_stub("codex")
    acct.base.add_stub("cfab")
    real = acct.base.real_payload
    acct.setup(payload=real)
    first = acct.check(payload=real)
    assert not [d for d in first["differences"] if d["component"] == "codex"]
    skill = sorted((acct.home / ".agents" / "skills").glob("*/SKILL.md"))[0]
    skill.write_text("edited")
    second = acct.check(payload=real)
    assert second["state"] == "drifted"
    assert str(skill) in [d["path"] for d in second["differences"] if d["component"] == "codex"]


def test_R12_T24_components_narrow_what_check_reports(acct):
    acct.setup()
    (acct.shared / "guides/g.md").write_text("edited")
    data = acct.check("--components", "claude")
    assert not [d for d in data["differences"] if d["component"] == "store"]


def test_R12_T25_record_and_branches_are_reported(acct):
    from cfab_cli.manifest import CLI_VERSION

    acct.setup()
    data = acct.check()
    assert data["record"]["cli_version"] == CLI_VERSION and data["record"]["deployed_at"]
    assert set(data["record"]["payload"]) >= {"origin", "commit", "dirty", "digest"}
    assert data["store"]["active_branch"] == "main" and data["store"]["branches"] == ["main"]


def test_R12_T26_check_is_current_after_an_io_error_and_a_second_apply(acct, monkeypatch):
    from cfab_cli.setup import assets

    real = assets._replace

    def fail(src, dst):
        if "/.claude/agents/" in str(dst):
            raise OSError("disk full")
        real(src, dst)

    monkeypatch.setattr(assets, "_replace", fail)
    assert _invoke(["setup", "--payload", str(acct.payload)]).exit_code == 2
    monkeypatch.setattr(assets, "_replace", real)
    acct.setup()
    assert acct.check()["state"] == "current"


def test_R12_T27_drift_is_reported_then_repaired(acct):
    acct.setup()
    (acct.agents / "a.md").write_text("edited")
    (acct.agents / "b.md").unlink()
    before = _snapshot(acct.home)
    first = acct.check()
    assert first["state"] == "drifted"
    assert [d["kind"] for d in _diff(first, "agents/a.md")] == ["modified"]
    assert [d["kind"] for d in _diff(first, "agents/b.md")] == ["missing"]
    assert _snapshot(acct.home) == before
    acct.setup()
    for name in ("a.md", "b.md"):
        assert (acct.agents / name).read_bytes() == (acct.payload / "claude-agents" / name).read_bytes()
    assert acct.check()["state"] == "current"


def test_R12_T28_second_apply_writes_nothing(acct):
    acct.setup()
    before = _snapshot(acct.home)
    post = acct.setup()
    assert post["statuses"]["record"] == "unchanged"
    assert _snapshot(acct.home) == before


def test_R12_T29_check_opens_no_network_connection(acct, monkeypatch):
    acct.setup()

    def refuse(*args, **kwargs):
        raise OSError("network disabled")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    assert acct.check()["state"] == "current"


@pytest.mark.parametrize("body", ['["main"]', '{"branches": null}', '{"branches": ["main"]}'])
def test_R12_T31_wrong_shape_registry_is_unsupported_and_check_still_exits_0(acct, body):
    acct.setup()
    (acct.home / ".cfab-branches" / "metadata.json").write_text(body, encoding="utf-8")
    data = acct.check()
    assert data["store"]["state"] == "unsupported"
    assert data["store"]["active_branch"] is None and data["store"]["branches"] is None


def test_R12_T32_a_failing_codex_check_is_a_difference_not_current(acct):
    (acct.payload / "codex/deploy.py").write_text(
        "def run(args):\n"
        "    if args.check:\n"
        "        raise ValueError('Unmanaged file already exists: /x')\n"
        "    return 0\n")
    acct.base.add_stub("codex")
    acct.setup("--components", "store,claude,codex")
    data = acct.check()
    found = [d for d in data["differences"] if d["component"] == "codex"]
    assert data["state"] == "drifted"
    assert found and found[0]["kind"] == "unchecked" and "Unmanaged file" in found[0]["reason"]


def test_R12_T33_codex_arrived_since_the_last_apply_lists_the_pending_adapter_writes(acct, monkeypatch):
    monkeypatch.setenv("CODEX_HOME", str(acct.home / "codex-home"))
    real = acct.base.real_payload
    acct.setup(payload=real)
    assert acct.check(payload=real)["state"] == "current"
    acct.base.add_stub("codex")
    acct.base.add_stub("cfab")
    data = acct.check(payload=real)
    pending = [d for d in data["differences"] if d["component"] == "codex"]
    assert data["state"] == "drifted"
    assert pending and all(d["kind"] == "missing" for d in pending)
    assert any("/.agents/skills/" in d["path"] for d in pending)


def test_R12_T34_a_missing_deploy_json_is_a_missing_difference(edge_env):
    env = edge_env
    engine = setup_engine()
    engine.apply(env.payload, explicit=True)
    deploy = env.home / ".cfab-branches" / "_shared" / "templates/factory/DEPLOY.json"
    deploy.unlink()
    data = engine.check(env.payload, explicit=True)
    assert {"component": "store", "path": str(deploy), "kind": "missing"} in data["differences"]


def test_R12_T35_codex_skipped_for_python_3_10_leaves_check_current(acct, monkeypatch):
    from cfab_cli.setup import codex

    acct.base.add_stub("codex")
    monkeypatch.setattr(codex, "sys", type("FakeSys", (), {"version_info": (3, 10, 12)}))
    acct.setup()
    data = acct.check()
    assert data["state"] == "current" and data["differences"] == []
