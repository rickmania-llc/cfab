"""An epic bundle is applied with --replace-all only, and the apply judges the store as it is now."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.bundle_support import (  # noqa: F401
    apply, clean_bundle_env, complete_quest, create_feature, create_quest, envelope, epic_path, invoke,
    make_epic_bundle, ok, post_cascade, preview, put_text, seeded_epic_source, tree_bytes,
)


@pytest.fixture
def source(cfab_dir: Path, tmp_path: Path) -> Path:
    return seeded_epic_source(tmp_path)


@pytest.fixture
def bundle_v(source: Path, tmp_path: Path) -> Path:
    return make_epic_bundle(source, tmp_path / "V.zip")


@pytest.fixture
def recipient(cfab_dir: Path) -> Path:
    ok(invoke(cfab_dir, ["create-epic", "E", "Local E"]))
    return cfab_dir


def _mode_refused(result) -> dict:
    assert result.exit_code == 1, result.stdout
    error = envelope(result)["error"]
    assert error["code"] == "VALIDATION_ERROR"
    assert error["details"]["required_mode"] == "--replace-all"
    return error


def test_R7_T1_fr9_decisions_on_an_epic_bundle_is_refused(recipient: Path, bundle_v: Path):
    before = tree_bytes(recipient)
    assert "--replace-all" in _mode_refused(apply(recipient, bundle_v, "--decisions", "{}"))["message"]
    assert tree_bytes(recipient) == before


def test_R7_T2_fr9_replace_newer_on_an_epic_bundle_is_refused(recipient: Path, bundle_v: Path):
    before = tree_bytes(recipient)
    _mode_refused(apply(recipient, bundle_v, "--replace-newer"))
    assert tree_bytes(recipient) == before


def test_R7_T3_fr9_mode_refusal_comes_before_decisions_reads_stdin(recipient: Path, bundle_v: Path):
    error = _mode_refused(apply(recipient, bundle_v, "--decisions", "-", stdin="{nope"))
    assert "not valid JSON" not in error["message"]


def test_R7_T4_fr9_mode_refusal_comes_before_any_gate_or_settle(recipient: Path, bundle_v: Path):
    leftover = put_text(recipient / ".import-staging" / "stale-swap" / "x.md", "left behind\n")
    _mode_refused(apply(recipient, bundle_v, "--replace-newer"))
    assert leftover.read_text() == "left behind\n"


def test_R7_T5_fr9_apply_judges_the_current_state_not_the_preview(cfab_dir: Path, bundle_v: Path):
    assert ok(preview(cfab_dir, bundle_v))["data"]["features"][0]["action"] == "new"
    ok(invoke(cfab_dir, ["create-epic", "E", "Local E"]))
    create_feature(cfab_dir, "E", "f")
    cascade = post_cascade(apply(cfab_dir, bundle_v, "--replace-all"))
    assert cascade["extra"]["features"] == {"f": "replaced"}
    assert cascade["statuses"] == {"E": "updated"}


def test_R8_T23_fr9_feature_created_after_the_preview_is_listed(cfab_dir: Path, source: Path, tmp_path: Path):
    complete_quest(source, "E", "q1")
    bundle_path = make_epic_bundle(source, tmp_path / "q1.zip", "--quests", "q1")
    ok(invoke(cfab_dir, ["create-epic", "E", "Local E"]))
    create_quest(cfab_dir, "E", "q1")
    ok(preview(cfab_dir, bundle_path))
    create_feature(cfab_dir, "E", "n", "q1")
    extra = post_cascade(apply(cfab_dir, bundle_path, "--replace-all"))["extra"]
    assert extra["local_features_updated"] == ["n"]
    feature = epic_path(cfab_dir) / "features" / "n" / "feature.json"
    assert json.loads(feature.read_text())["status"] == "ready"
