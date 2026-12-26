"""Requirement 5 (read-views): context-bundle tier tests.

Tests for:
- context quest --for shard|synthesize
- context feature --for rd|plan
- context epic --for feature|quest
- context status / context overview rollups
- No schemas.md / templates / mcp-usage.md in bundles
- Fresh computation (no cache)
- Freshness helper branches: missing-repo, no-commit, up-to-date, behind
- Read-only invariant
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from dataclasses import asdict
from pathlib import Path
from typing import Callable

import pytest
from click.testing import CliRunner

from tests.conftest import make_epic, make_quest, make_feature, write_json


def invoke_raw(cfab_dir: Path, args: list[str]):
    from cfab_cli.cli import cli
    runner = CliRunner()
    return runner.invoke(cli, args, obj={"cfab_dir": cfab_dir})


def invoke(cfab_dir: Path, args: list[str]) -> dict:
    result = invoke_raw(cfab_dir, args)
    assert result.exit_code in (0, 1), f"exit {result.exit_code}: {result.output}"
    return json.loads(result.output)


def store_fingerprint(root: Path) -> dict[str, float]:
    return {str(p): p.stat().st_mtime for p in root.rglob("*") if p.is_file()}


def _make_full_quest(cfab_dir: Path, epic: str, quest: str) -> None:
    """Create a quest with goal.md, shards, and a grail."""
    make_epic(cfab_dir, epic)
    quest_dir = cfab_dir / "planning" / "epics" / epic / "quests" / quest
    make_quest(
        cfab_dir, epic, quest,
        shard_map=[
            {"slug": "s1", "question": "Q1?", "status": "complete"},
            {"slug": "s2", "question": "Q2?", "status": "pending"},
        ],
        referenced_by_features=["feat-a", "feat-b"],
    )
    shards_dir = quest_dir / "shards"
    shards_dir.mkdir(parents=True, exist_ok=True)
    (shards_dir / "s1.md").write_text("# Shard 1\nAnswer.", encoding="utf-8")
    grail_file = quest_dir / "grail.md"
    grail_file.write_text("# Grail\nSynthesis.", encoding="utf-8")


class TestContextQuestShard:
    def test_shard_bundle_happy(self, cfab_dir: Path) -> None:
        _make_full_quest(cfab_dir, "ep1", "q1")
        data = invoke(cfab_dir, ["context", "quest", "ep1", "q1", "--for", "shard"])
        assert data["ok"] is True
        bundle = data["data"]
        assert "quest" in bundle
        assert "completed_shards" in bundle
        # Only complete shards
        assert len(bundle["completed_shards"]) == 1
        assert bundle["completed_shards"][0]["slug"] == "s1"

    def test_shard_bundle_does_not_include_schemas_or_templates(
        self, cfab_dir: Path
    ) -> None:
        _make_full_quest(cfab_dir, "ep1", "q1")
        data = invoke(cfab_dir, ["context", "quest", "ep1", "q1", "--for", "shard"])
        bundle_str = json.dumps(data["data"])
        assert "schemas.md" not in bundle_str
        assert "mcp-usage.md" not in bundle_str
        assert "CLAUDE.md" not in bundle_str

    def test_not_found_quest(self, cfab_dir: Path) -> None:
        make_epic(cfab_dir, "ep1")
        result = invoke_raw(cfab_dir, ["context", "quest", "ep1", "no-quest", "--for", "shard"])
        data = json.loads(result.output)
        assert data["ok"] is False

    def test_read_only_invariant(self, cfab_dir: Path) -> None:
        _make_full_quest(cfab_dir, "ep1", "q1")
        before = store_fingerprint(cfab_dir)
        invoke(cfab_dir, ["context", "quest", "ep1", "q1", "--for", "shard"])
        after = store_fingerprint(cfab_dir)
        assert before == after


class TestContextQuestSynthesize:
    def test_synthesize_bundle_includes_all_shards(self, cfab_dir: Path) -> None:
        _make_full_quest(cfab_dir, "ep1", "q1")
        data = invoke(cfab_dir, ["context", "quest", "ep1", "q1", "--for", "synthesize"])
        assert data["ok"] is True
        bundle = data["data"]
        # All shards (complete + pending)
        assert "all_shards" in bundle
        assert len(bundle["all_shards"]) == 2
        assert "grail" in bundle
        assert "quest" in bundle
        assert "referenced_by_features" in bundle["quest"]


class TestContextFeatureRd:
    def test_rd_bundle_headline(self, cfab_dir: Path) -> None:
        """feature context --for rd returns FRD + completed grails + related-knowledge refs."""
        make_epic(cfab_dir, "ep1")
        make_quest(cfab_dir, "ep1", "q1")
        # Create a grail for q1
        grail_path = (
            cfab_dir / "planning" / "epics" / "ep1" / "quests" / "q1" / "grail.md"
        )
        grail_path.parent.mkdir(parents=True, exist_ok=True)
        grail_path.write_text("# Grail\nComplete synthesis.", encoding="utf-8")

        make_feature(
            cfab_dir, "ep1", "feat1",
            quest_refs=[{"slug": "q1", "status": "complete", "provides": "Research"}],
            frd_content="# FRD\nFeature requirements.",
        )

        data = invoke(cfab_dir, ["context", "feature", "ep1", "feat1", "--for", "rd"])
        assert data["ok"] is True
        bundle = data["data"]
        assert "feature" in bundle
        assert "completed_grails" in bundle
        assert len(bundle["completed_grails"]) >= 1
        assert "related_knowledge" in bundle
        # FRD content is in the feature projection
        assert "frd_content" in bundle["feature"]
        assert "FRD" in bundle["feature"]["frd_content"]

    def test_rd_bundle_no_schemas_templates(self, cfab_dir: Path) -> None:
        make_epic(cfab_dir, "ep1")
        make_feature(cfab_dir, "ep1", "feat1")
        data = invoke(cfab_dir, ["context", "feature", "ep1", "feat1", "--for", "rd"])
        bundle_str = json.dumps(data["data"])
        assert "schemas.md" not in bundle_str
        assert "mcp-usage.md" not in bundle_str

    def test_rd_bundle_pending_quest_grail_excluded(self, cfab_dir: Path) -> None:
        """A pending quest (no grail) contributes no completed grail to the bundle."""
        make_epic(cfab_dir, "ep1")
        make_quest(cfab_dir, "ep1", "q_pending", status="pending")
        # No grail.md for q_pending
        make_feature(
            cfab_dir, "ep1", "feat1",
            quest_refs=[{"slug": "q_pending", "status": "pending", "provides": "TBD"}],
        )
        data = invoke(cfab_dir, ["context", "feature", "ep1", "feat1", "--for", "rd"])
        assert data["ok"] is True
        assert data["data"]["completed_grails"] == []

    def test_rd_bundle_stale_grail_on_incomplete_quest_excluded(
        self, cfab_dir: Path
    ) -> None:
        """W2 regression (RD R3a): a grail.md that EXISTS on disk but whose
        quest_ref is NOT complete must be excluded from the headline bundle.

        Before the W2 fix, inclusion keyed on grail.exists alone, so a
        stale/partial grail on a non-complete quest_ref would leak in. The
        bundle must gate on quest_ref completion status, not file existence.
        """
        make_epic(cfab_dir, "ep1")
        make_quest(cfab_dir, "ep1", "q_partial", status="in_progress")
        # A grail.md DOES exist on disk (stale/partial synthesis)...
        grail_path = (
            cfab_dir / "planning" / "epics" / "ep1" / "quests" / "q_partial" / "grail.md"
        )
        grail_path.parent.mkdir(parents=True, exist_ok=True)
        grail_path.write_text("# Partial grail\nNot yet final.", encoding="utf-8")
        # ...but the feature's quest_ref is NOT complete.
        make_feature(
            cfab_dir, "ep1", "feat1",
            quest_refs=[{"slug": "q_partial", "status": "in_progress", "provides": "WIP"}],
        )
        data = invoke(cfab_dir, ["context", "feature", "ep1", "feat1", "--for", "rd"])
        assert data["ok"] is True
        assert data["data"]["completed_grails"] == [], (
            "stale grail on a non-complete quest_ref must not leak into the bundle"
        )

    def test_rd_bundle_mixed_quest_refs_only_complete_included(
        self, cfab_dir: Path
    ) -> None:
        """With one complete and one incomplete quest_ref (both with grail.md on
        disk), only the complete one's grail is in the bundle."""
        make_epic(cfab_dir, "ep1")
        make_quest(cfab_dir, "ep1", "q_done", status="complete")
        make_quest(cfab_dir, "ep1", "q_wip", status="in_progress")
        for slug in ("q_done", "q_wip"):
            gp = cfab_dir / "planning" / "epics" / "ep1" / "quests" / slug / "grail.md"
            gp.parent.mkdir(parents=True, exist_ok=True)
            gp.write_text(f"# Grail {slug}\n", encoding="utf-8")
        make_feature(
            cfab_dir, "ep1", "feat1",
            quest_refs=[
                {"slug": "q_done", "status": "complete", "provides": "Done"},
                {"slug": "q_wip", "status": "in_progress", "provides": "WIP"},
            ],
        )
        data = invoke(cfab_dir, ["context", "feature", "ep1", "feat1", "--for", "rd"])
        assert data["ok"] is True
        grails = data["data"]["completed_grails"]
        assert len(grails) == 1
        assert grails[0]["quest_slug"] == "q_done"

    def test_not_found_feature(self, cfab_dir: Path) -> None:
        make_epic(cfab_dir, "ep1")
        result = invoke_raw(cfab_dir, ["context", "feature", "ep1", "no-feat", "--for", "rd"])
        data = json.loads(result.output)
        assert data["ok"] is False

    def test_read_only_invariant(self, cfab_dir: Path) -> None:
        make_epic(cfab_dir, "ep1")
        make_feature(cfab_dir, "ep1", "feat1")
        before = store_fingerprint(cfab_dir)
        invoke(cfab_dir, ["context", "feature", "ep1", "feat1", "--for", "rd"])
        after = store_fingerprint(cfab_dir)
        assert before == after


