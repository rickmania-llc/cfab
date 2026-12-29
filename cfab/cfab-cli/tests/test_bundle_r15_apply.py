"""import apply: mode flags, decisions, the project phase, statuses and partial failure."""

from __future__ import annotations

import errno
import json
from pathlib import Path

import pytest

from tests.bundle_support import (  # noqa: F401
    apply, build_keyword_index, clean_bundle_env, envelope, export_bundle, invoke, post_cascade, preview,
    project_dir, put_text, read_zip, search_hits, seed_epics, seed_store, set_lock_timeout, tamper, tree_bytes,
    write_local_config, zip_manifest,
)

OLD, NEW = "2026-04-01T00:00:00Z", "2026-06-01T00:00:00Z"
MID = "2026-05-01T00:00:00Z"


@pytest.fixture
def source(tmp_path: Path) -> Path:
    root = tmp_path / "source"
    root.mkdir()
    return root


def _bundle(source, tmp_path, projects, planning=False, name="b.zip"):
    return export_bundle(source, tmp_path / name, projects, planning=planning)


def _older_alpha(source, cfab_dir, tmp_path, planning=False):
    seed_store(source, {"alpha": {"indexed_at": OLD, "overview": "incoming alpha\n"}})
    seed_store(cfab_dir, {"alpha": {"indexed_at": MID, "overview": "local alpha\n"}})
    if planning:
        seed_epics(source, [{"slug": "e1", "name": "E1", "status": "active", "updated_at": NEW}])
    return _bundle(source, tmp_path, ["alpha"], planning=planning)


def _assert_rejected(result, cfab_dir, before, code="VALIDATION_ERROR"):
    assert result.exit_code == 1, result.stdout
    assert envelope(result)["error"]["code"] == code
    assert tree_bytes(cfab_dir) == before


@pytest.fixture
def plain(source, cfab_dir, tmp_path):
    bundle_path = _older_alpha(source, cfab_dir, tmp_path)
    return bundle_path, tree_bytes(cfab_dir)


def test_R18_T1_fr15_no_mode_flag_is_validation_error(cfab_dir, plain):
    bundle_path, before = plain
    _assert_rejected(apply(cfab_dir, bundle_path), cfab_dir, before)


def test_R18_T2_fr15_two_apply_flags_are_validation_error(cfab_dir, plain):
    bundle_path, before = plain
    _assert_rejected(apply(cfab_dir, bundle_path, "--replace-newer", "--replace-all"), cfab_dir, before)


@pytest.mark.parametrize("flags", [["--preview", "--replace-all"], ["--dry-run", "--decisions", "{}"]])
def test_R18_T3_fr15_preview_with_apply_flag_is_validation_error(cfab_dir, plain, flags):
    bundle_path, before = plain
    _assert_rejected(apply(cfab_dir, bundle_path, *flags), cfab_dir, before)


def _bundle_tree(bundle_path, project_id="alpha"):
    prefix = f"projects/{project_id}/knowledge/"
    return {n[len(prefix):]: d for n, d in read_zip(bundle_path).items() if n.startswith(prefix)}


def test_R18_T4_fr15_inline_decisions_are_applied(cfab_dir, plain):
    bundle_path, _ = plain
    result = apply(cfab_dir, bundle_path, "--decisions", '{"projects": {"alpha": "replace"}}')
    assert result.exit_code == 0, result.stdout
    assert post_cascade(result)["statuses"]["alpha"] == "replaced"
    assert tree_bytes(project_dir(cfab_dir, "alpha")) == _bundle_tree(bundle_path)


def test_R18_T5_fr15_decisions_from_stdin(cfab_dir, plain):
    bundle_path, _ = plain
    result = apply(cfab_dir, bundle_path, "--decisions", "-", stdin='{"projects": {"alpha": "replace"}}')
    assert result.exit_code == 0, result.stdout
    assert post_cascade(result)["statuses"]["alpha"] == "replaced"


def test_R18_T6_fr15_unknown_project_decision_is_validation_error(cfab_dir, plain):
    bundle_path, before = plain
    result = apply(cfab_dir, bundle_path, "--decisions", '{"projects": {"ghost": "replace"}}')
    _assert_rejected(result, cfab_dir, before)
    assert "ghost" in envelope(result)["error"]["message"]


