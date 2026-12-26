"""Store access of the index engine: locks, registry, run state, machine list and shared helpers."""

from __future__ import annotations

import fcntl
import json
import sqlite3
import time
import types
from pathlib import Path

import pytest

from tests.bundle_support import search_hits, set_lock_timeout
from tests.index_engine_support import (
    Held,
    machine_config_file,
    read_registry,
    write_machine_config,
    write_registry,
)
from tests.paths_support import invoke

STARTER = [
    "node_modules", ".git", "__pycache__", ".venv", "venv", ".pytest_cache", ".nyc_output",
    "coverage", ".next", ".nuxt", ".svelte-kit", ".cache", ".idea", ".vscode", "dist", "build",
    "target", "vendor", "tmp", "temp", "logs", ".env",
]
SHA = "0123456789abcdef0123456789abcdef01234567"


@pytest.fixture
def st(cfab_dir):
    from cfab_cli import local_config
    from cfab_cli.engine import transaction
    from cfab_cli.index_engine import store

    return types.SimpleNamespace(store=store, local_config=local_config, transaction=transaction)


def demo_entry(**extra) -> dict:
    return {"id": "demo", "path": "demo", "status": "pending", "updated_at": "2026-01-01T00:00:00Z", **extra}


def take_project_lock(st, cfab_dir):
    with st.store.locked_project(cfab_dir, "demo"):
        return True


def test_R3_T1_project_lock_is_the_index_json_sidecar(st, cfab_dir, monkeypatch):
    write_registry(cfab_dir, [demo_entry()])
    set_lock_timeout(monkeypatch, 0.2)
    held = Held(cfab_dir / "knowledge" / "projects" / "demo" / "index.json")
    try:
        with pytest.raises(st.transaction.LockTimeoutError):
            take_project_lock(st, cfab_dir)
    finally:
        held.release()


def test_R3_T2_registry_lock_is_the_projects_json_sidecar(st, cfab_dir, monkeypatch):
    write_registry(cfab_dir, [demo_entry()])
    set_lock_timeout(monkeypatch, 0.2)
    held = Held(cfab_dir / "knowledge" / "projects.json")
    try:
        with pytest.raises(st.transaction.LockTimeoutError):
            with st.store.registry_lock(cfab_dir):
                pass
    finally:
        held.release()


def test_R3_T3_released_lock_lets_the_helper_succeed(st, cfab_dir, monkeypatch):
    write_registry(cfab_dir, [demo_entry()])
    set_lock_timeout(monkeypatch, 0.2)
    held = Held(cfab_dir / "knowledge" / "projects" / "demo" / "index.json")
    with pytest.raises(st.transaction.LockTimeoutError):
        take_project_lock(st, cfab_dir)
    held.release()
    assert take_project_lock(st, cfab_dir) is True


def test_R3_T4_lock_timeout_is_read_at_call_time(st, cfab_dir, monkeypatch):
    write_registry(cfab_dir, [demo_entry()])
    set_lock_timeout(monkeypatch, 0.2)
    held = Held(cfab_dir / "knowledge" / "projects" / "demo" / "index.json")
    start = time.monotonic()
    try:
        with pytest.raises(st.transaction.LockTimeoutError):
            take_project_lock(st, cfab_dir)
    finally:
        held.release()
    assert time.monotonic() - start < 2


def test_R3_T5_registry_loader_reads_a_file_on_the_second_attempt(st, cfab_dir, monkeypatch):
    real = st.store._read_registry_text
    calls = {"n": 0}

    def hooked(path):
        calls["n"] += 1
        if calls["n"] == 1:
            write_registry(cfab_dir, [demo_entry()])
            return None
        return real(path)

    monkeypatch.setattr(st.store, "_read_registry_text", hooked)
    registry = st.store.load_registry(cfab_dir)
    assert [e["id"] for e in registry["projects"]] == ["demo"]


