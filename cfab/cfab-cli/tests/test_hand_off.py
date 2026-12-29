"""The mark of a review's follow-up: who writes it, the verb that closes it, and what validate says of it."""

from __future__ import annotations

import json
import re
import threading
import time
from pathlib import Path
from typing import Any

import pytest

from tests.roadmap_support import append_log, create, doc, edit_roadmap, feature_file, invoke, item, roadmap_dir, seed

EPIC, FEATURE, RUN = "store-ops", "stock-alerts", "5a6b7c8d-1e2f-4a3b-8c4d-5e6f7a8b9c0d"
OTHER_RUN = "6b7c8d9e-1e2f-4a3b-8c4d-5e6f7a8b9c0d"
SIGNED, LATER = "2026-12-20T10:00:00Z", "2026-12-21T10:00:00Z"
TEXT = "# Backlog hand-off\n\n## B-1 Cart totals\n\nRound them half up.\n"
ISO = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
PLANNER_SKILL = Path(__file__).resolve().parents[2] / "deploy/claude-skills/cfab-planner/SKILL.md"


@pytest.fixture
def store(cfab_dir):
    seed(cfab_dir, {FEATURE: "complete"}, epic=EPIC)
    return cfab_dir


def path_of(store, feature: str = FEATURE) -> Path:
    return feature_file(store, feature, EPIC)


def entry_of(store, run_id: str = RUN, feature: str = FEATURE) -> dict[str, Any]:
    runs = json.loads(path_of(store, feature).read_text(encoding="utf-8"))["factory_runs"]
    return next(run for run in runs if run["run_id"] == run_id)


def mark_of(store, run_id: str = RUN, feature: str = FEATURE) -> Any:
    return entry_of(store, run_id, feature).get("hand_off")


def edit_entry(store, change, run_id: str = RUN, feature: str = FEATURE) -> None:
    data = json.loads(path_of(store, feature).read_text(encoding="utf-8"))
    change(next(run for run in data["factory_runs"] if run["run_id"] == run_id))
    path_of(store, feature).write_text(json.dumps(data, indent=2), encoding="utf-8")


def reports(tmp_path, text: str | None = None, results: Any = None, name: str = "factory_dir") -> Path:
    folder = tmp_path / name
    folder.mkdir(exist_ok=True)
    if text is not None:
        (folder / "backlog-handoff.md").write_text(text, encoding="utf-8")
    if results is not None:
        (folder / "e2e-results.json").write_text(json.dumps(results), encoding="utf-8")
    return folder


def record(store, folder: Path, run_id: str = RUN, feature: str = FEATURE) -> None:
    code, answer = invoke(store, ["record-factory-run", EPIC, feature, "1-x", "--run-id", run_id, "--reports", str(folder)])
    assert code == 0, answer


def sign(store, folder: Path | None = None, at: str = SIGNED, run_id: str = RUN, feature: str = FEATURE,
         outcome: str = "approved") -> tuple[int, Any]:
    given = ["--reports", str(folder)] if folder else []
    return invoke(store, ["record-sign-off", EPIC, feature, "1-x", "--run-id", run_id, "--outcome", outcome,
                          "--signed-at", at, *given])


def signed(store, tmp_path, text: str | None = TEXT, run_id: str = RUN, feature: str = FEATURE, at: str = SIGNED) -> None:
    folder = reports(tmp_path, text, name=f"r-{run_id[:8]}")
    record(store, folder, run_id, feature)
    code, answer = sign(store, folder, at, run_id, feature)
    assert code == 0, answer


def handled(store, *extra: str, run_id: str = RUN, epic: str = EPIC, feature: str = FEATURE) -> tuple[int, Any]:
    return invoke(store, ["mark-hand-off-handled", epic, feature, "--run-id", run_id, *extra])


def refused(result: tuple[int, Any], reason: str | None = None) -> dict[str, Any]:
    code, answer = result
    assert code == 1 and answer["error"]["code"] == "PRECONDITION_ERROR", answer
    if reason:
        assert answer["error"]["details"]["reason"] == reason
    return answer["error"]["details"]


def planning_files(store) -> dict[str, bytes]:
    root = store / "planning"
    return {str(p.relative_to(root)): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file() and p.suffix != ".lock"}


def test_R1_T1_BC1_a_follow_up_text_marks_the_entry_open(store, tmp_path):
    signed(store, tmp_path)
    assert mark_of(store) == {"signed_at": SIGNED, "state": "open", "handled_at": None, "by": None, "note": None}


def test_R1_T2_BC1_only_none_marks_the_entry_none(store, tmp_path):
    signed(store, tmp_path, "  (none)\n")
    assert (mark_of(store)["state"], mark_of(store)["signed_at"]) == ("none", SIGNED)


