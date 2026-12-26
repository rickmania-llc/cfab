"""Absolute paths in exported knowledge become project-id citations; unmappable ones are residue."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.bundle_support import (  # noqa: F401
    clean_bundle_env, envelope, export, project_dir, put_text, read_zip, seed_integration, seed_planning,
    write_json_file, write_local_config, write_registry, zip_manifest,
)

LEGACY = "/home/dev/old/alpha-repo"
STRANGER = "/home/stranger/other/x.py"


@pytest.fixture
def roots(cfab_dir: Path, tmp_path: Path) -> Path:
    root = tmp_path / "roots"
    (root / "alpha-repo").mkdir(parents=True)
    (root / "beta-repo").mkdir(parents=True)
    write_local_config(tmp_path, [str(root)])
    write_registry(cfab_dir, [{"id": "alpha", "path": "alpha-repo"}, {"id": "beta", "path": "beta-repo"}],
                   legacy_roots={"alpha": LEGACY})
    put_text(project_dir(cfab_dir, "alpha") / "overview.md", "# Alpha\n")
    put_text(project_dir(cfab_dir, "beta") / "overview.md", "# Beta\n")
    return root


@pytest.fixture
def out(tmp_path: Path) -> Path:
    (tmp_path / "out").mkdir()
    return tmp_path / "out" / "b.zip"


def _overview(cfab_dir: Path, text: str) -> None:
    put_text(project_dir(cfab_dir, "alpha") / "overview.md", text)


def _bundled(out: Path, rel: str = "overview.md") -> str:
    return read_zip(out)[f"projects/alpha/knowledge/{rel}"].decode()


def test_R12_T1_fr9_resolved_root_path_becomes_citation(cfab_dir: Path, roots: Path, out: Path):
    _overview(cfab_dir, f"see {roots}/alpha-repo/src/app.py:42 for details\n")
    assert export(cfab_dir, out, "--projects", "alpha").exit_code == 0
    assert "see alpha:src/app.py:42 for details" in _bundled(out)


def test_R12_T2_fr9_legacy_root_path_maps_too(cfab_dir: Path, roots: Path, out: Path):
    _overview(cfab_dir, f"{LEGACY}/src/app.py\n")
    assert export(cfab_dir, out, "--projects", "alpha").exit_code == 0
    text = _bundled(out)
    assert "alpha:src/app.py" in text and LEGACY not in text


def _path_map(pairs):
    from cfab_cli.engine.prose_paths import PathMap

    return PathMap.from_pairs(pairs, Path("/home/dev"))


def test_R12_T3_fr9_from_pairs_gives_a_project_several_roots():
    path_map = _path_map([("alpha", "/r1/alpha-repo"), ("alpha", "/r2/alpha-repo")])
    assert path_map.map_token("/r1/alpha-repo/a.py") == ("alpha", "alpha:a.py")
    assert path_map.map_token("/r2/alpha-repo/b.py") == ("alpha", "alpha:b.py")


def test_R12_T4_fr9_from_pairs_keeps_longest_root_wins():
    path_map = _path_map([("outer", "/w/src"), ("alpha", "/w/src/alpha-repo")])
    assert path_map.map_token("/w/src/alpha-repo/x.py") == ("alpha", "alpha:x.py")


def test_R12_T5_fr9_constructor_behaves_as_before():
    from cfab_cli.engine.prose_paths import PathMap

    assert PathMap({"alpha": "/r1/alpha-repo"}, Path("/home/dev")).map_token("/r1/alpha-repo/x.py") == \
        ("alpha", "alpha:x.py")


def test_R12_T6_fr9_unselected_registered_project_root_still_maps(cfab_dir: Path, roots: Path, out: Path):
    _overview(cfab_dir, f"{roots}/beta-repo/lib.py\n")
    result = export(cfab_dir, out, "--projects", "alpha")
    assert result.exit_code == 0, result.stdout
    assert "beta:lib.py" in _bundled(out)
    assert envelope(result)["data"]["residue"] == []


def test_R12_T7_fr9_rewrite_counts_per_project_and_total(cfab_dir: Path, roots: Path, out: Path):
    _overview(cfab_dir, f"{roots}/alpha-repo/a.py and {LEGACY}/b.py\n")
    put_text(project_dir(cfab_dir, "alpha") / "code-map" / "index.md", f"{roots}/alpha-repo/c.py\n")
    data = envelope(export(cfab_dir, out, "--projects", "alpha"))["data"]
    assert data["projects"][0]["rewrites"] == 3
    assert data["rewrites_total"] == 3


def test_R12_T8_fr9_clean_store_reports_zero_rewrites(cfab_dir: Path, roots: Path, out: Path):
    data = envelope(export(cfab_dir, out, "--projects", "alpha"))["data"]
    assert data["rewrites_total"] == 0 and data["projects"][0]["rewrites"] == 0


def _residue_overview(cfab_dir: Path) -> None:
    _overview(cfab_dir, f"# Alpha\n\n{STRANGER}\n")


def test_R12_T9_fr9_residue_without_flag_fails_with_details(cfab_dir: Path, roots: Path, out: Path):
    _residue_overview(cfab_dir)
    result = export(cfab_dir, out, "--projects", "alpha")
    assert result.exit_code == 1
    error = envelope(result)["error"]
    assert error["code"] == "VALIDATION_ERROR"
    assert {"file": "knowledge/projects/alpha/overview.md", "line": 3, "path": STRANGER} in error["details"]["residue"]
    assert not out.exists() and list(out.parent.iterdir()) == []


def test_R12_T10_fr9_residue_with_flag_succeeds_and_is_reported(cfab_dir: Path, roots: Path, out: Path):
    _residue_overview(cfab_dir)
    result = export(cfab_dir, out, "--projects", "alpha", "--allow-residue")
    assert result.exit_code == 0, result.stdout
    assert {"file": "knowledge/projects/alpha/overview.md", "line": 3, "path": STRANGER} in \
        envelope(result)["data"]["residue"]
    assert STRANGER in _bundled(out)


def _many_residue(cfab_dir: Path, count: int) -> None:
    _overview(cfab_dir, "".join(f"/home/stranger/f{i}.py\n" for i in range(count)))


def test_R12_T11_fr9_residue_is_capped_at_500(cfab_dir: Path, roots: Path, out: Path):
    _many_residue(cfab_dir, 501)
    data = envelope(export(cfab_dir, out, "--projects", "alpha", "--allow-residue"))["data"]
    assert len(data["residue"]) == 500 and data["residue_count"] == 501 and data["residue_truncated"] is True


def test_R12_T12_fr9_exactly_500_residue_entries_are_not_truncated(cfab_dir: Path, roots: Path, out: Path):
    _many_residue(cfab_dir, 500)
    data = envelope(export(cfab_dir, out, "--projects", "alpha", "--allow-residue"))["data"]
    assert len(data["residue"]) == 500 and data["residue_count"] == 500 and data["residue_truncated"] is False


def test_R12_T13_fr9_index_json_strings_rewritten_with_key_order(cfab_dir: Path, roots: Path, out: Path):
    write_json_file(project_dir(cfab_dir, "alpha") / "index.json",
                    {"components": [{"source": f"{roots}/alpha-repo/src/a.py", "name": "A"}], "files": []})
    assert export(cfab_dir, out, "--projects", "alpha").exit_code == 0
    index = json.loads(_bundled(out, "index.json"))
    assert index["components"][0]["source"] == "alpha:src/a.py"
    assert list(index) == ["components", "files"]
    assert list(index["components"][0]) == ["source", "name"]


def test_R12_T14_fr9_integration_document_is_rewritten(cfab_dir: Path, roots: Path, out: Path):
    seed_integration(cfab_dir, "alpha-beta", ["alpha", "beta"], doc=f"# AB\n\n{roots}/alpha-repo/api.py\n")
    assert export(cfab_dir, out, "--projects", "alpha,beta").exit_code == 0
    assert "alpha:api.py" in read_zip(out)["integrations/alpha-beta.md"].decode()


def test_R12_T15_fr9_planning_with_unmappable_path_exports_without_flag(cfab_dir: Path, roots: Path, out: Path):
    seed_planning(cfab_dir)
    rel = "epics/e1/quests/q1/shards/s1.md"
    put_text(cfab_dir / "planning" / rel, f"# Shard\n\n{STRANGER}\n")
    result = export(cfab_dir, out, "--projects", "alpha", "--include-planning")
    assert result.exit_code == 0, result.stdout
    assert envelope(result)["data"]["residue"] == []
    assert read_zip(out)[f"planning/{rel}"] == (cfab_dir / "planning" / rel).read_bytes()


def test_R12_T16_fr9_content_hash_is_over_the_rewritten_copy(cfab_dir: Path, roots: Path, out: Path):
    from cfab_cli.engine import bundle

    _overview(cfab_dir, f"{roots}/alpha-repo/a.py\n")
    assert export(cfab_dir, out, "--projects", "alpha").exit_code == 0
    recorded = zip_manifest(out)["projects"][0]["content_hash"]
    assert recorded == bundle.bundle_project_hash(read_zip(out), "alpha")
    assert recorded != bundle.project_hash(project_dir(cfab_dir, "alpha"))


def test_R12_T17_fr9_rewriting_never_touches_the_store(cfab_dir: Path, roots: Path, out: Path):
    alpha = project_dir(cfab_dir, "alpha")
    _overview(cfab_dir, f"{roots}/alpha-repo/a.py and {LEGACY}/b.py\n")
    put_text(alpha / "code-map" / "index.md", f"{roots}/alpha-repo/c.py\n")
    write_json_file(alpha / "index.json", {"files": [{"source": f"{roots}/alpha-repo/d.py"}]})
    paths = [alpha / "overview.md", alpha / "code-map" / "index.md", alpha / "index.json"]
    before = [p.read_bytes() for p in paths]
    assert export(cfab_dir, out, "--projects", "alpha").exit_code == 0
    assert [p.read_bytes() for p in paths] == before


def test_R12_T18_fr9_unmappable_index_json_string_is_residue(cfab_dir: Path, roots: Path, out: Path):
    write_json_file(project_dir(cfab_dir, "alpha") / "index.json", {"files": [{"source": "/home/stranger/y.py"}]})
    result = export(cfab_dir, out, "--projects", "alpha")
    assert result.exit_code == 1
    residue = envelope(result)["error"]["details"]["residue"]
    assert any(r["file"] == "knowledge/projects/alpha/index.json" and r["path"] == "/home/stranger/y.py"
               for r in residue)
