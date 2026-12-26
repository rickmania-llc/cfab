"""Usage roles, the agent table and the adapter's needle and per-agent rows."""

from __future__ import annotations

import json
import time
from pathlib import Path

import pytest

from tests.test_usage_adapter_claude_code import RUN, T0, Tree, assistant, at, mention

OTHER_RUN = "other-0001"


def _mention(text: str) -> dict:
    return {"type": "user", "message": {"role": "user", "content": f"- factory_dir: ~/.cfab/{text}"}}


@pytest.fixture
def root(tmp_path: Path) -> Path:
    path = tmp_path / "projects"
    path.mkdir()
    return path


def _adapter(mods, root: Path):
    return mods.usage_adapters.claude_code.ClaudeCodeAdapter(transcript_root=root)


def _collect(mods, root: Path, run_id: str = RUN, **kwargs) -> dict:
    return _adapter(mods, root).collect(
        run_id=run_id, started_at=T0.isoformat(), deadline=time.monotonic() + 30, **kwargs
    )


def _config(tmp_path: Path, models: dict) -> Path:
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"usage_prices": {"unit": "usd_per_million_tokens", "models": models}}), encoding="utf-8")
    return path


def _rates(input_rate: float) -> dict:
    return {"input": input_rate, "cache_write": 0.0, "cache_write_long": 0.0, "cache_read": 0.0, "output": 0.0}


def _roles(mods, *descriptions):
    return [mods.usage_adapters.claude_code._child_role(description) for description in descriptions]


class TestChildRoles:
    def test_R3_T1_fr16_sweep_description_is_cross_check_in_any_case(self, bookkeeping_modules) -> None:
        assert _roles(bookkeeping_modules, "cross-check sweep", "Cross-Check Sweep") == ["cross_check", "cross_check"]

    def test_R3_T2_fr16_every_checker_description_is_checker(self, bookkeeping_modules) -> None:
        descriptions = ["checker M-3", "checker P-2", "scope checker S-1", "self-check checker M-2", "unresolved checker F-7"]
        assert _roles(bookkeeping_modules, *descriptions) == ["checker"] * 5

    def test_R3_T3_fr16_lens_descriptions_are_lens(self, bookkeeping_modules) -> None:
        assert _roles(bookkeeping_modules, "lens A wave 1", "lens D wave 2", "self-check lens B") == ["lens"] * 3

    def test_R3_T4_fr16_historical_skeptic_and_traceability_roles_remain(self, bookkeeping_modules) -> None:
        assert _roles(bookkeeping_modules, "calibration skeptic", "traceability") == ["skeptic", "traceability"]

    def test_R3_T5_fr16_order_decides_between_several_words(self, bookkeeping_modules) -> None:
        roles = _roles(bookkeeping_modules, "checker for lens A finding", "cross-check checker", "lens skeptic", "CHECKER M-9")
        assert roles == ["checker", "cross_check", "lens", "checker"]

    def test_R3_T6_fr16_any_other_description_is_other(self, bookkeeping_modules) -> None:
        assert _roles(bookkeeping_modules, "some judge", "") == ["other", "other"]

    def test_R3_T7_fr16_missing_or_non_string_description_is_other(self, bookkeeping_modules) -> None:
        child_role = bookkeeping_modules.usage_adapters.claude_code._child_role
        assert child_role({}.get("description")) == "other"
        assert child_role(42) == "other"


class TestTables:
    def test_R3_T8_fr16_roles_follow_the_agreed_order(self, bookkeeping_modules) -> None:
        assert bookkeeping_modules.usage.ROLES == (
            "orchestrator", "stub_author", "lens", "skeptic", "traceability", "checker", "cross_check",
            "tester", "fixer", "case_agent", "test_checker", "main_session", "other",
        )

    def test_R3_T9_fr16_v1_agents_and_the_contract_checker_have_phases(self, bookkeeping_modules) -> None:
        keys = bookkeeping_modules.usage.AGENT_PHASE_KEYS
        expected = {
            "factory-init": "init", "factory-stub-author": "stub_author", "factory-execute": "executing",
            "factory-qc": "qc", "factory-triage": "triaging",
            "factory-init-v1": "init", "factory-stub-author-v1": "stub_author", "factory-execute-v1": "executing",
            "factory-qc-v1": "qc", "factory-triage-v1": "triaging",
            "factory-contract-checker": "qc",
        }
        for agent, phase in expected.items():
            assert keys[agent] == phase


