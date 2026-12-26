"""Requirement 9 (RD Req #9): `testconfig set` — per-project test config write.

Per the RD's Unit Test Plan §Requirement 9.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from click.testing import CliRunner


_CONFIG = {
    "version": 1,
    "lint": {"enabled": True, "instructions": ""},
    "type_check": {"enabled": True, "instructions": ""},
    "unit_tests": {"enabled": True, "instructions": ""},
    "deploy": {"enabled": False, "instructions": ""},
    "smoke_test": {"enabled": False, "instructions": ""},
    "e2e": {"enabled": False, "instructions": ""},
    "manual": {"enabled": False, "instructions": ""},
}


def invoke(cfab_dir: Path, args: list[str], input: str | None = None) -> dict:
    from cfab_cli.cli import cli

    runner = CliRunner()
    result = runner.invoke(
        cli, args, input=input, catch_exceptions=False, obj={"human": False, "cfab_dir": cfab_dir}
    )
    return json.loads(result.output)


def invoke_raw(cfab_dir: Path, args: list[str], input: str | None = None):
    from cfab_cli.cli import cli

    runner = CliRunner()
    return runner.invoke(cli, args, input=input, obj={"human": False, "cfab_dir": cfab_dir})


def _make_project_dir(cfab_dir: Path, project_id: str = "atlas-portal") -> Path:
    project_dir = cfab_dir / "knowledge" / "projects" / project_id
    project_dir.mkdir(parents=True, exist_ok=True)
    return project_dir


class TestTestconfigSet:
    def test_happy_path_stdin_round_trips(self, cfab_dir: Path) -> None:
        _make_project_dir(cfab_dir)
        data = invoke(
            cfab_dir,
            ["testconfig", "set", "atlas-portal", "--config-file", "-"],
            input=json.dumps(_CONFIG),
        )
        assert data["ok"] is True

        config_path = cfab_dir / "knowledge" / "projects" / "atlas-portal" / "test-config.json"
        assert config_path.exists()
        written = json.loads(config_path.read_text())
        assert written == _CONFIG

    def test_config_file_path_variant(self, cfab_dir: Path, tmp_path: Path) -> None:
        _make_project_dir(cfab_dir)
        cfg_file = tmp_path / "cfg.json"
        cfg_file.write_text(json.dumps(_CONFIG), encoding="utf-8")
        data = invoke(cfab_dir, ["testconfig", "set", "atlas-portal", "--config-file", str(cfg_file)])
        assert data["ok"] is True

    def test_missing_config_file_emits_envelope_not_traceback(
        self, cfab_dir: Path, tmp_path: Path
    ) -> None:
        """`--config-file <nonexistent>` must emit a JSON error envelope
        (exit 1), NOT escape as a raw PreconditionError traceback (R7/C1)."""
        _make_project_dir(cfab_dir)
        missing = tmp_path / "does-not-exist.json"
        result = invoke_raw(
            cfab_dir,
            ["testconfig", "set", "atlas-portal", "--config-file", str(missing)],
        )
        # No uncaught exception may propagate — the verb must emit an envelope.
        assert result.exception is None or isinstance(result.exception, SystemExit)
        data = json.loads(result.output)
        assert data["ok"] is False
        assert data["error"]["code"] == "PRECONDITION_ERROR"
        assert result.exit_code == 1

    def test_reset_replaces_cleanly(self, cfab_dir: Path) -> None:
        _make_project_dir(cfab_dir)
        invoke(cfab_dir, ["testconfig", "set", "atlas-portal", "--config-file", "-"], input=json.dumps(_CONFIG))
        updated = dict(_CONFIG)
        updated["version"] = 2
        invoke(cfab_dir, ["testconfig", "set", "atlas-portal", "--config-file", "-"], input=json.dumps(updated))

        config_path = cfab_dir / "knowledge" / "projects" / "atlas-portal" / "test-config.json"
        written = json.loads(config_path.read_text())
        assert written["version"] == 2

    def test_index_json_and_projects_json_untouched(self, cfab_dir: Path) -> None:
        _make_project_dir(cfab_dir)
        index_json = cfab_dir / "knowledge" / "projects" / "atlas-portal" / "index.json"
        index_json.write_text('{"id": "atlas-portal"}', encoding="utf-8")
        projects_json = cfab_dir / "knowledge" / "projects.json"
        projects_json.parent.mkdir(parents=True, exist_ok=True)
        projects_json.write_text('{"projects": []}', encoding="utf-8")

        index_before = index_json.stat().st_mtime_ns
        projects_before = projects_json.stat().st_mtime_ns

        invoke(cfab_dir, ["testconfig", "set", "atlas-portal", "--config-file", "-"], input=json.dumps(_CONFIG))

        assert index_json.stat().st_mtime_ns == index_before
        assert projects_json.stat().st_mtime_ns == projects_before

    def test_unknown_project_is_precondition_error(self, cfab_dir: Path) -> None:
        data = invoke(cfab_dir, ["testconfig", "set", "ghost-project", "--config-file", "-"], input="{}")
        assert data["ok"] is False
        assert data["error"]["code"] == "PRECONDITION_ERROR"

    def test_malformed_json_is_validation_error(self, cfab_dir: Path) -> None:
        _make_project_dir(cfab_dir)
        result = invoke_raw(
            cfab_dir, ["testconfig", "set", "atlas-portal", "--config-file", "-"], input="{not valid json"
        )
        data = json.loads(result.output)
        assert data["ok"] is False
        assert result.exit_code == 1

    def test_non_object_payload_rejected(self, cfab_dir: Path) -> None:
        _make_project_dir(cfab_dir)
        data = invoke(
            cfab_dir, ["testconfig", "set", "atlas-portal", "--config-file", "-"], input=json.dumps([1, 2, 3])
        )
        assert data["ok"] is False

    def test_malformed_check_shape_rejected(self, cfab_dir: Path) -> None:
        _make_project_dir(cfab_dir)
        data = invoke(
            cfab_dir, ["testconfig", "set", "atlas-portal", "--config-file", "-"],
            input=json.dumps({**_CONFIG, "lint": "not-an-object"}),
        )
        assert data["ok"] is False

    def test_default_ish_config_accepted(self, cfab_dir: Path) -> None:
        """version + seven checks each with enabled — the canonical shape."""
        _make_project_dir(cfab_dir)
        data = invoke(
            cfab_dir, ["testconfig", "set", "atlas-portal", "--config-file", "-"], input=json.dumps(_CONFIG)
        )
        assert data["ok"] is True

    def test_lock_timeout_maps_to_exit_4(
        self, cfab_dir: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _make_project_dir(cfab_dir)

        import cfab_cli.verbs.knowledge.testconfig as testconfig_mod

        def _boom(*args, **kwargs):
            raise testconfig_mod.LockTimeoutError("could not acquire lock")

        monkeypatch.setattr(testconfig_mod, "Transaction", lambda *a, **kw: _RaisingTxn(_boom))

        result = invoke_raw(
            cfab_dir, ["testconfig", "set", "atlas-portal", "--config-file", "-"], input=json.dumps(_CONFIG)
        )
        data = json.loads(result.output)
        assert data["ok"] is False
        assert data["error"]["code"] == "LOCK_TIMEOUT"
        assert result.exit_code == 4


class _RaisingTxn:
    """Minimal context manager stand-in that raises on __enter__ (simulates
    a lock-acquisition timeout without needing real concurrent processes)."""

    def __init__(self, raiser):
        self._raiser = raiser

    def __enter__(self):
        self._raiser()

    def __exit__(self, *exc):
        return False

    def write_json(self, *args, **kwargs):
        pass
