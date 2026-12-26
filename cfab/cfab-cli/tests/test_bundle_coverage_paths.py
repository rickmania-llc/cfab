"""Edge and error paths of the bundle modules that the contract scenarios do not reach."""

from __future__ import annotations

import errno
import json
import os
import zipfile
from pathlib import Path

import pytest

from tests.bundle_support import (  # noqa: F401
    apply, clean_bundle_env, envelope, export, export_bundle, invoke, make_bundle, manifest_dict, project_dir,
    put_text, read_zip, seed_crypto_store, seed_epics, seed_store, tamper, tree_bytes, write_json_file,
    write_registry, zip_items,
)


def _b():
    from cfab_cli.engine import bundle

    return bundle


def _validation_error():
    from cfab_cli.validation.errors import ValidationError

    return ValidationError


class _NoDirLocks:
    LOCK_SH, LOCK_EX, LOCK_NB, LOCK_UN = 1, 2, 4, 8

    @staticmethod
    def flock(fd, op):
        raise OSError(errno.ENOLCK, "No locks available")


def test_fr1_layout_rejects_truncated_project_and_odd_integration_names():
    assert _b().parse_entry_name("projects/alpha") is None
    assert _b().parse_entry_name("integrations/notes.txt") is None


def test_fr1_content_outside_the_three_allowed_lists_is_rejected():
    with pytest.raises(_validation_error()):
        _b().parse_manifest(manifest_dict(content=["planning", "knowledge"]))


def test_fr1_build_manifest_rejects_an_incomplete_project_item():
    with pytest.raises(_validation_error()):
        _b().build_manifest(projects=[{"id": "alpha"}], integrations=[], planning=None, files={})


def test_fr12_byte_budget_stops_a_read_past_the_cap(cfab_dir, tmp_path):
    path = make_bundle(cfab_dir, tmp_path / "v.zip")
    with zipfile.ZipFile(path) as zf, pytest.raises(_validation_error()) as info:
        _b().read_entry(zf, zf.getinfo("manifest.json"), _b()._ByteBudget(10))
    assert info.value.details["rule"] == "byte_cap"


@pytest.fixture
def valid(cfab_dir, tmp_path) -> Path:
    return make_bundle(cfab_dir, tmp_path / "valid.zip", with_integration=True)


def _rule(path: Path) -> str:
    with pytest.raises(_validation_error()) as info:
        _b().open_bundle(path)
    return info.value.details["rule"]


def test_fr12_manifest_that_is_not_json_is_rejected(valid, tmp_path):
    from tests.bundle_support import build_zip

    items = [(i.filename, b"{not json" if i.filename == "manifest.json" else d) for i, d in zip_items(valid)]
    build_zip(tmp_path / "bad.zip", items)
    assert _rule(tmp_path / "bad.zip") == "manifest_schema"


def test_fr12_entry_for_an_unlisted_project_is_rejected(valid, tmp_path):
    assert _rule(tamper(valid, tmp_path / "bad.zip", add=[("projects/ghost/knowledge/overview.md", b"x")])) == "layout"


def test_fr12_doc_for_an_unlisted_integration_is_rejected(valid, tmp_path):
    assert _rule(tamper(valid, tmp_path / "bad.zip", add=[("integrations/ghost.md", b"x")])) == "layout"


def test_fr12_planning_entries_without_planning_content_are_rejected(cfab_dir, tmp_path):
    knowledge_only = make_bundle(cfab_dir, tmp_path / "k.zip", planning=False)
    assert _rule(tamper(knowledge_only, tmp_path / "bad.zip", add=[("planning/epics.json", b"{}")])) == "content"


def test_fr12_project_without_project_json_is_rejected(valid, tmp_path):
    assert _rule(tamper(valid, tmp_path / "bad.zip", drop=["projects/alpha/project.json"],
                        manifest=lambda m: (m["files"].pop("projects/alpha/project.json"), None)[1])) == "layout"


