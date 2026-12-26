"""The first client adapter, run over synthetic transcript trees built in tmp_path."""

from __future__ import annotations

import json
import os
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

RUN = "run-0001"
OTHER_RUN = "run-0002"
T0 = datetime(2026, 1, 5, 9, 0, tzinfo=timezone.utc)


def at(minutes: float) -> str:
    return (T0 + timedelta(minutes=minutes)).isoformat().replace("+00:00", "Z")


def assistant(
    message_id: str,
    when: str,
    *,
    model: str = "example-model-a",
    input: int = 0,
    output: int = 0,
    cache_read: int = 0,
    cache_creation: int | None = None,
    split: dict | None = None,
    sidechain: bool = False,
) -> dict:
    usage = {"input_tokens": input, "output_tokens": output, "cache_read_input_tokens": cache_read}
    if cache_creation is not None:
        usage["cache_creation_input_tokens"] = cache_creation
    if split is not None:
        usage["cache_creation"] = split
    return {
        "type": "assistant",
        "timestamp": when,
        "isSidechain": sidechain,
        "uuid": f"uuid-{message_id}-{when}",
        "message": {"id": message_id, "model": model, "usage": usage},
    }


def mention(run_id: str = RUN) -> dict:
    return {"type": "user", "message": {"role": "user", "content": f"- factory_dir: ~/.cfab/factory/runs/{run_id}"}}


class Tree:
    def __init__(self, root: Path, session: str = "session-aaaa1111", project: str = "-work-inventory") -> None:
        self.session_dir = root / project / session
        self.subagents = self.session_dir / "subagents"
        self.subagents.mkdir(parents=True)

    def agent(self, agent_id: str, agent_type: str | None = None, *, parent: str | None = None,
              description: str = "", lines=()) -> None:
        meta: dict = {"agentType": agent_type, "description": description}
        if parent is not None:
            meta["parentAgentId"] = parent
        (self.subagents / f"agent-{agent_id}.meta.json").write_text(json.dumps(meta), encoding="utf-8")
        self._write(self.subagents / f"agent-{agent_id}.jsonl", lines)

    def main(self, lines) -> None:
        self._write(self.session_dir.parent / f"{self.session_dir.name}.jsonl", lines)

    @staticmethod
    def _write(path: Path, lines) -> None:
        path.write_text(
            "".join((line if isinstance(line, str) else json.dumps(line)) + "\n" for line in lines),
            encoding="utf-8",
        )


@pytest.fixture
def root(tmp_path: Path) -> Path:
    path = tmp_path / "projects"
    path.mkdir()
    return path


def _collect(mods, root: Path, *, started_at: str | None = None) -> dict:
    adapter = mods.usage_adapters.claude_code.ClaudeCodeAdapter(transcript_root=root)
    return adapter.collect(
        run_id=RUN, started_at=started_at or T0.isoformat(), deadline=time.monotonic() + 30
    )


def _sum(rows: list[dict], field: str, **match) -> int:
    return sum(row[field] for row in rows if all(row[key] == value for key, value in match.items()))


