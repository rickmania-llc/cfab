"""Tests for Transaction.write_bytes and the shared run mirror."""

from __future__ import annotations

import importlib
import json
import os
import tempfile
import time
from pathlib import Path

import pytest

PNG = b"\x89PNG\r\n\x1a\n" + bytes(range(256))


@pytest.fixture
def store(tmp_path: Path) -> Path:
    path = tmp_path / "store"
    path.mkdir()
    return path


@pytest.fixture
def txn_cls():
    return importlib.import_module("cfab_cli.engine.transaction").Transaction


@pytest.fixture
def rm():
    return importlib.import_module("cfab_cli.engine.run_mirror")


def _report_files() -> tuple[str, ...]:
    return importlib.import_module("cfab_cli.verbs.planning.record_run").REPORT_FILES


def _reports(tmp_path: Path, evidence: dict[str, bytes] | None = None, listed=None, **texts: str) -> Path:
    reports = tmp_path / "factory_dir"
    reports.mkdir(exist_ok=True)
    for name, content in texts.items():
        (reports / name).write_text(content, encoding="utf-8")
    if evidence is not None:
        for rel, data in evidence.items():
            path = reports / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        _write_index(reports, listed if listed is not None else list(evidence))
    return reports


def _write_index(reports: Path, paths: list[str]) -> None:
    index = reports / "evidence" / "index.json"
    index.parent.mkdir(parents=True, exist_ok=True)
    index.write_text(
        json.dumps({"schema_version": 1, "run_id": "r1", "entries": [{"case": "M-1", "path": p} for p in paths]}),
        encoding="utf-8",
    )


def _mirror(store: Path, txn_cls, rm, reports: Path, names=None) -> object:
    run_dir = store / "planning" / "epics" / "e" / "features" / "f" / "factory-runs" / "r1"
    plan = rm.plan_mirror(reports, run_dir, names if names is not None else _report_files() + rm.RUN_RECORD_FILES)
    with txn_cls(store) as txn:
        plan.stage(txn)
    return plan


def _run_dir(store: Path) -> Path:
    return store / "planning" / "epics" / "e" / "features" / "f" / "factory-runs" / "r1"


def test_R4_T1_fr25_staged_byte_write_lands_byte_for_byte(store: Path, txn_cls) -> None:
    target = store / "factory-runs" / "r1" / "evidence" / "M-1" / "p1-01-login.png"

    with txn_cls(store) as txn:
        txn.write_bytes(target, PNG)

    assert target.read_bytes() == PNG


def test_R4_T2_fr25_staged_byte_write_not_on_disk_before_commit(store: Path, txn_cls) -> None:
    target = store / "x.png"

    with txn_cls(store) as txn:
        txn.write_bytes(target, PNG)
        assert not target.exists()


def test_R4_T3_fr25_exception_discards_staged_byte_writes(store: Path, txn_cls) -> None:
    feature = store / "feature.json"
    feature.write_text('{"a": 1}\n')
    png = store / "evidence" / "M-1" / "a.png"

    with pytest.raises(RuntimeError):
        with txn_cls(store) as txn:
            txn.write_json(feature, {"a": 2})
            txn.write_bytes(png, PNG)
            raise RuntimeError("boom")

    assert feature.read_text() == '{"a": 1}\n'
    assert not png.exists()


def test_R4_T4_fr25_failed_sibling_write_leaves_byte_target_untouched(
    store: Path, txn_cls, monkeypatch: pytest.MonkeyPatch
) -> None:
    png = store / "a.png"
    png.write_bytes(b"OLD")
    real_mkstemp = tempfile.mkstemp

    def failing_mkstemp(*args, **kwargs):
        if str(kwargs.get("prefix", "")).startswith("feature.json"):
            raise OSError("no temp file")
        return real_mkstemp(*args, **kwargs)

    monkeypatch.setattr(tempfile, "mkstemp", failing_mkstemp)
    errors = importlib.import_module("cfab_cli.engine.transaction")

    with pytest.raises(errors.TransactionError):
        with txn_cls(store) as txn:
            txn.write_bytes(png, PNG)
            txn.write_json(store / "feature.json", {"a": 1})

    assert png.read_bytes() == b"OLD"
    assert sorted(p.name for p in store.iterdir() if p.name != "manifest.json") == ["a.png"]


