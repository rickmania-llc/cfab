"""The ``cfab setup`` verb: options, envelopes, exit codes and the root callback's exemptions."""

from __future__ import annotations

import ast
import json
import os
import socket
import sys
import time
from pathlib import Path

import pytest
from click.testing import CliRunner

CLI_ROOT = Path(__file__).resolve().parents[1]
SIBLING_EXEMPT = {"list", "show", "context", "project", "search", "validate", "doctor", "store", "config",
                  "branch", "run", "export", "import", "model", "sessions"}


def _invoke(args, obj=None):
    from cfab_cli.cli import cli

    result = CliRunner().invoke(cli, args, obj=obj if obj is not None else {})
    return result


def _envelope(result) -> dict:
    return json.loads(result.stdout)


def _snapshot(root: Path) -> dict:
    return {str(p): (p.lstat().st_mtime_ns, p.read_bytes() if p.is_file() and not p.is_symlink() else None)
            for p in sorted(root.rglob("*"))} if root.exists() else {}


@pytest.fixture
def account(setup_account, monkeypatch):
    import cfab_cli.branchlib.layout as layout

    monkeypatch.setattr(layout, "LOCK_WAIT_SECONDS", 0.3)
    setup_account.payload = setup_account.small_payload()
    return setup_account


def _setup(account, *extra):
    return _invoke(["setup", "--payload", str(account.payload), *extra])


def test_R11_T1_setup_is_registered_and_exempt(setup_account):
    import cfab_cli.cli as cli_mod

    assert "setup" in cli_mod.cli.commands
    assert cli_mod.is_gated("setup") is False
    assert cli_mod.GATE_EXEMPT_VERBS == SIBLING_EXEMPT | {"setup"}


def test_R11_T2_store_gate_test_exempt_matches(setup_account):
    import cfab_cli.cli as cli_mod
    from tests.test_bundle_r14_store_gate import EXEMPT

    assert "setup" in EXEMPT
    assert EXEMPT == cli_mod.GATE_EXEMPT_VERBS
    assert {v for v in cli_mod.cli.commands if cli_mod.is_gated(v)} == set(cli_mod.cli.commands) - EXEMPT


def test_R11_T3_apply_with_no_store_exits_0_with_post_cascade(account):
    result = _setup(account, "--components", "store,claude")
    assert result.exit_code == 0, result.output
    data = _envelope(result)
    assert data["ok"] is True and data["verb"] == "setup"
    assert data["post_cascade"]["statuses"]["store"] == "created"


def test_R11_T4_apply_envelope_carries_every_field(account):
    post = _envelope(_setup(account, "--components", "store,claude"))["post_cascade"]
    assert set(post["statuses"]) == {"store", "claude", "codex", "agy", "sessions", "record"}
    for key in ("state_before", "written", "removed", "unchanged", "backups", "skipped", "warnings",
                "prerequisites", "payload"):
        assert key in post, key
    for key in ("written", "removed", "unchanged"):
        assert isinstance(post[key], int)
    agents = account.home / ".claude" / "agents"
    assert {str(agents / "a.md"), str(agents / "b.md")} <= set(post["files_touched"])


def test_R11_T5_dry_run_exits_0_with_a_data_envelope(account):
    before = _snapshot(account.home)
    result = _setup(account, "--dry-run")
    assert result.exit_code == 0
    data = _envelope(result)
    assert data["ok"] is True and "data" in data and data["data"]["actions"]
    assert _snapshot(account.home) == before


def test_R11_T6_refusal_is_precondition_error_exit_1(account):
    (account.home / ".cfab").write_text("x")
    result = _setup(account)
    assert result.exit_code == 1
    error = _envelope(result)["error"]
    assert error["code"] == "PRECONDITION_ERROR"
    assert error["details"]["store_state"] == "unsupported"


