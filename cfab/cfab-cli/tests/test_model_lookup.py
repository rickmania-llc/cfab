"""Model identity, lookup order and resolution of the embedding model files."""

from __future__ import annotations

import hashlib
import os
import socket
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
MODEL = "all-MiniLM-L6-v2"

STAND_IN = {"model.onnx": b"onnx-stand-in-bytes", "tokenizer.json": b'{"stand": "in"}'}


@pytest.fixture
def store(monkeypatch):
    for mod in list(sys.modules):
        if mod.startswith("cfab_cli"):
            del sys.modules[mod]
    from cfab_cli.search import model_store

    return model_store


@pytest.fixture
def stand_in(store, monkeypatch):
    """Patch the pin table to the stand-in payloads and return a writer for usable copies."""
    files = tuple(
        store.ModelFile(name, store.MODEL_FILES[i].upstream, len(data), hashlib.sha256(data).hexdigest())
        for i, (name, data) in enumerate(STAND_IN.items())
    )
    monkeypatch.setattr(store, "MODEL_FILES", files)

    def write(directory: Path, only: str | None = None, sizes: dict[str, int] | None = None,
              content: bytes | None = None) -> Path:
        directory.mkdir(parents=True, exist_ok=True)
        for name, data in STAND_IN.items():
            if only and name != only:
                continue
            if content is not None:
                data = content[:len(data)].ljust(len(data), b"z")
            if sizes and name in sizes:
                data = (data * 10)[:sizes[name]]
            (directory / name).write_bytes(data)
        return directory

    return write


@pytest.fixture
def package_dir(store, tmp_path, monkeypatch):
    path = tmp_path / "package-side" / "models" / MODEL
    path.mkdir(parents=True)
    monkeypatch.setattr(store, "package_model_dir", lambda: path)
    return path


@pytest.fixture
def no_override(monkeypatch):
    monkeypatch.delenv("CFAB_MODEL_DIR", raising=False)


def _user_dir() -> Path:
    return Path(os.environ["XDG_DATA_HOME"]) / "cfab" / "models" / MODEL


def test_R3_T1_pin_table_holds_model_identity(store):
    assert store.MODEL_REPO == "sentence-transformers/all-MiniLM-L6-v2"
    assert store.MODEL_REVISION == "1110a243fdf4706b3f48f1d95db1a4f5529b4d41"
    assert store.MODEL_LICENSE == "Apache-2.0"
    entries = {f.name: f for f in store.MODEL_FILES}
    assert len(store.MODEL_FILES) == 2 and set(entries) == {"model.onnx", "tokenizer.json"}
    model = entries["model.onnx"]
    assert (model.upstream, model.size, model.sha256) == (
        "onnx/model.onnx", 90405214, "6fd5d72fe4589f189f8ebc006442dbb529bb7ce38f8082112682524616046452")
    tok = entries["tokenizer.json"]
    assert (tok.upstream, tok.size, tok.sha256) == (
        "tokenizer.json", 466247, "be50c3628f2bf5bb5e3a7f17b1f74611b2561a3a27eeab05e5aa30f411572037")


def test_R3_T2_nothing_anywhere_raises_model_not_found(store, package_dir, no_override):
    assert issubclass(store.ModelNotFoundError, RuntimeError)
    with pytest.raises(store.ModelNotFoundError) as info:
        store.resolve()
    message = str(info.value)
    assert MODEL in message
    assert "not installed" in message
    assert "cfab model fetch" in message


def test_R3_T3_not_found_message_lists_where_it_looked(store, package_dir, no_override):
    with pytest.raises(store.ModelNotFoundError) as info:
        store.resolve()
    message = str(info.value)
    assert str(package_dir) in message
    assert str(Path(os.environ["XDG_DATA_HOME"]) / "cfab" / "models" / MODEL) in message


def test_R3_T4_per_user_copy_resolves_as_user(store, stand_in, package_dir, no_override):
    stand_in(_user_dir())
    found = store.resolve()
    assert found.source == "user"
    assert found.path == _user_dir()


def test_R3_T5_unset_xdg_data_home_falls_back_to_local_share(store, tmp_path, monkeypatch):
    home = tmp_path / "home"
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.delenv("XDG_DATA_HOME")
    assert store.user_model_dir() == home / ".local" / "share" / "cfab" / "models" / MODEL