def test_R4_T5_fr25_mirror_copies_reports_and_evidence_byte_for_byte(
    store: Path, tmp_path: Path, txn_cls, rm
) -> None:
    evidence = {"evidence/M-1/p1-01-login.png": PNG, "evidence/M-1/p1-02-note.txt": b"observed\n"}
    reports = _reports(tmp_path, evidence, **{"qc-report.md": "## Verdict: clean\n", "findings.json": '{"items": []}\n'})

    _mirror(store, txn_cls, rm, reports)

    run_dir = _run_dir(store)
    for rel in ("qc-report.md", "findings.json", "evidence/index.json", *evidence):
        assert (run_dir / rel).read_bytes() == (reports / rel).read_bytes()


def test_R4_T6_fr32_file_lists_hold_exactly_the_documented_files(rm) -> None:
    assert rm.RUN_RECORD_FILES == ("findings.json", "e2e-results.json", "test-report.md", "backlog-items.json")
    assert rm.SIGN_OFF_FILES == (
        "review-checklist.md",
        "review-reruns.json",
        "backlog-handoff.md",
        "findings.json",
        "run-metrics.json",
        "backlog-items.json",
    )


def test_R4_T7_fr25_missing_files_skipped_without_error(tmp_path: Path, store: Path, rm) -> None:
    reports = _reports(tmp_path, **{"qc-report.md": "## Verdict: clean\n"})

    plan = rm.plan_mirror(reports, _run_dir(store), _report_files() + rm.RUN_RECORD_FILES)

    assert [target.name for target, _ in plan.text_writes] == ["qc-report.md"]
    assert plan.byte_writes == []
    assert plan.mirrored == ["qc-report.md"]


def test_R4_T8_fr25_mirrored_lists_relative_paths_and_counts_evidence_bytes(
    store: Path, tmp_path: Path, txn_cls, rm
) -> None:
    evidence = {"evidence/M-1/p1-01-login.png": b"x" * 10, "evidence/M-1/p1-02-note.txt": b"y" * 2048}
    reports = _reports(tmp_path, evidence)

    plan = _mirror(store, txn_cls, rm, reports)

    for rel in ("evidence/index.json", "evidence/M-1/p1-01-login.png", "evidence/M-1/p1-02-note.txt"):
        assert rel in plan.mirrored
    assert plan.evidence_bytes == 2058


def test_R4_T9_fr32_unchanged_files_are_not_staged_again(
    store: Path, tmp_path: Path, txn_cls, rm
) -> None:
    evidence = {"evidence/M-1/p1-01-login.png": PNG, "evidence/M-1/p1-02-note.txt": b"n\n"}
    reports = _reports(tmp_path, evidence)
    _mirror(store, txn_cls, rm, reports)
    run_dir = _run_dir(store)
    mtimes = {rel: (run_dir / rel).stat().st_mtime_ns for rel in evidence}
    time.sleep(0.01)

    plan = _mirror(store, txn_cls, rm, reports)

    assert not any("evidence/M-1" in str(target) for target, _ in plan.byte_writes)
    assert plan.evidence_bytes == 0
    assert {rel: (run_dir / rel).stat().st_mtime_ns for rel in evidence} == mtimes


def test_R4_T10_fr32_changed_evidence_file_is_staged_and_counted(
    store: Path, tmp_path: Path, txn_cls, rm
) -> None:
    evidence = {"evidence/M-1/p1-01-login.png": PNG}
    reports = _reports(tmp_path, evidence)
    _mirror(store, txn_cls, rm, reports)
    new_bytes = bytes(range(256)) + bytes(44)
    (reports / "evidence/M-1/p1-01-login.png").write_bytes(new_bytes)

    plan = _mirror(store, txn_cls, rm, reports)

    assert (_run_dir(store) / "evidence/M-1/p1-01-login.png").read_bytes() == new_bytes
    assert plan.evidence_bytes == 300


def _refusal(rm, reports: Path, store: Path):
    errors = importlib.import_module("cfab_cli.validation.errors")
    with pytest.raises(errors.PreconditionError) as caught:
        rm.plan_mirror(reports, _run_dir(store), ("findings.json",))
    return caught.value


def test_R4_T11_fr25_index_entry_climbing_out_refuses(store: Path, tmp_path: Path, rm) -> None:
    reports = _reports(tmp_path, {}, listed=["evidence/../x"], **{"findings.json": "{}"})
    (reports / "x").write_bytes(b"outside")

    exc = _refusal(rm, reports, store)

    assert exc.code == "PRECONDITION_ERROR"
    assert "evidence/../x" in exc.message
    assert not _run_dir(store).exists()


