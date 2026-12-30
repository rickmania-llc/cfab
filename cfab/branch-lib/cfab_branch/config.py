"""Configuration constants for CFAB branch management."""

import re

from .layout import resolve_layout

# === Core Paths ===

# Fixed at import, from the same rule setup uses, so both agree for any store path.
_LAYOUT = resolve_layout()

# Root directory for all branch storage
BRANCHES_ROOT = _LAYOUT.branches_root

# Shared artifacts directory (symlinked into each branch)
SHARED_DIR = _LAYOUT.shared_dir

# Branch metadata registry
METADATA_FILE = _LAYOUT.registry_file

# Write-quiescence lock file
LOCK_FILE = _LAYOUT.lock_file

# The main cfab symlink (points to active branch)
CFAB_SYMLINK = _LAYOUT.store_path


# === Branch Name Rules ===

# Regex pattern for valid branch names: lowercase start, [a-z0-9-], no --, no trailing -
BRANCH_NAME_REGEX = re.compile(r"^[a-z][a-z0-9]*(?:-[a-z0-9]+)*$")

# Names that cannot be used as branch names
RESERVED_NAMES = frozenset({"_shared", "main"})


# === Directory Layout ===

# Shared artifacts that get symlinked from _shared/ into each branch
SHARED_ARTIFACTS = [
    "templates",
    "guides",
    "scripts",
    "CLAUDE.md",
]

# Per-branch versioned content directories (copied during branch create)
VERSIONED_CONTENT_DIRS = [
    "knowledge",
    "planning",
    "backlogs",
]

# Per-branch derived files (copied during branch create, may become stale)
DERIVED_FILES = [
    "knowledge.db",
    "embeddings.npz",
    "reindex-journal",
]


# === Validation ===

# Maximum length for branch names
MAX_BRANCH_NAME_LENGTH = 50


def validate_branch_name(name: str) -> tuple[bool, str]:
    """Validate a branch name against naming rules.

    Args:
        name: The proposed branch name.

    Returns:
        A tuple of (is_valid, error_message). If valid, error_message is "".
    """
    if not name:
        return False, "Branch name cannot be empty"

    if len(name) > MAX_BRANCH_NAME_LENGTH:
        return False, f"Branch name exceeds maximum length of {MAX_BRANCH_NAME_LENGTH} characters"

    if name in RESERVED_NAMES:
        return False, f"'{name}' is a reserved name"

    if "--" in name:
        return False, "Branch name cannot contain consecutive hyphens (--)"

    if name.endswith("-"):
        return False, "Branch name cannot end with a hyphen"

    if not BRANCH_NAME_REGEX.match(name):
        return False, "Branch name must start with a lowercase letter and contain only [a-z0-9-]"

    return True, ""
