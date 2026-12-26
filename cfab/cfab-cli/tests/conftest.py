"""Shared pytest fixtures for the cfab-cli test suite.

Mirrors the cfab-ui/backend/tests convention:
  - tmp_path fixture for isolated temp directories
  - monkeypatch.setenv("CFAB_DIR", ...) to point the CLI at a temp store
  - Module-reload helper to pick up the new CFAB_DIR
  - Small fixture builders for epics, quests, features
"""

from __future__ import annotations

import importlib
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

import pytest

# Captured before any fixture runs, so tests that need the real model can find it.
LAUNCH_MODEL_DIR: str | None = os.environ.get("CFAB_MODEL_DIR")
LAUNCH_XDG_DATA_HOME: str | None = os.environ.get("XDG_DATA_HOME")
LAUNCH_HOME: str = os.path.expanduser("~")

# Set before any test imports onnxruntime, which reads it once at import time.
os.environ.setdefault("ORT_DISABLE_TELEMETRY", "1")

def _install_account_fence():
    from importlib import util

    name = "cfab_account_fence"
    module = sys.modules.get(name)
    if module is None:
        path = Path(__file__).resolve().parents[2] / "branch-lib" / "tests" / "account_fence.py"
        spec = util.spec_from_file_location(name, str(path))
        module = util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return module, module.install()


# Installed after the launch-time recording above, so the golden tests still find the real model.
_FENCE_MODULE, ACCOUNT_FENCE = _install_account_fence()
LAUNCH_USER_BASE: str | None = ACCOUNT_FENCE.recorded.get("user_base")
pytest_runtest_call = _FENCE_MODULE.pytest_runtest_call


# ---------------------------------------------------------------------------
# Store isolation fixture
# ---------------------------------------------------------------------------


# Some tests replace the module's function until after the teardown of the fixtures here.
_RMTREE = shutil.rmtree


@pytest.fixture(autouse=True)
def _isolate_account(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Give every test its own home, with none of the store or agent-client overrides set."""
    home = tmp_path / "account-home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    for key in _FENCE_MODULE.SCRUBBED_VARS:
        monkeypatch.delenv(key, raising=False)
    if LAUNCH_USER_BASE:
        monkeypatch.setenv("PYTHONUSERBASE", LAUNCH_USER_BASE)
    yield home
    ACCOUNT_FENCE.teardown_check()


@pytest.fixture(autouse=True)
def _isolate_machine_config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep every test away from the developer's real ~/.config/cfab/local.json.

    Any CLI invocation may seed or rewrite the machine-local config (the
    structured path migration runs on CLI entry), so this is not optional.
    """
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))


@pytest.fixture(autouse=True)
def _isolate_model(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep every test away from the real embedding model and the developer's thread setting."""
    model_dir = tmp_path / "model-override"
    model_dir.mkdir()
    monkeypatch.setenv("CFAB_MODEL_DIR", str(model_dir))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg-data"))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "xdg-cache"))
    monkeypatch.delenv("CFAB_EMBED_THREADS", raising=False)


@pytest.fixture(autouse=True)
def _isolate_sessions(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Private session folders and no recording; the runtime folder is short, as a socket's path is limited."""
    for key in _FENCE_MODULE.session_variables(os.environ):
        monkeypatch.delenv(key)
    runtime = tempfile.mkdtemp(prefix="cfs-")
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "xdg-state"))
    monkeypatch.setenv("XDG_RUNTIME_DIR", runtime)
    monkeypatch.setenv("CFAB_SESSIONS_RECORD", "off")
    monkeypatch.delenv("DBUS_SESSION_BUS_ADDRESS", raising=False)
    yield
    _RMTREE(runtime, ignore_errors=True)


@pytest.fixture
def session_lab(tmp_path: Path):
    """A sandbox for helpers, windows and agents that ends what it started and reports what outlived the test."""
    from tests.session_lab import SessionLab

    lab = SessionLab(tmp_path)
    yield lab
    outlived = lab.close()
    if outlived:
        pytest.fail("a helper outlived the test: " + ", ".join(outlived), pytrace=False)