def test_fr12_integrations_index_without_manifest_integrations_is_rejected(valid, tmp_path):
    assert _rule(tamper(valid, tmp_path / "bad.zip", drop=["integrations/alpha-beta.md"],
                        manifest=lambda m: (m["files"].pop("integrations/alpha-beta.md"),
                                            m.update(integrations=[])) and None)) == "layout"


def test_fr12_malformed_bundle_integrations_index_is_rejected(valid, tmp_path):
    assert _rule(tamper(valid, tmp_path / "bad.zip", replace={"integrations/index.json": b'{"x": 1}'},
                        manifest=lambda m: m["files"].__setitem__(
                            "integrations/index.json",
                            {"sha256": __import__("hashlib").sha256(b'{"x": 1}').hexdigest(), "size": 8}))) == "layout"


def test_fr12_entries_changed_after_validation_are_refused(valid, tmp_path):
    validated = _b().open_bundle(valid)
    data = bytearray(read_zip(valid)["projects/alpha/knowledge/overview.md"])
    data[0] ^= 1
    swapped = tamper(valid, tmp_path / "swapped.zip", replace={"projects/alpha/knowledge/overview.md": bytes(data)})
    os.replace(swapped, valid)
    with pytest.raises(_validation_error()):
        validated.read("projects/alpha/knowledge/overview.md")
    with pytest.raises(_validation_error()):
        validated.extract("projects/alpha/knowledge/", tmp_path / "stage")


def test_fr26_terminal_check_survives_a_missing_isatty(monkeypatch):
    import sys

    from cfab_cli.engine import bundle_crypto

    monkeypatch.setattr(sys, "stdin", object())
    assert bundle_crypto._stdin_is_terminal() is False


def test_fr27_decrypt_keeps_a_staging_directory_that_holds_other_files(cfab_dir, tmp_path, monkeypatch):
    source = tmp_path / "source"
    source.mkdir()
    seed_crypto_store(source)
    encrypted = tmp_path / "enc.zip"
    password = envelope(export(source, encrypted, "--projects", "alpha", "--encrypt"))["data"]["password"]
    (cfab_dir / "knowledge").mkdir()
    put_text(cfab_dir / ".import-staging" / "other" / "x", "x")
    monkeypatch.setenv("CFAB_BUNDLE_PASSWORD", password)
    assert invoke(cfab_dir, ["import", str(encrypted), "--preview"]).exit_code == 0
    assert (cfab_dir / ".import-staging" / "other" / "x").exists()
    assert not list((cfab_dir / ".import-staging").glob("decrypt-*.zip"))


def test_fr14_gate_handle_release_is_idempotent(cfab_dir, monkeypatch):
    from cfab_cli.engine import store_gate

    handle = store_gate.acquire_shared(cfab_dir)
    assert handle.held
    monkeypatch.setattr(store_gate, "fcntl", _NoDirLocks)
    handle.release()
    handle.release()
    assert not handle.held


def test_fr14_fsync_helpers_tolerate_failures(tmp_path, monkeypatch):
    from cfab_cli.engine import tree_swap

    tree_swap._fsync_dir(tmp_path / "missing")

    def failing(fd):
        raise OSError("no fsync")

    monkeypatch.setattr(tree_swap.os, "fsync", failing)
    tree_swap._fsync_dir(tmp_path)


def test_fr14_durable_write_removes_its_temp_file_on_failure(tmp_path, monkeypatch):
    from cfab_cli.engine import tree_swap

    def failing(src, dst):
        raise OSError("replace failed")

    monkeypatch.setattr(tree_swap.os, "replace", failing)
    with pytest.raises(OSError):
        tree_swap._write_durable(tmp_path / "records" / "r.json", b"{}")
    assert list((tmp_path / "records").iterdir()) == []


def test_fr14_rmtree_and_absence_checks_handle_files(tmp_path):
    from cfab_cli.engine import tree_swap

    target = put_text(tmp_path / "file.txt", "x")
    assert tree_swap._target_is_absent(target) is False
    tree_swap._rmtree(target)
    assert not target.exists()


