"""The project test config as the factory bundle and `show test-config` read it."""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict
from pathlib import Path

import pytest
from click.testing import CliRunner

from tests.conftest import make_epic, make_feature, write_json

CHECK_KEYS = ("lint", "type_check", "unit_tests", "deploy", "smoke_test", "e2e", "manual")


def _checks(**overrides) -> dict:
    checks = {key: {"enabled": False, "instructions": ""} for key in CHECK_KEYS}
    checks.update(overrides)
    return checks


CONFIGURED = {
    "version": 1,
    **_checks(
        e2e={"enabled": True, "instructions": "open https://{host}"},
        deploy={"enabled": True, "instructions": "yarn build"},
    ),
    "tracks": [{"id": "2", "label": "Track 2", "values": {"host": "192.0.2.2"}}],
}

NOT_CONFIGURED_TESTING = {"applies": False, "verdict": "n/a", "reason": "not configured"}
INVALID_TESTING = {"applies": False, "verdict": "not_run", "reason": "invalid test config"}


def invoke_raw(cfab_dir: Path, args: list[str]):
    from cfab_cli.cli import cli

    return CliRunner().invoke(cli, args, obj={"human": False, "cfab_dir": cfab_dir})


def invoke(cfab_dir: Path, args: list[str]) -> dict:
    result = invoke_raw(cfab_dir, args)
    assert result.exit_code in (0, 1), result.output
    return json.loads(result.output)


def _project_dir(cfab_dir: Path, project_id: str = "demo") -> Path:
    project_dir = cfab_dir / "knowledge" / "projects" / project_id
    project_dir.mkdir(parents=True, exist_ok=True)
    return project_dir


def _write_config(cfab_dir: Path, config, project_id: str = "demo") -> Path:
    path = _project_dir(cfab_dir, project_id) / "test-config.json"
    if isinstance(config, (bytes, bytearray)):
        path.write_bytes(bytes(config))
    else:
        path.write_text(json.dumps(config, indent=4) + "\n", encoding="utf-8")
    return path


def _seed_feature(
    cfab_dir: Path,
    tmp_path: Path,
    related_projects: list[str] | None = None,
    feature_test_config=None,
) -> None:
    repo = tmp_path / "demo-repo"
    repo.mkdir(exist_ok=True)
    write_json(cfab_dir / "knowledge" / "projects.json", {
        "projects": [{"id": "demo", "display_name": "Demo", "path": str(repo), "branch": "main"}]
    })
    make_epic(cfab_dir, "ep1")
    feature_dir = make_feature(
        cfab_dir, "ep1", "feat1",
        status="complete",
        rds=[{"slug": "1-rd", "name": "RD 1", "status": "complete", "path": "rds/1-rd.md"}],
        plans=[{"slug": "1-rd-plan", "name": "Plan 1", "rd_slug": "1-rd",
                "status": "complete", "path": "plans/1-rd-plan.md", "executed": False}],
    )
    (feature_dir / "rds").mkdir(exist_ok=True)
    (feature_dir / "rds" / "1-rd.md").write_text("# RD 1\nBody.", encoding="utf-8")
    (feature_dir / "plans").mkdir(exist_ok=True)
    (feature_dir / "plans" / "1-rd-plan.md").write_text("# Plan 1\nSteps.", encoding="utf-8")
    feature_file = feature_dir / "feature.json"
    data = json.loads(feature_file.read_text())
    data["related_projects"] = ["demo"] if related_projects is None else related_projects
    data["test_config"] = feature_test_config
    write_json(feature_file, data)


def _bundle(cfab_dir: Path) -> dict:
    data = invoke(cfab_dir, ["context", "feature", "ep1", "feat1", "--for", "factory"])
    assert data["ok"] is True
    return data["data"]


def _show(cfab_dir: Path, project_id: str = "demo") -> dict:
    data = invoke(cfab_dir, ["show", "test-config", project_id])
    assert data["ok"] is True
    return data["data"]


def test_R1_T1_fr1_bundle_returns_project_config_configured(cfab_dir: Path, tmp_path: Path) -> None:
    _seed_feature(cfab_dir, tmp_path)
    _write_config(cfab_dir, CONFIGURED)
    bundle = _bundle(cfab_dir)
    assert bundle["test_config"] == CONFIGURED
    assert bundle["test_config_state"] == "configured"


