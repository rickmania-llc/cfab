"""The runtime gives every answer of the rules file it shares with the desktop app."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from cfab_cli.sessionlib import listing, places, procs, questions, records, typed

RULES = json.loads((Path(__file__).parent / "fixtures" / "sessions_rules_1.json").read_text(encoding="utf-8"))
SID = "3f9a1c0b7d2e4f68"
GROUPS = ("places", "privacy", "alive", "records", "typed", "facts", "ends", "names")


def named(group):
    return pytest.mark.parametrize("case", RULES[group], ids=lambda case: str(case.get("case", ""))[:40])


def placed(value, root):
    return json.loads(json.dumps(value).replace("$T", str(root)).replace("$UID", str(os.getuid())))


@pytest.fixture
def made_up_processes(tmp_path, monkeypatch):
    folder = tmp_path / "proc"
    (folder / "sys/kernel/random").mkdir(parents=True)
    (folder / "sys/kernel/random/boot_id").write_text(RULES["alive"]["boot"] + "\n")
    for pid, line in RULES["alive"]["processes"].items():
        (folder / pid).mkdir()
        (folder / pid / "stat").write_text(line)
    monkeypatch.setattr(procs, "PROC", str(folder))


def test_R2_T36_no_group_of_the_rules_file_is_empty():
    assert all(RULES[group] for group in GROUPS)
    assert all(RULES["alive"][part] for part in ("processes", "cases", "records"))


@named("places")
def test_R2_T36_places(case, tmp_path, monkeypatch):
    case = placed(case, tmp_path)
    for path, mode in case["folders"].items():
        os.makedirs(path)
        os.chmod(path, int(mode, 8))
    monkeypatch.setattr(places, "SYSTEM_RUNTIME_ROOT", str(tmp_path / "system"))
    found = places.resolve(case["env"])
    assert {key: getattr(found, key) for key in case["answer"]} == case["answer"]


@named("privacy")
def test_R2_T36_privacy(case, tmp_path, monkeypatch):
    path = tmp_path / "place"
    if case["is"] == "folder":
        path.mkdir()
    elif case["is"] == "file":
        path.touch()
    elif case["is"] == "link":
        (tmp_path / "real").mkdir(mode=0o700)
        path.symlink_to(tmp_path / "real")
    if "mode" in case:
        path.chmod(int(case["mode"], 8))
    if case.get("other_user"):
        monkeypatch.setattr(places.os, "getuid", lambda uid=os.getuid(): uid + 1)
    assert places.privacy_fault(str(path)) == case["answer"]


def test_R2_T36_alive_or_gone(made_up_processes):
    for case in RULES["alive"]["cases"]:
        assert procs.alive(case["who"]) is case["answer"], case
    for case in RULES["alive"]["records"]:
        assert records.is_live(case["record"]) is case["answer"], case["case"]


@named("records")
def test_R2_T36_records(case, tmp_path):
    path = tmp_path / f"{SID}.json"
    path.write_text(case["text"], encoding="utf-8")
    try:
        found = records.Records._load(str(path), SID)
    except records.Unreadable:
        found = None
    assert known_of(found) == case["answer"]


def known_of(record):
    """What a reader may use: without the keys nobody knows, and with null as absent."""
    if record is None:
        return None
    return {key: value for key, value in record.items() if value is not None and key not in ("record_version", "future_key")}


def read_in_pieces(case, *pieces):
    reader = typed.Reader("none")
    reader.expected = set(case.get("expected", ()))
    found = [each for piece in pieces for each in reader.feed(piece, 0.0)] + reader.tick(10.0)
    joined: list[list[str]] = []
    for each in found:
        entry = [each.kind, each.data.decode("latin-1"), *([each.answers] if each.answers else [])]
        if joined and entry[0] == "key" == joined[-1][0]:
            joined[-1][1] += entry[1]
        else:
            joined.append(entry)
    return joined


@named("typed")
def test_R2_T36_typed_cut_at_every_byte(case):
    data = case["input"].encode("latin-1")
    for cut in range(len(data) + 1):
        assert read_in_pieces(case, data[:cut], data[cut:]) == case["answer"], cut
    assert read_in_pieces(case, *(data[at:at + 1] for at in range(len(data)))) == case["answer"]


@named("facts")
def test_R2_T36_facts(case):
    facts = questions.Facts(0.0)
    for kind, reply in case["replies"]:
        assert questions.REPLIES[kind].fullmatch(reply.encode("latin-1"))
        facts.take(kind, reply.encode("latin-1"))
    assert (facts.known, facts.complete) == (case["answer"], case["complete"])


def test_R2_T36_how_an_end_is_named():
    for case in RULES["ends"]:
        assert listing.how_ended(case["end"]) == case["runtime"]


def test_R2_T62_the_name_made_from_job_and_work():
    for case in RULES["names"]:
        assert records.made_name(case["record"]) == case["answer"]