def _swap_under_gate(store, extract, target="knowledge/projects/alpha", entry=None):
    from cfab_cli.engine import store_gate, tree_swap

    handle = store_gate.acquire_exclusive(store)
    try:
        return tree_swap.replace_tree(store, "project", target, extract, registry_entry=entry)
    finally:
        handle.release()


def test_fr14_incoming_file_wins_over_a_preserved_local_file(cfab_dir):
    write_registry(cfab_dir, [{"id": "alpha", "path": "alpha-repo"}])
    put_text(project_dir(cfab_dir, "alpha") / "DIFF.md", "local diff\n")
    _swap_under_gate(cfab_dir, lambda stage: put_text(stage / "DIFF.md", "staged diff\n"))
    assert (project_dir(cfab_dir, "alpha") / "DIFF.md").read_text() == "staged diff\n"


@pytest.mark.parametrize("raw", [b'{"unexpected": true}', b"{not json"])
def test_fr14_malformed_registry_is_never_overwritten_by_the_upsert(cfab_dir, raw):
    from cfab_cli.engine import tree_swap

    registry = cfab_dir / "knowledge" / "projects.json"
    registry.parent.mkdir(parents=True, exist_ok=True)
    registry.write_bytes(raw)
    with pytest.raises(tree_swap.CommittedError):
        _swap_under_gate(cfab_dir, lambda stage: put_text(stage / "overview.md", "x\n"), entry={"id": "alpha"})
    assert registry.read_bytes() == raw
    assert tree_swap.pending_records(cfab_dir)


def test_fr14_record_with_an_absolute_target_is_set_aside(cfab_dir):
    from cfab_cli.engine import tree_swap

    write_json_file(cfab_dir / ".import-staging" / "records" / "r1.json",
                    {"target": "/etc", "staged": "a", "old": "b"})
    assert tree_swap.recover_pending(cfab_dir, wait=False) is False
    assert (cfab_dir / ".import-staging" / "records" / "r1.json.unreadable").exists()


def test_fr14_recovery_runs_ungated_when_directory_locks_are_rejected(cfab_dir, monkeypatch):
    from cfab_cli.engine import store_gate, tree_swap

    base = cfab_dir / ".import-staging" / "s1"
    put_text(base / "old" / "overview.md", "old\n")
    write_json_file(cfab_dir / ".import-staging" / "records" / "s1.json", {
        "version": 1, "swap_id": "s1", "kind": "project", "target": "knowledge/projects/alpha",
        "staged": ".import-staging/s1/new", "old": ".import-staging/s1/old", "registry_entry": None,
    })
    monkeypatch.setattr(store_gate, "fcntl", _NoDirLocks)
    assert tree_swap.recover_pending(cfab_dir, wait=False) is False
    assert (project_dir(cfab_dir, "alpha") / "overview.md").read_text() == "old\n"


def test_fr6_all_projects_with_an_empty_registry_is_nothing_to_export(cfab_dir, tmp_path):
    write_registry(cfab_dir, [])
    result = export(cfab_dir, tmp_path / "b.zip", "--all-projects")
    assert envelope(result)["error"]["code"] == "VALIDATION_ERROR"


def test_fr7_entry_without_a_path_is_kept_as_is():
    from cfab_cli.verbs.bundle_export import portable_entry

    assert portable_entry({"id": "alpha"}) == {"id": "alpha"}


def test_fr9_undecodable_and_unparseable_knowledge_files_are_copied_raw(cfab_dir, tmp_path):
    write_registry(cfab_dir, [{"id": "alpha", "path": "alpha-repo"}, {"id": 5}])
    alpha = project_dir(cfab_dir, "alpha")
    alpha.mkdir(parents=True)
    (alpha / "overview.md").write_bytes(b"\xff\xfe not utf-8")
    (alpha / "index.json").write_bytes(b'{"broken":')
    out = tmp_path / "b.zip"
    assert export(cfab_dir, out, "--projects", "alpha").exit_code == 0
    entries = read_zip(out)
    assert entries["projects/alpha/knowledge/overview.md"] == b"\xff\xfe not utf-8"
    assert entries["projects/alpha/knowledge/index.json"] == b'{"broken":'