def test_R1_T2_fr1_bundle_token_is_sha256_of_file_bytes(cfab_dir: Path, tmp_path: Path) -> None:
    _seed_feature(cfab_dir, tmp_path)
    path = _write_config(cfab_dir, CONFIGURED)
    expected = "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()
    assert _bundle(cfab_dir)["test_config_token"] == expected


def test_R1_T3_fr2_testing_summary_lists_track_ids_and_labels(cfab_dir: Path, tmp_path: Path) -> None:
    _seed_feature(cfab_dir, tmp_path)
    _write_config(cfab_dir, CONFIGURED)
    testing = _bundle(cfab_dir)["testing"]
    assert testing == {
        "applies": True, "reason": None,
        "tracks": [{"id": "2", "label": "Track 2"}], "deploy_enabled": True,
    }
    assert all("values" not in track for track in testing["tracks"])


def test_R1_T4_fr1_existing_bundle_keys_unchanged(cfab_dir: Path, tmp_path: Path) -> None:
    from cfab_cli.views.knowledge_reader import KnowledgeReader
    from cfab_cli.views.planning_reader import PlanningReader

    _seed_feature(cfab_dir, tmp_path)
    _write_config(cfab_dir, CONFIGURED)
    bundle = _bundle(cfab_dir)
    assert list(bundle) == [
        "feature", "rd", "plan", "project_path",
        "test_config", "test_config_state", "test_config_token", "testing",
    ]
    assert bundle["feature"]["test_config"] is None

    pr = PlanningReader(planning_dir=cfab_dir / "planning")
    kr = KnowledgeReader(knowledge_root=cfab_dir / "knowledge")
    previous = {
        "feature": asdict(pr.get_feature("ep1", "feat1")),
        "rd": asdict(pr.get_rd("ep1", "feat1", "1-rd")),
        "plan": asdict(pr.get_plan("ep1", "feat1", "1-rd-plan")),
        "project_path": kr.get_project_path("demo"),
    }
    previous = json.loads(json.dumps(previous, default=str))
    assert {key: bundle[key] for key in previous} == previous


def test_R1_T5_fr2_all_off_config_is_not_configured(cfab_dir: Path, tmp_path: Path) -> None:
    _seed_feature(cfab_dir, tmp_path)
    _write_config(cfab_dir, {"version": 1, **_checks()})
    bundle = _bundle(cfab_dir)
    assert bundle["test_config_state"] == "not_configured"
    assert bundle["testing"] == NOT_CONFIGURED_TESTING


def test_R1_T6_fr2_whitespace_instructions_count_as_blank(cfab_dir: Path, tmp_path: Path) -> None:
    _seed_feature(cfab_dir, tmp_path)
    _write_config(cfab_dir, _checks(lint={"enabled": False, "instructions": "  \n\t "}))
    assert _bundle(cfab_dir)["test_config_state"] == "not_configured"


def test_R1_T7_fr2_missing_check_counts_as_off_and_empty(cfab_dir: Path, tmp_path: Path) -> None:
    _seed_feature(cfab_dir, tmp_path)
    _write_config(cfab_dir, {"version": 1})
    bundle = _bundle(cfab_dir)
    assert bundle["test_config_state"] == "not_configured"
    assert bundle["testing"]["reason"] == "not configured"


def test_R1_T8_fr2_disabled_check_with_instructions_is_configured(cfab_dir: Path, tmp_path: Path) -> None:
    _seed_feature(cfab_dir, tmp_path)
    _write_config(cfab_dir, _checks(lint={"enabled": False, "instructions": "run ruff"}))
    bundle = _bundle(cfab_dir)
    assert bundle["test_config_state"] == "configured"
    assert bundle["testing"] == {"applies": False, "verdict": "n/a", "reason": "disabled in test config"}


def test_R1_T9_fr2_e2e_disabled_gives_na_disabled(cfab_dir: Path, tmp_path: Path) -> None:
    _seed_feature(cfab_dir, tmp_path)
    _write_config(cfab_dir, _checks(
        lint={"enabled": True, "instructions": ""},
        e2e={"enabled": False, "instructions": "x"},
    ))
    bundle = _bundle(cfab_dir)
    assert bundle["test_config_state"] == "configured"
    assert bundle["testing"] == {"applies": False, "verdict": "n/a", "reason": "disabled in test config"}