class TestR11TranscriptReading:
    def test_streamed_duplicates_count_once_with_the_largest_output(self, bookkeeping_modules, root: Path) -> None:
        Tree(root).agent("e1", "factory-execute", lines=[
            mention(),
            assistant("m1", at(1), input=10, output=5),
            assistant("m1", at(1.01), input=10, output=40),
            assistant("m1", at(1.02), input=10, output=12),
        ])

        rows = _collect(bookkeeping_modules, root)["rows"]

        assert rows == [{
            "phase": "executing", "role": "orchestrator", "model": "example-model-a",
            "input": 10, "cache_write": 0, "cache_write_long": 0, "cache_read": 0, "output": 40, "calls": 1,
        }]

    def test_synthetic_usage_less_non_assistant_and_malformed_lines_are_skipped(
        self, bookkeeping_modules, root: Path
    ) -> None:
        Tree(root).agent("q1", "factory-qc", lines=[
            mention(),
            "{not json",
            {"type": "user", "message": {"usage": {"input_tokens": 999}}},
            assistant("syn", at(1), model="<synthetic>", input=999),
            {"type": "assistant", "timestamp": at(2), "message": {"id": "nousage", "model": "example-model-a"}},
            {"type": "assistant", "timestamp": at(2), "message": "not an object"},
            assistant("real", at(3), input=7, output=1),
        ])

        rows = _collect(bookkeeping_modules, root)["rows"]

        assert _sum(rows, "input") == 7
        assert _sum(rows, "calls") == 1

    def test_message_without_id_falls_back_to_the_line_uuid(self, bookkeeping_modules, root: Path) -> None:
        line = assistant("x", at(1), input=3)
        del line["message"]["id"]
        Tree(root).agent("q1", "factory-qc", lines=[mention(), line])

        assert _sum(_collect(bookkeeping_modules, root)["rows"], "input") == 3

    def test_cache_split_present_and_absent(self, bookkeeping_modules, root: Path) -> None:
        Tree(root).agent("t1", "factory-triage", lines=[
            mention(),
            assistant("split", at(1), cache_creation=100,
                      split={"ephemeral_5m_input_tokens": 30, "ephemeral_1h_input_tokens": 70}),
            assistant("flat", at(2), cache_creation=50),
        ])

        rows = _collect(bookkeeping_modules, root)["rows"]

        assert _sum(rows, "cache_write") == 30 + 50
        assert _sum(rows, "cache_write_long") == 70

    def test_model_is_reported_as_recorded(self, bookkeeping_modules, root: Path) -> None:
        Tree(root).agent("i1", "factory-init", lines=[
            mention(),
            assistant("a", at(1), model="example-model-a", input=1),
            assistant("b", at(2), model="example-model-b", input=2),
        ])

        rows = _collect(bookkeeping_modules, root)["rows"]

        assert {(row["model"], row["input"]) for row in rows} == {("example-model-a", 1), ("example-model-b", 2)}


class TestR11AgentTreeAndAssociation:
    def test_all_five_agent_types_map_to_their_phase(self, bookkeeping_modules, root: Path) -> None:
        tree = Tree(root)
        for index, agent_type in enumerate(
            ["factory-init", "factory-stub-author", "factory-execute", "factory-qc", "factory-triage"]
        ):
            tree.agent(f"r{index}", agent_type, lines=[mention(), assistant(f"m{index}", at(index), input=1)])

        rows = _collect(bookkeeping_modules, root)["rows"]

        assert {(row["phase"], row["role"]) for row in rows} == {
            ("init", "orchestrator"),
            ("stub_author", "stub_author"),
            ("executing", "orchestrator"),
            ("qc", "orchestrator"),
            ("triaging", "orchestrator"),
        }

    def test_roots_of_other_types_or_other_runs_are_ignored(self, bookkeeping_modules, root: Path) -> None:
        tree = Tree(root)
        tree.agent("g1", "general-purpose", lines=[mention(), assistant("g", at(1), input=100)])
        tree.agent("q2", "factory-qc", lines=[mention(OTHER_RUN), assistant("o", at(1), input=100)])
        tree.agent("q1", "factory-qc", lines=[mention(), assistant("mine", at(2), input=5)])

        rows = _collect(bookkeeping_modules, root)["rows"]

        assert _sum(rows, "input") == 5

    def test_children_follow_their_root_through_a_deep_chain(self, bookkeeping_modules, root: Path) -> None:
        tree = Tree(root)
        tree.agent("q1", "factory-qc", lines=[mention(), assistant("root", at(1), input=1)])
        tree.agent("c1", parent="q1", description="Lens A — correctness", lines=[assistant("c", at(2), input=10)])
        tree.agent("g1", parent="c1", description="nested helper", lines=[assistant("g", at(3), input=100)])

        rows = _collect(bookkeeping_modules, root)["rows"]

        assert _sum(rows, "input", phase="qc", role="lens") == 10
        assert _sum(rows, "input", phase="qc", role="other") == 100

    def test_parent_cycle_and_missing_parent_terminate_and_are_ignored(
        self, bookkeeping_modules, root: Path
    ) -> None:
        tree = Tree(root)
        tree.agent("q1", "factory-qc", lines=[mention(), assistant("root", at(1), input=1)])
        tree.agent("x1", parent="x2", description="lens", lines=[mention(), assistant("x1", at(2), input=50)])
        tree.agent("x2", parent="x1", description="lens", lines=[mention(), assistant("x2", at(2), input=50)])
        tree.agent("o1", parent="gone", description="lens", lines=[assistant("o1", at(2), input=70)])

        rows = _collect(bookkeeping_modules, root)["rows"]

        assert _sum(rows, "input") == 1

    @pytest.mark.parametrize(
        "description,role",
        [
            ("Lens B — concurrency", "lens"),
            ("Calibration SKEPTIC", "skeptic"),
            ("Requirements traceability", "traceability"),
            ("helper task", "other"),
            ("", "other"),
        ],
    )
    def test_child_roles_come_from_the_description(
        self, bookkeeping_modules, root: Path, description: str, role: str
    ) -> None:
        tree = Tree(root)
        tree.agent("q1", "factory-qc", lines=[mention(), assistant("root", at(1), input=1)])
        tree.agent("c1", parent="q1", description=description, lines=[assistant("c", at(2), input=10)])

        rows = _collect(bookkeeping_modules, root)["rows"]

        assert _sum(rows, "input", role=role) == 10

    def test_non_string_agent_type_and_unreadable_meta_are_skipped(self, bookkeeping_modules, root: Path) -> None:
        tree = Tree(root)
        tree.agent("q1", "factory-qc", lines=[mention(), assistant("root", at(1), input=1)])
        tree.agent("b1", lines=[mention(), assistant("b", at(1), input=40)])
        (tree.subagents / "agent-b1.meta.json").write_text(json.dumps({"agentType": ["factory-qc"]}))
        tree.agent("b2", "factory-qc", lines=[mention(), assistant("b2", at(1), input=40)])
        (tree.subagents / "agent-b2.meta.json").write_text("{broken", encoding="utf-8")

        assert _sum(_collect(bookkeeping_modules, root)["rows"], "input") == 1


