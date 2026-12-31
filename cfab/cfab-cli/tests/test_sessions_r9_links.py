"""What a session is linked to: by a typed command, by what the CLI wrote, by a factory run, and by hand."""

from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import subprocess
import time
from pathlib import Path

import pytest

from cfab_cli.engine import store_gate
from cfab_cli.sessionlib import commands, join, links, records, work
from tests.session_lab import CLI_ROOT, PYTHON, next_second, wait_for
from tests.test_sessions_r18_end import stored

RUN = "3f9a1c0b-0000-4000-8000-000000000001"
BOOKKEEPING = CLI_ROOT.parent / "deploy/cfab/templates/factory"


def write(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content if isinstance(content, str) else json.dumps(content))


class Store:
    """A store made of the files a link looks at."""

    def __init__(self, root):
        self.root = root
        self.epics = root / "planning/epics"

    def epic(self, epic, name="Store Ops"):
        write(self.epics / epic / "epic.json", {"slug": epic, "name": name})

    def feature(self, epic, feature, name="Stock Alerts", plan=None, runs=()):
        self.epic(epic)
        folder = self.epics / epic / "features" / feature
        write(folder / "feature.json", {"slug": feature, "name": name, "factory_runs": [{"run_id": r} for r in runs]})
        if plan:
            write(folder / "plans" / f"{plan}-plan.md", "# plan")
            return folder / "plans" / f"{plan}-plan.md"

    def roadmap(self, epic, roadmap):
        write(self.epics / epic / "roadmaps" / roadmap / "roadmap.json", {"slug": roadmap, "name": "V2 Port"})

    def projects(self, *names):
        write(self.root / "knowledge/projects.json", {"projects": [{"id": each, "display_name": each.title()}
                                                                   for each in names]})

    def run(self, run_id, epic="store-ops", feature="stock-alerts", **more):
        write(self.root / "factory/runs" / run_id / "run-state.json",
              {"run_id": run_id, "status": "running", "phase": "executing", "epic_slug": epic,
               "feature_slug": feature, **more})


@pytest.fixture
def store(session_lab):
    return Store(session_lab.store)


@pytest.fixture
def lab(session_lab):
    session_lab.install_agents()
    session_lab.deploy_hooks()
    return session_lab


@pytest.fixture
def cli_lab(lab):
    lab.install_cfab()
    lab.make_store()
    return lab


def named(link):
    """A link's kind and names, without the rest."""
    keys = ("kind", "epic", "feature", "roadmap", "project", "run_id")
    return {key: link[key] for key in keys if link.get(key)} if link else None


def feature(name="stock-alerts", epic="store-ops"):
    return {"kind": "feature", "epic": epic, "feature": name}


def run_link(run_id=RUN):
    return {"kind": "run", "run_id": run_id, "epic": "store-ops", "feature": "stock-alerts"}


def after(lab, text, link=None):
    """The record of a new session after one typed message, with a link of its own before it if one is given."""
    held = lab.hold()
    if link:
        held.say("/cfab-planner")
        change(lab, held.id, lambda record: links.place(record, link, "command"))
    held.say(text)
    record = lab.store_of_records.read(held.id)
    held.leave()
    return record


def change(lab, session_id, action):
    lab.store_of_records.update(session_id, action, 2)


def linked(lab, target=None, kind="planner"):
    """A held, registered session with this link."""
    held = lab.hold()
    held.say("/cfab-planner")
    held.first.quiet()

    def prepare(record):
        record.update(type=kind, earlier_types=[], link=None, earlier_links=[])
        if target:
            links.place(record, target, "command")

    change(lab, held.id, prepare)
    return held


def record_of(lab, held):
    return lab.store_of_records.read(held.id)


def work_in(lab):
    return links.Work(str(lab.store))


def ran(lab, held, call, shell=False):
    done = lab.ran(held, call if shell else f"cfab {call}")
    assert done["code"] == 0, done
    return done


def test_R9_T1_planner_commands(lab, store):
    store.feature("store-ops", "stock-alerts")
    store.roadmap("store-ops", "v2-port")
    epic = {"kind": "epic", "epic": "store-ops"}
    expected = {"roadmap store-ops/v2-port": {"kind": "roadmap", "epic": "store-ops", "roadmap": "v2-port"},
                "roadmap store-ops": epic, "roadmap new store-ops": epic,
                "make a plan for store-ops/stock-alerts please": feature()}
    for words, target in expected.items():
        link = after(lab, f"/cfab-planner {words}")["link"]
        assert (named(link), link["source"]) == (target, "command"), words


def test_R9_T2_the_first_pair_that_exists(lab, store):
    store.feature("store-ops", "stock-alerts")
    assert named(after(lab, "/cfab-planner and/or store-ops/stock-alerts")["link"]) == feature()


def test_R9_T3_a_registered_project(lab, store):
    store.projects("cart")
    for text in ("/cfab-knowledge update cart now", "/cfab-index cart"):
        assert named(after(lab, text)["link"]) == {"kind": "project", "project": "cart"}