def test_R1_T10_fr2_e2e_enabled_without_instructions_is_not_run(cfab_dir: Path, tmp_path: Path) -> None:
    _seed_feature(cfab_dir, tmp_path)
    _write_config(cfab_dir, _checks(
        e2e={"enabled": True, "instructions": ""},
        deploy={"enabled": True, "instructions": "yarn build"},
    ))
    assert _bundle(cfab_dir)["testing"] == {
        "applies": False, "verdict": "not_run", "reason": "no e2e instructions",
    }


def test_R1_T11_fr2_e2e_whitespace_instructions_is_not_run(cfab_dir: Path, tmp_path: Path) -> None:
    _seed_feature(cfab_dir, tmp_path)
    _write_config(cfab_dir, _checks(e2e={"enabled": True, "instructions": "   "}))
    assert _bundle(cfab_dir)["testing"] == {
        "applies": False, "verdict": "not_run", "reason": "no e2e instructions",
    }


def test_R1_T12_fr2_no_tracks_and_deploy_disabled(cfab_dir: Path, tmp_path: Path) -> None:
    _seed_feature(cfab_dir, tmp_path)
    _write_config(cfab_dir, _checks(
        e2e={"enabled": True, "instructions": "check login"},
        deploy={"enabled": False},
    ))
    assert _bundle(cfab_dir)["testing"] == {
        "applies": True, "reason": None, "tracks": [], "deploy_enabled": False,
    }


def test_R1_T13_fr2_missing_file_is_missing_with_token_none(cfab_dir: Path, tmp_path: Path) -> None:
    _seed_feature(cfab_dir, tmp_path)
    _project_dir(cfab_dir)
    bundle = _bundle(cfab_dir)
    assert bundle["test_config"] is None
    assert bundle["test_config_state"] == "missing"
    assert bundle["test_config_token"] == "none"
    assert bundle["testing"] == NOT_CONFIGURED_TESTING


def test_R1_T14_fr8_malformed_json_is_invalid_with_parse_message(cfab_dir: Path) -> None:
    _write_config(cfab_dir, b"{not json")
    data = _show(cfab_dir)
    assert data["state"] == "invalid"
    assert data["config"] is None
    assert isinstance(data["error"], str) and data["error"]
    with pytest.raises(json.JSONDecodeError) as parse_error:
        json.loads("{not json")
    assert str(parse_error.value) in data["error"]
    assert data["testing"] == INVALID_TESTING


def test_R1_T15_fr2_unparseable_file_still_has_sha256_token(cfab_dir: Path, tmp_path: Path) -> None:
    _seed_feature(cfab_dir, tmp_path)
    _write_config(cfab_dir, b"{not json")
    bundle = _bundle(cfab_dir)
    assert bundle["test_config_token"] == "sha256:" + hashlib.sha256(b"{not json").hexdigest()
    assert bundle["test_config_state"] == "invalid"


def test_fr2_invalid_config_gives_the_bundle_a_gating_not_run_verdict(cfab_dir: Path, tmp_path: Path) -> None:
    _seed_feature(cfab_dir, tmp_path)
    _write_config(cfab_dir, b"{not json")
    bundle = _bundle(cfab_dir)
    assert bundle["testing"] == INVALID_TESTING


def test_R1_T16_fr8_non_object_json_is_invalid(cfab_dir: Path) -> None:
    _write_config(cfab_dir, b"[1, 2]")
    data = _show(cfab_dir)
    assert data["state"] == "invalid"
    assert isinstance(data["error"], str) and data["error"]
    assert data["testing"] == INVALID_TESTING


def test_R1_T17_fr1_no_related_project_gives_null_keys(cfab_dir: Path, tmp_path: Path) -> None:
    _seed_feature(cfab_dir, tmp_path, related_projects=[])
    bundle = _bundle(cfab_dir)
    assert bundle["test_config"] is None
    assert bundle["test_config_state"] is None
    assert bundle["test_config_token"] is None
    assert bundle["testing"] == {"applies": False, "verdict": "n/a", "reason": "no project"}


def test_R1_T18_fr1_bundle_reads_first_related_project_only(cfab_dir: Path, tmp_path: Path) -> None:
    _seed_feature(cfab_dir, tmp_path, related_projects=["demo", "other"])
    _write_config(cfab_dir, _checks(), project_id="demo")
    _write_config(cfab_dir, CONFIGURED, project_id="other")
    assert _bundle(cfab_dir)["test_config_state"] == "not_configured"


