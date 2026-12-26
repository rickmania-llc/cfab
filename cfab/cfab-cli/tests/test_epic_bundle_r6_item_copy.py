"""cfab export --epic: each selected folder is copied byte for byte; skips are reported, nothing else is read."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from tests.bundle_support import (  # noqa: F401
    EPIC_DESCRIPTION, clean_bundle_env, envelope, epic_path, export_epic, ok, preview, put_text, read_zip,
    seed_epic_source, tree_bytes, zip_manifest,
)

ITEMS = {"epic/features/f/": "features/f", "epic/quests/q1/": "quests/q1", "epic/quests/q2/": "quests/q2"}


@pytest.fixture
def source(cfab_dir: Path, tmp_path: Path) -> Path:
    root = tmp_path / "source"
    root.mkdir()
    seed_epic_source(root)
    return root


def _export(source: Path, tmp_path: Path, *flags) -> tuple[dict, dict]:
    out = tmp_path / "x.zip"
    data = ok(export_epic(source, out, *(flags or ("--features", "f"))))["data"]
    return data, read_zip(out)


def _skipped_paths(data: dict) -> dict:
    return {s["path"]: s["reason"] for s in data["skipped_files"]}


def test_R2_T1_fr6_feature_export_bundles_the_feature_and_its_quests_byte_for_byte(source: Path, tmp_path: Path):
    _data, entries = _export(source, tmp_path)
    epic = epic_path(source)
    expected = {}
    for prefix, folder in ITEMS.items():
        for rel, data in tree_bytes(epic / folder).items():
            if not rel.endswith(".lock"):
                expected[prefix + rel] = data
    assert {n: d for n, d in entries.items() if n.startswith(tuple(ITEMS))} == expected
    assert entries["epic/features/f/factory-runs/r1/qc-report.md"] == b"# QC\n\nAll good.\n"


def test_R2_T13_fr6_shard_with_a_home_path_is_bundled_unchanged(source: Path, tmp_path: Path):
    shard = put_text(epic_path(source) / "quests" / "q1" / "shards" / "s.md", "see /home/someone/project/src/x.py\n")
    data, entries = _export(source, tmp_path)
    assert entries["epic/quests/q1/shards/s.md"] == shard.read_bytes()
    assert not {"rewrites_total", "residue", "residue_count"} & set(data)


def test_R2_T14_fr6_runtime_artifacts_are_skipped_and_reported(source: Path, tmp_path: Path):
    feature = epic_path(source) / "features" / "f"
    put_text(feature / "feature.json.lock", "")
    put_text(feature / "notes.tmp", "tmp\n")
    data, entries = _export(source, tmp_path)
    assert "epic/features/f/feature.json.lock" not in entries and "epic/features/f/notes.tmp" not in entries
    skipped = _skipped_paths(data)
    for path in ("planning/epics/E/features/f/feature.json.lock", "planning/epics/E/features/f/notes.tmp"):
        assert skipped[path]


def test_R2_T15_fr6_symlink_is_skipped_never_followed_and_reported(source: Path, tmp_path: Path):
    outside = put_text(tmp_path / "outside" / "secret.md", "SECRET-OUTSIDE\n")
    (epic_path(source) / "features" / "f" / "link.md").symlink_to(outside)
    data, entries = _export(source, tmp_path)
    assert "epic/features/f/link.md" not in entries
    assert not [n for n, d in entries.items() if b"SECRET-OUTSIDE" in d]
    assert _skipped_paths(data)["planning/epics/E/features/f/link.md"]


def test_R2_T16_fr6_skip_in_a_quest_folder_is_reported_under_quests(source: Path, tmp_path: Path):
    put_text(epic_path(source) / "quests" / "q1" / "quest.json.lock", "")
    data, _entries = _export(source, tmp_path)
    assert "planning/epics/E/quests/q1/quest.json.lock" in _skipped_paths(data)


def test_R2_T17_fr6_unselected_items_are_never_bundled(source: Path, tmp_path: Path):
    put_text(epic_path(source) / "features" / "g" / "rds" / "1-g.md", "# g\n")
    _data, entries = _export(source, tmp_path)
    assert not [n for n in entries if n.startswith(("epic/features/g/", "epic/quests/q3/"))]
    outside = {n for n in entries if not n.startswith(tuple(ITEMS))}
    assert outside == {"manifest.json", "epic/epic.json", "epic/description.md"}


def test_R2_T18_fr6_description_is_bundled_byte_for_byte(source: Path, tmp_path: Path):
    _data, entries = _export(source, tmp_path)
    assert entries["epic/description.md"] == EPIC_DESCRIPTION.encode()


def test_R2_T19_fr6_missing_description_is_not_bundled(source: Path, tmp_path: Path):
    (epic_path(source) / "description.md").unlink()
    _data, entries = _export(source, tmp_path)
    assert "epic/description.md" not in entries


def test_R2_T20_fr6_symlinked_description_is_not_bundled(source: Path, tmp_path: Path):
    outside = put_text(tmp_path / "outside" / "desc.md", "OUTSIDE-DESCRIPTION\n")
    description = epic_path(source) / "description.md"
    description.unlink()
    description.symlink_to(outside)
    _data, entries = _export(source, tmp_path)
    assert "epic/description.md" not in entries
    assert not [n for n, d in entries.items() if b"OUTSIDE-DESCRIPTION" in d]


def _refine_f(source: Path, stamp: str) -> None:
    """Rewrite f the way a write verb does: each file replaced atomically, never edited in place."""
    folder = epic_path(source) / "features" / "f"
    data = json.loads((folder / "feature.json").read_text(encoding="utf-8"))
    data["updated_at"] = stamp
    for name, text in (("feature.json", json.dumps(data, indent=2) + "\n"), ("description.md", f"# F\n\n{stamp}\n")):
        tmp = folder / f".{name}.tmp-write"
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, folder / name)


def _export_module():
    from cfab_cli.verbs import bundle_export

    return bundle_export


def _write_during_copy(monkeypatch, source: Path, times: int) -> list:
    bundle_export = _export_module()
    copies = []
    real = bundle_export._export_epic_item

    def copy(zf, state, folder, entry_name):
        result = real(zf, state, folder, entry_name)
        if folder.name == "f" and len(copies) < times:
            copies.append(folder)
            _refine_f(source, f"2031-01-01T00:00:{len(copies):02d}Z")
        return result

    monkeypatch.setattr(bundle_export, "_export_epic_item", copy)
    return copies


def _assert_one_state(out: Path, stamp: str) -> None:
    entries = read_zip(out)
    row = next(r for r in zip_manifest(out)["epic"]["features"] if r["slug"] == "f")
    assert json.loads(entries["epic/features/f/feature.json"])["updated_at"] == row["updated_at"] == stamp
    assert entries["epic/features/f/description.md"] == f"# F\n\n{stamp}\n".encode()


def test_R2_T60_fr6_write_during_the_copy_is_exported_whole_and_previews(
        cfab_dir: Path, source: Path, tmp_path: Path, monkeypatch):
    copies = _write_during_copy(monkeypatch, source, times=1)
    out = tmp_path / "x.zip"
    ok(export_epic(source, out, "--features", "f"))
    assert len(copies) == 1
    _assert_one_state(out, "2031-01-01T00:00:01Z")
    ok(preview(cfab_dir, out))


def test_R2_T61_fr6_write_between_selection_and_copy_is_exported_whole(
        cfab_dir: Path, source: Path, tmp_path: Path, monkeypatch):
    bundle_export = _export_module()
    real = bundle_export._select_epic
    calls = []

    def select(store, opts):
        selection = real(store, opts)
        calls.append(selection)
        if len(calls) == 1:
            _refine_f(source, "2031-02-02T00:00:00Z")
        return selection

    monkeypatch.setattr(bundle_export, "_select_epic", select)
    out = tmp_path / "x.zip"
    ok(export_epic(source, out, "--features", "f"))
    assert len(calls) == 2
    _assert_one_state(out, "2031-02-02T00:00:00Z")
    ok(preview(cfab_dir, out))


def test_R2_T62_fr6_store_that_keeps_changing_fails_the_export_and_writes_nothing(
        source: Path, tmp_path: Path, monkeypatch):
    bundle_export = _export_module()
    _write_during_copy(monkeypatch, source, times=bundle_export.EPIC_EXPORT_ATTEMPTS)
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    result = export_epic(source, out_dir / "x.zip", "--features", "f")
    assert result.exit_code == 1, result.stdout
    error = envelope(result)["error"]
    assert error["code"] == "PRECONDITION_ERROR", error
    assert error["details"] == {"epic": "E", "attempts": bundle_export.EPIC_EXPORT_ATTEMPTS, "rule": "store_changed"}
    assert list(out_dir.iterdir()) == []


def test_R2_T63_fr6_file_moved_aside_by_a_writer_during_the_copy_is_retried(
        cfab_dir: Path, source: Path, tmp_path: Path, monkeypatch):
    bundle_export = _export_module()
    real = bundle_export._add_file
    target = epic_path(source) / "features" / "f" / "feature.json"
    gaps = []

    def add_file(zf, state, name, path):
        if path == target and not gaps:
            gaps.append(path)
            os.replace(target, target.with_name("feature.json.bak"))
            try:
                return real(zf, state, name, path)
            finally:
                os.replace(target.with_name("feature.json.bak"), target)
                _refine_f(source, "2031-03-03T00:00:00Z")
        return real(zf, state, name, path)

    monkeypatch.setattr(bundle_export, "_add_file", add_file)
    out = tmp_path / "x.zip"
    ok(export_epic(source, out, "--features", "f"))
    assert len(gaps) == 1
    _assert_one_state(out, "2031-03-03T00:00:00Z")
    ok(preview(cfab_dir, out))