def test_R18_T7_fr15_unknown_integration_decision_is_validation_error(cfab_dir, plain):
    bundle_path, before = plain
    _assert_rejected(apply(cfab_dir, bundle_path, "--decisions", '{"integrations": {"ghost-int": "skip"}}'),
                     cfab_dir, before)


def test_R18_T8_fr15_bad_decision_value_is_validation_error(cfab_dir, plain):
    bundle_path, before = plain
    _assert_rejected(apply(cfab_dir, bundle_path, "--decisions", '{"projects": {"alpha": "merge"}}'),
                     cfab_dir, before)


def test_R18_T9_fr15_planning_replace_without_planning_is_validation_error(cfab_dir, plain):
    bundle_path, before = plain
    _assert_rejected(apply(cfab_dir, bundle_path, "--decisions", '{"planning": "replace"}'), cfab_dir, before)


@pytest.mark.parametrize("value,stdin", [("{", None), ("[]", None), ('"replace"', None), ("-", "")])
def test_R18_T10_fr15_malformed_decisions_are_validation_error(cfab_dir, plain, value, stdin):
    bundle_path, before = plain
    _assert_rejected(apply(cfab_dir, bundle_path, "--decisions", value, stdin=stdin), cfab_dir, before)


def test_R18_T11_fr15_unspecified_items_take_defaults_and_planning_skips(source, cfab_dir, tmp_path):
    seed_store(source, {"alpha": {"indexed_at": OLD, "overview": "in\n"}, "beta": {}})
    seed_epics(source, [{"slug": "e1", "name": "E1", "status": "active", "updated_at": NEW}])
    seed_store(cfab_dir, {"alpha": {"indexed_at": MID, "overview": "local\n"}})
    seed_epics(cfab_dir, [{"slug": "mine", "name": "Mine", "status": "active", "updated_at": MID}])
    bundle_path = _bundle(source, tmp_path, ["alpha", "beta"], planning=True)
    planning_before = tree_bytes(cfab_dir / "planning")
    cascade = post_cascade(apply(cfab_dir, bundle_path, "--decisions", "{}"))
    assert cascade["statuses"] == {"alpha": "skipped", "beta": "added"}
    assert cascade["planning"] == "skipped"
    assert tree_bytes(cfab_dir / "planning") == planning_before


def _four(source, cfab_dir, tmp_path, alpha, beta, gamma, delta):
    seed_store(source, {
        "alpha": {"indexed_at": alpha[0], "overview": "a in\n"},
        "beta": {"indexed_at": beta[0], "overview": "b in\n", **beta[2]},
        "gamma": {"indexed_at": gamma[0], "overview": "g in\n", **gamma[2]},
        "delta": {"indexed_at": NEW, "overview": "same\n"},
    })
    local = {"alpha": {"indexed_at": alpha[1], "overview": "a local\n"},
             "gamma": {"indexed_at": gamma[1], "overview": "g local\n", **gamma[3]},
             "delta": {"indexed_at": MID, "overview": "same\n"}}
    if beta[1] is not None:
        local["beta"] = {"indexed_at": beta[1], "overview": "b local\n", **beta[3]}
    seed_store(cfab_dir, local)
    return _bundle(source, tmp_path, ["alpha", "beta", "gamma", "delta"])


def test_R18_T12_fr15_replace_newer_applies_every_default(source, cfab_dir, tmp_path):
    bundle_path = _four(source, cfab_dir, tmp_path, (NEW, MID), (NEW, None, {}, {}), (OLD, MID, {}, {}), None)
    assert post_cascade(apply(cfab_dir, bundle_path, "--replace-newer"))["statuses"] == {
        "alpha": "replaced", "beta": "added", "gamma": "skipped", "delta": "unchanged",
    }