def test_R3_T6_registry_that_never_appears_is_absent_after_three_reads(st, cfab_dir, monkeypatch):
    real = st.store._read_registry_text
    calls = {"n": 0}

    def counted(path):
        calls["n"] += 1
        return real(path)

    monkeypatch.setattr(st.store, "_read_registry_text", counted)
    assert st.store.load_registry(cfab_dir) is None
    assert calls["n"] == 3


def test_R3_T7_unparseable_registry_raises(st, cfab_dir):
    path = cfab_dir / "knowledge" / "projects.json"
    path.parent.mkdir(parents=True)
    path.write_text("{not json")
    with pytest.raises(ValueError):
        st.store.load_registry(cfab_dir)


def test_R3_T8_changing_one_entry_leaves_the_others_byte_equal(st, cfab_dir):
    other = {"id": "sample-lib", "path": "sample-lib", "status": "complete", "updated_at": "2026-01-01T00:00:00Z"}
    write_registry(cfab_dir, [demo_entry(), other])
    before = json.dumps(read_registry(cfab_dir)["projects"][1], sort_keys=True)
    st.store.change_entry(cfab_dir, "demo", lambda e: e.update(status="in_progress"))
    after = read_registry(cfab_dir)["projects"]
    assert after[0]["status"] == "in_progress"
    assert json.dumps(after[1], sort_keys=True) == before


def test_R3_T9_changing_an_entry_keeps_unknown_keys_and_sets_updated_at(st, cfab_dir):
    write_registry(cfab_dir, [demo_entry(x_custom={"k": 1})])
    st.store.change_entry(cfab_dir, "demo", lambda e: e.update(status="failed"))
    entry = read_registry(cfab_dir)["projects"][0]
    assert entry["x_custom"] == {"k": 1}
    assert entry["updated_at"] > "2026-01-01T00:00:00Z"


def test_R3_T10_registry_read_for_a_change_holds_the_registry_lock(st, cfab_dir, monkeypatch):
    write_registry(cfab_dir, [demo_entry()])
    real = st.store._read_registry_text
    attempts: list[bool] = []

    def probing(path):
        with open(cfab_dir / "knowledge" / "projects.json.lock", "w") as fh:
            try:
                fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
                attempts.append(True)
            except OSError:
                attempts.append(False)
        return real(path)

    monkeypatch.setattr(st.store, "_read_registry_text", probing)
    st.store.change_entry(cfab_dir, "demo", lambda e: e.update(status="failed"))
    assert attempts and attempts[0] is False


def orient_state():
    return {
        "version": 1,
        "baseline_commit": SHA,
        "started_at": "2026-01-01T00:00:00Z",
        "orientation": "Demo orientation tok-orient-1",
        "orientation_set_at": "2026-01-01T00:00:00Z",
    }


def test_R3_T11_run_state_round_trips(st, cfab_dir):
    write_registry(cfab_dir, [demo_entry()])
    st.store.write_run_state(cfab_dir, "demo", orient_state())
    assert st.store.read_run_state(cfab_dir, "demo") == orient_state()


def test_R3_T12_removed_or_absent_run_state_reads_as_none(st, cfab_dir):
    write_registry(cfab_dir, [demo_entry()])
    st.store.write_run_state(cfab_dir, "demo", orient_state())
    st.store.remove_run_state(cfab_dir, "demo")
    assert st.store.read_run_state(cfab_dir, "demo") is None
    assert st.store.read_run_state(cfab_dir, "sample-lib") is None


def test_R3_T13_unparseable_run_state_is_run_state_unreadable(st, cfab_dir):
    from cfab_cli.validation.errors import PreconditionError

    path = cfab_dir / "knowledge" / "projects" / "demo" / "index-run.json"
    path.parent.mkdir(parents=True)
    path.write_text("{oops")
    with pytest.raises(PreconditionError) as info:
        st.store.read_run_state(cfab_dir, "demo")
    assert info.value.code == "PRECONDITION_ERROR"
    assert info.value.details["reason"] == "run_state_unreadable"


