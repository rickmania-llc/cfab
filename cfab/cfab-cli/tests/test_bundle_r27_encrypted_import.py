"""Preview and apply accept an AES-wrapped bundle once the password is supplied."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.bundle_support import (  # noqa: F401
    apply, clean_bundle_env, encrypt_wrap, envelope, export, invoke, read_zip, seed_crypto_store, tamper,
    tree_bytes,
)


@pytest.fixture
def bundles(tmp_path: Path):
    source = tmp_path / "source"
    source.mkdir()
    seed_crypto_store(source)
    plain, encrypted = tmp_path / "plain.zip", tmp_path / "enc.zip"
    assert export(source, plain, "--projects", "alpha", "--include-planning").exit_code == 0
    result = export(source, encrypted, "--projects", "alpha", "--include-planning", "--encrypt")
    assert result.exit_code == 0, result.stdout
    return plain, encrypted, envelope(result)["data"]["password"]


@pytest.fixture
def recipient(cfab_dir: Path) -> Path:
    (cfab_dir / "knowledge").mkdir()
    return cfab_dir


def _preview(store, path):
    return invoke(store, ["import", str(path), "--preview"])


def _reason(result):
    assert result.exit_code == 1, result.stdout
    error = envelope(result)["error"]
    assert error["code"] == "VALIDATION_ERROR"
    return error.get("details", {}).get("reason")


def _no_decrypt_leftovers(store: Path) -> None:
    assert not list(store.rglob("decrypt-*.zip"))
    assert not (store / ".import-staging").exists()


def test_R23_T1_fr27_encrypted_preview_equals_plain_preview(recipient, bundles, monkeypatch):
    plain, encrypted, password = bundles
    monkeypatch.setenv("CFAB_BUNDLE_PASSWORD", password)
    enc_data = envelope(_preview(recipient, encrypted))["data"]
    plain_data = envelope(_preview(recipient, plain))["data"]
    assert enc_data.pop("encrypted") is True and plain_data.pop("encrypted") is False
    assert enc_data == plain_data


def test_R23_T2_fr27_encrypted_apply_equals_plain_apply(bundles, tmp_path, monkeypatch):
    plain, encrypted, password = bundles
    r1, r2 = tmp_path / "r1", tmp_path / "r2"
    for root in (r1, r2):
        (root / "knowledge").mkdir(parents=True)
    monkeypatch.setenv("CFAB_BUNDLE_PASSWORD", password)
    first, second = apply(r1, encrypted, "--replace-all"), apply(r2, plain, "--replace-all")
    assert first.exit_code == 0 and second.exit_code == 0, first.stdout + second.stdout
    for sub in ("knowledge", "planning"):
        assert tree_bytes(r1 / sub) == tree_bytes(r2 / sub)
    assert envelope(first)["post_cascade"]["statuses"] == envelope(second)["post_cascade"]["statuses"]


def test_R23_T3_fr27_no_password_is_password_required(recipient, bundles):
    before = tree_bytes(recipient)
    assert _reason(_preview(recipient, bundles[1])) == "password_required"
    assert tree_bytes(recipient) == before


def test_R23_T4_fr27_wrong_password_is_bad_password_and_not_echoed(recipient, bundles, monkeypatch):
    monkeypatch.setenv("CFAB_BUNDLE_PASSWORD", "wrong-pass-123")
    before = tree_bytes(recipient)
    result = apply(recipient, bundles[1], "--replace-all")
    assert _reason(result) == "bad_password"
    assert "wrong-pass-123" not in result.stdout and "wrong-pass-123" not in result.stderr
    assert tree_bytes(recipient) == before


def test_R23_T5_fr27_empty_password_variable_counts_as_none(recipient, bundles, monkeypatch):
    monkeypatch.setenv("CFAB_BUNDLE_PASSWORD", "")
    assert _reason(_preview(recipient, bundles[1])) == "password_required"


def test_R23_T6_fr27_password_read_from_terminal_prompt_on_stderr(recipient, bundles, monkeypatch):
    import sys

    from cfab_cli.engine import bundle_crypto

    streams = []

    def fake_getpass(prompt, stream=None):
        # CliRunner swaps sys.stderr in for the call, so compare against the stream current at that moment.
        streams.append(stream is sys.stderr)
        return bundles[2]

    monkeypatch.setattr(bundle_crypto, "_stdin_is_terminal", lambda: True)
    monkeypatch.setattr(bundle_crypto.getpass, "getpass", fake_getpass)
    result = _preview(recipient, bundles[1])
    assert result.exit_code == 0, result.stdout
    assert streams == [True]
    json.loads(result.stdout)


def test_R23_T7_fr27_there_is_no_argv_password_option(recipient, bundles):
    result = invoke(recipient, ["import", str(bundles[1]), "--preview", "--password", bundles[2]])
    assert result.exit_code != 0
    env = json.loads(result.stdout)
    assert env["ok"] is False and "password" in env["error"]["message"].lower()


def test_R23_T8_fr27_no_decrypt_file_remains_after_success(recipient, bundles, monkeypatch):
    monkeypatch.setenv("CFAB_BUNDLE_PASSWORD", bundles[2])
    assert apply(recipient, bundles[1], "--replace-all").exit_code == 0
    _no_decrypt_leftovers(recipient)


def test_R23_T9_fr27_no_decrypt_file_remains_after_bad_password(recipient, bundles, monkeypatch):
    monkeypatch.setenv("CFAB_BUNDLE_PASSWORD", "wrong-pass-123")
    assert _reason(_preview(recipient, bundles[1])) == "bad_password"
    _no_decrypt_leftovers(recipient)


def _tampered_wrapper(plain: Path, tmp_path: Path, password: str) -> Path:
    name = "projects/alpha/knowledge/overview.md"
    data = bytearray(read_zip(plain)[name])
    data[0] ^= 1
    inner = tamper(plain, tmp_path / "inner-bad.zip", replace={name: bytes(data)})
    return encrypt_wrap([("bundle.zip", inner.read_bytes())], tmp_path / "wrapped-bad.zip", password)


def test_R23_T10_fr27_no_decrypt_file_remains_after_inner_rejection(recipient, bundles, tmp_path, monkeypatch):
    monkeypatch.setenv("CFAB_BUNDLE_PASSWORD", "q-pass-777")
    _reason(_preview(recipient, _tampered_wrapper(bundles[0], tmp_path, "q-pass-777")))
    _no_decrypt_leftovers(recipient)


def test_R23_T11_fr27_validation_message_never_contains_the_password(recipient, bundles, tmp_path, monkeypatch):
    monkeypatch.setenv("CFAB_BUNDLE_PASSWORD", "q-pass-777")
    result = _preview(recipient, _tampered_wrapper(bundles[0], tmp_path, "q-pass-777"))
    error = envelope(result)["error"]
    assert "q-pass-777" not in error["message"] and "q-pass-777" not in json.dumps(error.get("details", {}))


def test_R23_T12_fr27_tampered_ciphertext_is_rejected(recipient, bundles, tmp_path, monkeypatch):
    import zipfile

    encrypted, password = bundles[1], bundles[2]
    raw = bytearray(encrypted.read_bytes())
    with zipfile.ZipFile(encrypted) as zf:
        info = zf.infolist()[0]
    data_start = info.header_offset + 30 + len(info.filename.encode()) + len(info.extra)
    raw[data_start + 64] ^= 0xFF
    tampered = tmp_path / "tampered.zip"
    tampered.write_bytes(bytes(raw))
    monkeypatch.setenv("CFAB_BUNDLE_PASSWORD", password)
    before = tree_bytes(recipient)
    assert _reason(_preview(recipient, tampered)) == "bad_password"
    assert tree_bytes(recipient) == before


def test_R23_T13_fr27_oversized_inner_bundle_is_rejected_while_decrypting(recipient, bundles, monkeypatch):
    plain, encrypted, password = bundles
    monkeypatch.setenv("CFAB_BUNDLE_PASSWORD", password)
    monkeypatch.setenv("CFAB_BUNDLE_MAX_BYTES", str(plain.stat().st_size - 1))
    _reason(_preview(recipient, encrypted))
    assert not list(recipient.rglob("decrypt-*.zip"))


def test_R23_T14_fr27_password_for_a_plain_bundle_is_ignored(recipient, bundles, monkeypatch):
    monkeypatch.setenv("CFAB_BUNDLE_PASSWORD", "unused-pass")
    result = _preview(recipient, bundles[0])
    assert result.exit_code == 0 and envelope(result)["data"]["encrypted"] is False


@pytest.mark.parametrize("members", [[("bundle.zip", b"PK"), ("extra.txt", b"x")], [("other.zip", b"PK")]])
def test_R23_T15_fr27_encrypted_zip_not_a_single_bundle_zip_is_rejected(recipient, tmp_path, monkeypatch, members):
    wrapper = encrypt_wrap(members, tmp_path / "odd.zip", "odd-pass")
    monkeypatch.setenv("CFAB_BUNDLE_PASSWORD", "odd-pass")
    before = tree_bytes(recipient)
    _reason(_preview(recipient, wrapper))
    assert tree_bytes(recipient) == before


def test_R23_T16_fr27_encrypted_preview_leaves_recipient_identical(recipient, bundles, monkeypatch):
    monkeypatch.setenv("CFAB_BUNDLE_PASSWORD", bundles[2])
    before = tree_bytes(recipient)
    assert _preview(recipient, bundles[1]).exit_code == 0
    assert tree_bytes(recipient) == before


def test_R23_T4_fr27_the_decrypted_copy_is_named_decrypt_uuid(recipient, bundles, monkeypatch):
    import re

    from cfab_cli.engine import bundle

    _plain, encrypted, password = bundles
    monkeypatch.setenv("CFAB_BUNDLE_PASSWORD", password)
    real = bundle.open_bundle
    names = []

    def spy(path, limits=None):
        names.append(Path(path).name)
        return real(path, limits)

    monkeypatch.setattr(bundle, "open_bundle", spy)
    assert _preview(recipient, encrypted).exit_code == 0
    assert re.fullmatch(r"decrypt-[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}\.zip", names[0])
    _no_decrypt_leftovers(recipient)


def test_R23_T3_fr27_a_failed_write_of_the_decrypted_copy_is_not_a_bad_password(recipient, bundles, monkeypatch):
    import errno

    from cfab_cli.engine import bundle_crypto

    _plain, encrypted, password = bundles
    monkeypatch.setenv("CFAB_BUNDLE_PASSWORD", password)

    def full(out, chunk):
        raise bundle_crypto._WriteFailed(OSError(errno.ENOSPC, "No space left on device"))

    monkeypatch.setattr(bundle_crypto, "_write", full)
    result = _preview(recipient, encrypted)
    assert result.exit_code == 2, result.stdout
    error = envelope(result)["error"]
    assert error["code"] == "IO_ERROR"
    assert "bad_password" not in json.dumps(error)
    _no_decrypt_leftovers(recipient)
