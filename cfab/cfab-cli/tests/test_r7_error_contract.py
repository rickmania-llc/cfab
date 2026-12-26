"""Requirement 7 (RD Req #7): C2 error-contract hardening.

Per the RD's Unit Test Plan §Requirement 7. Covers:
- A Click usage/parse error (missing arg, bad --choice) emits the
  USAGE_ERROR envelope with the distinct exit code (5), never Click's
  plain-text/exit-2 default.
- Exits 0/1/3 for existing paths are unchanged.
- An induced LockTimeoutError -> EC_LOCK_TIMEOUT/exit 4 (not exit 2).
- An induced IntegrityError -> EC_INTEGRITY at a non-2 exit.
- A genuine store-IO fault still -> EC_IO/exit 2 (exit 2 now means only IO).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from click.testing import CliRunner


def invoke_raw(cfab_dir: Path, args: list[str]):
    from cfab_cli.cli import cli

    runner = CliRunner()
    return runner.invoke(cli, args, obj={"human": False, "cfab_dir": cfab_dir})


class TestUsageErrorEnvelope:
    def test_missing_argument_emits_usage_error_envelope(self, cfab_dir: Path) -> None:
        result = invoke_raw(cfab_dir, ["create-epic"])
        data = json.loads(result.output)
        assert data["ok"] is False
        assert data["error"]["code"] == "USAGE_ERROR"
        assert result.exit_code == 5

    def test_missing_argument_exit_code_is_distinct_from_2(self, cfab_dir: Path) -> None:
        result = invoke_raw(cfab_dir, ["create-epic"])
        assert result.exit_code not in (0, 2)

    def test_bad_choice_value_emits_usage_error_envelope(self, cfab_dir: Path) -> None:
        result = invoke_raw(cfab_dir, ["search", "x", "--mode", "bogus"])
        data = json.loads(result.output)
        assert data["ok"] is False
        assert data["error"]["code"] == "USAGE_ERROR"
        assert result.exit_code == 5

    def test_unknown_option_emits_usage_error_envelope(self, cfab_dir: Path) -> None:
        result = invoke_raw(cfab_dir, ["create-epic", "--no-such-option", "x"])
        data = json.loads(result.output)
        assert data["ok"] is False
        assert data["error"]["code"] == "USAGE_ERROR"
        assert result.exit_code == 5

    def test_usage_error_output_is_valid_json_not_plain_text(self, cfab_dir: Path) -> None:
        result = invoke_raw(cfab_dir, ["create-epic"])
        # Must parse cleanly as JSON -- no "Usage: ..." plain-text leakage.
        data = json.loads(result.output)
        assert "verb" in data

    def test_nested_group_usage_error_resolves_dotted_verb(self, cfab_dir: Path) -> None:
        result = invoke_raw(cfab_dir, ["branch", "switch"])
        data = json.loads(result.output)
        assert data["ok"] is False
        assert data["verb"] == "branch switch"
        assert result.exit_code == 5


class TestExistingExitCodesUnchanged:
    def test_success_still_exits_0(self, cfab_dir: Path) -> None:
        result = invoke_raw(cfab_dir, ["create-epic", "my-epic", "My Epic"])
        assert result.exit_code == 0
        data = json.loads(result.output)
        assert data["ok"] is True

    def test_validation_failure_still_exits_1(self, cfab_dir: Path) -> None:
        result = invoke_raw(cfab_dir, ["archive-epic", "ghost-epic"])
        assert result.exit_code == 1

    def test_unknown_verb_still_exits_3(self, cfab_dir: Path) -> None:
        result = invoke_raw(cfab_dir, ["totally-unregistered-verb"])
        assert result.exit_code == 3
        data = json.loads(result.output)
        assert data["error"]["code"] == "UNKNOWN_VERB"

    def test_version_flag_still_exits_0(self, cfab_dir: Path) -> None:
        result = invoke_raw(cfab_dir, ["--version"])
        assert result.exit_code == 0

    def test_help_flag_still_exits_0(self, cfab_dir: Path) -> None:
        result = invoke_raw(cfab_dir, ["--help"])
        assert result.exit_code == 0

    def test_bare_invocation_still_exits_0(self, cfab_dir: Path) -> None:
        result = invoke_raw(cfab_dir, [])
        assert result.exit_code == 0


class TestErrorMappingModule:
    """Direct unit tests of the shared error_mapping.emit_mapped_error classifier."""

    def _invoke_mapper(self, cfab_dir: Path, exc: Exception):
        """Call emit_mapped_error inside a CliRunner-managed process so we
        can observe its sys.exit()/stdout without tearing down pytest."""
        import click

        from cfab_cli import error_mapping

        @click.command()
        def _probe():
            error_mapping.emit_mapped_error("probe-verb", exc)

        runner = CliRunner()
        return runner.invoke(_probe, [])

    def test_lock_timeout_error_maps_to_exit_4(self, cfab_dir: Path) -> None:
        from cfab_cli.engine.transaction import LockTimeoutError

        result = self._invoke_mapper(cfab_dir, LockTimeoutError("timed out"))
        data = json.loads(result.output)
        assert result.exit_code == 4
        assert data["error"]["code"] == "LOCK_TIMEOUT"

    def test_integrity_error_maps_to_non_2_exit(self, cfab_dir: Path) -> None:
        from cfab_cli.validation.errors import IntegrityError

        result = self._invoke_mapper(cfab_dir, IntegrityError("referential integrity broken"))
        data = json.loads(result.output)
        assert result.exit_code != 2
        assert result.exit_code == 1
        assert data["error"]["code"] == "INTEGRITY_ERROR"

    def test_precondition_error_maps_to_exit_1(self, cfab_dir: Path) -> None:
        from cfab_cli.validation.errors import PreconditionError

        result = self._invoke_mapper(cfab_dir, PreconditionError("bad precondition"))
        assert result.exit_code == 1

    def test_generic_exception_still_maps_to_io_exit_2(self, cfab_dir: Path) -> None:
        """A genuine store-IO fault still -> EC_IO/exit 2 (exit 2 now means only IO)."""
        result = self._invoke_mapper(cfab_dir, OSError("disk full"))
        data = json.loads(result.output)
        assert result.exit_code == 2
        assert data["error"]["code"] == "IO_ERROR"


class TestInducedErrorsThroughLiveVerbs:
    """Induced errors through a real R4 verb dispatch (not just the mapper directly)."""

    def test_induced_lock_timeout_through_archive_project(
        self, cfab_dir: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from cfab_cli.engine.transaction import LockTimeoutError
        import cfab_cli.verbs.knowledge.project as project_mod
        from tests.conftest import write_json

        write_json(cfab_dir / "knowledge" / "projects.json", {"projects": [{"id": "atlas-portal"}]})

        class _RaisingTxn:
            def __enter__(self):
                raise LockTimeoutError("could not acquire lock")

            def __exit__(self, *exc):
                return False

            def write_json(self, *a, **kw):
                pass

        monkeypatch.setattr(project_mod, "Transaction", lambda *a, **kw: _RaisingTxn())

        result = invoke_raw(cfab_dir, ["archive-project", "atlas-portal"])
        data = json.loads(result.output)
        assert result.exit_code == 4
        assert data["error"]["code"] == "LOCK_TIMEOUT"
