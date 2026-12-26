"""The codex component: the bridge to the Codex adapter, and the adapter's skip flag."""

from __future__ import annotations

import argparse
import contextlib
import importlib.util
import io
import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from tests.conftest import REPO_DEPLOY_DIR

ADAPTER = REPO_DEPLOY_DIR / "codex" / "deploy.py"


@pytest.fixture
def account(setup_account, monkeypatch):
    """A stub account whose store holds the shared factory assets the adapter requires."""
    from cfab_cli.branchlib.layout import ensure_layout
    from cfab_cli.setup import assets, payload

    monkeypatch.setenv("CODEX_HOME", str(setup_account.home / "codex-home"))
    ensure_layout(setup_account.roots().layout)
    roots = setup_account.roots()
    plan = assets.plan_store(roots, REPO_DEPLOY_DIR, list(payload.enumerate_files(REPO_DEPLOY_DIR)),
                             payload.identity(REPO_DEPLOY_DIR), {})
    assets.execute(roots, plan.actions)
    return setup_account


def _bridge():
    from cfab_cli.setup import codex

    return codex


def _payload_with_adapter(account, source: str) -> Path:
    root = account.small_payload("adapter-payload")
    (root / "codex" / "deploy.py").write_text(textwrap.dedent(source))
    return root


def test_R9_T1_codex_present_deploys_skills_agents_and_the_instruction_block(account):
    account.add_stub("codex")
    account.add_stub("cfab")
    roots = account.roots()
    result = _bridge().run_adapter(roots, REPO_DEPLOY_DIR, "deploy")
    assert result["status"] == "deployed", result
    skills = roots.home / ".agents" / "skills"
    assert any((d / "SKILL.md").is_file() for d in skills.iterdir())
    assert (roots.codex_home / "agents").is_dir()
    assert "BEGIN CFAB CODEX" in (roots.codex_home / "AGENTS.md").read_text()


def test_R9_T2_codex_absent_is_skipped_and_writes_nothing(account):
    roots = account.roots()
    result = _bridge().run_adapter(roots, REPO_DEPLOY_DIR, "deploy")
    assert result["status"] == "skipped"
    assert result["reason"] == "codex not found on PATH"
    assert not (roots.home / ".agents").exists()
    assert not roots.codex_home.exists()


def test_R9_T3_bridge_writes_nothing_to_stdout(account, capsys):
    account.add_stub("codex")
    account.add_stub("cfab")
    result = _bridge().run_adapter(account.roots(), REPO_DEPLOY_DIR, "deploy")
    out, _ = capsys.readouterr()
    assert out == ""
    assert "Codex terminal deployment complete" in result["output"]


def test_R9_T4_no_version_command_is_run(account):
    account.add_stub("codex")
    account.add_stub("cfab")
    _bridge().run_adapter(account.roots(), REPO_DEPLOY_DIR, "deploy")
    assert "--version" not in account.stub_log("codex")
    assert "--version" not in account.stub_log("cfab")


def test_R9_T5_without_tomllib_the_component_is_skipped_naming_3_11(account, monkeypatch):
    account.add_stub("codex")
    monkeypatch.setitem(sys.modules, "tomllib", None)
    result = _bridge().run_adapter(account.roots(), REPO_DEPLOY_DIR, "deploy")
    assert result["status"] == "skipped"
    assert "3.11" in result["reason"]


def test_R9_T6_value_error_is_skipped_with_cause_and_captured_text(account):
    account.add_stub("codex")
    root = _payload_with_adapter(account, """
        def run(args):
            print("rendering x")
            raise ValueError("bad template")
    """)
    result = _bridge().run_adapter(account.roots(), root, "deploy")
    assert result["status"] == "skipped"
    assert "bad template" in result["reason"] and "rendering x" in result["reason"]
    assert any("rendering x" in w for w in result["warnings"])


