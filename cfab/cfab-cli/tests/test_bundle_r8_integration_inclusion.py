"""An integration is exported exactly when all its participants are."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.bundle_support import (  # noqa: F401
    clean_bundle_env, envelope, export, project_dir, put_text, read_zip, seed_integration, seed_planning,
    write_registry, zip_manifest,
)


@pytest.fixture
def store(cfab_dir: Path) -> Path:
    write_registry(cfab_dir, [{"id": pid, "path": f"{pid}-repo"} for pid in ("a", "b", "c")])
    for pid in ("a", "b", "c"):
        put_text(project_dir(cfab_dir, pid) / "overview.md", f"# {pid}\n")
    seed_integration(cfab_dir, "ab", ["a", "b"], doc="# AB\n")
    seed_integration(cfab_dir, "ac", ["a", "c"], doc="# AC\n")
    seed_integration(cfab_dir, "abc", ["a", "b", "c"], doc="# ABC\n")
    return cfab_dir


def _run(store: Path, tmp_path: Path, *flags):
    out = tmp_path / "b.zip"
    result = export(store, out, *flags)
    return result, out


def test_R11_T1_fr8_only_fully_covered_integration_is_included(store: Path, tmp_path: Path):
    result, out = _run(store, tmp_path, "--projects", "a,b")
    assert envelope(result)["data"]["integrations_included"] == ["ab"]
    entries = read_zip(out)
    assert "integrations/ab.md" in entries
    assert [i["id"] for i in json.loads(entries["integrations/index.json"])["integrations"]] == ["ab"]


def test_R11_T2_fr8_excluded_integrations_report_missing_participants(store: Path, tmp_path: Path):
    result, _ = _run(store, tmp_path, "--projects", "a,b")
    excluded = envelope(result)["data"]["integrations_excluded"]
    assert sorted(excluded, key=lambda e: e["id"]) == [
        {"id": "abc", "missing_projects": ["c"]}, {"id": "ac", "missing_projects": ["c"]},
    ]


def test_R11_T3_fr8_excluded_integrations_are_not_written(store: Path, tmp_path: Path):
    _, out = _run(store, tmp_path, "--projects", "a,b")
    entries = read_zip(out)
    assert "integrations/ac.md" not in entries and "integrations/abc.md" not in entries
    index = entries["integrations/index.json"].decode()
    assert '"ac"' not in index and '"abc"' not in index


def test_R11_T4_fr8_all_participants_include_every_integration(store: Path, tmp_path: Path):
    data = envelope(_run(store, tmp_path, "--projects", "a,b,c")[0])["data"]
    assert set(data["integrations_included"]) == {"ab", "ac", "abc"}
    assert data["integrations_excluded"] == []


def test_R11_T5_fr8_no_integrations_directory_when_nothing_included(store: Path, tmp_path: Path):
    _, out = _run(store, tmp_path, "--projects", "a")
    assert not [n for n in read_zip(out) if n.startswith("integrations/")]


def test_R11_T6_fr8_planning_only_export_includes_no_integrations(store: Path, tmp_path: Path):
    seed_planning(store)
    result, out = _run(store, tmp_path, "--include-planning")
    assert envelope(result)["data"]["integrations_included"] == []
    assert not [n for n in read_zip(out) if n.startswith("integrations/")]


def test_R11_T7_fr8_manifest_integrations_carry_canonical_hash(store: Path, tmp_path: Path):
    from cfab_cli.engine import bundle

    _, out = _run(store, tmp_path, "--projects", "a,b")
    entries = read_zip(out)
    bundled_entry = json.loads(entries["integrations/index.json"])["integrations"][0]
    expected = bundle.integration_hash("ab", bundled_entry, entries["integrations/ab.md"])
    assert zip_manifest(out)["integrations"] == [{
        "id": "ab", "projects": ["a", "b"], "updated_at": "2026-05-01T00:00:00Z",
        "documented_at": "2026-04-01T00:00:00Z", "content_hash": expected,
    }]


def test_R11_T8_fr8_unsafe_integration_id_fails_export(store: Path, tmp_path: Path):
    seed_integration(store, "../x", ["a", "b"])
    result, out = _run(store, tmp_path, "--projects", "a,b")
    assert result.exit_code == 1
    assert envelope(result)["error"]["code"] == "VALIDATION_ERROR"
    assert not out.exists()
