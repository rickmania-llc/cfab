"""Branch metadata registry for CFAB branch management.

Provides a JSON-backed registry that tracks all branches, their creation
dates, and which branch is currently active. All reads go to disk (no
caching) to avoid stale state. Writes are atomic via temp file + os.rename().
"""

import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from .config import METADATA_FILE, validate_branch_name


# === Exceptions ===


class BranchNotInitializedError(Exception):
    """Raised when branching system has not been initialized."""

    def __init__(self, message: str = "The store has no branch layout yet. Run 'cfab setup' first."):
        super().__init__(message)


class BranchNotFoundError(Exception):
    """Raised when a referenced branch does not exist."""

    def __init__(self, name: str):
        super().__init__(f"Branch '{name}' not found")
        self.name = name


class BranchExistsError(Exception):
    """Raised when attempting to create a branch that already exists."""

    def __init__(self, name: str):
        super().__init__(f"Branch '{name}' already exists")
        self.name = name


class ProtectedBranchError(Exception):
    """Raised when attempting to modify a protected branch (e.g., 'main')."""

    def __init__(self, name: str, operation: str = "modify"):
        super().__init__(f"Cannot {operation} protected branch '{name}'")
        self.name = name
        self.operation = operation


class ActiveBranchError(Exception):
    """Raised when attempting to delete the currently active branch."""

    def __init__(self, name: str):
        super().__init__(f"Cannot delete active branch '{name}'. Switch to another branch first.")
        self.name = name


# === Registry ===


class BranchRegistry:
    """JSON-backed registry tracking branches, creation dates, and active state.

    All reads go to disk on every call to avoid stale state.
    Writes use atomic temp-file + os.rename() for safety.

    Args:
        metadata_path: Path to the metadata.json file.
            Defaults to METADATA_FILE (~/.cfab-branches/metadata.json).
    """

    def __init__(self, metadata_path: Path = METADATA_FILE):
        self.metadata_path = metadata_path

    def load(self) -> dict:
        """Load and return the metadata from disk.

        Reads from disk on every call — no caching.

        Returns:
            The parsed metadata dictionary.

        Raises:
            BranchNotInitializedError: If metadata.json does not exist.
        """
        if not self.metadata_path.exists():
            raise BranchNotInitializedError()

        with open(self.metadata_path, "r") as f:
            return json.load(f)

    def save(self, data: dict) -> None:
        """Atomically save metadata to disk.

        Uses tempfile.mkstemp() in the same directory as metadata.json,
        then os.rename() for atomic replacement.

        Args:
            data: The metadata dictionary to persist.
        """
        # Create temp file in same directory for atomic rename
        parent_dir = self.metadata_path.parent
        fd, tmp_path = tempfile.mkstemp(
            dir=parent_dir,
            prefix=".metadata-",
            suffix=".tmp",
        )
        try:
            with os.fdopen(fd, "w") as f:
                json.dump(data, f, indent=2)
                f.write("\n")  # Trailing newline
            os.rename(tmp_path, self.metadata_path)
        except BaseException:
            # Clean up temp file on failure
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
            raise

    def get_active(self) -> str:
        """Get the name of the currently active branch.

        Returns:
            The active branch name.

        Raises:
            BranchNotInitializedError: If metadata.json does not exist.
        """
        data = self.load()
        return data["active_branch"]

    def set_active(self, name: str) -> None:
        """Set the active branch.

        Args:
            name: The branch name to make active.

        Raises:
            BranchNotInitializedError: If metadata.json does not exist.
            BranchNotFoundError: If the branch does not exist.
        """
        data = self.load()

        if not any(b["name"] == name for b in data["branches"]):
            raise BranchNotFoundError(name)

        data["active_branch"] = name
        self.save(data)

    def add_branch(self, name: str, description: str | None = None) -> None:
        """Add a new branch to the registry.

        Validates the branch name and adds it with a creation timestamp.

        Args:
            name: The branch name. Must pass validate_branch_name().
            description: Optional description of the branch's purpose.

        Raises:
            BranchNotInitializedError: If metadata.json does not exist.
            ValueError: If the branch name is invalid.
            BranchExistsError: If a branch with this name already exists.
        """
        # Validate name
        valid, error = validate_branch_name(name)
        if not valid:
            raise ValueError(error)

        data = self.load()

        # Check for duplicates
        if any(b["name"] == name for b in data["branches"]):
            raise BranchExistsError(name)

        data["branches"].append({
            "name": name,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "description": description,
        })
        self.save(data)

    def remove_branch(self, name: str) -> None:
        """Remove a branch from the registry.

        Args:
            name: The branch name to remove.

        Raises:
            BranchNotInitializedError: If metadata.json does not exist.
            ProtectedBranchError: If the branch is "main".
            ActiveBranchError: If the branch is currently active.
            BranchNotFoundError: If the branch does not exist.
        """
        if name == "main":
            raise ProtectedBranchError(name, "delete")

        data = self.load()

        if data["active_branch"] == name:
            raise ActiveBranchError(name)

        original_len = len(data["branches"])
        data["branches"] = [b for b in data["branches"] if b["name"] != name]

        if len(data["branches"]) == original_len:
            raise BranchNotFoundError(name)

        self.save(data)

    def rename_branch(self, old: str, new: str) -> None:
        """Rename a branch in the registry.

        If the renamed branch is the active branch, updates active_branch too.

        Args:
            old: The current branch name.
            new: The new branch name.

        Raises:
            BranchNotInitializedError: If metadata.json does not exist.
            ProtectedBranchError: If old is "main".
            ValueError: If the new name is invalid.
            BranchExistsError: If the new name already exists.
            BranchNotFoundError: If the old branch does not exist.
        """
        if old == "main":
            raise ProtectedBranchError(old, "rename")

        # Validate new name
        valid, error = validate_branch_name(new)
        if not valid:
            raise ValueError(error)

        data = self.load()

        # Check new name doesn't already exist
        if any(b["name"] == new for b in data["branches"]):
            raise BranchExistsError(new)

        # Find and rename the branch
        found = False
        for branch in data["branches"]:
            if branch["name"] == old:
                branch["name"] = new
                found = True
                break

        if not found:
            raise BranchNotFoundError(old)

        # Update active_branch if the renamed branch was active
        if data["active_branch"] == old:
            data["active_branch"] = new

        self.save(data)

    def list_branches(self) -> list[dict]:
        """List all registered branches.

        Returns:
            List of branch dictionaries with name, created_at, and description.

        Raises:
            BranchNotInitializedError: If metadata.json does not exist.
        """
        data = self.load()
        return data["branches"]

    def branch_exists(self, name: str) -> bool:
        """Check if a branch exists in the registry.

        Args:
            name: The branch name to check.

        Returns:
            True if the branch exists, False otherwise.

        Raises:
            BranchNotInitializedError: If metadata.json does not exist.
        """
        data = self.load()
        return any(b["name"] == name for b in data["branches"])
