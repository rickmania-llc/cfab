"""Shared fixtures for the factory_bookkeeping co-located test harness.

``factory_bookkeeping`` is deployed as a standalone package (invoked via
``python3 -m factory_bookkeeping`` with ``PYTHONPATH`` pointed at this
directory) rather than pip-installed, so this conftest inserts its own
parent directory onto ``sys.path`` the same way the deploy script's
``PYTHONPATH`` does, and the same way ``cfab-ui/backend/tests/
test_factory_bookkeeping.py`` already does for its own cross-package
coverage.
"""

from __future__ import annotations

import importlib
import os
import sys
from pathlib import Path

import pytest

TEMPLATES_FACTORY_DIR = Path(__file__).resolve().parent.parent
if str(TEMPLATES_FACTORY_DIR) not in sys.path:
    sys.path.insert(0, str(TEMPLATES_FACTORY_DIR))


@pytest.fixture(autouse=True)
def isolated_session(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """No test may see, or write to, the agent session that launched the suite."""
    for name in list(os.environ):
        if name in ("CFAB_SESSION_ID", "CFAB_SESSIONS", "GEMINI_CONFIG_DIR") or name.startswith(
                ("CLAUDE", "ANTIGRAVITY")):
            monkeypatch.delenv(name)
    runtime = tmp_path / "xdg-runtime"
    runtime.mkdir(mode=0o700)
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg-data"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "xdg-state"))
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(runtime))
    monkeypatch.setenv("CFAB_SESSIONS_RECORD", "off")


@pytest.fixture(autouse=True)
def isolated_client_transcripts(isolated_session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Usage adapters resolve their transcript root from the environment; never let one reach the real home."""
    root = tmp_path / "client-config"
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(root))
    return root


@pytest.fixture(autouse=True)
def isolated_factory_tmp(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Cleanup removes /tmp/factory-{run_id}; tests must never reach the real /tmp folders of live runs."""
    root = tmp_path / "factory-tmp"
    monkeypatch.setenv("CFAB_FACTORY_TMP_ROOT", str(root))
    return root


@pytest.fixture
def fake_cfab(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Point the bookkeeping package at a temp ``$CFAB_DIR``."""
    monkeypatch.setenv("CFAB_DIR", str(tmp_path))
    yield tmp_path


@pytest.fixture
def bookkeeping_modules(fake_cfab: Path):
    """Reload the package modules under the temp CFAB_DIR."""
    for name in list(sys.modules):
        if name.startswith("factory_bookkeeping"):
            del sys.modules[name]
    pkg = importlib.import_module("factory_bookkeeping")
    paths = importlib.import_module("factory_bookkeeping.paths")
    artifacts = importlib.import_module("factory_bookkeeping.artifacts")
    locking = importlib.import_module("factory_bookkeeping.locking")
    phases = importlib.import_module("factory_bookkeeping.phases")
    state = importlib.import_module("factory_bookkeeping.state")
    reports = importlib.import_module("factory_bookkeeping.reports")
    diff = importlib.import_module("factory_bookkeeping.diff")
    progress = importlib.import_module("factory_bookkeeping.progress")
    contract = importlib.import_module("factory_bookkeeping.contract")
    usage = importlib.import_module("factory_bookkeeping.usage")
    usage_adapters = importlib.import_module("factory_bookkeeping.usage_adapters")
    metrics = importlib.import_module("factory_bookkeeping.metrics")
    models = importlib.import_module("factory_bookkeeping.models")
    findings = importlib.import_module("factory_bookkeeping.findings")
    e2e = importlib.import_module("factory_bookkeeping.e2e")
    testing = importlib.import_module("factory_bookkeeping.testing")
    outcomes = importlib.import_module("factory_bookkeeping.outcomes")
    passes = importlib.import_module("factory_bookkeeping.passes")
    scrub = importlib.import_module("factory_bookkeeping.scrub")
    main = importlib.import_module("factory_bookkeeping.__main__")

    class _Modules:
        pass

    mods = _Modules()
    mods.pkg = pkg
    mods.paths = paths
    mods.artifacts = artifacts
    mods.locking = locking
    mods.phases = phases
    mods.state = state
    mods.reports = reports
    mods.diff = diff
    mods.progress = progress
    mods.contract = contract
    mods.usage = usage
    mods.usage_adapters = usage_adapters
    mods.metrics = metrics
    mods.models = models
    mods.findings = findings
    mods.e2e = e2e
    mods.testing = testing
    mods.outcomes = outcomes
    mods.passes = passes
    mods.scrub = scrub
    mods.main = main
    return mods


@pytest.fixture
def contract_text():
    """Build a synthetic test-contract.md in the stub author's layout from {requirement: [stub ids]}."""

    def build(
        stubs: dict[int, list[str]],
        *,
        marker: bool = True,
        marker_count: int | None = None,
    ) -> str:
        lines = ["# Test Contract", ""]
        count = 0
        for number, stub_ids in stubs.items():
            lines += [f"## Requirement {number}: Inventory behaviour {number}", ""]
            for stub_id in stub_ids:
                count += 1
                lines += [
                    f"### {stub_id}: keeps imported items in input order",
                    "",
                    "- **Category**: happy_path",
                    "",
                    "```pseudo",
                    "given  a batch of two items with ids 7 and 3",
                    "when   the batch is imported",
                    "then   the result lists ids [7, 3] in that order",
                    "```",
                    "",
                ]
            lines += ["**Omitted categories**: none", ""]
        if marker:
            total = count if marker_count is None else marker_count
            lines.append(f"<!-- test_contract_complete: stub_count={total} -->")
        return "\n".join(lines) + "\n"

    return build