class TestContextFeaturePlan:
    def test_plan_bundle(self, cfab_dir: Path) -> None:
        make_epic(cfab_dir, "ep1")
        make_feature(
            cfab_dir, "ep1", "feat1",
            rds=[{"slug": "1-rd", "name": "RD 1", "status": "complete", "path": "rds/1-rd.md"}],
        )
        # Create the RD file
        rd_file = (
            cfab_dir / "planning" / "epics" / "ep1"
            / "features" / "feat1" / "rds" / "1-rd.md"
        )
        rd_file.parent.mkdir(parents=True, exist_ok=True)
        rd_file.write_text("# RD 1\nRequirements.", encoding="utf-8")

        data = invoke(cfab_dir, ["context", "feature", "ep1", "feat1", "--for", "plan"])
        assert data["ok"] is True
        bundle = data["data"]
        assert "feature" in bundle
        assert "rd" in bundle
        assert bundle["rd"]["exists"] is True
        assert "Requirements" in bundle["rd"]["content"]


class TestContextFeatureFactory:
    """execution-gateway-surface R3: `context feature --for factory` bundle."""

    def test_factory_bundle_happy(self, cfab_dir: Path) -> None:
        make_epic(cfab_dir, "ep1")
        make_feature(
            cfab_dir, "ep1", "feat1",
            status="complete",
            rds=[{"slug": "1-backend", "name": "RD 1", "status": "complete", "path": "rds/1-backend.md"}],
            plans=[{"slug": "1-backend-plan", "name": "Plan 1", "rd_slug": "1-backend",
                    "status": "complete", "path": "plans/1-backend-plan.md", "executed": False}],
            frd_content="# FRD\nFeature requirements.",
        )
        rd_file = cfab_dir / "planning" / "epics" / "ep1" / "features" / "feat1" / "rds" / "1-backend.md"
        rd_file.parent.mkdir(parents=True, exist_ok=True)
        rd_file.write_text("# RD 1\nRequirements body.", encoding="utf-8")
        plan_file = cfab_dir / "planning" / "epics" / "ep1" / "features" / "feat1" / "plans" / "1-backend-plan.md"
        plan_file.parent.mkdir(parents=True, exist_ok=True)
        plan_file.write_text("# Plan 1\nImplementation order.", encoding="utf-8")

        data = invoke(cfab_dir, ["context", "feature", "ep1", "feat1", "--for", "factory"])
        assert data["ok"] is True
        bundle = data["data"]
        assert "feature" in bundle
        assert "FRD" in bundle["feature"]["frd_content"]
        assert bundle["rd"]["exists"] is True
        assert "Requirements body" in bundle["rd"]["content"]
        assert bundle["plan"]["exists"] is True
        assert "Implementation order" in bundle["plan"]["content"]
        assert "test_config" in bundle["feature"]
        assert "factory_runs" in bundle["feature"]
        assert "project_path" in bundle

    def test_factory_bundle_surfaces_test_config_and_factory_runs(
        self, cfab_dir: Path
    ) -> None:
        make_epic(cfab_dir, "ep1")
        feature_dir = make_feature(cfab_dir, "ep1", "feat1")
        feature_file = feature_dir / "feature.json"
        feature_data = json.loads(feature_file.read_text())
        feature_data["test_config"] = {"framework": "pytest"}
        feature_data["factory_runs"] = [{"run_id": "run-1", "status": "completed"}]
        write_json(feature_file, feature_data)

        data = invoke(cfab_dir, ["context", "feature", "ep1", "feat1", "--for", "factory"])
        assert data["ok"] is True
        assert data["data"]["feature"]["test_config"] == {"framework": "pytest"}
        assert data["data"]["feature"]["factory_runs"] == [{"run_id": "run-1", "status": "completed"}]

    def test_factory_bundle_absent_test_config_and_factory_runs_default(
        self, cfab_dir: Path
    ) -> None:
        """Absence in feature.json yields None/[] — no crash."""
        make_epic(cfab_dir, "ep1")
        make_feature(cfab_dir, "ep1", "feat1")
        data = invoke(cfab_dir, ["context", "feature", "ep1", "feat1", "--for", "factory"])
        assert data["ok"] is True
        assert data["data"]["feature"]["test_config"] is None
        assert data["data"]["feature"]["factory_runs"] == []

    def test_factory_bundle_no_rds_no_crash(self, cfab_dir: Path) -> None:
        make_epic(cfab_dir, "ep1")
        make_feature(cfab_dir, "ep1", "feat1")
        data = invoke(cfab_dir, ["context", "feature", "ep1", "feat1", "--for", "factory"])
        assert data["ok"] is True
        assert data["data"]["rd"] is None
        assert data["data"]["plan"] is None

    def test_factory_bundle_resolves_project_path(self, cfab_dir: Path, tmp_path: Path) -> None:
        repo = tmp_path / "alpha"
        repo.mkdir()
        write_json(cfab_dir / "knowledge" / "projects.json", {
            "projects": [
                {"id": "proj-alpha", "display_name": "Alpha", "path": str(repo), "branch": "main"}
            ]
        })
        make_epic(cfab_dir, "ep1")
        make_feature(cfab_dir, "ep1", "feat1")
        feature_file = cfab_dir / "planning" / "epics" / "ep1" / "features" / "feat1" / "feature.json"
        feature_data = json.loads(feature_file.read_text())
        feature_data["related_projects"] = ["proj-alpha"]
        write_json(feature_file, feature_data)

        data = invoke(cfab_dir, ["context", "feature", "ep1", "feat1", "--for", "factory"])
        assert data["ok"] is True
        assert data["data"]["project_path"]["project_id"] == "proj-alpha"
        assert data["data"]["project_path"]["path"] == str(repo)

    def test_factory_bundle_no_related_projects_null_path(self, cfab_dir: Path) -> None:
        make_epic(cfab_dir, "ep1")
        make_feature(cfab_dir, "ep1", "feat1")
        data = invoke(cfab_dir, ["context", "feature", "ep1", "feat1", "--for", "factory"])
        assert data["ok"] is True
        assert data["data"]["project_path"] is None

    def test_factory_bundle_rd_selector(self, cfab_dir: Path) -> None:
        make_epic(cfab_dir, "ep1")
        make_feature(
            cfab_dir, "ep1", "feat1",
            rds=[
                {"slug": "1-backend", "name": "RD 1", "status": "complete", "path": "rds/1-backend.md"},
                {"slug": "2-frontend", "name": "RD 2", "status": "complete", "path": "rds/2-frontend.md"},
            ],
            plans=[
                {"slug": "2-frontend-plan", "name": "Plan 2", "rd_slug": "2-frontend",
                 "status": "complete", "path": "plans/2-frontend-plan.md"},
            ],
        )
        rd2_file = cfab_dir / "planning" / "epics" / "ep1" / "features" / "feat1" / "rds" / "2-frontend.md"
        rd2_file.parent.mkdir(parents=True, exist_ok=True)
        rd2_file.write_text("# RD 2\nFrontend body.", encoding="utf-8")
        plan2_file = cfab_dir / "planning" / "epics" / "ep1" / "features" / "feat1" / "plans" / "2-frontend-plan.md"
        plan2_file.parent.mkdir(parents=True, exist_ok=True)
        plan2_file.write_text("# Plan 2\nFrontend plan.", encoding="utf-8")

        data = invoke(
            cfab_dir,
            ["context", "feature", "ep1", "feat1", "--for", "factory", "--rd", "2-frontend"],
        )
        assert data["ok"] is True
        assert "Frontend body" in data["data"]["rd"]["content"]
        assert data["data"]["plan"]["exists"] is True

    def test_not_found_feature(self, cfab_dir: Path) -> None:
        make_epic(cfab_dir, "ep1")
        result = invoke_raw(cfab_dir, ["context", "feature", "ep1", "no-feat", "--for", "factory"])
        data = json.loads(result.output)
        assert data["ok"] is False

    def test_read_only_invariant(self, cfab_dir: Path) -> None:
        make_epic(cfab_dir, "ep1")
        make_feature(cfab_dir, "ep1", "feat1")
        before = store_fingerprint(cfab_dir)
        invoke(cfab_dir, ["context", "feature", "ep1", "feat1", "--for", "factory"])
        after = store_fingerprint(cfab_dir)
        assert before == after