@pytest.fixture
def cfab_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Point the cfab CLI at a fresh temp directory and reload config."""
    store = tmp_path / "cfab"
    store.mkdir()
    monkeypatch.setenv("CFAB_DIR", str(store))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))

    # Force reload of the config module so CFAB_DIR is re-read
    for mod_name in list(sys.modules):
        if mod_name.startswith("cfab_cli"):
            del sys.modules[mod_name]

    return store


# ---------------------------------------------------------------------------
# JSON helpers
# ---------------------------------------------------------------------------


def write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def seed_projects(cfab_dir: Path, project_ids: list[str]) -> Path:
    """Write a minimal knowledge/projects.json with the given project IDs.

    Needed because `integration add` now (R4/G14, W1) requires ≥2 existing
    projects; tests that use `integration add` purely as a fixture must seed
    the referenced projects so the existence check passes.
    """
    from cfab_cli.engine.hooks import now_utc

    projects_file = cfab_dir / "knowledge" / "projects.json"
    projects_file.parent.mkdir(parents=True, exist_ok=True)
    now = now_utc()
    data = {
        "projects": [
            {"id": pid, "name": f"Project {pid}", "updated_at": now}
            for pid in project_ids
        ]
    }
    projects_file.write_text(json.dumps(data, indent=2), encoding="utf-8")
    return projects_file


# ---------------------------------------------------------------------------
# Fixture builders
# ---------------------------------------------------------------------------


def make_epic(cfab_dir: Path, epic_slug: str, **kwargs) -> Path:
    """Create a minimal epic in the temp store and return the epic directory."""
    from cfab_cli.engine.hooks import now_utc

    epic_dir = cfab_dir / "planning" / "epics" / epic_slug
    now = now_utc()
    epic_data = {
        "slug": epic_slug,
        "name": kwargs.get("name", f"Epic {epic_slug}"),
        "status": kwargs.get("status", "active"),
        "created_at": now,
        "updated_at": now,
        "quests": kwargs.get("quests", []),
        "features": kwargs.get("features", []),
    }
    write_json(epic_dir / "epic.json", epic_data)

    # Also update epics.json registry
    epics_file = cfab_dir / "planning" / "epics.json"
    registry = {"version": "1.0", "epics": []}
    if epics_file.exists():
        registry = read_json(epics_file)
    registry["epics"].append({
        "slug": epic_slug,
        "name": epic_data["name"],
        "status": epic_data["status"],
        "created_at": now,
        "updated_at": now,
    })
    write_json(epics_file, registry)

    return epic_dir


def make_quest(
    cfab_dir: Path,
    epic_slug: str,
    quest_slug: str,
    status: str = "pending",
    shard_map: list | None = None,
    referenced_by_features: list | None = None,
) -> Path:
    """Create a minimal quest in the temp store."""
    from cfab_cli.engine.hooks import now_utc

    epic_dir = cfab_dir / "planning" / "epics" / epic_slug
    quest_dir = epic_dir / "quests" / quest_slug
    now = now_utc()
    quest_data = {
        "slug": quest_slug,
        "name": f"Quest {quest_slug}",
        "status": status,
        "created_at": now,
        "updated_at": now,
        "goal_summary": f"Goal for {quest_slug}",
        "shard_map": shard_map or [],
        "referenced_by_features": referenced_by_features or [],
        "created_by_feature": None,
    }
    write_json(quest_dir / "quest.json", quest_data)
    write_json(quest_dir / "goal.md", "# Goal\n")
    return quest_dir


def make_feature(
    cfab_dir: Path,
    epic_slug: str,
    feature_slug: str,
    status: str = "defined",
    feature_type: str = "standard",
    quest_refs: list | None = None,
    rds: list | None = None,
    plans: list | None = None,
    frd_content: str | None = None,
) -> Path:
    """Create a minimal feature in the temp store."""
    from cfab_cli.engine.hooks import now_utc

    epic_dir = cfab_dir / "planning" / "epics" / epic_slug
    feature_dir = epic_dir / "features" / feature_slug
    now = now_utc()
    feature_data = {
        "slug": feature_slug,
        "name": f"Feature {feature_slug}",
        "status": status,
        "type": feature_type,
        "created_at": now,
        "updated_at": now,
        "quest_refs": quest_refs or [],
        "rds": rds or [],
        "plans": plans or [],
    }
    write_json(feature_dir / "feature.json", feature_data)

    # Write description.md
    (feature_dir / "description.md").write_text(
        f"# Feature {feature_slug}\n", encoding="utf-8"
    )

    # Write frd.md
    if frd_content is None:
        frd_content = (
            f"# Feature Requirements Document: {feature_slug}\n\n"
            "**Status:** defined\n\n"
            "## Research Dependencies\n\n"
            "### Complete (Grails Available)\n\n"
            "| Quest | Grail | Provides |\n"
            "|-------|-------|----------|\n"
            "|--|--|--|\n\n"
            "### Pending (Research Needed)\n\n"
            "| Quest | Goal | Provides |\n"
            "|-------|------|----------|\n"
        )
        for ref in (quest_refs or []):
            frd_content += f"| {ref['slug']} | | {ref.get('provides', '')} |\n"
    (feature_dir / "frd.md").write_text(frd_content, encoding="utf-8")
    feature_dir.mkdir(parents=True, exist_ok=True)

    return feature_dir


REPO_DEPLOY_DIR = Path(__file__).resolve().parents[2] / "deploy"

SMALL_PAYLOAD_FILES: dict[str, str] = {
    "claude-agents/a.md": "# agent a\n",
    "claude-agents/b.md": "# agent b\n",
    "claude-agents/README.md": "# agents\n",
    "claude-skills/README.md": "# skills\n",
    "claude-skills/s1/SKILL.md": "# skill s1\n",
    "claude-skills/s1/ref/x.md": "x\n",
    "claude-skills/s2/SKILL.md": "# skill s2\n",
    "cfab/templates/t.md": "template\n",
    "cfab/templates/factory/factory_bookkeeping/__init__.py": "",
    "cfab/templates/factory/factory_bookkeeping/__main__.py": 'PIPELINE_VERSION = "v2"\n',
    "cfab/guides/g.md": "guide\n",
    "cfab/scripts/validate-repo.sh": "#!/bin/sh\nexit 0\n",
    "cfab/CLAUDE.md": "# claude\n",
    "cfab/knowledge/projects.json": '{"projects": []}\n',
    "cfab/planning/epics.json": '{"version": "1.0", "epics": []}\n',
    "codex/deploy.py": "def run(*args, **kwargs):\n    return 0\n",
    "agy/deploy.py": "def run(*args, **kwargs):\n    return 0\n",
}


def build_small_payload(root: Path, files: dict[str, str] | None = None) -> Path:
    """Write a small payload that passes validate() under *root*."""
    for rel, text in (SMALL_PAYLOAD_FILES if files is None else files).items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    script = root / "cfab" / "scripts" / "validate-repo.sh"
    if script.exists():
        script.chmod(0o755)
    return root


@pytest.fixture
def small_payload(tmp_path: Path) -> Path:
    return build_small_payload(tmp_path / "small-payload")


@pytest.fixture
def real_payload() -> Path:
    """The repository's own payload directories, as a checkout deploy reads them."""
    return REPO_DEPLOY_DIR