def test_R1_T19_fr1_feature_test_config_is_never_the_source(cfab_dir: Path, tmp_path: Path) -> None:
    feature_config = {"e2e": {"enabled": True, "instructions": "x"}}
    _seed_feature(cfab_dir, tmp_path, feature_test_config=feature_config)
    bundle = _bundle(cfab_dir)
    assert bundle["test_config"] is None
    assert bundle["test_config_state"] == "missing"
    assert bundle["feature"]["test_config"] == feature_config


def test_R1_T20_fr8_show_test_config_matches_bundle(cfab_dir: Path, tmp_path: Path) -> None:
    _seed_feature(cfab_dir, tmp_path)
    _write_config(cfab_dir, CONFIGURED)
    data = _show(cfab_dir)
    assert set(data) == {"project_id", "state", "token", "config", "testing", "error"}
    assert data["project_id"] == "demo"
    assert data["error"] is None
    bundle = _bundle(cfab_dir)
    assert data["state"] == bundle["test_config_state"]
    assert data["token"] == bundle["test_config_token"]
    assert data["config"] == bundle["test_config"]
    assert data["testing"] == bundle["testing"]


def test_R1_T21_fr8_show_test_config_unknown_project_is_not_found(cfab_dir: Path) -> None:
    ours = invoke_raw(cfab_dir, ["show", "test-config", "ghost"])
    reference = invoke_raw(cfab_dir, ["show", "index-status", "ghost"])
    ours_data = json.loads(ours.output)
    reference_data = json.loads(reference.output)
    assert ours_data["ok"] is False
    assert ours_data["error"]["code"] == reference_data["error"]["code"]
    assert ours.exit_code == reference.exit_code


def test_R1_T22_fr8_show_test_config_known_project_without_file(cfab_dir: Path) -> None:
    _project_dir(cfab_dir)
    data = invoke(cfab_dir, ["show", "test-config", "demo"])
    assert data["ok"] is True
    shown = data["data"]
    assert shown["state"] == "missing"
    assert shown["token"] == "none"
    assert shown["config"] is None
    assert shown["error"] is None


def test_R1_T23_fr8_reading_test_config_writes_nothing(cfab_dir: Path, tmp_path: Path) -> None:
    _seed_feature(cfab_dir, tmp_path)
    project_dir = _project_dir(cfab_dir)
    (project_dir / "index.json").write_text('{"id": "demo"}', encoding="utf-8")

    def fingerprint() -> dict:
        return {
            str(p): (p.read_bytes(), p.stat().st_mtime_ns)
            for p in project_dir.rglob("*") if p.is_file()
        }

    before = fingerprint()
    _show(cfab_dir)
    _bundle(cfab_dir)
    assert not (project_dir / "test-config.json").exists()
    assert fingerprint() == before


def test_fr2_unreadable_config_path_is_invalid(cfab_dir: Path) -> None:
    (_project_dir(cfab_dir) / "test-config.json").mkdir()
    data = _show(cfab_dir)
    assert data["state"] == "invalid"
    assert data["token"] == "none"
    assert data["error"]
    assert data["testing"] == INVALID_TESTING


def test_fr2_malformed_entries_are_tolerated_by_the_summary(cfab_dir: Path) -> None:
    _write_config(cfab_dir, {
        **_checks(e2e={"enabled": True, "instructions": "go"}, lint="not-an-object",
                  manual={"enabled": False, "instructions": 7}),
        "tracks": ["bad", {"id": "1", "label": "One", "values": {}}],
    })
    data = _show(cfab_dir)
    assert data["state"] == "configured"
    assert data["testing"]["tracks"] == [{"id": "1", "label": "One"}]


def test_fr2_non_list_tracks_give_no_tracks(cfab_dir: Path) -> None:
    _write_config(cfab_dir, {**_checks(e2e={"enabled": True, "instructions": "go"}), "tracks": "x"})
    assert _show(cfab_dir)["testing"]["tracks"] == []


def test_fr6_current_token_tracks_the_file_on_disk(tmp_path: Path) -> None:
    from cfab_cli.views.test_config import current_token, token_for_bytes

    path = tmp_path / "test-config.json"
    assert current_token(path) == "none" == token_for_bytes(None)
    path.write_bytes(b"{}")
    assert current_token(path) == "sha256:" + hashlib.sha256(b"{}").hexdigest()
