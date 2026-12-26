"""Tests for R3 (G12): system add/sync must persist entry_points/indexed/description.

The systems[] entry must conform to the agent schema:
  {slug, name, description, entry_points, indexed}
Previously only {slug, name, added_at} was written; the three new fields
were silently dropped, blocking staleness computation.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from click.testing import CliRunner

from cfab_cli.cli import cli


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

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


def _read_systems(cfab_dir: Path, project_id: str) -> list[dict]:
    """Read systems[] from index.json for a project."""
    index_json = (
        cfab_dir / "knowledge" / "projects" / project_id / "index.json"
    )
    data = json.loads(index_json.read_text())
    return data.get("systems", [])


# ---------------------------------------------------------------------------
# Tests: system add
# ---------------------------------------------------------------------------

class TestSystemAddEntryShapeR3:
    """R3: system add must write the agent-schema entry shape."""

    def test_add_persists_description(self, cfab_dir: Path) -> None:
        """--description must be written to systems[]."""
        data = invoke(
            cfab_dir,
            [
                "system", "add",
                "my-proj", "auth",
                "--name", "Auth System",
                "--description", "Handles authentication and sessions",
            ],
            input="# Auth System\n",
        )
        assert data["ok"] is True

        systems = _read_systems(cfab_dir, "my-proj")
        auth = next(s for s in systems if s["slug"] == "auth")
        assert auth["description"] == "Handles authentication and sessions"

    def test_add_persists_entry_points(self, cfab_dir: Path) -> None:
        """--entry-points must be parsed from CSV and written to systems[]."""
        invoke(
            cfab_dir,
            [
                "system", "add",
                "my-proj", "auth",
                "--entry-points", "src/auth/index.ts,src/auth/router.ts",
            ],
            input="# Auth System\n",
        )

        systems = _read_systems(cfab_dir, "my-proj")
        auth = next(s for s in systems if s["slug"] == "auth")
        assert auth["entry_points"] == ["src/auth/index.ts", "src/auth/router.ts"]

    def test_add_persists_indexed_sha(self, cfab_dir: Path) -> None:
        """--indexed SHA must be written to systems[]."""
        invoke(
            cfab_dir,
            [
                "system", "add",
                "my-proj", "auth",
                "--indexed", "abc123def456",
            ],
            input="# Auth System\n",
        )

        systems = _read_systems(cfab_dir, "my-proj")
        auth = next(s for s in systems if s["slug"] == "auth")
        assert auth["indexed"] == "abc123def456"

    def test_add_all_three_fields(self, cfab_dir: Path) -> None:
        """All three new fields persist together."""
        invoke(
            cfab_dir,
            [
                "system", "add",
                "my-proj", "auth",
                "--description", "Auth subsystem",
                "--entry-points", "src/main.ts,src/router.ts,src/models.ts",
                "--indexed", "deadbeef1234",
            ],
            input="# Auth System\n",
        )

        systems = _read_systems(cfab_dir, "my-proj")
        auth = next(s for s in systems if s["slug"] == "auth")
        assert auth["description"] == "Auth subsystem"
        assert auth["entry_points"] == ["src/main.ts", "src/router.ts", "src/models.ts"]
        assert auth["indexed"] == "deadbeef1234"

    def test_add_omitting_optional_fields_writes_empty(self, cfab_dir: Path) -> None:
        """Omitting new options writes empty values (not absent keys)."""
        invoke(
            cfab_dir,
            ["system", "add", "my-proj", "auth"],
            input="# Auth System\n",
        )

        systems = _read_systems(cfab_dir, "my-proj")
        auth = next(s for s in systems if s["slug"] == "auth")
        assert "description" in auth
        assert auth["description"] == ""
        assert "entry_points" in auth
        assert auth["entry_points"] == []
        assert "indexed" in auth
        assert auth["indexed"] == ""

    def test_add_no_added_at_field(self, cfab_dir: Path) -> None:
        """The old added_at field must not appear in the new entry shape."""
        invoke(
            cfab_dir,
            ["system", "add", "my-proj", "auth"],
            input="# Auth System\n",
        )

        systems = _read_systems(cfab_dir, "my-proj")
        auth = next(s for s in systems if s["slug"] == "auth")
        assert "added_at" not in auth, "added_at is not part of the agent schema"

    def test_add_accepts_exactly_three_entry_points(self, cfab_dir: Path) -> None:
        """W2: exactly 3 entry-points is the documented maximum and must pass."""
        data = invoke(
            cfab_dir,
            [
                "system", "add", "my-proj", "auth",
                "--entry-points", "a.ts,b.ts,c.ts",
            ],
            input="# Auth System\n",
        )
        assert data["ok"] is True
        systems = _read_systems(cfab_dir, "my-proj")
        auth = next(s for s in systems if s["slug"] == "auth")
        assert auth["entry_points"] == ["a.ts", "b.ts", "c.ts"]

    def test_add_rejects_more_than_three_entry_points(self, cfab_dir: Path) -> None:
        """W2: >3 entry-points must raise VALIDATION_ERROR and persist nothing."""
        data = invoke(
            cfab_dir,
            [
                "system", "add", "my-proj", "auth",
                "--entry-points", "a.ts,b.ts,c.ts,d.ts",
            ],
            input="# Auth System\n",
        )
        assert data["ok"] is False
        assert data["error"]["code"] == "VALIDATION_ERROR"
        # The degenerate over-limit system must not have been written.
        index_json = (
            cfab_dir / "knowledge" / "projects" / "my-proj" / "index.json"
        )
        assert not index_json.exists() or all(
            s.get("slug") != "auth"
            for s in json.loads(index_json.read_text()).get("systems", [])
        )


# ---------------------------------------------------------------------------
# Tests: system sync
# ---------------------------------------------------------------------------

class TestSystemSyncEntryShapeR3:
    """R3: system sync must persist entry_points/indexed/description."""

    def _setup_system(self, cfab_dir: Path) -> None:
        """Create a system via add, then verify it's there."""
        invoke(
            cfab_dir,
            ["system", "add", "my-proj", "payments"],
            input="# Payments\n",
        )

    def test_sync_updates_indexed(self, cfab_dir: Path) -> None:
        """--indexed during sync must update the systems[] entry."""
        self._setup_system(cfab_dir)
        invoke(
            cfab_dir,
            ["system", "sync", "my-proj", "payments", "--indexed", "newsha9876"],
            input="# Payments (updated)\n",
        )

        systems = _read_systems(cfab_dir, "my-proj")
        payments = next(s for s in systems if s["slug"] == "payments")
        assert payments["indexed"] == "newsha9876"

    def test_sync_updates_entry_points(self, cfab_dir: Path) -> None:
        """--entry-points during sync must update the systems[] entry."""
        self._setup_system(cfab_dir)
        invoke(
            cfab_dir,
            [
                "system", "sync", "my-proj", "payments",
                "--entry-points", "src/payments/gateway.ts",
            ],
            input="# Payments (updated)\n",
        )

        systems = _read_systems(cfab_dir, "my-proj")
        payments = next(s for s in systems if s["slug"] == "payments")
        assert payments["entry_points"] == ["src/payments/gateway.ts"]

    def test_sync_updates_description(self, cfab_dir: Path) -> None:
        """--description during sync must update the systems[] entry."""
        self._setup_system(cfab_dir)
        invoke(
            cfab_dir,
            [
                "system", "sync", "my-proj", "payments",
                "--description", "Payment gateway integration",
            ],
            input="# Payments (updated)\n",
        )

        systems = _read_systems(cfab_dir, "my-proj")
        payments = next(s for s in systems if s["slug"] == "payments")
        assert payments["description"] == "Payment gateway integration"

    def test_sync_preserves_unspecified_fields(self, cfab_dir: Path) -> None:
        """Omitting a field during sync must preserve the existing value."""
        invoke(
            cfab_dir,
            [
                "system", "add", "my-proj", "payments",
                "--indexed", "oldsha",
                "--description", "Old description",
            ],
            input="# Payments\n",
        )
        # Sync without --indexed or --description
        invoke(
            cfab_dir,
            ["system", "sync", "my-proj", "payments"],
            input="# Payments (updated)\n",
        )

        systems = _read_systems(cfab_dir, "my-proj")
        payments = next(s for s in systems if s["slug"] == "payments")
        # These must be preserved (not blanked out)
        assert payments["indexed"] == "oldsha"
        assert payments["description"] == "Old description"

    def test_sync_rejects_more_than_three_entry_points(self, cfab_dir: Path) -> None:
        """W2: sync with >3 entry-points must raise VALIDATION_ERROR."""
        self._setup_system(cfab_dir)
        data = invoke(
            cfab_dir,
            [
                "system", "sync", "my-proj", "payments",
                "--entry-points", "a.ts,b.ts,c.ts,d.ts",
            ],
            input="# Payments (updated)\n",
        )
        assert data["ok"] is False
        assert data["error"]["code"] == "VALIDATION_ERROR"

    def test_sync_accepts_exactly_three_entry_points(self, cfab_dir: Path) -> None:
        """W2: sync with exactly 3 entry-points (the maximum) must pass."""
        self._setup_system(cfab_dir)
        data = invoke(
            cfab_dir,
            [
                "system", "sync", "my-proj", "payments",
                "--entry-points", "a.ts,b.ts,c.ts",
            ],
            input="# Payments (updated)\n",
        )
        assert data["ok"] is True
        systems = _read_systems(cfab_dir, "my-proj")
        payments = next(s for s in systems if s["slug"] == "payments")
        assert payments["entry_points"] == ["a.ts", "b.ts", "c.ts"]
