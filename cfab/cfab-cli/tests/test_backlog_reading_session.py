"""A session that has read another person's list writes to a backlog only through that proposal."""

from __future__ import annotations

import json
import os
import threading
import time

import pytest

from tests.shop_support import EPIC, FEATURE, RUN_A, Shop, cfab_list, frd_naming, tree_bytes

READING = {"list", "show", "changes", "known", "trail", "counts", "markdown", "proposals", "proposal", "answer", "gather"}
OF_THE_PROPOSAL = {"propose", "decide", "accept", "discard"}
DISMISS = ("backlog", "dismiss", "shop-api-1", "--reason", "Not wanted")


@pytest.fixture
def shop(cfab_dir, tmp_path):
    store = Shop(cfab_dir, tmp_path)
    store.add_six()
    return store


def read_by(shop, session: str = "guard-1", text: str = "- a new thing", *extra: str) -> str:
    """A comparison made without a session, then read by one."""
    made = shop.compare(text, *extra)["id"]
    shop.shown(made, "--for-bot", session=session)
    return made


def writing_verbs() -> list[str]:
    from cfab_cli.verbs.backlog import backlog_group

    return sorted(set(backlog_group.commands) - READING - OF_THE_PROPOSAL)


def verdict(shop, entry: int = 1) -> dict:
    return {"entry": entry, "match": {"is": "none"},
            "check": {"result": "still_there", "commit": shop.start, "evidence": [], "note": "Seen."},
            "draft": {"title": "A thing", "type": "bug", "impact": "low", "consequence": ""}}


def test_R7_T1_compare_notes_its_session(shop):
    assert shop.stored(shop.compare("- a", session="guard-1")["id"])["read_by"] == ["guard-1"]


def test_R7_T2_proposal_notes_who_reads_it(shop):
    made = read_by(shop)
    shop.shown(made, session="guard-3")
    assert shop.stored(made)["read_by"] == ["guard-1", "guard-3"]


def test_R7_T3_noted_once_and_no_revision(shop):
    made = shop.compare("- a")["id"]
    shop.propose(made, verdict(shop))
    for _ in range(2):
        shop.shown(made, session="guard-1")
    assert (shop.stored(made)["read_by"], shop.stored(made)["revision"]) == (["guard-1"], 2)


def test_R7_T4_lists_and_counts_note_nobody(shop):
    made = shop.compare("- a")["id"]
    shop.ok("backlog", "proposals", "shop-api", session="guard-4")
    shop.ok("backlog", "counts", session="guard-4")
    assert shop.stored(made)["read_by"] == []
    shop.ok(*DISMISS, session="guard-4")


def test_R7_T5_every_writing_verb_is_refused(shop):
    read_by(shop)
    before = tree_bytes(shop.dir)
    verbs = writing_verbs()
    assert {"add", "change", "dismiss", "close", "reopen", "plan", "merge", "unmerge", "fill", "confirm", "compare"} <= set(verbs)
    for verb in verbs:
        shop.refused("backlog", verb, "shop-api-1", session="guard-1", reason="reading_a_list")
    assert tree_bytes(shop.dir) == before


def test_R7_T6_a_new_writing_verb_is_guarded(shop):
    import click

    from cfab_cli.verbs.backlog import PROPOSAL_VERBS, READING_VERBS, backlog_group

    assert set(PROPOSAL_VERBS) == OF_THE_PROPOSAL and set(READING_VERBS) == READING
    read_by(shop)
    ran = []
    backlog_group.add_command(click.Command("brand-new", callback=lambda: ran.append(1)))
    try:
        assert "brand-new" in writing_verbs()
        shop.refused("backlog", "brand-new", session="guard-1", reason="reading_a_list")
    finally:
        del backlog_group.commands["brand-new"]
    assert ran == []


def test_R7_T7_no_other_proposal_is_begun(shop):
    read_by(shop)
    shop.refused("backlog", "compare", "shop-api", "--from", "Kim", "--list-file", "-", stdin="- b", session="guard-1", reason="reading_a_list")
    shop.refused("backlog", "gather", "shop-api", "--propose", session="guard-1", reason="reading_a_list")
    assert len(shop.proposal_files()) == 1


def test_R7_T8_planning_verbs_are_refused(shop):
    shop.make_feature("shop-api-1")
    shop.plan()
    shop.start_run()
    shop.record_run()
    read_by(shop)
    before = tree_bytes(shop.dir)
    shop.refused("create-feature", EPIC, "more-fixes", "More", "--frd-file", "-", "--backlog-items", "shop-api-2",
                 stdin=frd_naming("shop-api-2"), session="guard-1", reason="reading_a_list")
    shop.refused("delete-feature", EPIC, FEATURE, session="guard-1", reason="reading_a_list")
    shop.refused(*shop.sign_args(), session="guard-1", reason="reading_a_list")
    assert tree_bytes(shop.dir) == before