class TestRootAttribution:
    def test_R3_T10_fr16_v1_qc_root_and_its_lens_child_are_qc(self, bookkeeping_modules, root) -> None:
        tree = Tree(root)
        tree.agent("q1", "factory-qc-v1", lines=[mention(), assistant("r", at(1), input=100)])
        tree.agent("c1", parent="q1", description="lens A wave 1", lines=[assistant("c", at(2), input=50)])

        rows = _collect(bookkeeping_modules, root)["rows"]

        assert {"phase": "qc", "role": "orchestrator", "input": 100} in [
            {key: row[key] for key in ("phase", "role", "input")} for row in rows
        ]
        assert {"phase": "qc", "role": "lens", "input": 50} in [
            {key: row[key] for key in ("phase", "role", "input")} for row in rows
        ]

    def test_R3_T11_fr16_contract_checker_root_is_a_checker_in_qc(self, bookkeeping_modules, root) -> None:
        Tree(root).agent("k1", "factory-contract-checker", lines=[mention(), assistant("k", at(1), input=70)])

        rows = _collect(bookkeeping_modules, root)["rows"]

        assert [(row["phase"], row["role"], row["input"]) for row in rows] == [("qc", "checker", 70)]

    def test_R3_T12_fr16_v1_stub_author_root_is_a_stub_author(self, bookkeeping_modules, root) -> None:
        Tree(root).agent("s1", "factory-stub-author-v1", lines=[mention(), assistant("s", at(1), input=3)])

        rows = _collect(bookkeeping_modules, root)["rows"]

        assert [(row["phase"], row["role"]) for row in rows] == [("stub_author", "stub_author")]

    def test_R3_T14_fr16_root_missing_from_the_table_is_skipped(self, bookkeeping_modules, root) -> None:
        Tree(root).agent("g1", "general-purpose", lines=[mention(), assistant("a", at(1), input=4), assistant("b", at(2), input=4)])

        assert _collect(bookkeeping_modules, root)["rows"] == []