@pytest.mark.parametrize("text", ["", "  \n\n \n"])
def test_R1_T3_BC1_a_blank_file_marks_the_entry_none(store, tmp_path, text):
    signed(store, tmp_path, text)
    assert mark_of(store)["state"] == "none"


def test_R1_T4_BC1_a_missing_file_marks_the_entry_none(store, tmp_path):
    signed(store, tmp_path, None)
    assert mark_of(store)["state"] == "none"


def mirror_text(store, text: str) -> None:
    mirror = path_of(store).parent / "factory-runs" / RUN
    mirror.mkdir(parents=True, exist_ok=True)
    (mirror / "backlog-handoff.md").write_text(text, encoding="utf-8")


def test_R1_T5_BC1_without_reports_the_mirrored_text_decides(store, tmp_path):
    record(store, reports(tmp_path))
    mirror_text(store, TEXT)
    assert sign(store)[0] == 0
    assert mark_of(store)["state"] == "open"


def test_R1_T6_BC1_the_reports_text_wins_over_the_mirrored_one(store, tmp_path):
    record(store, reports(tmp_path))
    mirror_text(store, TEXT)
    assert sign(store, reports(tmp_path, "(none)"))[0] == 0
    assert mark_of(store)["state"] == "none"


def test_BC1_reports_without_the_file_leave_it_to_the_mirrored_text(store, tmp_path):
    record(store, reports(tmp_path))
    mirror_text(store, TEXT)
    assert sign(store, reports(tmp_path))[0] == 0
    assert mark_of(store)["state"] == "open"


def test_R1_T7_BC1_a_new_sign_off_after_handled_is_open_again(store, tmp_path):
    signed(store, tmp_path)
    assert handled(store)[0] == 0
    assert sign(store, reports(tmp_path, TEXT), LATER)[0] == 0
    assert mark_of(store) == {"signed_at": LATER, "state": "open", "handled_at": None, "by": None, "note": None}


def test_R1_T8_BC1_a_refused_sign_off_writes_no_mark(store, tmp_path):
    folder = reports(tmp_path, TEXT, {"cases": [{"id": "M-2", "result": "fail"}]})
    record(store, folder)
    before = path_of(store).read_bytes()
    refused(sign(store, folder), "waiver_missing")
    assert path_of(store).read_bytes() == before and mark_of(store) is None


def test_R1_T9_BC1_recording_the_run_again_keeps_its_mark(store, tmp_path):
    signed(store, tmp_path)
    assert handled(store, "--note", "all filed")[0] == 0
    before = mark_of(store)
    record(store, reports(tmp_path))
    assert mark_of(store) == before and before["state"] == "handled"


def test_R1_T10_BC1_the_verb_sets_an_open_mark_to_handled(store, tmp_path):
    signed(store, tmp_path)
    code, answer = handled(store, "--signed-at", SIGNED, "--note", "all three filed")
    assert code == 0
    assert answer["post_cascade"]["statuses"] == {RUN: "handled"}
    assert answer["post_cascade"]["files_touched"] == [str(path_of(store))]
    mark = mark_of(store)
    assert ISO.match(mark.pop("handled_at"))
    assert mark == {"signed_at": SIGNED, "state": "handled", "by": "cfab-planner", "note": "all three filed"}


def test_R1_T11_BC1_the_verb_needs_no_time_and_no_note(store, tmp_path):
    signed(store, tmp_path)
    assert handled(store)[0] == 0
    assert (mark_of(store)["state"], mark_of(store)["note"]) == ("handled", None)


def test_R1_T12_BC1_none_and_a_missing_mark_become_handled(store, tmp_path):
    signed(store, tmp_path, "(none)")
    signed(store, tmp_path, TEXT, OTHER_RUN, at=LATER)
    edit_entry(store, lambda entry: entry.pop("hand_off"), OTHER_RUN)
    for run_id, at in ((RUN, SIGNED), (OTHER_RUN, LATER)):
        assert handled(store, run_id=run_id)[0] == 0
        assert (mark_of(store, run_id)["state"], mark_of(store, run_id)["signed_at"]) == ("handled", at)


def test_R1_T13_BC1_a_second_call_succeeds_and_writes_nothing(store, tmp_path):
    signed(store, tmp_path)
    handled(store, "--note", "first")
    before = path_of(store).read_bytes()
    code, answer = handled(store, "--note", "second")
    assert code == 0 and answer["post_cascade"]["statuses"] == {RUN: "unchanged"}
    assert answer["post_cascade"]["files_touched"] == [] and path_of(store).read_bytes() == before


def test_R1_T14_BC1_an_unknown_epic_or_feature_is_refused(store):
    before = planning_files(store)
    refused(handled(store, epic="nope"))
    refused(handled(store, feature="nope"))
    assert planning_files(store) == before
    assert not (store / "planning/epics/nope").exists() and not path_of(store, "nope").parent.exists()


