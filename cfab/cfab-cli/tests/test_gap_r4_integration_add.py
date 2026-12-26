"""Tests for R4 (G14): integration add must write id-keyed entry + validate.

The old code wrote a stub {slug, name, added_at} under the slug key.
The fix writes {id, name, description, type, projects[], status, documented_at}
under the id key, with validation: project existence, min-2, enum membership,
and unique id.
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


def _seed_projects(cfab_dir: Path, project_ids: list[str]) -> None:
    """Write a projects.json with the given project IDs."""
    from cfab_cli.engine.hooks import now_utc

    projects_file = cfab_dir / "knowledge" / "projects.json"
    projects_file.parent.mkdir(parents=True, exist_ok=True)
    now = now_utc()
    projects_data = {
        "projects": [
            {"id": pid, "name": f"Project {pid}", "updated_at": now}
            for pid in project_ids
        ]
    }
    projects_file.write_text(json.dumps(projects_data, indent=2), encoding="utf-8")


def _read_index(cfab_dir: Path) -> dict:
    index_path = cfab_dir / "knowledge" / "integrations" / "index.json"
    return json.loads(index_path.read_text())


# ---------------------------------------------------------------------------
# Happy-path tests
# ---------------------------------------------------------------------------

class TestIntegrationAddHappyPathR4:
    """R4: integration add must write an id-keyed entry with all fields."""

    def test_entry_keyed_by_id(self, cfab_dir: Path) -> None:
        """Entry in index.json must use 'id', not 'slug'."""
        _seed_projects(cfab_dir, ["proj-a", "proj-b"])
        data = invoke(
            cfab_dir,
            [
                "integration", "add",
                "my-integ",
                "--name", "My Integration",
                "--projects", "proj-a,proj-b",
                "--type", "rest_api",
                "--status", "active",
            ],
            input="# My Integration\n",
        )
        assert data["ok"] is True

        index = _read_index(cfab_dir)
        entries = index["integrations"]
        assert len(entries) == 1
        entry = entries[0]
        assert entry.get("id") == "my-integ"
        assert "slug" not in entry

    def test_all_fields_written(self, cfab_dir: Path) -> None:
        """All four new fields must appear in the index entry."""
        _seed_projects(cfab_dir, ["proj-a", "proj-b"])
        invoke(
            cfab_dir,
            [
                "integration", "add",
                "my-integ",
                "--name", "My Integration",
                "--projects", "proj-a,proj-b",
                "--type", "graphql",
                "--status", "planned",
                "--description", "GraphQL bridge between proj-a and proj-b",
            ],
            input="# My Integration\n",
        )

        index = _read_index(cfab_dir)
        entry = index["integrations"][0]
        assert entry["type"] == "graphql"
        assert entry["status"] == "planned"
        assert entry["description"] == "GraphQL bridge between proj-a and proj-b"
        assert entry["projects"] == ["proj-a", "proj-b"]

    def test_documented_at_is_written(self, cfab_dir: Path) -> None:
        """documented_at must be present (replaces the old added_at)."""
        _seed_projects(cfab_dir, ["p1", "p2"])
        invoke(
            cfab_dir,
            [
                "integration", "add", "i1",
                "--projects", "p1,p2",
                "--type", "rest_api",
                "--status", "active",
            ],
            input="# Integration\n",
        )

        index = _read_index(cfab_dir)
        entry = index["integrations"][0]
        assert "documented_at" in entry
        assert "added_at" not in entry

    def test_md_file_written(self, cfab_dir: Path) -> None:
        """integrations/{id}.md must be written."""
        _seed_projects(cfab_dir, ["p1", "p2"])
        invoke(
            cfab_dir,
            [
                "integration", "add", "my-integ",
                "--projects", "p1,p2",
                "--type", "rest_api",
                "--status", "active",
            ],
            input="# My Integration content\n",
        )

        md = cfab_dir / "knowledge" / "integrations" / "my-integ.md"
        assert md.exists()
        assert "My Integration content" in md.read_text()


# ---------------------------------------------------------------------------
# Validation tests
# ---------------------------------------------------------------------------

class TestIntegrationAddValidationR4:
    """R4: validation must reject invalid inputs with VALIDATION_ERROR."""

    def test_min_two_projects_required(self, cfab_dir: Path) -> None:
        """--projects with only one ID must raise VALIDATION_ERROR."""
        _seed_projects(cfab_dir, ["only-proj"])
        data = invoke(
            cfab_dir,
            [
                "integration", "add", "my-integ",
                "--projects", "only-proj",
                "--type", "rest_api",
                "--status", "active",
            ],
            input="# Integration\n",
        )
        assert data["ok"] is False
        assert data["error"]["code"] == "VALIDATION_ERROR"

    def test_unknown_project_rejected(self, cfab_dir: Path) -> None:
        """A project ID not in projects.json must raise VALIDATION_ERROR."""
        _seed_projects(cfab_dir, ["proj-a"])
        data = invoke(
            cfab_dir,
            [
                "integration", "add", "my-integ",
                "--projects", "proj-a,ghost-proj",
                "--type", "rest_api",
                "--status", "active",
            ],
            input="# Integration\n",
        )
        assert data["ok"] is False
        assert data["error"]["code"] == "VALIDATION_ERROR"
        assert "ghost-proj" in str(data["error"].get("details", ""))

    def test_invalid_type_rejected(self, cfab_dir: Path) -> None:
        """An unknown --type must raise VALIDATION_ERROR."""
        _seed_projects(cfab_dir, ["proj-a", "proj-b"])
        data = invoke(
            cfab_dir,
            [
                "integration", "add", "my-integ",
                "--projects", "proj-a,proj-b",
                "--type", "unknown_protocol",
                "--status", "active",
            ],
            input="# Integration\n",
        )
        assert data["ok"] is False
        assert data["error"]["code"] == "VALIDATION_ERROR"

    def test_invalid_status_rejected(self, cfab_dir: Path) -> None:
        """An unknown --status must raise VALIDATION_ERROR."""
        _seed_projects(cfab_dir, ["proj-a", "proj-b"])
        data = invoke(
            cfab_dir,
            [
                "integration", "add", "my-integ",
                "--projects", "proj-a,proj-b",
                "--type", "rest_api",
                "--status", "obsolete",  # not a valid status
            ],
            input="# Integration\n",
        )
        assert data["ok"] is False
        assert data["error"]["code"] == "VALIDATION_ERROR"

    def test_duplicate_id_rejected(self, cfab_dir: Path) -> None:
        """Adding an integration with an already-existing id must raise VALIDATION_ERROR."""
        _seed_projects(cfab_dir, ["proj-a", "proj-b"])

        # Add once successfully
        invoke(
            cfab_dir,
            [
                "integration", "add", "dup-integ",
                "--projects", "proj-a,proj-b",
                "--type", "rest_api",
                "--status", "active",
            ],
            input="# Integration\n",
        )

        # Add again with same id
        data = invoke(
            cfab_dir,
            [
                "integration", "add", "dup-integ",
                "--projects", "proj-a,proj-b",
                "--type", "graphql",
                "--status", "planned",
            ],
            input="# Integration (duplicate)\n",
        )
        assert data["ok"] is False
        assert data["error"]["code"] == "VALIDATION_ERROR"

    def test_all_type_enum_values_accepted(self, cfab_dir: Path) -> None:
        """All valid type enum values must be accepted without error."""
        from cfab_cli.verbs.knowledge.integration import _INTEGRATION_TYPES

        _seed_projects(cfab_dir, ["proj-a", "proj-b"])
        for i, type_val in enumerate(sorted(_INTEGRATION_TYPES)):
            data = invoke(
                cfab_dir,
                [
                    "integration", "add", f"integ-{i}",
                    "--projects", "proj-a,proj-b",
                    "--type", type_val,
                    "--status", "active",
                ],
                input=f"# Integration {type_val}\n",
            )
            assert data["ok"] is True, f"Type {type_val!r} should be valid, got: {data}"

    def test_all_status_enum_values_accepted(self, cfab_dir: Path) -> None:
        """All valid status enum values must be accepted without error."""
        from cfab_cli.verbs.knowledge.integration import _INTEGRATION_STATUSES

        _seed_projects(cfab_dir, ["proj-a", "proj-b"])
        for i, status_val in enumerate(sorted(_INTEGRATION_STATUSES)):
            data = invoke(
                cfab_dir,
                [
                    "integration", "add", f"integ-st-{i}",
                    "--projects", "proj-a,proj-b",
                    "--type", "rest_api",
                    "--status", status_val,
                ],
                input=f"# Integration {status_val}\n",
            )
            assert data["ok"] is True, f"Status {status_val!r} should be valid, got: {data}"

    def test_omitting_projects_rejected(self, cfab_dir: Path) -> None:
        """W1: --projects is now REQUIRED; omitting it must raise VALIDATION_ERROR.

        Post-migration the verb is the sole gatekeeper (no IntegrationModel
        backstops `cfab validate`), so a degenerate integration with no
        projects must be rejected rather than silently written.
        """
        data = invoke(
            cfab_dir,
            [
                "integration", "add", "bare-integ",
                "--type", "rest_api",
                "--status", "active",
            ],
            input="# Bare Integration\n",
        )
        assert data["ok"] is False
        assert data["error"]["code"] == "VALIDATION_ERROR"
        # Nothing degenerate should have been persisted.
        index_path = cfab_dir / "knowledge" / "integrations" / "index.json"
        assert not index_path.exists() or all(
            i.get("id") != "bare-integ"
            for i in json.loads(index_path.read_text()).get("integrations", [])
        )

    def test_omitting_type_rejected(self, cfab_dir: Path) -> None:
        """W1: --type is now REQUIRED; omitting it must raise VALIDATION_ERROR."""
        _seed_projects(cfab_dir, ["proj-a", "proj-b"])
        data = invoke(
            cfab_dir,
            [
                "integration", "add", "no-type",
                "--projects", "proj-a,proj-b",
                "--status", "active",
            ],
            input="# Integration\n",
        )
        assert data["ok"] is False
        assert data["error"]["code"] == "VALIDATION_ERROR"

    def test_omitting_status_rejected(self, cfab_dir: Path) -> None:
        """W1: --status is now REQUIRED; omitting it must raise VALIDATION_ERROR."""
        _seed_projects(cfab_dir, ["proj-a", "proj-b"])
        data = invoke(
            cfab_dir,
            [
                "integration", "add", "no-status",
                "--projects", "proj-a,proj-b",
                "--type", "rest_api",
            ],
            input="# Integration\n",
        )
        assert data["ok"] is False
        assert data["error"]["code"] == "VALIDATION_ERROR"

    def test_zero_projects_rejected(self, cfab_dir: Path) -> None:
        """W1: an explicitly empty --projects must raise VALIDATION_ERROR."""
        data = invoke(
            cfab_dir,
            [
                "integration", "add", "empty-projects",
                "--projects", "",
                "--type", "rest_api",
                "--status", "active",
            ],
            input="# Integration\n",
        )
        assert data["ok"] is False
        assert data["error"]["code"] == "VALIDATION_ERROR"