def test_R18_T13_fr15_replace_all_replaces_older_diverged_and_mismatched(source, cfab_dir, tmp_path):
    bundle_path = _four(source, cfab_dir, tmp_path, (OLD, MID), (MID, MID, {}, {}),
                        (NEW, MID, {"git_remote": "git@x:a/g.git"}, {"git_remote": "git@x:b/g.git"}), None)
    assert post_cascade(apply(cfab_dir, bundle_path, "--replace-all"))["statuses"] == {
        "alpha": "replaced", "beta": "replaced", "gamma": "replaced", "delta": "unchanged",
    }


def test_R18_T14_fr15_identical_is_unchanged_under_explicit_replace(source, cfab_dir, tmp_path):
    seed_store(source, {"alpha": {"overview": "same\n"}})
    seed_store(cfab_dir, {"alpha": {"overview": "same\n"}})
    bundle_path = _bundle(source, tmp_path, ["alpha"])
    cascade = post_cascade(apply(cfab_dir, bundle_path, "--decisions", '{"projects": {"alpha": "replace"}}'))
    assert cascade["statuses"]["alpha"] == "unchanged"


def test_R18_T15_fr15_registry_entry_equals_incoming_portable_entry(source, cfab_dir, tmp_path):
    seed_store(source, {"alpha": {"indexed_at": NEW, "display_name": "Alpha", "branch": "main"}})
    seed_store(cfab_dir, {"alpha": {"indexed_at": OLD, "overview": "old\n"}})
    bundle_path = _bundle(source, tmp_path, ["alpha"])
    incoming = json.loads(read_zip(bundle_path)["projects/alpha/project.json"])
    assert post_cascade(apply(cfab_dir, bundle_path, "--replace-newer"))["statuses"]["alpha"] == "replaced"
    registry = json.loads((cfab_dir / "knowledge" / "projects.json").read_text())["projects"]
    assert next(p for p in registry if p["id"] == "alpha") == incoming


def test_R18_T16_fr2_recipient_hash_equals_manifest_and_preview_is_identical(source, cfab_dir, tmp_path):
    from cfab_cli.engine import bundle

    seed_store(source, {"alpha": {"indexed_at": NEW}})
    put_text(project_dir(source, "alpha") / "code-map" / "index.md", "# map\n")
    seed_store(cfab_dir, {})
    bundle_path = _bundle(source, tmp_path, ["alpha"])
    manifest_hash = zip_manifest(bundle_path)["projects"][0]["content_hash"]
    assert apply(cfab_dir, bundle_path, "--replace-newer").exit_code == 0
    assert bundle.project_hash(project_dir(cfab_dir, "alpha")) == manifest_hash
    rows = envelope(preview(cfab_dir, bundle_path))["data"]["projects"]
    assert rows[0]["class"] == "identical"


def test_R18_T17_fr15_files_touched_names_roots_not_files(source, cfab_dir, tmp_path):
    seed_store(source, {"alpha": {"indexed_at": NEW}})
    put_text(project_dir(source, "alpha") / "code-map" / "index.md", "# map\n")
    seed_store(cfab_dir, {})
    touched = post_cascade(apply(cfab_dir, _bundle(source, tmp_path, ["alpha"]), "--replace-newer"))["files_touched"]
    assert any(t.endswith("knowledge/projects/alpha") for t in touched)
    assert any(t.endswith("knowledge/projects.json") for t in touched)
    assert not [t for t in touched if t.endswith(("overview.md", "code-map/index.md"))]


def test_R18_T18_fr15_unresolved_locally_lists_projects_without_a_folder(source, cfab_dir, tmp_path):
    roots = tmp_path / "roots"
    (roots / "alpha-repo").mkdir(parents=True)
    write_local_config(tmp_path, [str(roots)])
    seed_store(source, {"alpha": {}, "gamma": {}})
    seed_store(cfab_dir, {})
    cascade = post_cascade(apply(cfab_dir, _bundle(source, tmp_path, ["alpha", "gamma"]), "--replace-newer"))
    assert cascade["unresolved_locally"] == ["gamma"]


