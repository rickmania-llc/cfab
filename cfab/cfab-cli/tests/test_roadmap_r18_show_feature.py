"""roadmap_items and roadmap_issues on show feature and the context feature bundles."""

from __future__ import annotations

from pathlib import Path

from tests.roadmap_support import (
    create, edit_roadmap, envelope, feature_file, invoke, item, lane, roadmap_dir, seed, write_factory_run_state,
)

FEATURE = ("slug", "name", "status", "type", "size", "size_details", "frd_content", "quest_refs", "related_projects",
           "related_systems", "related_integrations", "rds", "plans", "created_at", "updated_at", "executed_at",
           "test_config", "factory_runs", "roadmap_items", "roadmap_issues", "backlog_items")
ROADMAP_ITEM = ("roadmap", "roadmap_name", "item", "title", "lane", "lane_name", "horizon", "status", "column")
ROADMAP_ISSUE = ("roadmap", "reason")


def feature_data(cfab_dir, slug="f"):
    return envelope(cfab_dir, ["show", "feature", "E", slug])["data"]


def link(cfab_dir, tmp_path, slug, name="Alpha", item_id="F4b", horizon="next", feature="f"):
    data = {"lanes": [lane()], "items": [item(item_id, horizon=horizon, feature=feature)]}
    assert create(cfab_dir, tmp_path, data, slug=slug, name=name)[0] == 0


def test_R7_T1_fr18_feature_keys_end_with_the_roadmap_fields(cfab_dir):
    seed(cfab_dir, {"f": "ready"})
    env = envelope(cfab_dir, ["show", "feature", "E", "f"])
    assert list(env) == ["ok", "verb", "data"] and env["verb"] == "show feature"
    assert tuple(env["data"]) == FEATURE
    assert env["data"]["roadmap_items"] == [] and env["data"]["roadmap_issues"] == []


def test_R7_T2_fr18_two_linking_roadmaps_by_slug(cfab_dir, tmp_path):
    seed(cfab_dir, {"f": "defined"})
    beta = {"lanes": [lane(), lane("sms", "SMS")],
            "items": [{"id": "F2", "title": "Reminders", "lane": "sms", "horizon": "later", "order": 0, "feature": "f"}]}
    alpha = {"lanes": [lane()],
             "items": [{"id": "F4b", "title": "Invoice delivery", "lane": "billing", "horizon": "next", "order": 0,
                        "feature": "f"}]}
    assert create(cfab_dir, tmp_path, beta, slug="beta", name="Beta")[0] == 0
    assert create(cfab_dir, tmp_path, alpha, slug="alpha", name="Alpha")[0] == 0
    data = feature_data(cfab_dir)
    assert [e["roadmap"] for e in data["roadmap_items"]] == ["alpha", "beta"]
    assert all(tuple(e) == ROADMAP_ITEM for e in data["roadmap_items"])
    assert data["roadmap_items"][0] == {"roadmap": "alpha", "roadmap_name": "Alpha", "item": "F4b",
                                        "title": "Invoice delivery", "lane": "billing", "lane_name": "Billing",
                                        "horizon": "next", "status": "in_planning", "column": "next"}
    assert data["roadmap_issues"] == []


def test_R7_T3_fr18_complete_reads_ready_to_run(cfab_dir, tmp_path):
    seed(cfab_dir, {"f": "complete"})
    link(cfab_dir, tmp_path, "alpha", horizon="now")
    entry = feature_data(cfab_dir)["roadmap_items"][0]
    assert (entry["status"], entry["column"]) == ("ready_to_run", "now")


def test_R7_T4_fr18_executed_reads_landed_keeping_horizon(cfab_dir, tmp_path):
    seed(cfab_dir, {"f": "complete"})
    link(cfab_dir, tmp_path, "alpha", horizon="next")
    envelope(cfab_dir, ["mark-executed", "E", "f"])
    entry = feature_data(cfab_dir)["roadmap_items"][0]
    assert (entry["status"], entry["column"], entry["horizon"]) == ("landed", "landed", "next")


