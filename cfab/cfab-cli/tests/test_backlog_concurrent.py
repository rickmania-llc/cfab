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