def test_R9_T4_factory_commands(lab, store):
    plan = store.feature("store-ops", "stock-alerts", plan="1-stock-alerts")
    store.run(RUN)
    for words in ("run store-ops/stock-alerts/1-stock-alerts", "run stock-alerts/1-stock-alerts", f"run {plan}"):
        assert named(after(lab, f"/cfab-factory {words}")["link"]) == feature(), words
    assert named(after(lab, f"/cfab-factory resume {RUN}")["link"]) == run_link()


def test_R9_T5_a_feature_name_of_two_epics(lab, store):
    store.feature("store-ops", "stock-alerts", plan="1-stock-alerts")
    store.feature("web-shop", "stock-alerts", plan="1-stock-alerts")
    record = after(lab, "/cfab-factory run stock-alerts/1-stock-alerts")
    assert (record["type"], record["link"]) == ("factory", None)


def test_R9_T6_a_review_names_a_run(lab, store):
    store.feature("store-ops", "stock-alerts")
    store.run(RUN)
    for text in (RUN, "3f9a1c0b"):
        assert named(after(lab, f"/cfab-review {text}")["link"]) == run_link()


def test_R9_T7_a_short_or_shared_beginning(lab, store):
    store.run(RUN)
    store.run(RUN[:-1] + "2")
    store.run("77aa1c0b-1")
    for text in (RUN[:8], "77aa1c0"):
        record = after(lab, f"/cfab-review {text}")
        assert (record["type"], record["link"]) == ("review", None)


def test_R9_T8_an_unknown_name(lab, store):
    store.feature("store-ops", "stock-alerts")
    record = after(lab, "/cfab-planner store-ops/no-such-thing", work_in(lab).feature("store-ops", "stock-alerts"))
    assert (named(record["link"]), record["earlier_links"]) == (feature(), [])


OUTSIDE = ["../../x", "store-ops/../../x", "store-ops/a/b", "/etc/passwd", "roadmap store-ops/../y"]


def test_R9_T9_names_stay_inside_the_store(lab, store, monkeypatch):
    store.feature("store-ops", "stock-alerts")
    for place in (lab.home / "x", store.epics / "y", store.root / "planning/x"):
        for name in ("feature.json", "roadmap.json", "epic.json"):
            write(place / name, {"name": "outside"})
    held = lab.hold()
    for words in OUTSIDE:
        held.say(f"/cfab-planner {words}")
        assert record_of(lab, held)["link"] is None, words
    looked = []
    real = os.path.isfile
    monkeypatch.setattr(links.os.path, "isfile", lambda path: looked.append(path) or real(path))
    monkeypatch.setattr(links, "open", lambda path, **more: looked.append(path) or open(path, **more), raising=False)
    for words in (*OUTSIDE, "store-ops/stock-alerts"):
        work_in(lab).of_command(commands.read(f"/cfab-planner {words}"))
    assert looked and all(os.path.normpath(path) == path and path.startswith(f"{store.root}/planning/")
                          for path in looked)


def test_R9_T10_a_title_without_control_characters(lab, store):
    store.feature("store-ops", "stock-alerts", name="Stock\x1b[31m Alerts\n")
    assert after(lab, "/cfab-planner store-ops/stock-alerts")["link"]["title"] == "Stock[31m Alerts"


