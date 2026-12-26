"""Both bundle verbs are registered and keep the one-envelope stdout contract."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.bundle_support import (  # noqa: F401
    apply, clean_bundle_env, export, export_bundle, invoke, seed_crypto_store, seed_store, set_lock_timeout,
)


def _one_envelope(result) -> dict:
    return json.loads(result.stdout)


@pytest.fixture
def bundle_path(tmp_path: Path) -> Path:
    source = tmp_path / "source"
    source.mkdir()
    seed_store(source, {"alpha": {"indexed_at": "2026-06-01T00:00:00Z"}})
    return export_bundle(source, tmp_path / "b.zip", ["alpha"])


def test_R24_T1_fr20_help_probes_exit_zero(cfab_dir):
    assert invoke(cfab_dir, ["export", "--help"]).exit_code == 0
    assert invoke(cfab_dir, ["import", "--help"]).exit_code == 0


def test_R24_T2_fr20_both_verbs_are_registered():
    from cfab_cli.cli import cli

    assert {"export", "import"} <= set(cli.commands)


def test_R24_T3_fr20_export_success_is_one_data_envelope(cfab_dir, tmp_path):
    seed_store(cfab_dir, {"alpha": {}})
    env = _one_envelope(export(cfab_dir, tmp_path / "out.zip", "--projects", "alpha"))
    assert env["ok"] is True and env["verb"] == "export" and "data" in env and "post_cascade" not in env


def test_R24_T4_fr20_preview_success_is_one_data_envelope(cfab_dir, bundle_path):
    env = _one_envelope(invoke(cfab_dir, ["import", str(bundle_path), "--preview"]))
    assert env["ok"] is True and env["verb"] == "import" and "data" in env


def test_R24_T5_fr20_apply_success_is_one_post_cascade_envelope(cfab_dir, bundle_path):
    (cfab_dir / "knowledge").mkdir()
    env = _one_envelope(apply(cfab_dir, bundle_path, "--replace-newer"))
    assert env["ok"] is True and env["verb"] == "import"
    assert {"statuses", "files_touched"} <= set(env["post_cascade"])


def _assert_error(result, code: str, exit_code: int) -> None:
    assert result.exit_code == exit_code, result.stdout
    env = _one_envelope(result)
    assert env["ok"] is False and env["error"]["code"] == code


def test_R24_T6_fr20_validation_error_is_one_envelope(cfab_dir, tmp_path):
    seed_store(cfab_dir, {"alpha": {}})
    _assert_error(export(cfab_dir, tmp_path / "out.zip"), "VALIDATION_ERROR", 1)
    not_zip = tmp_path / "x.zip"
    not_zip.write_bytes(b"nope")
    _assert_error(invoke(cfab_dir, ["import", str(not_zip), "--preview"]), "VALIDATION_ERROR", 1)


def test_R24_T7_fr20_precondition_error_is_one_envelope(cfab_dir, tmp_path, bundle_path, monkeypatch):
    from cfab_cli.engine import path_migration

    seed_store(cfab_dir, {"alpha": {}})

    def boom(*args, **kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(path_migration, "ensure_store_migrated", boom)
    _assert_error(export(cfab_dir, tmp_path / "out.zip", "--projects", "alpha"), "PRECONDITION_ERROR", 1)
    _assert_error(invoke(cfab_dir, ["import", str(bundle_path), "--preview"]), "PRECONDITION_ERROR", 1)


def test_R24_T8_fr20_lock_timeout_is_one_envelope(cfab_dir, tmp_path, bundle_path, monkeypatch):
    from cfab_cli.engine import store_gate

    seed_store(cfab_dir, {"alpha": {}})
    set_lock_timeout(monkeypatch, 0.3)
    holder = store_gate.acquire_exclusive(cfab_dir)
    try:
        _assert_error(export(cfab_dir, tmp_path / "out.zip", "--projects", "alpha"), "LOCK_TIMEOUT", 4)
        _assert_error(invoke(cfab_dir, ["import", str(bundle_path), "--preview"]), "LOCK_TIMEOUT", 4)
    finally:
        holder.release()


def test_R24_T9_fr20_unexpected_io_failure_is_one_io_error(cfab_dir, tmp_path, bundle_path, monkeypatch):
    from cfab_cli.engine import bundle

    seed_store(cfab_dir, {"alpha": {}})

    def denied(*args, **kwargs):
        raise PermissionError("denied")

    monkeypatch.setattr(bundle, "walk_project", denied)
    _assert_error(export(cfab_dir, tmp_path / "out.zip", "--projects", "alpha"), "IO_ERROR", 2)
    monkeypatch.setattr(bundle, "open_bundle", denied)
    _assert_error(invoke(cfab_dir, ["import", str(bundle_path), "--preview"]), "IO_ERROR", 2)


def test_R24_T10_fr20_password_prompt_goes_to_stderr_only(cfab_dir, tmp_path, monkeypatch):
    from cfab_cli.engine import bundle_crypto

    source = tmp_path / "source"
    source.mkdir()
    seed_crypto_store(source)
    encrypted = tmp_path / "enc.zip"
    password = json.loads(export(source, encrypted, "--projects", "alpha", "--encrypt").stdout)["data"]["password"]
    (cfab_dir / "knowledge").mkdir()

    def prompting_getpass(prompt, stream=None):
        stream.write(prompt)
        return password

    monkeypatch.setattr(bundle_crypto, "_stdin_is_terminal", lambda: True)
    monkeypatch.setattr(bundle_crypto.getpass, "getpass", prompting_getpass)
    result = invoke(cfab_dir, ["import", str(encrypted), "--preview"])
    assert result.exit_code == 0, result.stdout
    assert "Bundle password" in result.stderr and "Bundle password" not in result.stdout
    _one_envelope(result)


def test_R24_T11_fr20_envelope_docstring_documents_both_verbs():
    import cfab_cli.envelope as envelope_module

    doc = envelope_module.__doc__
    post_cascade = doc[doc.index("1. ``post_cascade``"):doc.index("2. ``data``")]
    data = doc[doc.index("2. ``data``"):doc.index("3. Compact")]
    assert "``import`` apply" in post_cascade
    assert "``export``" in data and "``import --preview``" in data
