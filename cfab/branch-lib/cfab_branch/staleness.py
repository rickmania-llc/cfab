"""Staleness detection for CFAB branch derived files.

Compares modification times of derived files (knowledge.db, embeddings.npz)
against knowledge markdown files to determine if search indexes need
rebuilding after a branch switch.
"""

from dataclasses import dataclass
from pathlib import Path


@dataclass
class StalenessResult:
    """Result of staleness check for a branch's derived files.

    Attributes:
        fts_stale: Whether the FTS index (knowledge.db) is older than content.
        vector_stale: Whether vector embeddings (embeddings.npz) are older than content.
        fts_reason: Human-readable reason for FTS staleness status.
        vector_reason: Human-readable reason for vector staleness status.
        hash_stale: Whether content hashes differ from manifest (None if not checked).
        hash_reason: Human-readable reason for hash staleness status.
    """

    fts_stale: bool
    vector_stale: bool
    fts_reason: str
    vector_reason: str
    hash_stale: bool | None = None
    hash_reason: str = ""


def _get_newest_md_mtime(knowledge_dir: Path) -> float | None:
    """Get the modification time of the newest .md file in knowledge/.

    Args:
        knowledge_dir: Path to the knowledge/ directory.

    Returns:
        The newest mtime as a float, or None if no .md files exist.
    """
    newest = None
    for md_file in knowledge_dir.rglob("*.md"):
        mtime = md_file.stat().st_mtime
        if newest is None or mtime > newest:
            newest = mtime
    return newest


def check_staleness(branch_dir: Path, thorough: bool = False) -> StalenessResult:
    """Check if a branch's derived files are stale relative to its content.

    Compares the modification times of knowledge.db and embeddings.npz
    against the newest .md file in the knowledge/ directory.

    A derived file is considered stale if it is older than the newest
    markdown file. Missing derived files or missing markdown files are
    not considered stale (there is nothing to compare).

    When thorough=True, additionally runs SHA-256 content-hash comparison
    against the saved manifest. This catches cases where shutil.copy2()
    preserved mtimes but content has changed.

    Args:
        branch_dir: Path to the branch directory.
        thorough: If True, also run content-hash staleness check.

    Returns:
        StalenessResult with staleness flags and human-readable reasons.
    """
    knowledge_dir = branch_dir / "knowledge"
    fts_path = branch_dir / "knowledge.db"
    vector_path = branch_dir / "embeddings.npz"

    # Get the newest markdown mtime
    if not knowledge_dir.exists():
        return StalenessResult(
            fts_stale=False,
            vector_stale=False,
            fts_reason="No knowledge directory",
            vector_reason="No knowledge directory",
        )

    newest_md_mtime = _get_newest_md_mtime(knowledge_dir)

    if newest_md_mtime is None:
        return StalenessResult(
            fts_stale=False,
            vector_stale=False,
            fts_reason="No markdown files in knowledge/",
            vector_reason="No markdown files in knowledge/",
        )

    # Check FTS index staleness
    if not fts_path.exists():
        fts_stale = False
        fts_reason = "No FTS index (knowledge.db not found)"
    else:
        fts_mtime = fts_path.stat().st_mtime
        if fts_mtime < newest_md_mtime:
            fts_stale = True
            fts_reason = "FTS index is older than newest knowledge file — rebuild recommended"
        else:
            fts_stale = False
            fts_reason = "FTS index is up to date"

    # Check vector embeddings staleness
    if not vector_path.exists():
        vector_stale = False
        vector_reason = "No vector embeddings (embeddings.npz not found)"
    else:
        vector_mtime = vector_path.stat().st_mtime
        if vector_mtime < newest_md_mtime:
            vector_stale = True
            vector_reason = "Vector embeddings are older than newest knowledge file — rebuild recommended"
        else:
            vector_stale = False
            vector_reason = "Vector embeddings are up to date"

    # Optional thorough check via content hashes
    hash_stale = None
    hash_reason = ""

    if thorough:
        from .manifest import check_staleness_by_hash

        hash_stale = check_staleness_by_hash(branch_dir)
        if hash_stale:
            hash_reason = "Content hashes differ from manifest — rebuild recommended"
            # OR hash staleness into mtime results
            if not fts_stale and fts_path.exists():
                fts_stale = True
                fts_reason = "FTS index mtime OK but content hashes differ — rebuild recommended"
            if not vector_stale and vector_path.exists():
                vector_stale = True
                vector_reason = "Vector embeddings mtime OK but content hashes differ — rebuild recommended"
        else:
            hash_reason = "Content hashes match manifest — up to date"

    return StalenessResult(
        fts_stale=fts_stale,
        vector_stale=vector_stale,
        fts_reason=fts_reason,
        vector_reason=vector_reason,
        hash_stale=hash_stale,
        hash_reason=hash_reason,
    )


def trigger_fts_rebuild(branch_dir: Path) -> bool:
    """Trigger a rebuild of the FTS index for a branch.

    This is a placeholder — the actual rebuild is delegated to the
    MCP server's indexing pipeline. After acknowledgment, generates
    and saves a content-hash manifest for future staleness detection.

    Args:
        branch_dir: Path to the branch directory.

    Returns:
        True (placeholder — always succeeds).
    """
    from .manifest import generate_manifest, save_manifest

    # Save manifest after successful rebuild
    knowledge_dir = branch_dir / "knowledge"
    if knowledge_dir.exists():
        manifest = generate_manifest(knowledge_dir)
        save_manifest(manifest, branch_dir)

    return True


def trigger_vector_rebuild(branch_dir: Path) -> bool:
    """Trigger a rebuild of vector embeddings for a branch.

    This is a placeholder — the actual rebuild is delegated to the
    MCP server's embedding pipeline. Returns True to indicate the
    request was acknowledged.

    Args:
        branch_dir: Path to the branch directory.

    Returns:
        True (placeholder — always succeeds).
    """
    return True