class TestContextEpic:
    def test_epic_for_feature(self, cfab_dir: Path) -> None:
        make_epic(
            cfab_dir, "ep1",
            quests=[{"slug": "q1", "name": "Q1", "status": "complete"}],
            features=[{"slug": "f1", "name": "F1", "status": "draft"}],
        )
        data = invoke(cfab_dir, ["context", "epic", "ep1", "--for", "feature"])
        assert data["ok"] is True
        bundle = data["data"]
        assert "epic" in bundle
        assert "existing_quests" in bundle
        assert "existing_features" in bundle

    def test_epic_for_quest(self, cfab_dir: Path) -> None:
        make_epic(
            cfab_dir, "ep1",
            quests=[{"slug": "q1", "name": "Q1", "status": "pending"}],
        )
        data = invoke(cfab_dir, ["context", "epic", "ep1", "--for", "quest"])
        assert data["ok"] is True
        bundle = data["data"]
        assert "existing_quests" in bundle
        # plan-writer bundle does NOT include features
        assert "existing_features" not in bundle

    def test_not_found_epic(self, cfab_dir: Path) -> None:
        result = invoke_raw(cfab_dir, ["context", "epic", "no-epic", "--for", "feature"])
        data = json.loads(result.output)
        assert data["ok"] is False

    def test_read_only_invariant(self, cfab_dir: Path) -> None:
        make_epic(cfab_dir, "ep1")
        before = store_fingerprint(cfab_dir)
        invoke(cfab_dir, ["context", "epic", "ep1", "--for", "feature"])
        after = store_fingerprint(cfab_dir)
        assert before == after


