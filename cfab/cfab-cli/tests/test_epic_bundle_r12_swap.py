"""The epic tree swap: the epics.json upsert, its lock set and crash recovery at every checkpoint."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from tests.bundle_support import (  # noqa: F401
    Crash, clean_bundle_env, crash_at, invoke, put_text, tree_bytes, tree_without_locks, write_json_file,
)

CHECKPOINTS = ["staged", "marker-written", "record-written", "old-moved", "new-moved",
               "registry-committed", "derived", "marker-cleared", "old-removed", "record-cleared"]
TARGET = "planning/epics/E"
STAGED = {"epic.json": '{"slug": "E", "name": "New E"}\n', "features/f/feature.json": '{"slug": "f"}\n'}
ENTRY = {"slug": "E", "name": "New E", "status": "active", "created_at": "2026-11-01T00:00:00Z",
         "updated_at": "2026-11-18T12:00:00Z"}


def _registry_entry(slug: str, name: str) -> dict:
    return {"slug": slug, "name": name, "status": "active", "created_at": "2026-11-01T00:00:00Z",
            "updated_at": "2026-11-02T00:00:00Z"}


def _seed(root: Path, slugs) -> None:
    write_json_file(root / "planning" / "epics.json",
                    {"version": "1.0", "epics": [_registry_entry(s, f"Epic {s}") for s in slugs]})
    for slug in slugs:
        write_json_file(root / "planning" / "epics" / slug / "epic.json", {"slug": slug, "name": f"Epic {slug}"})
    if "E" in slugs:
        put_text(root / TARGET / "features" / "old" / "feature.json", '{"slug": "old"}\n')


@pytest.fixture
def existing(cfab_dir: Path) -> Path:
    _seed(cfab_dir, ["A", "E", "Z"])
    return cfab_dir


@pytest.fixture
def new(cfab_dir: Path) -> Path:
    _seed(cfab_dir, ["A", "Z"])
    return cfab_dir


def _swap():
    from cfab_cli.engine import tree_swap

    return tree_swap


def _extract(files=STAGED):
    def extract(stage: Path) -> None:
        for rel, text in files.items():
            put_text(stage / rel, text)

    return extract


def _epic_swap(root: Path, entry=ENTRY, extract=None):
    from cfab_cli.engine import store_gate

    handle = store_gate.acquire_exclusive(root)
    try:
        return _swap().replace_tree(root, _swap().KIND_EPIC, TARGET, extract or _extract(), registry_entry=entry)
    finally:
        handle.release()


def _crash(root: Path, monkeypatch, checkpoint: str) -> None:
    crash_at(monkeypatch, checkpoint)
    with pytest.raises(Crash):
        _epic_swap(root)
    monkeypatch.setattr(_swap(), "_checkpoint", lambda name: None)


def _recover_with_cli(root: Path) -> None:
    result = invoke(root, ["list", "epics"])
    assert result.exit_code == 0, result.stdout


def _epics(root: Path) -> list:
    return json.loads((root / "planning" / "epics.json").read_text())["epics"]


def _entry(root: Path, slug: str = "E"):
    matches = [e for e in _epics(root) if e["slug"] == slug]
    assert len(matches) <= 1
    return matches[0] if matches else None


def _records(root: Path) -> list:
    records = root / ".import-staging" / "records"
    return sorted(records.glob("*.json")) if records.exists() else []


def _staged_tree() -> dict:
    return {rel: text.encode() for rel, text in STAGED.items()}


def test_R4_T1_fr12_epic_kind_constant():
    assert _swap().KIND_EPIC == "epic"


def test_R4_T2_fr12_existing_epic_swap_replaces_the_tree_and_upserts_in_place(existing: Path):
    before = {e["slug"]: e for e in _epics(existing)}
    _epic_swap(existing)
    assert tree_without_locks(existing / TARGET) == _staged_tree()
    assert [e["slug"] for e in _epics(existing)] == ["A", "E", "Z"]
    assert _entry(existing) == ENTRY
    assert _entry(existing, "A") == before["A"] and _entry(existing, "Z") == before["Z"]


def test_R4_T3_fr12_new_epic_swap_appends_its_entry(new: Path):
    _epic_swap(new)
    assert tree_without_locks(new / TARGET) == _staged_tree()
    assert [e["slug"] for e in _epics(new)] == ["A", "Z", "E"]


def test_R4_T4_fr12_epic_swap_into_a_store_without_epics_json_creates_it(cfab_dir: Path):
    _epic_swap(cfab_dir)
    assert json.loads((cfab_dir / "planning" / "epics.json").read_text()) == {"version": "1.0", "epics": [ENTRY]}


def test_R4_T5_fr12_swap_record_names_kind_target_and_entry(existing: Path, monkeypatch):
    captured = []

    def capture(name):
        if name == "record-written":
            captured.extend(json.loads(p.read_text()) for p in _records(existing))

    monkeypatch.setattr(_swap(), "_checkpoint", capture)
    _epic_swap(existing)
    assert len(captured) == 1
    record = captured[0]
    assert record["kind"] == "epic"
    assert record["target"] == TARGET and not Path(record["target"]).is_absolute()
    assert record["registry_entry"] == ENTRY


@pytest.mark.parametrize("checkpoint", CHECKPOINTS)
def test_R4_T6_fr12_crash_on_existing_epic_recovers_old_or_staged(existing: Path, monkeypatch, checkpoint):
    old_tree, old_entry = tree_without_locks(existing / TARGET), _entry(existing)
    _crash(existing, monkeypatch, checkpoint)
    _recover_with_cli(existing)
    tree = tree_without_locks(existing / TARGET)
    assert tree in (old_tree, _staged_tree())
    assert _entry(existing) == (ENTRY if tree == _staged_tree() else old_entry)
    assert _records(existing) == []


@pytest.mark.parametrize("checkpoint", CHECKPOINTS)
def test_R4_T7_fr12_crash_on_new_epic_leaves_it_absent_or_registered(new: Path, monkeypatch, checkpoint):
    _crash(new, monkeypatch, checkpoint)
    _recover_with_cli(new)
    if not (new / TARGET).exists():
        assert _entry(new) is None
    else:
        assert tree_without_locks(new / TARGET) == _staged_tree()
        assert _entry(new) == ENTRY


def test_R4_T8_fr12_recovery_after_new_moved_registers_the_epic(new: Path, monkeypatch):
    _crash(new, monkeypatch, "new-moved")
    _recover_with_cli(new)
    assert tree_without_locks(new / TARGET) == _staged_tree()
    assert [e for e in _epics(new) if e["slug"] == "E"] == [ENTRY]


def test_R4_T9_fr12_settling_the_same_record_twice_leaves_one_entry(new: Path, monkeypatch, tmp_path: Path):
    _crash(new, monkeypatch, "new-moved")
    [record] = _records(new)
    kept = shutil.copy(record, tmp_path / "record.json")
    _recover_with_cli(new)
    record.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(kept, record)
    _recover_with_cli(new)
    assert len([e for e in _epics(new) if e["slug"] == "E"]) == 1


@pytest.mark.parametrize("entry", [None, "E", {"name": "no slug"}], ids=["null", "string", "no_slug"])
def test_R4_T10_fr12_settle_skips_an_unusable_registry_entry(new: Path, monkeypatch, entry):
    before = (new / "planning" / "epics.json").read_bytes()
    _crash(new, monkeypatch, "new-moved")
    [record] = _records(new)
    data = json.loads(record.read_text())
    data["registry_entry"] = entry
    record.write_text(json.dumps(data))
    _recover_with_cli(new)
    assert _records(new) == []
    assert (new / "planning" / "epics.json").read_bytes() == before


def test_R4_T11_fr12_read_epics_registry_defaults_for_a_missing_file(cfab_dir: Path):
    assert _swap().read_epics_registry(cfab_dir) == {"version": "1.0", "epics": []}
    assert not (cfab_dir / "planning" / "epics.json").exists()


def test_R4_T12_fr12_read_epics_registry_refuses_unparseable_json(cfab_dir: Path):
    put_text(cfab_dir / "planning" / "epics.json", "{oops")
    with pytest.raises(_swap().RegistryError, match="repair it and retry"):
        _swap().read_epics_registry(cfab_dir)


@pytest.mark.parametrize("text", ['{"version": "1.0", "epics": {}}', '{"version": "1.0"}', "[]"])
def test_R4_T13_fr12_read_epics_registry_refuses_a_file_without_an_epics_list(cfab_dir: Path, text: str):
    put_text(cfab_dir / "planning" / "epics.json", text)
    with pytest.raises(_swap().RegistryError, match="repair it and retry"):
        _swap().read_epics_registry(cfab_dir)


def test_R4_T14_fr12_lock_set_for_an_existing_epic(cfab_dir: Path):
    _seed(cfab_dir, ["A", "E"])
    locks = _swap()._in_tree_lock_files(cfab_dir, "epic", TARGET)
    assert locks == [cfab_dir / "planning" / "epics.json", cfab_dir / TARGET / "epic.json"]


def test_R4_T15_fr12_lock_set_for_a_new_epic(new: Path):
    assert _swap()._in_tree_lock_files(new, "epic", TARGET) == [new / "planning" / "epics.json"]


def test_R4_T16_fr12_epic_swap_writes_no_search_marker_and_derives_nothing(existing: Path, monkeypatch):
    from cfab_cli.search import journal, write_through

    calls = []
    monkeypatch.setattr(journal, "write_marker", lambda *a, **k: calls.append("marker"))
    monkeypatch.setattr(write_through, "derive_from_disk", lambda *a, **k: calls.append("derive"))
    monkeypatch.setattr(_swap(), "_copy_preserved", lambda *a, **k: calls.append("preserved"))
    _epic_swap(existing)
    assert calls == []
    assert not [p for p in (existing / "reindex-journal").glob("*") if p.is_file()]


def test_R4_T17_fr12_failing_extract_leaves_everything_as_it_was(existing: Path):
    before = tree_bytes(existing / "planning")

    def extract(stage: Path) -> None:
        put_text(stage / "epic.json", "{}\n")
        raise ValueError("boom")

    with pytest.raises(ValueError, match="boom"):
        _epic_swap(existing, extract=extract)
    assert tree_bytes(existing / "planning") == before
    assert not (existing / "planning" / "epics.json.lock").exists()
    assert not (existing / TARGET / "epic.json.lock").exists()
    staging = existing / ".import-staging"
    assert not staging.exists() or list(staging.iterdir()) == []


def test_R4_T18_fr12_project_and_planning_swaps_behave_as_before(existing: Path, monkeypatch):
    from cfab_cli.engine import store_gate
    from cfab_cli.search import journal
    from tests.bundle_support import write_registry

    write_registry(existing, [{"id": "alpha", "path": "alpha-repo"}])
    upserts, markers = [], []
    real_marker = journal.write_marker
    monkeypatch.setattr(_swap(), "_upsert_epics_entry", lambda *a, **k: upserts.append(a))
    monkeypatch.setattr(journal, "write_marker", lambda *a, **k: markers.append(a) or real_marker(*a, **k))
    epics_before = (existing / "planning" / "epics.json").read_bytes()
    planning_locks = _swap()._in_tree_lock_files(existing, "planning", "planning")
    assert planning_locks == [existing / "planning" / "epics.json"] + [
        existing / "planning" / "epics" / s / "epic.json" for s in ("A", "E", "Z")]
    handle = store_gate.acquire_exclusive(existing)
    try:
        _swap().replace_tree(existing, "project", "knowledge/projects/alpha",
                             _extract({"overview.md": "# Alpha\n"}),
                             registry_entry={"id": "alpha", "path": "alpha-repo", "indexed_at": "2026-06-01T00:00:00Z"})
        assert (existing / "planning" / "epics.json").read_bytes() == epics_before
        _swap().replace_tree(existing, "planning", "planning",
                             _extract({"epics.json": '{"version": "1.0", "epics": []}\n'}))
    finally:
        handle.release()
    registry = json.loads((existing / "knowledge" / "projects.json").read_text())["projects"]
    assert registry[0]["indexed_at"] == "2026-06-01T00:00:00Z"
    assert markers
    assert upserts == []


@pytest.fixture
def bundle_v(cfab_dir: Path, tmp_path: Path) -> Path:
    from tests.bundle_support import make_epic_bundle, seeded_epic_source

    return make_epic_bundle(seeded_epic_source(tmp_path), tmp_path / "V.zip")


def _apply(root: Path, bundle_path: Path):
    from tests.bundle_support import apply

    return apply(root, bundle_path, "--replace-all")


def _generation(root: Path) -> int:
    from cfab_cli import manifest

    return (manifest.read_manifest(root) or {}).get("generation", 0)


def _local_epic(root: Path) -> None:
    from tests.bundle_support import create_feature, create_quest, ok

    ok(invoke(root, ["create-epic", "E", "Local E"]))
    create_quest(root, "E", "q1")
    create_feature(root, "E", "h", "q1")


def test_R7_T24_fr12_each_apply_advances_the_manifest_generation(cfab_dir: Path, bundle_v: Path):
    from tests.bundle_support import post_cascade

    start = _generation(cfab_dir)
    assert post_cascade(_apply(cfab_dir, bundle_v))["statuses"] == {"E": "created"}
    first = _generation(cfab_dir)
    assert post_cascade(_apply(cfab_dir, bundle_v))["statuses"] == {"E": "updated"}
    assert start < first < _generation(cfab_dir)


def test_R7_T29_fr12_committed_error_answers_io_error_and_keeps_the_epic(cfab_dir: Path, bundle_v: Path,
                                                                        monkeypatch):
    from tests.bundle_support import envelope

    start = _generation(cfab_dir)

    def failing(name):
        # An ordinary exception, unlike Crash, takes the immediate-settle path a real failure takes.
        if name == "registry-committed":
            raise RuntimeError("disk went away")

    monkeypatch.setattr(_swap(), "_checkpoint", failing)
    result = _apply(cfab_dir, bundle_v)
    assert result.exit_code == 2, result.stdout
    error = envelope(result)["error"]
    assert error["code"] == "IO_ERROR" and error["details"]["committed"] is True
    assert (cfab_dir / TARGET / "features" / "f" / "feature.json").exists()
    assert _entry(cfab_dir) is not None
    assert _generation(cfab_dir) > start
    assert _records(cfab_dir) == []


def _io_refused(result) -> None:
    from tests.bundle_support import envelope

    assert result.exit_code == 2, result.stdout
    error = envelope(result)["error"]
    assert error["code"] == "IO_ERROR" and "repair it and retry" in error["message"]


def test_R7_T30_fr12_unreadable_epics_json_refuses_before_staging(cfab_dir: Path, bundle_v: Path):
    put_text(cfab_dir / "planning" / "epics.json", "{oops")
    before = tree_bytes(cfab_dir)
    _io_refused(_apply(cfab_dir, bundle_v))
    assert tree_bytes(cfab_dir) == before
    assert not (cfab_dir / ".import-staging").exists()


def test_R7_T31_fr12_local_epic_without_epic_json_refuses_the_apply(cfab_dir: Path, bundle_v: Path):
    feature = put_text(cfab_dir / TARGET / "features" / "h" / "feature.json", '{"slug": "h"}\n')
    before = feature.read_bytes()
    _io_refused(_apply(cfab_dir, bundle_v))
    assert feature.read_bytes() == before


def _merged_reference(recipient: Path, bundle_path: Path, tmp_path: Path, monkeypatch) -> dict:
    from tests.bundle_support import fix_now, post_cascade

    copy = tmp_path / "reference"
    shutil.copytree(recipient, copy, symlinks=True)
    fix_now(monkeypatch, "2026-11-18T12:00:00Z")
    post_cascade(_apply(copy, bundle_path))
    return {"tree": tree_without_locks(copy / TARGET), "entry": _entry(copy)}


@pytest.mark.parametrize("checkpoint", CHECKPOINTS)
def test_R7_T32_fr12_crash_during_import_into_an_existing_epic_recovers(cfab_dir: Path, bundle_v: Path,
                                                                       tmp_path: Path, monkeypatch, checkpoint):
    _local_epic(cfab_dir)
    old_tree, old_entry = tree_without_locks(cfab_dir / TARGET), _entry(cfab_dir)
    merged = _merged_reference(cfab_dir, bundle_v, tmp_path, monkeypatch)
    crash_at(monkeypatch, checkpoint)
    with pytest.raises(Crash):
        _apply(cfab_dir, bundle_v)
    monkeypatch.setattr(_swap(), "_checkpoint", lambda name: None)
    _recover_with_cli(cfab_dir)
    tree = tree_without_locks(cfab_dir / TARGET)
    assert tree in (old_tree, merged["tree"])
    assert _entry(cfab_dir) == (merged["entry"] if tree == merged["tree"] else old_entry)


@pytest.mark.parametrize("checkpoint", CHECKPOINTS)
def test_R7_T33_fr12_crash_during_import_of_a_new_epic_recovers(cfab_dir: Path, bundle_v: Path, tmp_path: Path,
                                                               monkeypatch, checkpoint):
    merged = _merged_reference(cfab_dir, bundle_v, tmp_path, monkeypatch)
    crash_at(monkeypatch, checkpoint)
    with pytest.raises(Crash):
        _apply(cfab_dir, bundle_v)
    monkeypatch.setattr(_swap(), "_checkpoint", lambda name: None)
    _recover_with_cli(cfab_dir)
    if not (cfab_dir / TARGET).exists():
        assert not (cfab_dir / "planning" / "epics.json").exists() or _entry(cfab_dir) is None
    else:
        assert tree_without_locks(cfab_dir / TARGET) == merged["tree"]
        assert _entry(cfab_dir) == merged["entry"]
