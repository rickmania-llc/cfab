"""Path helper functions for CFAB branch management."""

import os
from pathlib import Path

from .config import BRANCHES_ROOT, SHARED_DIR, SHARED_ARTIFACTS, VERSIONED_CONTENT_DIRS


def get_branch_dir(name: str) -> Path:
    """Get the directory path for a named branch.

    Args:
        name: The branch name.

    Returns:
        Path to the branch directory under BRANCHES_ROOT.
    """
    return BRANCHES_ROOT / name


def get_shared_dir() -> Path:
    """Get the path to the shared artifacts directory.

    Returns:
        Path to the _shared/ directory under BRANCHES_ROOT.
    """
    return SHARED_DIR


def create_shared_symlinks(branch_dir: Path) -> None:
    """Create symlinks in a branch directory pointing to shared artifacts.

    Each shared artifact gets a relative symlink pointing to
    ../_shared/{artifact} for portability.

    Args:
        branch_dir: Path to the branch directory where symlinks will be created.
    """
    for artifact in SHARED_ARTIFACTS:
        link_path = branch_dir / artifact
        # Use relative symlink for portability
        target = os.path.join("..", "_shared", artifact)
        # lexists, so a correct link whose target is not there yet is not recreated.
        if not os.path.lexists(link_path):
            os.symlink(target, link_path)


def scaffold_branch_dir(branch_dir: Path) -> None:
    """Create the versioned content subdirectories in a branch directory.

    Creates knowledge/ and planning/ subdirectories. Does not create
    derived files (knowledge.db, embeddings.npz) — those are copied
    from the source branch during create operations.

    Args:
        branch_dir: Path to the branch directory to scaffold.
    """
    branch_dir.mkdir(parents=True, exist_ok=True)
    for content_dir in VERSIONED_CONTENT_DIRS:
        (branch_dir / content_dir).mkdir(exist_ok=True)