def test_R7_T5_fr18_archived_reads_parked(cfab_dir, tmp_path):
    seed(cfab_dir, {"f": "archived"})
    link(cfab_dir, tmp_path, "alpha", horizon="after")
    entry = feature_data(cfab_dir)["roadmap_items"][0]
    assert (entry["status"], entry["column"]) == ("parked", "after")


def two_roadmaps(cfab_dir, tmp_path, status="ready"):
    seed(cfab_dir, {"f": status})
    link(cfab_dir, tmp_path, "alpha")
    link(cfab_dir, tmp_path, "beta", name="Beta")


def test_R7_T6_fr18_unparseable_roadmap_is_an_issue(cfab_dir, tmp_path):
    two_roadmaps(cfab_dir, tmp_path)
    (roadmap_dir(cfab_dir, "beta") / "roadmap.json").write_text("{")
    code, env = invoke(cfab_dir, ["show", "feature", "E", "f"])
    assert code == 0
    assert [e["roadmap"] for e in env["data"]["roadmap_items"]] == ["alpha"]
    assert env["data"]["roadmap_issues"] == [{"roadmap": "beta", "reason": "unreadable"}]
    assert tuple(env["data"]["roadmap_issues"][0]) == ROADMAP_ISSUE


def test_R7_T7_fr18_newer_roadmap_is_an_issue(cfab_dir, tmp_path):
    two_roadmaps(cfab_dir, tmp_path)
    edit_roadmap(cfab_dir, lambda d: d.update(schema_version=2), slug="beta")
    code, env = invoke(cfab_dir, ["show", "feature", "E", "f"])
    assert code == 0
    assert [e["roadmap"] for e in env["data"]["roadmap_items"]] == ["alpha"]
    assert env["data"]["roadmap_issues"] == [{"roadmap": "beta", "reason": "newer_schema"}]


def test_R7_T8_fr18_invalid_roadmap_is_an_issue(cfab_dir, tmp_path):
    two_roadmaps(cfab_dir, tmp_path)
    edit_roadmap(cfab_dir, lambda d: d["items"][0].update(lane="nope"), slug="beta")
    code, env = invoke(cfab_dir, ["show", "feature", "E", "f"])
    assert code == 0
    assert [e["roadmap"] for e in env["data"]["roadmap_items"]] == ["alpha"]
    assert env["data"]["roadmap_issues"] == [{"roadmap": "beta", "reason": "invalid"}]


def test_R7_T9_fr18_unlinked_broken_roadmap_still_named(cfab_dir, tmp_path):
    seed(cfab_dir, {"f": "ready"})
    assert create(cfab_dir, tmp_path, slug="beta", name="Beta")[0] == 0
    (roadmap_dir(cfab_dir, "beta") / "roadmap.json").write_text("{")
    data = feature_data(cfab_dir)
    assert data["roadmap_items"] == []
    assert data["roadmap_issues"] == [{"roadmap": "beta", "reason": "unreadable"}]


def test_R7_T10_fr18_issues_by_slug(cfab_dir, tmp_path):
    seed(cfab_dir, {"f": "ready"})
    for slug in ("zeta", "beta"):
        assert create(cfab_dir, tmp_path, slug=slug, name=slug)[0] == 0
    (roadmap_dir(cfab_dir, "zeta") / "roadmap.json").write_text("{")
    edit_roadmap(cfab_dir, lambda d: d.update(schema_version=2), slug="beta")
    assert feature_data(cfab_dir)["roadmap_issues"] == [{"roadmap": "beta", "reason": "newer_schema"},
                                                         {"roadmap": "zeta", "reason": "unreadable"}]


def test_R7_T11_fr18_non_utf8_roadmap_is_unreadable(cfab_dir, tmp_path):
    seed(cfab_dir, {"f": "ready"})
    assert create(cfab_dir, tmp_path, slug="beta", name="Beta")[0] == 0
    (roadmap_dir(cfab_dir, "beta") / "roadmap.json").write_bytes(b"\xff\xfe{}")
    code, env = invoke(cfab_dir, ["show", "feature", "E", "f"])
    assert code == 0 and {"roadmap": "beta", "reason": "unreadable"} in env["data"]["roadmap_issues"]


