"""Roadmap writes: locking, atomicity and the token a write returns."""

from __future__ import annotations

import json

import pytest

from tests.bundle_support import set_lock_timeout
from tests.index_engine_support import Held, cli_process, run_workers
from tests.roadmap_support import (
    create, epic_dir, invoke, item, lane, roadmap_dir, seed, show,
)


def _store(cfab_dir, tmp_path):
    seed(cfab_dir)
    assert create(cfab_dir, tmp_path, {"lanes": [lane()], "items": [item("A"), item("B")]})[0] == 0
    return roadmap_dir(cfab_dir) / "roadmap.json"


def test_R8_T33_fr5_concurrent_refines_with_one_token(cfab_dir, tmp_path):
    path = _store(cfab_dir, tmp_path)
    data = show(cfab_dir)
    inputs = []
    for name in ("First", "Second"):
        variant = json.loads(json.dumps(data))
        variant["name"] = name
        inputs.append(json.dumps(variant))

    def job(text):
        return lambda: cli_process("refine-roadmap", "E", "main", "--roadmap-file", "-", "--base-token", data["token"],
                                   input=text)

    results = run_workers([job(text) for text in inputs])
    codes = sorted(code for code, _env in results)
    assert codes == [0, 1]
    loser = next(env for code, env in results if code == 1)
    assert loser["error"]["details"]["reason"] == "stale_base_token"
    winner = next(i for i, (code, _env) in enumerate(results) if code == 0)
    assert json.loads(path.read_text())["name"] == ("First", "Second")[winner]


def test_R8_T34_fr5_racing_write_before_the_lock(cfab_dir, tmp_path, monkeypatch):
    path = _store(cfab_dir, tmp_path)
    data = show(cfab_dir)
    racing = path.read_bytes().replace(b'"Main"', b'"Racer"')
    from cfab_cli.verbs.planning import roadmap

    # The racing write lands while the lock is being taken, before the verb's own read of the file.
    class RacingTransaction(roadmap.Transaction):
        def __enter__(self):
            path.write_bytes(racing)
            return super().__enter__()

    monkeypatch.setattr(roadmap, "Transaction", RacingTransaction)
    code, env = invoke(cfab_dir, ["refine-roadmap", "E", "main", "--roadmap-file", "-", "--base-token",
                                    data["token"]], json.dumps(data))
    assert code == 1 and env["error"]["details"]["reason"] == "stale_base_token"
    assert path.read_bytes() == racing


def test_R8_T35_fr5_held_lock_is_lock_timeout(cfab_dir, tmp_path, monkeypatch):
    path = _store(cfab_dir, tmp_path)
    data = show(cfab_dir)
    before = path.read_bytes()
    set_lock_timeout(monkeypatch, 0.2)
    held = Held(epic_dir(cfab_dir) / "epic.json")
    try:
        code, env = invoke(cfab_dir, ["refine-roadmap", "E", "main", "--roadmap-file", "-"], json.dumps(data))
    finally:
        held.release()
    assert code == 4 and env["error"]["code"] == "LOCK_TIMEOUT"
    assert path.read_bytes() == before


def test_R9_T4_fr5_linked_roadmap_token_matches_the_file(cfab_dir, tmp_path):
    from tests.roadmap_support import token_of

    path = _store(cfab_dir, tmp_path)
    assert invoke(cfab_dir, ["create-feature", "E", "f", "F", "--roadmap-item", "main/B"])[0] == 0
    assert show(cfab_dir)["token"] == token_of(path)
    raw = path.read_bytes()
    assert raw == (json.dumps(json.loads(raw), indent=2) + "\n").encode("utf-8")


def test_R10_T14_fr5_commit_failure_on_the_second_target(cfab_dir, tmp_path, monkeypatch):
    import os

    from tests.roadmap_support import feature_file

    seed(cfab_dir, {"f": "ready"})
    assert create(cfab_dir, tmp_path, {"lanes": [lane()], "items": [item("F4b", feature="f")]})[0] == 0
    folder = roadmap_dir(cfab_dir)
    paths = [folder / "roadmap.json", folder / "log.json", epic_dir(cfab_dir) / "epic.json"]
    before = [p.read_bytes() for p in paths]
    real_replace = os.replace
    renames = []

    # Fail only the second temp-file rename of the commit; the rollback's own renames still go through.
    def failing_replace(src, dst, *args, **kwargs):
        if str(src).endswith(".tmp"):
            renames.append(dst)
            if len(renames) == 2:
                raise OSError("disk full")
        return real_replace(src, dst, *args, **kwargs)

    monkeypatch.setattr(os, "replace", failing_replace)
    code, _env = invoke(cfab_dir, ["delete-feature", "E", "f"])
    monkeypatch.setattr(os, "replace", real_replace)
    assert code != 0
    assert [p.read_bytes() for p in paths] == before
    assert feature_file(cfab_dir, "f").is_file()