class TestContextStatusOverview:
    def test_status_rollup_empty_store(self, cfab_dir: Path) -> None:
        data = invoke(cfab_dir, ["context", "status"])
        assert data["ok"] is True
        bundle = data["data"]
        assert "planning" in bundle
        assert "knowledge" in bundle
        assert bundle["planning"]["total_epics"] == 0
        assert bundle["knowledge"]["total_projects"] == 0

    def test_status_rollup_with_data(self, cfab_dir: Path) -> None:
        make_epic(cfab_dir, "ep1")
        data = invoke(cfab_dir, ["context", "status"])
        assert data["ok"] is True
        assert data["data"]["planning"]["total_epics"] == 1

    def test_overview_rollup(self, cfab_dir: Path) -> None:
        data = invoke(cfab_dir, ["context", "overview"])
        assert data["ok"] is True
        bundle = data["data"]
        assert "projects" in bundle
        assert "systems" in bundle
        assert "integrations" in bundle
        assert "totals" in bundle

    def test_status_read_only_invariant(self, cfab_dir: Path) -> None:
        make_epic(cfab_dir, "ep1")
        before = store_fingerprint(cfab_dir)
        invoke(cfab_dir, ["context", "status"])
        after = store_fingerprint(cfab_dir)
        assert before == after