@pytest.mark.parametrize("raise_expr, needle", [
    ('OSError("disk full")', "disk full"),
    ('subprocess.CalledProcessError(1, "git")', "git"),
])
def test_R9_T7_os_and_subprocess_errors_are_handled_the_same_way(account, raise_expr, needle):
    account.add_stub("codex")
    root = _payload_with_adapter(account, f"""
        import subprocess

        def run(args):
            raise {raise_expr}
    """)
    result = _bridge().run_adapter(account.roots(), root, "deploy")
    assert result["status"] == "skipped"
    assert needle in result["reason"]


def test_R9_T8_payload_without_an_adapter_is_skipped_with_a_reason(account):
    account.add_stub("codex")
    root = account.small_payload("no-adapter")
    (root / "codex" / "deploy.py").unlink()
    result = _bridge().run_adapter(account.roots(), root, "deploy")
    assert result["status"] == "skipped"
    assert "codex/deploy.py" in result["reason"]


def test_R9_T9_adapter_is_loaded_from_the_payload_in_use(account):
    account.add_stub("codex")
    root = _payload_with_adapter(account, """
        def run(args):
            target = args.codex_home / "marker-from-copy"
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text("x")
            return 0
    """)
    roots = account.roots()
    _bridge().run_adapter(roots, root, "deploy")
    assert (roots.codex_home / "marker-from-copy").exists()


def test_R9_T10_adapter_check_drift_is_reported_naming_the_artifact(account):
    account.add_stub("codex")
    account.add_stub("cfab")
    roots = account.roots()
    bridge = _bridge()
    bridge.run_adapter(roots, REPO_DEPLOY_DIR, "deploy")
    skill = sorted((roots.home / ".agents" / "skills").glob("*/SKILL.md"))[0]
    skill.write_text("edited")
    result = bridge.run_adapter(roots, REPO_DEPLOY_DIR, "check")
    assert result["status"] == "drifted"
    assert str(skill) in [c["path"] for c in result["changes"]]


def test_R9_T11_bridge_passes_yes_home_codex_home_and_the_skip_flag(account, tmp_path):
    account.add_stub("codex")
    record = tmp_path / "args.json"
    root = _payload_with_adapter(account, f"""
        import json

        def run(args):
            with open({str(record)!r}, "w") as fh:
                json.dump({{"yes": args.yes, "home": str(args.home), "codex_home": str(args.codex_home),
                           "skip": args.skip_prerequisite_commands}}, fh)
            return 0
    """)
    roots = account.roots()
    _bridge().run_adapter(roots, root, "deploy")
    seen = json.loads(record.read_text())
    assert seen == {"yes": True, "home": str(roots.home), "codex_home": str(roots.codex_home), "skip": True}


def _load_adapter():
    spec = importlib.util.spec_from_file_location("adapter_under_test", str(ADAPTER))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_R9_T12_skip_flag_still_requires_the_shared_factory_assets(setup_account, monkeypatch):
    codex_home = setup_account.home / "codex-home"
    monkeypatch.setenv("CODEX_HOME", str(codex_home))
    module = _load_adapter()
    args = argparse.Namespace(check=False, uninstall=False, dry_run=False, yes=True, home=setup_account.home,
                              codex_home=codex_home, skip_prerequisite_commands=True)
    with contextlib.redirect_stdout(io.StringIO()):
        with pytest.raises(ValueError):
            module.run(args)
    assert not codex_home.exists()


def test_R9_T13_entry_point_without_the_flag_runs_both_version_commands(account):
    account.add_stub("codex", body='echo "codex 1.0"')
    account.add_stub("cfab", body='echo "cfab 0.1.0"')
    env = {"PATH": str(account.stubs), "HOME": str(account.home),
           "CODEX_HOME": os.environ["CODEX_HOME"], "PYTHONUSERBASE": os.environ.get("PYTHONUSERBASE", "")}
    proc = subprocess.run([sys.executable, str(ADAPTER), "--yes"], env=env, capture_output=True, text=True,
                          timeout=120)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "--version" in account.stub_log("cfab")
    assert "--version" in account.stub_log("codex")