def test_R11_T7_dry_run_that_would_be_refused_exits_0_with_the_refusal(account, monkeypatch):
    import cfab_cli.branchlib.mcp_notify as mcp_notify

    (account.home / ".cfab" / "knowledge").mkdir(parents=True)
    monkeypatch.setattr(mcp_notify, "find_mcp_processes", lambda: [{"pid": 4242, "cmdline": "cfab-mcp"}])
    result = _setup(account, "--dry-run")
    assert result.exit_code == 0
    codes = [b["code"] for b in _envelope(result)["data"]["refusal"]["details"]["blockers"]]
    assert codes == ["legacy_server_running"]


def test_R11_T8_unknown_component_is_a_validation_error(account):
    result = _setup(account, "--components", "nope")
    assert result.exit_code == 1
    error = _envelope(result)["error"]
    assert error["code"] == "VALIDATION_ERROR" and "nope" in error["message"]
    assert list(account.home.iterdir()) == []


def test_R11_T9_empty_component_list_is_a_validation_error(account):
    result = _setup(account, "--components", "")
    assert result.exit_code == 1
    assert _envelope(result)["error"]["code"] == "VALIDATION_ERROR"


def test_R11_T10_claude_without_store_on_absent_is_a_precondition_error(account):
    result = _setup(account, "--components", "claude")
    assert result.exit_code == 1
    assert _envelope(result)["error"]["code"] == "PRECONDITION_ERROR"
    assert not (account.home / ".claude").exists()
    assert not os.path.lexists(account.home / ".cfab")


def test_R11_T11_missing_payload_directory_is_a_validation_error_not_usage(account, tmp_path):
    result = _invoke(["setup", "--payload", str(tmp_path / "nowhere")])
    assert result.exit_code == 1
    assert _envelope(result)["error"]["code"] == "VALIDATION_ERROR"


def test_R11_T12_invalid_payload_directory_is_a_validation_error(account, tmp_path):
    broken = tmp_path / "broken"
    (broken / "claude-skills").mkdir(parents=True)
    result = _invoke(["setup", "--payload", str(broken)])
    assert result.exit_code == 1
    assert _envelope(result)["error"]["code"] == "VALIDATION_ERROR"
    assert not os.path.lexists(account.home / ".cfab")


def test_R11_T13_present_prerequisites_are_reported_with_their_paths(account):
    paths = {n: account.add_stub(n) for n in ("claude", "codex", "git", "python3")}
    prereqs = _envelope(_setup(account, "--components", "store,claude"))["post_cascade"]["prerequisites"]
    for name, path in paths.items():
        assert prereqs[name]["present"] is True and prereqs[name]["path"] == str(path)


def test_R11_T14_missing_prerequisites_exit_0_and_are_named(account):
    result = _invoke(["setup", "--payload", str(account.real_payload)])
    assert result.exit_code == 0, result.output
    post = _envelope(result)["post_cascade"]
    for name in ("claude", "codex", "git", "python3"):
        assert post["prerequisites"][name]["present"] is False
    assert any("Codex adapter" in s for s in post["skipped"])
    assert any("payload commit" in s for s in post["skipped"])
    for name in ("claude", "codex", "git", "python3"):
        assert name in result.stderr


def test_R11_T15_without_claude_files_are_placed_for_later(account):
    post = _envelope(_setup(account, "--components", "store,claude"))["post_cascade"]
    assert (account.home / ".claude" / "agents" / "a.md").exists()
    assert any("when Claude Code arrives" in n for n in post["notes"])


def test_R11_T16_without_python3_the_bookkeeping_note_is_given_and_nothing_skipped(account):
    post = _envelope(_setup(account))["post_cascade"]
    assert post["prerequisites"]["python3"]["present"] is False
    assert any("bookkeeping" in n and "python3" in n for n in post["notes"])
    assert not any("python3" in s for s in post["skipped"])


def test_R11_T17_without_codex_the_default_skips_the_adapter(account):
    post = _envelope(_setup(account))["post_cascade"]
    assert post["statuses"]["codex"] == "skipped"
    assert any("Codex adapter" in s for s in post["skipped"])
    assert not (account.home / ".agents").exists()


@pytest.fixture
def with_codex(account, monkeypatch):
    account.add_stub("codex")
    account.add_stub("cfab")
    monkeypatch.setenv("CODEX_HOME", str(account.home / "codex-home"))
    return account


