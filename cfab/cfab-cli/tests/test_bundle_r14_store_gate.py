"""The store gate: a directory flock every write verb holds shared for its whole run."""

from __future__ import annotations

import errno
import json
import logging
import time
from pathlib import Path

import click
import pytest

from tests.bundle_support import (  # noqa: F401
    body_file, clean_bundle_env, envelope, invoke, release_later, set_lock_timeout, tree_bytes,
)
from tests.conftest import make_epic, read_json, seed_projects

EXEMPT = {"list", "show", "context", "project", "search", "validate", "doctor", "store", "config",
          "branch", "run", "export", "import", "model", "setup", "sessions"}


def _gate():
    from cfab_cli.engine import store_gate

    return store_gate


def _lock_timeout_error():
    from cfab_cli.engine.transaction import LockTimeoutError

    return LockTimeoutError


def _verb_args(name: str, tmp_path: Path) -> list[str]:
    return {
        "create-epic": ["create-epic", "e1", "Epic One"],
        "system add": ["system", "add", "alpha", "auth", "--body-file", body_file(tmp_path)],
        "integration add": ["integration", "add", "alpha-beta", "--projects", "alpha,beta",
                            "--type", "rest_api", "--status", "active", "--body-file", body_file(tmp_path)],
        "rebuild --fts-only": ["rebuild", "--fts-only"],
    }[name]


def test_R7_T1_fr14_gated_set_is_registered_commands_minus_exempt():
    from cfab_cli import cli as cli_mod

    gated = {name for name in cli_mod.cli.commands if cli_mod.is_gated(name)}
    assert cli_mod.GATE_EXEMPT_VERBS == EXEMPT
    assert gated == set(cli_mod.cli.commands) - EXEMPT
    assert {"create-epic", "system", "integration", "rebuild", "migrate-paths"} <= gated
    assert not gated & EXEMPT
    assert not cli_mod.is_gated(None)


def test_R7_T2_fr14_new_top_level_command_is_gated_by_default(cfab_dir: Path, monkeypatch):
    from cfab_cli import cli as cli_mod

    ran = []

    @click.command("zz-probe")
    def probe():
        ran.append(True)

    monkeypatch.setitem(cli_mod.cli.commands, "zz-probe", probe)
    set_lock_timeout(monkeypatch, 0.3)
    holder = _gate().acquire_exclusive(cfab_dir)
    try:
        result = invoke(cfab_dir, ["zz-probe"])
    finally:
        holder.release()
    assert result.exit_code == 4
    env = envelope(result)
    assert env["error"]["code"] == "LOCK_TIMEOUT" and env["verb"] == "zz-probe"
    assert ran == []


def test_R7_T3_fr14_two_shared_holders_coexist(cfab_dir: Path):
    a = _gate().acquire_shared(cfab_dir)
    try:
        start = time.monotonic()
        b = _gate().acquire_shared(cfab_dir, timeout=1.0)
        assert time.monotonic() - start < 0.5
        b.release()
    finally:
        a.release()


def test_R7_T4_fr14_exclusive_waits_for_shared_then_times_out(cfab_dir: Path):
    holder = _gate().acquire_shared(cfab_dir)
    try:
        start = time.monotonic()
        with pytest.raises(_lock_timeout_error()):
            _gate().acquire_exclusive(cfab_dir, timeout=0.3)
        assert time.monotonic() - start >= 0.3
    finally:
        holder.release()


def test_R7_T5_fr14_non_blocking_exclusive_fails_at_once(cfab_dir: Path):
    holder = _gate().acquire_shared(cfab_dir)
    try:
        start = time.monotonic()
        with pytest.raises(_lock_timeout_error()):
            _gate().acquire_exclusive(cfab_dir, blocking=False)
        assert time.monotonic() - start < 0.1
    finally:
        holder.release()


def test_R7_T6_fr14_omitted_timeout_is_read_at_call_time(cfab_dir: Path, monkeypatch):
    gate = _gate()
    set_lock_timeout(monkeypatch, 0.2)
    holder = gate.acquire_shared(cfab_dir)
    try:
        start = time.monotonic()
        with pytest.raises(_lock_timeout_error()):
            gate.acquire_exclusive(cfab_dir)
        elapsed = time.monotonic() - start
        assert 0.2 <= elapsed < 2
    finally:
        holder.release()


@pytest.mark.parametrize("verb", ["create-epic", "system add", "integration add", "rebuild --fts-only"])
def test_R7_T7_fr14_write_verbs_complete_while_shared_gate_held(cfab_dir: Path, tmp_path: Path, verb):
    seed_projects(cfab_dir, ["alpha", "beta"])
    holder = _gate().acquire_shared(cfab_dir)
    try:
        result = invoke(cfab_dir, _verb_args(verb, tmp_path))
    finally:
        holder.release()
    assert result.exit_code == 0, result.stdout
    assert envelope(result)["ok"] is True


