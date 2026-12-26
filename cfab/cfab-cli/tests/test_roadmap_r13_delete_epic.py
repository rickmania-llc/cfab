"""delete-epic removes the epic's roadmaps."""

from __future__ import annotations

import json

from tests.roadmap_support import create, epic_dir, invoke, roadmap_dir, seed


def test_R10_T15_fr13_epic_with_only_roadmaps(cfab_dir, tmp_path):
    seed(cfab_dir)
    for slug in ("zeta", "alpha"):
        assert create(cfab_dir, tmp_path, slug=slug, name=slug)[0] == 0
    code, env = invoke(cfab_dir, ["delete-epic", "E"])
    assert code == 0 and env["post_cascade"]["extra"]["roadmaps_removed"] == ["alpha", "zeta"]
    assert not epic_dir(cfab_dir).exists()
    registry = json.loads((cfab_dir / "planning" / "epics.json").read_text())
    assert "E" not in [e["slug"] for e in registry["epics"]]


def test_R10_T16_fr13_epic_with_a_feature_still_refused(cfab_dir, tmp_path):
    seed(cfab_dir, {"f": "ready"})
    create(cfab_dir, tmp_path)
    before = [(roadmap_dir(cfab_dir) / n).read_bytes() for n in ("roadmap.json", "log.json")]
    code, env = invoke(cfab_dir, ["delete-epic", "E"])
    assert code == 1 and env["error"]["code"] == "PRECONDITION_ERROR"
    assert [(roadmap_dir(cfab_dir) / n).read_bytes() for n in ("roadmap.json", "log.json")] == before


def test_R10_T17_fr13_no_roadmaps(cfab_dir):
    seed(cfab_dir)
    code, env = invoke(cfab_dir, ["delete-epic", "E"])
    assert code == 0 and env["post_cascade"]["extra"]["roadmaps_removed"] == []


def test_R10_T18_fr13_leftover_removed_but_not_listed(cfab_dir, tmp_path):
    seed(cfab_dir)
    create(cfab_dir, tmp_path)
    (roadmap_dir(cfab_dir, "old") / "docs").mkdir(parents=True)
    code, env = invoke(cfab_dir, ["delete-epic", "E"])
    assert code == 0 and env["post_cascade"]["extra"]["roadmaps_removed"] == ["main"]
    assert not epic_dir(cfab_dir).exists()
