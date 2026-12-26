"""`testconfig set` shape validation and the opt-in base token."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

import pytest
from click.testing import CliRunner

CHECK_KEYS = ("lint", "type_check", "unit_tests", "deploy", "smoke_test", "e2e", "manual")


def _valid(**extra) -> dict:
    payload = {"version": 1, **{key: {"enabled": False, "instructions": ""} for key in CHECK_KEYS}}
    payload.update(extra)
    return payload


def _token(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def _project(cfab_dir: Path, project_id: str = "demo") -> Path:
    project_dir = cfab_dir / "knowledge" / "projects" / project_id
    project_dir.mkdir(parents=True, exist_ok=True)
    return project_dir


def _config_path(cfab_dir: Path, project_id: str = "demo") -> Path:
    return cfab_dir / "knowledge" / "projects" / project_id / "test-config.json"


def _run(cfab_dir: Path, payload, *extra_args: str, project: str = "demo"):
    from cfab_cli.cli import cli

    result = CliRunner().invoke(
        cli,
        ["testconfig", "set", project, "--config-file", "-", *extra_args],
        input=json.dumps(payload),
        obj={"human": False, "cfab_dir": cfab_dir},
    )
    return result.exit_code, json.loads(result.output)


def _refused(cfab_dir: Path, payload, *extra_args: str, project: str = "demo") -> dict:
    code, data = _run(cfab_dir, payload, *extra_args, project=project)
    assert code == 1, data
    assert data["ok"] is False
    assert data["error"]["code"] == "PRECONDITION_ERROR"
    return data["error"]["details"]


def _accepted(cfab_dir: Path, payload, *extra_args: str, project: str = "demo") -> dict:
    code, data = _run(cfab_dir, payload, *extra_args, project=project)
    assert code == 0, data
    assert data["ok"] is True
    return data


def _track(**fields) -> dict:
    track = {"id": "1", "label": "T1", "values": {"host": "h"}}
    track.update(fields)
    return track


def _file(**fields) -> dict:
    entry = {"source": "/k/a", "dest": "secrets.json"}
    entry.update(fields)
    return entry


def test_R2_T1_fr5_full_valid_payload_written_with_new_token(cfab_dir: Path, tmp_path: Path) -> None:
    from cfab_cli.cli import cli

    _project(cfab_dir)
    payload = _valid(
        tracks=[{"id": "1", "label": "Track 1", "values": {"host": "192.0.2.1"}}],
        files=[{"source": "/keys/secrets.json", "dest": "secrets.json"}],
    )
    payload_file = tmp_path / "payload.json"
    payload_file.write_text(json.dumps(payload), encoding="utf-8")
    result = CliRunner().invoke(
        cli, ["testconfig", "set", "demo", "--config-file", str(payload_file)],
        obj={"human": False, "cfab_dir": cfab_dir},
    )
    assert result.exit_code == 0
    data = json.loads(result.output)
    assert data["ok"] is True
    stored = _config_path(cfab_dir).read_bytes()
    assert json.loads(stored) == payload
    assert data["post_cascade"]["extra"]["token"] == _token(stored)


@pytest.mark.parametrize("missing", CHECK_KEYS)
def test_R2_T2_fr5_each_missing_check_key_refused(cfab_dir: Path, missing: str) -> None:
    _project(cfab_dir)
    payload = _valid()
    del payload[missing]
    assert _refused(cfab_dir, payload)["key"] == missing


def test_R2_T3_fr5_non_object_check_refused(cfab_dir: Path) -> None:
    _project(cfab_dir)
    assert _refused(cfab_dir, _valid(lint="on"))["key"] == "lint"


def test_R2_T4_fr5_check_without_enabled_refused(cfab_dir: Path) -> None:
    _project(cfab_dir)
    details = _refused(cfab_dir, _valid(e2e={"instructions": "x"}))
    assert (details["key"], details["field"]) == ("e2e", "enabled")


def test_R2_T5_fr5_non_boolean_enabled_refused(cfab_dir: Path) -> None:
    _project(cfab_dir)
    details = _refused(cfab_dir, _valid(deploy={"enabled": "yes", "instructions": ""}))
    assert (details["key"], details["field"]) == ("deploy", "enabled")


def test_R2_T6_fr3_non_string_instructions_refused(cfab_dir: Path) -> None:
    _project(cfab_dir)
    details = _refused(cfab_dir, _valid(lint={"enabled": True, "instructions": 42}))
    assert (details["key"], details["field"]) == ("lint", "instructions")


def test_R2_T7_fr3_tracks_not_a_list_refused(cfab_dir: Path) -> None:
    _project(cfab_dir)
    assert _refused(cfab_dir, _valid(tracks={"id": "1"}))["key"] == "tracks"


def test_R2_T8_fr3_track_entry_not_an_object_refused(cfab_dir: Path) -> None:
    _project(cfab_dir)
    details = _refused(cfab_dir, _valid(tracks=["2"]))
    assert (details["key"], details["index"]) == ("tracks", 0)


@pytest.mark.parametrize("field", ["id", "label", "values"])
def test_R2_T9_fr3_track_missing_field_refused(cfab_dir: Path, field: str) -> None:
    _project(cfab_dir)
    track = _track()
    del track[field]
    assert _refused(cfab_dir, _valid(tracks=[track])) == {"key": "tracks", "index": 0, "field": field}


def test_R2_T10_fr3_track_id_with_whitespace_refused(cfab_dir: Path) -> None:
    _project(cfab_dir)
    details = _refused(cfab_dir, _valid(tracks=[_track(id="track 2", label="T2", values={})]))
    assert details == {"key": "tracks", "index": 0, "field": "id"}


def test_R2_T11_fr3_empty_track_id_or_label_refused(cfab_dir: Path) -> None:
    _project(cfab_dir)
    assert _refused(cfab_dir, _valid(tracks=[_track(id="", label="T", values={})]))["field"] == "id"
    assert _refused(cfab_dir, _valid(tracks=[_track(id="1", label="", values={})]))["field"] == "label"


def test_R2_T12_fr3_duplicate_track_id_refused_at_second_entry(cfab_dir: Path) -> None:
    _project(cfab_dir)
    tracks = [_track(id="2", label="A", values={}), _track(id="2", label="B", values={})]
    assert _refused(cfab_dir, _valid(tracks=tracks)) == {"key": "tracks", "index": 1, "field": "id"}


def test_R2_T13_fr3_value_name_not_an_identifier_refused(cfab_dir: Path) -> None:
    _project(cfab_dir)
    details = _refused(cfab_dir, _valid(tracks=[_track(label="T", values={"1x": "a"})]))
    assert details == {"key": "tracks", "index": 0, "field": "values"}


def test_R2_T14_fr3_non_string_value_or_non_object_values_refused(cfab_dir: Path) -> None:
    _project(cfab_dir)
    expected = {"key": "tracks", "index": 0, "field": "values"}
    assert _refused(cfab_dir, _valid(tracks=[_track(values={"host": 22})])) == expected
    assert _refused(cfab_dir, _valid(tracks=[_track(values=["a"])])) == expected


def test_R2_T15_fr3_identifier_value_names_and_empty_lists_accepted(cfab_dir: Path) -> None:
    _project(cfab_dir)
    _accepted(cfab_dir, _valid(tracks=[_track(label="T", values={"_x": "a", "HOST_2": "b"})], files=[]))
    stored = json.loads(_config_path(cfab_dir).read_text())
    assert stored["tracks"][0]["values"] == {"_x": "a", "HOST_2": "b"}
    _accepted(cfab_dir, _valid(tracks=[]))


def test_R2_T16_fr66_files_not_a_list_or_entry_not_object_refused(cfab_dir: Path) -> None:
    _project(cfab_dir)
    assert _refused(cfab_dir, _valid(files="secrets.json"))["key"] == "files"
    details = _refused(cfab_dir, _valid(files=["secrets.json"]))
    assert (details["key"], details["index"]) == ("files", 0)


def test_R2_T17_fr66_absolute_destination_refused(cfab_dir: Path) -> None:
    _project(cfab_dir)
    details = _refused(cfab_dir, _valid(files=[_file(dest="/etc/x")]))
    assert details == {"key": "files", "index": 0, "field": "dest"}


def test_R2_T18_fr66_home_relative_destination_refused(cfab_dir: Path) -> None:
    _project(cfab_dir)
    details = _refused(cfab_dir, _valid(files=[_file(dest="~/x")]))
    assert details == {"key": "files", "index": 0, "field": "dest"}


@pytest.mark.parametrize("dest", ["../x", "a/../../x"])
def test_R2_T19_fr66_parent_segment_destination_refused(cfab_dir: Path, dest: str) -> None:
    _project(cfab_dir)
    assert _refused(cfab_dir, _valid(files=[_file(dest=dest)]))["field"] == "dest"


@pytest.mark.parametrize("dest", [".git/config", ".git"])
def test_R2_T20_fr66_git_destination_refused(cfab_dir: Path, dest: str) -> None:
    _project(cfab_dir)
    assert _refused(cfab_dir, _valid(files=[_file(dest=dest)]))["field"] == "dest"


def test_R2_T21_fr66_nul_in_destination_refused(cfab_dir: Path) -> None:
    _project(cfab_dir)
    assert _refused(cfab_dir, _valid(files=[_file(dest="a\u0000b")]))["field"] == "dest"


def test_R2_T22_fr66_duplicate_destination_refused_at_second_entry(cfab_dir: Path) -> None:
    _project(cfab_dir)
    files = [_file(source="/k/a"), _file(source="/k/b")]
    assert _refused(cfab_dir, _valid(files=files)) == {"key": "files", "index": 1, "field": "dest"}


def test_R2_T23_fr66_empty_source_refused(cfab_dir: Path) -> None:
    _project(cfab_dir)
    details = _refused(cfab_dir, _valid(files=[_file(source="")]))
    assert details == {"key": "files", "index": 0, "field": "source"}


def test_R2_T24_fr66_plain_and_nested_relative_destinations_accepted(cfab_dir: Path) -> None:
    _project(cfab_dir)
    files = [
        {"source": "/k/s", "dest": "secrets.json"},
        {"source": "~/k/c", "dest": "ref/review/credentials.env"},
    ]
    _accepted(cfab_dir, _valid(files=files))
    assert json.loads(_config_path(cfab_dir).read_text())["files"] == files


def test_R2_T25_fr66_nonexistent_source_accepted(cfab_dir: Path) -> None:
    _project(cfab_dir)
    _accepted(cfab_dir, _valid(files=[_file(source="/nonexistent/dir/secrets.json")]))


def test_R2_T26_fr3_unknown_keys_at_every_level_preserved(cfab_dir: Path) -> None:
    _project(cfab_dir)
    payload = _valid(
        x_note={"a": 1},
        tracks=[_track(x_color="red")],
        files=[_file(x_mode="0600")],
    )
    payload["lint"]["x_extra"] = True
    _accepted(cfab_dir, payload)
    assert json.loads(_config_path(cfab_dir).read_text()) == payload


def test_R2_T27_fr3_atlas_portal_example_config_accepted(cfab_dir: Path) -> None:
    _project(cfab_dir, "atlas-portal")
    payload = _valid(
        deploy={"enabled": True, "instructions": "TARGET_HOST={host} then npm run build {build}"},
        e2e={"enabled": True, "instructions": "open https://{host}"},
        tracks=[{"id": "2", "label": "Track 2 (qa2 · 192.0.2.12)",
                 "values": {"build": "qa2", "host": "192.0.2.12"}}],
        files=[{"source": "~/keys/secrets.json", "dest": "secrets.json"}],
    )
    _accepted(cfab_dir, payload, project="atlas-portal")


def test_R2_T28_fr5_refusal_leaves_files_untouched(cfab_dir: Path) -> None:
    demo = _project(cfab_dir) / "test-config.json"
    demo.write_bytes(b'{"keep": "these bytes"}\n')
    _project(cfab_dir, "fresh")
    invalid = _valid()
    del invalid["lint"]
    _refused(cfab_dir, invalid)
    _refused(cfab_dir, invalid, project="fresh")
    assert demo.read_bytes() == b'{"keep": "these bytes"}\n'
    assert not _config_path(cfab_dir, "fresh").exists()


def test_R2_T29_fr6_stale_base_token_refused_with_current_token(cfab_dir: Path) -> None:
    path = _project(cfab_dir) / "test-config.json"
    path.write_bytes(b'{"old": true}')
    details = _refused(cfab_dir, _valid(), "--base-token", "sha256:0000")
    assert details == {"reason": "stale_base_token", "current_token": _token(b'{"old": true}')}
    assert path.read_bytes() == b'{"old": true}'


def test_R2_T30_fr6_current_base_token_succeeds_and_returns_new_token(cfab_dir: Path) -> None:
    path = _project(cfab_dir) / "test-config.json"
    path.write_bytes(b'{"old": true}')
    old_token = _token(b'{"old": true}')
    data = _accepted(cfab_dir, _valid(version=2), "--base-token", old_token)
    new_token = data["post_cascade"]["extra"]["token"]
    assert new_token == _token(path.read_bytes())
    assert new_token != old_token


def test_R2_T31_fr6_base_token_none_on_missing_file_succeeds(cfab_dir: Path) -> None:
    _project(cfab_dir)
    _accepted(cfab_dir, _valid(), "--base-token", "none")
    assert _config_path(cfab_dir).exists()


def test_R2_T32_fr6_base_token_none_against_existing_file_is_stale(cfab_dir: Path) -> None:
    path = _project(cfab_dir) / "test-config.json"
    path.write_bytes(b'{"old": true}')
    details = _refused(cfab_dir, _valid(), "--base-token", "none")
    assert details == {"reason": "stale_base_token", "current_token": _token(b'{"old": true}')}
    assert path.read_bytes() == b'{"old": true}'


def test_R2_T33_fr6_without_base_token_behaves_as_today_plus_token(cfab_dir: Path) -> None:
    path = _project(cfab_dir) / "test-config.json"
    path.write_bytes(b"earlier content that is not even json")
    data = _accepted(cfab_dir, _valid())
    assert json.loads(path.read_text()) == _valid()
    assert data["post_cascade"]["statuses"] == {"demo": "test-config-updated"}
    assert data["post_cascade"]["extra"]["token"] == _token(path.read_bytes())


def test_R2_T34_fr6_concurrent_write_detected_inside_the_lock(
    cfab_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import cfab_cli.verbs.knowledge.testconfig as testconfig_mod

    path = _project(cfab_dir) / "test-config.json"
    path.write_bytes(b'{"seen": "by caller"}')
    caller_token = _token(path.read_bytes())
    concurrent = b'{"written": "concurrently"}'

    class _RacingTransaction(testconfig_mod.Transaction):
        def __enter__(self):
            entered = super().__enter__()
            path.write_bytes(concurrent)
            return entered

    monkeypatch.setattr(testconfig_mod, "Transaction", _RacingTransaction)
    details = _refused(cfab_dir, _valid(), "--base-token", caller_token)
    assert details["reason"] == "stale_base_token"
    assert details["current_token"] == _token(concurrent)
    assert path.read_bytes() == concurrent


def test_R2_T35_fr6_unknown_project_refused_even_with_base_token(cfab_dir: Path) -> None:
    details = _refused(cfab_dir, _valid(), "--base-token", "none", project="ghost")
    assert details["project_id"] == "ghost"
    assert details.get("reason") != "stale_base_token"


def test_R2_T36_fr6_text_says_base_token_never_the_old_token_phrase(cfab_dir: Path) -> None:
    import cfab_cli.verbs.knowledge.testconfig as testconfig_mod
    from cfab_cli.cli import cli

    help_text = CliRunner().invoke(
        cli, ["testconfig", "set", "--help"], obj={"human": False, "cfab_dir": cfab_dir}
    ).output
    source = Path(testconfig_mod.__file__).read_text(encoding="utf-8")
    pattern = re.compile(r"conflict[ _-]?token", re.I)
    assert not pattern.search(source)
    assert not pattern.search(help_text)
    assert "--base-token" in help_text
    assert "base token" in help_text


def test_fr5_non_object_payload_details_name_no_key(cfab_dir: Path) -> None:
    _project(cfab_dir)
    assert _refused(cfab_dir, [1, 2])["key"] is None


@pytest.mark.parametrize("field, value", [("source", 5), ("dest", 5), ("dest", "")])
def test_fr66_non_string_or_empty_file_fields_refused(cfab_dir: Path, field: str, value) -> None:
    _project(cfab_dir)
    assert _refused(cfab_dir, _valid(files=[_file(**{field: value})]))["field"] == field


def test_fr66_current_directory_segments_do_not_hide_a_git_destination(cfab_dir: Path) -> None:
    _project(cfab_dir)
    assert _refused(cfab_dir, _valid(files=[_file(dest="./.git/hooks/x")]))["field"] == "dest"
    duplicate = [_file(dest="ref/a"), _file(dest="ref/./a")]
    assert _refused(cfab_dir, _valid(files=duplicate))["index"] == 1
