"""The knowledge allow-list walker."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.bundle_support import clean_bundle_env, put_bytes, seed_walker_project  # noqa: F401

pytestmark = pytest.mark.usefixtures("cfab_dir")

ALLOWED = {
    "index.json", "overview.md", "tech-stack.md", "code-map/index.md", "code-map/src/api/index.md",
    "code-map/a/b/c/d/index.md", "systems/search.md",
}


def _walk(path):
    from cfab_cli.engine import bundle

    return bundle.walk_project(path)


def _reasons(skipped):
    return {item["path"]: item["reason"] for item in skipped}


def test_R5_T1_fr3_only_allow_listed_regular_files_are_yielded(tmp_path: Path):
    files, _ = _walk(seed_walker_project(tmp_path))
    assert set(files) == ALLOWED


def test_R5_T2_fr3_candidates_files_are_not_allow_listed(tmp_path: Path):
    files, skipped = _walk(seed_walker_project(tmp_path))
    reasons = _reasons(skipped)
    assert reasons["systems/CANDIDATES.json"] == "not_allow_listed"
    assert reasons["systems/CANDIDATES-old.md"] == "not_allow_listed"
    assert not {"systems/CANDIDATES.json", "systems/CANDIDATES-old.md"} & set(files)


def test_R5_T3_fr3_local_files_are_not_allow_listed(tmp_path: Path):
    reasons = _reasons(_walk(seed_walker_project(tmp_path))[1])
    for rel in ("DIFF.md", "test-config.json", "code-map/notes.txt", "systems/sub/deep.md"):
        assert reasons[rel] == "not_allow_listed"


def test_R5_T4_fr3_runtime_artifacts_are_skipped(tmp_path: Path):
    files, skipped = _walk(seed_walker_project(tmp_path))
    reasons = _reasons(skipped)
    for rel in ("index.json.lock", "overview.md.tmp", "systems/search.md.bak"):
        assert reasons[rel] == "runtime_artifact"
        assert rel not in files


def test_R5_T5_fr3_file_symlink_is_skipped_and_never_read(tmp_path: Path):
    project = seed_walker_project(tmp_path)
    files, skipped = _walk(project)
    assert {"path": "systems/evil.md", "reason": "symlink"} in skipped
    assert all(b"SECRET-OUTSIDE" not in (project / rel).read_bytes() for rel in files)


def test_R5_T6_fr3_directory_symlink_is_not_followed(tmp_path: Path):
    files, skipped = _walk(seed_walker_project(tmp_path))
    assert _reasons(skipped)["code-map/link"] == "symlink"
    assert not [rel for rel in files if rel.startswith("code-map/link/")]


def test_R5_T7_fr3_no_yielded_path_lies_outside(tmp_path: Path):
    project = seed_walker_project(tmp_path)
    root = project.resolve()
    for rel in _walk(project)[0]:
        assert (project / rel).resolve().is_relative_to(root)


def test_R5_T8_fr3_skipped_entries_carry_relative_path_and_reason(tmp_path: Path):
    skipped = _walk(seed_walker_project(tmp_path))[1]
    assert skipped
    for item in skipped:
        assert set(item) == {"path", "reason"}
        assert not Path(item["path"]).is_absolute()


def test_R5_T9_fr3_empty_or_missing_directory_yields_nothing(tmp_path: Path):
    empty = tmp_path / "knowledge" / "projects" / "empty"
    empty.mkdir(parents=True)
    assert _walk(empty) == ([], [])
    assert _walk(tmp_path / "knowledge" / "projects" / "missing") == ([], [])


def test_R5_T10_fr3_code_map_top_level_and_double_extension_are_allow_listed(tmp_path: Path):
    project = tmp_path / "p"
    put_bytes(project / "code-map" / "top.md")
    put_bytes(project / "systems" / "x.md.md")
    assert set(_walk(project)[0]) == {"code-map/top.md", "systems/x.md.md"}


def test_fr3_allow_list_rejects_odd_segments():
    from cfab_cli.engine import bundle

    assert not bundle.is_allow_listed("code-map/../x.md")
    assert not bundle.is_allow_listed("code-map")
    assert not bundle.is_allow_listed("other/x.md")


def test_R5_T1_fr3_no_store_artifact_is_yielded_from_the_store_or_the_project(tmp_path: Path):
    from tests.bundle_support import STORE_ARTIFACTS

    project = seed_walker_project(tmp_path)
    files, skipped = _walk(project)
    assert set(files) == ALLOWED
    assert set(STORE_ARTIFACTS) <= {item["path"] for item in skipped}