class TestR11Spans:
    def test_two_roots_of_one_type_sum_their_active_time(self, bookkeeping_modules, root: Path) -> None:
        tree = Tree(root)
        tree.agent("e1", "factory-execute", lines=[mention(), assistant("a", at(10)), assistant("b", at(20), input=1)])
        tree.agent("e2", "factory-execute", lines=[mention(), assistant("c", at(30)), assistant("d", at(35), input=1)])

        result = _collect(bookkeeping_modules, root)

        assert result["spans"]["executing"] == {
            "started_at": (T0 + timedelta(minutes=10)).isoformat(),
            "elapsed_ms": 15 * 60 * 1000,
        }
        assert _sum(result["rows"], "calls", phase="executing") == 4

    def test_two_sessions_for_one_run_are_summed(self, bookkeeping_modules, root: Path) -> None:
        Tree(root, session="session-aaaa1111").agent(
            "e1", "factory-execute", lines=[mention(), assistant("a", at(0), input=1), assistant("b", at(4), input=2)]
        )
        Tree(root, session="session-bbbb2222").agent(
            "e2", "factory-execute", lines=[mention(), assistant("c", at(60), input=4), assistant("d", at(62), input=8)]
        )

        result = _collect(bookkeeping_modules, root)

        assert _sum(result["rows"], "input") == 15
        assert result["spans"]["executing"]["elapsed_ms"] == 6 * 60 * 1000
        assert result["spans"]["executing"]["started_at"] == T0.isoformat()


class TestR11MainSession:
    def test_only_non_sidechain_calls_inside_the_window_count_and_follow_the_phase_windows(
        self, bookkeeping_modules, root: Path
    ) -> None:
        tree = Tree(root)
        tree.agent("i1", "factory-init", lines=[mention(), assistant("i", at(0), input=1), assistant("i2", at(2))])
        tree.agent("e1", "factory-execute", lines=[mention(), assistant("e", at(5), input=1), assistant("e2", at(20))])
        tree.main([
            assistant("before", at(-5), input=1000),
            assistant("during-init", at(3), input=10),
            assistant("during-exec", at(6), input=20),
            assistant("during-exec", at(6.01), input=20, output=3),
            assistant("sidechain", at(7), input=500, sidechain=True),
            assistant("after", at(30), input=2000),
        ])

        rows = _collect(bookkeeping_modules, root)["rows"]

        assert _sum(rows, "input", role="main_session", phase="init") == 10
        assert _sum(rows, "input", role="main_session", phase="executing") == 20
        assert _sum(rows, "calls", role="main_session") == 2
        assert _sum(rows, "output", role="main_session") == 3

    def test_a_call_before_the_first_window_goes_to_the_first_phase(self, bookkeeping_modules) -> None:
        claude_code = bookkeeping_modules.usage_adapters.claude_code
        windows = [(T0 + timedelta(minutes=5), "executing"), (T0, "init")]

        assert claude_code._phase_at(windows, T0 - timedelta(minutes=1)) == "init"
        assert claude_code._phase_at(windows, T0 + timedelta(minutes=5)) == "executing"
        assert claude_code._phase_at(windows, None) == "init"

    def test_missing_main_transcript_is_skipped(self, bookkeeping_modules, root: Path) -> None:
        Tree(root).agent("e1", "factory-execute", lines=[mention(), assistant("e", at(1), input=1)])

        rows = _collect(bookkeeping_modules, root)["rows"]

        assert _sum(rows, "calls", role="main_session") == 0
        assert _sum(rows, "input") == 1


