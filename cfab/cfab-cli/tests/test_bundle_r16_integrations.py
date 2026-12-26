"""The integration phase of import apply."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.bundle_support import (  # noqa: F401
    apply, build_keyword_index, clean_bundle_env, envelope, export_bundle, post_cascade, read_zip, search_hits,
    seed_integration, seed_store,
)

DOC = "# AB\n\nThe quokka integration.\n"


@pytest.fixture
def bundle_path(tmp_path: Path) -> Path:
    source = tmp_path / "source"
    source.mkdir()
    seed_store(source, {"a": {}, "b": {}})
    seed_integration(source, "ab", ["a", "b"], doc=DOC, updated_at="2026-06-01T00:00:00Z")
    return export_bundle(source, tmp_path / "b.zip", ["a", "b"])


def _recipient(cfab_dir: Path, projects=()) -> None:
    seed_store(cfab_dir, {"x": {}, "y": {}, **{p: {} for p in projects}})
    seed_integration(cfab_dir, "xy", ["x", "y"], doc="# XY\n")


def _index(cfab_dir: Path) -> list:
    return json.loads((cfab_dir / "knowledge" / "integrations" / "index.json").read_text())["integrations"]


def _doc(cfab_dir: Path, integration_id: str = "ab") -> Path:
    return cfab_dir / "knowledge" / "integrations" / f"{integration_id}.md"


def test_R19_T1_fr16_skipped_absent_participant_blocks(cfab_dir, bundle_path):
    _recipient(cfab_dir)
    cascade = post_cascade(apply(cfab_dir, bundle_path, "--decisions", '{"projects": {"a": "replace", "b": "skip"}}'))
    assert cascade["integrations"]["ab"] == "blocked" and cascade["blocked_by"]["ab"] == ["b"]
    assert not _doc(cfab_dir).exists()
    assert "ab" not in [i["id"] for i in _index(cfab_dir)]


def test_R19_T2_fr16_explicit_replace_does_not_unblock(cfab_dir, bundle_path):
    _recipient(cfab_dir)
    cascade = post_cascade(apply(cfab_dir, bundle_path, "--decisions",
                                 '{"projects": {"a": "replace", "b": "skip"}, "integrations": {"ab": "replace"}}'))
    assert cascade["integrations"]["ab"] == "blocked" and cascade["blocked_by"]["ab"] == ["b"]
    assert not _doc(cfab_dir).exists()


def test_R19_T3_fr16_applies_when_recipient_has_the_participant(cfab_dir, bundle_path):
    _recipient(cfab_dir, ["b"])
    cascade = post_cascade(apply(cfab_dir, bundle_path, "--decisions", '{"projects": {"a": "replace", "b": "skip"}}'))
    assert cascade["integrations"]["ab"] == "added"
    assert _doc(cfab_dir).read_bytes() == read_zip(bundle_path)["integrations/ab.md"]
    assert "ab" in [i["id"] for i in _index(cfab_dir)]


def test_R19_T4_fr16_participants_added_in_same_apply_count(cfab_dir, bundle_path):
    _recipient(cfab_dir)
    cascade = post_cascade(apply(cfab_dir, bundle_path, "--replace-newer"))
    assert cascade["statuses"] == {"a": "added", "b": "added"}
    assert cascade["integrations"]["ab"] == "added"


def test_R19_T5_fr16_older_integration_is_replaced_in_place(cfab_dir, bundle_path):
    _recipient(cfab_dir, ["a", "b"])
    seed_integration(cfab_dir, "ab", ["a", "b"], doc="# old\n", updated_at="2026-01-01T00:00:00Z")
    cascade = post_cascade(apply(cfab_dir, bundle_path, "--replace-all"))
    assert cascade["integrations"]["ab"] == "replaced"
    assert _doc(cfab_dir).read_bytes() == read_zip(bundle_path)["integrations/ab.md"]
    bundled = json.loads(read_zip(bundle_path)["integrations/index.json"])["integrations"][0]
    assert [i for i in _index(cfab_dir) if i["id"] == "ab"] == [bundled]


def test_R19_T6_fr16_unrelated_local_integrations_stay_identical(cfab_dir, bundle_path):
    _recipient(cfab_dir)
    doc_before = _doc(cfab_dir, "xy").read_bytes()
    entry_before = next(i for i in _index(cfab_dir) if i["id"] == "xy")
    assert apply(cfab_dir, bundle_path, "--replace-all").exit_code == 0
    assert _doc(cfab_dir, "xy").read_bytes() == doc_before
    assert next(i for i in _index(cfab_dir) if i["id"] == "xy") == entry_before


def test_R19_T7_fr16_imported_document_is_searchable(cfab_dir, bundle_path):
    _recipient(cfab_dir)
    build_keyword_index(cfab_dir)
    assert apply(cfab_dir, bundle_path, "--replace-newer").exit_code == 0
    assert [h for h in search_hits(cfab_dir, "quokka") if "ab.md" in json.dumps(h)]


def test_R19_T8_fr16_skip_leaves_integration_unwritten(cfab_dir, bundle_path):
    _recipient(cfab_dir, ["a", "b"])
    cascade = post_cascade(apply(cfab_dir, bundle_path, "--decisions", '{"integrations": {"ab": "skip"}}'))
    assert cascade["integrations"]["ab"] == "skipped"
    assert not _doc(cfab_dir).exists()


def test_R19_T9_fr16_identical_integration_is_unchanged(cfab_dir, bundle_path):
    _recipient(cfab_dir, ["a", "b"])
    bundled = json.loads(read_zip(bundle_path)["integrations/index.json"])["integrations"][0]
    index_file = cfab_dir / "knowledge" / "integrations" / "index.json"
    data = json.loads(index_file.read_text())
    data["integrations"].append(bundled)
    index_file.write_text(json.dumps(data, indent=2))
    _doc(cfab_dir).write_bytes(read_zip(bundle_path)["integrations/ab.md"])
    assert post_cascade(apply(cfab_dir, bundle_path, "--replace-all"))["integrations"]["ab"] == "unchanged"


def test_R19_T10_fr16_integration_phase_leaves_no_marker(cfab_dir, bundle_path):
    _recipient(cfab_dir)
    assert apply(cfab_dir, bundle_path, "--replace-newer").exit_code == 0
    journal = cfab_dir / "reindex-journal"
    assert not journal.exists() or not list(journal.glob("*.json"))


def test_R19_T11_fr16_integration_failure_is_partial(cfab_dir, bundle_path, monkeypatch):
    from cfab_cli.verbs import bundle_import

    def boom(*args, **kwargs):
        raise OSError("disk")

    monkeypatch.setattr(bundle_import, "_commit_integrations", boom)
    _recipient(cfab_dir)
    result = apply(cfab_dir, bundle_path, "--replace-newer")
    assert result.exit_code != 0
    details = envelope(result)["error"]["details"]
    assert details["committed"]["projects"] == ["a", "b"] and details["failed"]["kind"] == "integration"
    assert not _doc(cfab_dir).exists()
