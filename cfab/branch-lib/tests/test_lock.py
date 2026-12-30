"""Who gets the branch lock, with real processes that start together."""

import json
import os
import subprocess
import sys
import time

import pytest

from cfab_branch import lock as lock_mod

WORKER = """
import os, sys, time
from pathlib import Path
from cfab_branch.lock import BranchLock
lock_file, inside, start = Path(sys.argv[1]), sys.argv[2], float(sys.argv[3])
time.sleep(max(0, start - time.time()))
for _ in range(15):
    lock = BranchLock(lock_file, timeout=30)
    while not lock._acquire():
        time.sleep(0.0005)
    try:
        os.close(os.open(inside, os.O_CREAT | os.O_EXCL))
        time.sleep(0.001)
        os.unlink(inside)
    finally:
        lock.__exit__(None, None, None)
"""


def env():
    return {**os.environ, "PYTHONPATH": os.pathsep.join(p for p in sys.path if p)}


def test_only_one_of_several_processes_is_inside(tmp_path):
    start = str(time.time() + 0.6)
    lock_file, inside = tmp_path / "root" / ".branch-lock", tmp_path / "inside"
    workers = [subprocess.Popen([sys.executable, "-c", WORKER, lock_file, inside, start], env=env(), stderr=subprocess.PIPE)
               for _ in range(4)]
    assert [(each.communicate(timeout=60)[1], each.returncode) for each in workers] == [(b"", 0)] * 4
    assert not lock_file.exists()


def test_a_second_taker_waits_and_is_told_who_has_it(tmp_path):
    lock_file = tmp_path / ".branch-lock"
    first, second = lock_mod.BranchLock(lock_file), lock_mod.BranchLock(lock_file, timeout=0)
    first.operation = "switch"
    with first:
        assert second.is_locked()
        with pytest.raises(TimeoutError, match=f"held by PID {os.getpid()} for 'switch'"):
            second.__enter__()
        assert json.loads(lock_file.read_text())["operation"] == "switch"
    assert not lock_file.exists() and not second.is_locked()


@pytest.mark.parametrize("left", ["", "{", "[]", '{"pid": null}', '{"pid": "x"}', '{"pid": 999999999}'])
def test_what_a_dead_process_left_keeps_nobody_out(tmp_path, left):
    lock_file = tmp_path / ".branch-lock"
    lock_file.write_text(left)
    with lock_mod.BranchLock(lock_file, timeout=0):
        assert json.loads(lock_file.read_text())["pid"] == os.getpid()
    lock_file.write_text(left)
    assert not lock_mod.BranchLock(lock_file).is_locked() and not lock_file.exists()


def test_an_older_version_that_only_wrote_the_file_is_respected(tmp_path):
    lock_file = tmp_path / ".branch-lock"
    lock_file.write_text(json.dumps({"pid": os.getppid()}))
    with pytest.raises(TimeoutError):
        lock_mod.BranchLock(lock_file, timeout=0).__enter__()
    assert lock_file.exists()


def test_leaving_does_not_remove_the_lock_of_another(tmp_path):
    lock_file = tmp_path / ".branch-lock"
    first, second = lock_mod.BranchLock(lock_file, timeout=0), lock_mod.BranchLock(lock_file, timeout=0)
    first.__enter__()
    lock_file.unlink()
    with second:
        first.__exit__(None, None, None)
        assert lock_file.exists()