EPIC, FEATURE, PROJECT = {"kind": "epic", "epic": "store-ops"}, feature(), {"kind": "project", "project": "cart"}
OLD, ROADMAP = {"kind": "epic", "epic": "old"}, {"kind": "roadmap", "epic": "store-ops", "roadmap": "v2-port"}
SHARDS = """'[{"slug":"s1","question":"why?"}]'"""
RD = "store-ops stock-alerts 1-stock-alerts"
# Every verb that links, once, in an order in which each of them succeeds. A line without a target prepares the next.
CALLS = [
    ("register-project x/cart", PROJECT), ("register-project x/shop", {"kind": "project", "project": "shop"}),
    ('create-epic store-ops "Store Ops"', EPIC), ('create-epic old "Old"', OLD),
    ("refine-epic store-ops --description d", EPIC),
    (f"create-quest store-ops q1 Q goal --shards {SHARDS}", EPIC),
    (f"create-quest store-ops q2 Q goal --shards {SHARDS}", EPIC),
    ("refine-quest store-ops q1 --goal-summary g2", EPIC), ("status-set store-ops q1 planning", EPIC),
    ("complete-shard store-ops q1 s1 --body-file body.md", EPIC),
    ("complete-quest store-ops q1 --body-file body.md", EPIC),
    ("complete-shard store-ops q2 s1 --body-file body.md", EPIC),
    ("synthesize store-ops q2 --body-file body.md", EPIC), ("refine-grail store-ops q1 --body-file body.md", EPIC),
    ("archive-quest store-ops q1", EPIC), ("unarchive-quest store-ops q1", EPIC), ("delete-quest store-ops q2", EPIC),
    ("archive-epic old", OLD), ("unarchive-epic old", OLD),
    ('create-feature store-ops stock-alerts "Stock Alerts"', FEATURE),
    ("refine-feature store-ops stock-alerts --description d", FEATURE),
    ("refine-frd store-ops stock-alerts --body-file body.md", FEATURE),
    (f"create-rd {RD} RD --body-file body.md", FEATURE), (f"refine-rd {RD} --body-file body.md", FEATURE),
    (f"create-plan {RD} Plan --requirements 1 --body-file body.md", FEATURE),
    (f"refine-plan {RD} --body-file body.md", FEATURE),
    (f"record-factory-run {RD} --run-id {RUN} --reports reports --status completed", run_link()),
    (f"record-sign-off {RD} --run-id {RUN} --outcome approved", run_link()),
    (f"mark-hand-off-handled store-ops stock-alerts --run-id {RUN}", FEATURE),
    ("""python3 -c 'import sys; p = sys.argv[1]; t = open(p).read(); """
     """open(p, "w").write(t.replace("\\"executed\\"", "\\"complete\\"", 1))' """
     "$CFAB_DIR/planning/epics/store-ops/features/stock-alerts/feature.json", None),
    ("mark-executed store-ops stock-alerts", FEATURE), ("archive-feature store-ops stock-alerts", FEATURE),
    ("unarchive-feature store-ops stock-alerts", FEATURE),
    (f"run resume {RUN}", run_link()), (f"run cancel {RUN} --keep-worktree", run_link()),
    ('create-roadmap store-ops v2-port "V2 Port"', ROADMAP),
    ("refine-roadmap store-ops v2-port --roadmap-file $CFAB_DIR/planning/epics/store-ops/roadmaps/v2-port/roadmap.json",
     ROADMAP),
    ("write-roadmap-doc store-ops v2-port notes --body-file body.md", ROADMAP),
    ("append-roadmap-log store-ops v2-port --entry-file entry.json", ROADMAP),
    ("delete-roadmap-doc store-ops v2-port notes", ROADMAP),
    ("index configure cart --add-exclude foo", PROJECT), ("index orient cart --body-file body.md", PROJECT),
    ("index write-node cart . --body-file body.md", PROJECT), ("index fail cart", PROJECT),
    ("cfab index orient cart --body-file body.md && cfab index write-node cart . --body-file body.md", None),
    ("index finalize cart --overview-file body.md --tech-stack-file list.json --description d --components-json '[]'",
     PROJECT),
    ("index update-codemap cart . --index-md-file body.md", PROJECT),
    ("index refine-codemap cart . --index-md-file body.md", PROJECT),
    ("mkdir -p $CFAB_DIR/knowledge/projects/cart/code-map/gone; "
     "cp body.md $CFAB_DIR/knowledge/projects/cart/code-map/gone/index.md", None),
    ("index prune-codemap cart gone", PROJECT), ("index reset cart --confirm", PROJECT),
    ("system add cart auth --body-file body.md", PROJECT), ("system refine cart auth --body-file body.md", PROJECT),
    ("system sync cart auth --body-file body.md", PROJECT), ("system delete cart auth", PROJECT),
    ("candidate explore cart --candidates-file candidates.json", PROJECT), ("candidate remove cart x", PROJECT),
    ("integration add cart-shop --projects cart,shop --type rest_api --status active --body-file body.md", PROJECT),
    ("integration refine cart-shop --body-file body.md", {}),
    ("integration sync cart-shop --projects cart,shop --body-file body.md", PROJECT),
    ("integration delete cart-shop", {}), ("testconfig set cart --config-file tests.json", PROJECT),
    ("archive-project cart", PROJECT), ("unarchive-project cart", PROJECT),
    ("delete-roadmap store-ops v2-port", {}), ("delete-feature store-ops stock-alerts", {}), ("delete-epic old", {}),
]


def call_files(lab):
    for name in ("cart", "shop"):
        write(lab.work / "x" / name / "a.py", "x = 1\n")
        for git in (["init", "-q"], ["add", "."], ["-c", "user.name=t", "-c", "user.email=t@example.com", "commit",
                                                    "-qm", "x"]):
            subprocess.run(["git", *git], cwd=lab.work / "x" / name, check=True, env=lab.env())
    write(lab.work / "body.md", "# body\n\n## Section\n\ntext\n")
    write(lab.work / "list.json", [])
    write(lab.work / "entry.json", {"summary": "s"})
    write(lab.work / "candidates.json", {"candidates": [{"slug": "x", "name": "X"}]})
    write(lab.work / "tests.json", {check: {"enabled": False} for check in (
        "lint", "type_check", "unit_tests", "deploy", "smoke_test", "e2e", "manual")})
    write(lab.work / "reports/qc-report.md", "# report\n")


def verb_of(call):
    words = call.split()
    return next((" ".join(words[:length]) for length in (2, 1) if " ".join(words[:length]) in work.VERBS), None)


def test_R9_T11_each_writing_verb(lab, store):
    lab.install_cfab()
    call_files(lab)
    store.run(RUN, plan_path="/nothing", project_root=str(lab.work / "x/cart"), worktree_path="/nothing/tree")
    held = linked(lab)
    seen = set()
    for call, target in CALLS:
        verb = verb_of(call)
        change(lab, held.id, lambda record: record.update(type=None, earlier_types=[], link=None, earlier_links=[]))
        ran(lab, held, call, shell=verb is None)
        if target is None:
            continue
        seen.add(verb)
        record = record_of(lab, held)
        assert (named(record["link"]) or {}, record["type"]) == (target, work.VERBS[verb][1]), call
        if target:
            assert record["link"]["source"] == "cli"
            assert target["kind"] == "run" or record["link"]["did"] == [verb]
    assert seen == set(work.VERBS)


