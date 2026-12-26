"""Tests for R5 (G15): integration delete must match on id, not slug.

Agent-created entries use the id key. The old code filtered on slug and
would never remove id-keyed entries, leaving an orphaned index row while
deleting the .md file. The fix changes the filter to i.get("id").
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


def _seed_id_keyed_entry(cfab_dir: Path, integration_id: str) -> None:
    """Write an agent-style id-keyed entry directly into the index."""
    from cfab_cli.engine.hooks import now_utc

    index_path = cfab_dir / "knowledge" / "integrations" / "index.json"
    md_path = cfab_dir / "knowledge" / "integrations" / f"{integration_id}.md"

    index_path.parent.mkdir(parents=True, exist_ok=True)
    md_path.write_text(f"# {integration_id}\n", encoding="utf-8")

    now = now_utc()
    existing = {"integrations": []}
    if index_path.exists():
        existing = json.loads(index_path.read_text())
    existing["integrations"].append({
        "id": integration_id,
        "name": f"Integration {integration_id}",
        "type": "rest_api",
        "status": "active",
        "description": "Test integration",
        "projects": ["proj-a", "proj-b"],
        "documented_at": now,
    })
    existing["updated_at"] = now
    index_path.write_text(json.dumps(existing, indent=2), encoding="utf-8")


class TestIntegrationDeleteR5:
    """R5: integration delete must key on id, not slug."""

    def test_delete_id_keyed_entry_removes_from_index(self, cfab_dir: Path) -> None:
        """Deleting an id-keyed entry must decrement the registry count."""
        _seed_id_keyed_entry(cfab_dir, "my-integration")

        # Verify it exists
        index = json.loads(
            (cfab_dir / "knowledge" / "integrations" / "index.json").read_text()
        )
        assert len(index["integrations"]) == 1

        data = invoke(cfab_dir, ["integration", "delete", "my-integration"])
        assert data["ok"] is True

        # Registry entry must be gone
        index = json.loads(
            (cfab_dir / "knowledge" / "integrations" / "index.json").read_text()
        )
        assert len(index["integrations"]) == 0

    def test_delete_id_keyed_entry_unlinks_md(self, cfab_dir: Path) -> None:
        """Deleting an id-keyed entry must also remove the .md file."""
        _seed_id_keyed_entry(cfab_dir, "my-integration")
        md_path = cfab_dir / "knowledge" / "integrations" / "my-integration.md"
        assert md_path.exists()

        invoke(cfab_dir, ["integration", "delete", "my-integration"])
        assert not md_path.exists()

    def test_delete_does_not_orphan_other_entries(self, cfab_dir: Path) -> None:
        """Deleting one entry must not remove other id-keyed entries."""
        _seed_id_keyed_entry(cfab_dir, "integ-alpha")
        _seed_id_keyed_entry(cfab_dir, "integ-beta")

        invoke(cfab_dir, ["integration", "delete", "integ-alpha"])

        index = json.loads(
            (cfab_dir / "knowledge" / "integrations" / "index.json").read_text()
        )
        ids = [i.get("id") for i in index["integrations"]]
        assert "integ-alpha" not in ids
        assert "integ-beta" in ids

    def test_delete_missing_integration_raises_precondition(self, cfab_dir: Path) -> None:
        """Deleting a non-existent integration raises PRECONDITION_ERROR."""
        runner = CliRunner()
        result = runner.invoke(
            cli,
            ["integration", "delete", "nonexistent"],
            catch_exceptions=False,
            obj={"human": False, "cfab_dir": cfab_dir},
        )
        data = json.loads(result.output)
        assert data["ok"] is False
        assert data["error"]["code"] == "PRECONDITION_ERROR"