class TestR11CandidatesAndFailures:
    def test_meta_files_older_than_the_run_are_not_considered(self, bookkeeping_modules, root: Path) -> None:
        tree = Tree(root)
        tree.agent("e1", "factory-execute", lines=[mention(), assistant("e", at(1), input=1)])
        old = (T0 - timedelta(hours=1)).timestamp()
        os.utime(tree.subagents / "agent-e1.meta.json", (old, old))

        assert _collect(bookkeeping_modules, root)["rows"] == []

    def test_meta_modified_within_the_slack_is_considered(self, bookkeeping_modules, root: Path) -> None:
        tree = Tree(root)
        tree.agent("e1", "factory-execute", lines=[mention(), assistant("e", at(1), input=1)])
        within = (T0 - timedelta(seconds=30)).timestamp()
        os.utime(tree.subagents / "agent-e1.meta.json", (within, within))

        assert _sum(_collect(bookkeeping_modules, root)["rows"], "input") == 1

    def test_missing_transcript_and_missing_subagents_dir_are_skipped(
        self, bookkeeping_modules, root: Path
    ) -> None:
        tree = Tree(root)
        tree.agent("e1", "factory-execute", lines=[mention(), assistant("e", at(1), input=1)])
        (tree.subagents / "agent-e1.jsonl").unlink()
        (root / "-work-inventory" / "session-without-agents").mkdir()

        assert _collect(bookkeeping_modules, root) == {"rows": [], "spans": {}}

    def test_empty_and_absent_roots_give_no_rows(self, bookkeeping_modules, root: Path, tmp_path: Path) -> None:
        assert _collect(bookkeeping_modules, root) == {"rows": [], "spans": {}}
        assert _collect(bookkeeping_modules, tmp_path / "nowhere") == {"rows": [], "spans": {}}

    def test_unparseable_started_at_considers_every_session(self, bookkeeping_modules, root: Path) -> None:
        tree = Tree(root)
        tree.agent("e1", "factory-execute", lines=[mention(), assistant("e", at(1), input=1)])
        old = (T0 - timedelta(days=30)).timestamp()
        os.utime(tree.subagents / "agent-e1.meta.json", (old, old))

        assert _sum(_collect(bookkeeping_modules, root, started_at="not-a-time")["rows"], "input") == 1

    def test_passed_deadline_raises_for_the_seam(self, bookkeeping_modules, root: Path) -> None:
        claude_code = bookkeeping_modules.usage_adapters.claude_code
        adapter = claude_code.ClaudeCodeAdapter(transcript_root=root)

        with pytest.raises(bookkeeping_modules.usage.CaptureDeadlineExceeded):
            adapter.collect(run_id=RUN, started_at=T0.isoformat(), deadline=time.monotonic() - 1)