def test_R1_T27_BC1_a_handled_follow_up_makes_a_planner_of_the_feature(cli_lab):
    held = linked(cli_lab)
    change(cli_lab, held.id, lambda record: record.update(type=None, link=None))
    path = cli_lab.store / "planning/epics/store-ops/features/stock-alerts/feature.json"
    signed = {"run_id": RUN, "sign_off": {"outcome": "approved", "signed_at": "2026-12-20T10:00:00Z"}}
    write(path, {**json.loads(path.read_text()), "factory_runs": [signed]})
    ran(cli_lab, held, f"mark-hand-off-handled store-ops stock-alerts --run-id {RUN}")
    record = record_of(cli_lab, held)
    assert (named(record["link"]), record["type"]) == (feature(), "planner")


def test_R9_T12_a_type_only_where_there_is_none(cli_lab):
    held = linked(cli_lab, kind="knowledge")
    ran(cli_lab, held, 'create-feature store-ops price-rules "Price Rules"')
    record = record_of(cli_lab, held)
    assert (record["type"], named(record["link"])) == ("knowledge", feature("price-rules"))


def test_R9_T13_what_moves_nothing(cli_lab):
    lab = cli_lab
    held = linked(lab, work_in(lab).feature("store-ops", "stock-alerts"))
    ran(lab, held, 'create-feature store-ops price-rules "Price Rules"')
    held = linked(lab, work_in(lab).feature("store-ops", "stock-alerts"))
    before = record_of(lab, held)
    for call in ("create-rd store-ops price-rules bad RD", "show feature store-ops price-rules", "create-rd --help"):
        lab.ran(held, f"cfab {call}")
        record = record_of(lab, held)
        assert [record[key] for key in ("type", "link", "earlier_links")] == [
            before[key] for key in ("type", "link", "earlier_links")], call


def two_features(lab, *more):
    for name in ("price-rules", *more):
        done = lab.cfab("create-feature", "store-ops", name, name.title(), env=lab.env(CFAB_SESSIONS_RECORD="off"))
        assert done.returncode == 0, done.stdout
    return work_in(lab)


def test_R9_T14_reading_one_and_changing_another(cli_lab):
    two_features(cli_lab)
    held = linked(cli_lab)
    ran(cli_lab, held, "show feature store-ops price-rules")
    ran(cli_lab, held, "refine-feature store-ops stock-alerts --name X")
    record = record_of(cli_lab, held)
    assert (named(record["link"]), record["earlier_links"]) == (feature(), [])


def test_R9_T15_deleting_work(cli_lab):
    held = linked(cli_lab, work_in(cli_lab).epic("store-ops"))
    ran(cli_lab, held, "delete-feature store-ops stock-alerts")
    link = record_of(cli_lab, held)["link"]
    assert (named(link), link["did"]) == (EPIC, ["delete-feature"])


def test_R9_T16_integrations(cli_lab):
    lab = cli_lab
    call_files(lab)
    for call in ("register-project x/cart", "register-project x/shop",
                 "integration add shop-cart --projects shop,cart --type rest_api --status active --body-file body.md"):
        done = lab.cfab(*call.split(), env=lab.env(CFAB_SESSIONS_RECORD="off"))
        assert done.returncode == 0, done.stdout
    shop, cart = ({"kind": "project", "project": name} for name in ("shop", "cart"))
    sync = "integration sync shop-cart --projects shop,cart --body-file body.md"
    for start, target in ((None, shop), (work_in(lab).project("cart"), cart),
                          (work_in(lab).feature("store-ops", "stock-alerts"), shop)):
        held = linked(lab, start)
        ran(lab, held, sync)
        assert named(record_of(lab, held)["link"]) == target
    ran(lab, held, "integration refine shop-cart --body-file body.md")
    assert named(record_of(lab, held)["link"]) == shop


def test_R9_T17_verbs_that_link_nothing(cli_lab):
    held = linked(cli_lab, kind=None)
    Store(cli_lab.store).run("old-run", status="failed", project_root="/nothing", worktree_path="/nothing/tree")
    cli_lab.make_branches("main")
    for call in ("branch list", "rebuild --fts-only", "export", "run cleanup old-run --confirm"):
        cli_lab.ran(held, f"cfab {call}")
        record = record_of(cli_lab, held)
        assert (record["type"], record["link"]) == (None, None), call


def test_R9_T18_more_work_on_the_same_thing(cli_lab):
    lab = cli_lab
    write(lab.work / "body.md", "# body\n")
    held = linked(lab, work_in(lab).feature("store-ops", "stock-alerts"))
    before = record_of(lab, held)["link"]
    for call in (f"create-rd {RD} RD --body-file body.md", f"refine-rd {RD} --body-file body.md",
                 f"refine-rd {RD} --body-file body.md", f"create-plan {RD} Plan --requirements 1 --body-file body.md"):
        ran(lab, held, call)
    record = record_of(lab, held)
    assert record["link"] == {**before, "did": ["create-rd", "refine-rd", "create-plan"]}
    assert record["earlier_links"] == []