def test_R3_T47_fr5_every_refusal_but_an_unknown_epic_waits_for_the_lock(cfab_dir, tmp_path, monkeypatch):
    _store(cfab_dir, tmp_path)
    set_lock_timeout(monkeypatch, 0.2)
    calls = [
        (["create-roadmap", "E", "Bad", "B"], None),
        (["refine-roadmap", "E", "main", "--roadmap-file", "-"], "{"),
        (["write-roadmap-doc", "E", "main", "notes", "--body-file", "-"], ""),
        (["write-roadmap-doc", "E", "main", "Bad", "--body-file", "-"], "# x\n"),
        (["delete-roadmap-doc", "E", "main", "Bad"], None),
        (["append-roadmap-log", "E", "main", "--entry-file", "-"], '{"summary": ""}'),
        (["delete-roadmap", "E", "Bad"], None),
    ]
    held = Held(epic_dir(cfab_dir) / "epic.json")
    try:
        results = [invoke(cfab_dir, args, stdin) for args, stdin in calls]
        unknown = invoke(cfab_dir, ["refine-roadmap", "nope", "main", "--roadmap-file", "-"], "{")
    finally:
        held.release()
    for (args, _stdin), (code, env) in zip(calls, results):
        assert code == 4 and env["error"]["code"] == "LOCK_TIMEOUT", (args, env)
    assert unknown[0] == 1 and unknown[1]["error"]["details"]["available_epics"] == ["E"]


def test_R3_T4_fr6_token_matches_file(cfab_dir, tmp_path):
    import hashlib
    import re

    seed(cfab_dir)
    _code, env = create(cfab_dir, tmp_path)
    token = env["post_cascade"]["extra"]["token"]
    on_disk = (roadmap_dir(cfab_dir) / "roadmap.json").read_bytes()
    assert token == "sha256:" + hashlib.sha256(on_disk).hexdigest()
    assert re.match(r"^sha256:[0-9a-f]{64}$", token)


def test_R8_T2_fr7_extra_token_matches_the_file(cfab_dir, tmp_path):
    from tests.roadmap_support import ask, refine, token_of, write_doc

    seed(cfab_dir, {"f": "ready"})
    data = {
        "lanes": [lane(subtitle="invoices"), lane("sms", "SMS")],
        "items": [item("F1", feature="f", size="L"), item("F2", note="n"), item("F3", lane_id="sms"),
                  item("F4b", depends_on=["F1"]), item("F5", horizon="next", brief="b")],
        "asks": [ask("Q-1", items=["F5"]), ask("Q-2", "answered", answer="yes")],
    }
    assert create(cfab_dir, tmp_path, data)[0] == 0
    write_doc(cfab_dir, tmp_path, "backlog", b"# B\n")
    data = show(cfab_dir)
    data["items"][1]["note"] = "changed"
    _code, env = refine(cfab_dir, data)
    extra = env["post_cascade"]["extra"]
    assert set(extra) == {"token", "diff"}
    assert extra["token"] == token_of(roadmap_dir(cfab_dir) / "roadmap.json") and extra["token"] != data["token"]


@pytest.mark.parametrize("args,stdin", [
    (["create-roadmap", "E", "new", "New", "--roadmap-file", "-"], "{}"),
    (["refine-roadmap", "E", "main", "--roadmap-file", "-"], None),
    (["write-roadmap-doc", "E", "main", "notes", "--body-file", "-"], "# N\n"),
    (["append-roadmap-log", "E", "main", "--entry-file", "-"], '{"summary": "s"}'),
])
def test_R3_T48_fr5_input_is_read_before_the_lock_is_taken(cfab_dir, tmp_path, monkeypatch, args, stdin):
    import importlib

    _store(cfab_dir, tmp_path)
    if stdin is None:
        stdin = json.dumps(show(cfab_dir))
    module = importlib.import_module("cfab_cli.verbs.planning.roadmap")
    events = []
    real_read, real_txn = module.read_source_bytes, module.Transaction

    class Recording(real_txn):
        def __enter__(self):
            events.append("lock")
            return super().__enter__()

    def reading(*a, **k):
        events.append("read")
        return real_read(*a, **k)

    monkeypatch.setattr(module, "read_source_bytes", reading)
    monkeypatch.setattr(module, "Transaction", Recording)
    code, env = invoke(cfab_dir, args, stdin)
    assert code == 0, env
    assert events == ["read", "lock"]
