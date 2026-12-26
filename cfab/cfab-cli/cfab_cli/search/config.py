"""Search configuration for cfab-cli.

CFAB_DIR is the canonical env var; CFAB_ROOT is accepted as a deprecated
fallback for backward compatibility with the legacy MCP config.
"""

import os
from pathlib import Path

# ---------------------------------------------------------------------------
# Root directory
# ---------------------------------------------------------------------------

_cfab_dir_env = os.environ.get("CFAB_DIR") or os.environ.get("CFAB_ROOT")
CFAB_DIR: Path = Path(_cfab_dir_env).expanduser() if _cfab_dir_env else Path.home() / ".cfab"

# ---------------------------------------------------------------------------
# Knowledge layer paths
# ---------------------------------------------------------------------------

KNOWLEDGE_ROOT: Path = CFAB_DIR / "knowledge"

# ---------------------------------------------------------------------------
# Index paths
# ---------------------------------------------------------------------------

DB_PATH: Path = CFAB_DIR / "knowledge.db"
# NOTE: EMBEDDINGS_PATH is intentionally absent — embeddings live as BLOBs
# inside knowledge.db (see R5 / embeddings table in database.py).

# ---------------------------------------------------------------------------
# Search defaults
# ---------------------------------------------------------------------------

DEFAULT_SEARCH_LIMIT: int = 20
EMBEDDING_MODEL: str = "all-MiniLM-L6-v2"
RRF_K: int = 60
CHUNK_MAX_CHARS: int = 1000
SNIPPET_LEN: int = 300
EMBED_THREADS_DEFAULT: int = 4
EMBEDDING_DIM: int = 384
EMBED_MAX_TOKENS: int = 256
EMBED_BATCH_SIZE: int = 8
