"""Bundle layout, manifest model, id rule and caps."""

from __future__ import annotations

import ast
import json
from pathlib import Path

import pytest

from tests.bundle_support import clean_bundle_env, manifest_dict, manifest_project  # noqa: F401

pytestmark = pytest.mark.usefixtures("cfab_dir")

MANIFEST_KEYS = {
    "format", "format_version", "store_schema_version", "cfab_version", "exported_at",
    "content", "projects", "integrations", "planning", "files",
}
PLANNING = {"epic_count": 1, "file_count": 2, "bytes": 100, "latest_updated_at": "2026-05-01T00:00:00Z"}


def _bundle():
    from cfab_cli.engine import bundle

    return bundle


def _built():
    b = _bundle()
    data = manifest_dict()
    return b.build_manifest(
        projects=data["projects"], integrations=[], planning=None, files=data["files"],
        exported_at=data["exported_at"],
    )


def test_R2_T1_fr1_manifest_build_then_parse_round_trips():
    b = _bundle()
    built = _built()
    parsed = b.parse_manifest(json.loads(json.dumps(built.to_dict())))
    assert parsed == built
    assert parsed.content == ["knowledge"]
    assert parsed.projects[0].name == "Alpha"


def test_R2_T2_fr1_build_emits_exactly_the_manifest_keys():
    data = _built().to_dict()
    assert set(data) == MANIFEST_KEYS
    assert data["format"] == "cfab-bundle"
    assert data["format_version"] == 1
    assert set(data["projects"][0]) == {
        "id", "name", "indexed_at", "git_commit", "branch", "git_remote", "content_hash", "file_count",
    }


@pytest.mark.parametrize("key", sorted(MANIFEST_KEYS))
def test_R2_T3_fr1_parse_rejects_missing_key(key):
    from cfab_cli.validation.errors import ValidationError

    data = manifest_dict()
    del data[key]
    with pytest.raises(ValidationError) as info:
        _bundle().parse_manifest(data)
    assert key in info.value.message


def test_R2_T4_fr1_parse_ignores_unknown_key():
    b = _bundle()
    assert b.parse_manifest({**manifest_dict(), "future_field": 42}) == b.parse_manifest(manifest_dict())


def test_R2_T5_fr1_layout_helpers_build_and_parse():
    b = _bundle()
    names = [
        b.project_entry_name("alpha"),
        b.knowledge_entry_name("alpha", "code-map/src/index.md"),
        b.integrations_index_entry_name(),
        b.integration_doc_entry_name("alpha-beta"),
        b.planning_entry_name("epics.json"),
        b.planning_entry_name("epics/e1/epic.json"),
    ]
    assert names == [
        "projects/alpha/project.json",
        "projects/alpha/knowledge/code-map/src/index.md",
        "integrations/index.json",
        "integrations/alpha-beta.md",
        "planning/epics.json",
        "planning/epics/e1/epic.json",
    ]
    parsed = [b.parse_entry_name(n) for n in names]
    assert [(r.section, r.id, r.rel) for r in parsed] == [
        ("project", "alpha", "project.json"),
        ("project", "alpha", "code-map/src/index.md"),
        ("integration", None, "index.json"),
        ("integration", "alpha-beta", "alpha-beta.md"),
        ("planning", None, "epics.json"),
        ("planning", None, "epics/e1/epic.json"),
    ]
    assert [r.kind for r in parsed] == ["registry", "knowledge", "index", "doc", "planning", "planning"]


@pytest.mark.parametrize("name", ["extras/readme.txt", "projects/alpha/notes.txt", "integrations/sub/x.md"])
def test_R2_T6_fr1_name_outside_layout_parses_as_none(name):
    assert _bundle().parse_entry_name(name) is None


def _assert_content_rejected(data):
    from cfab_cli.validation.errors import ValidationError

    with pytest.raises(ValidationError) as info:
        _bundle().parse_manifest(data)
    assert "content" in info.value.message


def test_R2_T7_fr1_knowledge_content_without_projects_is_rejected():
    _assert_content_rejected(manifest_dict(content=["knowledge"], projects=[], planning=None))


