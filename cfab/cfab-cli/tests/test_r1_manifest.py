"""Requirement 1 (RD Req #1): unified store manifest / branch marker.

Covers:
- manifest.json created + bumped after a write-through mutation.
- store status read verb returns the manifest fields (data-shape envelope).
- generation strictly increases across successive mutations; never regresses.
- first-ever write creates the manifest cleanly (no pre-existing file).
- a manifest-bump failure never fails/rolls back the underlying store write
  (best-effort post-commit contract).
- a malformed pre-existing manifest.json is recreated cleanly rather than
  crashing the bump.
- the manifest write is atomic (temp+rename; no stray .tmp files after).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from click.testing import CliRunner


def invoke(cfab_dir: Path, args: list[str]) -> dict:
    from cfab_cli.cli import cli

    runner = CliRunner()
    result = runner.invoke(
        cli, args, catch_exceptions=False, obj={"human": False, "cfab_dir": cfab_dir}
    )
    return json.loads(result.output)


class TestManifestModule:
    def test_read_manifest_absent_returns_none(self, cfab_dir: Path) -> None:
        from cfab_cli import manifest

        assert manifest.read_manifest(cfab_dir) is None

    def test_default_manifest_shape(self) -> None:
        from cfab_cli import manifest

        data = manifest.default_manifest()
        assert data["store_schema_version"] == manifest.STORE_SCHEMA_VERSION
        assert data["cli_version"] == manifest.CLI_VERSION
        assert data["active_branch"] == "main"
        assert data["generation"] == 0

    def test_bump_manifest_first_write_creates_generation_1(self, cfab_dir: Path) -> None:
        from cfab_cli import manifest

        data = manifest.bump_manifest(cfab_dir)
        assert data["generation"] == 1
        assert (cfab_dir / "manifest.json").exists()

    def test_bump_manifest_strictly_increases(self, cfab_dir: Path) -> None:
        from cfab_cli import manifest

        first = manifest.bump_manifest(cfab_dir)
        second = manifest.bump_manifest(cfab_dir)
        assert second["generation"] == first["generation"] + 1

    def test_bump_manifest_preserves_active_branch_when_omitted(self, cfab_dir: Path) -> None:
        from cfab_cli import manifest

        manifest.bump_manifest(cfab_dir, active_branch="feature-x")
        second = manifest.bump_manifest(cfab_dir)
        assert second["active_branch"] == "feature-x"

    def test_bump_manifest_explicit_active_branch_overrides(self, cfab_dir: Path) -> None:
        from cfab_cli import manifest

        manifest.bump_manifest(cfab_dir, active_branch="main")
        second = manifest.bump_manifest(cfab_dir, active_branch="main-q3")
        assert second["active_branch"] == "main-q3"

    def test_malformed_manifest_recreated_cleanly(self, cfab_dir: Path) -> None:
        from cfab_cli import manifest

        manifest_path = cfab_dir / "manifest.json"
        manifest_path.parent.mkdir(parents=True, exist_ok=True)
        manifest_path.write_text("{not valid json", encoding="utf-8")

        assert manifest.read_manifest(cfab_dir) is None
        data = manifest.bump_manifest(cfab_dir)
        assert data["generation"] == 1

    def test_atomic_write_leaves_no_tmp_files(self, cfab_dir: Path) -> None:
        from cfab_cli import manifest

        manifest.bump_manifest(cfab_dir)
        tmp_files = list(cfab_dir.glob("manifest.json.*.tmp"))
        assert tmp_files == []

    def test_bump_manifest_best_effort_swallows_failure(
        self, cfab_dir: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from cfab_cli import manifest

        def _boom(*args, **kwargs):
            raise OSError("disk full")

        monkeypatch.setattr(manifest, "bump_manifest", _boom)
        result = manifest.bump_manifest_best_effort(cfab_dir)
        assert result is None  # swallowed, not raised


class TestManifestWriteThroughHook:
    def test_write_verb_creates_manifest(self, cfab_dir: Path) -> None:
        data = invoke(cfab_dir, ["create-epic", "my-epic", "My Epic"])
        assert data["ok"] is True
        assert (cfab_dir / "manifest.json").exists()

    def test_write_verb_bumps_generation_across_two_mutations(self, cfab_dir: Path) -> None:
        from cfab_cli import manifest

        invoke(cfab_dir, ["create-epic", "epic-one", "Epic One"])
        first = manifest.read_manifest(cfab_dir)
        invoke(cfab_dir, ["create-epic", "epic-two", "Epic Two"])
        second = manifest.read_manifest(cfab_dir)

        assert second["generation"] > first["generation"]

    def test_manifest_bump_failure_does_not_fail_the_write(
        self, cfab_dir: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A broken manifest bump must never roll back or fail a valid write."""
        from cfab_cli import manifest

        def _boom(*args, **kwargs):
            raise OSError("simulated manifest write failure")

        monkeypatch.setattr(manifest, "bump_manifest_best_effort", _boom)

        # Even though the hook itself raises, Transaction.__exit__ must not
        # let that exception escape and roll back the epic write — the hook
        # method wraps manifest calls but this monkeypatch replaces the
        # public best-effort entrypoint directly used by the hook, so we
        # additionally assert the hook itself does not propagate.
        from cfab_cli.engine.transaction import Transaction

        txn = Transaction(cfab_dir)
        txn.write_json(cfab_dir / "probe.json", {"a": 1})
        with txn:
            pass
        assert (cfab_dir / "probe.json").exists()


class TestStoreStatusVerb:
    def test_store_status_on_fresh_store_returns_default(self, cfab_dir: Path) -> None:
        data = invoke(cfab_dir, ["store", "status"])
        assert data["ok"] is True
        assert data["data"]["generation"] == 0
        assert data["data"]["store_schema_version"] >= 1

    def test_store_status_reflects_bumped_generation(self, cfab_dir: Path) -> None:
        invoke(cfab_dir, ["create-epic", "my-epic", "My Epic"])
        data = invoke(cfab_dir, ["store", "status"])
        assert data["data"]["generation"] >= 1

    def test_store_status_is_read_only(self, cfab_dir: Path) -> None:
        invoke(cfab_dir, ["create-epic", "my-epic", "My Epic"])
        before = json.loads((cfab_dir / "manifest.json").read_text())
        invoke(cfab_dir, ["store", "status"])
        after = json.loads((cfab_dir / "manifest.json").read_text())
        assert before == after
