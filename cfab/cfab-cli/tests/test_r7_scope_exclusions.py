"""Tests for R7: Scope exclusions baked into the surface.

Verifies that excluded verbs are absent and return structured errors.
Also verifies that:
- Content-mutating verbs expose a no-op [hook reindex] seam.

Note: 'list', 'show', 'context', and 'project' are now REGISTERED read-views
commands (not excluded). 'search' is also registered by search-absorption.
'run' is now a REGISTERED gateway group (D1 execution-gateway-surface R5:
`cfab run resume|cancel|cleanup`) — removed from `_EXCLUDED_VERBS`.
The _EXCLUDED_VERBS set covers only the remaining intentionally-absent verbs.
`index finalize` and `index reset` are registered index sub-commands; `index run`
and `index remove` stay unregistered.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from click.testing import CliRunner

from cfab_cli.cli import cli, _EXCLUDED_VERBS


# ---------------------------------------------------------------------------
# Excluded verb names (those that still yield UNKNOWN_VERB)
# ---------------------------------------------------------------------------

EXCLUDED_VERB_NAMES = [
    # Indexer verbs (FRD R6 override) — note 'run' is NOT here: it is now a
    # registered gateway group (R5), distinct from the still-excluded
    # `index run` sub-command tested separately below.
    "finalize",
    "reset",
    "remove",
    # Transaction surface verbs (D4)
    "transaction",
    "commit",
    "lock",
    "reconcile",
]


class TestExcludedVerbs:
    """Each excluded verb must return a structured error with non-zero exit."""

    @pytest.mark.parametrize("verb", EXCLUDED_VERB_NAMES)
    def test_excluded_verb_is_not_registered(self, verb: str, cfab_dir: Path) -> None:
        """Invoking an excluded top-level verb produces a non-zero exit code."""
        runner = CliRunner()
        result = runner.invoke(
            cli,
            [verb],
            obj={"human": False, "cfab_dir": cfab_dir},
        )
        # Click will return exit code 2 for unknown commands
        assert result.exit_code != 0, (
            f"Verb '{verb}' should not be registered but got exit code 0"
        )

    def test_excluded_verbs_set_matches_documented(self) -> None:
        """The _EXCLUDED_VERBS frozenset covers all documented exclusions.

        Note: 'search', 'list', 'show', 'context', 'project', and 'run' are
        all registered commands now — they must NOT be in _EXCLUDED_VERBS.
        """
        for verb in ["finalize", "reset", "remove",
                     "transaction", "commit", "lock", "reconcile"]:
            assert verb in _EXCLUDED_VERBS, f"'{verb}' not in _EXCLUDED_VERBS"
        # These are now registered read-views/gateway verbs
        for verb in ["search", "list", "show", "context", "project", "run"]:
            assert verb not in _EXCLUDED_VERBS, (
                f"'{verb}' must NOT be in _EXCLUDED_VERBS (it is now registered)"
            )

    def test_run_is_registered_not_unknown_verb(self, cfab_dir: Path) -> None:
        """`run` (R5) is a registered gateway group — invoking it with no
        subcommand yields Click's usage help/error, never the UNKNOWN_VERB
        envelope (exit 3)."""
        runner = CliRunner()
        result = runner.invoke(
            cli, ["run"], obj={"human": False, "cfab_dir": cfab_dir},
        )
        assert result.exit_code != 3, "`run` must not yield UNKNOWN_VERB exit 3"

    def test_reconcile_is_excluded(self, cfab_dir: Path) -> None:
        """reconcile is explicitly excluded — no repair capability."""
        runner = CliRunner()
        result = runner.invoke(
            cli, ["reconcile"], obj={"human": False, "cfab_dir": cfab_dir},
        )
        assert result.exit_code != 0

    def test_no_index_run_registered(self, cfab_dir: Path) -> None:
        """index run is not a sub-command of the index group."""
        runner = CliRunner()
        result = runner.invoke(
            cli,
            ["index", "run"],
            obj={"human": False, "cfab_dir": cfab_dir},
        )
        assert result.exit_code != 0

    def test_index_finalize_registered(self, cfab_dir: Path) -> None:
        runner = CliRunner()
        result = runner.invoke(
            cli,
            ["index", "finalize"],
            obj={"human": False, "cfab_dir": cfab_dir},
        )
        assert result.exit_code != 3
        assert '"UNKNOWN_VERB"' not in result.output

    def test_index_reset_registered(self, cfab_dir: Path) -> None:
        runner = CliRunner()
        result = runner.invoke(
            cli,
            ["index", "reset"],
            obj={"human": False, "cfab_dir": cfab_dir},
        )
        assert result.exit_code != 3
        assert '"UNKNOWN_VERB"' not in result.output

    def test_no_index_remove_registered(self, cfab_dir: Path) -> None:
        runner = CliRunner()
        result = runner.invoke(
            cli,
            ["index", "remove"],
            obj={"human": False, "cfab_dir": cfab_dir},
        )
        assert result.exit_code != 0


class TestReindexSeam:
    """Content-mutating verbs expose a no-op [hook reindex] seam."""

    def test_index_update_codemap_has_reindex_seam(self) -> None:
        """The _hook_reindex function exists and is a no-op."""
        from cfab_cli.verbs.knowledge.index import _hook_reindex
        result = _hook_reindex()
        assert result is None

    def test_system_add_has_reindex_seam(self) -> None:
        from cfab_cli.verbs.knowledge.system import _hook_reindex
        result = _hook_reindex()
        assert result is None

    def test_integration_add_has_reindex_seam(self) -> None:
        from cfab_cli.verbs.knowledge.integration import _hook_reindex
        result = _hook_reindex()
        assert result is None

    def test_candidate_explore_has_no_reindex(self) -> None:
        """candidate explore must NOT call _hook_reindex (NOT MCP-indexed [+P8])."""
        # candidate.py has no _hook_reindex import — verify the module doesn't
        # export or call one
        import cfab_cli.verbs.knowledge.candidate as candidate_mod
        assert not hasattr(candidate_mod, "_hook_reindex"), (
            "candidate module must NOT have _hook_reindex (CANDIDATES.json is not searchable)"
        )


class TestFrdCascadeSeam:
    """FRD cascade module is available and used by complete-quest."""

    def test_frd_cascade_module_importable(self) -> None:
        from cfab_cli.engine.frd_cascade import rewrite_frd_research_dependencies
        assert callable(rewrite_frd_research_dependencies)

    def test_frd_cascade_returns_unchanged_when_sections_absent(self) -> None:
        from cfab_cli.engine.frd_cascade import rewrite_frd_research_dependencies

        content = "# FRD\n\nNo research dependencies section here.\n"
        result = rewrite_frd_research_dependencies(
            content, "my-quest", "../quests/my-quest/grail.md", True
        )
        assert result == content  # unchanged
