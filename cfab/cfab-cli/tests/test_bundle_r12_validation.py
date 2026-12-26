"""open_bundle: every rejection rule for an untrusted bundle."""

from __future__ import annotations

import json
import zipfile
from pathlib import Path

import pytest

from tests.bundle_support import (  # noqa: F401
    clean_bundle_env, file_item, lie_about_size, make_bundle, read_zip, tamper, tree_bytes, zip_items,
)

OVERVIEW = "projects/alpha/knowledge/overview.md"


@pytest.fixture
def valid(cfab_dir: Path, tmp_path: Path) -> Path:
    (tmp_path / "bundles").mkdir()
    return make_bundle(cfab_dir, tmp_path / "bundles" / "valid.zip")


@pytest.fixture
def bad(tmp_path: Path) -> Path:
    (tmp_path / "bundles").mkdir(exist_ok=True)
    return tmp_path / "bundles" / "bad.zip"


def _open(path: Path):
    from cfab_cli.engine import bundle

    return bundle.open_bundle(path)


def _rejected(path: Path, *needles: str):
    from cfab_cli.validation.errors import ValidationError

    with pytest.raises(ValidationError) as info:
        _open(path)
    assert info.value.code == "VALIDATION_ERROR"
    for needle in needles:
        assert needle in info.value.message
    return info.value


def test_R14_T1_fr12_valid_bundle_passes(valid: Path):
    assert [p.id for p in _open(valid).manifest.projects] == ["alpha"]


def test_R14_T2_fr12_not_a_zip_is_rejected(bad: Path):
    bad.write_bytes(b"hello, not a zip")
    _rejected(bad)


def test_R14_T3_fr12_missing_manifest_is_rejected(valid: Path, bad: Path):
    from tests.bundle_support import build_zip

    build_zip(bad, [(i.filename, d) for i, d in zip_items(valid) if i.filename != "manifest.json"])
    _rejected(bad, "manifest.json")


def test_R14_T4_fr12_manifest_failing_schema_is_rejected(valid: Path, bad: Path):
    _rejected(tamper(valid, bad, manifest=lambda m: m.pop("files") and None))


def test_R14_T5_fr12_foreign_format_is_rejected(valid: Path, bad: Path):
    _rejected(tamper(valid, bad, manifest=lambda m: m.update(format="other-bundle")))


def test_R14_T6_fr12_higher_store_schema_version_is_rejected(valid: Path, bad: Path):
    error = _rejected(tamper(valid, bad, manifest=lambda m: m.update(store_schema_version=2)), "2", "1")
    assert "update cfab on this machine" in error.message.lower()


def _newer_format_version() -> int:
    from cfab_cli.engine import bundle

    return bundle.FORMAT_VERSION + 1


def test_R14_T7_fr12_higher_format_version_is_rejected(valid: Path, bad: Path):
    newer = _newer_format_version()
    error = _rejected(tamper(valid, bad, manifest=lambda m: m.update(format_version=newer)),
                      str(newer), str(newer - 1))
    assert "update cfab on this machine" in error.message.lower()


def test_R14_T8_fr12_equal_or_lower_store_schema_version_is_accepted(valid: Path, bad: Path):
    _open(tamper(valid, bad, manifest=lambda m: m.update(store_schema_version=1)))
    _open(tamper(valid, bad.with_name("lower.zip"), manifest=lambda m: m.update(store_schema_version=0)))


def test_R14_T9_fr12_cfab_version_is_never_compared(valid: Path, bad: Path):
    _open(tamper(valid, bad, manifest=lambda m: m.update(cfab_version="99.0.0")))


@pytest.mark.parametrize("name", ["/etc/evil"])
def test_R14_T10_fr12_absolute_entry_name_is_rejected(valid: Path, bad: Path, name: str):
    _rejected(tamper(valid, bad, add=[(name, b"evil")]))


def test_R14_T11_fr12_drive_letter_entry_name_is_rejected(valid: Path, bad: Path):
    _rejected(tamper(valid, bad, add=[("C:/evil.md", b"evil")]))


def test_R14_T12_fr12_backslash_entry_name_is_rejected(valid: Path, bad: Path):
    _rejected(tamper(valid, bad, add=[("projects\\alpha\\knowledge\\x.md", b"evil")]))


def test_R14_T13_fr12_dot_dot_entry_name_is_rejected(valid: Path, bad: Path):
    _rejected(tamper(valid, bad, add=[("projects/alpha/knowledge/../../../escape.md", b"evil")]))