class TestFreshnessHelper:
    """Git-freshness helper unit tests (isolated via mock git_runner)."""

    def test_missing_repo(self) -> None:
        from cfab_cli.views.freshness import compute_freshness
        result = compute_freshness(
            project_id="p1",
            path="/nonexistent/path",
            branch="main",
            exists=False,
            indexed_commit="abc123",
        )
        assert result.status == "missing-repo"
        assert result.commits_behind is None

    def test_no_commit(self) -> None:
        from cfab_cli.views.freshness import compute_freshness
        result = compute_freshness(
            project_id="p1",
            path="/some/path",
            branch="main",
            exists=True,
            indexed_commit=None,
        )
        assert result.status == "no-commit"

    def test_up_to_date(self, tmp_path: Path) -> None:
        from cfab_cli.views.freshness import compute_freshness

        def mock_runner(repo_path: str, indexed_commit: str) -> dict:
            return {"current_commit": "abc123", "commits_behind": 0, "error": None}

        result = compute_freshness(
            project_id="p1",
            path=str(tmp_path),
            branch="main",
            exists=True,
            indexed_commit="abc123",
            git_runner=mock_runner,
        )
        assert result.status == "up-to-date"
        assert result.commits_behind == 0

    def test_behind_n_commits(self, tmp_path: Path) -> None:
        from cfab_cli.views.freshness import compute_freshness

        def mock_runner(repo_path: str, indexed_commit: str) -> dict:
            return {"current_commit": "def456", "commits_behind": 3, "error": None}

        result = compute_freshness(
            project_id="p1",
            path=str(tmp_path),
            branch="main",
            exists=True,
            indexed_commit="old-commit",
            git_runner=mock_runner,
        )
        assert result.status == "behind"
        assert result.commits_behind == 3

    def test_git_error_graceful(self, tmp_path: Path) -> None:
        from cfab_cli.views.freshness import compute_freshness

        def mock_runner(repo_path: str, indexed_commit: str) -> dict:
            return {"current_commit": None, "commits_behind": None, "error": "git failed"}

        result = compute_freshness(
            project_id="p1",
            path=str(tmp_path),
            branch="main",
            exists=True,
            indexed_commit="abc123",
            git_runner=mock_runner,
        )
        assert result.status == "error"
        assert result.commits_behind is None

    def test_freshness_does_not_return_source_bytes(self, tmp_path: Path) -> None:
        """The freshness helper returns commit metadata only — never file bytes."""
        from cfab_cli.views.freshness import compute_freshness

        # Write a source file
        (tmp_path / "main.py").write_text("print('hello')", encoding="utf-8")

        def mock_runner(repo_path: str, indexed_commit: str) -> dict:
            return {"current_commit": "abc", "commits_behind": 0, "error": None}

        result = compute_freshness(
            project_id="p1",
            path=str(tmp_path),
            branch="main",
            exists=True,
            indexed_commit="abc",
            git_runner=mock_runner,
        )
        # Result should contain no source file content
        import dataclasses
        result_dict = dataclasses.asdict(result)
        result_str = str(result_dict)
        assert "print('hello')" not in result_str
        assert "main.py" not in result_str