def test_R9_T19_writing_to_the_epic(cli_lab):
    held = linked(cli_lab, work_in(cli_lab).feature("store-ops", "stock-alerts"))
    ran(cli_lab, held, f"create-quest store-ops q1 Q goal --shards {SHARDS}")
    link = record_of(cli_lab, held)["link"]
    assert (named(link), link["did"]) == (feature(), ["create-quest"])


def test_R9_T20_a_run_takes_its_features_place(cli_lab):
    lab = cli_lab
    Store(lab.store).run(RUN)
    held = linked(lab, work_in(lab).feature("store-ops", "stock-alerts"))
    change(lab, held.id, lambda record: links.place(record, work_in(lab).run(RUN), "run", "run"))
    assert named(record_of(lab, held)["link"]) == run_link()
    ran(lab, held, "refine-feature store-ops stock-alerts --description new")
    record = record_of(lab, held)
    assert (named(record["link"]), record["earlier_links"]) == (run_link(), [])


def test_R9_T21_other_work(cli_lab):
    two_features(cli_lab)
    held = linked(cli_lab, work_in(cli_lab).feature("store-ops", "stock-alerts"))
    ran(cli_lab, held, "refine-feature store-ops stock-alerts --description new")
    first = record_of(cli_lab, held)["link"]
    next_second()
    ran(cli_lab, held, "refine-feature store-ops price-rules --description new")
    record = record_of(cli_lab, held)
    assert named(record["link"]) == feature("price-rules") and record["link"]["since"] > first["since"]
    assert first["did"] == ["refine-feature"]
    assert record["earlier_links"] == [{**first, "until": record["link"]["since"]}]
    assert record["name"] == "planner: price-rules"


def corrected(lab):
    """A session that a person took from one feature to another."""
    store = work_in(lab)
    held = linked(lab, store.feature("store-ops", "stock-alerts"))
    change(lab, held.id, lambda record: links.place(record, store.feature("store-ops", "price-rules"), "user"))
    return held


def test_R9_T22_a_correction_stays(cli_lab):
    two_features(cli_lab)
    held = corrected(cli_lab)
    ran(cli_lab, held, "refine-feature store-ops stock-alerts --description new")
    assert named(record_of(cli_lab, held)["link"]) == feature("price-rules")


def test_R9_T23_what_overrides_a_correction(cli_lab):
    two_features(cli_lab, "gift-cards")
    typed, called = corrected(cli_lab), corrected(cli_lab)
    typed.say("/cfab-planner store-ops/stock-alerts")
    ran(cli_lab, called, "refine-feature store-ops gift-cards --description new")
    assert named(record_of(cli_lab, typed)["link"]) == feature()
    assert named(record_of(cli_lab, called)["link"]) == feature("gift-cards")


def sessions(lab, *args, **options):
    return lab.cfab("sessions", *args, **options)


def test_R9_T24_a_link_by_hand(session_lab, store):
    store.feature("store-ops", "stock-alerts")
    store.roadmap("store-ops", "v2-port")
    store.projects("cart")
    store.run(RUN)
    record = stored(session_lab, alive=True)
    for option, value, target in (("--epic", "store-ops", EPIC), ("--feature", "store-ops/stock-alerts", FEATURE),
                                  ("--roadmap", "store-ops/v2-port", ROADMAP), ("--project", "cart", PROJECT),
                                  ("--run", RUN, run_link())):
        done = sessions(session_lab, "link", record["id"], option, value)
        assert (done.returncode, done.stderr) == (0, ""), done.stderr
        link = session_lab.records()[0]["link"]
        assert (named(link), link["source"]) == (target, "user")
    done = sessions(session_lab, "link", record["id"], "--epic", "store-ops", "--json")
    assert json.loads(done.stdout)["post_cascade"]["link"]["epic"] == "store-ops"


def test_R9_T25_no_link(cli_lab):
    held = linked(cli_lab, work_in(cli_lab).feature("store-ops", "stock-alerts"))
    assert sessions(cli_lab, "link", held.id, "--none").returncode == 0
    assert record_of(cli_lab, held)["link"] is None
    ran(cli_lab, held, "refine-feature store-ops stock-alerts --description new")
    record = record_of(cli_lab, held)
    assert (record["link"], [named(each) for each in record["earlier_links"]]) == (None, [feature()])


def record_bytes(lab):
    return {path.name: path.read_bytes() for path in Path(lab.places.records).glob("*.json")}


def test_R9_T26_work_that_does_not_exist(session_lab, store):
    store.epic("store-ops")
    record = stored(session_lab, alive=True)
    before = record_bytes(session_lab)
    as_json = sessions(session_lab, "link", record["id"], "--feature", "store-ops/none", "--json")
    answer = json.loads(as_json.stdout)
    assert (as_json.returncode, answer["ok"], answer["verb"], as_json.stderr) == (1, False, "sessions link", "")
    text = sessions(session_lab, "link", record["id"], "--feature", "store-ops/none")
    assert (text.returncode, text.stdout, len(text.stderr.splitlines())) == (1, "", 1)
    assert "store-ops/none" in text.stderr and record_bytes(session_lab) == before