def test_R11_T18_with_codex_the_default_deploys_the_adapter(with_codex):
    result = _invoke(["setup", "--payload", str(with_codex.real_payload)])
    assert result.exit_code == 0, result.output
    assert _envelope(result)["post_cascade"]["statuses"]["codex"] == "deployed"


def test_R11_T19_adapter_lines_never_reach_stdout(with_codex):
    result = _invoke(["setup", "--payload", str(with_codex.real_payload)])
    json.loads(result.stdout)
    assert "Codex terminal deployment complete" not in result.stdout
    assert "WRITE " not in result.stdout


def test_R11_T20_held_branch_lock_is_lock_timeout_exit_4(account):
    assert _setup(account).exit_code == 0
    lock = account.home / ".cfab-branches" / ".branch-lock"
    lock.write_text(json.dumps({"pid": os.getpid(), "operation": "test", "acquired_at": "now"}))
    started = time.monotonic()
    result = _setup(account)
    assert time.monotonic() - started < 3
    assert result.exit_code == 4
    assert _envelope(result)["error"]["code"] == "LOCK_TIMEOUT"


def _fail_agent_writes(monkeypatch):
    from cfab_cli.setup import assets

    real = assets._replace

    def fail(src, dst):
        if "/.claude/agents/" in str(dst):
            raise OSError("disk full")
        real(src, dst)

    monkeypatch.setattr(assets, "_replace", fail)
    return real


def test_R11_T21_file_system_failure_is_io_error_naming_what_was_done(account, monkeypatch):
    _fail_agent_writes(monkeypatch)
    result = _setup(account)
    assert result.exit_code == 2
    error = _envelope(result)["error"]
    assert error["code"] == "IO_ERROR"
    assert any("store layout" in d for d in error["details"]["done"])


def test_R11_T22_second_apply_after_io_error_completes(account, monkeypatch):
    from cfab_cli.setup import assets

    real = _fail_agent_writes(monkeypatch)
    assert _setup(account).exit_code == 2
    monkeypatch.setattr(assets, "_replace", real)
    assert _setup(account).exit_code == 0
    assert sorted(p.name for p in (account.home / ".claude" / "agents").iterdir()) == ["a.md", "b.md"]


@pytest.fixture
def recorders(monkeypatch):
    import cfab_cli.cli as cli_mod

    calls = {"_recover_swaps": 0, "_startup_replay": 0, "_ensure_paths_migrated": 0}
    for name in calls:
        def record(*args, _name=name, **kwargs):
            calls[_name] += 1
            return False
        monkeypatch.setattr(cli_mod, name, record)
    return calls


def test_R11_T23_root_callback_skips_its_store_work_for_setup(account, recorders):
    assert _setup(account).exit_code == 0
    assert recorders == {"_recover_swaps": 0, "_startup_replay": 0, "_ensure_paths_migrated": 0}


def test_R11_T24_other_verbs_still_run_the_startup_steps(setup_account, recorders, tmp_path):
    store = tmp_path / "store"
    store.mkdir()
    result = _invoke(["list", "epics"], obj={"cfab_dir": store})
    assert result.exit_code == 0, result.output
    assert recorders == {"_recover_swaps": 1, "_startup_replay": 1, "_ensure_paths_migrated": 1}


def test_R11_T25_stdout_is_one_envelope_and_the_summary_is_on_stderr(account, monkeypatch, tmp_path):
    results = [_setup(account, "--components", "store,claude")]
    assert "store: created" in results[0].stderr and "write" in results[0].stderr
    results.append(_setup(account, "--dry-run"))
    results.append(_setup(account, "--components", "nope"))
    blocked = tmp_path / "blocked-home"
    blocked.mkdir()
    monkeypatch.setenv("HOME", str(blocked))
    (blocked / ".cfab").write_text("x")
    results.append(_setup(account))
    monkeypatch.setenv("HOME", str(account.home))
    _fail_agent_writes(monkeypatch)
    (account.home / ".claude" / "agents" / "a.md").write_text("edited")
    results.append(_setup(account))
    for result in results:
        decoder = json.JSONDecoder()
        obj, end = decoder.raw_decode(result.stdout)
        assert isinstance(obj, dict)
        assert result.stdout[end:].strip() == ""