def test_R1_T15_BC1_a_run_never_recorded_is_refused(store):
    refused(handled(store), "run_not_recorded")


def test_R1_T16_BC1_a_run_without_a_sign_off_is_refused(store, tmp_path):
    record(store, reports(tmp_path, TEXT))
    refused(handled(store), "not_signed_off")
    assert mark_of(store) is None


def test_R1_T17_BC1_an_older_sign_off_time_is_refused_with_both_times(store, tmp_path):
    signed(store, tmp_path, at=LATER)
    details = refused(handled(store, "--signed-at", SIGNED), "newer_sign_off")
    assert {SIGNED, LATER} <= set(details.values())
    assert mark_of(store)["state"] == "open"


def test_BC1_a_run_id_that_is_a_path_is_refused(store):
    code, answer = handled(store, run_id="../x")
    assert code == 1 and answer["error"]["code"] == "VALIDATION_ERROR"


def test_R1_T18_BC1_the_verb_changes_no_status(store, tmp_path):
    signed(store, tmp_path)
    data = json.loads(path_of(store).read_text(encoding="utf-8"))
    data.update(status="complete", updated_at=SIGNED)
    data["plans"][0]["executed"] = False
    path_of(store).write_text(json.dumps(data), encoding="utf-8")
    before = planning_files(store)
    assert handled(store)[0] == 0
    after = planning_files(store)
    name = str(path_of(store).relative_to(store / "planning"))
    assert [key for key in after if after[key] != before.get(key)] == [name]
    now = json.loads(after[name])
    assert now.pop("updated_at") != data.pop("updated_at")
    assert now["factory_runs"][0].pop("hand_off") != data["factory_runs"][0].pop("hand_off")
    assert now == data


@pytest.fixture
def launched(store, tmp_path):
    signed(store, tmp_path)
    assert create(store, tmp_path, slug="launch", epic=EPIC)[0] == 0
    return store


def absorb(store, tmp_path, *pairs: tuple[str, str], **entry: Any) -> tuple[int, Any]:
    absorbed = [{"run_id": run_id, "signed_at": at} for run_id, at in pairs]
    return append_log(store, tmp_path, {"summary": "Absorbed", "absorbed": absorbed, **entry}, "launch", EPIC)


def log_bytes(store) -> bytes:
    return (roadmap_dir(store, "launch", EPIC) / "log.json").read_bytes()


def test_R1_T19_BC1_a_log_entry_marks_what_it_absorbs(launched, tmp_path):
    code, answer = absorb(launched, tmp_path, (RUN, SIGNED))
    assert code == 0
    assert answer["post_cascade"]["extra"]["hand_offs_handled"] == [{"feature": FEATURE, "run_id": RUN}]
    touched = answer["post_cascade"]["files_touched"]
    assert set(touched) == {str(path_of(launched)), str(roadmap_dir(launched, "launch", EPIC) / "log.json")}
    mark = mark_of(launched)
    assert ISO.match(mark["handled_at"])
    assert (mark["state"], mark["by"], mark["signed_at"]) == ("handled", "roadmap:launch", SIGNED)


def test_R1_T20_BC1_a_log_entry_marks_a_run_without_a_mark(launched, tmp_path):
    edit_entry(launched, lambda entry: entry.pop("hand_off"))
    assert absorb(launched, tmp_path, (RUN, SIGNED))[0] == 0
    assert (mark_of(launched)["state"], mark_of(launched)["signed_at"]) == ("handled", SIGNED)


def test_R1_T21_BC1_one_log_entry_marks_two_features(launched, tmp_path):
    seed(launched, {"cart-sync": "complete"}, epic=EPIC)
    signed(launched, tmp_path, run_id=OTHER_RUN, feature="cart-sync", at=LATER)
    code, answer = absorb(launched, tmp_path, (RUN, SIGNED), (OTHER_RUN, LATER))
    assert code == 0
    assert sorted(each["feature"] for each in answer["post_cascade"]["extra"]["hand_offs_handled"]) == ["cart-sync", FEATURE]
    assert mark_of(launched)["state"] == mark_of(launched, OTHER_RUN, "cart-sync")["state"] == "handled"


def test_R1_T22_BC1_a_pair_that_fits_nothing_is_no_error(launched, tmp_path):
    before = path_of(launched).read_bytes()
    code, answer = absorb(launched, tmp_path, (RUN, "2026-12-19T10:00:00Z"), (OTHER_RUN, SIGNED))
    assert code == 0 and answer["post_cascade"]["extra"]["hand_offs_handled"] == []
    assert len(json.loads(log_bytes(launched))["entries"]) == 1
    assert path_of(launched).read_bytes() == before