def test_R9_T14_codex_deploy_never_writes_the_codex_factory_config(account):
    account.add_stub("codex")
    account.add_stub("cfab")
    roots = account.roots()
    bridge = _bridge()
    bridge.run_adapter(roots, REPO_DEPLOY_DIR, "deploy")
    bridge.run_adapter(roots, REPO_DEPLOY_DIR, "deploy")
    assert (roots.codex_home / "agents").is_dir()
    assert not (roots.codex_home / "cfab" / "factory-config.json").exists()


def test_R9_T15_any_other_adapter_exception_is_a_skipped_failure(account):
    account.add_stub("codex")
    root = _payload_with_adapter(account, """
        def run(args):
            print("  reading the manifest")
            raise AttributeError("'list' object has no attribute 'get'")
    """)
    result = _bridge().run_adapter(account.roots(), root, "deploy")
    assert result["status"] == "skipped"
    assert "has no attribute 'get'" in result["reason"] and "reading the manifest" in result["reason"]
    assert result["warnings"] == [result["reason"]]


def test_R9_T16_a_return_code_other_than_0_or_3_is_a_failure_with_the_captured_text(account):
    account.add_stub("codex")
    root = _payload_with_adapter(account, """
        def run(args):
            print("  WRITE  /nowhere/x")
            print("  ERROR: half done")
            return 1
    """)
    result = _bridge().run_adapter(account.roots(), root, "deploy")
    assert result["status"] == "skipped" and result["changes"] == []
    assert "returned 1" in result["reason"] and "half done" in result["reason"]


def test_R9_T17_uninstall_runs_without_codex_on_path(account):
    root = _payload_with_adapter(account, """
        def run(args):
            print("  REMOVE /nowhere/x" if args.uninstall else "  WRITE  /nowhere/x")
            return 0
    """)
    bridge = _bridge()
    assert bridge.run_adapter(account.roots(), root, "deploy")["status"] == "skipped"
    for mode in ("uninstall", "uninstall_dry_run"):
        result = bridge.run_adapter(account.roots(), root, mode)
        assert result["status"] == "deployed" and result["changes"] == [{"op": "remove", "path": "/nowhere/x"}]


def test_R9_T18_skip_flag_still_requires_codex_on_path_but_not_cfab(setup_account, monkeypatch):
    module = _load_adapter()
    with pytest.raises(ValueError, match="codex is required on PATH"):
        module.prerequisite(setup_account.home, run_commands=False)
    setup_account.add_stub("codex")
    with pytest.raises(ValueError, match="Missing shared terminal asset"):
        module.prerequisite(setup_account.home, run_commands=False)
    assert setup_account.stub_log("codex") == ""


def test_R9_T19_adapter_reads_the_store_setup_resolved(account, monkeypatch):
    account.add_stub("codex")
    monkeypatch.setenv("CFAB_DIR", "")
    root = _payload_with_adapter(account, """
        import os
        def run(args):
            print("  store " + os.environ["CFAB_DIR"])
            return 0
    """)
    result = _bridge().run_adapter(account.roots(), root, "check")
    assert f"store {account.home / '.cfab'}" in result["output"]
    assert os.environ["CFAB_DIR"] == ""


def test_R9_T20_codex_on_python_3_10_is_skipped(edge_env, monkeypatch):
    env = edge_env
    from cfab_cli.setup import codex

    env.add_stub("codex")
    monkeypatch.setattr(sys, "version_info", (3, 10, 0))
    result = codex.run_adapter(env.roots(), env.payload, codex.DEPLOY)
    assert result["status"] == "skipped" and "3.11" in result["reason"]


def test_R9_T21_codex_adapter_with_another_import_error_is_a_failure(edge_env):
    env = edge_env
    from cfab_cli.setup import codex

    env.add_stub("codex")
    (env.payload / "codex/deploy.py").write_text("import a_module_that_is_not_there\n")
    result = codex.run_adapter(env.roots(), env.payload, codex.DEPLOY)
    assert result["status"] == "skipped" and "a_module_that_is_not_there" in result["reason"]


def test_R9_T22_setup_deploys_codex_with_cfab_off_path(account):
    account.add_stub("codex")
    result = _bridge().run_adapter(account.roots(), REPO_DEPLOY_DIR, "deploy")
    assert result["status"] == "deployed", result["reason"]
