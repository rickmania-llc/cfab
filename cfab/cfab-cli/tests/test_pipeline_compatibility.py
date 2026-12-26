"""The bookkeeping, copied as a deploy lays it out, drives the CLI end to end."""

from __future__ import annotations

import importlib
import json
import os
import pwd
import shutil
import subprocess
import sys
import uuid
from pathlib import Path

import pytest
from click.testing import CliRunner

from tests.conftest import make_epic, make_feature

HERE = Path(__file__).resolve()
SHA = "0123456789abcdef0123456789abcdef01234567"
STARTED = "2026-01-05T09:00:00+00:00"


def git(repo: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-c", "user.name=T", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false",
                           *args], cwd=repo, capture_output=True, text=True, check=check)


def v2_copy(dest: Path) -> Path:
    """The working tree's package copied as a deploy lays it out, with DEPLOY.json beside it."""
    source = HERE.parents[2] / "deploy/cfab/templates/factory/factory_bookkeeping"
    shutil.copytree(source, dest / "factory_bookkeeping", ignore=shutil.ignore_patterns("__pycache__"))
    (dest / "DEPLOY.json").write_text(json.dumps(
        {"pipeline_version": "v2", "commit": SHA, "dirty": False, "deployed_at": STARTED}), encoding="utf-8")
    return dest


def bookkeeping_env(package_root: Path, sandbox: dict) -> dict:
    """Exactly the package under test on PYTHONPATH, never the inherited one."""
    return {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "HOME": str(sandbox["home"]),
        "CFAB_DIR": str(sandbox["store"]),
        "CLAUDE_CONFIG_DIR": str(sandbox["home"] / "client"),
        "PYTHONPATH": str(package_root),
    }


def run_bookkeeping(package_root: Path, sandbox: dict, *args: str) -> dict:
    proc = subprocess.run([sys.executable, "-m", "factory_bookkeeping", *args], env=bookkeeping_env(package_root, sandbox),
                          cwd=sandbox["tmp"], capture_output=True, text=True, timeout=180)
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout.strip().splitlines()[-1])


def invoke(store: Path, args: list[str]) -> dict:
    from cfab_cli.cli import cli

    result = CliRunner().invoke(cli, args, catch_exceptions=False, obj={"human": False, "cfab_dir": store})
    return json.loads(result.output)


@pytest.fixture
def sandbox(tmp_path: Path, cfab_dir: Path, monkeypatch: pytest.MonkeyPatch) -> dict:
    home = tmp_path / "home"
    (home / "client").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(home / "client"))
    project = tmp_path / "project"
    project.mkdir()
    git(tmp_path, "init", "-q", "-b", "main", str(project))
    (project / "a.txt").write_text("1\n", encoding="utf-8")
    git(project, "add", "-A")
    git(project, "commit", "-q", "--no-verify", "-m", "init")
    make_epic(cfab_dir, "e")
    make_feature(
        cfab_dir, "e", "f", status="complete",
        rds=[{"slug": "1-backend", "name": "N", "scope": "s", "status": "complete", "path": "rds/1-backend.md",
              "created_at": "2026-01-01T00:00:00Z", "updated_at": "2026-01-01T00:00:00Z"}],
        plans=[{"slug": "1-backend-plan", "name": "N", "rd_slug": "1-backend", "status": "complete",
                "path": "plans/1-backend-plan.md", "created_at": "2026-01-01T00:00:00Z",
                "updated_at": "2026-01-01T00:00:00Z", "executed": False}],
    )
    plan = cfab_dir / "planning/epics/e/features/f/plans/1-backend-plan.md"
    plan.parent.mkdir(parents=True, exist_ok=True)
    plan.write_text("# Plan\n", encoding="utf-8")
    config = tmp_path / "factory-config.json"
    config.write_text(json.dumps({"usage_prices": {"unit": "usd_per_million_tokens", "models": {}}}), encoding="utf-8")
    return {"tmp": tmp_path, "home": home, "store": cfab_dir, "project": project, "plan": plan, "config": config,
            "run_id": str(uuid.uuid4())}


