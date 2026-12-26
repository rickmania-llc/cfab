"""Tests for R6 (G16): candidate explore/remove must use the agent path.

_candidates_path must resolve to …/systems/CANDIDATES.json, not the old
…/CANDIDATES.json root. This ensures write↔read round-trips agree.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from click.testing import CliRunner

from cfab_cli.cli import cli


def invoke(cfab_dir: Path, args: list[str], input: str | None = None) -> dict:
    runner = CliRunner()
    result = runner.invoke(
        cli,
        args,
        input=input,
        catch_exceptions=False,
        obj={"human": False, "cfab_dir": cfab_dir},
    )
    return json.loads(result.output)


class TestCandidatePathR6:
    """R6: _candidates_path resolves to …/systems/CANDIDATES.json."""

    def test_explore_writes_to_systems_subdir(self, cfab_dir: Path) -> None:
        """candidate explore should write to …/systems/CANDIDATES.json."""
        candidates_payload = json.dumps(
            {"candidates": [{"slug": "auth-service", "confidence": 0.9}]}
        )
        data = invoke(
            cfab_dir,
            ["candidate", "explore", "proj-a"],
            input=candidates_payload,
        )
        assert data["ok"] is True

        # File must be at the systems subdir path
        expected = (
            cfab_dir / "knowledge" / "projects" / "proj-a" / "systems" / "CANDIDATES.json"
        )
        assert expected.exists(), f"Expected at {expected}"

        # The old wrong path must NOT exist
        wrong_path = cfab_dir / "knowledge" / "projects" / "proj-a" / "CANDIDATES.json"
        assert not wrong_path.exists(), "Old path should not be written"

    def test_explore_then_remove_round_trip(self, cfab_dir: Path) -> None:
        """candidate explore + remove must agree on the same file path."""
        candidates_payload = json.dumps(
            {
                "candidates": [
                    {"slug": "auth-service", "confidence": 0.9},
                    {"slug": "payment-service", "confidence": 0.8},
                ]
            }
        )
        invoke(cfab_dir, ["candidate", "explore", "proj-a"], input=candidates_payload)

        # Remove should find the candidate at the correct (systems/) path
        data = invoke(cfab_dir, ["candidate", "remove", "proj-a", "auth-service"])
        assert data["ok"] is True

        # Verify one candidate remains
        expected = (
            cfab_dir / "knowledge" / "projects" / "proj-a" / "systems" / "CANDIDATES.json"
        )
        remaining = json.loads(expected.read_text())
        slugs = [c["slug"] for c in remaining.get("candidates", [])]
        assert "auth-service" not in slugs
        assert "payment-service" in slugs

    def test_files_touched_reflects_correct_path(self, cfab_dir: Path) -> None:
        """files_touched in the envelope must use the systems/ path."""
        candidates_payload = json.dumps({"candidates": []})
        data = invoke(
            cfab_dir,
            ["candidate", "explore", "proj-b"],
            input=candidates_payload,
        )
        assert data["ok"] is True
        touched = data["post_cascade"]["files_touched"]
        assert any("systems/CANDIDATES.json" in t for t in touched), (
            f"Expected systems/CANDIDATES.json in files_touched, got: {touched}"
        )

    def test_remove_fails_when_no_candidates_file(self, cfab_dir: Path) -> None:
        """candidate remove raises PRECONDITION_ERROR when CANDIDATES.json absent."""
        runner = CliRunner()
        result = runner.invoke(
            cli,
            ["candidate", "remove", "proj-missing", "some-slug"],
            catch_exceptions=False,
            obj={"human": False, "cfab_dir": cfab_dir},
        )
        data = json.loads(result.output)
        assert data["ok"] is False
        assert data["error"]["code"] == "PRECONDITION_ERROR"