# Captured before any test narrows PATH, so a test can link a real tool into its stub directory.
LAUNCH_PATH: str = os.environ.get("PATH", "")


class SetupAccount:
    """A throwaway account for setup: fresh CLI modules, a stub-only PATH and no legacy server."""

    def __init__(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        self.tmp_path = tmp_path
        self.monkeypatch = monkeypatch
        self.home = Path(os.environ["HOME"])
        self.stubs = tmp_path / "stubs"
        self.stubs.mkdir()
        monkeypatch.setenv("PATH", str(self.stubs))
        for name in list(sys.modules):
            if name.startswith("cfab_cli"):
                monkeypatch.delitem(sys.modules, name)
        import cfab_cli.branchlib.mcp_notify as mcp_notify

        monkeypatch.setattr(mcp_notify, "find_mcp_processes", lambda: [])

    def roots(self):
        from cfab_cli.setup.roots import resolve_roots

        return resolve_roots()

    def add_stub(self, name: str, body: str = "exit 0", mode: int = 0o755) -> Path:
        """An executable that appends its arguments to <name>.log before running *body*."""
        path = self.stubs / name
        log = self.stubs / f"{name}.log"
        path.write_text(f'#!/bin/sh\necho "$@" >> "{log}"\n{body}\n', encoding="utf-8")
        path.chmod(mode)
        return path

    def stub_log(self, name: str) -> str:
        log = self.stubs / f"{name}.log"
        return log.read_text(encoding="utf-8") if log.exists() else ""

    def link_tool(self, name: str) -> Path:
        """Link a real tool from the launching PATH into the stub directory, by name."""
        import shutil

        real = shutil.which(name, path=LAUNCH_PATH)
        assert real, f"{name} is not on the launching PATH"
        link = self.stubs / name
        link.symlink_to(real)
        return link

    def small_payload(self, name: str = "payload") -> Path:
        return build_small_payload(self.tmp_path / name)

    def sessions_payload(self) -> Path:
        """A small payload that also carries the session helper of this checkout."""
        root = build_small_payload(self.tmp_path / "sessions-payload")
        (root / "sessions").symlink_to(REPO_DEPLOY_DIR / "sessions")
        return root

    @property
    def real_payload(self) -> Path:
        return REPO_DEPLOY_DIR


@pytest.fixture
def setup_account(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> SetupAccount:
    return SetupAccount(tmp_path, monkeypatch)


@pytest.fixture
def edge_env(setup_account, monkeypatch):
    """A setup account with a short lock wait, a small payload and the layout module at hand."""
    import cfab_cli.branchlib.layout as layout

    monkeypatch.setattr(layout, "LOCK_WAIT_SECONDS", 0.2)
    setup_account.payload = setup_account.small_payload()
    setup_account.layout = layout
    return setup_account


def setup_engine():
    from cfab_cli.setup import engine

    return engine


def hold_branch_lock(path: Path) -> None:
    """A branch lock owned by this live process, so every waiter times out."""
    import json

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"pid": os.getpid(), "operation": "test", "acquired_at": "now"}))