def test_R18_T19_fr15_embeddings_dirty_counts_upserts_and_deletes(source, cfab_dir, tmp_path):
    seed_store(source, {"alpha": {"indexed_at": NEW, "overview": "changed\n"}})
    put_text(project_dir(source, "alpha") / "systems" / "new.md", "# new\n")
    put_text(project_dir(source, "alpha") / "code-map" / "index.md", "# map\n")
    seed_store(cfab_dir, {"alpha": {"indexed_at": OLD, "overview": "original\n"}})
    put_text(project_dir(cfab_dir, "alpha") / "systems" / "old.md", "# old\n")
    cascade = post_cascade(apply(cfab_dir, _bundle(source, tmp_path, ["alpha"]), "--replace-newer"))
    assert cascade["embeddings_dirty"] == 4
    assert "cfab rebuild" in cascade["hint"]


def test_R18_T20_fr15_no_knowledge_written_reports_zero_dirty(source, cfab_dir, tmp_path):
    bundle_path = _older_alpha(source, cfab_dir, tmp_path)
    cascade = post_cascade(apply(cfab_dir, bundle_path, "--replace-newer"))
    assert cascade["embeddings_dirty"] == 0
    assert "cfab rebuild" not in (cascade["hint"] or "")


def _three_new(source, cfab_dir, tmp_path, monkeypatch):
    from cfab_cli.engine import tree_swap

    seed_store(source, {"a": {}, "b": {}, "c": {}})
    seed_store(cfab_dir, {})
    bundle_path = _bundle(source, tmp_path, ["a", "b", "c"])
    real = tree_swap.replace_tree

    def failing(cfab_dir_, kind, target_rel, extract, registry_entry=None, **kwargs):
        if target_rel.endswith("/b"):
            def broken(stage):
                extract(stage)
                raise RuntimeError("boom")

            return real(cfab_dir_, kind, target_rel, broken, registry_entry, **kwargs)
        return real(cfab_dir_, kind, target_rel, extract, registry_entry, **kwargs)

    monkeypatch.setattr(tree_swap, "replace_tree", failing)
    return bundle_path, apply(cfab_dir, bundle_path, "--replace-newer")


def test_R18_T21_fr15_second_of_three_failing_is_partial_failure(source, cfab_dir, tmp_path, monkeypatch):
    _, result = _three_new(source, cfab_dir, tmp_path, monkeypatch)
    assert result.exit_code != 0
    details = envelope(result)["error"]["details"]
    assert details["committed"] == {"projects": ["a"], "integrations": [], "planning": False, "backlogs": False}
    assert details["failed"]["kind"] == "project" and details["failed"]["id"] == "b"
    assert "boom" in details["failed"]["message"]
    assert details["not_applied"] == {"projects": ["c"], "integrations": [], "planning": False, "backlogs": False}


def test_R18_T22_fr15_partial_failure_leaves_no_half_tree(source, cfab_dir, tmp_path, monkeypatch):
    bundle_path, _ = _three_new(source, cfab_dir, tmp_path, monkeypatch)
    assert tree_bytes(project_dir(cfab_dir, "a")) == _bundle_tree(bundle_path, "a")
    registry = {p["id"] for p in json.loads((cfab_dir / "knowledge" / "projects.json").read_text())["projects"]}
    assert "a" in registry and not {"b", "c"} & registry
    assert not project_dir(cfab_dir, "b").exists() and not project_dir(cfab_dir, "c").exists()
    records = cfab_dir / ".import-staging" / "records"
    assert not records.exists() or not list(records.glob("*.json"))


def test_R18_T23_fr15_exclusive_gate_is_held_for_the_whole_apply(source, cfab_dir, tmp_path, monkeypatch):
    from cfab_cli.engine import store_gate, tree_swap
    from cfab_cli.engine.transaction import LockTimeoutError

    bundle_path = _older_alpha(source, cfab_dir, tmp_path)
    outcomes = []

    def probe(name):
        if name == "new-moved":
            try:
                store_gate.acquire_shared(cfab_dir, timeout=0).release()
                outcomes.append("acquired")
            except LockTimeoutError as exc:
                outcomes.append(exc)

    monkeypatch.setattr(tree_swap, "_checkpoint", probe)
    result = apply(cfab_dir, bundle_path, "--replace-all")
    assert result.exit_code == 0, result.stdout
    assert len(outcomes) == 1 and isinstance(outcomes[0], LockTimeoutError)