def test_R7_T12_fr18_empty_after_deleting_both(cfab_dir, tmp_path):
    two_roadmaps(cfab_dir, tmp_path)
    envelope(cfab_dir, ["delete-roadmap", "E", "alpha"])
    envelope(cfab_dir, ["delete-roadmap", "E", "beta"])
    data = feature_data(cfab_dir)
    assert data["roadmap_items"] == [] and data["roadmap_issues"] == []


def test_R7_T13_fr18_context_bundles_carry_both_fields(cfab_dir, tmp_path):
    two_roadmaps(cfab_dir, tmp_path, status="complete")
    (roadmap_dir(cfab_dir, "beta") / "roadmap.json").write_text("{")
    for target in ("rd", "plan", "factory"):
        bundle = envelope(cfab_dir, ["context", "feature", "E", "f", "--for", target])["data"]
        assert [e["roadmap"] for e in bundle["feature"]["roadmap_items"]] == ["alpha"], target
        assert bundle["feature"]["roadmap_issues"] == [{"roadmap": "beta", "reason": "unreadable"}], target


def test_R7_T14_fr18_unsafe_epic_gives_empty_lists(cfab_dir, tmp_path, monkeypatch):
    seed(cfab_dir, {"f": "ready"})
    from cfab_cli.views.roadmap_reader import RoadmapReader

    reader = RoadmapReader(cfab_dir)
    touched = []
    real_is_dir = Path.is_dir

    def watch(self):
        touched.append(self)
        return real_is_dir(self)

    monkeypatch.setattr(Path, "is_dir", watch)
    assert reader.items_for_feature("../x", "f", {"status": "ready"}) == ([], [])
    epics_root = (cfab_dir / "planning" / "epics").resolve()
    for path in touched:
        assert path.resolve().is_relative_to(epics_root) or path.resolve() == epics_root


def test_R7_T15_fr18_show_feature_reads_no_run_state(cfab_dir, tmp_path, monkeypatch):
    seed(cfab_dir, {"f": "complete"})
    link(cfab_dir, tmp_path, "alpha")
    write_factory_run_state(cfab_dir, "r1", status="running", epic_slug="E", feature_slug="f")
    from cfab_cli.views.roadmap_reader import RoadmapReader

    def refuse(self, epic):
        raise RuntimeError("run state read")

    monkeypatch.setattr(RoadmapReader, "_active_runs", refuse)
    code, env = invoke(cfab_dir, ["show", "feature", "E", "f"])
    assert code == 0
    assert [e["item"] for e in env["data"]["roadmap_items"]] == ["F4b"]
    assert all("factory_run" not in e for e in env["data"]["roadmap_items"])


def test_R7_T16_fr18_show_feature_writes_nothing(cfab_dir, tmp_path):
    seed(cfab_dir, {"f": "ready"})
    link(cfab_dir, tmp_path, "alpha")
    paths = [feature_file(cfab_dir, "f"), roadmap_dir(cfab_dir, "alpha") / "roadmap.json",
             roadmap_dir(cfab_dir, "alpha") / "log.json"]
    before = [p.read_bytes() for p in paths]
    feature_data(cfab_dir)
    assert [p.read_bytes() for p in paths] == before


def test_R7_T17_fr18_planning_reader_names_no_engine():
    import cfab_cli.views.planning_reader as pr

    source = Path(pr.__file__).read_text(encoding="utf-8")
    for banned in ("cfab_cli.engine", "from ...engine", "from ..engine"):
        assert banned not in source
    imports = [line for line in source.splitlines() if line.startswith(("import ", "from "))]
    assert "from .roadmap_reader import RoadmapReader" in imports
    assert [line for line in imports if "roadmap" in line] == ["from .roadmap_reader import RoadmapReader"]
