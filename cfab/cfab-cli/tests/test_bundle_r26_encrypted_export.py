"""export --encrypt wraps the plain bundle in a one-entry AES-256 zip with a fresh password."""

from __future__ import annotations

import json
import re
import struct
import sys
import zipfile
from pathlib import Path

import pytest

from tests.bundle_support import (  # noqa: F401
    UUID4, clean_bundle_env, decrypt_inner, envelope, export, read_zip, seed_crypto_store, tree_bytes, zip_manifest,
)


@pytest.fixture
def store(cfab_dir: Path) -> Path:
    seed_crypto_store(cfab_dir)
    return cfab_dir


@pytest.fixture
def out(tmp_path: Path) -> Path:
    (tmp_path / "out").mkdir()
    return tmp_path / "out" / "b.zip"


def _encrypted(store: Path, out: Path):
    result = export(store, out, "--projects", "alpha", "--include-planning", "--encrypt")
    assert result.exit_code == 0, result.stdout
    return result, envelope(result)["data"]


def _aes_strength(info: zipfile.ZipInfo) -> int:
    extra, offset = info.extra, 0
    while offset + 4 <= len(extra):
        header_id, size = struct.unpack_from("<HH", extra, offset)
        if header_id == 0x9901:
            return extra[offset + 4 + 4]
        offset += 4 + size
    raise AssertionError("no AES extra field")


def test_R22_T1_fr26_output_is_one_aes_entry_named_bundle_zip(store, out):
    _encrypted(store, out)
    with zipfile.ZipFile(out) as zf:
        infos = zf.infolist()
    assert [i.filename for i in infos] == ["bundle.zip"]
    assert infos[0].flag_bits & 0x1 and infos[0].compress_type == 99
    assert _aes_strength(infos[0]) == 3


def test_R22_T2_fr26_no_identifying_name_occurs_in_the_bytes(store, out):
    _encrypted(store, out)
    raw = out.read_bytes()
    for needle in (b"alpha", b"planning/epics/e1", b"overview.md", b"manifest.json"):
        assert needle not in raw


def test_R22_T3_fr26_decrypted_bundle_is_valid_with_the_same_files_table(store, out, tmp_path):
    from cfab_cli.engine import bundle

    _, data = _encrypted(store, out)
    inner = decrypt_inner(out, data["password"], tmp_path / "inner.zip")
    plain = tmp_path / "plain.zip"
    assert export(store, plain, "--projects", "alpha", "--include-planning").exit_code == 0
    validated = bundle.open_bundle(inner)
    assert validated.manifest.to_dict()["files"] == zip_manifest(plain)["files"]


def test_R22_T4_fr26_password_is_uuid4_and_encrypted_is_true(store, out):
    _, data = _encrypted(store, out)
    assert data["encrypted"] is True
    assert re.fullmatch(UUID4, data["password"])


def test_R22_T5_fr26_two_exports_return_different_passwords(store, tmp_path):
    first = envelope(export(store, tmp_path / "b1.zip", "--projects", "alpha", "--encrypt"))["data"]["password"]
    second = envelope(export(store, tmp_path / "b2.zip", "--projects", "alpha", "--encrypt"))["data"]["password"]
    assert first != second


def test_R22_T6_fr26_password_is_written_nowhere_but_the_envelope(store, out):
    result, data = _encrypted(store, out)
    password = data["password"]
    for rel, content in tree_bytes(store).items():
        assert password.encode() not in content and password not in rel
    assert not [p for p in out.parent.iterdir() if password in p.name]
    assert password not in result.stderr


def test_R22_T7_fr26_inner_manifest_equals_plain_manifest(store, out, tmp_path):
    _, data = _encrypted(store, out)
    inner = json.loads(read_zip(decrypt_inner(out, data["password"], tmp_path / "inner.zip"))["manifest.json"])
    plain_path = tmp_path / "plain.zip"
    export(store, plain_path, "--projects", "alpha", "--include-planning")
    plain = zip_manifest(plain_path)
    inner.pop("exported_at"), plain.pop("exported_at")
    assert inner == plain
    assert data["password"] not in json.dumps(inner) + json.dumps(plain)


def test_R22_T8_fr26_without_encrypt_the_output_is_plain(store, out):
    data = envelope(export(store, out, "--projects", "alpha"))["data"]
    assert data["encrypted"] is False and data["password"] is None
    with zipfile.ZipFile(out) as zf:
        assert "manifest.json" in zf.namelist()
        assert not [i for i in zf.infolist() if i.flag_bits & 0x1]


def test_R22_T9_fr26_failure_while_encrypting_leaves_nothing(store, out, monkeypatch):
    import pyzipper

    def boom(self, *args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(pyzipper.AESZipFile, "write", boom)
    result = export(store, out, "--projects", "alpha", "--encrypt")
    assert envelope(result)["ok"] is False
    assert not out.exists() and list(out.parent.iterdir()) == []


def test_R22_T10_fr26_unimportable_pyzipper_is_precondition_error(store, out, monkeypatch):
    monkeypatch.setitem(sys.modules, "pyzipper", None)
    result = export(store, out, "--projects", "alpha", "--encrypt")
    assert result.exit_code == 1
    env = json.loads(result.stdout)
    assert env["error"]["code"] == "PRECONDITION_ERROR" and "Traceback" not in result.stdout
    assert not out.exists()


def test_R22_T11_fr26_plain_export_works_without_pyzipper(store, out, monkeypatch):
    monkeypatch.setitem(sys.modules, "pyzipper", None)
    result = export(store, out, "--projects", "alpha")
    assert result.exit_code == 0, result.stdout
    assert "manifest.json" in read_zip(out)


def test_R22_T9_fr26_the_plaintext_bundle_is_never_staged_beside_the_output(store, out, monkeypatch):
    from cfab_cli.engine import bundle_crypto

    real = bundle_crypto.write_encrypted
    seen = {}

    def spy(plain, wrapped, password):
        seen["plain"] = plain
        seen["beside_out"] = sorted(p.name for p in out.parent.iterdir())
        return real(plain, wrapped, password)

    monkeypatch.setattr(bundle_crypto, "write_encrypted", spy)
    _encrypted(store, out)
    assert seen["plain"].parent != out.parent
    assert len(seen["beside_out"]) == 1
    assert not seen["plain"].exists() and not seen["plain"].parent.exists()