class TestNeedleAndPerAgentRows:
    def test_R3_T15_fr16_needle_captures_only_mentioning_transcripts(self, bookkeeping_modules, root) -> None:
        tree = Tree(root)
        tree.agent("q1", "factory-qc", lines=[_mention(f"factory/other/runs/{OTHER_RUN}"), assistant("a", at(1), input=10)])
        tree.agent("q2", "factory-qc", lines=[_mention(f"factory/runs/{OTHER_RUN}"), assistant("b", at(1), input=20)])

        rows = _collect(bookkeeping_modules, root, OTHER_RUN, needle=f"factory/other/runs/{OTHER_RUN}")["rows"]

        inputs = [row["input"] for row in rows if row["role"] != "main_session"]
        assert 10 in inputs
        assert 20 not in inputs

    def test_R3_T16_fr16_without_a_needle_only_the_run_dir_matches(self, bookkeeping_modules, root) -> None:
        Tree(root).agent("q1", "factory-qc", lines=[_mention(f"factory/other/runs/{RUN}"), assistant("a", at(1), input=10)])

        assert _collect(bookkeeping_modules, root)["rows"] == []

    def test_R3_T17_fr16_per_agent_rows_carry_description_and_model(self, bookkeeping_modules, root) -> None:
        tree = Tree(root)
        tree.agent("q1", "factory-qc", description="factory-qc run", lines=[mention(), assistant("r", at(1), input=1)])
        tree.agent("c1", parent="q1", description="checker M-3",
                   lines=[assistant("c", at(2), model="example-model-b", input=40)])

        agents = _collect(bookkeeping_modules, root, per_agent=True)["agents"]

        matches = [
            row for row in agents
            if row["description"] == "checker M-3" and row["model"] == "example-model-b"
            and row["role"] == "checker" and row["phase"] == "qc" and row["input"] == 40
        ]
        assert len(matches) == 1

    def test_R3_T18_fr16_default_output_is_unchanged(self, bookkeeping_modules, root) -> None:
        tree = Tree(root)
        tree.agent("q1", "factory-qc", lines=[mention(), assistant("r", at(1), input=1)])
        tree.agent("c1", parent="q1", description="checker M-3",
                   lines=[assistant("c", at(2), model="example-model-b", input=40)])

        result = _collect(bookkeeping_modules, root)

        assert set(result) == {"rows", "spans"}
        assert all("description" not in row for row in result["rows"])

    def test_fr16_per_agent_rows_include_the_root_and_the_main_session(self, bookkeeping_modules, root) -> None:
        tree = Tree(root)
        tree.agent("q1", "factory-qc", description="qc lead", lines=[mention(), assistant("r", at(1), input=5),
                                                                    assistant("r2", at(3), input=1)])
        tree.main([assistant("m", at(2), input=7)])

        agents = _collect(bookkeeping_modules, root, per_agent=True)["agents"]

        assert {(row["agent_id"], row["description"], row["role"], row["input"]) for row in agents} == {
            ("q1", "qc lead", "orchestrator", 6),
            (None, None, "main_session", 7),
        }

    def test_fr16_capture_passes_the_needle_and_keeps_normalised_agent_rows(self, bookkeeping_modules, root) -> None:
        tree = Tree(root)
        tree.agent("q1", "factory-qc", lines=[_mention(f"factory/other/runs/{OTHER_RUN}"), assistant("a", at(1), input=10)])
        tree.agent("c1", parent="q1", description="lens A wave 1", lines=[assistant("c", at(2), input=3)])

        record = bookkeeping_modules.usage.capture_usage(
            "claude-code", OTHER_RUN, T0.isoformat(),
            adapters={"claude-code": _adapter(bookkeeping_modules, root)},
            needle=f"factory/other/runs/{OTHER_RUN}", per_agent=True,
        )

        assert record["status"] == "captured"
        assert {(row["description"], row["role"], row["input"]) for row in record["agents"]} == {
            ("", "orchestrator", 10), ("lens A wave 1", "lens", 3),
        }

    def test_fr16_capture_without_requests_keeps_the_old_adapter_call(self, bookkeeping_modules) -> None:
        class OldAdapter:
            def collect(self, *, run_id, started_at, deadline):
                return {"rows": [{"phase": "qc", "role": "lens", "model": "m", "input": 1}], "spans": {}}

        record = bookkeeping_modules.usage.capture_usage("x", RUN, None, adapters={"x": OldAdapter()})

        assert record["status"] == "captured"
        assert "agents" not in record

    def test_fr16_empty_capture_with_per_agent_has_an_empty_agent_list(self, bookkeeping_modules) -> None:
        record = bookkeeping_modules.usage.capture_usage(None, RUN, None, per_agent=True)

        assert record["agents"] == []

    def test_fr16_agent_rows_drop_unknown_phases_and_fold_unknown_roles(self, bookkeeping_modules) -> None:
        rows = bookkeeping_modules.usage._normalise_agent_rows([
            {"phase": "qc", "role": "bogus", "model": "m", "description": "d", "agent_id": "a", "input": 2},
            {"phase": "nowhere", "role": "lens", "model": "m", "input": 2},
            {"phase": "qc", "role": "lens", "model": "m", "input": 0},
            "not a row",
        ])

        assert [(row["role"], row["input"], row["description"]) for row in rows] == [("other", 2, "d")]
        assert bookkeeping_modules.usage._normalise_agent_rows(None) == []


