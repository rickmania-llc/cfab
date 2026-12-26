"""Planning templates and agent prompts cite source portably."""

from __future__ import annotations

from pathlib import Path

import pytest

CFAB_ROOT = Path(__file__).resolve().parents[2]
TEMPLATE_DIRS = ("deploy/cfab/templates/planning",)
SENTINEL = "project-id:path/inside/repo"

SHARD_AND_GRAIL = [f"{d}/{name}" for d in TEMPLATE_DIRS for name in ("shard.md", "grail.md")]
RD_TEMPLATES = [f"{d}/rd.md" for d in TEMPLATE_DIRS]


def _text(rel: str) -> str:
    return (CFAB_ROOT / rel).read_text(encoding="utf-8")


@pytest.mark.parametrize("rel", SHARD_AND_GRAIL)
def test_R7_T1_no_project_path_placeholder_in_shard_or_grail(rel: str) -> None:
    assert "{project-path}" not in _text(rel)


@pytest.mark.parametrize("rel", SHARD_AND_GRAIL)
def test_R7_T2_shard_and_grail_show_project_id_citation_example(rel: str) -> None:
    assert "{project-id}:src/" in _text(rel)


@pytest.mark.parametrize("rel", SHARD_AND_GRAIL)
def test_R7_T3_shard_and_grail_state_the_citation_rule(rel: str) -> None:
    assert SENTINEL in _text(rel)


@pytest.mark.parametrize("rel", RD_TEMPLATES)
def test_R7_T4_rd_templates_use_project_id_form(rel: str) -> None:
    text = _text(rel)
    assert "{project}/src/" not in text
    assert "{project-id}:src/" in text


@pytest.mark.parametrize("rel", SHARD_AND_GRAIL + RD_TEMPLATES)
def test_R7_T5_no_absolute_home_paths_in_planning_templates(rel: str) -> None:
    assert "/home/" not in _text(rel)


AGENT_PROMPTS = [
    f"deploy/claude-agents/{name}.md"
    for name in (
        "shard-researcher",
        "grail-synthesizer",
        "feature-creator",
        "rd-writer",
        "plan-writer",
        "knowledge-index",
        "knowledge-systems",
        "index-mapper",
        "index-finalizer",
    )
]


@pytest.mark.parametrize("rel", AGENT_PROMPTS)
def test_R8_T1_agent_prompts_contain_the_citation_sentinel(rel: str) -> None:
    assert SENTINEL in _text(rel)


@pytest.mark.parametrize("rel", AGENT_PROMPTS)
def test_R8_T2_agent_prompts_carry_a_citing_source_block(rel: str) -> None:
    assert "Citing source" in _text(rel)


@pytest.mark.parametrize("rel", AGENT_PROMPTS)
def test_R8_T3_agent_prompts_resolve_paths_with_cfab_project_path(rel: str) -> None:
    assert "cfab project path" in _text(rel)


@pytest.mark.parametrize("rel", AGENT_PROMPTS)
def test_R8_T4_agent_prompts_have_no_project_path_placeholder(rel: str) -> None:
    assert "{project-path}" not in _text(rel)
