"""list roadmaps."""

from __future__ import annotations

from tests.roadmap_support import (
    append_log, ask, create, edit_roadmap, envelope, invoke, item, lane, roadmap_dir, seed, show, write_doc,
    write_factory_run_state,
)

LIST_VALID = ("epic", "slug", "name", "summary", "status", "created_at", "updated_at", "last_activity_at", "counts",
              "latest_log", "documents", "valid")
LIST_INVALID = ("epic", "slug", "valid", "problems")
PROBLEM = ("path", "reason", "message")


def listing(cfab_dir, *args):
    return envelope(cfab_dir, ["list", "roadmaps", *args])


def test_R5_T39_fr16_registry_order_then_slug(cfab_dir, tmp_path):
    seed(cfab_dir, epic="beta")
    seed(cfab_dir, epic="alpha")
    for epic, slug in (("beta", "z"), ("alpha", "b"), ("alpha", "a")):
        assert create(cfab_dir, tmp_path, slug=slug, epic=epic)[0] == 0
    env = listing(cfab_dir)
    assert list(env) == ["ok", "verb", "data"] and env["verb"] == "list roadmaps"
    assert [(e["epic"], e["slug"]) for e in env["data"]] == [("beta", "z"), ("alpha", "a"), ("alpha", "b")]
    for entry in env["data"]:
        assert tuple(entry) == LIST_VALID and entry["valid"] is True


def test_R5_T40_fr16_counts_and_latest_log_match_show(cfab_dir, tmp_path):
    seed(cfab_dir)
    data = {"lanes": [lane()], "items": [item("A"), item("B"), item("C")], "asks": [ask("Q-1", items=["A"])]}
    assert create(cfab_dir, tmp_path, data)[0] == 0
    write_doc(cfab_dir, tmp_path, "backlog", b"# B\n")
    write_doc(cfab_dir, tmp_path, "decisions", b"# D\n")
    append_log(cfab_dir, tmp_path, {"summary": "one"})
    append_log(cfab_dir, tmp_path, {"summary": "two"})
    entry = listing(cfab_dir)["data"][0]
    shown = show(cfab_dir)
    assert entry["counts"] == shown["counts"] and entry["latest_log"] == shown["latest_log"]
    assert entry["documents"] == 2 and type(entry["documents"]) is int


def test_R5_T41_fr16_broken_roadmap_listed_invalid(cfab_dir, tmp_path):
    seed(cfab_dir)
    create(cfab_dir, tmp_path, slug="good", name="Good")
    create(cfab_dir, tmp_path, slug="bad", name="Bad")
    (roadmap_dir(cfab_dir, "bad") / "roadmap.json").write_text("{")
    code, env = invoke(cfab_dir, ["list", "roadmaps"])
    assert code == 0
    bad, good = env["data"]
    assert tuple(bad) == LIST_INVALID and bad["valid"] is False
    assert all(tuple(p) == PROBLEM for p in bad["problems"])
    assert good["slug"] == "good" and good["valid"] is True


def test_R5_T42_fr16_cycle_problem_adds_cycle_last(cfab_dir, tmp_path):
    seed(cfab_dir)
    create(cfab_dir, tmp_path, {"lanes": [lane()], "items": [item("A"), item("B")]}, slug="bad", name="Bad")
    edit_roadmap(cfab_dir, lambda d: (d["items"][0].update(depends_on=["B"]), d["items"][1].update(depends_on=["A"])),
                 slug="bad")
    problem = listing(cfab_dir)["data"][0]["problems"][0]
    assert tuple(problem) == ("path", "reason", "message", "cycle") and problem["cycle"] == ["A", "B"]


def test_R5_T43_fr16_epic_filter_and_unknown_epic(cfab_dir, tmp_path):
    seed(cfab_dir, epic="alpha")
    seed(cfab_dir, epic="beta")
    create(cfab_dir, tmp_path, slug="a", epic="alpha")
    create(cfab_dir, tmp_path, slug="z", epic="beta")
    assert [(e["epic"], e["slug"]) for e in listing(cfab_dir, "--epic", "alpha")["data"]] == [("alpha", "a")]
    code, env = invoke(cfab_dir, ["list", "roadmaps", "--epic", "nope"])
    assert code == 1 and env["error"]["code"] == "VALIDATION_ERROR"
    assert sorted(env["error"]["details"]["available_epics"]) == ["alpha", "beta"]


def test_R5_T44_fr16_nothing_to_list(cfab_dir):
    seed(cfab_dir)
    assert listing(cfab_dir)["data"] == []
    assert listing(cfab_dir, "--epic", "E")["data"] == []


def test_R5_T46_fr16_list_never_reads_run_state(cfab_dir, tmp_path, monkeypatch):
    seed(cfab_dir, {"f": "ready"})
    create(cfab_dir, tmp_path, {"lanes": [lane()], "items": [item("F4b", feature="f")]})
    write_factory_run_state(cfab_dir, "r1", status="running", epic_slug="E", feature_slug="f")
    expected = show(cfab_dir)["counts"]
    from cfab_cli.views.roadmap_reader import RoadmapReader

    def refuse(self, epic):
        raise RuntimeError("run state read")

    monkeypatch.setattr(RoadmapReader, "_active_runs", refuse)
    code, env = invoke(cfab_dir, ["list", "roadmaps"])
    assert code == 0 and env["data"][0]["counts"] == expected
