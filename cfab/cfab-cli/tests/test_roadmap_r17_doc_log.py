"""show roadmap-doc and show roadmap-log."""

from __future__ import annotations

import re

import pytest

from tests.bundle_support import tree_without_locks
from tests.roadmap_support import append_log, create, envelope, invoke, roadmap_dir, seed, write_doc

STAMP_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
LOG_ENTRY = ("seq", "at", "by", "summary", "changes", "items", "docs", "absorbed", "status_snapshot")


@pytest.fixture
def store(cfab_dir, tmp_path):
    seed(cfab_dir)
    assert create(cfab_dir, tmp_path)[0] == 0
    return cfab_dir


def three_entries(store, tmp_path):
    for summary in ("one", "two", "three"):
        assert append_log(store, tmp_path, {"summary": summary})[0] == 0


def seqs(data):
    return [entry["seq"] for entry in data["entries"]]


def test_R6_T1_fr17_document_body_round_trips(store, tmp_path):
    write_doc(store, tmp_path, "backlog", b"# Backlog \r\nline one\r\n")
    code, env = invoke(store, ["show", "roadmap-doc", "E", "main", "backlog"])
    assert code == 0
    data = env["data"]
    assert data["body"] == "# Backlog \r\nline one\r\n"
    assert (data["name"], data["title"], data["bytes"]) == ("backlog", "Backlog", 22)


def test_R6_T2_fr17_document_keys_and_types(store, tmp_path):
    write_doc(store, tmp_path, "backlog", b"# B\n")
    data = envelope(store, ["show", "roadmap-doc", "E", "main", "backlog"])["data"]
    assert tuple(data) == ("name", "title", "bytes", "updated_at", "body")
    assert type(data["bytes"]) is int and STAMP_RE.match(data["updated_at"])


def test_R6_T3_fr17_non_utf8_decoded_with_replacement(store):
    docs = roadmap_dir(store) / "docs"
    docs.mkdir()
    (docs / "raw.md").write_bytes(b"# T\n\xff\n")
    code, env = invoke(store, ["show", "roadmap-doc", "E", "main", "raw"])
    assert code == 0 and env["data"]["body"] == "# T\n�\n"


def test_R6_T4_fr17_unknown_document(store, tmp_path):
    write_doc(store, tmp_path, "backlog", b"# B\n")
    write_doc(store, tmp_path, "decisions", b"# D\n")
    for name in ("nope", "Doc"):
        code, env = invoke(store, ["show", "roadmap-doc", "E", "main", name])
        assert code == 1 and env["error"]["code"] == "VALIDATION_ERROR"
        assert env["error"]["details"]["available_docs"] == ["backlog", "decisions"]


def test_R6_T5_fr17_log_newest_first(store, tmp_path):
    three_entries(store, tmp_path)
    data = envelope(store, ["show", "roadmap-log", "E", "main"])["data"]
    assert tuple(data) == ("total", "entries")
    assert data["total"] == 3 and seqs(data) == [3, 2, 1]
    for entry in data["entries"]:
        assert tuple(entry) == LOG_ENTRY


def test_R6_T6_fr17_limit_two(store, tmp_path):
    three_entries(store, tmp_path)
    data = envelope(store, ["show", "roadmap-log", "E", "main", "--limit", "2"])["data"]
    assert seqs(data) == [3, 2] and data["total"] == 3


def test_R6_T7_fr17_limit_one_and_above_total(store, tmp_path):
    three_entries(store, tmp_path)
    one = envelope(store, ["show", "roadmap-log", "E", "main", "--limit", "1"])["data"]
    ten = envelope(store, ["show", "roadmap-log", "E", "main", "--limit", "10"])["data"]
    assert (seqs(one), one["total"]) == ([3], 3)
    assert (seqs(ten), ten["total"]) == ([3, 2, 1], 3)


def test_R6_T8_fr17_limit_zero_is_usage_error(store, tmp_path):
    three_entries(store, tmp_path)
    code, env = invoke(store, ["show", "roadmap-log", "E", "main", "--limit", "0"])
    assert code == 5 and env["error"]["code"] == "USAGE_ERROR"


def test_R6_T9_fr17_unreadable_log(store):
    (roadmap_dir(store) / "log.json").write_text("{")
    code, env = invoke(store, ["show", "roadmap-log", "E", "main"])
    assert code == 1 and env["error"]["code"] == "INTEGRITY_ERROR"
    assert env["error"]["details"]["reason"] == "log_unreadable"


def test_R6_T10_fr17_missing_log_reads_empty(store):
    (roadmap_dir(store) / "log.json").unlink()
    assert envelope(store, ["show", "roadmap-log", "E", "main"])["data"] == {"total": 0, "entries": []}


def test_R6_T11_fr17_views_need_no_valid_roadmap(store, tmp_path):
    write_doc(store, tmp_path, "backlog", b"# B\n")
    append_log(store, tmp_path, {"summary": "one"})
    append_log(store, tmp_path, {"summary": "two"})
    (roadmap_dir(store) / "roadmap.json").write_text("{")
    assert envelope(store, ["show", "roadmap-doc", "E", "main", "backlog"])["data"]["body"] == "# B\n"
    assert seqs(envelope(store, ["show", "roadmap-log", "E", "main"])["data"]) == [2, 1]


def test_R6_T12_fr17_leftover_folder_is_not_a_roadmap(store):
    old = roadmap_dir(store, "old")
    (old / "docs").mkdir(parents=True)
    (old / "docs" / "backlog.md").write_text("# B\n")
    (old / "log.json").write_text('{"schema_version": 1, "entries": []}')
    for args in (["show", "roadmap-doc", "E", "old", "backlog"], ["show", "roadmap-log", "E", "old"]):
        code, env = invoke(store, args)
        assert code == 1 and env["error"]["code"] == "VALIDATION_ERROR"
        assert env["error"]["details"]["available_roadmaps"] == ["main"]


def test_R6_T13_fr17_views_write_nothing(store, tmp_path):
    write_doc(store, tmp_path, "backlog", b"# B\n")
    append_log(store, tmp_path, {"summary": "one"})
    before = tree_without_locks(store)
    invoke(store, ["show", "roadmap-doc", "E", "main", "backlog"])
    invoke(store, ["show", "roadmap-log", "E", "main"])
    assert tree_without_locks(store) == before


def test_R6_T37_fr17_newer_log_is_reported_by_every_read(store, tmp_path):
    three_entries(store, tmp_path)
    (roadmap_dir(store) / "log.json").write_text('{"schema_version": 2, "entries": [{"seq": 1, "at": "x", "summary": "s"}]}')
    code, env = invoke(store, ["show", "roadmap-log", "E", "main"])
    assert code == 1 and env["error"]["code"] == "INTEGRITY_ERROR"
    assert env["error"]["details"]["reason"] == "newer_schema"
    assert "update cfab on this machine" in env["error"]["message"]
    data = envelope(store, ["show", "roadmap", "E", "main"])["data"]
    assert {"item": None, "reason": "log_unreadable"} in data["issues"]
    assert data["log_count"] == 0 and data["latest_log"] is None
    code, env = invoke(store, ["validate"])
    assert code == 1
    assert any(i.startswith("epic/E/roadmap/main: log.json unreadable: newer_schema") for i in env["result"]["issues"])
