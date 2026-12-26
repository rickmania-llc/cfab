"""CFAB Branch Management - knowledge base versioning through symlink-based branches."""

__version__ = "0.1.0"

from .config import (
    BRANCHES_ROOT,
    SHARED_DIR,
    METADATA_FILE,
    LOCK_FILE,
    CFAB_SYMLINK,
    BRANCH_NAME_REGEX,
    RESERVED_NAMES,
    SHARED_ARTIFACTS,
    VERSIONED_CONTENT_DIRS,
    DERIVED_FILES,
    validate_branch_name,
)
from .paths import (
    get_branch_dir,
    get_shared_dir,
    create_shared_symlinks,
    scaffold_branch_dir,
)
from .registry import (
    BranchRegistry,
    BranchNotInitializedError,
    BranchNotFoundError,
    BranchExistsError,
    ProtectedBranchError,
    ActiveBranchError,
)
from .lock import BranchLock
from .staleness import StalenessResult, check_staleness
from .manifest import (
    KnowledgeManifest,
    generate_manifest,
    save_manifest,
    load_manifest,
    check_staleness_by_hash,
)
from .mcp_notify import find_mcp_processes, notify_restart_needed
from .operations import (
    create_branch,
    switch_branch,
    list_branches,
    delete_branch,
    rename_branch,
    get_current_branch,
    RunInFlightError,
)

__all__ = [
    # Config constants
    "BRANCHES_ROOT",
    "SHARED_DIR",
    "METADATA_FILE",
    "LOCK_FILE",
    "CFAB_SYMLINK",
    "BRANCH_NAME_REGEX",
    "RESERVED_NAMES",
    "SHARED_ARTIFACTS",
    "VERSIONED_CONTENT_DIRS",
    "DERIVED_FILES",
    # Validation
    "validate_branch_name",
    # Path helpers
    "get_branch_dir",
    "get_shared_dir",
    "create_shared_symlinks",
    "scaffold_branch_dir",
    # Registry
    "BranchRegistry",
    "BranchNotInitializedError",
    "BranchNotFoundError",
    "BranchExistsError",
    "ProtectedBranchError",
    "ActiveBranchError",
    # Lock
    "BranchLock",
    # Staleness
    "StalenessResult",
    "check_staleness",
    # Manifest
    "KnowledgeManifest",
    "generate_manifest",
    "save_manifest",
    "load_manifest",
    "check_staleness_by_hash",
    # MCP notification
    "find_mcp_processes",
    "notify_restart_needed",
    # Operations
    "create_branch",
    "switch_branch",
    "list_branches",
    "delete_branch",
    "rename_branch",
    "get_current_branch",
    "RunInFlightError",
]