def test_fr10_unreadable_epics_json_counts_no_epics(cfab_dir, tmp_path):
    put_text(cfab_dir / "planning" / "epics.json", "{broken")
    out = tmp_path / "b.zip"
    assert export(cfab_dir, out, "--include-planning").exit_code == 0
    assert json.loads(read_zip(out)["manifest.json"])["planning"]["epic_count"] == 0


def test_fr11_export_over_the_default_byte_cap_adds_a_warning(cfab_dir, tmp_path, monkeypatch):
    from cfab_cli.engine import bundle

    seed_store(cfab_dir, {"alpha": {}})
    monkeypatch.setattr(bundle, "DEFAULT_MAX_BUNDLE_BYTES", 10)
    warnings = envelope(export(cfab_dir, tmp_path / "b.zip", "--projects", "alpha"))["data"]["warnings"]
    assert any("byte cap" in w for w in warnings)


def test_fr6_export_from_a_missing_store_reports_the_unknown_project(tmp_path):
    result = invoke(tmp_path / "no-store", ["export", "--projects", "alpha", "--out", str(tmp_path / "b.zip")])
    assert envelope(result)["error"]["code"] == "VALIDATION_ERROR"


def test_fr6_export_runs_ungated_when_directory_locks_are_rejected(cfab_dir, tmp_path, monkeypatch):
    from cfab_cli.engine import store_gate

    seed_store(cfab_dir, {"alpha": {}})
    monkeypatch.setattr(store_gate, "fcntl", _NoDirLocks)
    assert export(cfab_dir, tmp_path / "b.zip", "--projects", "alpha").exit_code == 0


@pytest.fixture
def plain_bundle(tmp_path) -> Path:
    source = tmp_path / "source"
    source.mkdir()
    seed_store(source, {"alpha": {}})
    return export_bundle(source, tmp_path / "plain.zip", ["alpha"])


def test_fr13_preview_against_a_missing_store_works(tmp_path, plain_bundle):
    result = invoke(tmp_path / "no-store", ["import", str(plain_bundle), "--preview"])
    assert result.exit_code == 0, result.stdout


def test_fr13_preview_runs_ungated_when_directory_locks_are_rejected(cfab_dir, plain_bundle, monkeypatch):
    from cfab_cli.engine import store_gate

    (cfab_dir / "knowledge").mkdir()
    monkeypatch.setattr(store_gate, "fcntl", _NoDirLocks)
    assert invoke(cfab_dir, ["import", str(plain_bundle), "--preview"]).exit_code == 0


@pytest.mark.parametrize("decisions", ['{"extra": 1}', '{"projects": []}', '{"planning": "merge"}'])
def test_fr15_wrong_shaped_decisions_are_validation_errors(cfab_dir, plain_bundle, decisions):
    (cfab_dir / "knowledge").mkdir()
    result = apply(cfab_dir, plain_bundle, "--decisions", decisions)
    assert envelope(result)["error"]["code"] == "VALIDATION_ERROR"


def test_fr16_malformed_local_integrations_index_is_rebuilt(cfab_dir, tmp_path):
    from tests.bundle_support import seed_integration

    source = tmp_path / "source"
    source.mkdir()
    seed_store(source, {"a": {}, "b": {}})
    seed_integration(source, "ab", ["a", "b"])
    bundle_path = export_bundle(source, tmp_path / "i.zip", ["a", "b"])
    seed_store(cfab_dir, {})
    write_json_file(cfab_dir / "knowledge" / "integrations" / "index.json", {"unexpected": True})
    assert apply(cfab_dir, bundle_path, "--replace-newer").exit_code == 0
    index = json.loads((cfab_dir / "knowledge" / "integrations" / "index.json").read_text())
    assert [i["id"] for i in index["integrations"]] == ["ab"]