@pytest.mark.parametrize("verb", ["create-epic", "system add"])
def test_R7_T8_fr14_write_verb_waits_for_released_exclusive_gate(cfab_dir: Path, tmp_path: Path, monkeypatch, verb):
    seed_projects(cfab_dir, ["alpha", "beta"])
    set_lock_timeout(monkeypatch, 5)
    holder = _gate().acquire_exclusive(cfab_dir)
    timer = release_later(holder, 0.5)
    start = time.monotonic()
    result = invoke(cfab_dir, _verb_args(verb, tmp_path))
    elapsed = time.monotonic() - start
    timer.join()
    assert elapsed >= 0.4
    assert result.exit_code == 0, result.stdout
    assert envelope(result)["ok"] is True
    if verb == "create-epic":
        assert (cfab_dir / "planning" / "epics" / "e1" / "epic.json").is_file()
    else:
        assert (cfab_dir / "knowledge" / "projects" / "alpha" / "systems" / "auth.md").is_file()


def test_R7_T9_fr14_waiting_verb_writes_into_swapped_tree(cfab_dir: Path, tmp_path: Path, monkeypatch):
    make_epic(cfab_dir, "old-epic")
    prepared = tmp_path / "prepared"
    make_epic(prepared, "new-epic")
    displaced = tmp_path / "displaced"
    old_registry = (cfab_dir / "planning" / "epics.json").read_bytes()
    set_lock_timeout(monkeypatch, 5)
    holder = _gate().acquire_exclusive(cfab_dir)

    def swap():
        (cfab_dir / "planning").rename(displaced)
        (prepared / "planning").rename(cfab_dir / "planning")

    timer = release_later(holder, 0.3, before_release=swap)
    result = invoke(cfab_dir, ["create-epic", "e-new", "New"])
    timer.join()
    assert result.exit_code == 0, result.stdout
    planning = cfab_dir / "planning"
    assert (planning / "epics" / "e-new" / "epic.json").is_file()
    slugs = [e["slug"] for e in read_json(planning / "epics.json")["epics"]]
    assert "e-new" in slugs
    assert not (displaced / "epics" / "e-new").exists()
    assert (displaced / "epics.json").read_bytes() == old_registry
    for epic in (planning / "epics").iterdir():
        assert epic.name in slugs


def _hold_and_invoke(cfab_dir: Path, args: list[str]):
    holder = _gate().acquire_exclusive(cfab_dir)
    try:
        start = time.monotonic()
        result = invoke(cfab_dir, args)
        return result, time.monotonic() - start
    finally:
        holder.release()


def test_R7_T10_fr14_gated_verb_past_timeout_answers_one_lock_timeout(cfab_dir: Path, monkeypatch):
    set_lock_timeout(monkeypatch, 0.3)
    result, _ = _hold_and_invoke(cfab_dir, ["create-epic", "e1", "Epic"])
    assert result.exit_code == 4
    env = json.loads(result.stdout)
    assert env["ok"] is False and env["error"]["code"] == "LOCK_TIMEOUT" and env["verb"] == "create-epic"


def test_R7_T11_fr14_timed_out_verb_body_never_runs(cfab_dir: Path, monkeypatch):
    make_epic(cfab_dir, "seed")
    before = tree_bytes(cfab_dir)
    set_lock_timeout(monkeypatch, 0.3)
    result, _ = _hold_and_invoke(cfab_dir, ["create-epic", "e1", "Epic"])
    assert result.exit_code == 4
    assert tree_bytes(cfab_dir) == before
    assert not (cfab_dir / "planning" / "epics" / "e1").exists()


def test_R7_T12_fr14_timeout_envelope_carries_top_level_verb(cfab_dir: Path, tmp_path: Path, monkeypatch):
    seed_projects(cfab_dir, ["alpha"])
    set_lock_timeout(monkeypatch, 0.3)
    result, _ = _hold_and_invoke(cfab_dir, _verb_args("system add", tmp_path))
    assert envelope(result)["verb"] == "system"
    assert envelope(result)["error"]["code"] == "LOCK_TIMEOUT"


@pytest.mark.parametrize("args", [["list", "epics"], ["search", "foo"], ["validate"], ["store", "status"],
                                  ["config", "show"]])
def test_R7_T13_fr14_exempt_verbs_do_not_wait(cfab_dir: Path, monkeypatch, args):
    set_lock_timeout(monkeypatch, 5)
    result, elapsed = _hold_and_invoke(cfab_dir, args)
    assert elapsed < 1
    assert json.loads(result.stdout).get("error", {}).get("code") != "LOCK_TIMEOUT"