def test_R18_T24_fr14_leftover_staging_is_removed_by_the_next_apply(source, cfab_dir, tmp_path):
    seed_store(source, {"alpha": {"indexed_at": NEW}})
    seed_store(cfab_dir, {})
    put_text(cfab_dir / ".import-staging" / "old-swap" / "new" / "x.md", "left\n")
    assert apply(cfab_dir, _bundle(source, tmp_path, ["alpha"]), "--replace-newer").exit_code == 0
    assert not (cfab_dir / ".import-staging" / "old-swap").exists()
    assert not (cfab_dir / ".import-staging").exists()


def test_R18_T25_fr15_apply_refuses_without_directory_locks(cfab_dir, plain, monkeypatch):
    from cfab_cli.engine import store_gate

    bundle_path, before = plain

    class _NoDirLocks:
        LOCK_SH, LOCK_EX, LOCK_NB, LOCK_UN = (store_gate.fcntl.LOCK_SH, store_gate.fcntl.LOCK_EX,
                                              store_gate.fcntl.LOCK_NB, store_gate.fcntl.LOCK_UN)

        @staticmethod
        def flock(fd, op):
            raise OSError(errno.ENOLCK, "No locks available")

    monkeypatch.setattr(store_gate, "fcntl", _NoDirLocks)
    _assert_rejected(apply(cfab_dir, bundle_path, "--replace-all"), cfab_dir, before, "PRECONDITION_ERROR")


def test_R18_T26_fr15_apply_times_out_behind_shared_holder(cfab_dir, plain, monkeypatch):
    from cfab_cli.engine import store_gate

    bundle_path, before = plain
    set_lock_timeout(monkeypatch, 0.3)
    holder = store_gate.acquire_shared(cfab_dir)
    try:
        result = apply(cfab_dir, bundle_path, "--replace-all")
    finally:
        holder.release()
    assert result.exit_code == 4 and envelope(result)["error"]["code"] == "LOCK_TIMEOUT"
    assert tree_bytes(cfab_dir) == before


def test_R18_T27_fr15_tampered_bundle_is_rejected_on_apply(cfab_dir, plain, tmp_path):
    bundle_path, before = plain
    name = "projects/alpha/knowledge/overview.md"
    data = bytearray(read_zip(bundle_path)[name])
    data[0] ^= 1
    bad = tamper(bundle_path, tmp_path / "bad.zip", replace={name: bytes(data)})
    _assert_rejected(apply(cfab_dir, bad, "--replace-all"), cfab_dir, before)


def test_R18_T28_fr15_applying_twice_changes_nothing(source, cfab_dir, tmp_path):
    seed_store(source, {"alpha": {"indexed_at": NEW}, "beta": {}})
    seed_store(cfab_dir, {"alpha": {"indexed_at": OLD, "overview": "old\n"}})
    bundle_path = _bundle(source, tmp_path, ["alpha", "beta"])
    assert apply(cfab_dir, bundle_path, "--replace-newer").exit_code == 0
    before = tree_bytes(cfab_dir / "knowledge" / "projects")
    cascade = post_cascade(apply(cfab_dir, bundle_path, "--replace-newer"))
    assert set(cascade["statuses"].values()) == {"unchanged"}
    assert tree_bytes(cfab_dir / "knowledge" / "projects") == before


def test_R18_T29_fr15_apply_bumps_store_manifest(source, cfab_dir, tmp_path):
    from cfab_cli import manifest

    seed_store(source, {"alpha": {"indexed_at": NEW}})
    seed_store(cfab_dir, {"alpha": {"indexed_at": OLD, "overview": "old\n"}})
    bundle_path = _bundle(source, tmp_path, ["alpha"])
    generation = (manifest.read_manifest(cfab_dir) or {}).get("generation", 0)
    assert apply(cfab_dir, bundle_path, "--replace-newer").exit_code == 0
    assert manifest.read_manifest(cfab_dir)["generation"] > generation


