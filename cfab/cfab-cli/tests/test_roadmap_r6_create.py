"""create-roadmap."""

from __future__ import annotations

import json
import re

import pytest

from tests.roadmap_support import (
    ask, create, envelope, epic_dir, invoke, item, lane, roadmap_dir, seed, write_seed,
)

STAMP_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")


def stored(cfab_dir, slug="main"):
    return json.loads((roadmap_dir(cfab_dir, slug) / "roadmap.json").read_text(encoding="utf-8"))


def test_R3_T1_fr6_create_without_file(cfab_dir, tmp_path):
    seed(cfab_dir)
    code, env = create(cfab_dir, tmp_path)
    assert code == 0 and env["ok"] is True and env["verb"] == "create-roadmap"
    assert env["post_cascade"]["statuses"] == {"main": "active"}
    data = stored(cfab_dir)
    assert (data["name"], data["summary"], data["status"]) == ("Main", None, "active")
    assert (data["lanes"], data["items"], data["asks"]) == ([], [], [])
    log = json.loads((roadmap_dir(cfab_dir) / "log.json").read_text(encoding="utf-8"))
    assert log == {"schema_version": 1, "entries": []}
    assert not (roadmap_dir(cfab_dir) / "docs").exists()


def test_R3_T2_fr6_files_touched(cfab_dir, tmp_path):
    seed(cfab_dir)
    _code, env = create(cfab_dir, tmp_path)
    touched = env["post_cascade"]["files_touched"]
    assert len(touched) == 2
    assert touched[0].endswith("roadmaps/main/roadmap.json")
    assert touched[1].endswith("roadmaps/main/log.json")


def test_R3_T3_fr6_canonical_encoding_and_timestamps(cfab_dir, tmp_path):
    seed(cfab_dir)
    create(cfab_dir, tmp_path)
    raw = (roadmap_dir(cfab_dir) / "roadmap.json").read_bytes()
    parsed = json.loads(raw)
    assert raw == (json.dumps(parsed, indent=2) + "\n").encode("utf-8")
    assert list(parsed) == ["schema_version", "slug", "name", "summary", "status", "created_at", "updated_at",
                            "lanes", "items", "asks"]
    assert parsed["created_at"] == parsed["updated_at"] and STAMP_RE.match(parsed["created_at"])
    assert parsed["schema_version"] == 1 and parsed["slug"] == "main"


def test_R3_T6_fr6_name_and_summary_flags_win(cfab_dir, tmp_path):
    seed(cfab_dir)
    code, _env = create(cfab_dir, tmp_path, {"name": "Seed name", "summary": "Seed summary"},
                        extra=("--summary", "Flag summary"))
    assert code == 0
    data = stored(cfab_dir)
    assert (data["name"], data["summary"]) == ("Main", "Flag summary")


def test_R3_T7_fr6_seed_summary_kept(cfab_dir, tmp_path):
    seed(cfab_dir)
    create(cfab_dir, tmp_path, {"summary": "Seed summary"})
    assert stored(cfab_dir)["summary"] == "Seed summary"


def test_R3_T8_fr6_seed_status_ignored(cfab_dir, tmp_path):
    seed(cfab_dir)
    _code, env = create(cfab_dir, tmp_path, {"status": "archived"})
    assert stored(cfab_dir)["status"] == "active"
    assert env["post_cascade"]["statuses"] == {"main": "active"}


def test_R3_T9_fr6_seeded_ask_timestamps(cfab_dir, tmp_path):
    seed(cfab_dir)
    old = "2000-01-01T00:00:00Z"
    data = {"lanes": [lane()], "items": [item("A")], "asks": [ask("Q-1", opened_at=old), ask("Q-2", "answered", answer="3", opened_at=old)]}
    create(cfab_dir, tmp_path, data)
    roadmap = stored(cfab_dir)
    q1, q2 = roadmap["asks"]
    assert q1["opened_at"] == q2["opened_at"] == roadmap["created_at"]
    assert q1["closed_at"] is None and q2["closed_at"] == roadmap["created_at"]


def test_R3_T10_fr6_missing_lists_mean_empty(cfab_dir, tmp_path):
    seed(cfab_dir)
    code, _env = create(cfab_dir, tmp_path, {"name": "X"})
    assert code == 0
    data = stored(cfab_dir)
    assert (data["lanes"], data["items"], data["asks"]) == ([], [], [])


