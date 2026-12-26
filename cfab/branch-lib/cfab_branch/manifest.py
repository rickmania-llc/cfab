"""Content-hash manifest for deterministic staleness detection.

Records SHA-256 hashes of all knowledge markdown files at index build time.
Provides a deterministic alternative to mtime-based staleness detection that
is immune to clock skew and shutil.copy2() timestamp preservation.
"""

import hashlib
import json
import logging
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from pathlib import Path

logger = logging.getLogger(__name__)


@dataclass
class KnowledgeManifest:
    """Manifest of knowledge file content hashes.

    Records SHA-256 hashes of all .md files in a knowledge directory
    at index build time. Used for deterministic staleness detection.

    Attributes:
        generated_at: ISO 8601 timestamp of when the manifest was generated.
        file_count: Number of files in the manifest.
        files: Mapping of relative file paths to SHA-256 hex digests.
    """

    generated_at: str
    file_count: int
    files: dict[str, str] = field(default_factory=dict)


MANIFEST_FILENAME = "knowledge-manifest.json"


def _hash_file(path: Path) -> str:
    """Compute SHA-256 hex digest of a file's contents.

    Args:
        path: Path to the file to hash.

    Returns:
        Lowercase hex string of the SHA-256 digest.
    """
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            chunk = f.read(8192)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def generate_manifest(knowledge_dir: Path) -> KnowledgeManifest:
    """Generate a content-hash manifest for a knowledge directory.

    Scans all .md files in the knowledge directory, computes SHA-256
    hashes, and returns a manifest dataclass. File paths in the
    manifest are relative to knowledge_dir and use forward slashes.

    Args:
        knowledge_dir: Path to the knowledge/ directory to scan.

    Returns:
        KnowledgeManifest with hashes of all .md files found.
    """
    files: dict[str, str] = {}

    if knowledge_dir.exists():
        for md_file in sorted(knowledge_dir.rglob("*.md")):
            # Use relative path with forward slashes for portability
            rel_path = md_file.relative_to(knowledge_dir).as_posix()
            files[rel_path] = _hash_file(md_file)

    return KnowledgeManifest(
        generated_at=datetime.now(timezone.utc).isoformat(),
        file_count=len(files),
        files=files,
    )


def save_manifest(manifest: KnowledgeManifest, branch_dir: Path) -> None:
    """Save a content-hash manifest to a branch directory.

    Writes the manifest as formatted JSON to
    branch_dir / "knowledge-manifest.json".

    Args:
        manifest: The manifest to save.
        branch_dir: Path to the branch directory.
    """
    manifest_path = branch_dir / MANIFEST_FILENAME
    data = asdict(manifest)
    manifest_path.write_text(json.dumps(data, indent=2) + "\n")
    logger.info(
        "Saved knowledge manifest: %d files to %s",
        manifest.file_count,
        manifest_path,
    )


def load_manifest(branch_dir: Path) -> KnowledgeManifest | None:
    """Load a content-hash manifest from a branch directory.

    Reads and parses the manifest JSON file. Returns None if the
    file is missing or cannot be parsed.

    Args:
        branch_dir: Path to the branch directory.

    Returns:
        KnowledgeManifest if the file exists and is valid, None otherwise.
    """
    manifest_path = branch_dir / MANIFEST_FILENAME

    if not manifest_path.exists():
        return None

    try:
        data = json.loads(manifest_path.read_text())
        return KnowledgeManifest(
            generated_at=data["generated_at"],
            file_count=data["file_count"],
            files=data.get("files", {}),
        )
    except (json.JSONDecodeError, KeyError, TypeError) as e:
        logger.warning("Failed to load manifest from %s: %s", manifest_path, e)
        return None


def check_staleness_by_hash(branch_dir: Path) -> bool:
    """Check if a branch's knowledge content is stale using content hashes.

    Loads the saved manifest and compares it against current file hashes.
    Returns True (stale) if:
    - No manifest file exists
    - File count has changed (files added or removed)
    - Any file's SHA-256 hash differs from the manifest
    - Files exist in the manifest but not on disk (or vice versa)

    Args:
        branch_dir: Path to the branch directory.

    Returns:
        True if the content is stale (needs rebuild), False if up to date.
    """
    manifest = load_manifest(branch_dir)

    if manifest is None:
        logger.info("No manifest found in %s — treating as stale", branch_dir)
        return True

    knowledge_dir = branch_dir / "knowledge"

    if not knowledge_dir.exists():
        # No knowledge directory but manifest exists — stale
        return manifest.file_count > 0

    # Generate current hashes
    current = generate_manifest(knowledge_dir)

    # Compare file counts
    if current.file_count != manifest.file_count:
        logger.info(
            "File count changed: manifest=%d, current=%d",
            manifest.file_count,
            current.file_count,
        )
        return True

    # Compare file sets (detect additions/removals)
    if set(current.files.keys()) != set(manifest.files.keys()):
        logger.info("File set changed (files added or removed)")
        return True

    # Compare individual hashes
    for path, current_hash in current.files.items():
        manifest_hash = manifest.files.get(path)
        if manifest_hash != current_hash:
            logger.info("Hash mismatch for %s", path)
            return True

    logger.info("Content hash check: up to date (%d files)", current.file_count)
    return False