def test_R3_T14_run_state_file_holds_no_path(st, cfab_dir, tmp_path):
    project = tmp_path / "account-home" / "demo"
    project.mkdir()
    write_registry(cfab_dir, [demo_entry()])
    st.store.write_run_state(cfab_dir, "demo", orient_state())
    text = (cfab_dir / "knowledge" / "projects" / "demo" / "index-run.json").read_text()
    for path in (str(tmp_path), str(tmp_path / "account-home"), str(project)):
        assert path not in text


def test_R3_T15_rebuild_gives_the_run_state_no_search_row(st, cfab_dir):
    write_registry(cfab_dir, [demo_entry()])
    st.store.write_run_state(cfab_dir, "demo", orient_state())
    result = invoke(cfab_dir, ["rebuild", "--fts-only"])
    assert result.exit_code == 0, result.output
    assert search_hits(cfab_dir, "tok-orient-1") == []


def test_R3_T16_run_state_is_not_on_the_export_allow_list(cfab_dir):
    from cfab_cli.engine import bundle

    assert bundle.is_allow_listed("index-run.json") is False


def test_R3_T16_import_never_carries_the_local_run_state_into_a_replaced_project(tmp_path):
    from cfab_cli.engine import tree_swap

    target, stage = tmp_path / "target", tmp_path / "stage"
    target.mkdir()
    stage.mkdir()
    (target / "index-run.json").write_text('{"baseline_commit": "c2"}')
    (target / "test-config.json").write_text('{"version": 1}')
    tree_swap._copy_preserved(target, stage)
    assert not (stage / "index-run.json").exists()
    assert (stage / "test-config.json").is_file()


def test_R3_T17_unknown_id_is_project_not_registered(st, cfab_dir):
    from cfab_cli.validation.errors import PreconditionError

    write_registry(cfab_dir, [demo_entry()])
    with pytest.raises(PreconditionError) as info:
        st.store.require_entry(cfab_dir, "ghost")
    assert info.value.code == "PRECONDITION_ERROR"
    assert info.value.details["reason"] == "project_not_registered"
    assert info.value.details["available_projects"] == ["demo"]


def test_R3_T18_unknown_id_leaves_no_directory_or_lock(st, cfab_dir):
    from cfab_cli.validation.errors import PreconditionError

    write_registry(cfab_dir, [demo_entry()])
    with pytest.raises(PreconditionError):
        with st.store.locked_project(cfab_dir, "ghost"):
            pass
    assert not (cfab_dir / "knowledge" / "projects" / "ghost").exists()
    assert not [p for p in cfab_dir.rglob("*.lock") if "ghost" in str(p)]


def test_R3_T19_unresolved_project_names_both_config_commands(st, cfab_dir):
    from cfab_cli.validation.errors import PreconditionError

    with pytest.raises(PreconditionError) as info:
        st.store.resolve_project_dir(demo_entry())
    assert info.value.details["reason"] == "project_unresolved"
    assert "cfab config project-roots add" in info.value.message
    assert "cfab config override set" in info.value.message


@pytest.mark.parametrize("text", ["database is locked", "database is busy"])
def test_R3_T20_locked_or_busy_database_maps_to_lock_timeout(st, text):
    from cfab_cli import error_mapping

    mapped = st.store.map_db_error(sqlite3.OperationalError(text))
    assert isinstance(mapped, st.transaction.LockTimeoutError)
    code, _, _, exit_code = error_mapping.classify(mapped)
    assert (code, exit_code) == ("LOCK_TIMEOUT", 4)


def test_R3_T21_other_database_errors_are_not_mapped(st):
    original = sqlite3.OperationalError("no such table: docs")
    mapped = st.store.map_db_error(original)
    assert mapped is original
    assert not isinstance(mapped, st.transaction.LockTimeoutError)


def check(st, entry, run_state):
    from cfab_cli.validation.errors import PreconditionError

    try:
        st.store.check_exclude_list(entry, run_state)
    except PreconditionError as exc:
        return exc.details["reason"]
    return "pass"


def four_cases(st):
    state = orient_state()
    return [
        check(st, demo_entry(index_config={"exclude": ["gen-out"]}), state),
        check(st, demo_entry(index_config={"exclude": []}), state),
        check(st, demo_entry(), state),
        check(st, demo_entry(), None),
    ]