def test_R3_T11_fr6_reference_stored_in_item_spelling(cfab_dir, tmp_path):
    seed(cfab_dir)
    create(cfab_dir, tmp_path, {"lanes": [lane()], "items": [item("F4a"), item("F5", depends_on=["f4a"])]})
    assert stored(cfab_dir)["items"][1]["depends_on"] == ["F4a"]


def test_R3_T12_fr6_seed_from_stdin(cfab_dir):
    seed(cfab_dir)
    data = json.dumps({"lanes": [lane()], "items": [item("A")]})
    code, _env = invoke(cfab_dir, ["create-roadmap", "E", "main", "Main", "--roadmap-file", "-"], data)
    assert code == 0
    assert [i["id"] for i in stored(cfab_dir)["items"]] == ["A"]


def test_R3_T13_fr6_unknown_epic_lists_available(cfab_dir, tmp_path):
    seed(cfab_dir)
    registry_path = cfab_dir / "planning" / "epics.json"
    registry = json.loads(registry_path.read_text())
    registry["epics"].append({"slug": "ghost", "name": "Ghost"})
    registry_path.write_text(json.dumps(registry))
    code, env = create(cfab_dir, tmp_path, epic="nope")
    assert code == 1 and env["error"]["code"] == "PRECONDITION_ERROR"
    assert env["error"]["details"]["available_epics"] == ["E"]
    assert not epic_dir(cfab_dir, "nope").exists()


def test_R3_T15_fr6_existing_roadmap_refused(cfab_dir, tmp_path):
    seed(cfab_dir)
    create(cfab_dir, tmp_path)
    folder = roadmap_dir(cfab_dir)
    before = [(folder / n).read_bytes() for n in ("roadmap.json", "log.json")]
    code, env = create(cfab_dir, tmp_path, name="Other")
    assert code == 1 and env["error"]["code"] == "PRECONDITION_ERROR"
    assert env["error"]["details"]["reason"] == "roadmap_exists"
    assert env["error"]["details"].get("leftover") is not True
    assert [(folder / n).read_bytes() for n in ("roadmap.json", "log.json")] == before


def test_R3_T16_fr6_leftover_folder_refused(cfab_dir, tmp_path):
    seed(cfab_dir)
    backlog = roadmap_dir(cfab_dir, "old") / "docs" / "backlog.md"
    backlog.parent.mkdir(parents=True)
    backlog.write_bytes(b"# Backlog\n")
    code, env = create(cfab_dir, tmp_path, slug="old", name="Old")
    assert code == 1 and env["error"]["code"] == "PRECONDITION_ERROR"
    assert env["error"]["details"]["reason"] == "roadmap_exists"
    assert env["error"]["details"]["leftover"] is True
    assert not (roadmap_dir(cfab_dir, "old") / "roadmap.json").exists()
    assert backlog.read_bytes() == b"# Backlog\n"


def test_R3_T18_fr6_seed_with_cycle_writes_nothing(cfab_dir, tmp_path):
    seed(cfab_dir)
    data = {"lanes": [lane()], "items": [item("A", depends_on=["B"]), item("B", depends_on=["A"])]}
    code, env = create(cfab_dir, tmp_path, data)
    assert code == 1 and env["error"]["code"] == "VALIDATION_ERROR"
    details = env["error"]["details"]
    assert list(details) == ["roadmap", "problems"] and details["roadmap"] == "main"
    assert any(p["reason"] == "dependency_cycle" and p["cycle"] == ["A", "B"] for p in details["problems"])
    assert not (roadmap_dir(cfab_dir) / "roadmap.json").exists()
    assert not (roadmap_dir(cfab_dir) / "log.json").exists()


def test_R3_T19_fr6_seed_linking_missing_feature(cfab_dir, tmp_path):
    seed(cfab_dir)
    code, env = create(cfab_dir, tmp_path, {"lanes": [lane()], "items": [item("A", feature="gone")]})
    assert code == 1 and env["error"]["code"] == "VALIDATION_ERROR"
    assert any(p["path"] == "items[0].feature" and p["reason"] == "unknown_feature"
               for p in env["error"]["details"]["problems"])
    assert not (roadmap_dir(cfab_dir) / "roadmap.json").exists()


def test_R3_T20_fr6_seed_linking_existing_feature(cfab_dir, tmp_path):
    seed(cfab_dir, {"f": "ready"})
    code, _env = create(cfab_dir, tmp_path, {"lanes": [lane()], "items": [item("F1", feature="f")]})
    assert code == 0
    entry = stored(cfab_dir)["items"][0]
    assert entry["feature"] == "f" and "stub_status" not in entry


