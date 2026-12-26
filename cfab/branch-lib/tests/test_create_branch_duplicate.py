"""``create_branch`` with a name that is already taken must leave the existing branch alone."""

from __future__ import annotations

import pytest


def _seed(branch_dir, text: str) -> None:
    (branch_dir / "knowledge").mkdir(parents=True, exist_ok=True)
    (branch_dir / "knowledge" / "note.txt").write_text(text, encoding="utf-8")


def test_duplicate_name_is_refused_and_the_existing_branch_keeps_its_content(branch_env) -> None:
    _seed(branch_env.main_dir, "from main")
    _seed(branch_env.other_dir, "only in other")

    with pytest.raises(branch_env.registry.BranchExistsError):
        branch_env.operations.create_branch("other")

    assert (branch_env.other_dir / "knowledge" / "note.txt").read_text(encoding="utf-8") == "only in other"


def test_a_failed_create_does_not_delete_a_directory_it_did_not_make(branch_env, monkeypatch) -> None:
    # An unregistered leftover directory, e.g. from a create that was killed mid-copy.
    leftover = branch_env.branches_root / "leftover"
    _seed(leftover, "leftover data")

    def fail(*_args, **_kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(branch_env.operations, "create_shared_symlinks", fail)

    with pytest.raises(OSError):
        branch_env.operations.create_branch("leftover", empty=True)

    assert leftover.is_dir()


def test_a_failed_create_removes_the_directory_it_made(branch_env, monkeypatch) -> None:
    def fail(*_args, **_kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(branch_env.operations, "create_shared_symlinks", fail)

    with pytest.raises(OSError):
        branch_env.operations.create_branch("fresh", empty=True)

    assert not (branch_env.branches_root / "fresh").exists()