def test_R3_T22_run_state_with_stored_list_passes(st):
    assert check(st, demo_entry(index_config={"exclude": ["gen-out"]}), orient_state()) == "pass"


def test_R3_T23_run_state_with_empty_stored_list_passes(st):
    assert check(st, demo_entry(index_config={"exclude": []}), orient_state()) == "pass"


def test_R3_T24_run_state_without_stored_list_is_exclude_list_missing(st):
    from cfab_cli.validation.errors import PreconditionError

    with pytest.raises(PreconditionError) as info:
        st.store.check_exclude_list(demo_entry(), orient_state())
    assert info.value.code == "PRECONDITION_ERROR"
    assert info.value.details["reason"] == "exclude_list_missing"


def test_R3_T25_no_run_state_passes_whatever_the_entry_holds(st):
    assert check(st, demo_entry(), None) == "pass"
    assert check(st, demo_entry(index_config={"exclude": ["gen-out"]}), None) == "pass"


def test_R3_T26_machine_list_changes_none_of_the_results(st, tmp_path):
    write_machine_config(tmp_path, index_excludes=["scratch-notes"])
    assert four_cases(st) == ["pass", "pass", "exclude_list_missing", "pass"]


def test_R3_T27_no_config_file_gives_none(st):
    cfg = st.local_config.load()
    assert cfg.index_excludes is None
    assert cfg.warnings == []


def test_R3_T28_file_without_the_key_gives_none(st, tmp_path):
    write_machine_config(tmp_path)
    assert st.local_config.load().index_excludes is None


def test_R3_T29_file_with_the_key_gives_the_list(st, tmp_path):
    write_machine_config(tmp_path, index_excludes=["scratch-notes", "gen-out"])
    cfg = st.local_config.load()
    assert cfg.index_excludes == ["scratch-notes", "gen-out"]
    assert cfg.warnings == []


def test_R3_T30_empty_list_is_kept(st, tmp_path):
    write_machine_config(tmp_path, index_excludes=[])
    assert st.local_config.load().index_excludes == []


def test_R3_T31_hand_written_list_comes_back_normalised(st, tmp_path):
    write_machine_config(tmp_path, index_excludes=[" /scratch-notes/ ", "gen-out", "scratch-notes"])
    assert st.local_config.load().index_excludes == ["scratch-notes", "gen-out"]


def test_R3_T32_loading_does_not_rewrite_the_file(st, tmp_path):
    path = write_machine_config(tmp_path, index_excludes=[" /scratch-notes/ ", "gen-out", "scratch-notes"])
    before = path.read_bytes()
    st.local_config.load()
    assert path.read_bytes() == before


def test_R3_T33_string_key_warns_once_and_keeps_other_fields(st, tmp_path):
    root = tmp_path / "roots"
    root.mkdir()
    write_machine_config(tmp_path, roots=[str(root)], index_excludes="gen-out")
    cfg = st.local_config.load()
    assert cfg.index_excludes is None
    assert len(cfg.warnings) == 1
    assert cfg.project_roots == [str(root)]


def test_R3_T34_list_with_non_string_warns_once(st, tmp_path):
    write_machine_config(tmp_path, index_excludes=["gen-out", 7])
    cfg = st.local_config.load()
    assert cfg.index_excludes is None
    assert len(cfg.warnings) == 1


def test_R3_T35_list_with_invalid_pattern_warns_once(st, tmp_path):
    write_machine_config(tmp_path, index_excludes=["a/../b"])
    cfg = st.local_config.load()
    assert cfg.index_excludes is None
    assert len(cfg.warnings) == 1


def test_R3_T36_config_without_a_list_saves_three_keys(st, tmp_path):
    root = tmp_path / "roots"
    root.mkdir()
    path = st.local_config.save(st.local_config.LocalConfig(project_roots=[str(root)], overrides={}))
    data = json.loads(path.read_text())
    assert set(data) == {"version", "project_roots", "overrides"}
    assert data["version"] == 1


