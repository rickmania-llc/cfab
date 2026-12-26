"""No store before setup: the CLI never creates one, and a verb that needs one names cfab setup."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from click.testing import CliRunner

from tests.bundle_support import seed_store


def _invoke(store: Path, args, monkeypatch=None):
    from cfab_cli.cli import cli

    return CliRunner().invoke(cli, args, obj={"cfab_dir": store, "human": False})


def _error(result) -> dict:
    return json.loads(result.stdout)["error"]


@pytest.fixture
def nostore(tmp_path, monkeypatch) -> Path:
    path = tmp_path / "nostore"
    monkeypatch.setenv("CFAB_DIR", str(path))
    return path


def _refused(result, store: Path) -> None:
    assert result.exit_code == 1, result.output
    error = _error(result)
    assert error["code"] == "PRECONDITION_ERROR"
    assert "cfab setup" in error["message"]
    assert not store.exists()


@pytest.fixture
def bundle(tmp_path) -> Path:
    from cfab_cli.cli import cli

    source = tmp_path / "source"
    seed_store(source, {"alpha": {"indexed_at": "2026-01-02T00:00:00Z"}})
    out = tmp_path / "b.zip"
    result = CliRunner().invoke(cli, ["export", "--projects", "alpha", "--out", str(out)],
                                obj={"cfab_dir": source, "auto_migrate": False})
    assert result.exit_code == 0, result.output
    return out


def test_R14_T1_create_epic_with_no_store_names_cfab_setup(nostore):
    result = _invoke(nostore, ["create-epic", "e1", "Epic One"])
    _refused(result, nostore)
    details = _error(result)["details"]
    assert details["store_path"] == str(nostore) and details["remedy"]


def test_R14_T2_rebuild_with_no_store_is_refused(nostore):
    _refused(_invoke(nostore, ["rebuild", "--fts-only"]), nostore)


def test_R14_T3_migrate_paths_with_no_store_is_refused(nostore):
    _refused(_invoke(nostore, ["migrate-paths"]), nostore)


def test_R14_T4_applying_import_with_no_store_is_refused(nostore, bundle):
    _refused(_invoke(nostore, ["import", str(bundle), "--replace-newer"]), nostore)


def test_R14_T5_the_gate_is_not_taken(nostore, monkeypatch):
    from cfab_cli.engine import store_gate

    calls = []
    monkeypatch.setattr(store_gate, "acquire_shared", lambda *a, **k: calls.append(("shared", a)))
    monkeypatch.setattr(store_gate, "acquire_exclusive", lambda *a, **k: calls.append(("exclusive", a)))
    result = _invoke(nostore, ["create-epic", "e1", "Epic One"])
    assert calls == []
    assert _error(result)["code"] == "PRECONDITION_ERROR"


def test_R14_T6_no_startup_work_runs_before_the_refusal(nostore, monkeypatch):
    import cfab_cli.cli as cli_mod

    calls = []
    for name in ("_recover_swaps", "_startup_replay", "_ensure_paths_migrated"):
        monkeypatch.setattr(cli_mod, name, lambda *a, _n=name, **k: calls.append(_n))
    _invoke(nostore, ["create-epic", "e1", "Epic One"])
    assert calls == []


def test_R14_T7_search_with_no_store_answers_no_results_and_creates_nothing(nostore, tmp_path):
    result = _invoke(nostore, ["search", "foo"])
    data = json.loads(result.stdout)
    assert data["ok"] is True and data["result_count"] == 0
    assert not nostore.exists()
    assert not list(tmp_path.rglob("knowledge.db"))


@pytest.mark.parametrize("args", [["list", "epics"], ["context", "status"], ["validate"], ["doctor"],
                                  ["store", "status"], ["config", "show"]])
def test_R14_T8_read_views_answer_as_before_and_create_nothing(nostore, args):
    result = _invoke(nostore, args)
    assert json.loads(result.stdout)["ok"] is True, result.output
    assert not nostore.exists()


def test_R14_T9_import_preview_with_no_store_still_works(nostore, bundle):
    result = _invoke(nostore, ["import", str(bundle), "--preview"])
    assert result.exit_code == 0, result.output
    assert not nostore.exists()


def test_R14_T10_export_from_a_missing_store_is_a_validation_error(nostore, tmp_path):
    result = _invoke(nostore, ["export", "--projects", "p1", "--out", str(tmp_path / "b.zip")])
    assert _error(result)["code"] == "VALIDATION_ERROR"


def test_R14_T11_dangling_store_link_is_refused_the_same_way(tmp_path, monkeypatch):
    link = tmp_path / "link"
    link.symlink_to(tmp_path / "gone")
    monkeypatch.setenv("CFAB_DIR", str(link))
    result = _invoke(link, ["create-epic", "e1", "Epic One"])
    assert result.exit_code == 1
    error = _error(result)
    assert error["code"] == "PRECONDITION_ERROR" and "cfab setup" in error["message"]
    assert not (tmp_path / "gone").exists()


def test_R14_T12_existing_empty_store_still_accepts_create_epic(tmp_path, monkeypatch):
    empty = tmp_path / "empty"
    empty.mkdir()
    monkeypatch.setenv("CFAB_DIR", str(empty))
    result = _invoke(empty, ["create-epic", "e1", "Epic One"])
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["ok"] is True


def test_R14_T13_after_setup_the_refused_import_and_create_epic_succeed(setup_account, bundle):
    store = setup_account.home / ".cfab"
    assert _invoke(store, ["import", str(bundle), "--replace-newer"]).exit_code == 1
    assert _invoke(store, ["setup", "--components", "store"]).exit_code == 0
    assert _invoke(store, ["import", str(bundle), "--replace-newer"]).exit_code == 0
    assert _invoke(store, ["create-epic", "e1", "Epic One"]).exit_code == 0


def test_R14_T14_branch_list_on_a_plain_store_names_cfab_setup(tmp_path, monkeypatch):
    import sys

    plain = tmp_path / "plain"
    plain.mkdir()
    monkeypatch.setenv("CFAB_DIR", str(plain))
    # The library fixes its paths at import, as a fresh CLI process would for this store.
    for name in list(sys.modules):
        if name.startswith("cfab_cli"):
            monkeypatch.delitem(sys.modules, name)
    error = _error(_invoke(plain, ["branch", "list"]))
    assert error["code"] == "PRECONDITION_ERROR"
    assert "cfab setup" in error["message"] and "cfab-branch init" not in error["message"]


def test_R14_T15_help_on_a_gated_verb_with_no_store_is_refused(nostore):
    result = _invoke(nostore, ["create-epic", "--help"])
    assert result.exit_code == 1
    assert _error(result)["code"] == "PRECONDITION_ERROR"


def test_R14_T16_model_and_setup_work_with_no_store(setup_account):
    store = setup_account.home / ".cfab"
    for args in (["model", "status"], ["setup", "--check"]):
        result = _invoke(store, args)
        assert result.exit_code == 0, result.output
        assert json.loads(result.stdout)["ok"] is True
