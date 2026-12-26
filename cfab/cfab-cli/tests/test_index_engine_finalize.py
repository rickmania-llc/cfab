"""index finalize: the documents, index.json and the registry entry that complete a run."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from tests.bundle_support import set_lock_timeout, tree_without_locks
from tests.index_engine_support import (
    FIXTURE_PLAN,
    Held,
    commit_files,
    fixture_repo,
    make_repo,
    node_file,
    ok,
    orient,
    progress_data,
    read_index_json,
    register,
    registry_entry,
    run_cli,
    run_state_file,
    write_index_json,
    write_legacy_entry,
    write_run_state,
)
from tests.paths_support import git

COMPONENTS = '[{"name": "api", "type": "service", "technology": "python", "description": "HTTP API"}]'


@pytest.fixture
def home(tmp_path) -> Path:
    return tmp_path / "account-home"


@pytest.fixture
def docs(tmp_path) -> tuple[Path, Path]:
    overview = tmp_path / "overview.md"
    overview.write_text("# Overview\n\nOverview tok-ov-1\n")
    tech = tmp_path / "tech.md"
    tech.write_text("# Stack\n\nStack tok-ts-1\n")
    return overview, tech


def write_all(cfab_dir, paths=FIXTURE_PLAN, project="demo", skip=()):
    depth = lambda p: 0 if p == "." else p.count("/") + 1  # noqa: E731
    for path in sorted(paths, key=lambda p: (-depth(p), p)):
        if path in skip:
            continue
        ok(cfab_dir, "index", "write-node", project, path, "--body-file", "-",
           input=f"# {path}\n\nnode body for {path}\n")


@pytest.fixture
def documented(cfab_dir, home) -> Path:
    repo = home / "demo"
    fixture_repo(repo)
    register(cfab_dir, repo)
    orient(cfab_dir, "demo")
    write_all(cfab_dir)
    return repo


def finalize(cfab_dir, docs, *extra, description="Demo service", components=COMPONENTS, input=None):
    overview, tech = docs
    args = ["index", "finalize", "demo", "--overview-file", overview, "--tech-stack-file", tech]
    if description is not None:
        args += ["--description", description]
    if components is not None:
        args += ["--components-json", components]
    return run_cli(cfab_dir, *args, *extra, input=input)


def finalized(cfab_dir, docs, **kwargs) -> dict:
    code, env = finalize(cfab_dir, docs, **kwargs)
    assert code == 0 and env["ok"] is True, env
    return env


def knowledge(cfab_dir) -> Path:
    return cfab_dir / "knowledge" / "projects" / "demo"


def no_artifacts(cfab_dir) -> bool:
    return not any((knowledge(cfab_dir) / n).exists() for n in ("overview.md", "tech-stack.md", "index.json"))


def refused(code, env, reason=None, error_code=None):
    assert code == 1, env
    assert env["ok"] is False and env["verb"] == "index finalize"
    if error_code:
        assert env["error"]["code"] == error_code
    if reason:
        assert env["error"]["details"]["reason"] == reason
    return env["error"]


def test_R11_T1_finalize_completes_the_project(cfab_dir, documented, docs):
    c1 = git(documented, "rev-parse", "HEAD")
    env = finalized(cfab_dir, docs)
    for name in ("overview.md", "tech-stack.md", "index.json"):
        assert (knowledge(cfab_dir) / name).is_file()
    entry = registry_entry(cfab_dir, "demo")
    assert (entry["status"], entry["branch"], entry["git_commit"]) == ("complete", "main", c1)
    assert entry["indexed_at"]
    assert not run_state_file(cfab_dir, "demo").exists()
    assert env["post_cascade"]["statuses"] == {"demo": "complete"}
    assert env["post_cascade"]["git_commit"] == c1


def test_R11_T2_created_index_json_has_the_schema_keys(cfab_dir, documented, docs):
    env = finalized(cfab_dir, docs)
    index = read_index_json(cfab_dir, "demo")
    assert index["id"] == "demo"
    assert index["name"] == registry_entry(cfab_dir, "demo")["display_name"]
    assert index["description"] == "Demo service"
    assert index["branch"] == "main" and index["indexed_at"] and index["updated_at"]
    assert (index["entry_point"], index["overview"], index["tech_stack"]) == (
        "code-map/index.md", "overview.md", "tech-stack.md")
    assert index["components"] == json.loads(COMPONENTS)
    assert index["systems"] == []
    assert "path" not in index
    assert env["post_cascade"]["index_json_created"] is True
    nodes = sorted("code-map/index.md" if d == "." else f"code-map/{d}/index.md" for d in FIXTURE_PLAN)
    assert index["files"] == ["overview.md", "tech-stack.md"] + nodes


def test_R11_T3_documents_are_searchable_at_once(cfab_dir, documented, docs):
    finalized(cfab_dir, docs)
    for token in ("tok-ov-1", "tok-ts-1"):
        code, env = run_cli(cfab_dir, "search", token, "--project", "demo")
        paths = [r["path"] for r in env["results"]]
        assert any(p.endswith("overview.md" if token == "tok-ov-1" else "tech-stack.md") for p in paths), paths


def test_R11_T4_undocumented_directory_is_refused(cfab_dir, home, docs):
    repo = home / "demo"
    fixture_repo(repo)
    register(cfab_dir, repo)
    orient(cfab_dir, "demo")
    write_all(cfab_dir, skip=("docs", "."))
    error = refused(*finalize(cfab_dir, docs), "undocumented_directories")
    assert error["details"]["count"] == 2
    assert {"docs", "."} <= set(error["details"]["paths"])
    assert no_artifacts(cfab_dir)
    assert registry_entry(cfab_dir, "demo")["status"] == "in_progress"


def test_R11_T5_undocumented_paths_are_capped_at_20(cfab_dir, home, docs):
    repo = home / "demo"
    make_repo(repo, {"root.txt": "x", **{f"d{i:02d}/f": "x" for i in range(1, 31)}})
    register(cfab_dir, repo)
    orient(cfab_dir, "demo")
    error = refused(*finalize(cfab_dir, docs), "undocumented_directories")
    assert error["details"]["count"] == 31
    assert len(error["details"]["paths"]) == 20


def test_R11_T6_existing_index_json_keeps_systems_outside_files_and_unknown_keys(cfab_dir, home, docs, tmp_path):
    repo = home / "demo"
    fixture_repo(repo)
    register(cfab_dir, repo)
    sys_body = tmp_path / "auth.md"
    sys_body.write_text("# Auth\n\nSystem doc.\n")
    ok(cfab_dir, "system", "add", "demo", "auth", "--body-file", sys_body)
    index = read_index_json(cfab_dir, "demo")
    systems_before = index["systems"]
    index["files"] = list(index.get("files", [])) + ["notes/extra.md"]
    index["x_custom"] = 1
    index["path"] = "demo"
    write_index_json(cfab_dir, "demo", index)
    auth_bytes = (knowledge(cfab_dir) / "systems" / "auth.md").read_bytes()
    orient(cfab_dir, "demo")
    write_all(cfab_dir)
    env = finalized(cfab_dir, docs)
    after = read_index_json(cfab_dir, "demo")
    assert after["systems"] == systems_before
    assert (knowledge(cfab_dir) / "systems" / "auth.md").read_bytes() == auth_bytes
    assert env["post_cascade"]["systems_preserved"] is True
    assert after["files"][-1] == "notes/extra.md"
    assert after["x_custom"] == 1
    assert "path" not in after


def test_R11_T7_later_commit_is_not_recorded_and_status_is_one_behind(cfab_dir, home, docs):
    repo = home / "demo"
    c1 = fixture_repo(repo)
    register(cfab_dir, repo)
    orient(cfab_dir, "demo")
    write_all(cfab_dir, paths=["src/api/handlers"])
    commit_files(repo, {"src/later.py": "x"})
    write_all(cfab_dir, skip=("src/api/handlers",))
    finalized(cfab_dir, docs)
    assert registry_entry(cfab_dir, "demo")["git_commit"] == c1
    code, env = run_cli(cfab_dir, "context", "status")
    (project,) = [p for p in env["data"]["knowledge"]["projects"] if p["project_id"] == "demo"]
    assert (project["status"], project["commits_behind"]) == ("behind", 1)


def test_R11_T8_off_the_baseline_is_refused(cfab_dir, home, docs):
    repo = home / "demo"
    c1 = fixture_repo(repo)
    commit_files(repo, {"src/more.py": "x"})
    register(cfab_dir, repo)
    orient(cfab_dir, "demo")
    write_all(cfab_dir)
    git(repo, "reset", "-q", "--hard", c1)
    refused(*finalize(cfab_dir, docs), "repository_off_baseline")
    assert no_artifacts(cfab_dir)
    assert registry_entry(cfab_dir, "demo")["status"] == "in_progress"


def test_R11_T9_detached_checkout_records_branch_head(cfab_dir, documented, docs):
    git(documented, "checkout", "-q", "--detach", git(documented, "rev-parse", "HEAD"))
    finalized(cfab_dir, docs)
    assert registry_entry(cfab_dir, "demo")["branch"] == "HEAD"
    assert read_index_json(cfab_dir, "demo")["branch"] == "HEAD"


def test_R11_T10_both_documents_from_stdin_is_refused(cfab_dir, documented):
    code, env = run_cli(cfab_dir, "index", "finalize", "demo", "--overview-file", "-", "--tech-stack-file", "-",
                        "--description", "Demo", "--components-json", "[]", input="x")
    refused(code, env, error_code="VALIDATION_ERROR")
    assert no_artifacts(cfab_dir)


def test_R11_T11_empty_document_is_refused(cfab_dir, documented, docs, tmp_path):
    empty = tmp_path / "empty.md"
    empty.write_text("  \n")
    refused(*finalize(cfab_dir, (empty, docs[1])), error_code="VALIDATION_ERROR")
    assert no_artifacts(cfab_dir)


@pytest.mark.parametrize("description", ["a\nb", "", "x" * 501])
def test_R11_T12_bad_descriptions_are_refused(cfab_dir, documented, docs, description):
    refused(*finalize(cfab_dir, docs, description=description), error_code="VALIDATION_ERROR")
    assert no_artifacts(cfab_dir)


def test_R11_T13_description_of_500_characters_is_accepted(cfab_dir, documented, docs):
    finalized(cfab_dir, docs, description="x" * 500)


@pytest.mark.parametrize("components", [
    '{"name": "api"}',
    '[{"name": "api", "type": "s", "technology": "t"}]',
    '[{"name": "", "type": "s", "technology": "t", "description": "d"}]',
])
def test_R11_T14_bad_components_are_refused(cfab_dir, documented, docs, components):
    refused(*finalize(cfab_dir, docs, components=components), error_code="VALIDATION_ERROR")
    assert no_artifacts(cfab_dir)


def test_R11_T15_empty_component_array_is_accepted(cfab_dir, documented, docs):
    finalized(cfab_dir, docs, components="[]")
    assert read_index_json(cfab_dir, "demo")["components"] == []


def test_R11_T16_machine_path_in_description(cfab_dir, documented, docs):
    refused(*finalize(cfab_dir, docs, description=f"Lives at {documented}"), "machine_path")
    assert no_artifacts(cfab_dir)


def test_R11_T17_machine_path_in_a_component(cfab_dir, documented, docs, home):
    components = json.dumps([{"name": "api", "type": "s", "technology": "t", "description": f"see {home}/x.py"}])
    refused(*finalize(cfab_dir, docs, components=components), "machine_path")
    assert no_artifacts(cfab_dir)


def test_R11_T18_missing_option_is_a_validation_error_from_the_verb(cfab_dir, documented, docs):
    code, env = finalize(cfab_dir, docs, description=None)
    assert code == 1
    refused(code, env, error_code="VALIDATION_ERROR")
    assert no_artifacts(cfab_dir)


def test_R11_T19_no_run_state(cfab_dir, home, docs):
    repo = home / "demo"
    fixture_repo(repo)
    register(cfab_dir, repo)
    refused(*finalize(cfab_dir, docs), "no_run_state")
    assert no_artifacts(cfab_dir)


def test_R11_T20_run_state_on_entry_without_a_list(cfab_dir, home, docs):
    repo = home / "demo"
    fixture_repo(repo)
    write_legacy_entry(cfab_dir, "demo", repo)
    write_run_state(cfab_dir, "demo", git(repo, "rev-parse", "HEAD"))
    refused(*finalize(cfab_dir, docs), "exclude_list_missing")
    assert no_artifacts(cfab_dir)


def test_R11_T21_unresolved_project(cfab_dir, tmp_path, docs):
    repo = tmp_path / "elsewhere" / "demo"
    fixture_repo(repo)
    register(cfab_dir, repo)
    orient(cfab_dir, "demo")
    write_all(cfab_dir)
    assert run_cli(cfab_dir, "config", "override", "remove", "demo")[0] == 0
    refused(*finalize(cfab_dir, docs), "project_unresolved")
    assert no_artifacts(cfab_dir)


def test_R11_T22_unknown_baseline(cfab_dir, documented, docs):
    write_run_state(cfab_dir, "demo", "0123456789abcdef0123456789abcdef01234567")
    refused(*finalize(cfab_dir, docs), "baseline_unavailable")
    assert no_artifacts(cfab_dir)


def test_R11_T23_complete_without_a_run_state_is_already_complete(cfab_dir, documented, docs):
    finalized(cfab_dir, docs)
    before = tree_without_locks(cfab_dir)
    refused(*finalize(cfab_dir, docs), "already_complete")
    assert tree_without_locks(cfab_dir) == before


def test_R11_T24_leftover_run_state_is_cleaned_with_no_option(cfab_dir, documented, docs):
    finalized(cfab_dir, docs)
    write_run_state(cfab_dir, "demo", git(documented, "rev-parse", "HEAD"))
    run_cli(cfab_dir, "store", "status")
    before = {k: v for k, v in tree_without_locks(cfab_dir).items() if not k.endswith("index-run.json")}
    code, env = run_cli(cfab_dir, "index", "finalize", "demo")
    assert code == 0, env
    assert env["post_cascade"]["cleaned_run_state"] is True
    assert not run_state_file(cfab_dir, "demo").exists()
    assert tree_without_locks(cfab_dir) == before


def test_R11_T25_stop_before_the_registry_commit_leaves_the_run(cfab_dir, documented, docs, monkeypatch):
    from cfab_cli.index_engine import store

    real = store.change_entry
    calls = {"n": 0}

    def broken(*args, **kwargs):
        calls["n"] += 1
        if calls["n"] == 1:
            raise OSError("disk went away")
        return real(*args, **kwargs)

    monkeypatch.setattr(store, "change_entry", broken)
    code, env = finalize(cfab_dir, docs)
    assert code != 0
    assert registry_entry(cfab_dir, "demo")["status"] == "in_progress"
    assert run_state_file(cfab_dir, "demo").is_file()
    finalized(cfab_dir, docs)
    assert registry_entry(cfab_dir, "demo")["status"] == "complete"


def test_R11_T26_stop_after_the_registry_commit_is_cleared_by_finalize(cfab_dir, documented, docs, monkeypatch):
    from cfab_cli.index_engine import store

    real = store.remove_run_state
    calls = {"n": 0}

    def broken(*args, **kwargs):
        calls["n"] += 1
        if calls["n"] == 1:
            raise OSError("disk went away")
        return real(*args, **kwargs)

    monkeypatch.setattr(store, "remove_run_state", broken)
    finalize(cfab_dir, docs)
    assert "run_state_present" in [p["code"] for p in progress_data(cfab_dir)["problems"]]
    env = ok(cfab_dir, "index", "finalize", "demo")
    assert env["post_cascade"]["cleaned_run_state"] is True
    assert progress_data(cfab_dir)["whole"] is True


def test_R11_T27_index_json_holds_no_machine_path(cfab_dir, documented, docs, tmp_path, home):
    finalized(cfab_dir, docs)
    text = (knowledge(cfab_dir) / "index.json").read_text()
    assert str(tmp_path) not in text and str(home) not in text


def test_R11_T28_prune_codemap_works_on_an_engine_written_leaf(cfab_dir, home, docs):
    repo = home / "demo"
    fixture_repo(repo)
    register(cfab_dir, repo)
    orient(cfab_dir, "demo")
    ok(cfab_dir, "index", "write-node", "demo", "src/api/schemas", "--body-file", "-", input="S tok-prune-3")
    write_all(cfab_dir, skip=("src/api/schemas",))
    finalized(cfab_dir, docs)
    shutil.rmtree(repo / "src" / "api" / "schemas")
    code, env = run_cli(cfab_dir, "index", "prune-codemap", "demo", "src/api/schemas")
    assert code == 0, env
    assert not node_file(cfab_dir, "demo", "src/api/schemas").exists()
    # The overview's "tok-ov-1" shares the part "tok" with the query, so only the pruned node's row is checked.
    results = run_cli(cfab_dir, "search", "tok-prune-3", "--project", "demo")[1]["results"]
    assert not [r for r in results if r["path"].endswith("code-map/src/api/schemas/index.md")]
    assert "code-map/src/api/schemas/index.md" not in read_index_json(cfab_dir, "demo")["files"]


def test_R11_T29_after_finalize_run_verbs_refuse_and_update_codemap_accepts(cfab_dir, documented, docs, tmp_path):
    finalized(cfab_dir, docs)
    code, env = run_cli(cfab_dir, "index", "write-node", "demo", "docs", "--body-file", "-", input="x")
    assert env["error"]["details"]["reason"] == "already_complete"
    code, env = run_cli(cfab_dir, "index", "orient", "demo", "--body-file", "-", input="x")
    assert env["error"]["details"]["reason"] == "already_complete"
    body = tmp_path / "docs.md"
    body.write_text("# Docs\n\nupdated\n")
    assert run_cli(cfab_dir, "index", "update-codemap", "demo", "docs", "--index-md-file", body)[0] == 0


def test_R11_T30_project_lock_held_is_lock_timeout(cfab_dir, documented, docs, monkeypatch):
    set_lock_timeout(monkeypatch, 0.2)
    held = Held(knowledge(cfab_dir) / "index.json")
    try:
        code, env = finalize(cfab_dir, docs)
    finally:
        held.release()
    assert code == 4 and env["error"]["code"] == "LOCK_TIMEOUT"
    assert no_artifacts(cfab_dir)
    assert registry_entry(cfab_dir, "demo")["status"] == "in_progress"


def test_R11_T31_overview_from_stdin(cfab_dir, documented, docs):
    code, env = run_cli(cfab_dir, "index", "finalize", "demo", "--overview-file", "-",
                        "--tech-stack-file", docs[1], "--description", "Demo", "--components-json", "[]",
                        input="# Overview\n\nfrom stdin tok-stdin-ov\n")
    assert code == 0, env
    assert (knowledge(cfab_dir) / "overview.md").read_text() == "# Overview\n\nfrom stdin tok-stdin-ov\n"


def test_R11_T32_index_finalize_is_registered(cfab_dir):
    code, env = run_cli(cfab_dir, "index", "finalize")
    assert code != 3
    assert env.get("error", {}).get("code") != "UNKNOWN_VERB"


def test_R11_T14_components_that_are_not_json_are_refused(cfab_dir, documented, docs):
    refused(*finalize(cfab_dir, docs, components="[not json"), "invalid_input", "VALIDATION_ERROR")
    assert no_artifacts(cfab_dir)


def test_R11_T17_machine_path_nested_in_a_component_is_refused(cfab_dir, documented, docs, home):
    nested = {"name": "api", "type": "s", "technology": "t", "description": "d", "meta": {"at": [f"{home}/x.py"]}}
    keyed = {"name": "api", "type": "s", "technology": "t", "description": "d", f"{home}/k": "v"}
    for component in (nested, keyed):
        refused(*finalize(cfab_dir, docs, components=json.dumps([component])), "machine_path")
    assert no_artifacts(cfab_dir)


def test_R11_T31_documents_can_come_from_a_pipe(cfab_dir, documented, docs, tmp_path):
    import os
    import threading

    fifo = tmp_path / "tech.fifo"
    os.mkfifo(fifo)
    writer = threading.Thread(target=lambda: fifo.write_text("# Stack\n\nfrom a pipe\n"))
    writer.start()
    code, env = finalize(cfab_dir, (docs[0], fifo))
    writer.join(timeout=10)
    assert code == 0, env
    assert (knowledge(cfab_dir) / "tech-stack.md").read_text() == "# Stack\n\nfrom a pipe\n"


@pytest.mark.parametrize("text", ["{oops", "[]"])
def test_R11_T6_index_json_that_is_not_an_object_is_refused(cfab_dir, documented, docs, text):
    (knowledge(cfab_dir) / "index.json").write_text(text)
    refused(*finalize(cfab_dir, docs), "index_json_unreadable", "PRECONDITION_ERROR")
    assert (knowledge(cfab_dir) / "index.json").read_text() == text
    assert registry_entry(cfab_dir, "demo")["status"] == "in_progress"


@pytest.mark.parametrize("files", [None, 5])
def test_R11_T6_index_json_files_that_are_not_a_list_are_replaced(cfab_dir, documented, docs, files):
    write_index_json(cfab_dir, "demo", {"systems": [{"slug": "auth"}], "files": files})
    finalized(cfab_dir, docs)
    data = read_index_json(cfab_dir, "demo")
    assert data["systems"] == [{"slug": "auth"}]
    assert data["files"][:2] == ["overview.md", "tech-stack.md"]