class TestPricing:
    def test_R3_T13_fr16_historical_rows_still_normalise_and_price(self, bookkeeping_modules, tmp_path) -> None:
        class Rows:
            def collect(self, *, run_id, started_at, deadline):
                return {"rows": [
                    {"phase": "qc", "role": role, "model": "example-model-a", "input": 1_000_000}
                    for role in ("skeptic", "lens", "traceability")
                ], "spans": {}}

        measured = bookkeeping_modules.usage.measure_run(
            "x", RUN, None, _config(tmp_path, {"example-model-a": _rates(2.0)}), adapters={"x": Rows()},
        )

        by_role = measured["usage"]["by_role"]
        for role in ("skeptic", "lens", "traceability"):
            assert by_role[role]["input"] == 1_000_000
        assert "other" not in by_role
        assert measured["total_cost_usd"] == 6.0

    def test_R3_T19_fr16_checker_and_cross_check_rows_are_priced(self, bookkeeping_modules, root, tmp_path) -> None:
        tree = Tree(root)
        tree.agent("q1", "factory-qc", lines=[mention(), assistant("r", at(1), model="example-model-a")])
        tree.agent("c1", parent="q1", description="checker M-1", lines=[assistant("c", at(2), input=1_000_000)])
        tree.agent("s1", parent="q1", description="cross-check sweep",
                   lines=[assistant("s", at(2), model="example-model-b", input=2_000_000)])
        config = _config(tmp_path, {"example-model-a": _rates(3.0), "example-model-b": _rates(1.0)})

        measured = bookkeeping_modules.usage.measure_run(
            "claude-code", RUN, T0.isoformat(), config, adapters={"claude-code": _adapter(bookkeeping_modules, root)},
        )

        assert {"checker", "cross_check"} <= set(measured["usage"]["by_role"])
        assert measured["phase_timings"]["qc"]["cost_usd"] == 5.0
        assert measured["total_cost_usd"] == 5.0

    def test_R3_T20_fr16_rows_sort_by_the_new_role_order(self, bookkeeping_modules) -> None:
        rows = bookkeeping_modules.usage._normalise_rows([
            {"phase": "qc", "role": role, "model": "m", "input": 1} for role in ("other", "cross_check", "lens", "checker")
        ])

        assert [row["role"] for row in rows] == ["lens", "checker", "cross_check", "other"]


EARLIER_PHASE_KEYS = {
    "factory-init": "init", "factory-execute": "executing", "factory-qc": "qc", "factory-triage": "triaging",
    "factory-stub-author": "stub_author", "factory-init-v1": "init", "factory-stub-author-v1": "stub_author",
    "factory-execute-v1": "executing", "factory-qc-v1": "qc", "factory-triage-v1": "triaging",
    "factory-contract-checker": "qc",
}


