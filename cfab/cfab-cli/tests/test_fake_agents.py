"""The agents that the session tests start behave like the real ones where a program asks them something."""

import re
import subprocess

from tests.session_lab import FAKE_AGENTS


def test_R8_T27_the_fake_agent_says_its_version_and_keeps_its_log(session_lab):
    done = subprocess.run([str(FAKE_AGENTS / "claude"), "--version"], env=session_lab.env(), stdin=subprocess.DEVNULL,
                          capture_output=True, text=True, check=False, timeout=30)
    assert done.returncode == 0
    assert re.fullmatch(r"\d+\.\d+\.\d+[^\n]*\n", done.stdout)
    (pid,) = session_lab.agent_pids()
    (entry,) = session_lab.agent_log(pid, "start")
    assert entry["argv"] == ["--version"]