def test_R3_T6_empty_xdg_data_home_is_treated_as_unset(store, tmp_path, monkeypatch):
    home = tmp_path / "home"
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("XDG_DATA_HOME", "")
    assert store.user_model_dir() == home / ".local" / "share" / "cfab" / "models" / MODEL


def test_R3_T7_package_copy_alone_resolves_as_package(store, stand_in, package_dir, no_override):
    stand_in(package_dir)
    found = store.resolve()
    assert (found.source, found.path) == ("package", package_dir)


def test_R3_T8_package_wins_over_per_user(store, stand_in, package_dir, no_override):
    stand_in(package_dir)
    stand_in(_user_dir())
    found = store.resolve()
    assert (found.source, found.path) == ("package", package_dir)


def test_R3_T9_usable_override_wins(store, stand_in, package_dir, tmp_path, monkeypatch):
    override = stand_in(tmp_path / "override")
    monkeypatch.setenv("CFAB_MODEL_DIR", str(override))
    stand_in(package_dir)
    stand_in(_user_dir())
    found = store.resolve()
    assert (found.source, found.path) == ("override", override)


def test_R3_T10_empty_override_is_the_only_place_consulted(store, stand_in, package_dir, tmp_path, monkeypatch):
    override = tmp_path / "empty-override"
    override.mkdir()
    monkeypatch.setenv("CFAB_MODEL_DIR", str(override))
    stand_in(package_dir)
    stand_in(_user_dir())
    with pytest.raises(store.ModelNotFoundError) as info:
        store.resolve()
    assert "CFAB_MODEL_DIR" in str(info.value)


def test_R3_T10_unusable_override_names_a_fetch_into_it(store, package_dir, tmp_path, monkeypatch):
    override = tmp_path / "empty-override"
    override.mkdir()
    monkeypatch.setenv("CFAB_MODEL_DIR", str(override))
    with pytest.raises(store.ModelNotFoundError) as info:
        store.resolve()
    message = str(info.value)
    assert f"cfab model fetch --dest {override}" in message
    assert "unset CFAB_MODEL_DIR" in message


def test_R3_T11_incomplete_override_does_not_fall_through(store, stand_in, package_dir, tmp_path, monkeypatch):
    override = stand_in(tmp_path / "half-override", only="model.onnx")
    monkeypatch.setenv("CFAB_MODEL_DIR", str(override))
    stand_in(_user_dir())
    with pytest.raises(store.ModelNotFoundError) as info:
        store.resolve()
    assert "CFAB_MODEL_DIR" in str(info.value)


def test_R3_T12_absent_override_directory_is_not_created(store, stand_in, package_dir, tmp_path, monkeypatch):
    absent = tmp_path / "absent"
    monkeypatch.setenv("CFAB_MODEL_DIR", str(absent))
    stand_in(_user_dir())
    with pytest.raises(store.ModelNotFoundError):
        store.resolve()
    assert not absent.exists()


def test_R3_T13_empty_override_string_is_treated_as_unset(store, stand_in, package_dir, monkeypatch):
    monkeypatch.setenv("CFAB_MODEL_DIR", "")
    stand_in(_user_dir())
    assert store.resolve().source == "user"


def test_R3_T14_missing_tokenizer_makes_location_unusable(store, stand_in, package_dir, no_override):
    stand_in(package_dir, only="model.onnx")
    stand_in(_user_dir())
    assert store.resolve().source == "user"


def test_R3_T15_model_one_byte_short_makes_location_unusable(store, stand_in, package_dir, no_override):
    stand_in(package_dir, sizes={"model.onnx": len(STAND_IN["model.onnx"]) - 1})
    stand_in(_user_dir())
    assert store.resolve().source == "user"


def test_R3_T16_model_one_byte_long_makes_location_unusable(store, stand_in, package_dir, no_override):
    stand_in(package_dir, sizes={"model.onnx": len(STAND_IN["model.onnx"]) + 1})
    stand_in(_user_dir())
    assert store.resolve().source == "user"


def test_R3_T17_resolution_hashes_nothing(store, stand_in, package_dir, no_override, monkeypatch):
    stand_in(_user_dir(), content=b"different-bytes-entirely-xxxxxxxxxx")

    def _no_hash(*_a, **_k):
        raise AssertionError("resolve() must not hash")

    monkeypatch.setattr(hashlib, "sha256", _no_hash)
    assert store.resolve().source == "user"