# ---------------------------------------------------------------------------
# Hermetic coverage of the REAL _default_git_runner against tiny temp git
# repos (closes the freshness.py:53-80 subprocess-branch coverage gap called
# out by the RD §R7 test plan: clean / N-behind / rebased-away / failure).
# ---------------------------------------------------------------------------

_GIT = shutil.which("git")


def _git(repo: Path, *args: str) -> str:
    out = subprocess.run(
        ["git", *args],
        cwd=str(repo),
        capture_output=True,
        text=True,
        check=True,
        env={
            **os.environ,
            "GIT_AUTHOR_NAME": "t",
            "GIT_AUTHOR_EMAIL": "t@t",
            "GIT_COMMITTER_NAME": "t",
            "GIT_COMMITTER_EMAIL": "t@t",
        },
    )
    return out.stdout.strip()


def _init_repo(repo: Path) -> None:
    repo.mkdir(parents=True, exist_ok=True)
    _git(repo, "init", "-q")
    _git(repo, "config", "commit.gpgsign", "false")


def _commit(repo: Path, name: str, content: str) -> str:
    (repo / name).write_text(content, encoding="utf-8")
    _git(repo, "add", name)
    _git(repo, "commit", "-q", "-m", f"add {name}")
    return _git(repo, "rev-parse", "HEAD")