def test_R9_T27_exactly_one_target(session_lab, store):
    store.epic("store-ops")
    store.projects("cart")
    record = stored(session_lab, alive=True)
    before = record_bytes(session_lab)
    for options in ([], ["--epic", "store-ops", "--project", "cart"]):
        done = sessions(session_lab, "link", record["id"], *options)
        assert (done.returncode, done.stdout, len(done.stderr.splitlines())) == (5, "", 1)
        done = sessions(session_lab, "link", record["id"], *options, "--json")
        assert (done.returncode, json.loads(done.stdout)["error"]["code"]) == (5, "USAGE_ERROR")
    assert record_bytes(session_lab) == before


def test_wrong_use_is_one_line_too(session_lab):
    for args, code in ((["link"], 5), (["link", "x", "--colour"], 5), (["sparkle"], 3)):
        done = sessions(session_lab, *args)
        assert (done.returncode, done.stdout, len(done.stderr.splitlines())) == (code, "", 1), done
        done = sessions(session_lab, *args, "--json")
        assert (done.returncode, json.loads(done.stdout)["ok"]) == (code, False)


def with_name(lab, session_id, name):
    from cfab_cli.sessionlib import places

    places.prepare(lab.places)
    kind, _, folder = name.partition(": ")
    record = records.new_record(session_id, {"name": "claude", "pid": 1, "start": 1, "boot": "x"}, f"/{folder}",
                                connection="not_connected")
    record.update(type=kind if kind != "claude" else None, name=name)
    lab.store_of_records.create(record)


FIRST, SECOND = "3f9a1c0b7d2e4f68", "77aa1c0b7d2e4f68"


def cleared(lab, name):
    """Which sessions "link NAME --none" finds, by the answer."""
    done = sessions(lab, "link", name, "--none", "--json")
    return list(json.loads(done.stdout)["post_cascade"]["statuses"]) if done.returncode == 0 else done


def test_R9_T28_how_a_session_is_named(session_lab):
    with_name(session_lab, FIRST, "planner: stock-alerts")
    with_name(session_lab, SECOND, "planner: price-rules")
    for name in (FIRST, "3f9a", "planner: stock-alerts", "STOCK"):
        assert cleared(session_lab, name) == [FIRST], name
    assert cleared(session_lab, "3f9").returncode == 1


def test_R9_T29_an_exact_name_wins(session_lab):
    with_name(session_lab, FIRST, "claude: shop")
    with_name(session_lab, SECOND, "claude: shop-web")
    assert cleared(session_lab, "claude: shop") == [FIRST]


def test_R9_T30_several_or_none(session_lab):
    with_name(session_lab, FIRST, "planner: stock-alerts")
    with_name(session_lab, SECOND, "planner: price-rules")
    before = record_bytes(session_lab)
    several = sessions(session_lab, "link", "planner", "--none")
    assert several.returncode == 1 and FIRST in several.stdout and SECOND in several.stdout
    none = sessions(session_lab, "link", "nothing", "--none")
    assert (none.returncode, none.stdout) == (1, "") and "no session" in none.stderr
    assert record_bytes(session_lab) == before


def test_R9_T31_no_store_and_no_gate(cli_lab):
    record = stored(cli_lab, alive=True)
    done = sessions(cli_lab, "link", record["id"], "--none", env=cli_lab.env(CFAB_DIR=str(cli_lab.root / "nothing")))
    assert done.returncode == 0 and not (cli_lab.root / "nothing").exists()
    gate = store_gate.acquire_exclusive(cli_lab.store, timeout=2)
    try:
        begun = time.monotonic()
        assert sessions(cli_lab, "link", record["id"], "--none").returncode == 0
        assert time.monotonic() - begun < 2
    finally:
        gate.release()


def test_R9_T32_a_failure_while_linking(cli_lab):
    lab = cli_lab
    lab.install_cfab("cfab-broken", links="def _fail(*_, **__):\n    raise RuntimeError\nWork.of_call = _fail")

    def plain(text):
        return re.sub(r"\d{4}-\d\d-\d\dT[\d:]+Z", "TIME", text).replace("price-rules", "NAME").replace("gift", "NAME")

    outside = lab.cfab("create-epic", "price-rules", "Rules")
    held = linked(lab)
    broken = lab.ran(held, "cfab-broken create-epic gift Rules")
    with records.Lock(str(Path(lab.places.records, held.id)) + ".lock", 2):
        shutil.rmtree(lab.store / "planning/epics/gift")
        blocked = lab.ran(held, "cfab create-epic garden Rules")
    assert [broken["code"], broken["err"], plain(broken["out"])] == [0, "", plain(outside.stdout)]
    assert [blocked["code"], blocked["err"]] == [0, ""]
    assert plain(blocked["out"]).replace("garden", "NAME") == plain(outside.stdout)
    assert record_of(lab, held)["link"] is None


