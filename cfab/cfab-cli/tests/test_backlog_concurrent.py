"""Requirement 1 & 5 concurrency tests for project backlogs."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

from tests.backlog_support import invoke, register_project_entry, seed_store


def test_R1_T11_twenty_concurrent_writers_allocate_unique_sequential_numbers(cfab_dir: Path) -> None:
    seed_store(cfab_dir)
    register_project_entry(cfab_dir, "inventory-service")

    script = (
        "import sys; from pathlib import Path; "
        "from cfab_cli.engine import backlog as bl; "
        "cfab_dir = Path(sys.argv[1]); idx = sys.argv[2]; "
        "bl.write_new_items(cfab_dir, 'inventory-service', "
        "[{'title': f'Concurrent item {idx}', 'type': 'bug', 'type_sure': True, 'impact': 'medium'}], by='worker')"
    )
    env = dict(os.environ)
    env["CFAB_DIR"] = str(cfab_dir)
    env["CFAB_SESSIONS_RECORD"] = "off"

    procs = [
        subprocess.Popen([sys.executable, "-c", script, str(cfab_dir), str(i)], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        for i in range(20)
    ]
    results = []
    try:
        for p in procs:
            out, err = p.communicate(timeout=60)
            results.append((p.returncode, out, err))
    finally:
        for p in procs:
            if p.poll() is None:
                p.kill()
                p.wait()

    for rc, out, err in results:
        assert rc == 0, f"worker failed ({rc}): stdout={out!r} stderr={err!r}"

    items_dir = cfab_dir / "backlogs" / "inventory-service" / "items"
    files = sorted(int(p.stem) for p in items_dir.glob("*.json"))
    assert files == list(range(1, 21))

    uids = set()
    for n in files:
        data = json.loads((items_dir / f"{n}.json").read_text(encoding="utf-8"))
        assert data["number"] == n
        uids.add(data["uid"])
    assert len(uids) == 20

    meta = json.loads((cfab_dir / "backlogs" / "inventory-service" / "backlog.json").read_text(encoding="utf-8"))
    assert meta["next_number"] == 21

    code, val = invoke(cfab_dir, ["validate"])
    assert code == 0, val
    assert val["result"]["clean"] is True


def test_R5_T8_twenty_concurrent_record_factory_runs_and_reading1_retry(cfab_dir: Path, tmp_path: Path, monkeypatch) -> None:
    from tests.backlog_support import init_git_repo
    from tests.test_backlog_filing import _finding, _make_run_dir, _setup_feature_and_repo

    repo, _ = _setup_feature_and_repo(cfab_dir, tmp_path)
    run_dirs = []
    for r in range(20):
        run_id = f"10000000-0000-4000-8000-{r:012d}"
        items = [
            _finding(
                f"B-{k+1}", f"M-{k+1}",
                impact="medium",
                title=f"Unique defect r{r} k{k} zebra{r}_{k}",
                path=f"src/mod_{r}_{k}.py",
                line=k + 1,
                symbol=f"fn_{r}_{k}",
                evidence=[{"ref": f"src/mod_{r}_{k}.py:{k+1}", "note": "x"}],
            )
            for k in range(3)
        ]
        run_dirs.append((run_id, _make_run_dir(cfab_dir, run_id, repo, items)))

    env = dict(os.environ)
    env["CFAB_DIR"] = str(cfab_dir)
    env["CFAB_SESSIONS_RECORD"] = "off"

    procs = [
        subprocess.Popen(
            [
                sys.executable, "-m", "cfab_cli.cli",
                "record-factory-run", "store-ops", "stock-alerts", "1-stock-alerts",
                "--run-id", rid, "--reports", str(rdir), "--source", "cli",
            ],
            env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        )
        for rid, rdir in run_dirs
    ]
    results = []
    try:
        for p in procs:
            out, err = p.communicate(timeout=120)
            results.append((p.returncode, out, err))
    finally:
        for p in procs:
            if p.poll() is None:
                p.kill()
                p.wait()

    for rc, out, err in results:
        assert rc == 0, f"record-factory-run failed ({rc}): stdout={out!r} stderr={err!r}"

    items_dir = cfab_dir / "backlogs" / "inventory-service" / "items"
    files = sorted(int(p.stem) for p in items_dir.glob("*.json"))
    assert len(files) == 60
    assert files == list(range(1, 61))
    total_sightings = sum(len(json.loads((items_dir / f"{n}.json").read_text(encoding="utf-8"))["sightings"]) for n in files)
    assert total_sightings == 60

    code, val = invoke(cfab_dir, ["validate"])
    assert code == 0 and val["result"]["clean"] is True

    # Reading 1 retry test: simulate concurrent writer modifying backlog.json between pre-lock read and lock acquisition
    from cfab_cli.engine import backlog as bl
    from cfab_cli.engine import problem_filing as pf

    run_extra = "20000000-0000-4000-8000-000000000001"
    run_extra_dir = _make_run_dir(
        cfab_dir, run_extra, repo,
        [_finding("B-1", "M-1", impact="medium", title="readRows drops each row after the first empty line", path="src/import_rows.py", line=3, symbol="readRows")],
    )
    orig_load = bl.load_backlog
    injected = {"done": False}

    def racing_load(store: Path, pid: str):
        res = orig_load(store, pid)
        if not injected["done"] and pid == "inventory-service":
            injected["done"] = True
            bl.write_new_items(
                store, pid,
                [{
                    "title": "readRows stops at the first empty line, so every later row is lost",
                    "type": "bug", "impact": "medium",
                    "place": {"path": "src/import_rows.py", "line": 3, "symbol": "readRows", "commit": None},
                    "sightings": [{"at": "2026-01-01T00:00:00Z", "source": {"kind": "run", "run_id": "other-run", "finding": "B-1"}, "how": "filed", "check": None, "title": "readRows stops at the first empty line, so every later row is lost", "description": "", "impact": "medium", "place": {"path": "src/import_rows.py", "line": 3, "symbol": "readRows", "commit": None}, "evidence": []}],
                }],
                by="peer",
            )
        return res

    monkeypatch.setattr(bl, "load_backlog", racing_load)
    c, e = invoke(cfab_dir, ["backlog", "file-run", run_extra])
    assert c == 0, e
    # Under-lock re-comparison saw item 61 added by the peer and attached as sighting instead of filing duplicate
    assert e["post_cascade"]["backlog"]["seen_again"] == ["inventory-service-61"]
    assert e["post_cascade"]["backlog"]["filed"] == []