def test_R1_T23_BC1_a_refused_log_entry_marks_nothing(launched, tmp_path):
    before = log_bytes(launched)
    assert absorb(launched, tmp_path, (RUN, SIGNED), summary="")[0] == 1
    assert log_bytes(launched) == before and mark_of(launched)["state"] == "open"
    log = roadmap_dir(launched, "launch", EPIC) / "log.json"
    log.write_text("{broken", encoding="utf-8")
    assert absorb(launched, tmp_path, (RUN, SIGNED))[0] == 1
    assert log.read_text(encoding="utf-8") == "{broken" and mark_of(launched)["state"] == "open"


def test_R1_T24_BC1_a_sign_off_that_arrives_meanwhile_stays_open(launched, tmp_path):
    from cfab_cli.engine.transaction import advisory_lock

    answers = []
    with advisory_lock(path_of(launched)):
        log = threading.Thread(target=lambda: answers.append(absorb(launched, tmp_path, (RUN, SIGNED))))
        log.start()
        # epic.json is locked first, so once it is taken the log entry waits for the feature.
        deadline = time.monotonic() + 10
        while not _is_locked(roadmap_dir(launched, "launch", EPIC).parents[1] / "epic.json"):
            assert time.monotonic() < deadline
            time.sleep(0.01)
        edit_entry(launched, lambda entry: entry.update(
            sign_off={**entry["sign_off"], "signed_at": LATER},
            hand_off={"signed_at": LATER, "state": "open", "handled_at": None, "by": None, "note": None}))
    log.join(20)
    assert answers[0][0] == 0 and answers[0][1]["post_cascade"]["extra"]["hand_offs_handled"] == []
    assert entry_of(launched)["sign_off"]["signed_at"] == LATER
    assert (mark_of(launched)["state"], mark_of(launched)["signed_at"]) == ("open", LATER)


def _is_locked(path: Path) -> bool:
    import fcntl

    lock = path.with_name(path.name + ".lock")
    if not lock.exists():
        return False
    with open(lock, "w", encoding="utf-8") as handle:
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return True
    return False


def issues(store) -> list[str]:
    return invoke(store, ["validate"])[1]["result"]["issues"]


def good_mark(state: str, handled_at: str | None = None) -> dict[str, Any]:
    return {"signed_at": SIGNED, "state": state, "handled_at": handled_at, "by": None, "note": None}


def put_runs(store, marks: list[Any]) -> None:
    data = json.loads(path_of(store).read_text(encoding="utf-8"))
    data["factory_runs"] = [
        {"run_id": f"run-{index}", "sign_off": {"outcome": "approved", "signed_at": SIGNED},
         **({"hand_off": mark} if mark is not None else {})}
        for index, mark in enumerate(marks)
    ]
    path_of(store).write_text(json.dumps(data), encoding="utf-8")


def test_R1_T25_BC1_validate_accepts_good_marks_and_none(store):
    put_runs(store, [good_mark("open"), good_mark("none"), good_mark("handled", LATER), None])
    assert not [issue for issue in issues(store) if "hand_off" in issue]


def test_R1_T26_BC1_validate_reports_each_wrong_mark_by_its_place(store):
    put_runs(store, ["yes", good_mark("done"), {**good_mark("open"), "signed_at": LATER},
                     {**good_mark("open"), "signed_at": "soon"}, good_mark("handled"), good_mark("open", LATER)])
    found = issues(store)
    for index in range(6):
        prefix = f"epic/{EPIC}/feature/{FEATURE}: factory_runs[run-{index}].hand_off"
        assert [issue for issue in found if issue.startswith(prefix)], (index, found)


def test_R1_T28_BC1_the_planner_skill_names_the_verb_once():
    text = PLANNER_SKILL.read_text(encoding="utf-8")
    assert text.count("cfab mark-hand-off-handled") == 1
    paragraph = text.split("**Review hand-off.**", 1)[1].split("\n### ", 1)[0]
    line = next(line for line in paragraph.splitlines() if "cfab mark-hand-off-handled" in line)
    assert "--run-id" in line and "--signed-at" in line


def test_BC1_a_handled_follow_up_leaves_the_roadmaps_own_list(store, tmp_path):
    signed(store, tmp_path)
    assert create(store, tmp_path, doc(items=[item("A", feature=FEATURE, stub_status=None)]), slug="launch", epic=EPIC)[0] == 0
    edit_roadmap(store, lambda stored: stored.update(created_at="2026-12-01T00:00:00Z"), "launch", EPIC)

    def waiting():
        bundle = invoke(store, ["context", "roadmap", EPIC, "launch", "--for", "planner"])[1]["data"]
        return [each["run_id"] for each in bundle["since"]["handoffs"]]

    assert waiting() == [RUN]
    assert absorb(store, tmp_path, (RUN, SIGNED))[0] == 0
    assert waiting() == [] and mark_of(store)["state"] == "handled"