class Factory:
    """Bookkeeping as the factory calls it, in the lab's account."""

    def __init__(self, lab):
        self.lab = lab
        self.project = lab.root / "project"
        call_files(lab)
        shutil.copytree(lab.work / "x/cart", self.project)
        self.count = 0

    def command(self, *args):
        return ["python3", "-m", "factory_bookkeeping", *map(str, args)]

    def bootstrap_args(self, run_id=None):
        self.count += 1
        run_id = run_id or f"run-{self.count}"
        plan = self.lab.store / "planning/epics/store-ops/features/stock-alerts/plans/1-stock-alerts-plan.md"
        branch = subprocess.run(["git", "branch", "--show-current"], cwd=self.project, capture_output=True, text=True)
        return run_id, self.command(
            "bootstrap", "--run-id", run_id, "--project-name", "cart", "--project-root", self.project, "--plan-path",
            plan, "--base-branch", branch.stdout.strip(), "--dev-branch", f"dev-{run_id}", "--epic-slug", "store-ops",
            "--feature-slug", "stock-alerts")

    def run(self, command, **env):
        return subprocess.run(command, env={**self.lab.env(**env), "PYTHONPATH": str(BOOKKEEPING)},
                              cwd=self.lab.work, capture_output=True, text=True, timeout=30)

    def bootstrap(self, **env):
        run_id, command = self.bootstrap_args()
        done = self.run(command, **env)
        assert done.returncode == 0, done.stderr
        return json.loads((self.lab.store / "factory/runs" / run_id / "run-state.json").read_text()), done


@pytest.fixture
def factory(session_lab):
    return Factory(session_lab)


def test_R9_T33_a_run_names_its_session(factory):
    state, _done = factory.bootstrap(CFAB_SESSION_ID=FIRST, CLAUDE_CODE_SESSION_ID="c-1")
    assert state["session"] == {"id": FIRST, "agent": "claude", "conversation_id": "c-1"}


def test_R9_T34_a_run_outside_a_held_session(factory):
    state, _done = factory.bootstrap(ANTIGRAVITY_CONVERSATION_ID="c-2")
    assert state["session"] == {"agent": "agy", "conversation_id": "c-2"}
    assert "session" not in factory.bootstrap()[0]


@pytest.mark.parametrize("session_id", ["../x", FIRST[:-1], FIRST.upper()])
def test_R9_T35_an_invalid_id(factory, session_id):
    state, _done = factory.bootstrap(CFAB_SESSION_ID=session_id, CLAUDE_CODE_SESSION_ID="c-1")
    assert state["session"] == {"agent": "claude", "conversation_id": "c-1"}


def in_session(command):
    return f"PYTHONPATH={BOOKKEEPING} {shlex.join(command)}"


def test_R9_T36_starting_a_run(cli_lab):
    lab = cli_lab
    lab.deploy()
    factory = Factory(lab)
    held = linked(lab, work_in(lab).feature("store-ops", "stock-alerts"))
    change(lab, held.id, lambda record: links.add_did(record, "create-plan"))
    run_id, command = factory.bootstrap_args()
    ran(lab, held, in_session(command), shell=True)
    record = record_of(lab, held)
    assert (record["type"], [each["type"] for each in record["earlier_types"]]) == ("factory", ["planner"])
    assert (named(record["link"]), record["link"]["did"]) == (run_link(run_id), ["create-plan", "run"])
    state = json.loads((lab.store / "factory/runs" / run_id / "run-state.json").read_text())
    assert state["session"]["id"] == held.id


def test_R9_T37_resuming_a_run(cli_lab):
    lab = cli_lab
    lab.deploy()
    Store(lab.store).run(RUN)
    held = linked(lab)
    ran(lab, held, in_session(Factory(lab).command("resume_bootstrap", "--run-id", RUN)), shell=True)
    record = record_of(lab, held)
    assert (record["type"], named(record["link"]), record["link"]["source"]) == ("factory", run_link(), "run")


def fake_note(lab, body):
    """A runtime directory whose interpreter is a script of the test's own."""
    runtime = Path(lab.places.data)
    runtime.mkdir(parents=True, exist_ok=True)
    (runtime / "run.py").touch()
    (runtime / "interpreter").write_text(f"{lab.stub('note', body)}\n")
    return runtime


def test_R9_a_resumed_run_names_its_work(factory, session_lab):
    agent = {"CLAUDE_CODE_SESSION_ID": "c-1"}
    run_id, command = factory.bootstrap_args()
    assert factory.run(command).returncode == 0
    fake_note(session_lab, "exit 0")
    assert factory.run(factory.command("resume_bootstrap", "--run-id", run_id), **agent).returncode == 0
    assert session_lab.stub_log("note")[-7:] == ["note-run", "--run-id", run_id, "--epic", "store-ops", "--feature",
                                                 "stock-alerts"]
    (session_lab.store / "factory/runs" / run_id / "run-state.json").write_text("{broken")
    assert factory.run(factory.command("resume_bootstrap", "--run-id", run_id), **agent).returncode == 0


def test_R9_T38_no_note_where_it_cannot_help(factory, session_lab):
    agent = {"CLAUDE_CODE_SESSION_ID": "c-1"}
    plain = [factory.bootstrap()[1].stdout]
    runtime = fake_note(session_lab, "exit 0")
    resume = factory.command("resume_bootstrap", "--run-id", "run-1")

    def quiet(before=(), **env):
        run_id, command = factory.bootstrap_args()
        for line in (command, resume):
            done = factory.run([*before, *line[1 if before else 0:]], **env)
            assert (done.returncode, json.loads(done.stdout)["ok"]) == (0, True), done.stderr
        assert session_lab.stub_log("note") == []

    quiet()
    frozen = "import runpy, sys; sys.frozen = True; sys.argv = sys.argv[2:]; runpy.run_module(sys.argv[0], None, '__main__')"
    quiet([PYTHON, "-c", frozen], **agent)
    factory.run(resume, **agent)
    assert "note-run" in session_lab.stub_log("note")
    (session_lab.root / "note.log").unlink()
    shutil.rmtree(runtime)
    quiet(**agent)
    assert set(json.loads(plain[0])) == {"ok", "command", "run_id", "worktree_path", "started_at"}