def run_lifecycle(package_root: Path, sandbox: dict) -> Path:
    """bootstrap, advance_phase, post_qc and post_triage against stub reports; returns the run dir."""
    run_id, project, plan = sandbox["run_id"], sandbox["project"], sandbox["plan"]
    run_bookkeeping(package_root, sandbox, "bootstrap", "--run-id", run_id, "--project-name", "inventory",
                    "--project-root", str(project), "--plan-path", str(plan), "--base-branch", "main",
                    "--dev-branch", "dev-batch-import")
    run_bookkeeping(package_root, sandbox, "advance_phase", "--run-id", run_id, "--phase", "qc")
    run_dir = sandbox["store"] / "factory/runs" / run_id
    (run_dir / "qc-report.md").write_text("# QC Report\n\n## Verdict: clean\n", encoding="utf-8")
    run_bookkeeping(package_root, sandbox, "post_qc", "--run-id", run_id, "--plan-path", str(plan))
    run_bookkeeping(package_root, sandbox, "advance_phase", "--run-id", run_id, "--phase", "triaging")
    (run_dir / "triage-report.md").write_text("# Triage Report\n\n## Verdict: clean\n", encoding="utf-8")
    worktree = sandbox["store"] / "trees" / f"inventory-{run_id[:8]}"
    run_bookkeeping(package_root, sandbox, "post_triage", "--run-id", run_id, "--worktree-path", str(worktree),
                    "--plan-path", str(plan), "--plan-slug", "1-backend-plan", "--project-name", "inventory",
                    "--project-root", str(project), "--base-branch", "main", "--dev-branch", "dev-batch-import",
                    "--started-at", STARTED, "--client", "claude-code", "--config", str(sandbox["config"]))
    return run_dir


def record(sandbox: dict, run_dir: Path) -> dict:
    return invoke(sandbox["store"], ["record-factory-run", "e", "f", "1-backend", "--run-id", sandbox["run_id"],
                                     "--reports", str(run_dir), "--source", "cli", "--started-at", STARTED])


def entry(sandbox: dict) -> dict:
    feature = json.loads((sandbox["store"] / "planning/epics/e/features/f/feature.json").read_text(encoding="utf-8"))
    return next(run for run in feature["factory_runs"] if run["run_id"] == sandbox["run_id"]), feature


@pytest.fixture
def package(tmp_path: Path) -> Path:
    return v2_copy(tmp_path / "package")


@pytest.fixture
def worktree_bookkeeping(monkeypatch: pytest.MonkeyPatch):
    """Point the CLI's run verbs at this working tree's bookkeeping, whatever PYTHONPATH says."""
    source = str(HERE.parents[2] / "deploy/cfab/templates/factory")
    saved = {name: module for name, module in sys.modules.items() if name.startswith("factory_bookkeeping")}
    for name in saved:
        del sys.modules[name]
    monkeypatch.syspath_prepend(source)
    module = importlib.import_module("factory_bookkeeping.__main__")
    assert module.__file__.startswith(source)
    from cfab_cli.verbs import run as run_verbs

    monkeypatch.setattr(run_verbs, "_import_factory_bookkeeping_main", lambda _cfab_dir: module)
    yield module
    for name in [name for name in sys.modules if name.startswith("factory_bookkeeping")]:
        del sys.modules[name]
    sys.modules.update(saved)


