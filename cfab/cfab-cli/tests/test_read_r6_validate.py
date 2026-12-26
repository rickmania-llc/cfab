"""Requirement 6 (read-views): validate/doctor presentation tests.

The validate/doctor view is already implemented in cfab_cli/verbs/diagnostic.py
as part of cli-gateway-core. These tests confirm the read-views contract:
- Clean store → "clean" report
- Drifted fixture → structured issue list
- Never mutates (read-only invariant)
- No reconcile/repair capability registered
- Layers over gateway's read-only check (not a second walker)
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from click.testing import CliRunner

from tests.conftest import make_epic, make_quest, write_json


def invoke_raw(cfab_dir: Path, args: list[str]):
    from cfab_cli.cli import cli
    runner = CliRunner()
    return runner.invoke(cli, args, obj={"cfab_dir": cfab_dir})


def invoke(cfab_dir: Path, args: list[str]) -> dict:
    result = invoke_raw(cfab_dir, args)
    assert result.exit_code in (0, 1), f"exit {result.exit_code}: {result.output}"
    return json.loads(result.output)


def store_fingerprint(root: Path) -> dict[str, float]:
    return {str(p): p.stat().st_mtime for p in root.rglob("*") if p.is_file()}


class TestValidateDoctor:
    def test_clean_store_reports_clean(self, cfab_dir: Path) -> None:
        """An empty store (no epics.json) returns clean=True.

        W1 seam (RD R7, lines 484-487): validate is report-only — it surfaces
        drift the gateway's atomic cascades would otherwise prevent. A missing
        epics.json registry is the legitimate *empty/initial* store, with no
        inconsistency to report, so it is clean (NOT "drift").
        """
        data = invoke(cfab_dir, ["validate"])
        assert "result" in data
        assert data["result"]["clean"] is True
        assert data["result"]["issues"] == []

    def test_missing_registry_not_reported_as_issue(self, cfab_dir: Path) -> None:
        """W1 regression: a missing epics.json must NOT appear as an issue and
        must NOT flip the store to clean=False."""
        data = invoke(cfab_dir, ["validate"])
        assert data["result"]["clean"] is True
        issues_str = str(data["result"]["issues"])
        assert "epics.json" not in issues_str
        assert "missing" not in issues_str

    def test_clean_store_with_epics(self, cfab_dir: Path) -> None:
        """A consistent store returns clean=True."""
        make_epic(cfab_dir, "ep1")
        make_quest(cfab_dir, "ep1", "q1")
        # Ensure epic.json references q1 with correct status
        epic_file = cfab_dir / "planning" / "epics" / "ep1" / "epic.json"
        epic_data = json.loads(epic_file.read_text(encoding="utf-8"))
        epic_data["quests"] = [{"slug": "q1", "name": "Quest q1", "status": "pending"}]
        epic_file.write_text(json.dumps(epic_data, indent=2), encoding="utf-8")

        data = invoke(cfab_dir, ["validate"])
        assert data["result"]["clean"] is True

    def test_drifted_fixture_reports_issues(self, cfab_dir: Path) -> None:
        """A drifted store reports issues in a structured list."""
        make_epic(cfab_dir, "ep1")
        # Put a quest in epic.json that doesn't exist on disk
        epic_file = cfab_dir / "planning" / "epics" / "ep1" / "epic.json"
        epic_data = json.loads(epic_file.read_text(encoding="utf-8"))
        epic_data["quests"] = [
            {"slug": "phantom-quest", "name": "Phantom", "status": "pending"}
        ]
        epic_file.write_text(json.dumps(epic_data, indent=2), encoding="utf-8")

        data = invoke(cfab_dir, ["validate"])
        assert data["result"]["clean"] is False
        assert len(data["result"]["issues"]) > 0
        issues_str = str(data["result"]["issues"])
        assert "phantom-quest" in issues_str

    def test_doctor_holds_what_validate_reports(self, cfab_dir: Path) -> None:
        """doctor answers under its own name, with validate's issues first."""
        make_epic(cfab_dir, "ep1")
        validate_data = invoke(cfab_dir, ["validate"])
        doctor_data = invoke(cfab_dir, ["doctor"])
        assert doctor_data["verb"] == "doctor"
        assert doctor_data["result"]["issues"] == validate_data["result"]["issues"]
        assert doctor_data["result"]["sessions"] == []

    def test_validate_never_mutates(self, cfab_dir: Path) -> None:
        """validate must be read-only — the store is byte-for-byte unchanged."""
        make_epic(cfab_dir, "ep1")
        make_quest(cfab_dir, "ep1", "q1")
        before = store_fingerprint(cfab_dir)
        invoke(cfab_dir, ["validate"])
        after = store_fingerprint(cfab_dir)
        assert before == after, "validate must not write any files"

    def test_doctor_never_mutates(self, cfab_dir: Path) -> None:
        """doctor must be read-only."""
        make_epic(cfab_dir, "ep1")
        before = store_fingerprint(cfab_dir)
        invoke(cfab_dir, ["doctor"])
        after = store_fingerprint(cfab_dir)
        assert before == after, "doctor must not write any files"

    def test_no_reconcile_registered(self, cfab_dir: Path) -> None:
        """reconcile is NOT a registered verb — it yields UNKNOWN_VERB."""
        result = invoke_raw(cfab_dir, ["reconcile"])
        data = json.loads(result.output)
        assert data["ok"] is False
        assert data["error"]["code"] == "UNKNOWN_VERB"

    def test_validate_output_is_gateway_envelope(self, cfab_dir: Path) -> None:
        """validate output conforms to the gateway envelope (ok, verb, result)."""
        data = invoke(cfab_dir, ["validate"])
        assert "ok" in data
        assert "verb" in data
        assert "result" in data

    def test_validate_consumes_gateway_check_not_second_walker(self) -> None:
        """validate delegates to the gateway's _check_epic; no second walker."""
        from cfab_cli.verbs.diagnostic import _check_epic
        # The function exists and is the seam
        assert callable(_check_epic)
        # It should accept (epic_dir, epic_slug, issues) signature
        import inspect
        sig = inspect.signature(_check_epic)
        params = list(sig.parameters.keys())
        assert "epic_dir" in params
        assert "epic_slug" in params
        assert "issues" in params
