"""The gateway contract of the index engine's commands and the reserved names."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.bundle_support import set_lock_timeout, tree_without_locks
from tests.index_engine_support import (
    Held,
    cli_process,
    fixture_repo,
    make_repo,
    ok,
    orient,
    register,
    run_cli,
)

COMPONENTS = '[{"name": "api", "type": "service", "technology": "python", "description": "HTTP API"}]'


@pytest.fixture
def home(tmp_path) -> Path:
    return tmp_path / "account-home"


def one_object(text: str) -> dict:
    decoder = json.JSONDecoder()
    obj, end = decoder.raw_decode(text)
    assert isinstance(obj, dict)
    assert text[end:].strip() == ""
    return obj


def raw(cfab_dir, *args, input=None):
    from click.testing import CliRunner

    from cfab_cli.cli import cli

    result = CliRunner().invoke(cli, [str(a) for a in args], obj={"cfab_dir": cfab_dir}, input=input)
    return result.exit_code, result.stdout


def test_R15_T1_write_verbs_emit_one_post_cascade_object(cfab_dir, home, tmp_path):
    repo = home / "demo"
    make_repo(repo, {"README.md": "x"})
    o, t = tmp_path / "o.md", tmp_path / "t.md"
    o.write_text("Overview")
    t.write_text("Stack")
    calls = [
        ("register-project", ["register-project", repo], None),
        ("index configure", ["index", "configure", "demo", "--max-dirs", "3"], None),
        ("index orient", ["index", "orient", "demo"], "orientation"),
        ("index write-node", ["index", "write-node", "demo", "."], "# root\n"),
        ("index fail", ["index", "fail", "demo"], None),
        ("index finalize", ["index", "finalize", "demo", "--overview-file", o, "--tech-stack-file", t,
                            "--description", "Demo", "--components-json", COMPONENTS], None),
        ("index reset", ["index", "reset", "demo", "--confirm"], None),
    ]
    for verb, args, body in calls:
        code, out = raw(cfab_dir, *args, input=body)
        env = one_object(out)
        assert code == 0 and env["ok"] is True, env
        assert env["verb"] == verb and "post_cascade" in env


def test_R15_T2_views_emit_one_data_object(cfab_dir, home):
    repo = home / "demo"
    fixture_repo(repo)
    register(cfab_dir, repo)
    for verb in ("next", "progress"):
        code, out = raw(cfab_dir, "index", verb, "demo")
        env = one_object(out)
        assert code == 0 and env["ok"] is True and "data" in env
        assert env["verb"] == f"index {verb}"


def test_R15_T3_refusals_emit_one_error_object_with_exit_1(cfab_dir, home, tmp_path):
    repo = home / "demo"
    make_repo(repo, {"README.md": "x"})
    register(cfab_dir, repo)
    plain = tmp_path / "plain"
    plain.mkdir()
    o = tmp_path / "o.md"
    o.write_text("x")
    calls = [
        ("register-project", ["register-project", plain], "not_a_git_work_tree"),
        ("index configure", ["index", "configure", "ghost", "--max-dirs", "3"], "project_not_registered"),
        ("index orient", ["index", "orient", "ghost"], "project_not_registered"),
        ("index next", ["index", "next", "ghost"], "project_not_registered"),
        ("index progress", ["index", "progress", "ghost"], "project_not_registered"),
        ("index write-node", ["index", "write-node", "ghost", "docs"], "project_not_registered"),
        ("index fail", ["index", "fail", "ghost"], "project_not_registered"),
        ("index finalize", ["index", "finalize", "ghost", "--overview-file", o, "--tech-stack-file", o,
                            "--description", "D", "--components-json", "[]"], "project_not_registered"),
        ("index reset", ["index", "reset", "ghost", "--confirm"], "project_not_registered"),
    ]
    for verb, args, reason in calls:
        code, out = raw(cfab_dir, *args, input="body")
        env = one_object(out)
        assert code == 1, env
        assert env["ok"] is False and env["verb"] == verb
        assert env["error"]["details"]["reason"] == reason


def test_R15_T4_lock_timeout_exits_4_and_missing_argument_exits_5(cfab_dir, home, monkeypatch):
    repo = home / "demo"
    fixture_repo(repo)
    register(cfab_dir, repo)
    orient(cfab_dir, "demo")
    set_lock_timeout(monkeypatch, 0.2)
    held = Held(cfab_dir / "knowledge" / "projects" / "demo" / "index.json")
    try:
        code, env = run_cli(cfab_dir, "index", "write-node", "demo", "docs", input="x")
    finally:
        held.release()
    assert code == 4 and env["error"]["code"] == "LOCK_TIMEOUT"
    assert run_cli(cfab_dir, "index", "orient")[0] == 5


def test_R15_T5_fresh_process_acts_on_the_store_it_is_given(cfab_dir, tmp_path, home, monkeypatch):
    s1 = cfab_dir
    (s1 / "knowledge").mkdir()
    (s1 / "knowledge" / "projects.json").write_text('{"projects": []}\n')
    s2 = tmp_path / "second-store"
    s2.mkdir()
    before = tree_without_locks(s1)
    repo = home / "demo"
    make_repo(repo, {"README.md": "x"})
    monkeypatch.setenv("CFAB_DIR", str(s2))
    code, env = cli_process("register-project", repo)
    assert code == 0, env
    entries = json.loads((s2 / "knowledge" / "projects.json").read_text())["projects"]
    assert [e["id"] for e in entries] == ["demo"]
    assert tree_without_locks(s1) == before


@pytest.mark.parametrize("sub", ["run", "remove"])
def test_R15_T6_index_run_and_remove_are_unknown_verbs(cfab_dir, sub):
    code, env = run_cli(cfab_dir, "index", sub)
    assert code == 3
    assert (env["error"]["code"], env["verb"]) == ("UNKNOWN_VERB", f"index {sub}")


@pytest.mark.parametrize("sub", ["finalize", "reset"])
def test_R15_T7_index_finalize_and_reset_are_registered(cfab_dir, sub):
    code, env = run_cli(cfab_dir, "index", sub)
    assert code != 3
    assert env.get("error", {}).get("code") != "UNKNOWN_VERB"


@pytest.mark.parametrize("verb", ["finalize", "reset", "remove"])
def test_R15_T8_top_level_reserved_names_stay_unknown(cfab_dir, verb):
    code, env = run_cli(cfab_dir, verb)
    assert code == 3 and env["error"]["code"] == "UNKNOWN_VERB"


def test_R15_T9_register_project_is_gated_and_the_exempt_set_is_unchanged(cfab_dir):
    from cfab_cli import cli as cli_mod

    gated = set(cli_mod.cli.commands) - cli_mod.GATE_EXEMPT_VERBS
    assert "register-project" in gated
    assert cli_mod.GATE_EXEMPT_VERBS == frozenset({
        "list", "show", "context", "project", "search", "validate", "doctor", "store", "config",
        "branch", "run", "export", "import", "model", "setup", "sessions",
    })


def test_R15_T10_config_index_excludes_emit_one_object_without_a_store(tmp_path):
    missing = tmp_path / "no-store"
    for args in (("set", "gen-out"), ("add", "scratch-notes"), ("remove", "gen-out"), ("reset",)):
        code, out = raw(missing, "config", "index-excludes", *args)
        env = one_object(out)
        assert code == 0 and env["ok"] is True and "post_cascade" in env
        assert env["verb"] == f"config index-excludes {args[0]}"
    code, out = raw(missing, "config", "index-excludes", "reset")
    env = one_object(out)
    assert code == 1 and env["ok"] is False
    assert env["verb"] == "config index-excludes reset"
    assert env["error"]["details"]["reason"] == "no_machine_list"


def test_R15_T11_exclusive_store_gate_makes_index_next_time_out(cfab_dir, home, monkeypatch):
    from cfab_cli.engine import store_gate

    repo = home / "demo"
    fixture_repo(repo)
    register(cfab_dir, repo)
    set_lock_timeout(monkeypatch, 0.3)
    holder = store_gate.acquire_exclusive(cfab_dir)
    try:
        code, env = run_cli(cfab_dir, "index", "next", "demo")
    finally:
        holder.release()
    assert code == 4 and env["error"]["code"] == "LOCK_TIMEOUT"


def test_R15_T12_index_group_lists_exactly_eleven_commands(cfab_dir):
    from cfab_cli.cli import cli

    assert set(cli.commands["index"].commands) == {
        "update-codemap", "refine-codemap", "prune-codemap", "configure", "orient", "next", "progress",
        "write-node", "fail", "finalize", "reset",
    }


def test_R15_T14_excluded_verbs_keep_their_members(cfab_dir):
    from cfab_cli.cli import _EXCLUDED_VERBS

    assert {"finalize", "reset", "remove"} <= _EXCLUDED_VERBS
    assert _EXCLUDED_VERBS == frozenset(
        {"finalize", "reset", "remove", "transaction", "commit", "lock", "reconcile"}
    )
