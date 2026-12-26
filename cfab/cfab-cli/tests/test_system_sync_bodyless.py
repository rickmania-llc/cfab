"""Tests for the system-sync bodyless data-loss fix.

Prior behavior: `system sync` defaulted --body-file to '-' (stdin), so a
metadata-only invocation from a non-interactive shell read empty stdin and
truncated systems/{slug}.md to zero bytes while returning ok:true — the
system then vanished from `list systems`/`show system` (both skip empty
content) even though its index.json entry survived.

Fixed behavior (parity with `integration sync`):
  - --body-file omitted  → metadata-only sync, .md untouched
  - no flags at all      → VALIDATION_ERROR ("nothing to sync")
  - empty body via stdin → VALIDATION_ERROR (add/refine/sync all refuse
    to write a zero-byte doc)
"""

from __future__ import annotations

import json
from pathlib import Path

from click.testing import CliRunner

from cfab_cli.cli import cli


BODY = "# Auth System\n\n## Summary\n\nHandles authentication and sessions.\n"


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


def _system_md(cfab_dir: Path, project_id: str, slug: str) -> Path:
    return (
        cfab_dir / "knowledge" / "projects" / project_id / "systems" / f"{slug}.md"
    )


def _read_systems(cfab_dir: Path, project_id: str) -> list[dict]:
    index_json = cfab_dir / "knowledge" / "projects" / project_id / "index.json"
    data = json.loads(index_json.read_text())
    return data.get("systems", [])


def _seed_system(cfab_dir: Path) -> None:
    data = invoke(
        cfab_dir,
        [
            "system", "add", "my-proj", "auth",
            "--name", "Auth System",
            "--description", "Handles authentication and sessions",
        ],
        input=BODY,
    )
    assert data["ok"] is True


class TestSyncMetadataOnly:
    def test_bodyless_sync_preserves_md(self, cfab_dir: Path) -> None:
        """sync without --body-file must never touch the .md."""
        _seed_system(cfab_dir)
        md = _system_md(cfab_dir, "my-proj", "auth")
        before = md.read_text()

        data = invoke(
            cfab_dir,
            [
                "system", "sync", "my-proj", "auth",
                "--description", "Updated description",
            ],
        )
        assert data["ok"] is True
        assert md.read_text() == before

        entry = next(s for s in _read_systems(cfab_dir, "my-proj") if s["slug"] == "auth")
        assert entry["description"] == "Updated description"

    def test_bodyless_sync_files_touched_excludes_md(self, cfab_dir: Path) -> None:
        """Metadata-only sync must not claim it touched the .md."""
        _seed_system(cfab_dir)
        data = invoke(
            cfab_dir,
            ["system", "sync", "my-proj", "auth", "--indexed", "abc123"],
        )
        assert data["ok"] is True
        touched = data["post_cascade"]["files_touched"]
        assert len(touched) == 1
        assert touched[0].endswith("index.json")

    def test_sync_with_body_still_rewrites_md(self, cfab_dir: Path) -> None:
        """--body-file '-' keeps the original full-rewrite behavior."""
        _seed_system(cfab_dir)
        new_body = "# Auth System\n\n## Summary\n\nRewritten summary.\n"
        data = invoke(
            cfab_dir,
            ["system", "sync", "my-proj", "auth", "--body-file", "-"],
            input=new_body,
        )
        assert data["ok"] is True
        assert _system_md(cfab_dir, "my-proj", "auth").read_text() == new_body
        touched = data["post_cascade"]["files_touched"]
        assert touched[0].endswith("auth.md")

    def test_sync_with_no_flags_is_refused(self, cfab_dir: Path) -> None:
        """A sync that would change nothing is a validation error."""
        _seed_system(cfab_dir)
        data = invoke(cfab_dir, ["system", "sync", "my-proj", "auth"])
        assert data["ok"] is False
        assert data["error"]["code"] == "VALIDATION_ERROR"
        assert "nothing to sync" in data["error"]["message"]


class TestAddDuplicateRefused:
    def test_second_add_of_same_slug_is_refused(self, cfab_dir: Path) -> None:
        """Blind re-add must not append a duplicate systems[] entry."""
        _seed_system(cfab_dir)
        data = invoke(
            cfab_dir,
            ["system", "add", "my-proj", "auth"],
            input=BODY,
        )
        assert data["ok"] is False
        assert data["error"]["code"] == "VALIDATION_ERROR"
        assert "already exists" in data["error"]["message"]

        entries = [s for s in _read_systems(cfab_dir, "my-proj") if s["slug"] == "auth"]
        assert len(entries) == 1


class TestEmptyBodyRefused:
    def test_sync_empty_stdin_refused_and_md_intact(self, cfab_dir: Path) -> None:
        """The original near-miss: empty stdin must not truncate the doc."""
        _seed_system(cfab_dir)
        md = _system_md(cfab_dir, "my-proj", "auth")
        before = md.read_text()

        data = invoke(
            cfab_dir,
            ["system", "sync", "my-proj", "auth", "--body-file", "-"],
            input="",
        )
        assert data["ok"] is False
        assert data["error"]["code"] == "VALIDATION_ERROR"
        assert md.read_text() == before

    def test_add_empty_stdin_refused(self, cfab_dir: Path) -> None:
        data = invoke(
            cfab_dir,
            ["system", "add", "my-proj", "auth"],
            input="",
        )
        assert data["ok"] is False
        assert data["error"]["code"] == "VALIDATION_ERROR"
        assert not _system_md(cfab_dir, "my-proj", "auth").exists()

    def test_refine_empty_stdin_refused_and_md_intact(self, cfab_dir: Path) -> None:
        _seed_system(cfab_dir)
        md = _system_md(cfab_dir, "my-proj", "auth")
        before = md.read_text()

        data = invoke(
            cfab_dir,
            ["system", "refine", "my-proj", "auth"],
            input="",
        )
        assert data["ok"] is False
        assert data["error"]["code"] == "VALIDATION_ERROR"
        assert md.read_text() == before

    def test_integration_refine_empty_stdin_refused(self, cfab_dir: Path) -> None:
        """The shared guard also covers the integration verbs."""
        from tests.conftest import seed_projects

        seed_projects(cfab_dir, ["proj-a", "proj-b"])
        data = invoke(
            cfab_dir,
            [
                "integration", "add", "auth-bridge",
                "--projects", "proj-a,proj-b",
                "--type", "rest_api",
                "--status", "active",
            ],
            input="# Auth Bridge\n\nBridges auth.\n",
        )
        assert data["ok"] is True

        integ_md = cfab_dir / "knowledge" / "integrations" / "auth-bridge.md"
        before = integ_md.read_text()
        data = invoke(
            cfab_dir,
            ["integration", "refine", "auth-bridge"],
            input="",
        )
        assert data["ok"] is False
        assert data["error"]["code"] == "VALIDATION_ERROR"
        assert integ_md.read_text() == before
