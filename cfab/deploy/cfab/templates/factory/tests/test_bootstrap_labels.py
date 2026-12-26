"""bootstrap records the pipeline labels, the planning slugs and the resolved models."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from tests.git_helpers import make_repo, worktree_count

TEMPLATES_FACTORY_DIR = Path(__file__).resolve().parent.parent
SHA = "0123456789abcdef0123456789abcdef01234567"
RUN_ID = "run-0001"
SLUGS = ["--epic-slug", "cfab-v2", "--feature-slug", "batch-import", "--rd-slug", "1-batch-import"]


def _config(tmp_path: Path, payload: dict) -> Path:
    path = tmp_path / "config.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def _bootstrap_argv(repo: Path, tmp_path: Path, *extra: str) -> list[str]:
    return [
        "bootstrap",
        "--run-id", RUN_ID,
        "--project-name", "inventory",
        "--project-root", str(repo),
        "--plan-path", str(tmp_path / "plan.md"),
        "--base-branch", "main",
        "--dev-branch", "dev-batch-import",
        *extra,
    ]


def _package_copy(tmp_path: Path, deploy_json: str | None) -> Path:
    """Copy the package as a deploy would lay it out, with DEPLOY.json beside it."""
    root = tmp_path / "templates-factory"
    shutil.copytree(TEMPLATES_FACTORY_DIR / "factory_bookkeeping", root / "factory_bookkeeping",
                    ignore=shutil.ignore_patterns("__pycache__"))
    if deploy_json is not None:
        (root / "DEPLOY.json").write_text(deploy_json, encoding="utf-8")
    return root


def _subprocess_bootstrap(package_root: Path, cfab: Path, argv: list[str]) -> tuple[int, dict]:
    env = {**os.environ, "PYTHONPATH": str(package_root), "CFAB_DIR": str(cfab)}
    proc = subprocess.run([sys.executable, "-m", "factory_bookkeeping", *argv], env=env, cwd=package_root.parent,
                          capture_output=True, text=True, timeout=120)
    return proc.returncode, json.loads(proc.stdout.strip().splitlines()[-1])


def _state(cfab: Path) -> dict:
    return json.loads((cfab / "factory" / "runs" / RUN_ID / "run-state.json").read_text(encoding="utf-8"))


def _deploy(commit, dirty: bool = False) -> str:
    return json.dumps({"pipeline_version": "v2", "commit": commit, "dirty": dirty, "deployed_at": "2026-01-05T09:00:00+00:00"})


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    return make_repo(tmp_path / "repo")


@pytest.fixture
def no_deploy_json(bookkeeping_modules, tmp_path, monkeypatch):
    monkeypatch.setattr(bookkeeping_modules.paths, "get_deploy_json_path", lambda: tmp_path / "no-DEPLOY.json")


def _run(mods, capsys, argv) -> tuple[int, dict]:
    rc = mods.main.main(argv)
    return rc, json.loads(capsys.readouterr().out.strip().splitlines()[-1])


class TestDeployedPackage:
    def test_R6_T1_R6_T2_R6_T3_fr44_fr45_fr14_records_the_bootstrap_fields_in_order(self, tmp_path, repo) -> None:
        cfab = tmp_path / "store"
        package = _package_copy(tmp_path, _deploy(SHA))
        config = _config(tmp_path, {"model_tiers": {"lens": "opus", "verify": "opus"}})

        rc, payload = _subprocess_bootstrap(package, cfab, _bootstrap_argv(
            repo, tmp_path, "--client", "claude-code", "--config", str(config), *SLUGS))

        assert rc == 0 and payload["ok"] is True
        data = _state(cfab)
        keys = list(data)
        assert keys[keys.index("requirements") + 1:] == [
            "pipeline_version", "deploy_commit", "epic_slug", "feature_slug", "rd_slug", "models", "artifacts",
        ]
        assert data["pipeline_version"] == "v2" and data["deploy_commit"] == SHA
        assert (data["epic_slug"], data["feature_slug"], data["rd_slug"]) == ("cfab-v2", "batch-import", "1-batch-import")
        models = data["models"]
        assert list(models) == ["client", "config", "config_found", "tiers", "lens_waves", "cross_check_enabled", "effort",
                                "testing"]
        assert models["client"] == "claude-code" and models["config_found"] is True
        assert models["tiers"] == {"primary": "default", "lens": "opus", "verify": "opus", "cross_check": None}
        assert models["lens_waves"] == 1 and models["cross_check_enabled"] is False

    def test_R6_T4_fr44_appends_dirty_when_flagged(self, tmp_path, repo) -> None:
        cfab = tmp_path / "store"
        package = _package_copy(tmp_path, _deploy(SHA, dirty=True))

        rc, _ = _subprocess_bootstrap(package, cfab, _bootstrap_argv(repo, tmp_path))

        assert rc == 0
        assert _state(cfab)["deploy_commit"] == f"{SHA}-dirty"

    def test_R6_T5_fr44_null_deploy_commit_without_deploy_json(self, tmp_path, repo) -> None:
        cfab = tmp_path / "store"
        package = _package_copy(tmp_path, None)

        _subprocess_bootstrap(package, cfab, _bootstrap_argv(repo, tmp_path))

        data = _state(cfab)
        assert "deploy_commit" in data and data["deploy_commit"] is None
        assert data["pipeline_version"] == "v2"

    @pytest.mark.parametrize("text", ["{", json.dumps({"pipeline_version": "v2", "commit": 42, "dirty": False})])
    def test_R6_T6_fr44_null_deploy_commit_when_deploy_json_is_unreadable(self, tmp_path, repo, text) -> None:
        cfab = tmp_path / "store"
        package = _package_copy(tmp_path, text)

        rc, payload = _subprocess_bootstrap(package, cfab, _bootstrap_argv(repo, tmp_path))

        assert rc == 0 and payload["ok"] is True
        assert _state(cfab)["deploy_commit"] is None


class TestDeployCommitReader:
    @pytest.mark.parametrize(
        "text,expected",
        [
            (_deploy(SHA), SHA),
            (_deploy(SHA, dirty=True), f"{SHA}-dirty"),
            (_deploy(""), None),
            ("[1]", None),
            ("{", None),
        ],
    )
    def test_fr44_deploy_commit_reader(self, bookkeeping_modules, tmp_path, text, expected) -> None:
        path = tmp_path / "DEPLOY.json"
        path.write_text(text, encoding="utf-8")

        assert bookkeeping_modules.main._deploy_commit(path) == expected

    def test_fr44_deploy_json_sits_beside_the_package(self, bookkeeping_modules) -> None:
        path = bookkeeping_modules.paths.get_deploy_json_path()

        assert path == Path(bookkeeping_modules.pkg.__file__).resolve().parent.parent / "DEPLOY.json"

    def test_fr44_missing_deploy_json_reads_as_none(self, bookkeeping_modules, tmp_path) -> None:
        assert bookkeeping_modules.main._deploy_commit(tmp_path / "absent.json") is None


class TestBootstrapValidation:
    def test_R6_T7_fr13_invalid_tier_exits_2_before_any_side_effect(self, bookkeeping_modules, fake_cfab, tmp_path, repo, capsys) -> None:
        assert worktree_count(repo) == 1
        config = _config(tmp_path, {"model_tiers": {"lens": "banana"}})

        rc, payload = _run(bookkeeping_modules, capsys, _bootstrap_argv(repo, tmp_path, "--client", "claude-code", "--config", str(config)))

        assert rc == 2 and payload["ok"] is False
        assert "unknown_tier_value" in [entry["code"] for entry in payload["errors"]]
        assert not (fake_cfab / "factory" / "runs" / RUN_ID).exists()
        assert not bookkeeping_modules.paths.get_worktree_path("inventory", RUN_ID).exists()
        assert worktree_count(repo) == 1

    def test_R6_T8_fr12_client_without_config_creates_nothing(self, bookkeeping_modules, fake_cfab, tmp_path, repo, capsys) -> None:
        rc, payload = _run(bookkeeping_modules, capsys, _bootstrap_argv(repo, tmp_path, "--client", "claude-code"))

        assert rc == 2
        assert payload == {"ok": False, "command": "bootstrap", "error": "config_required"}
        assert not (fake_cfab / "factory" / "runs" / RUN_ID).exists()
        assert not bookkeeping_modules.paths.get_worktree_path("inventory", RUN_ID).exists()

    def test_R6_T9_fr12_config_required_is_checked_before_the_resolver(self, bookkeeping_modules, fake_cfab, tmp_path, repo, capsys) -> None:
        rc, payload = _run(bookkeeping_modules, capsys, _bootstrap_argv(repo, tmp_path, "--client", "cursor"))

        assert rc == 2
        assert payload["error"] == "config_required"
        assert "errors" not in payload


class TestBootstrapRecords:
    def test_R6_T10_fr44_without_client_records_labels_and_no_models(self, bookkeeping_modules, fake_cfab, tmp_path, repo, capsys, no_deploy_json) -> None:
        rc, _ = _run(bookkeeping_modules, capsys, _bootstrap_argv(repo, tmp_path))

        assert rc == 0
        data = _state(fake_cfab)
        assert data["pipeline_version"] == "v2" and data["deploy_commit"] is None
        assert data["epic_slug"] is None and data["feature_slug"] is None and data["rd_slug"] is None
        assert "models" not in data

    def test_R6_T11_fr45_null_slugs_alongside_models(self, bookkeeping_modules, fake_cfab, tmp_path, repo, capsys) -> None:
        config = _config(tmp_path, {})

        _run(bookkeeping_modules, capsys, _bootstrap_argv(repo, tmp_path, "--client", "claude-code", "--config", str(config)))

        data = _state(fake_cfab)
        assert data["epic_slug"] is None and data["feature_slug"] is None and data["rd_slug"] is None
        assert "models" in data

    def test_R6_T12_fr13_warnings_do_not_stop_bootstrap(self, bookkeeping_modules, fake_cfab, tmp_path, repo, capsys) -> None:
        config = _config(tmp_path, {"model_tiers": {"lens": "opus", "cross_check": "opus"}})

        rc, _ = _run(bookkeeping_modules, capsys, _bootstrap_argv(repo, tmp_path, "--client", "claude-code", "--config", str(config)))

        assert rc == 0
        assert bookkeeping_modules.paths.get_worktree_path("inventory", RUN_ID).is_dir()
        assert (fake_cfab / "factory" / "runs" / RUN_ID).is_dir()
        models = _state(fake_cfab)["models"]
        assert models["cross_check_enabled"] is True
        assert "warnings" not in models

    def test_R6_T13_fr14_missing_config_records_config_found_false(self, bookkeeping_modules, fake_cfab, tmp_path, repo, capsys) -> None:
        rc, _ = _run(bookkeeping_modules, capsys, _bootstrap_argv(
            repo, tmp_path, "--client", "claude-code", "--config", str(tmp_path / "absent.json")))

        assert rc == 0
        models = _state(fake_cfab)["models"]
        assert models["config_found"] is False
        assert models["tiers"] == {"primary": "default", "lens": "default", "verify": "default", "cross_check": None}

    def test_R6_T14_fr17_bootstrap_artifacts_list_run_state_and_project(self, bookkeeping_modules, fake_cfab, tmp_path, repo, capsys) -> None:
        _run(bookkeeping_modules, capsys, _bootstrap_argv(repo, tmp_path))

        assert _state(fake_cfab)["artifacts"] == {
            "run-state.json": {"path": "run-state.json", "kind": "run_state"},
            "project.json": {"path": "project.json", "kind": "project"},
        }

    def test_R6_T15_fr14_fixed_keys_stay_first_without_a_trailing_newline(self, bookkeeping_modules, fake_cfab, tmp_path, repo, capsys) -> None:
        config = _config(tmp_path, {})

        _run(bookkeeping_modules, capsys, _bootstrap_argv(repo, tmp_path, "--client", "claude-code", "--config", str(config)))

        raw = (fake_cfab / "factory" / "runs" / RUN_ID / "run-state.json").read_bytes()
        data = json.loads(raw)
        assert list(data)[0] == "run_id" and data["status"] == "running"
        assert raw[-1:] == b"}"


class TestBootstrapParallelCases:
    def test_R2_T10_bootstrap_records_the_value(self, bookkeeping_modules, fake_cfab, tmp_path, repo, capsys) -> None:
        config = _config(tmp_path, {"testing": {"parallel_cases": 4}})

        rc, _ = _run(bookkeeping_modules, capsys, _bootstrap_argv(
            repo, tmp_path, "--client", "claude-code", "--config", str(config)))

        assert rc == 0
        assert _state(fake_cfab)["models"]["testing"] == {"parallel_cases": 4}

    def test_R2_T11_an_invalid_value_creates_no_run(
        self, bookkeeping_modules, fake_cfab, tmp_path, repo, capsys
    ) -> None:
        config = _config(tmp_path, {"testing": {"parallel_cases": 5}})

        rc, _ = _run(bookkeeping_modules, capsys, _bootstrap_argv(
            repo, tmp_path, "--client", "claude-code", "--config", str(config)))

        assert rc == 2
        assert not (fake_cfab / "factory" / "runs" / RUN_ID).exists()
        assert not bookkeeping_modules.paths.get_worktree_path("inventory", RUN_ID).exists()
        assert worktree_count(repo) == 1