def test_R11_T26_apply_completes_with_every_socket_connection_failing(account, monkeypatch):
    def refuse(*args, **kwargs):
        raise OSError("network disabled")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    assert _setup(account).exit_code == 0


NETWORK = {"socket", "ssl", "http", "urllib", "ftplib", "smtplib", "requests", "httpx", "urllib3"}


def test_R11_T27_no_setup_module_imports_a_network_module():
    sources = [CLI_ROOT / "cfab_cli" / "setup" / f"{n}.py"
               for n in ("roots", "payload", "assets", "codex", "record", "engine")]
    sources.append(CLI_ROOT / "cfab_cli" / "verbs" / "setup.py")
    for source in sources:
        tree = ast.parse(source.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            names = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
                names = [node.module]
            for name in names:
                assert name.split(".")[0] not in NETWORK, (source.name, name)


def test_R11_T28_real_library_lists_creates_and_switches_after_setup(account):
    assert _setup(account, "--components", "store").exit_code == 0
    from cfab_cli.branchlib import operations

    assert [b["name"] for b in operations.list_branches()] == ["main"]
    assert operations.get_current_branch() == "main"
    operations.create_branch("dev")
    operations.switch_branch("dev")
    assert operations.get_current_branch() == "dev"


@pytest.fixture
def vault(account, tmp_path, monkeypatch):
    store = tmp_path / "t" / "vault" / "store"
    store.parent.mkdir(parents=True)
    monkeypatch.setenv("CFAB_DIR", str(store))
    return store


def test_R11_T29_store_outside_home_gets_its_layout_beside_it(account, vault):
    assert _setup(account, "--components", "store").exit_code == 0
    assert vault.is_symlink()
    assert vault.resolve() == (vault.parent / "store-branches" / "main").resolve()
    assert not os.path.lexists(account.home / ".cfab")
    assert not (account.home / ".cfab-branches").exists()


def test_R11_T30_library_paths_agree_with_the_layout(account, vault):
    assert _setup(account, "--components", "store").exit_code == 0
    for name in list(sys.modules):
        if name.startswith("cfab_cli.branchlib"):
            del sys.modules[name]
    import cfab_cli.branchlib.config as config

    assert config.BRANCHES_ROOT == vault.parent / "store-branches"
    assert config.METADATA_FILE == vault.parent / "store-branches" / "metadata.json"


def test_R11_T31_without_setup_account_only_temporary_roots_are_planned(tmp_path, monkeypatch):
    for name in list(sys.modules):
        if name.startswith("cfab_cli"):
            monkeypatch.delitem(sys.modules, name)
    import cfab_cli.branchlib.mcp_notify as mcp_notify

    monkeypatch.setattr(mcp_notify, "find_mcp_processes", lambda: [])
    result = _invoke(["setup", "--dry-run"])
    assert result.exit_code == 0, result.output
    data = _envelope(result)["data"]
    assert data["files_touched"]
    for path in data["files_touched"] + [a["path"] for a in data["actions"]]:
        assert Path(path).is_relative_to(tmp_path), path


def test_R11_T32_a_cfab_dir_in_the_click_context_is_ignored(account, tmp_path):
    other = tmp_path / "t" / "other"
    result = _invoke(["setup", "--payload", str(account.payload), "--components", "store"],
                     obj={"cfab_dir": other, "human": False})
    assert result.exit_code == 0, result.output
    assert (account.home / ".cfab").is_symlink()
    assert not other.exists()


def test_R11_T33_an_unexpected_failure_is_an_io_error_envelope(edge_env, monkeypatch):
    env = edge_env
    from cfab_cli.cli import cli
    from cfab_cli.setup import engine

    def boom(*args, **kwargs):
        raise RuntimeError("unexpected")

    monkeypatch.setattr(engine, "apply", boom)
    result = CliRunner().invoke(cli, ["setup", "--payload", str(env.payload)], obj={})
    assert result.exit_code == 2
    assert json.loads(result.stdout)["error"]["code"] == "IO_ERROR"
