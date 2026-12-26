"""Shared helpers for the index-engine test files (not collected by pytest)."""

from __future__ import annotations

from pathlib import Path
from typing import Mapping, Optional

from tests.paths_support import git


def write_files(root: Path, files: Mapping[str, str]) -> None:
    for rel, text in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")


def make_repo(
    root: Path,
    files: Mapping[str, str],
    message: str = "init",
    origin: Optional[str] = None,
) -> str:
    """A throwaway repository on branch main holding *files* in one commit; returns the sha."""
    root.mkdir(parents=True, exist_ok=True)
    git(root, "init", "-q", "-b", "main")
    if origin is not None:
        git(root, "remote", "add", "origin", origin)
    write_files(root, files)
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", message)
    return git(root, "rev-parse", "HEAD")


def commit_files(root: Path, files: Mapping[str, str], message: str = "more") -> str:
    write_files(root, files)
    git(root, "add", "--", *files)
    git(root, "commit", "-q", "-m", message)
    return git(root, "rev-parse", "HEAD")


def snapshot_bytes(root: Path) -> dict[str, bytes]:
    return {
        str(p.relative_to(root)): p.read_bytes()
        for p in sorted(root.rglob("*"))
        if p.is_file()
    }


def machine_config_file(tmp_path: Path) -> Path:
    return tmp_path / "xdg" / "cfab" / "local.json"


def write_machine_config(
    tmp_path: Path,
    index_excludes=None,
    roots: Optional[list] = None,
    overrides: Optional[dict] = None,
    **raw,
) -> Path:
    """Write local.json directly; *index_excludes* None leaves the key out."""
    import json

    data = {"version": 1, "project_roots": roots or [], "overrides": overrides or {}}
    if index_excludes is not None:
        data["index_excludes"] = index_excludes
    data.update(raw)
    path = machine_config_file(tmp_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    return path


def write_registry(cfab_dir: Path, entries: list[dict]) -> Path:
    import json

    path = cfab_dir / "knowledge" / "projects.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"projects": entries}, indent=2) + "\n", encoding="utf-8")
    return path


def read_registry(cfab_dir: Path) -> dict:
    import json

    return json.loads((cfab_dir / "knowledge" / "projects.json").read_text(encoding="utf-8"))


def registry_entry(cfab_dir: Path, project_id: str) -> Optional[dict]:
    for entry in read_registry(cfab_dir)["projects"]:
        if entry.get("id") == project_id:
            return entry
    return None


class Held:
    """The test's own flock on the lock sidecar of *target*."""

    def __init__(self, target: Path) -> None:
        import fcntl

        self.path = target.with_name(target.name + ".lock")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.fh = open(self.path, "w")
        fcntl.flock(self.fh.fileno(), fcntl.LOCK_EX)

    def release(self) -> None:
        import fcntl

        fcntl.flock(self.fh.fileno(), fcntl.LOCK_UN)
        self.fh.close()


def run_cli(cfab_dir: Path, *args, input: Optional[str | bytes] = None):
    """Invoke the CLI in process and return ``(exit_code, envelope)``."""
    import json

    from click.testing import CliRunner

    from cfab_cli.cli import cli

    result = CliRunner().invoke(cli, [str(a) for a in args], obj={"cfab_dir": cfab_dir}, input=input)
    try:
        env = json.loads(result.stdout)
    except ValueError:
        env = {"_raw": result.output}
    return result.exit_code, env


def ok(cfab_dir: Path, *args, input: Optional[str | bytes] = None) -> dict:
    code, env = run_cli(cfab_dir, *args, input=input)
    assert code == 0 and env.get("ok") is True, env
    return env


def register(cfab_dir: Path, repo: Path, *args) -> dict:
    return ok(cfab_dir, "register-project", repo, *args)


def set_status(cfab_dir: Path, project_id: str, status: str, **fields) -> None:
    import json

    path = cfab_dir / "knowledge" / "projects.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    for entry in data["projects"]:
        if entry.get("id") == project_id:
            entry["status"] = status
            entry.update(fields)
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def edit_entry(cfab_dir: Path, project_id: str, mutate) -> None:
    import json

    path = cfab_dir / "knowledge" / "projects.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    for entry in data["projects"]:
        if entry.get("id") == project_id:
            mutate(entry)
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def write_legacy_entry(cfab_dir: Path, project_id: str, repo: Path) -> dict:
    """An entry as the legacy tool writes it: folder name, pending, a commit, no index_config."""
    import json

    path = cfab_dir / "knowledge" / "projects.json"
    data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {"projects": []}
    entry = {
        "id": project_id,
        "display_name": repo.name,
        "path": repo.name,
        "branch": git(repo, "rev-parse", "--abbrev-ref", "HEAD"),
        "status": "pending",
        "git_commit": git(repo, "rev-parse", "HEAD"),
        "indexed_at": None,
    }
    data["projects"] = [e for e in data["projects"] if e.get("id") != project_id] + [entry]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    (cfab_dir / "knowledge" / "projects" / project_id / "code-map").mkdir(parents=True, exist_ok=True)
    return entry


def node_file(cfab_dir: Path, project_id: str, directory: str) -> Path:
    root = cfab_dir / "knowledge" / "projects" / project_id / "code-map"
    return root / "index.md" if directory == "." else root / directory / "index.md"


def write_node(cfab_dir: Path, project_id: str, directory: str, text: Optional[str] = None) -> Path:
    path = node_file(cfab_dir, project_id, directory)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text if text is not None else f"# {directory}\n\nnode body\n", encoding="utf-8")
    return path


