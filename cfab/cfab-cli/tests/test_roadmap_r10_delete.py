"""delete-roadmap."""

from __future__ import annotations

import pytest

from tests.roadmap_support import (
    append_log, create, edit_roadmap, epic_dir, feature_file, invoke, item, lane, registries, roadmap_dir, seed,
    write_doc,
)
from tests.bundle_support import tree_without_locks


def test_R4_T33_fr10_delete_removes_folder_and_keeps_features(cfab_dir, tmp_path):
    seed(cfab_dir, {"f": "ready"})
    assert create(cfab_dir, tmp_path, {"lanes": [lane()], "items": [item("A", feature="f")]})[0] == 0
    write_doc(cfab_dir, tmp_path, "backlog", b"# B\n")
    append_log(cfab_dir, tmp_path, {"summary": "one"})
    append_log(cfab_dir, tmp_path, {"summary": "two"})
    pinned = [feature_file(cfab_dir, "f").read_bytes(), *registries(cfab_dir)]
    code, env = invoke(cfab_dir, ["delete-roadmap", "E", "main"])
    assert code == 0 and env["post_cascade"]["statuses"] == {"main": "deleted"}
    assert env["post_cascade"]["files_touched"] == [str(roadmap_dir(cfab_dir))]
    assert not roadmap_dir(cfab_dir).exists()
    assert [feature_file(cfab_dir, "f").read_bytes(), *registries(cfab_dir)] == pinned


def test_R4_T34_fr10_unknown_slug(cfab_dir, tmp_path):
    seed(cfab_dir)
    create(cfab_dir, tmp_path)
    code, env = invoke(cfab_dir, ["delete-roadmap", "E", "nope"])
    assert code == 1 and env["error"]["code"] == "PRECONDITION_ERROR"
    assert env["error"]["details"]["available_roadmaps"] == ["main"]


def test_R4_T35_fr10_leftover_folder_removed(cfab_dir):
    seed(cfab_dir)
    backlog = roadmap_dir(cfab_dir, "old") / "docs" / "backlog.md"
    backlog.parent.mkdir(parents=True)
    backlog.write_bytes(b"# B\n")
    code, _env = invoke(cfab_dir, ["delete-roadmap", "E", "old"])
    assert code == 0
    assert not roadmap_dir(cfab_dir, "old").exists()


def test_R4_T36_fr10_newer_schema_does_not_block(cfab_dir, tmp_path):
    seed(cfab_dir)
    create(cfab_dir, tmp_path)
    edit_roadmap(cfab_dir, lambda d: d.update(schema_version=2))
    assert invoke(cfab_dir, ["delete-roadmap", "E", "main"])[0] == 0
    assert not roadmap_dir(cfab_dir).exists()


def test_R4_T37_fr10_rmtree_failure_is_io_error(cfab_dir, tmp_path, monkeypatch):
    seed(cfab_dir)
    create(cfab_dir, tmp_path)
    write_doc(cfab_dir, tmp_path, "backlog", b"# B\n")
    from cfab_cli.verbs.planning import roadmap

    def failing_rmtree(path, *args, **kwargs):
        raise OSError("busy")

    monkeypatch.setattr(roadmap.shutil, "rmtree", failing_rmtree)
    code, env = invoke(cfab_dir, ["delete-roadmap", "E", "main"])
    assert code == 2 and env["error"]["code"] == "IO_ERROR"
    assert env["error"]["details"]["path"].endswith("roadmaps/main")
    assert not (roadmap_dir(cfab_dir) / "roadmap.json").exists()
    assert roadmap_dir(cfab_dir).is_dir()


def test_R4_T38_fr10_bad_slug(cfab_dir, tmp_path):
    seed(cfab_dir)
    create(cfab_dir, tmp_path)
    before = tree_without_locks(roadmap_dir(cfab_dir))
    code, env = invoke(cfab_dir, ["delete-roadmap", "E", "Main"])
    assert code == 1 and env["error"]["code"] == "VALIDATION_ERROR"
    assert env["error"]["details"]["reason"] == "bad_name"
    assert tree_without_locks(roadmap_dir(cfab_dir)) == before


def test_R12_T11_fr20_validate_reports_the_leftover(cfab_dir, tmp_path, monkeypatch):
    seed(cfab_dir)
    create(cfab_dir, tmp_path)
    from cfab_cli.verbs.planning import roadmap

    real_rmtree = roadmap.shutil.rmtree

    def failing_rmtree(path, *args, **kwargs):
        raise OSError("busy")

    monkeypatch.setattr(roadmap.shutil, "rmtree", failing_rmtree)
    code, _env = invoke(cfab_dir, ["delete-roadmap", "E", "main"])
    assert code == 2
    monkeypatch.setattr(roadmap.shutil, "rmtree", real_rmtree)
    code, env = invoke(cfab_dir, ["validate"])
    assert code == 1 and "epic/E/roadmap/main: roadmap.json missing" in env["result"]["issues"]