def test_R18_T30_fr15_replace_newer_end_to_end(source, cfab_dir, tmp_path):
    seed_store(source, {"alpha": {"indexed_at": NEW, "overview": "quokka overview\n"}, "beta": {"overview": "same\n"}})
    seed_store(cfab_dir, {"alpha": {"indexed_at": OLD, "overview": "local overview\n"}, "beta": {"overview": "same\n"}})
    alpha = project_dir(cfab_dir, "alpha")
    put_text(alpha / "systems" / "old.md", "aardvark\n")
    put_text(alpha / "systems" / "CANDIDATES.json", '{"candidates": ["x"]}\n')
    candidates = (alpha / "systems" / "CANDIDATES.json").read_bytes()
    build_keyword_index(cfab_dir)
    assert search_hits(cfab_dir, "aardvark")
    cascade = post_cascade(apply(cfab_dir, _bundle(source, tmp_path, ["alpha", "beta"]), "--replace-newer"))
    assert cascade["statuses"] == {"alpha": "replaced", "beta": "unchanged"}
    assert not (alpha / "systems" / "old.md").exists()
    assert (alpha / "systems" / "CANDIDATES.json").read_bytes() == candidates
    assert [h for h in search_hits(cfab_dir, "quokka") if h["project_id"] == "alpha"]
    assert search_hits(cfab_dir, "aardvark") == []


def _rewrite_project_json(bundle_path, dst, project_id, **fields):
    from tests.bundle_support import file_item

    name = f"projects/{project_id}/project.json"
    entry = {**json.loads(read_zip(bundle_path)[name]), **fields}
    data = (json.dumps(entry, indent=2) + "\n").encode()
    return tamper(bundle_path, dst, replace={name: data}, manifest=lambda m: m["files"].__setitem__(name, file_item(data)))


@pytest.mark.parametrize("stored", ["/opt/elsewhere/alpha-repo", "~/elsewhere/alpha-repo"])
def test_R18_T15_fr15_a_machine_path_in_project_json_is_reduced_to_its_folder(source, cfab_dir, tmp_path, stored):
    seed_store(source, {"alpha": {"indexed_at": NEW}})
    seed_store(cfab_dir, {})
    bundle_path = _rewrite_project_json(_bundle(source, tmp_path, ["alpha"]), tmp_path / "abs.zip", "alpha",
                                        path=stored)
    row = envelope(preview(cfab_dir, bundle_path))["data"]["projects"][0]
    assert row["local_resolution"]["path"] is None or "elsewhere" not in row["local_resolution"]["path"]
    assert apply(cfab_dir, bundle_path, "--replace-newer").exit_code == 0
    registry = json.loads((cfab_dir / "knowledge" / "projects.json").read_text())["projects"]
    assert next(p for p in registry if p["id"] == "alpha")["path"] == "alpha-repo"


def test_R18_T18_fr15_a_project_that_resolved_locally_keeps_resolving(source, cfab_dir, tmp_path):
    from cfab_cli import local_config

    roots = tmp_path / "roots"
    (roots / "alpha-local").mkdir(parents=True)
    write_local_config(tmp_path, [str(roots)])
    seed_store(source, {"alpha": {"indexed_at": NEW, "overview": "incoming\n"}})
    seed_store(cfab_dir, {"alpha": {"indexed_at": OLD}})
    registry_file = cfab_dir / "knowledge" / "projects.json"
    data = json.loads(registry_file.read_text())
    data["projects"][0]["path"] = "alpha-local"
    registry_file.write_text(json.dumps(data))
    cascade = post_cascade(apply(cfab_dir, _bundle(source, tmp_path, ["alpha"]), "--replace-newer"))
    assert cascade["statuses"]["alpha"] == "replaced"
    assert cascade["unresolved_locally"] == []
    assert local_config.load().overrides == {"alpha": str(roots / "alpha-local")}