def test_R14_T14_fr12_symlink_entry_is_rejected(valid: Path, bad: Path):
    data = read_zip(valid)[OVERVIEW]
    info = zipfile.ZipInfo(OVERVIEW)
    info.external_attr = 0o120777 << 16
    _rejected(tamper(valid, bad, drop=[OVERVIEW], add=[(info, data)]))


def test_R14_T15_fr12_duplicate_entry_name_is_rejected(valid: Path, bad: Path):
    _rejected(tamper(valid, bad, add=[(OVERVIEW, read_zip(valid)[OVERVIEW])]))


def test_R14_T16_fr12_directory_entries_are_ignored(valid: Path, bad: Path):
    _open(tamper(valid, bad, add=[("projects/alpha/knowledge/", b""), ("planning/epics/", b"")]))


def test_R14_T17_fr12_unlisted_entry_is_rejected(valid: Path, bad: Path):
    _rejected(tamper(valid, bad, add=[("projects/alpha/knowledge/systems/extra.md", b"# x\n")], list_added=False))


def test_R14_T18_fr12_listed_entry_missing_from_zip_is_rejected(valid: Path, bad: Path):
    _rejected(tamper(valid, bad, drop=[OVERVIEW]))


def test_R14_T19_fr12_content_disagreeing_with_sections_is_rejected(cfab_dir: Path, tmp_path: Path):
    knowledge_only = make_bundle(cfab_dir, tmp_path / "k.zip", planning=False)
    bad = tamper(knowledge_only, tmp_path / "bad.zip", manifest=lambda m: m.update(content=["knowledge", "planning"]))
    _rejected(bad)


def test_R14_T20_fr12_sha256_mismatch_is_rejected(valid: Path, bad: Path):
    data = bytearray(read_zip(valid)[OVERVIEW])
    data[0] ^= 0x01
    _rejected(tamper(valid, bad, replace={OVERVIEW: bytes(data)}))


def test_R14_T21_fr12_size_mismatch_is_rejected(valid: Path, bad: Path):
    def grow(m):
        m["files"][OVERVIEW]["size"] += 1

    _rejected(tamper(valid, bad, manifest=grow))


def test_R14_T22_fr12_unsafe_project_id_is_rejected(valid: Path, bad: Path):
    items = [(i.filename, d) for i, d in zip_items(valid)]
    manifest = json.loads(dict(items)["manifest.json"])
    manifest["projects"][0]["id"] = ".hidden"
    renamed = []
    for name, data in items:
        if name == "manifest.json":
            continue
        new = name.replace("projects/alpha/", "projects/.hidden/", 1)
        renamed.append((new, data))
    manifest["files"] = {n.replace("projects/alpha/", "projects/.hidden/", 1): v for n, v in manifest["files"].items()}
    from tests.bundle_support import build_zip

    build_zip(bad, renamed + [("manifest.json", json.dumps(manifest).encode())])
    _rejected(bad)


def test_R14_T23_fr12_project_listed_twice_is_rejected(valid: Path, bad: Path):
    _rejected(tamper(valid, bad, manifest=lambda m: m["projects"].append(dict(m["projects"][0]))))


def test_R14_T24_fr12_unsafe_integration_id_is_rejected(cfab_dir: Path, tmp_path: Path):
    valid = make_bundle(cfab_dir, tmp_path / "i.zip", with_integration=True)

    def rename(m):
        m["integrations"][0]["id"] = "a/b"

    _rejected(tamper(valid, tmp_path / "bad.zip", manifest=rename))


def test_R14_T25_fr12_entry_outside_layout_is_rejected(valid: Path, bad: Path):
    _rejected(tamper(valid, bad, add=[("extras/readme.txt", b"hi")]))


def test_R14_T26_fr12_knowledge_entry_not_allow_listed_is_rejected(valid: Path, bad: Path):
    from cfab_cli.engine import bundle

    name = "projects/alpha/knowledge/systems/CANDIDATES.json"
    data = b'{"candidates": []}\n'
    entries = {**read_zip(valid), name: data}

    def rehash(m):
        m["projects"][0]["content_hash"] = bundle.bundle_project_hash(entries, "alpha")

    _rejected(tamper(valid, bad, add=[(name, data)], manifest=rehash))


def test_R14_T27_fr12_planning_runtime_artifact_is_rejected(valid: Path, bad: Path):
    _rejected(tamper(valid, bad, add=[("planning/epics/e1/epic.json.lock", b"")]))