def test_R7_T14_fr14_bare_cfab_is_not_gated(cfab_dir: Path, monkeypatch):
    set_lock_timeout(monkeypatch, 5)
    result, elapsed = _hold_and_invoke(cfab_dir, [])
    assert result.exit_code == 0
    assert "Usage" in result.stdout
    assert elapsed < 1


def _assert_gate_free(cfab_dir: Path):
    _gate().acquire_exclusive(cfab_dir, blocking=False).release()


def test_R7_T15_fr14_gate_released_after_success(cfab_dir: Path):
    assert invoke(cfab_dir, ["create-epic", "e1", "Epic"]).exit_code == 0
    _assert_gate_free(cfab_dir)


def test_R7_T16_fr14_gate_released_after_error_envelope(cfab_dir: Path):
    assert invoke(cfab_dir, ["create-epic", "e1", "Epic"]).exit_code == 0
    second = invoke(cfab_dir, ["create-epic", "e1", "Epic"])
    assert second.exit_code == 1 and envelope(second)["ok"] is False
    _assert_gate_free(cfab_dir)


def test_R7_T17_fr14_gate_released_after_exception(cfab_dir: Path, monkeypatch):
    from cfab_cli import cli as cli_mod

    @click.command("zz-boom")
    def boom():
        raise RuntimeError("boom")

    monkeypatch.setitem(cli_mod.cli.commands, "zz-boom", boom)
    result = invoke(cfab_dir, ["zz-boom"])
    assert isinstance(result.exception, RuntimeError)
    _assert_gate_free(cfab_dir)


def test_R7_T18_fr14_acquire_and_release_create_no_file(cfab_dir: Path):
    make_epic(cfab_dir, "e1")
    seed_projects(cfab_dir, ["alpha"])
    before = tree_bytes(cfab_dir)
    _gate().acquire_shared(cfab_dir).release()
    _gate().acquire_exclusive(cfab_dir).release()
    assert tree_bytes(cfab_dir) == before
    assert not list(cfab_dir.glob("*.lock"))


def test_R7_T19_fr14_symlink_and_real_path_share_one_lock(cfab_dir: Path, tmp_path: Path):
    link = tmp_path / "link"
    link.symlink_to(cfab_dir, target_is_directory=True)
    holder = _gate().acquire_exclusive(cfab_dir)
    try:
        with pytest.raises(_lock_timeout_error()):
            _gate().acquire_exclusive(link, blocking=False)
    finally:
        holder.release()


def test_R7_T20_fr14_missing_store_root_is_not_gated(cfab_dir: Path, tmp_path: Path, monkeypatch):
    missing = tmp_path / "missing-store"
    monkeypatch.setenv("CFAB_DIR", str(missing))
    gate = _gate()
    calls = []
    real_shared = gate.acquire_shared
    monkeypatch.setattr(gate, "acquire_shared", lambda *a, **k: calls.append(a) or real_shared(*a, **k))
    result = invoke(missing, ["create-epic", "e1", "Epic"])
    assert calls == []
    env = json.loads(result.stdout)
    assert env.get("error", {}).get("code") != "LOCK_TIMEOUT"
    assert env["error"]["code"] == "PRECONDITION_ERROR"
    assert not missing.exists()


def test_R7_T21_fr14_rejected_directory_locks_run_ungated_with_warning(cfab_dir: Path, monkeypatch, caplog):
    gate = _gate()

    class _NoDirLocks:
        LOCK_SH, LOCK_EX, LOCK_NB, LOCK_UN = gate.fcntl.LOCK_SH, gate.fcntl.LOCK_EX, gate.fcntl.LOCK_NB, gate.fcntl.LOCK_UN

        @staticmethod
        def flock(fd, op):
            raise OSError(errno.ENOLCK, "No locks available")

    monkeypatch.setattr(gate, "fcntl", _NoDirLocks)
    with caplog.at_level(logging.WARNING):
        result = invoke(cfab_dir, ["create-epic", "e1", "Epic"])
    assert result.exit_code == 0, result.stdout
    assert json.loads(result.stdout)["ok"] is True
    assert (cfab_dir / "planning" / "epics" / "e1").is_dir()
    assert any("ungated" in record.getMessage() for record in caplog.records)
    assert "ungated" not in result.stdout


def test_R7_T22_fr14_unknown_verb_still_answers_while_gate_held(cfab_dir: Path, monkeypatch):
    set_lock_timeout(monkeypatch, 5)
    result, elapsed = _hold_and_invoke(cfab_dir, ["frobnicate"])
    assert result.exit_code == 3
    assert envelope(result)["error"]["code"] == "UNKNOWN_VERB"
    assert elapsed < 1