def test_R18_T18_fr15_an_existing_override_is_never_replaced(source, cfab_dir, tmp_path):
    from cfab_cli import local_config

    pinned = tmp_path / "pinned"
    pinned.mkdir()
    write_local_config(tmp_path, [str(tmp_path / "roots")], overrides={"alpha": str(pinned)})
    seed_store(source, {"alpha": {"indexed_at": NEW, "overview": "incoming\n"}})
    seed_store(cfab_dir, {"alpha": {"indexed_at": OLD}})
    assert apply(cfab_dir, _bundle(source, tmp_path, ["alpha"]), "--replace-newer").exit_code == 0
    assert local_config.load().overrides == {"alpha": str(pinned)}


def test_R18_T15_fr15_apply_into_a_store_that_does_not_exist_yet_is_refused(source, tmp_path):
    seed_store(source, {"alpha": {"indexed_at": NEW}})
    bundle_path = _bundle(source, tmp_path, ["alpha"])
    fresh = tmp_path / "fresh-store"
    result = apply(fresh, bundle_path, "--replace-newer")
    assert result.exit_code == 1
    error = json.loads(result.stdout)["error"]
    assert error["code"] == "PRECONDITION_ERROR" and "cfab setup" in error["message"]
    assert not fresh.exists()


def test_R18_T15_fr15_apply_succeeds_into_a_store_that_setup_created(source, tmp_path, monkeypatch):
    from cfab_cli.setup import engine, payload

    seed_store(source, {"alpha": {"indexed_at": NEW}})
    bundle_path = _bundle(source, tmp_path, ["alpha"])
    fresh = tmp_path / "fresh-store"
    monkeypatch.setenv("CFAB_DIR", str(fresh))
    engine.apply(payload.locate(None), components=["store"])
    cascade = post_cascade(apply(fresh, bundle_path, "--replace-newer"))
    assert cascade["statuses"] == {"alpha": "added"}
    assert (project_dir(fresh, "alpha") / "overview.md").is_file()


@pytest.mark.parametrize("raw", [b"{not json", b'{"projects": {}}'])
def test_R18_T22_fr15_an_unreadable_registry_fails_the_apply_and_is_kept(source, cfab_dir, tmp_path, raw):
    seed_store(source, {"alpha": {"indexed_at": NEW}})
    bundle_path = _bundle(source, tmp_path, ["alpha"])
    from tests.bundle_support import MARKER, write_json_file

    write_json_file(cfab_dir / "knowledge" / ".path-migration.json", MARKER)
    registry = cfab_dir / "knowledge" / "projects.json"
    registry.write_bytes(raw)
    before = tree_bytes(cfab_dir)
    result = apply(cfab_dir, bundle_path, "--replace-newer")
    assert result.exit_code == 2, result.stdout
    assert envelope(result)["error"]["code"] == "IO_ERROR"
    assert tree_bytes(cfab_dir) == before


def test_R18_T21_fr15_a_failure_after_the_new_tree_is_in_reports_it_committed(source, cfab_dir, tmp_path,
                                                                               monkeypatch):
    import cfab_cli.search.write_through as write_through

    seed_store(source, {"a": {}, "b": {}})
    seed_store(cfab_dir, {})
    bundle_path = _bundle(source, tmp_path, ["a", "b"])

    def broken(*args, **kwargs):
        raise UnicodeDecodeError("utf-8", b"\xe9", 0, 1, "invalid continuation byte")

    monkeypatch.setattr(write_through, "derive_from_disk", broken)
    result = apply(cfab_dir, bundle_path, "--replace-newer")
    assert result.exit_code == 2, result.stdout
    details = envelope(result)["error"]["details"]
    assert details["committed"]["projects"] == ["a"]
    assert details["failed"]["id"] == "a"
    assert details["not_applied"]["projects"] == ["b"]
    assert (project_dir(cfab_dir, "a") / "overview.md").is_file()


