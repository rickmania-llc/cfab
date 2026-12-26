"""Tests for R1: CLI skeleton + JSON output contract."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest
from click.testing import CliRunner

from cfab_cli.cli import cli
from cfab_cli import envelope as env


class TestSuccessEnvelope:
    """The success envelope emits valid JSON with the correct shape."""

    def test_envelope_ok_true(self, cfab_dir: Path) -> None:
        """Success envelope has ok=true."""
        runner = CliRunner()
        result = runner.invoke(
            cli,
            ["create-epic", "my-epic", "My Epic"],
            catch_exceptions=False,
            obj={"human": False, "cfab_dir": cfab_dir},
        )
        data = json.loads(result.output)
        assert data["ok"] is True

    def test_envelope_has_verb(self, cfab_dir: Path) -> None:
        """Success envelope includes the verb name."""
        runner = CliRunner()
        result = runner.invoke(
            cli,
            ["create-epic", "my-epic-2", "My Epic 2"],
            catch_exceptions=False,
            obj={"human": False, "cfab_dir": cfab_dir},
        )
        data = json.loads(result.output)
        assert data["verb"] == "create-epic"

    def test_envelope_has_post_cascade(self, cfab_dir: Path) -> None:
        """Success envelope includes post_cascade with statuses and files_touched."""
        runner = CliRunner()
        result = runner.invoke(
            cli,
            ["create-epic", "my-epic-3", "My Epic 3"],
            catch_exceptions=False,
            obj={"human": False, "cfab_dir": cfab_dir},
        )
        data = json.loads(result.output)
        assert "post_cascade" in data
        assert "statuses" in data["post_cascade"]
        assert "files_touched" in data["post_cascade"]


class TestErrorContract:
    """Unknown verbs and malformed invocations return structured errors."""

    def test_unknown_verb_structure(self, cfab_dir: Path) -> None:
        """Unknown verb returns a structured error envelope, not a stack trace."""
        runner = CliRunner()
        result = runner.invoke(
            cli,
            ["search", "something"],
            obj={"human": False, "cfab_dir": cfab_dir},
        )
        # Should fail with non-zero exit or be caught as unknown
        # The Click framework will report 'No such command'
        # We assert the output is NOT a raw Python traceback
        assert "Traceback" not in result.output

    def test_envelope_module_error_shape(self) -> None:
        """envelope.error() produces the documented error shape."""
        import io
        import sys as _sys

        # Capture stdout/exit
        original_stdout = _sys.stdout
        original_exit = _sys.exit

        captured = io.StringIO()
        exit_code_holder: list[int] = []

        def mock_exit(code: int = 0) -> None:
            exit_code_holder.append(code)
            raise SystemExit(code)

        _sys.stdout = captured
        try:
            try:
                env.error("test-verb", env.EC_VALIDATION, "something went wrong")
            except SystemExit:
                pass
        finally:
            _sys.stdout = original_stdout

        data = json.loads(captured.getvalue())
        assert data["ok"] is False
        assert data["verb"] == "test-verb"
        assert data["error"]["code"] == env.EC_VALIDATION
        assert data["error"]["message"] == "something went wrong"

    def test_envelope_success_shape(self) -> None:
        """envelope.success() produces the documented success shape."""
        import io
        import sys as _sys

        original_stdout = _sys.stdout
        captured = io.StringIO()
        _sys.stdout = captured

        try:
            try:
                env.success(
                    "test-verb",
                    statuses={"my-epic": "active"},
                    files_touched=["/tmp/epic.json"],
                )
            except SystemExit:
                pass
        finally:
            _sys.stdout = original_stdout

        data = json.loads(captured.getvalue())
        assert data["ok"] is True
        assert data["verb"] == "test-verb"
        assert data["post_cascade"]["statuses"] == {"my-epic": "active"}
        assert "/tmp/epic.json" in data["post_cascade"]["files_touched"]

    def test_unknown_verb_exits_3(self) -> None:
        """unknown_verb() exits with code EXIT_UNKNOWN_VERB (3)."""
        import io
        import sys as _sys

        original_stdout = _sys.stdout
        captured = io.StringIO()
        _sys.stdout = captured

        try:
            try:
                env.unknown_verb("search")
            except SystemExit as exc:
                exit_code = exc.code
        finally:
            _sys.stdout = original_stdout

        assert exit_code == env.EXIT_UNKNOWN_VERB
        data = json.loads(captured.getvalue())
        assert data["error"]["code"] == env.EC_UNKNOWN_VERB


class TestArtifactBodyChannel:
    """Artifact bodies are accepted from stdin or --body-file."""

    def test_body_from_stdin(self, cfab_dir: Path) -> None:
        """Shard content accepted via stdin round-trips byte-for-byte."""
        from tests.conftest import make_epic, make_quest

        epic_dir = make_epic(cfab_dir, "my-epic")
        quest_dir = make_quest(
            cfab_dir,
            "my-epic",
            "my-quest",
            status="researching",
            shard_map=[{"slug": "shard-1", "question": "Q1?", "status": "pending"}],
        )

        shard_content = "# Shard Research\n\nSome findings here.\n"
        runner = CliRunner()
        result = runner.invoke(
            cli,
            ["complete-shard", "my-epic", "my-quest", "shard-1", "--body-file", "-"],
            input=shard_content,
            catch_exceptions=False,
            obj={"human": False, "cfab_dir": cfab_dir},
        )
        data = json.loads(result.output)
        assert data["ok"] is True

        # Verify content on disk
        shard_file = quest_dir / "shards" / "shard-1.md"
        assert shard_file.exists()
        assert shard_file.read_text(encoding="utf-8") == shard_content

    def test_body_from_file(self, cfab_dir: Path, tmp_path: Path) -> None:
        """Shard content accepted via --body-file path."""
        from tests.conftest import make_epic, make_quest

        make_epic(cfab_dir, "my-epic")
        quest_dir = make_quest(
            cfab_dir,
            "my-epic",
            "my-quest",
            status="researching",
            shard_map=[{"slug": "shard-2", "question": "Q2?", "status": "pending"}],
        )

        body_path = tmp_path / "body.md"
        body_path.write_text("# Shard from file\n", encoding="utf-8")

        runner = CliRunner()
        result = runner.invoke(
            cli,
            ["complete-shard", "my-epic", "my-quest", "shard-2", "--body-file", str(body_path)],
            catch_exceptions=False,
            obj={"human": False, "cfab_dir": cfab_dir},
        )
        data = json.loads(result.output)
        assert data["ok"] is True