class TestTestingPhaseUsage:
    def test_R9_T1_fr38_new_agents_map_to_the_testing_phase_key(self, bookkeeping_modules) -> None:
        keys = bookkeeping_modules.usage.AGENT_PHASE_KEYS

        assert keys["factory-tester"] == "testing" and keys["factory-fixer"] == "testing"
        assert {agent: keys[agent] for agent in EARLIER_PHASE_KEYS} == EARLIER_PHASE_KEYS

    def test_R9_T2_fr14_new_agents_have_tester_and_fixer_root_roles(self, bookkeeping_modules) -> None:
        assert bookkeeping_modules.usage.AGENT_ROOT_ROLES == {
            "factory-contract-checker": "checker", "factory-tester": "tester", "factory-fixer": "fixer",
        }

    def test_R9_T3_fr38_phase_order_ends_with_testing(self, bookkeeping_modules) -> None:
        assert bookkeeping_modules.usage.PHASE_ORDER == ("init", "stub_author", "executing", "qc", "triaging", "testing")

    def test_R9_T4_fr14_roles_gain_tester_fixer_and_test_checker_after_cross_check(self, bookkeeping_modules) -> None:
        assert bookkeeping_modules.usage.ROLES == (
            "orchestrator", "stub_author", "lens", "skeptic", "traceability", "checker", "cross_check",
            "tester", "fixer", "case_agent", "test_checker", "main_session", "other",
        )

    def test_R9_T5_fr14_test_checker_follows_case_agent_in_the_child_role_words(self, bookkeeping_modules) -> None:
        words = bookkeeping_modules.usage_adapters.claude_code.CHILD_ROLE_WORDS

        assert words[:2] == (("case agent", "case_agent"), ("test checker", "test_checker"))
        assert words[2:] == (
            ("cross-check", "cross_check"), ("checker", "checker"), ("lens", "lens"),
            ("skeptic", "skeptic"), ("traceab", "traceability"),
        )

    def test_R9_T6_fr14_test_checker_descriptions_resolve_to_test_checker(self, bookkeeping_modules) -> None:
        roles = _roles(bookkeeping_modules, "test checker dispute M-2", "test checker repair M-1", "test checker failing M-3")
        assert roles == ["test_checker"] * 3

    def test_R9_T7_fr14_fixer_checker_descriptions_resolve_to_checker(self, bookkeeping_modules) -> None:
        assert _roles(bookkeeping_modules, "fix self-check checker M-1", "fix unresolved checker F-2") == ["checker"] * 2

    def test_R9_T8_fr14_fixer_lens_descriptions_resolve_to_lens(self, bookkeeping_modules) -> None:
        assert _roles(bookkeeping_modules, "fix self-check lens A", "fix self-check lens D") == ["lens"] * 2

    def test_R9_T9_ac23_tester_and_fixer_transcripts_give_testing_rows(self, bookkeeping_modules, root) -> None:
        tree = Tree(root)
        tree.agent("t1", "factory-tester", lines=[mention(), assistant("a", at(1), input=10), assistant("b", at(2), input=5)])
        tree.agent("f1", "factory-fixer", lines=[mention(), assistant("c", at(3), input=7)])
        tree.agent("k1", parent="t1", description="test checker repair M-1", lines=[assistant("d", at(4), input=3)])
        adapter = _adapter(bookkeeping_modules, root)
        raw = _collect(bookkeeping_modules, root)["rows"]

        record = bookkeeping_modules.usage.capture_usage(
            "claude-code", RUN, T0.isoformat(), adapters={"claude-code": adapter},
        )

        kept = {(row["phase"], row["role"], row["input"], row["calls"]) for row in record["rows"]}
        assert kept == {("testing", "tester", 15, 2), ("testing", "fixer", 7, 1), ("testing", "test_checker", 3, 1)}
        assert len([row for row in raw if row["phase"] == "testing"]) == len(record["rows"])

    def test_R9_T10_ac23_historical_skeptic_and_lens_rows_parse_and_price_unchanged(
        self, bookkeeping_modules, root, tmp_path
    ) -> None:
        tree = Tree(root)
        tree.agent("q1", "factory-qc", lines=[mention(), assistant("r", at(1), input=1_000_000)])
        tree.agent("s1", parent="q1", description="calibration skeptic", lines=[assistant("s", at(2), input=2_000_000)])
        tree.agent("l1", parent="q1", description="lens A wave 1",
                   lines=[assistant("l", at(3), model="example-model-b", input=1_000_000)])
        config = _config(tmp_path, {"example-model-a": _rates(3.0), "example-model-b": _rates(1.0)})

        measured = bookkeeping_modules.usage.measure_run(
            "claude-code", RUN, T0.isoformat(), config, adapters={"claude-code": _adapter(bookkeeping_modules, root)},
        )

        by_role = measured["usage"]["by_role"]
        assert {role: by_role[role]["input"] for role in by_role} == {
            "orchestrator": 1_000_000, "lens": 1_000_000, "skeptic": 2_000_000,
        }
        assert set(measured["usage"]["by_phase"]) == {"qc"}
        assert measured["total_cost_usd"] == 10.0

    def test_R9_T11_fr38_row_with_unknown_phase_is_still_dropped(self, bookkeeping_modules) -> None:
        rows = bookkeeping_modules.usage._normalise_rows([
            {"phase": "testingx", "role": "tester", "model": "m", "input": 4},
            {"phase": "testing", "role": "tester", "model": "m", "input": 2},
        ])

        assert [(row["phase"], row["input"]) for row in rows] == [("testing", 2)]

    def test_R9_T12_fr38_usage_module_still_names_no_vendor_or_model(self, bookkeeping_modules) -> None:
        from tests.test_usage import TestR10Vocabulary

        TestR10Vocabulary().test_module_names_no_vendor_or_model(bookkeeping_modules)


