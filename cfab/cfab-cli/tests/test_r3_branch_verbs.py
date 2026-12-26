"""Requirement 3 (RD Req #3): `cfab branch` verb family (closes C3 branch slice).

`cfab_branch` manages a FIXED, non-CFAB_DIR-overridable path
(``~/.cfab-branches/metadata.json`` — see ``cfab_branch/config.py``), so
it is not safely exercisable against the ``cfab_dir`` temp-store fixture
the rest of this suite relies on. These tests instead monkeypatch
``cfab_cli.verbs.branch._import_cfab_branch`` to return fake
``operations``/``registry`` modules — this is the CLI gateway's own test
responsibility (the wrapping/envelope/error-mapping logic), not branch-lib's
internal filesystem behavior (that is branch-lib's own test suite's job;
see ``cfab/branch-lib/tests/``).
"""

from __future__ import annotations

import json
import types
from pathlib import Path
from unittest.mock import Mock

import pytest
from click.testing import CliRunner


# ---------------------------------------------------------------------------
# Fake cfab_branch exception classes (mirror the real ones' shape)
# ---------------------------------------------------------------------------


class FakeBranchNotFoundError(Exception):
    pass


class FakeBranchExistsError(Exception):
    pass


class FakeBranchNotInitializedError(Exception):
    pass


class FakeProtectedBranchError(Exception):
    pass


class FakeActiveBranchError(Exception):
    pass


class FakeRunInFlightError(Exception):
    def __init__(self, branch: str, run_ids: list[str]):
        super().__init__(f"Branch '{branch}' has in-flight run(s): {run_ids}")
        self.branch = branch
        self.run_ids = run_ids


def _fake_modules(**overrides) -> tuple[types.SimpleNamespace, types.SimpleNamespace]:
    registry = types.SimpleNamespace(
        BranchNotFoundError=FakeBranchNotFoundError,
        BranchExistsError=FakeBranchExistsError,
        BranchNotInitializedError=FakeBranchNotInitializedError,
        ProtectedBranchError=FakeProtectedBranchError,
        ActiveBranchError=FakeActiveBranchError,
    )
    ops = types.SimpleNamespace(
        RunInFlightError=FakeRunInFlightError,
        switch_branch=Mock(),
        list_branches=Mock(),
        get_current_branch=Mock(),
        create_branch=Mock(),
        delete_branch=Mock(),
        rename_branch=Mock(),
    )
    for k, v in overrides.items():
        setattr(ops, k, v)
    return ops, registry


def invoke(cfab_dir: Path, args: list[str], patch_import) -> dict:
    import cfab_cli.verbs.branch as branch_mod

    with patch_import(branch_mod):
        from cfab_cli.cli import cli

        runner = CliRunner()
        result = runner.invoke(
            cli, args, catch_exceptions=False, obj={"human": False, "cfab_dir": cfab_dir}
        )
        return json.loads(result.output)


def invoke_raw(cfab_dir: Path, args: list[str], patch_import):
    import cfab_cli.verbs.branch as branch_mod

    with patch_import(branch_mod):
        from cfab_cli.cli import cli

        runner = CliRunner()
        return runner.invoke(cli, args, obj={"human": False, "cfab_dir": cfab_dir})


class _PatchImport:
    """Context manager: monkeypatch `_import_cfab_branch` to return fakes."""

    def __init__(self, ops, registry):
        self.ops = ops
        self.registry = registry

    def __call__(self, branch_mod):
        self._branch_mod = branch_mod
        return self

    def __enter__(self):
        self._orig = self._branch_mod._import_cfab_branch
        self._branch_mod._import_cfab_branch = lambda: (self.ops, self.registry)
        return self

    def __exit__(self, *exc):
        self._branch_mod._import_cfab_branch = self._orig
        return False


# ---------------------------------------------------------------------------
# branch switch
# ---------------------------------------------------------------------------