def test_R2_T8_fr1_project_present_without_knowledge_content_is_rejected():
    _assert_content_rejected(manifest_dict(content=["planning"], projects=[manifest_project()], planning=PLANNING))


def test_R2_T9_fr1_planning_content_with_null_planning_is_rejected():
    _assert_content_rejected(manifest_dict(content=["knowledge", "planning"], planning=None))


def test_R2_T10_fr1_planning_block_without_planning_content_is_rejected():
    _assert_content_rejected(manifest_dict(content=["knowledge"], planning=PLANNING))


def test_R2_T11_fr1_project_name_falls_back_to_id():
    b = _bundle()
    assert b.project_item({"id": "alpha"}, "sha256:x", 0)["name"] == "alpha"
    assert b.project_item({"id": "beta", "display_name": "Beta Project"}, "sha256:x", 0)["name"] == "Beta Project"


@pytest.mark.parametrize("value", ["alpha", "cfab", "A", "a1.b_c-d", "proj-2"])
def test_R2_T12_fr1_safe_id_accepts_ordinary_ids(value):
    assert _bundle().is_safe_id(value)


@pytest.mark.parametrize("value", ["", ".hidden", "a/b", "a\\b", "..", "a..b", "-lead", "a\n"])
def test_R2_T13_fr1_safe_id_rejects_unsafe_ids(value):
    assert not _bundle().is_safe_id(value)


def test_R2_T14_fr1_limits_defaults():
    b = _bundle()
    assert tuple(b.limits()) == (1_073_741_824, 100_000)
    assert b.limits().max_bytes == 1_073_741_824 and b.limits().max_entries == 100_000
    assert b.DEFAULT_MAX_BUNDLE_BYTES == 1_073_741_824
    assert b.DEFAULT_MAX_BUNDLE_ENTRIES == 100_000


def test_R2_T15_fr1_limits_honour_environment(monkeypatch):
    monkeypatch.setenv("CFAB_BUNDLE_MAX_BYTES", "2048")
    monkeypatch.setenv("CFAB_BUNDLE_MAX_ENTRIES", "10")
    assert tuple(_bundle().limits()) == (2048, 10)


def _assert_limits_error(name):
    from cfab_cli.validation.errors import ValidationError

    with pytest.raises(ValidationError) as info:
        _bundle().limits()
    assert info.value.code == "VALIDATION_ERROR"
    assert name in info.value.message


@pytest.mark.parametrize("value", ["abc", "0", "-5", "1.5"])
def test_R2_T16_fr1_bad_byte_cap_names_variable(monkeypatch, value):
    monkeypatch.setenv("CFAB_BUNDLE_MAX_BYTES", value)
    _assert_limits_error("CFAB_BUNDLE_MAX_BYTES")


@pytest.mark.parametrize("value", ["ten", "0", "-1"])
def test_R2_T17_fr1_bad_entry_cap_names_variable(monkeypatch, value):
    monkeypatch.setenv("CFAB_BUNDLE_MAX_ENTRIES", value)
    _assert_limits_error("CFAB_BUNDLE_MAX_ENTRIES")


def test_R2_T18_fr1_empty_cap_variable_is_rejected(monkeypatch):
    monkeypatch.setenv("CFAB_BUNDLE_MAX_BYTES", "")
    _assert_limits_error("CFAB_BUNDLE_MAX_BYTES")


def test_R2_T19_fr1_default_byte_cap_is_eight_times_measured_export():
    assert _bundle().DEFAULT_MAX_BUNDLE_BYTES >= 8 * 130_000_000


def test_R2_T20_fr1_bundle_module_imports_no_click_or_envelope():
    import cfab_cli.engine.bundle as mod

    tree = ast.parse(Path(mod.__file__).read_text(encoding="utf-8"))
    names = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names += [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            names.append(node.module or "")
            names += [f"{node.module}.{a.name}" for a in node.names]
    assert not [n for n in names if n == "click" or n.startswith("click.")]
    assert not [n for n in names if n.endswith("envelope")]