def test_R7_T9_other_planning_verbs_go_on(shop):
    shop.make_feature()
    shop.plan()
    shop.start_run()
    shop.make_feature(feature="other-fixes")
    shop.ok("create-rd", EPIC, "other-fixes", "1-other", "Other", "--body-file", "-", stdin="# RD\n")
    shop.ok("create-plan", EPIC, "other-fixes", "1-other", "Other", "--body-file", "-", stdin="# Plan\n")
    read_by(shop)
    shop.ok("create-feature", EPIC, "more-fixes", "More", "--frd-file", "-", stdin=frd_naming(), session="guard-1")
    shop.ok("record-factory-run", EPIC, FEATURE, "1-export-fixes", "--run-id", RUN_A, "--reports", str(shop.run_dir()),
            "--source", "cli", session="guard-1")
    shop.ok("mark-executed", EPIC, "other-fixes", session="guard-1")


def test_R7_T10_the_refusal_says_how_to_go_on(shop):
    made = read_by(shop)
    folder = shop.dir / "backlogs" / "shop-api" / "proposals"
    (folder / "p-4be19c27.json").write_text(json.dumps({**shop.stored(made), "id": "p-4be19c27"}))
    (folder / f"{made}.json").unlink()
    message = shop.refused(*DISMISS, session="guard-1", reason="reading_a_list")["message"].lower()
    assert "p-4be19c27" in message and "settle or discard" in message and "another session" in message


def test_R7_T11_the_refusal_holds_no_text(shop):
    read_by(shop, "guard-1", "- secret-marker")
    assert "secret-marker" not in json.dumps(shop.refused(*DISMISS, session="guard-1"))


def test_R7_T12_reading_verbs_go_on(shop):
    shop.make_feature("shop-api-2")
    shop.plan()
    shop.start_run()
    shop.record_run()
    read_by(shop)
    for args in (("list", "shop-api"), ("show", "shop-api-1"), ("changes", "shop-api"), ("trail", "--run", RUN_A)):
        assert shop.run("backlog", *args, session="guard-1") == shop.run("backlog", *args, session="other-1")
        shop.ok("backlog", *args, session="guard-1")


def test_R7_T13_its_own_proposal(shop):
    made = shop.compare("- a", session="guard-1")["id"]
    shop.propose(made, verdict(shop), session="guard-1")
    shop.decide(made, {"entry": 1, "do": "file", "impact": "high"}, session="guard-1")
    assert shop.accept(made, session="guard-1")["state"] == "settled"


def test_R7_T14_every_project_is_looked_at(shop):
    shop.second_project()
    read_by(shop)
    shop.refused("backlog", "dismiss", "cart-web-1", "--reason", "Not wanted", session="guard-1", reason="reading_a_list")


def test_R7_T15_another_session_is_free(shop):
    read_by(shop)
    shop.ok(*DISMISS, session="other-1")
    assert shop.states(1) == ["dismissed"]


def test_R7_T16_settled_or_discarded_frees_the_session(shop, tmp_path_factory):
    made = read_by(shop, "guard-1", cfab_list(shop.their_item(2)))
    shop.accept(made)
    shop.ok(*DISMISS, session="guard-1")

    folder = tmp_path_factory.mktemp("second")
    (folder / "cfab").mkdir()
    second = Shop(folder / "cfab", folder)
    second.add_six()
    second.ok("backlog", "discard", "shop-api", read_by(second), session="guard-1")
    second.ok(*DISMISS, session="guard-1")
    assert shop.states(1) == second.states(1) == ["dismissed"]


def test_R7_T17_both_proposals_must_be_over(shop):
    first, _second = read_by(shop), read_by(shop)
    shop.ok("backlog", "discard", "shop-api", first, session="guard-1")
    shop.refused(*DISMISS, session="guard-1", reason="reading_a_list")


def test_R7_T18_no_session_no_guard(shop):
    made = shop.compare("- a")["id"]
    shop.shown(made)
    shop.ok(*DISMISS)
    shop.shown(made, session="")
    shop.ok("backlog", "dismiss", "shop-api-2", "--reason", "Not wanted", session="")
    assert shop.states(1, 2) == ["dismissed", "dismissed"] and shop.stored(made)["read_by"] == []


def of_the_app(shop) -> str:
    return read_by(shop, "guard-1", "- a new thing", "--by", "desktop")


def test_R7_T19_a_proposal_of_the_app_is_decided_there(shop):
    made = of_the_app(shop)
    before = tree_bytes(shop.dir / "backlogs")
    shop.refused("backlog", "decide", "shop-api", made, "--input", "-", session="guard-1", reason="decided_in_the_app",
                 stdin=json.dumps({"decisions": [{"entry": 1, "do": "leave_out"}]}))
    for verb in ("accept", "discard"):
        shop.refused("backlog", verb, "shop-api", made, session="guard-1", reason="decided_in_the_app")
    assert tree_bytes(shop.dir / "backlogs") == before