class TestR11DefensiveReads:
    def test_absent_started_at_considers_every_session(self, bookkeeping_modules, root: Path) -> None:
        tree = Tree(root)
        tree.agent("e1", "factory-execute", lines=[mention(), assistant("e", at(1), input=1)])
        old = (T0 - timedelta(days=30)).timestamp()
        os.utime(tree.subagents / "agent-e1.meta.json", (old, old))
        adapter = bookkeeping_modules.usage_adapters.claude_code.ClaudeCodeAdapter(transcript_root=root)

        result = adapter.collect(run_id=RUN, started_at=None, deadline=time.monotonic() + 30)

        assert _sum(result["rows"], "input") == 1

    def test_non_string_parent_id_has_no_root_and_is_ignored(self, bookkeeping_modules, root: Path) -> None:
        tree = Tree(root)
        tree.agent("q1", "factory-qc", lines=[mention(), assistant("root", at(1), input=1)])
        tree.agent("c1", description="lens", lines=[mention(), assistant("c", at(2), input=50)])
        # Unhashable on purpose: walked as an id, it would raise and void the whole capture.
        (tree.subagents / "agent-c1.meta.json").write_text(
            json.dumps({"parentAgentId": ["q1"], "description": "lens"}), encoding="utf-8"
        )

        assert _sum(_collect(bookkeeping_modules, root)["rows"], "input") == 1

    def test_dangling_meta_symlink_is_skipped(self, bookkeeping_modules, root: Path) -> None:
        tree = Tree(root)
        # Sorts ahead of agent-e1, so the candidate scan must step past it.
        (tree.subagents / "agent-0.meta.json").symlink_to(tree.subagents / "vanished.json")
        tree.agent("e1", "factory-execute", lines=[mention(), assistant("e", at(1), input=1)])

        assert _sum(_collect(bookkeeping_modules, root)["rows"], "input") == 1

    @pytest.mark.skipif(os.geteuid() == 0, reason="root can list a mode-000 directory")
    def test_unlistable_subagents_dir_gives_no_rows(self, bookkeeping_modules, root: Path) -> None:
        tree = Tree(root)
        tree.agent("e1", "factory-execute", lines=[mention(), assistant("e", at(1), input=1)])
        os.chmod(tree.subagents, 0)
        try:
            result = _collect(bookkeeping_modules, root)
        finally:
            os.chmod(tree.subagents, 0o755)

        assert result == {"rows": [], "spans": {}}

    def test_unlistable_transcript_root_gives_no_rows(self, bookkeeping_modules) -> None:
        claude_code = bookkeeping_modules.usage_adapters.claude_code

        class UnlistableRoot:
            def glob(self, _pattern):
                raise PermissionError("denied")

        class Adapter(claude_code.ClaudeCodeAdapter):
            def transcript_root(self):
                return UnlistableRoot()

        result = Adapter().collect(run_id=RUN, started_at=T0.isoformat(), deadline=time.monotonic() + 30)

        assert result == {"rows": [], "spans": {}}

    def test_a_file_named_subagents_is_not_a_session(self, bookkeeping_modules, root: Path) -> None:
        stray = root / "-work-inventory" / "session-bbbb2222"
        stray.mkdir(parents=True)
        (stray / "subagents").write_text("not a directory", encoding="utf-8")

        assert _collect(bookkeeping_modules, root) == {"rows": [], "spans": {}}


class TestR11RootAndRegistry:
    def test_transcript_root_comes_from_the_client_config_dir(
        self, bookkeeping_modules, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "cfg"))
        adapter = bookkeeping_modules.usage_adapters.claude_code.ClaudeCodeAdapter()

        assert adapter.transcript_root() == tmp_path / "cfg" / "projects"

    def test_transcript_root_defaults_under_home(
        self, bookkeeping_modules, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)
        monkeypatch.setenv("HOME", str(tmp_path / "home"))
        adapter = bookkeeping_modules.usage_adapters.claude_code.ClaudeCodeAdapter()

        assert adapter.transcript_root() == tmp_path / "home" / ".claude" / "projects"

    def test_injected_root_wins(self, bookkeeping_modules, tmp_path: Path) -> None:
        adapter = bookkeeping_modules.usage_adapters.claude_code.ClaudeCodeAdapter(transcript_root=tmp_path / "x")

        assert adapter.transcript_root() == tmp_path / "x"

    def test_registered_under_its_client_id_and_captured_through_the_seam(
        self, bookkeeping_modules, isolated_client_transcripts: Path
    ) -> None:
        adapters = bookkeeping_modules.usage_adapters
        assert adapters.ADAPTERS["claude-code"] is adapters.claude_code.ClaudeCodeAdapter
        Tree(isolated_client_transcripts / "projects").agent(
            "q1", "factory-qc", lines=[mention(), assistant("q", at(1), input=5), assistant("q2", at(3), output=2)]
        )

        record = bookkeeping_modules.usage.capture_usage("claude-code", RUN, T0.isoformat())

        assert record["status"] == "captured"
        assert record["adapter"] == "claude-code"
        assert record["by_phase"]["qc"]["input"] == 5
        assert record["spans"]["qc"]["elapsed_ms"] == 2 * 60 * 1000