def test_R3_T37_config_with_a_list_round_trips(st):
    path = st.local_config.save(st.local_config.LocalConfig(index_excludes=["gen-out", "src/tools"]))
    assert json.loads(path.read_text())["index_excludes"] == ["gen-out", "src/tools"]
    assert st.local_config.load().index_excludes == ["gen-out", "src/tools"]


def test_R3_T38_editing_roots_keeps_the_list(st, cfab_dir, tmp_path):
    write_machine_config(tmp_path, index_excludes=["gen-out"])
    root = tmp_path / "roots"
    root.mkdir()
    result = invoke(cfab_dir, ["config", "project-roots", "add", str(root)])
    assert result.exit_code == 0, result.output
    data = json.loads(machine_config_file(tmp_path).read_text())
    assert data["index_excludes"] == ["gen-out"]
    assert data["project_roots"] == [str(root)]


def test_R3_T39_editing_overrides_keeps_the_list(st, cfab_dir, tmp_path):
    write_machine_config(tmp_path, index_excludes=["gen-out"])
    write_registry(cfab_dir, [demo_entry()])
    target = tmp_path / "elsewhere"
    target.mkdir()
    result = invoke(cfab_dir, ["config", "override", "set", "demo", str(target)])
    assert result.exit_code == 0, result.output
    data = json.loads(machine_config_file(tmp_path).read_text())
    assert data["index_excludes"] == ["gen-out"]
    assert data["overrides"] == {"demo": str(target)}


def test_R3_T40_effective_machine_list_without_a_list_is_the_starter(st):
    cfg = st.local_config.LocalConfig()
    assert st.local_config.effective_index_excludes(cfg) == (STARTER, "starter")


def test_R3_T41_effective_machine_list_is_the_users_also_when_empty(st):
    lc = st.local_config
    assert lc.effective_index_excludes(lc.LocalConfig(index_excludes=["gen-out"])) == (["gen-out"], "machine")
    assert lc.effective_index_excludes(lc.LocalConfig(index_excludes=[])) == ([], "machine")


def test_R3_T42_effective_configuration_with_stored_list_and_limits(st):
    entry = demo_entry(index_config={"exclude": ["gen-out"], "unit_max_dirs": 5})
    cfg = st.store.effective_config(entry, ["scratch-notes"])
    assert (cfg.exclude, cfg.exclude_source, cfg.max_dirs, cfg.max_files) == (["gen-out"], "project", 5, 80)


def test_R3_T43_effective_configuration_without_index_config(st):
    cfg = st.store.effective_config(demo_entry(), None)
    assert (cfg.exclude, cfg.exclude_source, cfg.max_dirs, cfg.max_files) == (STARTER, "starter", 12, 80)


def test_R3_T44_copy_refuses_a_config_with_warnings(st, tmp_path):
    from cfab_cli.validation.errors import ValidationError

    write_machine_config(tmp_path, project_roots=5)
    with pytest.raises(ValidationError) as info:
        st.store.machine_list_for_copy()
    assert info.value.code == "VALIDATION_ERROR"


def test_R3_T45_view_falls_back_to_the_starter_and_hands_on_the_warning(st, tmp_path):
    write_machine_config(tmp_path, project_roots=5)
    machine_list, warnings = st.store.machine_list_for_view()
    cfg = st.store.effective_config(demo_entry(), machine_list)
    assert (cfg.exclude, cfg.exclude_source) == (STARTER, "starter")
    assert len(warnings) == 1


def test_R3_T46_local_config_imports_only_the_normaliser_module_and_no_click():
    source = (Path(__file__).resolve().parents[1] / "cfab_cli" / "local_config.py").read_text()
    imports = [line.strip() for line in source.splitlines() if line.strip().startswith(("import ", "from "))]
    engine_imports = [line for line in imports if "index_engine" in line]
    assert engine_imports
    assert all(line.startswith("from .index_engine.exclusions import") for line in engine_imports)
    for line in imports:
        module = line.split()[1]
        assert not module.lstrip(".").startswith(("click", "rich", "mcp", "cfab_mcp"))
