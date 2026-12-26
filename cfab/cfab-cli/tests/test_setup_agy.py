"""The agy component: bridge to the Antigravity plugin adapter and cfab setup integration."""

from __future__ import annotations

import json
import textwrap
from pathlib import Path

import pytest
from click.testing import CliRunner

from tests.conftest import REPO_DEPLOY_DIR


@pytest.fixture
def account(setup_account, monkeypatch):
    """A stub account whose store holds the shared factory assets the adapter requires."""
    from cfab_cli.branchlib.layout import ensure_layout
    from cfab_cli.setup import assets, payload

    monkeypatch.setenv("GEMINI_CONFIG_DIR", str(setup_account.home / "gemini-config"))
    ensure_layout(setup_account.roots().layout)
    roots = setup_account.roots()
    plan = assets.plan_store(
        roots,
        REPO_DEPLOY_DIR,
        list(payload.enumerate_files(REPO_DEPLOY_DIR)),
        payload.identity(REPO_DEPLOY_DIR),
        {},
    )
    assets.execute(roots, plan.actions)
    return setup_account


def _bridge():
    from cfab_cli.setup import agy

    return agy


def _invoke_setup(*args):
    from cfab_cli.cli import cli

    return CliRunner().invoke(cli, ["setup", *args], obj={})


def test_agy_present_deploys_plugin_skills_agents_and_rules(account):
    account.add_stub("agy")
    account.add_stub("cfab")
    roots = account.roots()
    result = _bridge().run_adapter(roots, REPO_DEPLOY_DIR, "deploy")
    assert result["status"] == "deployed", result
    plugin_dir = roots.gemini_config / "plugins" / "cfab"
    assert (plugin_dir / "plugin.json").is_file()
    assert (plugin_dir / "rules" / "AGENTS.md").is_file()
    assert (plugin_dir / "skills" / "cfab-index" / "SKILL.md").is_file()
    assert (plugin_dir / "agents" / "factory-qc.md").is_file()
    assert "--version" not in account.stub_log("agy")


def test_agy_absent_is_skipped_and_writes_nothing(account):
    roots = account.roots()
    result = _bridge().run_adapter(roots, REPO_DEPLOY_DIR, "deploy")
    assert result["status"] == "skipped"
    assert result["reason"] == "agy not found on PATH"
    assert not roots.gemini_config.exists()


def test_bridge_writes_nothing_to_stdout(account, capsys):
    account.add_stub("agy")
    result = _bridge().run_adapter(account.roots(), REPO_DEPLOY_DIR, "deploy")
    out, _ = capsys.readouterr()
    assert out == ""
    assert "Antigravity plugin deployment complete" in result["output"]


def test_adapter_exception_is_reported_as_skipped_with_warning(account):
    account.add_stub("agy")
    root = account.small_payload("bad-agy-payload")
    (root / "agy" / "deploy.py").write_text(
        textwrap.dedent(
            """
            def run(args):
                print("rendering plugin")
                raise ValueError("broken template")
            """
        ),
        encoding="utf-8",
    )
    result = _bridge().run_adapter(account.roots(), root, "deploy")
    assert result["status"] == "skipped"
    assert "broken template" in result["reason"]
    assert any("rendering plugin" in w for w in result["warnings"])


def test_cli_setup_auto_deploys_checks_and_removes_agy(setup_account, monkeypatch):
    monkeypatch.setenv("GEMINI_CONFIG_DIR", str(setup_account.home / "gemini-config"))
    setup_account.add_stub("agy")

    apply_res = _invoke_setup("--payload", str(REPO_DEPLOY_DIR))
    assert apply_res.exit_code == 0, apply_res.output
    post = json.loads(apply_res.stdout)["post_cascade"]
    assert post["statuses"]["agy"] == "deployed"
    plugin_json = setup_account.home / "gemini-config" / "plugins" / "cfab" / "plugin.json"
    assert plugin_json.is_file()

    check_res = _invoke_setup("--check", "--payload", str(REPO_DEPLOY_DIR))
    assert check_res.exit_code == 0, check_res.output
    assert json.loads(check_res.stdout)["data"]["state"] == "current"

    # Drift detection
    rules = setup_account.home / "gemini-config" / "plugins" / "cfab" / "rules" / "AGENTS.md"
    rules.write_text("# modified\n", encoding="utf-8")
    drifted = _invoke_setup("--check", "--payload", str(REPO_DEPLOY_DIR))
    assert drifted.exit_code == 0
    drift_data = json.loads(drifted.stdout)["data"]
    assert drift_data["state"] == "drifted"
    assert any(d["component"] == "agy" for d in drift_data["differences"])

    # Restore clean state then uninstall agy only
    _invoke_setup("--payload", str(REPO_DEPLOY_DIR), "--components", "agy")
    rm_res = _invoke_setup("--remove", "--payload", str(REPO_DEPLOY_DIR), "--components", "agy")
    assert rm_res.exit_code == 0, rm_res.output
    assert json.loads(rm_res.stdout)["post_cascade"]["statuses"]["agy"] == "removed"
    assert not plugin_json.exists()
