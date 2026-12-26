"""The canonical content hash over (path, bytes) pairs."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

import pytest

from tests.bundle_support import clean_bundle_env  # noqa: F401

pytestmark = pytest.mark.usefixtures("cfab_dir")


def _b():
    from cfab_cli.engine import bundle

    return bundle


def _expected(path: bytes, data: bytes) -> str:
    inner = hashlib.sha256(data).hexdigest().encode()
    return "sha256:" + hashlib.sha256(path + b"\x00" + inner + b"\n").hexdigest()


def test_R3_T1_fr2_hash_follows_formula():
    result = _b().content_hash([("a.md", b"x")])
    assert result == _expected(b"a.md", b"x")
    assert re.fullmatch(r"sha256:[0-9a-f]{64}", result)


def test_R3_T2_fr2_order_independent():
    pairs = [("b.md", b"two"), ("a.md", b"one"), ("code-map/index.md", b"three")]
    assert _b().content_hash(pairs) == _b().content_hash(list(reversed(pairs)))


def test_R3_T3_fr2_reformatted_json_hashes_equal():
    one = [("index.json", b'{\n  "b": 1,\n  "a": [1, 2]\n}\n')]
    two = [("index.json", b'{"a":[1,2],"b":1}')]
    assert _b().content_hash(one) == _b().content_hash(two)


def test_R3_T4_fr2_json_normalization_keeps_non_ascii_literal():
    escaped = [("index.json", b'{"name": "caf\\u00e9"}')]
    literal = [("index.json", '{"name": "café"}'.encode("utf-8"))]
    assert _b().content_hash(escaped) == _b().content_hash(literal)


def test_R3_T5_fr2_one_changed_byte_changes_hash():
    assert _b().content_hash([("overview.md", b"hello")]) != _b().content_hash([("overview.md", b"hellp")])


def test_R3_T6_fr2_same_bytes_different_path_change_hash():
    assert _b().content_hash([("a.md", b"same")]) != _b().content_hash([("b.md", b"same")])


def test_R3_T7_fr2_unparseable_json_hashed_raw():
    assert _b().content_hash([("index.json", b'{"a":')]) == _expected(b"index.json", b'{"a":')


def test_R3_T8_fr2_empty_input_is_sha256_of_nothing():
    assert _b().content_hash([]) == "sha256:e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"


def test_R3_T9_fr2_project_hash_relative_to_knowledge_dir(tmp_path: Path):
    project = tmp_path / "knowledge" / "projects" / "alpha"
    (project / "code-map").mkdir(parents=True)
    (project / "overview.md").write_bytes(b"o")
    (project / "code-map" / "index.md").write_bytes(b"c")
    result = _b().project_hash(project)
    assert result == _b().content_hash([("overview.md", b"o"), ("code-map/index.md", b"c")])
    assert result != _b().content_hash([
        ("knowledge/projects/alpha/overview.md", b"o"),
        ("knowledge/projects/alpha/code-map/index.md", b"c"),
    ])


def test_R3_T10_fr2_project_hash_leaves_out_project_json():
    entries = {
        "projects/alpha/project.json": json.dumps({"id": "alpha", "display_name": "A"}).encode(),
        "projects/alpha/knowledge/overview.md": b"o",
        "projects/alpha/knowledge/code-map/index.md": b"c",
    }
    before = _b().bundle_project_hash(entries, "alpha")
    entries["projects/alpha/project.json"] = json.dumps({"id": "alpha", "display_name": "B"}).encode()
    assert _b().bundle_project_hash(entries, "alpha") == before
    assert before == _b().content_hash([("overview.md", b"o"), ("code-map/index.md", b"c")])


def test_R3_T11_fr2_integration_hash_covers_entry_and_markdown():
    entry = {"id": "alpha-beta", "projects": ["alpha", "beta"], "type": "rest_api"}
    result = _b().integration_hash("alpha-beta", entry, b"# AB")
    assert result == _b().content_hash([("entry.json", json.dumps(entry).encode()), ("alpha-beta.md", b"# AB")])
    other = {"id": "alpha-gamma", "projects": ["alpha", "gamma"], "type": "grpc"}
    _b().integration_hash("alpha-gamma", other, b"# AG changed")
    assert _b().integration_hash("alpha-beta", entry, b"# AB") == result