@pytest.mark.parametrize("listed", [".", "./"])
def test_fr25_an_index_path_with_no_folder_refuses_cleanly(store: Path, tmp_path: Path, rm, listed: str) -> None:
    reports = _reports(tmp_path, {}, listed=[listed], **{"findings.json": "{}"})

    exc = _refusal(rm, reports, store)

    assert exc.code == "PRECONDITION_ERROR"
    assert not _run_dir(store).exists()


def test_fr25_a_missing_index_path_outside_evidence_still_refuses(store: Path, tmp_path: Path, rm) -> None:
    reports = _reports(tmp_path, {}, listed=["other/x.png"], **{"findings.json": "{}"})

    exc = _refusal(rm, reports, store)

    assert exc.code == "PRECONDITION_ERROR"
    assert "other/x.png" in exc.message
    assert not _run_dir(store).exists()


def test_R4_T12_fr25_absolute_index_path_refuses(store: Path, tmp_path: Path, rm) -> None:
    reports = _reports(tmp_path, {}, listed=["/etc/passwd"])

    exc = _refusal(rm, reports, store)

    assert exc.code == "PRECONDITION_ERROR"
    assert "/etc/passwd" in exc.message
    assert not _run_dir(store).exists()


def test_R4_T13_fr25_escaping_symlink_refuses(store: Path, tmp_path: Path, rm) -> None:
    reports = _reports(tmp_path, {}, listed=["evidence/M-1/leak.png"])
    (reports / "run-state.json").write_text('{"status": "completed"}')
    (reports / "evidence" / "M-1").mkdir(parents=True)
    os.symlink(reports / "run-state.json", reports / "evidence" / "M-1" / "leak.png")

    exc = _refusal(rm, reports, store)

    assert exc.code == "PRECONDITION_ERROR"
    assert "evidence/M-1/leak.png" in exc.message
    assert not _run_dir(store).exists()


def test_R4_T14_fr25_symlink_inside_evidence_is_mirrored(
    store: Path, tmp_path: Path, txn_cls, rm
) -> None:
    reports = _reports(
        tmp_path,
        {"evidence/M-1/p1-01-login.png": PNG},
        listed=["evidence/M-1/p1-01-login.png", "evidence/M-2/same.png"],
    )
    (reports / "evidence" / "M-2").mkdir()
    os.symlink(reports / "evidence/M-1/p1-01-login.png", reports / "evidence/M-2/same.png")

    _mirror(store, txn_cls, rm, reports)

    assert (_run_dir(store) / "evidence/M-2/same.png").read_bytes() == PNG


def test_R4_T15_fr25_listed_file_that_is_gone_is_skipped(store: Path, tmp_path: Path, rm) -> None:
    reports = _reports(tmp_path, {}, listed=["evidence/M-3/gone.png"])

    plan = rm.plan_mirror(reports, _run_dir(store), ())

    assert not any("gone.png" in str(target) for target, _ in plan.byte_writes)
    assert "evidence/M-3/gone.png" not in plan.mirrored


def test_R4_T16_fr25_unparseable_index_refuses(store: Path, tmp_path: Path, rm) -> None:
    reports = _reports(tmp_path)
    (reports / "evidence").mkdir()
    (reports / "evidence" / "index.json").write_bytes(b"{oops")

    exc = _refusal(rm, reports, store)

    assert exc.code == "PRECONDITION_ERROR"
    assert not _run_dir(store).exists()


def test_R4_T17_fr25_no_evidence_dir_means_no_evidence_mirror(store: Path, tmp_path: Path, rm) -> None:
    reports = _reports(tmp_path, **{"findings.json": "{}"})

    plan = rm.plan_mirror(reports, _run_dir(store), rm.RUN_RECORD_FILES)

    run_dir = _run_dir(store)
    staged = [target.relative_to(run_dir).parts[0] for target, _ in plan.text_writes + plan.byte_writes]
    assert staged == ["findings.json"]
    assert plan.evidence_bytes == 0


def _snapshot(root: Path) -> dict[str, tuple[bytes, int, int]]:
    return {
        str(p.relative_to(root)): (p.read_bytes(), p.stat().st_mode, p.stat().st_mtime_ns)
        for p in root.rglob("*")
        if p.is_file()
    }


def test_R4_T18_fr25_mirroring_never_changes_the_reports_dir(
    store: Path, tmp_path: Path, txn_cls, rm
) -> None:
    evidence = {"evidence/M-1/p1-01-login.png": PNG, "evidence/M-1/p1-02-note.txt": b"n\n"}
    reports = _reports(tmp_path, evidence, **{"qc-report.md": "## Verdict: clean\n", "findings.json": "{}"})
    before = _snapshot(reports)

    _mirror(store, txn_cls, rm, reports)

    assert _snapshot(reports) == before