def test_R14_T28_fr12_project_content_hash_mismatch_is_rejected(valid: Path, bad: Path):
    _rejected(tamper(valid, bad, manifest=lambda m: m["projects"][0].update(content_hash="sha256:" + "0" * 64)))


def test_R14_T29_fr12_integration_content_hash_mismatch_is_rejected(cfab_dir: Path, tmp_path: Path):
    valid = make_bundle(cfab_dir, tmp_path / "i.zip", with_integration=True)
    _open(valid)
    bad = tamper(valid, tmp_path / "bad.zip",
                 manifest=lambda m: m["integrations"][0].update(content_hash="sha256:" + "0" * 64))
    _rejected(bad)


def _entry_count(path: Path) -> int:
    return len([i for i, _ in zip_items(path) if not i.is_dir()])


def _total_size(path: Path) -> int:
    return sum(i.file_size for i, _ in zip_items(path) if not i.is_dir())


def test_R14_T30_fr12_entry_count_over_lowered_cap_is_rejected(valid: Path, monkeypatch):
    from cfab_cli.engine import bundle

    monkeypatch.setenv("CFAB_BUNDLE_MAX_ENTRIES", str(_entry_count(valid) - 1))
    from cfab_cli.validation.errors import ValidationError

    with pytest.raises(ValidationError):
        bundle.open_bundle(valid, bundle.limits())


def test_R14_T31_fr12_entry_count_at_lowered_cap_passes(valid: Path, monkeypatch):
    from cfab_cli.engine import bundle

    monkeypatch.setenv("CFAB_BUNDLE_MAX_ENTRIES", str(_entry_count(valid)))
    bundle.open_bundle(valid, bundle.limits())


def test_R14_T32_fr12_total_bytes_over_lowered_cap_are_rejected(valid: Path, monkeypatch):
    from cfab_cli.engine import bundle
    from cfab_cli.validation.errors import ValidationError

    monkeypatch.setenv("CFAB_BUNDLE_MAX_BYTES", str(_total_size(valid) - 1))
    with pytest.raises(ValidationError):
        bundle.open_bundle(valid, bundle.limits())


def test_R14_T33_fr12_total_bytes_at_lowered_cap_pass(valid: Path, monkeypatch):
    from cfab_cli.engine import bundle

    monkeypatch.setenv("CFAB_BUNDLE_MAX_BYTES", str(_total_size(valid)))
    bundle.open_bundle(valid, bundle.limits())


def test_R14_T34_fr12_entry_larger_than_declared_is_stopped_while_reading(valid: Path, bad: Path, monkeypatch):
    from cfab_cli.engine import bundle
    from cfab_cli.validation.errors import ValidationError

    lie_about_size(valid, bad, OVERVIEW, b"x" * 5000, 10)
    declared = sum(i.file_size for i, _ in [(i, None) for i in zipfile.ZipFile(bad).infolist()] if not i.is_dir())
    monkeypatch.setenv("CFAB_BUNDLE_MAX_BYTES", str(declared + 100))
    consumed = []
    real_read = zipfile.ZipExtFile.read

    def counting_read(self, n=-1):
        data = real_read(self, n)
        consumed.append(len(data))
        return data

    monkeypatch.setattr(zipfile.ZipExtFile, "read", counting_read)
    with pytest.raises(ValidationError):
        bundle.open_bundle(bad, bundle.limits())
    assert sum(consumed) <= declared + 100 + bundle.READ_CHUNK


@pytest.mark.parametrize("which", ["valid", "sha_mismatch"])
def test_R14_T35_fr12_open_bundle_writes_nothing(cfab_dir: Path, valid: Path, bad: Path, which: str):
    from cfab_cli.validation.errors import ValidationError

    target = valid
    if which == "sha_mismatch":
        data = bytearray(read_zip(valid)[OVERVIEW])
        data[0] ^= 0x01
        target = tamper(valid, bad, replace={OVERVIEW: bytes(data)})
    store_before, dir_before = tree_bytes(cfab_dir), tree_bytes(target.parent)
    try:
        _open(target)
    except ValidationError:
        pass
    assert tree_bytes(cfab_dir) == store_before
    assert tree_bytes(target.parent) == dir_before


PROJECT_JSON = "projects/alpha/project.json"


def _with_entry(valid: Path, bad: Path, name: str, value) -> Path:
    data = value if isinstance(value, bytes) else (json.dumps(value, indent=2) + "\n").encode()
    return tamper(valid, bad, replace={name: data},
                  manifest=lambda m: m["files"].__setitem__(name, file_item(data)))