def test_R7_T20_verdicts_for_a_proposal_of_the_app(shop):
    made = of_the_app(shop)
    shop.propose(made, verdict(shop), session="guard-1")
    assert "1" in shop.stored(made)["verdicts"]


def test_R7_T21_the_app_decides_its_own(shop):
    made = of_the_app(shop)
    shop.decide(made, {"entry": 1, "do": "leave_out"})
    assert shop.accept(made)["state"] == "settled"


def test_R7_T22_a_damaged_proposal_binds_nobody(shop):
    folder = shop.dir / "backlogs" / "shop-api" / "proposals"
    folder.mkdir()
    (folder / "p-0000dead.json").write_text("{")
    shop.ok(*DISMISS, session="guard-5")
    assert shop.states(1) == ["dismissed"]


def test_a_session_changes_no_proposal_that_it_has_not_read(shop):
    read_by(shop)
    other = shop.compare("- b")["id"]
    shop.refused("backlog", "discard", "shop-api", other, session="guard-1", reason="reading_a_list")


@pytest.mark.parametrize("args", [
    ("dismiss", "shop-api-1", "--reason", "--help"),
    ("dismiss", "shop-api-1", "--reason", "Not wanted", "--by", "--help"),
    ("close", "shop-api-1", "--note", "--help"),
])
def test_help_as_the_value_of_an_option_is_no_way_around(shop, args):
    read_by(shop)
    shop.refused("backlog", *args, session="guard-1", reason="reading_a_list")
    assert shop.states(1) == ["open"]


def test_a_reading_session_still_gets_help(shop):
    read_by(shop)
    code, text = shop.run("backlog", "dismiss", "--help", session="guard-1")
    assert code == 0 and "--reason-file" in str(text)


@pytest.mark.parametrize("mode", [("--decisions", '{"backlogs": "replace"}'), ("--replace-all",)])
def test_an_import_replaces_no_backlog_for_a_reading_session(shop, mode):
    bundle = shop.tmp / "all.zip"
    shop.ok("export", "--full", "--out", str(bundle))
    made = read_by(shop, "guard-1", "- a new thing", "--by", "desktop")
    before = tree_bytes(shop.dir / "backlogs")
    shop.refused("import", str(bundle), *mode, session="guard-1", reason="reading_a_list")
    assert tree_bytes(shop.dir / "backlogs") == before
    shop.ok("import", str(bundle), "--decisions", '{"backlogs": "skip"}', session="guard-1")
    shop.ok("import", str(bundle), *mode)
    assert made not in [path.stem for path in shop.proposal_files()]


def test_a_commit_in_progress_hides_no_proposal(shop, monkeypatch):
    """Everything that reads a proposal starts between the two renames of a commit that rewrites it."""
    from cfab_cli.engine import backlog_proposal as bp
    from cfab_cli.validation.errors import PreconditionError

    made = read_by(shop)
    path = shop.proposal_files()[0]
    found, readers = {}, []

    def note(name, read):
        try:
            found[name] = read()
        except PreconditionError as exc:
            found[name] = exc.details["reason"]

    reads = {
        "one": lambda: bp.read_proposal(shop.dir, "shop-api", made)["id"],
        "all": lambda: [p["id"] for p in bp.read_proposals(shop.dir, "shop-api")[0]],
        "guard": lambda: bp.require_no_open_list(shop.dir, "guard-1"),
    }
    real = os.replace

    def replace(src, dst, *args, **kwargs):
        real(src, dst, *args, **kwargs)
        if str(src) == str(path) and not readers:
            readers.extend(threading.Thread(target=note, args=each) for each in reads.items())
            for reader in readers:
                reader.start()
            time.sleep(0.2)

    monkeypatch.setattr(os, "replace", replace)
    shop.propose(made, verdict(shop))
    for reader in readers:
        reader.join()
    assert found == {"one": made, "all": [made], "guard": "reading_a_list"}


def test_a_discard_waits_for_a_commit_in_progress(shop, monkeypatch):
    from cfab_cli.engine import backlog_proposal as bp

    made = shop.compare("- a")["id"]
    path, gone, threads = shop.proposal_files()[0], [], []
    real = os.replace

    def replace(src, dst, *args, **kwargs):
        real(src, dst, *args, **kwargs)
        if str(src) == str(path) and not threads:
            threads.append(threading.Thread(target=lambda: gone.append(bp.discard(shop.dir, "shop-api", made))))
            threads[0].start()
            time.sleep(0.2)

    monkeypatch.setattr(os, "replace", replace)
    shop.propose(made, verdict(shop))
    threads[0].join()
    assert gone == [path] and not path.exists()
