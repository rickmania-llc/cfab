"""Bundles keep roadmaps: epic imports leave them alone, whole-planning bundles carry them."""

from __future__ import annotations

import hashlib

from tests.bundle_support import (  # noqa: F401
    apply, clean_bundle_env, export, make_epic_bundle, post_cascade, read_zip, seeded_epic_source, tree_bytes,
)
from tests.roadmap_support import append_log, create, envelope, epic_dir, item, lane, roadmap_dir, write_doc


def local_roadmaps(cfab_dir, tmp_path, *slugs):
    envelope(cfab_dir, ["create-epic", "E", "Local E"])
    for slug in slugs:
        assert create(cfab_dir, tmp_path, {"lanes": [lane()], "items": [item("A"), item("B")]},
                      slug=slug, name=slug)[0] == 0
        write_doc(cfab_dir, tmp_path, "backlog", b"# Backlog\r\n", roadmap=slug)
        write_doc(cfab_dir, tmp_path, "decisions", b"# Decisions\n", roadmap=slug)
        append_log(cfab_dir, tmp_path, {"summary": "first"}, roadmap=slug)


def hashes(root):
    return {rel: hashlib.sha256(data).hexdigest() for rel, data in tree_bytes(root).items() if not rel.endswith(".lock")}


def test_R13_T1_fr14_epic_import_leaves_roadmaps_byte_identical(cfab_dir, tmp_path):
    bundle = make_epic_bundle(seeded_epic_source(tmp_path), tmp_path / "epic.zip")
    local_roadmaps(cfab_dir, tmp_path, "main")
    folder = roadmap_dir(cfab_dir)
    before = hashes(folder)
    assert sorted(before) == ["docs/backlog.md", "docs/decisions.md", "log.json", "roadmap.json"]
    post_cascade(apply(cfab_dir, bundle, "--replace-all"))
    assert hashes(folder) == before


def test_R13_T2_fr14_whole_planning_export_and_restore(cfab_dir, tmp_path):
    local_roadmaps(cfab_dir, tmp_path, "main")
    before = tree_bytes(roadmap_dir(cfab_dir))
    out = tmp_path / "planning.zip"
    result = export(cfab_dir, out, "--include-planning")
    assert result.exit_code == 0, result.stdout
    restored = tmp_path / "restored"
    restored.mkdir()
    post_cascade(apply(restored, out, "--replace-all"))
    after = tree_bytes(restored / "planning" / "epics" / "E" / "roadmaps" / "main")
    assert {k: v for k, v in after.items() if not k.endswith(".lock")} == {
        k: v for k, v in before.items() if not k.endswith(".lock")}


def test_R13_T3_fr14_epic_import_keeps_every_roadmap_and_leftover(cfab_dir, tmp_path):
    bundle = make_epic_bundle(seeded_epic_source(tmp_path), tmp_path / "epic.zip")
    local_roadmaps(cfab_dir, tmp_path, "main", "beta")
    leftover = roadmap_dir(cfab_dir, "old") / "docs" / "x.md"
    leftover.parent.mkdir(parents=True)
    leftover.write_bytes(b"# X\n")
    root = epic_dir(cfab_dir) / "roadmaps"
    before = hashes(root)
    post_cascade(apply(cfab_dir, bundle, "--replace-all"))
    assert hashes(root) == before


def test_R13_T4_fr14_epic_bundle_carries_no_roadmaps(cfab_dir, tmp_path):
    source = seeded_epic_source(tmp_path)
    assert create(source, tmp_path, slug="main", name="Main")[0] == 0
    bundle = make_epic_bundle(source, tmp_path / "epic.zip")
    assert not [name for name in read_zip(bundle) if "roadmaps/" in name]