def test_R3_T21_fr6_missing_seed_file(cfab_dir, tmp_path):
    seed(cfab_dir)
    code, env = invoke(cfab_dir, ["create-roadmap", "E", "main", "Main", "--roadmap-file",
                                    str(tmp_path / "missing.json")])
    assert code == 1 and env["error"]["code"] == "PRECONDITION_ERROR"
    assert not (roadmap_dir(cfab_dir) / "roadmap.json").exists()


@pytest.mark.parametrize("text", ["{oops", "[1, 2]"])
def test_R3_T22_fr6_bad_json_seed(cfab_dir, tmp_path, text):
    seed(cfab_dir)
    code, env = create(cfab_dir, tmp_path, text)
    assert code == 1 and env["error"]["code"] == "VALIDATION_ERROR"
    assert env["error"]["details"]["reason"] == "bad_json"
    assert not (roadmap_dir(cfab_dir) / "roadmap.json").exists()


def test_R3_T23_fr6_seed_unknown_key(cfab_dir, tmp_path):
    seed(cfab_dir)
    code, env = create(cfab_dir, tmp_path, {"lanes": [lane()], "items": [item("A", horizn="now")]})
    assert code == 1 and env["error"]["code"] == "VALIDATION_ERROR"
    assert any(p["path"] == "items[0].horizn" and p["reason"] == "unknown_field"
               for p in env["error"]["details"]["problems"])


def test_R3_T24_fr5_create_roadmap_is_gated(cfab_dir):
    from cfab_cli.cli import GATE_EXEMPT_VERBS, cli, is_gated

    assert is_gated("create-roadmap")
    assert {name for name in cli.commands if is_gated(name)} == set(cli.commands) - GATE_EXEMPT_VERBS


def test_R3_T25_fr5_refusal_leaves_everything_untouched(cfab_dir, tmp_path):
    seed(cfab_dir)
    create(cfab_dir, tmp_path)
    folder = roadmap_dir(cfab_dir)
    paths = [epic_dir(cfab_dir) / "epic.json", cfab_dir / "planning" / "epics.json",
             folder / "roadmap.json", folder / "log.json"]
    before = [p.read_bytes() for p in paths]
    code, env = create(cfab_dir, tmp_path, name="Again")
    assert code == 1 and env["error"]["details"]["reason"] == "roadmap_exists"
    assert [p.read_bytes() for p in paths] == before
    leftovers = [p for p in (cfab_dir / "planning").rglob("*") if p.suffix in (".tmp", ".bak")]
    assert leftovers == []


def test_R5_T36_fr6_seed_round_trips_through_show(cfab_dir, tmp_path):
    from tests.roadmap_support import show

    seed(cfab_dir)
    data = {
        "lanes": [lane(subtitle="invoices"), lane("sms", "SMS")],
        "items": [item("F1", size="L", note="n1", brief="b1"), item("F2", depends_on=["F1"], soft_depends_on=[]),
                  item("F3", lane_id="sms", horizon="next", order=3, size="S", soft_depends_on=["F1"]),
                  item("F4", lane_id="sms", stub_status="waiting", depends_on=["F2", "F3"]),
                  item("F5", horizon="later", brief="b5")],
        "asks": [ask("Q-1", detail="d", recommendation="r", items=["F2"])],
    }
    assert create(cfab_dir, tmp_path, data)[0] == 0
    shown = show(cfab_dir)
    assert [{k: lane_[k] for k in ("id", "name", "subtitle")} for lane_ in shown["lanes"]] == [
        {"id": "billing", "name": "Billing", "subtitle": "invoices"}, {"id": "sms", "name": "SMS", "subtitle": None}]
    for seeded, entry in zip(data["items"], shown["items"], strict=True):
        for key, value in seeded.items():
            assert entry[key] == value, (seeded["id"], key)
    seeded_ask, shown_ask = data["asks"][0], shown["asks"][0]
    for key in ("id", "title", "detail", "recommendation", "items", "status"):
        assert shown_ask[key] == seeded_ask[key]
    assert shown_ask["answer"] is None


def test_R5_T37_fr6_create_token_equals_show_token(cfab_dir, tmp_path):
    from tests.roadmap_support import show

    seed(cfab_dir)
    _code, env = create(cfab_dir, tmp_path)
    assert show(cfab_dir)["token"] == env["post_cascade"]["extra"]["token"]
