"""write-roadmap-doc and delete-roadmap-doc."""

from __future__ import annotations

import pathlib

import pytest

from tests.bundle_support import tree_without_locks
from tests.roadmap_support import (
    create, edit_roadmap, invoke, roadmap_dir, seed, token_of, write_doc,
)


@pytest.fixture
def store(cfab_dir, tmp_path):
    seed(cfab_dir)
    assert create(cfab_dir, tmp_path)[0] == 0
    return cfab_dir


def docs(cfab_dir, slug="main"):
    return roadmap_dir(cfab_dir, slug) / "docs"


def test_R4_T1_fr8_write_creates_exact_bytes(store, tmp_path):
    body = b"# Backlog \r\nline one\r\n"
    code, env = write_doc(store, tmp_path, "backlog", body)
    assert code == 0
    assert env["post_cascade"]["statuses"] == {"backlog": "created"}
    assert env["post_cascade"]["extra"] == {"created": True, "bytes": 22}
    assert (docs(store) / "backlog.md").read_bytes() == body


def test_R4_T2_fr8_second_write_replaces(store, tmp_path):
    write_doc(store, tmp_path, "backlog", b"# Old\n")
    code, env = write_doc(store, tmp_path, "backlog", b"# New\n")
    assert code == 0
    assert env["post_cascade"]["statuses"] == {"backlog": "replaced"}
    assert env["post_cascade"]["extra"] == {"created": False, "bytes": 6}
    assert (docs(store) / "backlog.md").read_bytes() == b"# New\n"


def test_R4_T3_fr8_body_from_stdin(store):
    code, _env = invoke(store, ["write-roadmap-doc", "E", "main", "notes", "--body-file", "-"], b"# Notes\n")
    assert code == 0
    assert (docs(store) / "notes.md").read_bytes() == b"# Notes\n"


def test_R4_T4_fr8_delete_removes_the_document(store, tmp_path):
    write_doc(store, tmp_path, "backlog", b"# B\n")
    write_doc(store, tmp_path, "decisions", b"# D\n")
    before = (docs(store) / "decisions.md").read_bytes()
    code, env = invoke(store, ["delete-roadmap-doc", "E", "main", "backlog"])
    assert code == 0 and env["post_cascade"]["statuses"] == {"backlog": "deleted"}
    assert not (docs(store) / "backlog.md").exists()
    assert (docs(store) / "decisions.md").read_bytes() == before


def test_R4_T5_fr8_document_verbs_keep_the_token(store, tmp_path):
    folder = roadmap_dir(store)
    pinned = [(folder / n).read_bytes() for n in ("roadmap.json", "log.json")]
    t0 = token_of(folder / "roadmap.json")
    for step in (lambda: write_doc(store, tmp_path, "backlog", b"# A\n"),
                 lambda: write_doc(store, tmp_path, "backlog", b"# B\n"),
                 lambda: invoke(store, ["delete-roadmap-doc", "E", "main", "backlog"])):
        assert step()[0] == 0
        assert [(folder / n).read_bytes() for n in ("roadmap.json", "log.json")] == pinned
        assert token_of(folder / "roadmap.json") == t0


@pytest.mark.parametrize("body", [b"", b" \n\t\r\n"])
def test_R4_T6_fr8_empty_body(store, tmp_path, body):
    code, env = write_doc(store, tmp_path, "backlog", body)
    assert code == 1 and env["error"]["code"] == "VALIDATION_ERROR"
    assert env["error"]["details"]["reason"] == "empty_body"
    assert not (docs(store) / "backlog.md").exists()


def test_R4_T7_fr8_body_not_utf8(store, tmp_path):
    code, env = write_doc(store, tmp_path, "backlog", b"# T\n\xff\xfe")
    assert code == 1 and env["error"]["code"] == "VALIDATION_ERROR"
    assert env["error"]["details"]["reason"] == "not_utf8"
    assert not (docs(store) / "backlog.md").exists()


def test_R4_T8_fr8_bad_document_names(store, tmp_path):
    write_doc(store, tmp_path, "backlog", b"# B\n")
    before = tree_without_locks(roadmap_dir(store))
    for name in ("Doc", "a.b"):
        for code, env in (write_doc(store, tmp_path, name, b"# X\n"),
                          invoke(store, ["delete-roadmap-doc", "E", "main", name])):
            assert code == 1 and env["error"]["code"] == "VALIDATION_ERROR"
            assert env["error"]["details"]["reason"] == "bad_name"
    assert tree_without_locks(roadmap_dir(store)) == before


def test_R4_T10_fr8_unknown_document_lists_available_docs(store, tmp_path):
    write_doc(store, tmp_path, "decisions", b"# D\n")
    write_doc(store, tmp_path, "backlog", b"# B\n")
    code, env = invoke(store, ["delete-roadmap-doc", "E", "main", "nope"])
    assert code == 1 and env["error"]["code"] == "PRECONDITION_ERROR"
    assert env["error"]["details"]["available_docs"] == ["backlog", "decisions"]


def test_R4_T11_fr8_newer_roadmap_refuses_document_verbs(store, tmp_path):
    write_doc(store, tmp_path, "backlog", b"# B\n")
    edit_roadmap(store, lambda d: d.update(schema_version=2))
    for code, env in (write_doc(store, tmp_path, "backlog", b"# New\n"),
                      invoke(store, ["delete-roadmap-doc", "E", "main", "backlog"])):
        assert code == 1 and env["error"]["code"] == "PRECONDITION_ERROR"
        assert env["error"]["details"]["reason"] == "newer_schema"
        assert "update cfab on this machine" in env["error"]["message"]
    assert (docs(store) / "backlog.md").read_bytes() == b"# B\n"


def test_R4_T12_fr8_missing_body_file(store, tmp_path):
    code, env = invoke(store, ["write-roadmap-doc", "E", "main", "backlog", "--body-file", str(tmp_path / "none.md")])
    assert code == 1 and env["error"]["code"] == "PRECONDITION_ERROR"
    assert not (docs(store) / "backlog.md").exists()


def test_R4_T13_fr8_removal_oserror_is_io_error(store, tmp_path, monkeypatch):
    write_doc(store, tmp_path, "backlog", b"# B\n")
    target = docs(store) / "backlog.md"
    real_unlink = pathlib.Path.unlink

    def failing_unlink(self, *args, **kwargs):
        if self == target:
            raise PermissionError("denied")
        return real_unlink(self, *args, **kwargs)

    monkeypatch.setattr(pathlib.Path, "unlink", failing_unlink)
    code, env = invoke(store, ["delete-roadmap-doc", "E", "main", "backlog"])
    assert code == 2 and env["error"]["code"] == "IO_ERROR"
    assert env["error"]["details"]["path"].endswith("docs/backlog.md")
    assert "Traceback" not in str(env)
