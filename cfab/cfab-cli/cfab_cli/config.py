"""Configuration constants for the cfab CLI."""

import os
from pathlib import Path

# The same rule as cfab setup: an empty CFAB_DIR is unset, and a leading ~ is the home directory.
CFAB_DIR = Path(os.path.expanduser(os.environ.get("CFAB_DIR") or str(Path.home() / ".cfab")))

PLANNING_DIR = CFAB_DIR / "planning"
EPICS_FILE = PLANNING_DIR / "epics.json"
EPICS_DIR = PLANNING_DIR / "epics"
KNOWLEDGE_DIR = CFAB_DIR / "knowledge"

# R1 — unified store manifest / branch marker (see cfab_cli.manifest).
MANIFEST_FILE = CFAB_DIR / "manifest.json"
