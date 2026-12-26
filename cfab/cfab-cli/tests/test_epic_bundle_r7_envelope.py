"""cfab export --epic: the filtered epic.json, the manifest's epic section, the envelope and encryption."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path

import pytest

from tests.bundle_support import (  # noqa: F401
    clean_bundle_env, decrypt_inner, edit_json, epic_path, export_epic, ok, read_zip, seed_epic_source,
    zip_items, zip_manifest,
)

ENVELOPE_KEYS = {"out", "content", "epic", "features", "quests", "quests_added", "depends_on_not_selected",
                 "skipped_files", "bytes_uncompressed", "warnings", "encrypted", "password"}


@pytest.fixture
def source(cfab_dir: Path, tmp_path: Path) -> Path:
    root = tmp_path / "source"
    root.mkdir()
    seed_epic_source(root)
    return root


@pytest.fixture
def out_dir(tmp_path: Path) -> Path:
    path = tmp_path / "out"
    path.mkdir()
    return path


def _read(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def test_R2_T21_fr7_bundled_epic_json_is_filtered_and_keeps_every_other_key(source: Path, out_dir: Path):
    epic_json = epic_path(source) / "epic.json"
    edit_json(epic_json, lambda d: d.update(related_projects=["cfab"], owner="team-a"))
    ok(export_epic(source, out_dir / "x.zip", "--features", "f"))
    local = _read(epic_json)
    bundled = json.loads(read_zip(out_dir / "x.zip")["epic/epic.json"])
    assert [e["slug"] for e in bundled["features"]] == ["f"]
    assert [e["slug"] for e in bundled["quests"]] == ["q1", "q2"]
    for key in ("slug", "name", "status", "created_at", "updated_at", "related_projects", "owner"):
        assert bundled[key] == local[key]
    assert set(bundled) == set(local)
    assert bundled["features"] == [e for e in local["features"] if e["slug"] == "f"]
    assert bundled["quests"] == [e for e in local["quests"] if e["slug"] in ("q1", "q2")]


def test_R2_T22_fr7_manifest_epic_section_takes_fields_from_json_and_counts_from_the_walk(source: Path, out_dir: Path):
    ok(export_epic(source, out_dir / "x.zip", "--features", "f"))
    manifest = zip_manifest(out_dir / "x.zip")
    epic = manifest["epic"]
    assert (epic["slug"], epic["name"]) == ("E", "Epic E")
    feature = _read(epic_path(source) / "features" / "f" / "feature.json")
    row = epic["features"][0]
    assert (row["name"], row["status"], row["updated_at"]) == (feature["name"], feature["status"],
                                                                feature["updated_at"])
    for item in epic["features"] + epic["quests"]:
        kind = "features" if item in epic["features"] else "quests"
        prefix = f"epic/{kind}/{item['slug']}/"
        entries = {n: f for n, f in manifest["files"].items() if n.startswith(prefix)}
        assert item["file_count"] == len(entries)
        assert item["bytes"] == sum(f["size"] for f in entries.values())


def test_R2_T23_fr7_envelope_carries_every_field(source: Path, out_dir: Path):
    data = ok(export_epic(source, out_dir / "x.zip", "--features", "f"))["data"]
    assert set(data) == ENVELOPE_KEYS
    assert data["content"] == ["epic"]
    assert data["epic"] == {"slug": "E", "name": "Epic E"}
    assert all(set(f) == {"slug", "files", "bytes"} for f in data["features"])
    assert all(set(q) == {"slug", "files", "bytes", "required_by"} for q in data["quests"])
    assert data["encrypted"] is False and data["password"] is None


def test_R2_T24_fr7_bytes_uncompressed_is_the_total_of_every_entry(source: Path, out_dir: Path):
    data = ok(export_epic(source, out_dir / "x.zip", "--features", "f"))["data"]
    assert data["bytes_uncompressed"] == sum(info.file_size for info, _d in zip_items(out_dir / "x.zip"))
    assert data["warnings"] == []


def test_R2_T25_fr7_encrypt_wraps_one_aes_entry_matching_the_plain_files_table(source: Path, out_dir: Path):
    import pyzipper

    ok(export_epic(source, out_dir / "p.zip", "--features", "f"))
    data = ok(export_epic(source, out_dir / "e.zip", "--features", "f", "--encrypt"))["data"]
    assert data["encrypted"] is True and isinstance(data["password"], str) and data["password"]
    with pyzipper.AESZipFile(out_dir / "e.zip") as zf:
        infos = zf.infolist()
    assert len(infos) == 1 and infos[0].flag_bits & 0x1
    inner = decrypt_inner(out_dir / "e.zip", data["password"], out_dir.parent / "inner.zip")
    assert zip_manifest(inner)["files"] == zip_manifest(out_dir / "p.zip")["files"]


def test_R2_T26_fr7_password_appears_only_in_the_envelope(source: Path, out_dir: Path):
    result = export_epic(source, out_dir / "e.zip", "--features", "f", "--encrypt")
    password = ok(result)["data"]["password"]
    assert password.encode() not in (out_dir / "e.zip").read_bytes()
    inner = decrypt_inner(out_dir / "e.zip", password, out_dir.parent / "inner.zip")
    for name, data in read_zip(inner).items():
        assert password.encode() not in data, name
    names = [p.name for p in out_dir.iterdir()] + [p.name for p in Path(tempfile.gettempdir()).iterdir()]
    assert not [n for n in names if password in n]
    assert password not in result.stderr