def test_fr25_unchanged_text_report_is_not_staged_again(store: Path, tmp_path: Path, txn_cls, rm) -> None:
    reports = _reports(tmp_path, **{"qc-report.md": "## Verdict: clean\n"})
    _mirror(store, txn_cls, rm, reports)

    plan = _mirror(store, txn_cls, rm, reports)

    assert plan.text_writes == []
    assert plan.mirrored == ["qc-report.md"]
    assert plan.texts == {"qc-report.md": "## Verdict: clean\n"}


@pytest.mark.parametrize(
    "index",
    [
        {"entries": "nope"},
        ["not", "a", "dict"],
        {"entries": [{"case": "M-1"}]},
        {"entries": [{"path": "qc-report.md"}]},
        {"entries": [{"path": "~/x.png"}]},
    ],
)
def test_fr25_malformed_or_outside_index_entries_refuse(store: Path, tmp_path: Path, rm, index) -> None:
    reports = _reports(tmp_path, **{"qc-report.md": "x"})
    (reports / "evidence").mkdir()
    (reports / "evidence" / "index.json").write_text(json.dumps(index))

    exc = _refusal(rm, reports, store)

    assert exc.code == "PRECONDITION_ERROR"


def test_fr25_duplicate_index_paths_mirror_once_and_evidence_can_be_skipped(
    store: Path, tmp_path: Path, rm
) -> None:
    reports = _reports(
        tmp_path,
        {"evidence/M-1/a.png": PNG},
        listed=["evidence/M-1/a.png", "evidence/M-1/a.png", "evidence/M-1"],
    )

    plan = rm.plan_mirror(reports, _run_dir(store), ())
    skipped = rm.plan_mirror(reports, _run_dir(store), (), include_evidence=False)

    assert plan.mirrored == ["evidence/index.json", "evidence/M-1/a.png"]
    assert plan.evidence_bytes == len(PNG)
    assert len(plan.files_touched) == 2
    assert skipped.mirrored == [] and skipped.byte_writes == []


def test_fr25_unreadable_mirror_copy_is_staged_again(store: Path, tmp_path: Path, txn_cls, rm) -> None:
    reports = _reports(tmp_path, **{"qc-report.md": "## Verdict: clean\n"})
    _mirror(store, txn_cls, rm, reports)
    copy = _run_dir(store) / "qc-report.md"
    copy.chmod(0)
    try:
        plan = rm.plan_mirror(reports, _run_dir(store), ("qc-report.md",))
    finally:
        copy.chmod(0o644)

    assert [target for target, _ in plan.text_writes] == [copy]


def _seed_recordable(cfab_dir: Path) -> Path:
    from tests.conftest import make_epic, make_feature

    make_epic(cfab_dir, "e", features=[{"slug": "f", "status": "complete"}])
    feature_dir = make_feature(
        cfab_dir, "e", "f", status="complete",
        rds=[{"slug": "1-r", "name": "R", "status": "complete", "path": "rds/1-r.md"}],
        plans=[{"slug": "p1", "rd_slug": "1-r", "status": "complete", "path": "plans/p1.md"}],
    )
    return feature_dir / "feature.json"


def _record(cfab_dir: Path, reports: Path) -> tuple[int, dict]:
    from click.testing import CliRunner

    from cfab_cli.cli import cli

    result = CliRunner().invoke(
        cli,
        ["record-factory-run", "e", "f", "1-r", "--run-id", "r1", "--reports", str(reports)],
        catch_exceptions=False,
        obj={"human": False, "cfab_dir": cfab_dir},
    )
    return result.exit_code, json.loads(result.output)


def _store_run_dir(cfab_dir: Path) -> Path:
    return cfab_dir / "planning" / "epics" / "e" / "features" / "f" / "factory-runs" / "r1"


def test_R5_T11_fr25_ac17_run_record_files_mirrored_and_paths_recorded(cfab_dir: Path, tmp_path: Path) -> None:
    feature_file = _seed_recordable(cfab_dir)
    reports = _reports(tmp_path, **{
        "findings.json": '{"items": []}\n',
        "e2e-results.json": '{"status": "pass"}\n',
        "test-report.md": "# Test report\n",
    })

    code, _ = _record(cfab_dir, reports)

    assert code == 0
    run_dir = _store_run_dir(cfab_dir)
    for name in ("findings.json", "e2e-results.json", "test-report.md"):
        assert (run_dir / name).read_bytes() == (reports / name).read_bytes()
    entry = json.loads(feature_file.read_text())["factory_runs"][0]
    assert entry["findings_path"] == "factory-runs/r1/findings.json"
    assert entry["e2e_results_path"] == "factory-runs/r1/e2e-results.json"
    assert entry["test_report_path"] == "factory-runs/r1/test-report.md"