def test_R3_T18_resolution_opens_no_socket(store, stand_in, package_dir, no_override, monkeypatch):
    attempts: list = []

    def _refuse(*args, **_kwargs):
        attempts.append(args)
        raise OSError("network disabled in test")

    monkeypatch.setattr(socket.socket, "connect", _refuse)
    monkeypatch.setattr(socket, "create_connection", _refuse)
    stand_in(_user_dir())
    assert store.resolve().source == "user"
    for name in STAND_IN:
        (_user_dir() / name).unlink()
    with pytest.raises(store.ModelNotFoundError):
        store.resolve()
    assert attempts == []


def test_R3_T19_hugging_face_cache_is_never_consulted(store, package_dir, no_override, tmp_path, monkeypatch):
    home = tmp_path / "home"
    monkeypatch.setenv("HOME", str(home))
    snap = (home / ".cache" / "huggingface" / "hub" / "models--sentence-transformers--all-MiniLM-L6-v2"
            / "snapshots" / "1110a243fdf4706b3f48f1d95db1a4f5529b4d41")
    (snap / "onnx").mkdir(parents=True)
    for f in store.MODEL_FILES:
        with open(snap / f.name, "wb") as fh:
            fh.truncate(f.size)
    with open(snap / "onnx" / "model.onnx", "wb") as fh:
        fh.truncate(store.MODEL_FILES[0].size)
    with pytest.raises(store.ModelNotFoundError):
        store.resolve()


def test_R3_T20_per_user_location_ignores_cfab_dir(store, tmp_path, monkeypatch):
    xdg = tmp_path / "xdg-data-explicit"
    monkeypatch.setenv("XDG_DATA_HOME", str(xdg))
    monkeypatch.setenv("CFAB_DIR", str(tmp_path / "a"))
    first = store.user_model_dir()
    monkeypatch.setenv("CFAB_DIR", str(tmp_path / "b"))
    second = store.user_model_dir()
    assert first == second == xdg / "cfab" / "models" / MODEL


def test_R3_T21_per_user_location_is_reread_each_call(store, tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "x1"))
    first = store.user_model_dir()
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "x2"))
    second = store.user_model_dir()
    assert first.is_relative_to(tmp_path / "x1")
    assert second.is_relative_to(tmp_path / "x2")


def test_R3_T22_package_side_location_is_inside_the_package(store):
    import cfab_cli

    expected = Path(cfab_cli.__file__).resolve().parent / "models" / MODEL
    existed = expected.exists()
    assert store.package_model_dir() == expected
    assert expected.exists() == existed


def test_R3_T23_lookup_walk_reports_every_location(store, stand_in, package_dir, no_override):
    stand_in(package_dir, only="tokenizer.json")
    stand_in(_user_dir(), sizes={"model.onnx": 3})
    walk = list(store.candidates())
    assert [c.source for c in walk] == ["override", "package", "user"]
    assert all(c.usable is False for c in walk)
    assert walk[1].path == package_dir and walk[2].path == _user_dir()
    assert "CFAB_MODEL_DIR" in walk[0].detail and "not set" in walk[0].detail
    assert "model.onnx" in walk[1].detail and "missing" in walk[1].detail
    assert "model.onnx" in walk[2].detail and "size" in walk[2].detail


def test_R3_T24_isolation_hides_a_developer_style_home(store, stand_in, tmp_path, monkeypatch):
    home2 = tmp_path / "home2"
    monkeypatch.setenv("HOME", str(home2))
    stand_in(home2 / ".local" / "share" / "cfab" / "models" / MODEL)
    with pytest.raises(store.ModelNotFoundError):
        store.resolve()


def test_R3_T25_package_side_model_directory_is_git_ignored():
    lines = (REPO_ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert "cfab/cfab-cli/cfab_cli/models/" in lines
    proc = subprocess.run(
        ["git", "check-ignore", "-q", "cfab/cfab-cli/cfab_cli/models/all-MiniLM-L6-v2/model.onnx"],
        cwd=str(REPO_ROOT),
    )
    assert proc.returncode == 0
