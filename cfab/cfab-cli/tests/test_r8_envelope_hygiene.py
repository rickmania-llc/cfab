"""Requirement 8 (RD Req #8): envelope hygiene + missing read verb.

Per the RD's Unit Test Plan §Requirement 8. Covers:
- `show epic <slug>` returns full single-epic detail in a `data` envelope.
- `--human` is removed (docs match behavior); passing it is now a usage
  error (R7's hook), not a silently-accepted dead flag.
- The four documented payload shapes each parse under the shared
  `{ok, verb}` preamble.
- `show epic` for a nonexistent slug -> structured error; read-only
  invariant holds.
"""

from __future__ import annotations

import json
from pathlib import Path

from click.testing import CliRunner

from tests.conftest import make_epic


def invoke(cfab_dir: Path, args: list[str]) -> dict:
    from cfab_cli.cli import cli

    runner = CliRunner()
    result = runner.invoke(
        cli, args, catch_exceptions=False, obj={"human": False, "cfab_dir": cfab_dir}
    )
    return json.loads(result.output)


def invoke_raw(cfab_dir: Path, args: list[str]):
    from cfab_cli.cli import cli

    runner = CliRunner()
    return runner.invoke(cli, args, obj={"human": False, "cfab_dir": cfab_dir})


def store_fingerprint(root: Path) -> dict[str, float]:
    return {str(p): p.stat().st_mtime for p in root.rglob("*") if p.is_file()}


class TestShowEpic:
    def test_show_epic_returns_full_detail(self, cfab_dir: Path) -> None:
        make_epic(
            cfab_dir, "checkout-v2",
            quests=[{"slug": "payment-research", "name": "Payment Research", "status": "pending"}],
            features=[{"slug": "cart-sync", "name": "Cart Sync", "status": "defined"}],
        )
        data = invoke(cfab_dir, ["show", "epic", "checkout-v2"])
        assert data["ok"] is True
        assert data["data"]["slug"] == "checkout-v2"
        assert data["data"]["status"] == "active"
        assert any(q["slug"] == "payment-research" for q in data["data"]["quests"])
        assert any(f["slug"] == "cart-sync" for f in data["data"]["features"])
        assert "created_at" in data["data"]
        assert "updated_at" in data["data"]

    def test_show_epic_nonexistent_slug_structured_error(self, cfab_dir: Path) -> None:
        make_epic(cfab_dir, "checkout-v2")
        data = invoke(cfab_dir, ["show", "epic", "ghost-epic"])
        assert data["ok"] is False
        assert "available_epics" in data["error"]["details"]
        assert data["error"]["details"]["available_epics"] == ["checkout-v2"]

    def test_show_epic_read_only_invariant(self, cfab_dir: Path) -> None:
        make_epic(cfab_dir, "checkout-v2")
        before = store_fingerprint(cfab_dir)
        invoke(cfab_dir, ["show", "epic", "checkout-v2"])
        after = store_fingerprint(cfab_dir)
        assert before == after


class TestHumanFlagRemoved:
    def test_human_not_advertised_in_help(self, cfab_dir: Path) -> None:
        result = invoke_raw(cfab_dir, ["--help"])
        assert "--human" not in result.output

    def test_passing_human_flag_is_now_a_usage_error(self, cfab_dir: Path) -> None:
        """Removed, not silently accepted: passing --human is a Click usage
        error (R7's USAGE_ERROR hook), not a dead no-op."""
        result = invoke_raw(cfab_dir, ["--human", "create-epic", "x", "X"])
        data = json.loads(result.output)
        assert data["ok"] is False
        assert data["error"]["code"] == "USAGE_ERROR"
        assert result.exit_code == 5

    def test_normal_verbs_unaffected_by_human_removal(self, cfab_dir: Path) -> None:
        data = invoke(cfab_dir, ["create-epic", "my-epic", "My Epic"])
        assert data["ok"] is True


class TestFourPayloadShapes:
    """Each of the four documented shapes parses under the shared {ok, verb} preamble."""

    def test_post_cascade_shape(self, cfab_dir: Path) -> None:
        data = invoke(cfab_dir, ["create-epic", "e", "Epic"])
        assert data["ok"] is True
        assert data["verb"] == "create-epic"
        assert "post_cascade" in data
        assert "statuses" in data["post_cascade"]
        assert "files_touched" in data["post_cascade"]

    def test_data_shape(self, cfab_dir: Path) -> None:
        make_epic(cfab_dir, "e")
        data = invoke(cfab_dir, ["show", "epic", "e"])
        assert data["ok"] is True
        assert data["verb"] == "show epic"
        assert "data" in data

    def test_compact_search_shape(self, cfab_dir: Path) -> None:
        result = invoke_raw(cfab_dir, ["search", "nothing-to-find"])
        data = json.loads(result.output)
        assert data["ok"] is True
        assert data["verb"] == "search"
        assert "result_count" in data
        assert "results" in data
        # Compact: single line, no pretty-indent.
        assert "\n" not in result.output.strip()

    def test_result_shape(self, cfab_dir: Path) -> None:
        data = invoke(cfab_dir, ["validate"])
        assert data["verb"] == "validate"
        assert "result" in data
        assert "clean" in data["result"]
        assert "issues" in data["result"]

    def test_error_shape_shared_across_verb_kinds(self, cfab_dir: Path) -> None:
        data = invoke(cfab_dir, ["archive-epic", "ghost"])
        assert data["ok"] is False
        assert "code" in data["error"]
        assert "message" in data["error"]