def test_R5_T12_fr25_ac17_evidence_mirrored_and_index_path_recorded(cfab_dir: Path, tmp_path: Path) -> None:
    feature_file = _seed_recordable(cfab_dir)
    reports = _reports(tmp_path, {"evidence/M-1/p1-01-login.png": PNG})

    _, data = _record(cfab_dir, reports)

    assert (_store_run_dir(cfab_dir) / "evidence/M-1/p1-01-login.png").read_bytes() == PNG
    entry = json.loads(feature_file.read_text())["factory_runs"][0]
    assert entry["evidence_index_path"] == "factory-runs/r1/evidence/index.json"
    assert data["post_cascade"]["extra"]["evidence_bytes"] == len(PNG)
    assert "evidence/M-1/p1-01-login.png" in data["post_cascade"]["extra"]["mirrored"]


def test_R5_T13_fr25_traversal_in_index_refuses_and_adds_no_entry(cfab_dir: Path, tmp_path: Path) -> None:
    feature_file = _seed_recordable(cfab_dir)
    reports = _reports(tmp_path, {}, listed=["evidence/../x"], **{"qc-report.md": "## Verdict: clean\n"})
    (reports / "x").write_bytes(b"outside")

    code, data = _record(cfab_dir, reports)

    assert code == 1
    assert data["error"]["code"] == "PRECONDITION_ERROR"
    assert "factory_runs" not in json.loads(feature_file.read_text())
    assert not _store_run_dir(cfab_dir).exists()


def _assert_verb_refuses(cfab_dir: Path, tmp_path: Path, listed: str) -> None:
    feature_file = _seed_recordable(cfab_dir)
    before = feature_file.read_bytes()
    reports = _reports(tmp_path, {}, listed=[listed], **{"findings.json": "{}"})
    (reports / "x").write_bytes(b"outside")

    code, data = _record(cfab_dir, reports)

    assert code == 1
    assert data["error"]["code"] == "PRECONDITION_ERROR"
    assert listed in data["error"]["message"]
    assert feature_file.read_bytes() == before
    assert not _store_run_dir(cfab_dir).exists()


def test_R4_T11_fr25_verb_refuses_index_path_climbing_out(cfab_dir: Path, tmp_path: Path) -> None:
    _assert_verb_refuses(cfab_dir, tmp_path, "evidence/../x")


def test_R4_T12_fr25_verb_refuses_absolute_index_path(cfab_dir: Path, tmp_path: Path) -> None:
    _assert_verb_refuses(cfab_dir, tmp_path, "/etc/passwd")


def test_R4_T13_fr25_verb_refuses_escaping_symlink(cfab_dir: Path, tmp_path: Path) -> None:
    feature_file = _seed_recordable(cfab_dir)
    before = feature_file.read_bytes()
    reports = _reports(tmp_path, {}, listed=["evidence/M-1/leak.png"])
    (reports / "run-state.json").write_text('{"status": "completed"}')
    (reports / "evidence" / "M-1").mkdir(parents=True)
    os.symlink(reports / "run-state.json", reports / "evidence" / "M-1" / "leak.png")

    code, data = _record(cfab_dir, reports)

    assert code == 1
    assert data["error"]["code"] == "PRECONDITION_ERROR"
    assert "evidence/M-1/leak.png" in data["error"]["message"]
    assert feature_file.read_bytes() == before
    assert not _store_run_dir(cfab_dir).exists()


def test_R4_T16_fr25_verb_refuses_unparseable_index(cfab_dir: Path, tmp_path: Path) -> None:
    feature_file = _seed_recordable(cfab_dir)
    before = feature_file.read_bytes()
    reports = _reports(tmp_path, **{"qc-report.md": "## Verdict: clean\n"})
    (reports / "evidence").mkdir()
    (reports / "evidence" / "index.json").write_bytes(b"{oops")

    code, data = _record(cfab_dir, reports)

    assert code == 1
    assert data["error"]["code"] == "PRECONDITION_ERROR"
    assert feature_file.read_bytes() == before
    assert not _store_run_dir(cfab_dir).exists()