class TestBranchSwitch:
    def test_happy_path_wraps_operations_result(self, cfab_dir: Path) -> None:
        ops, registry = _fake_modules()
        ops.switch_branch.return_value = {
            "previous": "main",
            "current": "main-q3",
            "staleness": {"fts_stale": False, "vector_stale": False, "fts_reason": "ok", "vector_reason": "ok"},
            "mcp_message": "",
            "in_flight_message": "",
        }
        data = invoke(cfab_dir, ["branch", "switch", "main-q3"], _PatchImport(ops, registry))
        assert data["ok"] is True
        assert data["post_cascade"]["statuses"]["main-q3"] == "active"
        ops.switch_branch.assert_called_once_with("main-q3", force=False)

    def test_switch_writes_manifest_as_final_step(self, cfab_dir: Path) -> None:
        ops, registry = _fake_modules()
        ops.switch_branch.return_value = {
            "previous": "main",
            "current": "main-q3",
            "staleness": {"fts_stale": False, "vector_stale": False, "fts_reason": "", "vector_reason": ""},
            "mcp_message": "",
            "in_flight_message": "",
        }
        invoke(cfab_dir, ["branch", "switch", "main-q3"], _PatchImport(ops, registry))

        from cfab_cli import manifest

        manifest_data = manifest.read_manifest(cfab_dir)
        assert manifest_data is not None
        assert manifest_data["active_branch"] == "main-q3"
        assert manifest_data["generation"] >= 1

    def test_switch_to_already_current_branch_is_idempotent(self, cfab_dir: Path) -> None:
        """switch_branch itself handles the no-op case; the gateway just wraps it."""
        ops, registry = _fake_modules()
        ops.switch_branch.return_value = {
            "previous": "main",
            "current": "main",
            "staleness": {"fts_stale": False, "vector_stale": False, "fts_reason": "", "vector_reason": ""},
            "mcp_message": "",
            "in_flight_message": "",
        }
        data = invoke(cfab_dir, ["branch", "switch", "main"], _PatchImport(ops, registry))
        assert data["ok"] is True
        assert data["post_cascade"]["result"]["previous"] == data["post_cascade"]["result"]["current"]

    def test_branch_not_found_maps_to_validation_exit_1(self, cfab_dir: Path) -> None:
        ops, registry = _fake_modules()
        ops.switch_branch.side_effect = FakeBranchNotFoundError("Branch 'ghost' not found")
        result = invoke_raw(cfab_dir, ["branch", "switch", "ghost"], _PatchImport(ops, registry))
        data = json.loads(result.output)
        assert data["ok"] is False
        assert result.exit_code == 1

    def test_run_in_flight_maps_to_precondition_exit_1(self, cfab_dir: Path) -> None:
        ops, registry = _fake_modules()
        ops.switch_branch.side_effect = FakeRunInFlightError("main", ["run-0142"])
        result = invoke_raw(cfab_dir, ["branch", "switch", "main-q3"], _PatchImport(ops, registry))
        data = json.loads(result.output)
        assert data["ok"] is False
        assert result.exit_code == 1
        assert data["error"]["details"]["run_ids"] == ["run-0142"]

    def test_lock_timeout_maps_to_exit_4(self, cfab_dir: Path) -> None:
        ops, registry = _fake_modules()
        ops.switch_branch.side_effect = TimeoutError("Could not acquire branch lock within 30s")
        result = invoke_raw(cfab_dir, ["branch", "switch", "main-q3"], _PatchImport(ops, registry))
        data = json.loads(result.output)
        assert data["ok"] is False
        assert data["error"]["code"] == "LOCK_TIMEOUT"
        assert result.exit_code == 4

    def test_os_error_maps_to_io_exit_2(self, cfab_dir: Path) -> None:
        ops, registry = _fake_modules()
        ops.switch_branch.side_effect = OSError("disk full")
        result = invoke_raw(cfab_dir, ["branch", "switch", "main-q3"], _PatchImport(ops, registry))
        data = json.loads(result.output)
        assert data["ok"] is False
        assert result.exit_code == 2

    def test_branch_not_initialized_maps_to_exit_1(self, cfab_dir: Path) -> None:
        ops, registry = _fake_modules()
        ops.switch_branch.side_effect = FakeBranchNotInitializedError("not initialized")
        result = invoke_raw(cfab_dir, ["branch", "switch", "main-q3"], _PatchImport(ops, registry))
        assert result.exit_code == 1


# ---------------------------------------------------------------------------
# branch list / current
# ---------------------------------------------------------------------------


class TestBranchListCurrent:
    def test_list_returns_data_shape(self, cfab_dir: Path) -> None:
        ops, registry = _fake_modules()
        ops.list_branches.return_value = [
            {"name": "main", "created_at": "2026-01-01T00:00:00Z", "description": None, "is_active": True},
        ]
        data = invoke(cfab_dir, ["branch", "list"], _PatchImport(ops, registry))
        assert data["ok"] is True
        assert data["data"][0]["name"] == "main"

    def test_current_returns_active_branch(self, cfab_dir: Path) -> None:
        ops, registry = _fake_modules()
        ops.get_current_branch.return_value = "main"
        data = invoke(cfab_dir, ["branch", "current"], _PatchImport(ops, registry))
        assert data["ok"] is True
        assert data["data"]["active_branch"] == "main"

    def test_list_not_initialized_maps_to_exit_1(self, cfab_dir: Path) -> None:
        ops, registry = _fake_modules()
        ops.list_branches.side_effect = FakeBranchNotInitializedError("not initialized")
        result = invoke_raw(cfab_dir, ["branch", "list"], _PatchImport(ops, registry))
        assert result.exit_code == 1


# ---------------------------------------------------------------------------
# branch create
# ---------------------------------------------------------------------------