ADAPTERS = ("claude_code", "agy")


class TestCaseAgentRole:
    def _role(self, mods, adapter: str, description: str) -> str:
        return getattr(mods.usage_adapters, adapter)._child_role(description)

    def test_R3_T1_the_first_adapter_resolves_a_case_agent(self, bookkeeping_modules) -> None:
        assert _roles(bookkeeping_modules, "case agent a1 M-4", "Case agent a2 M-10") == ["case_agent"] * 2

    def test_R3_T3_case_agent_sits_between_fixer_and_test_checker(self, bookkeeping_modules) -> None:
        assert bookkeeping_modules.usage.ROLES == (
            "orchestrator", "stub_author", "lens", "skeptic", "traceability", "checker", "cross_check",
            "tester", "fixer", "case_agent", "test_checker", "main_session", "other",
        )

    @pytest.mark.parametrize("adapter", ADAPTERS)
    def test_R3_T4_case_agent_is_the_first_role_word(self, bookkeeping_modules, adapter) -> None:
        assert getattr(bookkeeping_modules.usage_adapters, adapter).CHILD_ROLE_WORDS == (
            ("case agent", "case_agent"), ("test checker", "test_checker"), ("cross-check", "cross_check"),
            ("checker", "checker"), ("lens", "lens"), ("skeptic", "skeptic"), ("traceab", "traceability"),
        )

    @pytest.mark.parametrize("adapter", ADAPTERS)
    def test_R3_T5_another_role_word_does_not_win_over_case_agent(self, bookkeeping_modules, adapter) -> None:
        assert self._role(bookkeeping_modules, adapter, "case agent a1 M-4 lens checker") == "case_agent"

    @pytest.mark.parametrize("adapter", ADAPTERS)
    def test_R3_T6_a_spec_checker_is_a_test_checker(self, bookkeeping_modules, adapter) -> None:
        assert self._role(bookkeeping_modules, adapter, "test checker spec M-4") == "test_checker"

    def _tester_tree(self, root) -> None:
        tree = Tree(root)
        tree.agent("t1", "factory-tester", lines=[mention(), assistant("a", at(1), input=10)])
        tree.agent("c1", parent="t1", description="case agent a1 M-4", lines=[assistant("b", at(2), input=20)])
        tree.agent("k1", parent="t1", description="test checker spec M-4", lines=[assistant("c", at(3), input=3)])

    def test_R3_T7_a_tester_tree_gives_three_rows_in_testing(self, bookkeeping_modules, root) -> None:
        self._tester_tree(root)

        record = bookkeeping_modules.usage.capture_usage(
            "claude-code", RUN, T0.isoformat(), adapters={"claude-code": _adapter(bookkeeping_modules, root)},
        )

        assert sorted((row["phase"], row["role"], row["input"]) for row in record["rows"]) == [
            ("testing", "case_agent", 20), ("testing", "test_checker", 3), ("testing", "tester", 10),
        ]

    def test_R3_T9_a_case_agents_usage_never_folds_into_other(self, bookkeeping_modules, root, tmp_path) -> None:
        self._tester_tree(root)

        measured = bookkeeping_modules.usage.measure_run(
            "claude-code", RUN, T0.isoformat(), _config(tmp_path, {"example-model-a": _rates(1.0)}),
            adapters={"claude-code": _adapter(bookkeeping_modules, root)},
        )

        by_role = measured["usage"]["by_role"]
        assert by_role["case_agent"]["input"] == 20
        assert "other" not in by_role