@pytest.mark.skipif(_GIT is None, reason="git not available")
class TestDefaultGitRunner:
    """Exercise the real subprocess git_runner (not the injected mock)."""

    def test_real_runner_up_to_date(self, tmp_path: Path) -> None:
        from cfab_cli.views.freshness import _default_git_runner

        repo = tmp_path / "repo"
        _init_repo(repo)
        head = _commit(repo, "a.txt", "one")

        result = _default_git_runner(str(repo), head)
        assert result["error"] is None
        assert result["current_commit"] == head
        assert result["commits_behind"] == 0

    def test_real_runner_n_behind(self, tmp_path: Path) -> None:
        from cfab_cli.views.freshness import _default_git_runner

        repo = tmp_path / "repo"
        _init_repo(repo)
        first = _commit(repo, "a.txt", "one")
        _commit(repo, "b.txt", "two")
        _commit(repo, "c.txt", "three")

        result = _default_git_runner(str(repo), first)
        assert result["error"] is None
        assert result["commits_behind"] == 2

    def test_real_runner_rebased_away_commit(self, tmp_path: Path) -> None:
        """An indexed_commit that does not exist in the repo (force-push /
        rebase) → commits_behind None with an explanatory error, no crash."""
        from cfab_cli.views.freshness import _default_git_runner

        repo = tmp_path / "repo"
        _init_repo(repo)
        _commit(repo, "a.txt", "one")

        bogus = "0" * 40  # a SHA that is not in this repo
        result = _default_git_runner(str(repo), bogus)
        assert result["commits_behind"] is None
        assert result["error"] is not None
        # current HEAD still resolvable
        assert result["current_commit"] is not None

    def test_real_runner_not_a_repo(self, tmp_path: Path) -> None:
        """rev-parse in a non-repo dir fails gracefully (returncode != 0)."""
        from cfab_cli.views.freshness import _default_git_runner

        not_repo = tmp_path / "plain"
        not_repo.mkdir()
        result = _default_git_runner(str(not_repo), "abc123")
        assert result["current_commit"] is None
        assert result["commits_behind"] is None
        assert result["error"] is not None

    def test_real_runner_end_to_end_via_compute(self, tmp_path: Path) -> None:
        """compute_freshness with the DEFAULT runner against a real repo."""
        from cfab_cli.views.freshness import compute_freshness

        repo = tmp_path / "repo"
        _init_repo(repo)
        first = _commit(repo, "a.txt", "one")
        _commit(repo, "b.txt", "two")

        result = compute_freshness(
            project_id="p1",
            path=str(repo),
            branch="main",
            exists=True,
            indexed_commit=first,
            # no git_runner → exercises _default_git_runner
        )
        assert result.status == "behind"
        assert result.commits_behind == 1