def run_state_file(cfab_dir: Path, project_id: str) -> Path:
    return cfab_dir / "knowledge" / "projects" / project_id / "index-run.json"


def write_run_state(cfab_dir: Path, project_id: str, baseline: str, orientation: str = "Orientation text") -> Path:
    import json

    path = run_state_file(cfab_dir, project_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({
        "version": 1,
        "baseline_commit": baseline,
        "started_at": "2026-01-01T00:00:00Z",
        "orientation": orientation,
        "orientation_set_at": "2026-01-01T00:00:00Z",
    }, indent=2) + "\n", encoding="utf-8")
    return path


def read_run_state(cfab_dir: Path, project_id: str) -> Optional[dict]:
    import json

    path = run_state_file(cfab_dir, project_id)
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def orient(cfab_dir: Path, project_id: str, text: str = "Orientation text") -> dict:
    return ok(cfab_dir, "index", "orient", project_id, "--body-file", "-", input=text)


FIXTURE_TREE = {
    "README.md": "readme\n",
    "src/main.py": "x\n",
    "src/api/app.py": "x\n",
    "src/api/routes.py": "x\n",
    "src/api/handlers/create.py": "x\n",
    "src/api/handlers/list.py": "x\n",
    "src/api/schemas/order.py": "x\n",
    "docs/guide.md": "x\n",
    "node_modules/pkg/index.js": "x\n",
}
FIXTURE_PLAN = [".", "docs", "src", "src/api", "src/api/handlers", "src/api/schemas"]


def fixture_repo(root: Path) -> str:
    """The shared fixture tree, with an untracked and a git-ignored directory beside it."""
    head = make_repo(root, FIXTURE_TREE)
    write_files(root, {"loose/x.txt": "x\n", "ignored-stuff/y.txt": "x\n"})
    # Ignored through info/exclude so no tracked .gitignore joins the root's files.
    with open(root / ".git" / "info" / "exclude", "a", encoding="utf-8") as fh:
        fh.write("ignored-stuff/\n")
    return head


def next_data(cfab_dir: Path, project_id: str = "demo", *args) -> dict:
    return ok(cfab_dir, "index", "next", project_id, *args)["data"]


def progress_data(cfab_dir: Path, project_id: str = "demo") -> dict:
    return ok(cfab_dir, "index", "progress", project_id)["data"]


def build_complete(cfab_dir: Path, project_id: str, repo: Path) -> list[str]:
    """A complete project made by hand: a node per plan directory, both documents and index.json."""
    import json

    from cfab_cli.index_engine import plan as plan_mod, repo as repo_mod, store

    entry = registry_entry(cfab_dir, project_id)
    head = git(repo, "rev-parse", "HEAD")
    exclude = store.effective_config(entry, None).exclude
    built = plan_mod.build_plan(repo_mod.ls_tree(repo, head), head, exclude)
    for directory in built.directories:
        write_node(cfab_dir, project_id, directory)
    knowledge = cfab_dir / "knowledge" / "projects" / project_id
    (knowledge / "overview.md").write_text("# Overview\n\noverview body\n", encoding="utf-8")
    (knowledge / "tech-stack.md").write_text("# Tech stack\n\nstack body\n", encoding="utf-8")
    files = ["overview.md", "tech-stack.md"] + sorted(
        plan_mod.node_path(d) for d in built.directories
    )
    (knowledge / "index.json").write_text(
        json.dumps({"id": project_id, "files": files, "systems": [], "components": []}, indent=2),
        encoding="utf-8",
    )
    run_state_file(cfab_dir, project_id).unlink(missing_ok=True)
    set_status(cfab_dir, project_id, "complete", indexed_at="2026-01-02T00:00:00Z", git_commit=head)
    return list(built.directories)


def read_index_json(cfab_dir: Path, project_id: str) -> dict:
    import json

    return json.loads((cfab_dir / "knowledge" / "projects" / project_id / "index.json").read_text())


def write_index_json(cfab_dir: Path, project_id: str, data: dict) -> None:
    import json

    path = cfab_dir / "knowledge" / "projects" / project_id / "index.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")


PACKAGE_ROOT = Path(__file__).resolve().parents[1]
MAX_CLI_PROCESSES = 4


def cli_process(*args, input: Optional[str] = None, timeout: int = 120):
    """One CLI call in a fresh interpreter, with this test's store, home and config directory."""
    import json
    import os
    import subprocess
    import sys

    env = dict(os.environ)
    env.setdefault("OPENBLAS_NUM_THREADS", "4")
    env.setdefault("RAYON_NUM_THREADS", "4")
    completed = subprocess.run(
        [sys.executable, "-c", "import sys; from cfab_cli.cli import cli; sys.exit(cli())", *[str(a) for a in args]],
        cwd=str(PACKAGE_ROOT), env=env, input=input, capture_output=True, text=True, timeout=timeout,
    )
    try:
        envelope = json.loads(completed.stdout)
    except ValueError:
        envelope = {"_raw": completed.stdout + completed.stderr}
    return completed.returncode, envelope


def run_workers(jobs: list) -> list:
    """Run up to four job callables in threads released together; returns each job's result."""
    import threading

    assert len(jobs) <= MAX_CLI_PROCESSES
    barrier = threading.Barrier(len(jobs))
    results: list = [None] * len(jobs)
    errors: list = []

    def worker(index, job):
        try:
            barrier.wait()
            results[index] = job()
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(i, job)) for i, job in enumerate(jobs)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=600)
    if errors:
        raise errors[0]
    return results
