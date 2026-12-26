"""Requirement 8 (read-views): R6 + R8 — curated output contract and scope exclusions.

Tests for:
R6:
- All views emit the cli-gateway-core gateway envelope (ok, verb fields)
- Not-found routes through gateway's structured error contract (not a view-local one)
- Read-only invariant: full sweep of every view, store is byte-for-byte unchanged after
- Import-graph assertion: views/ does not import write/consistency or search modules

R8:
- Absent verbs (search, indexer-specific, schemas.md/template, source-content, reconcile)
  each yield "unknown verb" or are simply not present
- No context bundle bundles schemas.md/templates/mcp-usage.md
- index status exists but is read-only (not an indexer verb)
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from click.testing import CliRunner

from tests.conftest import make_epic, make_quest, make_feature, write_json


def invoke_raw(cfab_dir: Path, args: list[str], auto_migrate: bool = True):
    from cfab_cli.cli import cli
    runner = CliRunner()
    return runner.invoke(cli, args, obj={"cfab_dir": cfab_dir, "auto_migrate": auto_migrate})


def invoke(cfab_dir: Path, args: list[str], auto_migrate: bool = True) -> dict:
    result = invoke_raw(cfab_dir, args, auto_migrate=auto_migrate)
    assert result.exit_code in (0, 1), f"exit {result.exit_code}: {result.output}"
    return json.loads(result.output)


def store_fingerprint(root: Path) -> dict[str, float]:
    return {str(p): p.stat().st_mtime for p in root.rglob("*") if p.is_file()}


class TestGatewayEnvelopeConformance:
    """All views emit the gateway envelope (ok, verb) — no second contract."""

    def test_list_epics_envelope(self, cfab_dir: Path) -> None:
        data = invoke(cfab_dir, ["list", "epics"])
        assert "ok" in data
        assert "verb" in data
        assert data["verb"] == "list epics"

    def test_list_projects_envelope(self, cfab_dir: Path) -> None:
        data = invoke(cfab_dir, ["list", "projects"])
        assert "ok" in data
        assert "verb" in data

    def test_show_grail_envelope(self, cfab_dir: Path) -> None:
        make_epic(cfab_dir, "ep1")
        make_quest(cfab_dir, "ep1", "q1")
        data = invoke(cfab_dir, ["show", "grail", "ep1", "q1"])
        assert "ok" in data
        assert "verb" in data

    def test_context_status_envelope(self, cfab_dir: Path) -> None:
        data = invoke(cfab_dir, ["context", "status"])
        assert "ok" in data
        assert "verb" in data

    def test_project_path_envelope(self, cfab_dir: Path, tmp_path: Path) -> None:
        knowledge_dir = cfab_dir / "knowledge"
        knowledge_dir.mkdir(parents=True, exist_ok=True)
        write_json(knowledge_dir / "projects.json", {
            "projects": [{"id": "p1", "path": str(tmp_path), "branch": "main",
                          "display_name": "P1", "status": "indexed"}]
        })
        data = invoke(cfab_dir, ["project", "path", "p1"])
        assert "ok" in data
        assert "verb" in data
        assert data["verb"] == "project path"

    def test_not_found_uses_gateway_error_contract(self, cfab_dir: Path) -> None:
        """Not-found errors use ok=false + error.code, not a local error shape."""
        result = invoke_raw(cfab_dir, ["project", "path", "nonexistent"])
        data = json.loads(result.output)
        assert data["ok"] is False
        assert "error" in data
        assert "code" in data["error"]
        assert "message" in data["error"]
        # No custom error field outside the contract
        assert "exception" not in data
        assert "traceback" not in data

    def test_validate_envelope(self, cfab_dir: Path) -> None:
        data = invoke(cfab_dir, ["validate"])
        assert "ok" in data
        assert "verb" in data


class TestReadOnlyFullSweep:
    """After exercising every view against a fixture store, the store is unchanged."""

    def _setup_fixture_store(self, cfab_dir: Path, tmp_path: Path) -> None:
        """Build a minimal but complete fixture store."""
        # Planning layer
        make_epic(
            cfab_dir, "ep1",
            quests=[{"slug": "q1", "name": "Q1", "status": "pending"}],
            features=[{"slug": "f1", "name": "F1", "status": "draft"}],
        )
        make_quest(cfab_dir, "ep1", "q1")
        make_feature(cfab_dir, "ep1", "f1")

        # Knowledge layer
        knowledge_dir = cfab_dir / "knowledge"
        project_dir = knowledge_dir / "projects" / "p1"
        systems_dir = project_dir / "systems"
        systems_dir.mkdir(parents=True, exist_ok=True)
        (systems_dir / "auth.md").write_text("# Auth\nAuth system.", encoding="utf-8")
        write_json(project_dir / "index.json", {
            "id": "p1", "name": "P1", "description": "desc",
            "path": str(tmp_path), "branch": "main",
            "systems": [{"slug": "auth", "name": "Auth", "entry_points": []}],
            "components": [], "files": [],
        })
        integrations_dir = knowledge_dir / "integrations"
        integrations_dir.mkdir(parents=True, exist_ok=True)
        write_json(integrations_dir / "index.json", {
            "integrations": [{"id": "slack", "name": "Slack", "type": "webhook",
                               "status": "active", "description": "Slack", "projects": []}]
        })
        write_json(knowledge_dir / "projects.json", {
            "projects": [{"id": "p1", "path": str(tmp_path), "branch": "main",
                          "display_name": "P1", "status": "indexed", "git_commit": "abc"}]
        })

    def test_full_sweep_read_only(self, cfab_dir: Path, tmp_path: Path) -> None:
        self._setup_fixture_store(cfab_dir, tmp_path)
        # The lazy path migration is a write by design; warm it up so the
        # sweep below measures the views alone.
        invoke(cfab_dir, ["store", "status"])
        before = store_fingerprint(cfab_dir)

        # Exercise every view
        invoke(cfab_dir, ["list", "epics"])
        invoke(cfab_dir, ["list", "quests", "--epic", "ep1"])
        invoke(cfab_dir, ["list", "features", "--epic", "ep1"])
        invoke(cfab_dir, ["list", "projects"])
        invoke(cfab_dir, ["list", "systems"])
        invoke(cfab_dir, ["list", "systems", "--project", "p1"])
        invoke(cfab_dir, ["list", "integrations"])
        invoke(cfab_dir, ["list", "candidates", "--project", "p1"])
        invoke(cfab_dir, ["show", "quest", "ep1", "q1"])
        invoke(cfab_dir, ["show", "feature", "ep1", "f1"])
        invoke(cfab_dir, ["show", "grail", "ep1", "q1"])
        invoke(cfab_dir, ["show", "rd", "ep1", "f1", "any"])
        invoke(cfab_dir, ["show", "plan", "ep1", "f1", "any"])
        invoke(cfab_dir, ["show", "system", "p1", "auth"])
        invoke(cfab_dir, ["show", "integration", "slack"])
        invoke(cfab_dir, ["show", "index-status", "p1"])
        invoke(cfab_dir, ["context", "quest", "ep1", "q1", "--for", "shard"])
        invoke(cfab_dir, ["context", "quest", "ep1", "q1", "--for", "synthesize"])
        invoke(cfab_dir, ["context", "feature", "ep1", "f1", "--for", "rd"])
        invoke(cfab_dir, ["context", "feature", "ep1", "f1", "--for", "plan"])
        invoke(cfab_dir, ["context", "epic", "ep1", "--for", "feature"])
        invoke(cfab_dir, ["context", "epic", "ep1", "--for", "quest"])
        invoke(cfab_dir, ["context", "status"])
        invoke(cfab_dir, ["context", "overview"])
        invoke(cfab_dir, ["project", "path", "p1"])
        invoke(cfab_dir, ["validate"])
        invoke(cfab_dir, ["doctor"])

        after = store_fingerprint(cfab_dir)
        assert before == after, (
            "Full view sweep must not modify the store. "
            f"Changed files: {[k for k in after if after[k] != before.get(k)]}"
        )


class TestImportGraphIsolation:
    """The views package must not import write/consistency or search modules."""

    def _check_module_for_banned_imports(self, module_path: str) -> list[str]:
        source = Path(module_path).read_text(encoding="utf-8")
        violations = []
        if "cfab_cli.engine" in source:
            violations.append("imports engine")
        if "from ...engine" in source or "from ..engine" in source:
            violations.append("imports engine (relative)")
        if "cfab_cli.search" in source:
            violations.append("imports search")
        if "from ...search" in source or "from ..search" in source:
            violations.append("imports search (relative)")
        return violations

    def test_list_views_no_engine_search(self) -> None:
        import cfab_cli.views.list_views.cmd as m
        violations = self._check_module_for_banned_imports(m.__file__)
        assert violations == [], f"list_views.cmd violations: {violations}"

    def test_show_views_no_engine_search(self) -> None:
        import cfab_cli.views.show_views.cmd as m
        violations = self._check_module_for_banned_imports(m.__file__)
        assert violations == [], f"show_views.cmd violations: {violations}"

    def test_context_views_no_engine_search(self) -> None:
        import cfab_cli.views.context_views.cmd as m
        violations = self._check_module_for_banned_imports(m.__file__)
        assert violations == [], f"context_views.cmd violations: {violations}"

    def test_project_path_no_engine_search(self) -> None:
        import cfab_cli.views.project_path as m
        violations = self._check_module_for_banned_imports(m.__file__)
        assert violations == [], f"project_path violations: {violations}"

    def test_freshness_no_engine_search(self) -> None:
        import cfab_cli.views.freshness as m
        violations = self._check_module_for_banned_imports(m.__file__)
        assert violations == [], f"freshness violations: {violations}"

    def test_knowledge_reader_no_engine_search(self) -> None:
        import cfab_cli.views.knowledge_reader as m
        violations = self._check_module_for_banned_imports(m.__file__)
        assert violations == [], f"knowledge_reader violations: {violations}"

    def test_planning_reader_no_engine_search(self) -> None:
        import cfab_cli.views.planning_reader as m
        violations = self._check_module_for_banned_imports(m.__file__)
        assert violations == [], f"planning_reader violations: {violations}"


class TestScopeExclusions:
    """Absent verbs yield UNKNOWN_VERB; no forbidden content in bundles."""

    def test_no_schemas_in_feature_rd_bundle(self, cfab_dir: Path) -> None:
        make_epic(cfab_dir, "ep1")
        make_feature(cfab_dir, "ep1", "f1")
        data = invoke(cfab_dir, ["context", "feature", "ep1", "f1", "--for", "rd"])
        bundle_str = json.dumps(data["data"])
        assert "schemas.md" not in bundle_str
        assert "mcp-usage.md" not in bundle_str
        assert "CLAUDE.md" not in bundle_str

    def test_no_schemas_in_status_bundle(self, cfab_dir: Path) -> None:
        data = invoke(cfab_dir, ["context", "status"])
        bundle_str = json.dumps(data["data"])
        assert "schemas.md" not in bundle_str
        assert "templates" not in bundle_str.lower() or "template" not in bundle_str

    def test_index_status_is_read_only_not_indexer_verb(
        self, cfab_dir: Path, tmp_path: Path
    ) -> None:
        """show index-status is a read-only view, not an indexer operation."""
        knowledge_dir = cfab_dir / "knowledge"
        project_dir = knowledge_dir / "projects" / "p1"
        project_dir.mkdir(parents=True, exist_ok=True)
        write_json(project_dir / "index.json", {
            "id": "p1", "name": "P1", "description": "",
            "path": str(tmp_path), "branch": "main",
            "systems": [], "components": [], "files": [],
        })
        write_json(knowledge_dir / "projects.json", {
            "projects": [{"id": "p1", "path": str(tmp_path), "branch": "main",
                          "display_name": "P1", "status": "indexed"}]
        })
        before = store_fingerprint(cfab_dir)
        data = invoke(cfab_dir, ["show", "index-status", "p1"], auto_migrate=False)
        after = store_fingerprint(cfab_dir)
        assert data["ok"] is True
        assert before == after  # read-only

    def test_reconcile_yields_unknown_verb(self, cfab_dir: Path) -> None:
        result = invoke_raw(cfab_dir, ["reconcile"])
        data = json.loads(result.output)
        assert data["ok"] is False
        assert data["error"]["code"] == "UNKNOWN_VERB"

    def test_no_search_verb_in_views(self) -> None:
        """search is not registered in the views package (it's search-absorption's)."""
        from cfab_cli.views import list_views, show_views, context_views
        # search is not a sub-command of any views group
        for group_mod, group_obj in [
            (list_views, list_views.list_group),
            (show_views, show_views.show_group),
            (context_views, context_views.context_group),
        ]:
            assert "search" not in group_obj.commands, (
                f"search should not be in {group_mod.__name__}"
            )
