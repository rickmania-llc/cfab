"""index configure and the machine exclusion list (config index-excludes, config show)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.index_engine_support import (
    edit_entry,
    fixture_repo,
    machine_config_file,
    make_repo,
    next_data,
    ok,
    orient,
    progress_data,
    register,
    registry_entry,
    run_cli,
    set_status,
    write_legacy_entry,
    write_machine_config,
    write_node,
    write_registry,
)

STARTER = [
    "node_modules", ".git", "__pycache__", ".venv", "venv", ".pytest_cache", ".nyc_output",
    "coverage", ".next", ".nuxt", ".svelte-kit", ".cache", ".idea", ".vscode", "dist", "build",
    "target", "vendor", "tmp", "temp", "logs", ".env",
]


@pytest.fixture
def home(tmp_path) -> Path:
    return tmp_path / "account-home"


def machine_list(tmp_path):
    return json.loads(machine_config_file(tmp_path).read_text()).get("index_excludes")


def excludes(cfab_dir, *args):
    return run_cli(cfab_dir, "config", "index-excludes", *args)


def refused(code, env, reason=None, error_code="VALIDATION_ERROR"):
    assert code == 1, env
    assert env["ok"] is False
    assert env["error"]["code"] == error_code
    if reason is not None:
        assert env["error"]["details"]["reason"] == reason


def test_R9_T1_add_on_a_machine_without_a_list_starts_from_the_starter(cfab_dir, tmp_path):
    code, env = excludes(cfab_dir, "add", "scratch-notes")
    assert code == 0, env
    assert machine_list(tmp_path) == STARTER + ["scratch-notes"]
    assert env["post_cascade"]["index_excludes"] == {"source": "machine", "patterns": STARTER + ["scratch-notes"]}


def test_R9_T2_remove_a_starter_name(cfab_dir, tmp_path):
    assert excludes(cfab_dir, "remove", "vendor")[0] == 0
    assert machine_list(tmp_path) == [n for n in STARTER if n != "vendor"]


def test_R9_T3_add_of_a_listed_pattern_is_pattern_in_list(cfab_dir, tmp_path):
    path = write_machine_config(tmp_path, index_excludes=["gen-out"])
    before = path.read_bytes()
    refused(*excludes(cfab_dir, "add", "gen-out"), "pattern_in_list")
    assert path.read_bytes() == before


def test_R9_T4_remove_of_an_unlisted_pattern_is_pattern_not_in_list(cfab_dir, tmp_path):
    path = write_machine_config(tmp_path, index_excludes=["gen-out"])
    before = path.read_bytes()
    refused(*excludes(cfab_dir, "remove", "scratch-notes"), "pattern_not_in_list")
    assert path.read_bytes() == before


def test_R9_T5_add_and_remove_take_several_patterns(cfab_dir, tmp_path):
    write_machine_config(tmp_path, index_excludes=["gen-out"])
    assert excludes(cfab_dir, "add", "scratch-notes", "third_party")[0] == 0
    assert machine_list(tmp_path) == ["gen-out", "scratch-notes", "third_party"]
    assert excludes(cfab_dir, "remove", "gen-out", "third_party")[0] == 0
    assert machine_list(tmp_path) == ["scratch-notes"]


def test_R9_T6_set_replaces_the_list_in_order(cfab_dir, tmp_path):
    write_machine_config(tmp_path, index_excludes=["gen-out"])
    assert excludes(cfab_dir, "set", "third_party", "scratch-notes")[0] == 0
    assert machine_list(tmp_path) == ["third_party", "scratch-notes"]


def test_R9_T7_set_without_patterns_writes_an_empty_list(cfab_dir, tmp_path):
    code, env = excludes(cfab_dir, "set")
    assert code == 0, env
    assert machine_list(tmp_path) == []
    assert env["post_cascade"]["index_excludes"] == {"source": "machine", "patterns": []}


def test_R9_T8_reset_drops_the_key(cfab_dir, tmp_path):
    write_machine_config(tmp_path, index_excludes=["gen-out"])
    code, env = excludes(cfab_dir, "reset")
    assert code == 0, env
    assert "index_excludes" not in json.loads(machine_config_file(tmp_path).read_text())
    assert env["post_cascade"]["index_excludes"] == {"source": "starter", "patterns": STARTER}


def test_R9_T9_reset_without_a_list_is_no_machine_list(cfab_dir):
    refused(*excludes(cfab_dir, "reset"), "no_machine_list")


@pytest.mark.parametrize("args", [("set", "src/../x"), ("add", "a\\b")])
def test_R9_T10_invalid_pattern_leaves_the_file_unchanged(cfab_dir, tmp_path, args):
    path = write_machine_config(tmp_path, index_excludes=["gen-out"])
    before = path.read_bytes()
    refused(*excludes(cfab_dir, *args))
    assert path.read_bytes() == before


@pytest.mark.parametrize("args", [("set", "gen-out"), ("add", "gen-out"), ("remove", "node_modules"), ("reset",)])
def test_R9_T11_refused_while_the_file_loads_with_warnings(cfab_dir, tmp_path, args):
    path = write_machine_config(tmp_path, project_roots=5)
    before = path.read_bytes()
    refused(*excludes(cfab_dir, *args))
    assert path.read_bytes() == before


def test_R9_T12_commands_work_without_a_store_and_write_none(tmp_path):
    missing = tmp_path / "no-store"
    for args in (("set", "gen-out"), ("add", "scratch-notes"), ("remove", "gen-out"), ("reset",)):
        code, env = run_cli(missing, "config", "index-excludes", *args)
        assert code == 0 and env["ok"] is True, env
        assert env["verb"] == f"config index-excludes {args[0]}"
    assert not missing.exists() or not any(missing.iterdir())


def test_R9_T13_envelope_carries_files_config_path_and_list(cfab_dir, tmp_path):
    env = ok(cfab_dir, "config", "index-excludes", "add", "gen-out")
    path = str(machine_config_file(tmp_path))
    assert env["post_cascade"]["files_touched"] == [path]
    assert env["post_cascade"]["config_path"] == path
    assert set(env["post_cascade"]["index_excludes"]) == {"source", "patterns"}


def test_R9_T14_existing_config_envelopes_do_not_change(cfab_dir, tmp_path):
    write_machine_config(tmp_path, index_excludes=["gen-out"])
    root = tmp_path / "roots"
    root.mkdir()
    env = ok(cfab_dir, "config", "project-roots", "add", str(root))
    assert env["post_cascade"]["project_roots"] == [str(root)]
    assert env["post_cascade"]["overrides"] == {}
    assert "index_excludes" not in env["post_cascade"]


def show(cfab_dir):
    code, env = run_cli(cfab_dir, "config", "show")
    assert code == 0, env
    return env["data"]


def test_R9_T15_show_gives_the_starter_without_a_list(cfab_dir):
    assert show(cfab_dir)["index_excludes"] == {"source": "starter", "patterns": STARTER}


def test_R9_T16_show_gives_the_users_list(cfab_dir, tmp_path):
    write_machine_config(tmp_path, index_excludes=["gen-out"])
    assert show(cfab_dir)["index_excludes"] == {"source": "machine", "patterns": ["gen-out"]}


def test_R9_T17_show_with_warnings_gives_the_starter_beside_the_warning(cfab_dir, tmp_path):
    write_machine_config(tmp_path, index_excludes="gen-out")
    data = show(cfab_dir)
    assert data["index_excludes"] == {"source": "starter", "patterns": STARTER}
    assert len(data["warnings"]) == 1


def test_R9_T18_show_writes_nothing(cfab_dir, tmp_path):
    path = write_machine_config(tmp_path, index_excludes=[" gen-out/ "])
    before = path.read_bytes()
    show(cfab_dir)
    assert path.read_bytes() == before


def test_R9_T19_whole_show_data_gains_only_index_excludes(cfab_dir, tmp_path, home):
    write_registry(cfab_dir, [{"id": "p1", "path": "p1"}])
    assert show(cfab_dir) == {
        "config_path": str(machine_config_file(tmp_path)),
        "exists": False,
        "project_roots": [],
        "effective_roots": [str(home)],
        "overrides": {},
        "warnings": [],
        "index_excludes": {"source": "starter", "patterns": STARTER},
    }


def demo(cfab_dir, home, exclude=None, files=None) -> Path:
    repo = home / "demo"
    make_repo(repo, files or {"src/a.py": "x"})
    register(cfab_dir, repo)
    if exclude is not None:
        edit_entry(cfab_dir, "demo", lambda e: e.update(index_config={"exclude": exclude}))
    return repo


def configure(cfab_dir, *args, project="demo"):
    return run_cli(cfab_dir, "index", "configure", project, *args)


def stored(cfab_dir):
    return registry_entry(cfab_dir, "demo")["index_config"]["exclude"]


def registry_bytes(cfab_dir):
    return (cfab_dir / "knowledge" / "projects.json").read_bytes()


def test_R9_T20_add_exclude_appends(cfab_dir, home):
    demo(cfab_dir, home, ["gen-out", "node_modules"])
    assert configure(cfab_dir, "--add-exclude", "third_party")[0] == 0
    assert stored(cfab_dir) == ["gen-out", "node_modules", "third_party"]


def test_R9_T21_add_exclude_twice_adds_both_in_order(cfab_dir, home):
    demo(cfab_dir, home, ["gen-out"])
    assert configure(cfab_dir, "--add-exclude", "third_party", "--add-exclude", "scratch-notes")[0] == 0
    assert stored(cfab_dir) == ["gen-out", "third_party", "scratch-notes"]


def test_R9_T22_remove_exclude_keeps_the_order(cfab_dir, home):
    demo(cfab_dir, home, ["a-one", "gen-out", "z-two"])
    assert configure(cfab_dir, "--remove-exclude", "gen-out")[0] == 0
    assert stored(cfab_dir) == ["a-one", "z-two"]


def test_R9_T23_add_of_a_listed_pattern_is_pattern_in_list(cfab_dir, home):
    demo(cfab_dir, home, ["gen-out"])
    before = registry_bytes(cfab_dir)
    refused(*configure(cfab_dir, "--add-exclude", "gen-out"), "pattern_in_list")
    assert registry_bytes(cfab_dir) == before


def test_R9_T24_remove_of_an_unlisted_pattern_is_pattern_not_in_list(cfab_dir, home):
    demo(cfab_dir, home, ["gen-out"])
    before = registry_bytes(cfab_dir)
    refused(*configure(cfab_dir, "--remove-exclude", "third_party"), "pattern_not_in_list")
    assert registry_bytes(cfab_dir) == before


def test_R9_T25_same_pattern_added_and_removed_is_refused(cfab_dir, home):
    demo(cfab_dir, home, ["gen-out"])
    before = registry_bytes(cfab_dir)
    refused(*configure(cfab_dir, "--add-exclude", "gen-out", "--remove-exclude", "gen-out"))
    assert registry_bytes(cfab_dir) == before


def test_R9_T26_set_exclude_twice_stores_exactly_those(cfab_dir, home):
    demo(cfab_dir, home)
    assert configure(cfab_dir, "--set-exclude", "gen-out", "--set-exclude", "third_party")[0] == 0
    assert stored(cfab_dir) == ["gen-out", "third_party"]


def test_R9_T27_clear_excludes_keeps_the_key(cfab_dir, home):
    demo(cfab_dir, home)
    assert configure(cfab_dir, "--clear-excludes")[0] == 0
    assert registry_entry(cfab_dir, "demo")["index_config"]["exclude"] == []


def test_R9_T28_after_clear_excludes_every_tracked_directory_is_planned(cfab_dir, home):
    repo = home / "demo"
    fixture_repo(repo)
    register(cfab_dir, repo)
    assert configure(cfab_dir, "--clear-excludes")[0] == 0
    data = progress_data(cfab_dir)
    assert data["directories"]["total"] == 8
    assert data["excluded"] == []


def test_R9_T29_excludes_from_machine_stores_the_current_machine_list(cfab_dir, home):
    demo(cfab_dir, home)
    ok(cfab_dir, "config", "index-excludes", "set", "gen-out", "scratch-notes")
    assert configure(cfab_dir, "--excludes-from-machine")[0] == 0
    assert stored(cfab_dir) == ["gen-out", "scratch-notes"]


def test_R9_T30_excludes_from_machine_can_be_adjusted_in_the_same_call(cfab_dir, home, tmp_path):
    write_machine_config(tmp_path, index_excludes=["gen-out", "scratch-notes"])
    demo(cfab_dir, home, ["a-one"])
    code, env = configure(cfab_dir, "--excludes-from-machine", "--remove-exclude", "gen-out",
                          "--add-exclude", "third_party")
    assert code == 0, env
    assert stored(cfab_dir) == ["scratch-notes", "third_party"]


@pytest.mark.parametrize("args", [
    ("--set-exclude", "gen-out", "--clear-excludes"),
    ("--clear-excludes", "--excludes-from-machine"),
    ("--set-exclude", "gen-out", "--excludes-from-machine"),
])
def test_R9_T31_two_starting_options_are_refused(cfab_dir, home, args):
    demo(cfab_dir, home)
    before = registry_bytes(cfab_dir)
    refused(*configure(cfab_dir, *args))
    assert registry_bytes(cfab_dir) == before


def legacy(cfab_dir, home) -> Path:
    repo = home / "demo"
    make_repo(repo, {"src/a.py": "x"})
    write_legacy_entry(cfab_dir, "demo", repo)
    return repo


def test_R9_T32_add_on_an_entry_without_a_list_starts_from_the_machine_list(cfab_dir, home, tmp_path):
    legacy(cfab_dir, home)
    write_machine_config(tmp_path, index_excludes=["gen-out"])
    assert configure(cfab_dir, "--add-exclude", "third_party")[0] == 0
    assert stored(cfab_dir) == ["gen-out", "third_party"]


def test_R9_T33_remove_on_an_entry_without_a_list_removes_from_the_starter(cfab_dir, home):
    legacy(cfab_dir, home)
    assert configure(cfab_dir, "--remove-exclude", "vendor")[0] == 0
    assert stored(cfab_dir) == [n for n in STARTER if n != "vendor"]


def test_R9_T34_excludes_from_machine_refused_while_config_has_warnings(cfab_dir, home, tmp_path):
    demo(cfab_dir, home, ["gen-out"])
    write_machine_config(tmp_path, project_roots=5)
    before = registry_bytes(cfab_dir)
    refused(*configure(cfab_dir, "--excludes-from-machine"))
    assert registry_bytes(cfab_dir) == before


def test_R9_T35_list_option_on_entry_without_a_list_refused_while_config_has_warnings(cfab_dir, home, tmp_path):
    legacy(cfab_dir, home)
    write_machine_config(tmp_path, index_excludes="gen-out")
    refused(*configure(cfab_dir, "--add-exclude", "third_party"))
    assert "index_config" not in registry_entry(cfab_dir, "demo")


def test_R9_T36_patterns_are_normalised(cfab_dir, home):
    demo(cfab_dir, home, ["gen-out"])
    assert configure(cfab_dir, "--add-exclude", " /third_party/ ")[0] == 0
    assert stored(cfab_dir) == ["gen-out", "third_party"]


def test_R9_T37_invalid_pattern_is_refused(cfab_dir, home):
    demo(cfab_dir, home, ["gen-out"])
    before = registry_bytes(cfab_dir)
    refused(*configure(cfab_dir, "--add-exclude", "src/../x"))
    assert registry_bytes(cfab_dir) == before


def test_R9_T38_limits_are_stored(cfab_dir, home):
    demo(cfab_dir, home, ["gen-out"])
    assert configure(cfab_dir, "--max-dirs", "5", "--max-files", "40")[0] == 0
    config = registry_entry(cfab_dir, "demo")["index_config"]
    assert (config["unit_max_dirs"], config["unit_max_files"], config["exclude"]) == (5, 40, ["gen-out"])


@pytest.mark.parametrize("args", [("--max-dirs", "0"), ("--max-dirs", "-1"), ("--max-files", "0")])
def test_R9_T39_zero_and_negative_limits_are_refused(cfab_dir, home, args):
    demo(cfab_dir, home)
    before = registry_bytes(cfab_dir)
    code, env = configure(cfab_dir, *args)
    assert code != 0 and env.get("ok") is not True
    assert registry_bytes(cfab_dir) == before


def test_R9_T40_no_option_is_refused(cfab_dir, home):
    demo(cfab_dir, home)
    before = registry_bytes(cfab_dir)
    refused(*configure(cfab_dir))
    assert registry_bytes(cfab_dir) == before


def test_R9_T41_limits_only_call_gives_no_list(cfab_dir, home):
    legacy(cfab_dir, home)
    assert configure(cfab_dir, "--max-dirs", "3")[0] == 0
    assert registry_entry(cfab_dir, "demo")["index_config"] == {"unit_max_dirs": 3}


def test_R9_T42_envelope_shows_the_stored_list_and_effective_limits(cfab_dir, home):
    demo(cfab_dir, home, ["gen-out"])
    code, env = configure(cfab_dir, "--max-dirs", "5")
    assert code == 0, env
    assert env["post_cascade"]["config"] == {"exclude": ["gen-out"], "unit_max_dirs": 5, "unit_max_files": 80}
    assert env["post_cascade"]["statuses"] == {"demo": "pending"}


def test_R9_T43_envelope_shows_null_for_an_entry_without_a_list(cfab_dir, home):
    legacy(cfab_dir, home)
    code, env = configure(cfab_dir, "--max-dirs", "3")
    assert env["post_cascade"]["config"] == {"exclude": None, "unit_max_dirs": 3, "unit_max_files": 80}


def test_R9_T44_add_exclude_drops_the_tree_from_the_totals(cfab_dir, home):
    demo(cfab_dir, home, files={"src/a.py": "x", "third_party/lib/x.c": "x", "third_party/y.c": "x"})
    before = progress_data(cfab_dir)
    assert before["directories"]["total"] == 4
    assert configure(cfab_dir, "--add-exclude", "third_party")[0] == 0
    after = progress_data(cfab_dir)
    assert after["directories"]["total"] == 2
    assert after["files_total"] == before["files_total"] - 2
    assert {"pattern": "third_party", "directories": 2, "files": 2, "top_count": 1,
            "top": ["third_party"]} in after["excluded"]


def test_R9_T45_list_change_after_orient_is_run_started(cfab_dir, home):
    demo(cfab_dir, home)
    orient(cfab_dir, "demo")
    before = registry_bytes(cfab_dir)
    code, env = configure(cfab_dir, "--add-exclude", "gen-out")
    refused(code, env, "run_started", "PRECONDITION_ERROR")
    assert "reset" in env["error"]["message"]
    assert registry_bytes(cfab_dir) == before


def test_R9_T46_list_change_with_a_node_and_no_run_state_is_run_started(cfab_dir, home):
    demo(cfab_dir, home)
    write_node(cfab_dir, "demo", ".")
    before = registry_bytes(cfab_dir)
    refused(*configure(cfab_dir, "--clear-excludes"), "run_started", "PRECONDITION_ERROR")
    assert registry_bytes(cfab_dir) == before


def test_R9_T47_list_change_on_a_complete_project_is_run_started(cfab_dir, home):
    demo(cfab_dir, home)
    set_status(cfab_dir, "demo", "complete")
    before = registry_bytes(cfab_dir)
    refused(*configure(cfab_dir, "--set-exclude", "gen-out"), "run_started", "PRECONDITION_ERROR")
    assert registry_bytes(cfab_dir) == before


def test_R9_T48_limits_change_in_every_status(cfab_dir, home):
    for status in ("pending", "in_progress", "failed", "complete"):
        repo = home / f"p-{status}"
        make_repo(repo, {"a.txt": "x"})
        register(cfab_dir, repo)
        set_status(cfab_dir, f"p-{status}", status)
        code, env = configure(cfab_dir, "--max-dirs", "2", project=f"p-{status}")
        assert code == 0, env
        entry = registry_entry(cfab_dir, f"p-{status}")
        assert entry["index_config"]["unit_max_dirs"] == 2
        assert entry["status"] == status


def test_R9_T49_limits_change_regroups_what_remains(cfab_dir, home):
    repo = home / "demo"
    fixture_repo(repo)
    register(cfab_dir, repo)
    orient(cfab_dir, "demo")
    write_node(cfab_dir, "demo", "src/api/handlers")
    write_node(cfab_dir, "demo", "src/api/schemas")
    assert configure(cfab_dir, "--max-dirs", "1")[0] == 0
    seen = []
    for _ in range(10):
        data = next_data(cfab_dir, "demo", "--batch", "10")
        if data["state"] != "units":
            break
        for unit in data["units"]:
            assert unit["directories_total"] == 1
            for d in unit["directories"]:
                seen.append(d["path"])
                write_node(cfab_dir, "demo", d["path"])
    assert seen and not {"src/api/handlers", "src/api/schemas"} & set(seen)


def test_R9_T50_other_keys_and_entries_are_unchanged(cfab_dir, home):
    repo = home / "demo"
    make_repo(repo, {"a.txt": "x"}, origin="https://example.com/acme/demo.git")
    register(cfab_dir, repo)
    edit_entry(cfab_dir, "demo", lambda e: e.update(x_custom=1))
    other = home / "sample-lib"
    make_repo(other, {"a.txt": "x"})
    register(cfab_dir, other)
    before_demo = registry_entry(cfab_dir, "demo")
    before_other = registry_entry(cfab_dir, "sample-lib")
    assert configure(cfab_dir, "--add-exclude", "gen-out")[0] == 0
    after_demo = registry_entry(cfab_dir, "demo")
    for key in ("display_name", "branch", "git_remote", "x_custom", "status", "path"):
        assert after_demo[key] == before_demo[key]
    assert registry_entry(cfab_dir, "sample-lib") == before_other


def test_R9_T51_unregistered_project_is_refused(cfab_dir, home):
    demo(cfab_dir, home)
    code, env = configure(cfab_dir, "--max-dirs", "3", project="ghost")
    refused(code, env, "project_not_registered", "PRECONDITION_ERROR")
    assert not (cfab_dir / "knowledge" / "projects" / "ghost").exists()


def test_R9_T17_show_with_a_warning_on_another_field_still_gives_the_starter(cfab_dir, tmp_path):
    write_machine_config(tmp_path, index_excludes=["scratch-notes"], project_roots="not-a-list")
    data = show(cfab_dir)
    assert data["warnings"]
    assert data["index_excludes"] == {"source": "starter", "patterns": STARTER}