class TestBranchCreate:
    def test_create_happy_path(self, cfab_dir: Path, tmp_path: Path) -> None:
        ops, registry = _fake_modules()
        branch_dir = tmp_path / "branches" / "main-q3"
        ops.create_branch.return_value = branch_dir
        data = invoke(cfab_dir, ["branch", "create", "main-q3"], _PatchImport(ops, registry))
        assert data["ok"] is True
        assert data["post_cascade"]["statuses"]["main-q3"] == "created"
        assert str(branch_dir) in data["post_cascade"]["files_touched"]

    def test_create_invalid_name_maps_to_validation_exit_1(self, cfab_dir: Path) -> None:
        ops, registry = _fake_modules()
        ops.create_branch.side_effect = ValueError("Branch name cannot be empty")
        result = invoke_raw(cfab_dir, ["branch", "create", "bad name"], _PatchImport(ops, registry))
        assert result.exit_code == 1

    def test_create_already_exists_maps_to_exit_1(self, cfab_dir: Path) -> None:
        ops, registry = _fake_modules()
        ops.create_branch.side_effect = FakeBranchExistsError("Branch 'main-q3' already exists")
        result = invoke_raw(cfab_dir, ["branch", "create", "main-q3"], _PatchImport(ops, registry))
        assert result.exit_code == 1


# ---------------------------------------------------------------------------
# branch delete — non-interactive by construction
# ---------------------------------------------------------------------------


class TestBranchDelete:
    def test_delete_happy_path_no_prompt(self, cfab_dir: Path) -> None:
        """No click.confirm anywhere in the call path — CliRunner has no
        stdin/TTY by default, so a hang here would fail/timeout the test."""
        ops, registry = _fake_modules()
        ops.delete_branch.return_value = True
        data = invoke(cfab_dir, ["branch", "delete", "main-q3"], _PatchImport(ops, registry))
        assert data["ok"] is True
        assert data["post_cascade"]["statuses"]["main-q3"] == "deleted"

    def test_delete_protected_branch_maps_to_exit_1(self, cfab_dir: Path) -> None:
        ops, registry = _fake_modules()
        ops.delete_branch.side_effect = FakeProtectedBranchError("Cannot delete protected branch 'main'")
        result = invoke_raw(cfab_dir, ["branch", "delete", "main"], _PatchImport(ops, registry))
        assert result.exit_code == 1

    def test_delete_active_branch_maps_to_exit_1(self, cfab_dir: Path) -> None:
        ops, registry = _fake_modules()
        ops.delete_branch.side_effect = FakeActiveBranchError("Cannot delete active branch")
        result = invoke_raw(cfab_dir, ["branch", "delete", "main-q3"], _PatchImport(ops, registry))
        assert result.exit_code == 1

    def test_delete_nonexistent_branch_structured_error(self, cfab_dir: Path) -> None:
        ops, registry = _fake_modules()
        ops.delete_branch.side_effect = FakeBranchNotFoundError("Branch 'ghost' not found")
        result = invoke_raw(cfab_dir, ["branch", "delete", "ghost"], _PatchImport(ops, registry))
        data = json.loads(result.output)
        assert data["ok"] is False
        assert result.exit_code == 1


# ---------------------------------------------------------------------------
# branch rename
# ---------------------------------------------------------------------------


class TestBranchRename:
    def test_rename_happy_path(self, cfab_dir: Path) -> None:
        ops, registry = _fake_modules()
        ops.rename_branch.return_value = True
        data = invoke(cfab_dir, ["branch", "rename", "old-name", "new-name"], _PatchImport(ops, registry))
        assert data["ok"] is True
        assert data["post_cascade"]["statuses"]["new-name"] == "renamed"

    def test_rename_protected_branch_maps_to_exit_1(self, cfab_dir: Path) -> None:
        ops, registry = _fake_modules()
        ops.rename_branch.side_effect = FakeProtectedBranchError("Cannot rename protected branch 'main'")
        result = invoke_raw(cfab_dir, ["branch", "rename", "main", "renamed-main"], _PatchImport(ops, registry))
        assert result.exit_code == 1

    def test_rename_exists_maps_to_exit_1(self, cfab_dir: Path) -> None:
        ops, registry = _fake_modules()
        ops.rename_branch.side_effect = FakeBranchExistsError("Branch 'taken' already exists")
        result = invoke_raw(cfab_dir, ["branch", "rename", "old", "taken"], _PatchImport(ops, registry))
        assert result.exit_code == 1


# ---------------------------------------------------------------------------
# Packaging seam
# ---------------------------------------------------------------------------


class TestImportSeam:
    def test_import_cfab_branch_resolves_in_monorepo_checkout(self) -> None:
        """Confirms the R3 packaging seam: cfab_branch imports cleanly
        either from a pipx-injected venv or (dev/test fallback) from the
        sibling branch-lib source tree — never branch-lib/build/."""
        from cfab_cli.verbs.branch import _import_cfab_branch

        ops, registry = _import_cfab_branch()
        assert hasattr(ops, "switch_branch")
        assert hasattr(registry, "BranchNotFoundError")
        # Never the stale build/ copy.
        assert "build" not in ops.__file__