def test_R18_T21_fr15_an_integration_committed_before_its_derive_failed_is_reported_committed(
        cfab_dir, tmp_path, monkeypatch):
    import cfab_cli.verbs.bundle_import as bundle_import
    from tests.bundle_support import make_bundle

    source = tmp_path / "isource"
    source.mkdir()
    bundle_path = make_bundle(source, tmp_path / "i.zip", with_integration=True, planning=False)
    real = bundle_import._commit_integrations

    def derive_fails(given, store, vb, ids):
        import cfab_cli.search.write_through as write_through

        monkeypatch.setattr(write_through, "derive_from_disk", lambda *a, **k: (_ for _ in ()).throw(OSError("db")))
        return real(given, store, vb, ids)

    monkeypatch.setattr(bundle_import, "_commit_integrations", derive_fails)
    result = apply(cfab_dir, bundle_path, "--replace-newer")
    details = envelope(result)["error"]["details"]
    assert details["committed"]["integrations"] == ["alpha-beta"]
    assert details["not_applied"]["integrations"] == []
    assert (cfab_dir / "knowledge" / "integrations" / "alpha-beta.md").is_file()


def test_R18_T22_fr15_a_branch_switch_mid_apply_keeps_the_swap_and_its_index_in_one_store(source, tmp_path,
                                                                                          monkeypatch):
    from cfab_cli.engine import tree_swap
    from cfab_cli.search import journal

    store_a, store_b = tmp_path / "branches" / "a", tmp_path / "branches" / "b"
    for store in (store_a, store_b):
        seed_store(store, {"alpha": {"indexed_at": OLD, "overview": "# old\n"}})
    link = tmp_path / "cfab-link"
    link.symlink_to(store_a, target_is_directory=True)
    seed_store(source, {"alpha": {"indexed_at": NEW, "overview": "# incoming\n"}})
    bundle_path = _bundle(source, tmp_path, ["alpha"])

    def switch(name):
        if name == "staged":
            link.unlink()
            link.symlink_to(store_b, target_is_directory=True)

    monkeypatch.setattr(tree_swap, "_checkpoint", switch)
    assert apply(link, bundle_path, "--replace-newer").exit_code == 0
    assert (project_dir(store_a, "alpha") / "overview.md").read_text() == "# incoming\n"
    assert (project_dir(store_b, "alpha") / "overview.md").read_text() == "# old\n"
    assert journal.list_pending(store_a) == [] and journal.list_pending(store_b) == []
    assert not (store_b / "knowledge.db").exists()


def test_R18_T16_fr2_a_re_export_after_import_carries_the_same_hash_and_previews_identical(source, cfab_dir,
                                                                                         tmp_path):
    seed_store(source, {"alpha": {"indexed_at": NEW}})
    put_text(project_dir(source, "alpha") / "code-map" / "index.md", "# map\n")
    seed_store(cfab_dir, {})
    first = _bundle(source, tmp_path, ["alpha"])
    assert apply(cfab_dir, first, "--replace-newer").exit_code == 0
    again = export_bundle(cfab_dir, tmp_path / "again.zip", ["alpha"])
    assert zip_manifest(again)["projects"][0]["content_hash"] == zip_manifest(first)["projects"][0]["content_hash"]
    rows = envelope(preview(source, again))["data"]["projects"]
    assert rows[0]["class"] == "identical"


def test_R18_T21_fr15_a_committed_swap_that_then_failed_still_keeps_the_project_resolving(source, cfab_dir, tmp_path,
                                                                                          monkeypatch):
    import cfab_cli.search.write_through as write_through
    from cfab_cli import local_config

    roots = tmp_path / "roots"
    (roots / "alpha-local").mkdir(parents=True)
    write_local_config(tmp_path, [str(roots)])
    seed_store(source, {"alpha": {"indexed_at": NEW, "overview": "incoming\n"}})
    seed_store(cfab_dir, {"alpha": {"indexed_at": OLD}})
    registry_file = cfab_dir / "knowledge" / "projects.json"
    data = json.loads(registry_file.read_text())
    data["projects"][0]["path"] = "alpha-local"
    registry_file.write_text(json.dumps(data))
    bundle_path = _bundle(source, tmp_path, ["alpha"])
    monkeypatch.setattr(write_through, "derive_from_disk", lambda *a, **k: (_ for _ in ()).throw(OSError("db")))
    result = apply(cfab_dir, bundle_path, "--replace-newer")
    assert envelope(result)["error"]["details"]["committed"]["projects"] == ["alpha"]
    assert local_config.load().overrides == {"alpha": str(roots / "alpha-local")}