def _project_json(valid: Path) -> dict:
    return json.loads(read_zip(valid)[PROJECT_JSON])


@pytest.mark.parametrize("value", [
    "list", "no_id", "other_id", "name", "indexed_at", "git_remote", "path_not_a_string", b"{not json",
])
def test_R14_T25_fr12_project_json_that_is_not_the_described_entry_is_rejected(valid: Path, bad: Path, value):
    entry = _project_json(valid)
    changed = {
        "list": [entry],
        "no_id": {k: v for k, v in entry.items() if k != "id"},
        "other_id": {**entry, "id": "victim"},
        "name": {**entry, "display_name": "Someone Else"},
        "indexed_at": {**entry, "indexed_at": "2030-01-01T00:00:00Z"},
        "git_remote": {**entry, "git_remote": "git@example.com:o/other.git"},
        "path_not_a_string": {**entry, "path": ["a"]},
    }.get(value, value)
    error = _rejected(_with_entry(valid, bad, PROJECT_JSON, changed), "project.json")
    assert error.details["rule"] == "project_entry"


def test_R14_T26_fr12_index_json_carrying_a_machine_path_is_rejected(valid: Path, bad: Path):
    name = "projects/alpha/knowledge/index.json"
    index = json.loads(read_zip(valid)[name])
    tampered = _with_entry(valid, bad, name, {**index, "path": "/home/someone/repo"})
    tampered = tamper(tampered, bad.with_name("rehashed.zip"), manifest=lambda m: _rehash(m, tampered))
    _rejected(tampered, "index.json")


def _rehash(manifest: dict, path: Path) -> None:
    from cfab_cli.engine import bundle

    entries = read_zip(path)
    pairs = bundle.bundle_project_pairs(entries, "alpha")
    manifest["projects"][0]["content_hash"] = bundle.content_hash(pairs)


@pytest.mark.parametrize("name, value", [
    ("planning/epics.json", {"version": "1.0", "epics": [{"slug": "e1"}, {"slug": "../../..", "name": "Harmless"}]}),
    ("planning/epics/e1/epic.json", {"slug": "e1", "features": [{"slug": "/etc"}]}),
    ("planning/epics/e1/epic.json", {"slug": "e1", "quests": [{"quest_slug": "a/b"}]}),
])
def test_R14_T27_fr12_planning_registry_with_an_unsafe_slug_is_rejected(valid: Path, bad: Path, name, value):
    def edit(m):
        data = (json.dumps(value, indent=2) + "\n").encode()
        m["files"][name] = file_item(data)
        m["planning"]["bytes"] += len(data) - len(read_zip(valid)[name])

    data = (json.dumps(value, indent=2) + "\n").encode()
    error = _rejected(tamper(valid, bad, replace={name: data}, manifest=edit), "unsafe slug")
    assert error.details["rule"] == "unsafe_slug"


def test_R14_T27_fr12_project_index_with_an_unsafe_system_slug_is_rejected(valid: Path, bad: Path):
    name = "projects/alpha/knowledge/index.json"
    tampered = _with_entry(valid, bad, name, {"files": [], "components": [], "systems": [{"slug": ".."}]})
    tampered = tamper(tampered, bad.with_name("rehashed.zip"), manifest=lambda m: _rehash(m, tampered))
    _rejected(tampered, "unsafe slug")


def test_R14_T19_fr12_planning_content_without_planning_entries_is_rejected(valid: Path, bad: Path):
    planning = [n for n in read_zip(valid) if n.startswith("planning/")]
    _rejected(tamper(valid, bad, drop=planning,
                     manifest=lambda m: [m["files"].pop(n) for n in planning] and None), "planning")


def test_R14_T19_fr12_planning_counts_disagreeing_with_entries_are_rejected(valid: Path, bad: Path):
    _rejected(tamper(valid, bad, manifest=lambda m: m["planning"].update(file_count=m["planning"]["file_count"] + 1)),
              "planning")


def test_R14_T7_fr12_newer_manifest_that_fails_this_schema_names_both_versions(valid: Path, bad: Path):
    version = _newer_format_version()

    def newer(m):
        m["format_version"] = version
        m.pop("files")

    error = _rejected(tamper(valid, bad, manifest=newer), str(version), str(version - 1))
    assert "update cfab on this machine" in error.message.lower()