@pytest.mark.parametrize("body", ["exit 1", "trap '' TERM; while :; do sleep 0.1; done"])
def test_R9_T39_a_note_that_fails_or_hangs(factory, session_lab, body):
    expected = json.loads(factory.bootstrap()[1].stdout)
    fake_note(session_lab, body)
    begun = time.monotonic()
    _state, done = factory.bootstrap(CLAUDE_CODE_SESSION_ID="c-1")
    assert time.monotonic() - begun < 4
    answer = json.loads(done.stdout)
    assert (done.returncode, set(answer), answer["ok"]) == (0, set(expected), True)
    assert session_lab.stub_log("note")


def test_R9_T40_a_look_at_the_factory(cli_lab):
    held = linked(cli_lab, work_in(cli_lab).feature("store-ops", "stock-alerts"))
    before = record_of(cli_lab, held)
    held.say("/cfab-factory status")
    ran(cli_lab, held, "list runs")
    record = record_of(cli_lab, held)
    assert (record["type"], record["link"]) == (before["type"], before["link"])


def test_R9_T41_the_schema_names_the_session():
    text = (BOOKKEEPING / "run-state-schema.md").read_text()
    row, = [line for line in text.splitlines() if line.startswith("| `session`")]
    assert all(word in row for word in ("id", "agent", "conversation_id", "absent when"))


SHOP_API = {"kind": "project", "project": "shop-api"}


@pytest.fixture
def shop_store(store):
    store.projects("shop-api")
    store.epic("shop-upkeep")
    return store


def test_R11_T24_a_backlog_command_names_job_and_project(lab, shop_store):
    record = after(lab, "/cfab-backlog check shop-api shop-api-12")
    assert (record["type"], named(record["link"]), record["link"]["source"]) == ("review", SHOP_API, "command")


def test_R11_T25_every_working_job_of_the_skill(lab, shop_store):
    for words in ("compare shop-api proposal p-4be19c27", "fill shop-api", "add shop-api", "check shop-api"):
        record = after(lab, f"/cfab-backlog {words}")
        assert (record["type"], named(record["link"])) == ("review", SHOP_API), words


@pytest.mark.parametrize("name, expected", [
    ("plan", ("planner", None)), ("plan groups", ("planner", None)),
    ("check", ("review", SHOP_API)), ("compare", ("review", SHOP_API)), ("fill", ("review", SHOP_API)),
])
def test_the_requests_of_the_app_are_known(lab, shop_store, name, expected):
    requests = json.loads((Path(__file__).parent / "fixtures/backlog_names_1.json").read_text("utf-8"))["requests"]
    record = after(lab, requests[name])
    assert len(requests) == 5 and (record["type"], record["link"] and named(record["link"])) == expected


def test_R11_T26_a_job_that_only_looks(lab, shop_store):
    epic = work_in(lab).epic("shop-upkeep")
    for words in ("list shop-api", "markdown shop-api --out x.md", "answer shop-api p-4be19c27"):
        record = after(lab, f"/cfab-backlog {words}", epic)
        assert (record["type"], named(record["link"])) == ("planner", {"kind": "epic", "epic": "shop-upkeep"}), words


def test_R11_T27_codexs_first_character(lab, shop_store):
    # No agent with this character is held yet, so the parts that a hook puts together are asked here.
    command = commands.read("$cfab-backlog check shop-api", "$")
    assert work.command_type(command, None) == "review"
    assert named(work_in(lab).of_command(command)) == SHOP_API


def test_R11_T28_an_unknown_project(lab, shop_store):
    record = after(lab, "/cfab-backlog check nowhere")
    assert (record["type"], record["link"]) == ("review", None)


def test_R11_T29_every_verb_is_known(lab):
    from cfab_cli.cli import cli

    ours = {f"backlog {name}" for name in cli.commands["backlog"].commands}
    assert {"backlog counts", "backlog compare", "backlog accept", "backlog answer"} <= ours
    assert ours <= work.UNLINKED and not ours & set(work.VERBS)


def test_R11_T30_a_backlog_verb_leaves_the_work(cli_lab, shop_store):
    shop_store.run(RUN)
    held = linked(cli_lab, work_in(cli_lab).run(RUN), "factory")
    # They fail in this small store; what counts is that calling them says nothing about the work.
    for call in (f"backlog confirm {RUN} --confirmations-file /dev/null", "backlog compare shop-api --from Lee --list-file /dev/null", "backlog accept shop-api p-4be19c27"):
        cli_lab.ran(held, f"cfab {call}")
    record = record_of(cli_lab, held)
    assert (record["type"], named(record["link"])) == ("factory", run_link())