class TestRunLifecycle:

    def test_R24_T6_R24_T8_ac33_cli_views_project_the_run_in_process(self, sandbox, package, tmp_path, monkeypatch) -> None:
        decoy = tmp_path / "decoy-bin"
        decoy.mkdir()
        (decoy / "cfab").write_text("#!/bin/sh\nexit 99\n", encoding="utf-8")
        (decoy / "cfab").chmod(0o755)
        monkeypatch.setenv("PATH", f"{decoy}{os.pathsep}{os.environ['PATH']}")
        run_dir = run_lifecycle(package, sandbox)
        assert record(sandbox, run_dir)["ok"] is True
        run_id, store = sandbox["run_id"], sandbox["store"]

        shown = invoke(store, ["show", "run", run_id])
        listed = invoke(store, ["list", "runs"])
        completed = invoke(store, ["list", "runs", "--status", "completed"])
        context = invoke(store, ["context", "feature", "e", "f", "--for", "factory"])

        for payload in (shown, listed, completed, context):
            assert payload["ok"] is True
        assert json.dumps(shown["data"]).count(run_id) >= 1 and '"completed"' in json.dumps(shown["data"])
        assert run_id in json.dumps(listed["data"]) and run_id in json.dumps(completed["data"])
        assert run_id in [run["run_id"] for run in context["data"]["feature"]["factory_runs"]]

    def test_R24_T7_fr50_subprocesses_import_only_the_copied_package(self, sandbox, package, tmp_path, monkeypatch) -> None:
        decoy = tmp_path / "decoy"
        (decoy / "factory_bookkeeping").mkdir(parents=True)
        (decoy / "factory_bookkeeping/__init__.py").write_text("", encoding="utf-8")
        monkeypatch.setenv("PYTHONPATH", str(decoy))

        proc = subprocess.run([sys.executable, "-c", "import factory_bookkeeping; print(factory_bookkeeping.__file__)"],
                              env=bookkeeping_env(package, sandbox), cwd=tmp_path, capture_output=True, text=True,
                              timeout=60)

        assert Path(proc.stdout.strip()).is_relative_to(package)

    def test_R24_T9_ac34_v2_copy_mirrors_the_labels(self, sandbox, tmp_path) -> None:
        package = v2_copy(tmp_path / "v2")
        run_dir = run_lifecycle(package, sandbox)

        assert record(sandbox, run_dir)["ok"] is True

        run, _ = entry(sandbox)
        assert run["pipeline_version"] == "v2" and run["deploy_commit"] == SHA

    def test_R24_T10_R7_T22_ac36_cli_cleanup_refuses_the_bootstrapped_run_then_force_removes_it_and_keeps_the_branch(
        self, sandbox, package, worktree_bookkeeping
    ) -> None:
        run_id = sandbox["run_id"]
        run_bookkeeping(package, sandbox, "bootstrap", "--run-id", run_id, "--project-name", "inventory",
                        "--project-root", str(sandbox["project"]), "--plan-path", str(sandbox["plan"]),
                        "--base-branch", "main", "--dev-branch", "dev-batch-import")
        run_dir = sandbox["store"] / "factory/runs" / run_id
        worktree = sandbox["store"] / "trees" / f"inventory-{run_id[:8]}"
        assert run_dir.is_dir() and worktree.is_dir()

        refused = invoke(sandbox["store"], ["run", "cleanup", run_id])

        assert refused["ok"] is False
        assert (refused["error"]["details"]["needs"], refused["error"]["details"]["reason"]) == ("--force", "run_active")
        assert run_dir.is_dir() and worktree.is_dir()

        result = invoke(sandbox["store"], ["run", "cleanup", run_id, "--force"])

        assert result["ok"] is True
        assert not run_dir.exists() and not worktree.exists()
        assert "dev-batch-import" in git(sandbox["project"], "branch", "--list", "dev-batch-import").stdout

    def test_R7_T21_ac21_run_completed_recorded_and_signed_off_cleans_with_no_flag(
        self, sandbox, package, worktree_bookkeeping
    ) -> None:
        run_id, store = sandbox["run_id"], sandbox["store"]
        run_dir = run_lifecycle(package, sandbox)
        assert json.loads((run_dir / "run-state.json").read_text(encoding="utf-8"))["status"] == "completed"
        assert record(sandbox, run_dir)["ok"] is True
        signed = invoke(store, ["record-sign-off", "e", "f", "1-backend", "--run-id", run_id, "--outcome", "approved"])
        assert signed["ok"] is True
        worktree = store / "trees" / f"inventory-{run_id[:8]}"

        result = invoke(store, ["run", "cleanup", run_id])

        assert result["ok"] is True
        assert not run_dir.exists() and not worktree.exists()
        assert "dev-batch-import" in git(sandbox["project"], "branch", "--list", "dev-batch-import").stdout

    def test_R24_T11_fr50_writes_stay_in_the_temp_dirs(self, sandbox, package, tmp_path) -> None:
        real_runs = Path(pwd.getpwuid(os.getuid()).pw_dir) / ".cfab" / "factory" / "runs"
        run_dir = run_lifecycle(package, sandbox)
        record(sandbox, run_dir)

        for path in (run_dir, Path(os.environ["HOME"]), Path(os.environ["CFAB_DIR"]), sandbox["project"], package):
            assert path.is_relative_to(tmp_path)
        assert (sandbox["store"] / "planning/epics/e/features/f/factory-runs" / sandbox["run_id"]).is_dir()
        assert not (real_runs / sandbox["run_id"]).exists()
