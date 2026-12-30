"""Guards over the closed-loop testing prompts, agents and skills.

Each guard is a function over text that returns what it found wrong, so the
same function is also shown to fail on a deliberately broken copy.

Run: python3 -m unittest discover -s cfab/deploy/tests -p 'test_closed_loop_guards.py'
"""

import ast
import json
import os
from pathlib import Path
import re
import site
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_design_rules  # noqa: E402
from test_design_rules import (  # noqa: E402
    RECORD_RUN, python_comment_ids, record_run_problems, required_token_checks, shell_comment_ids,
)
from test_factory_templates import (  # noqa: E402
    AGENTS, BRIEFING_LINE, FACTORY_CONFIG, FACTORY_SKILL, HARNESS_FLAG, LEGACY_REVIEW_HEADING, PROMPTS, SKILLS,
    OrchestratorSkillGuards, RiderBReviewGuards, client_without_config, denied_words, description, dispatch_block,
    fenced_block_after, frontmatter_problems, legacy_review_section, review_denied_words, section,
    section_outside_fences, shell_commands, skill_step, unexpected_run_id_prefixes,
)

TEST_CHECKER = PROMPTS / "test-checker.md"
PLAN_CHECKER = PROMPTS / "plan-checker.md"
TESTER = PROMPTS / "tester.md"
CASE_AGENT = PROMPTS / "case-agent.md"
TESTER_AGENT = AGENTS / "factory-tester.md"
FIXER = PROMPTS / "fixer.md"
FIXER_AGENT = AGENTS / "factory-fixer.md"

CODEX_REFUSED = ("run_in_background", "subagent_type", "depth-5")
CLOCK_LIMIT = re.compile(
    r"budget|wall-time|wall-clock|minutes remain|\d+\s*-?\s*min(?:ute)?s?(?![A-Za-z])", re.IGNORECASE
)
FENCE = re.compile(r"^[ \t]*```(\w*)[ \t]*$", re.MULTILINE)
CODEX_HEADING = re.compile(r"^## (Synchronous Execution|Foreground Test Execution)\s*$", re.MULTILINE)
TIMEOUTS_HEADING = "## Environment Step Timeouts"
FAILURE_CLASSES = ("product bug", "test problem", "environment", "disputed expectation", "flaky", "cannot run")
TIMEOUT_ROWS = (("build", "20 minutes"), ("deploy", "20 minutes"), ("readiness", "5 minutes"), ("reach", "2 minutes"),
                ("replay", "3 minutes for each spec, at least 10 minutes"))
PAUSE_FIELDS = ("step", "stage", "reason", "error", "tried", "check")
TEST_TOOLS = ("playwright", "cypress", "selenium", "puppeteer")
CREDENTIAL_PRINT = re.compile(r"\b(?:cat|echo|printf)\s+[\"']?[^\s\"'`]*credential", re.IGNORECASE)
NODE_MODULES_RULE = "delete the `node_modules` link itself; never `rm -rf <link>/`"
TESTER_CHECKERS = ("test checker repair M-<n>", "test checker dispute M-<n>", "test checker failing M-<n>",
                   "test checker spec M-<n>")
FIXER_LENSES = tuple(f"fix self-check lens {letter}" for letter in "ABCD")
FINDINGS_WRITE = "write_findings --stage testing --round"
OUTCOMES_WRITE = "testing_outcomes --round"
HUMAN_ONLY_BULLET = "- **Human-only:** yes (<reason>)"
EXPECTED_BULLET = "- **Expected Result:**"
CODEX_SPANS = {
    "qc.md": (
        "  may be delegated. Nested sub-agents are supported; you run at depth\n"
        "  1, so your spawned agents (depth 2) and theirs (depth 3) sit well\n"
        "  inside the depth-5 limit.\n"
    ),
    "triage.md": (
        "lenses and checkers and the Phase 3 unresolved checkers ONLY. Nothing\n"
        "else may be delegated. Nested sub-agents are supported; you run at\n"
        "depth 1, so your lenses and checkers (depth 2) sit well inside the\n"
        "depth-5 limit.\n"
    ),
    "triage.md background bullet": (
        "- You MUST NOT call the Bash tool with `run_in_background: true`. Run\n"
        "  every command in the foreground with an explicit `timeout`\n"
        "  parameter (hard ceiling 600000 ms / 10 minutes per call). The Phase\n"
        "  2.5 Agent fan-out is exempt — sub-agents are not Bash backgrounding.\n"
        "  Dispatch the self-check lenses and checkers in parallel batches of at\n"
        "  most 8 agents per message, and wait for every agent in a batch before\n"
        "  the next batch.\n"
    ),
}


def load(case: unittest.TestCase, path: Path) -> str:
    case.assertTrue(path.is_file(), f"{path.name} is missing")
    return path.read_text(encoding="utf-8")


def flat(text: str) -> str:
    return " ".join(text.split())


def phrase_problems(text: str, phrases: tuple) -> list:
    flattened = flat(text)
    return [f"missing {phrase!r}" for phrase in phrases if phrase not in flattened]


def pattern_problems(text: str, patterns: tuple) -> list:
    flattened = flat(text)
    return [f"no match for {pattern!r}" for pattern in patterns if not re.search(pattern, flattened, re.IGNORECASE)]


def codex_refused(text: str) -> list:
    return [term for term in CODEX_REFUSED if term in text]


def clock_limits(text: str) -> list:
    return sorted({match.group(0).lower() for match in CLOCK_LIMIT.finditer(text)})


def json_block_problems(text: str) -> list:
    fences = list(FENCE.finditer(text))
    openers = fences[0::2]
    problems = []
    json_openers = [fence for fence in openers if fence.group(1) == "json"]
    if len(json_openers) != 1:
        problems.append(f"{len(json_openers)} fenced json blocks, not exactly one")
    if not openers or openers[-1].group(1) != "json":
        problems.append("the last fenced block is not the json block")
    if not fences or len(fences) % 2 or text[fences[-1].end():].strip():
        problems.append("text follows the json block's closing fence")
    return problems


def use_section(text: str, use: str) -> str:
    return section(text, f"## {use.capitalize()} use") or ""


def checker_brief_use_problems(text: str) -> list:
    problems = []
    for use in ("repair", "dispute", "failing", "spec"):
        if not use_section(text, use):
            problems.append(f"no {use} use section")
        if f"`test checker {use} M-<n>`" not in text:
            problems.append(f"no 'test checker {use} M-' description")
    return problems + (["still counts three uses"] if "three uses" in flat(text) else [])


def action_set_problems(text: str, use: str, role: str, actions: tuple) -> list:
    body = use_section(text, use)
    problems = []
    if f"`{role}`" not in body:
        problems.append(f"the {use} use does not name by_role {role}")
    for action in actions:
        if f"`{action}`" not in body:
            problems.append(f"the {use} use does not name the action {action}")
    return problems


def repair_verdict_problems(text: str) -> list:
    body = use_section(text, "repair")
    return [f"the repair use does not name {verdict}" for verdict in ("confirmed", "rejected")
            if f"`{verdict}`" not in body]


class TestCheckerBriefGuards(unittest.TestCase):
    def setUp(self):
        self.text = load(self, TEST_CHECKER)

    def test_R22_T1_fr12_brief_covers_its_four_uses(self):
        self.assertEqual(checker_brief_use_problems(self.text), [])

    def test_R22_T2_fr24_dispute_use_names_its_role_and_actions(self):
        self.assertEqual(action_set_problems(self.text, "dispute", "dispute-checker", ("fix", "amend", "defer")), [])

    def test_R22_T3_fr24_failing_use_names_its_role_and_actions(self):
        self.assertEqual(
            action_set_problems(self.text, "failing", "failing-case-checker", ("fix", "waive", "defer")), []
        )

    def test_R22_T4_fr12_repair_use_returns_confirmed_or_rejected(self):
        self.assertEqual(repair_verdict_problems(self.text), [])

    def test_R22_T5_fr24_brief_ends_with_exactly_one_json_block(self):
        self.assertEqual(json_block_problems(self.text), [])

    def test_R22_T6_fr24_brief_names_no_vendor_or_model_and_no_clock_limit(self):
        self.assertEqual(denied_words(self.text), [])
        self.assertEqual(clock_limits(self.text), [])

    def test_R22_T7_fr24_brief_carries_no_text_codex_refuses(self):
        self.assertEqual(codex_refused(self.text), [])

    def test_R22_T8_fr24_each_test_checker_guard_fails_on_a_broken_copy(self):
        no_dispute = "\n".join(line for line in self.text.split("\n") if "dispute" not in line.lower())
        self.assertIn("no dispute use section", checker_brief_use_problems(no_dispute))
        no_waive = self.text.replace("`waive`", "`accept`")
        self.assertIn(
            "the failing use does not name the action waive",
            action_set_problems(no_waive, "failing", "failing-case-checker", ("fix", "waive", "defer")),
        )
        second_block = self.text + '\n```json\n{"use": "repair"}\n```\n'
        self.assertIn("2 fenced json blocks, not exactly one", json_block_problems(second_block))
        self.assertEqual(denied_words(self.text + "\nRun this on opus.\n"), ["opus"])
        self.assertEqual(codex_refused(self.text + "\nrun_in_background: true\n"), ["run_in_background"])


def failure_class_problems(text: str) -> list:
    return [f"no failure-class row for {name}" for name in FAILURE_CLASSES
            if not re.search(rf"^\|\s*{name}\s*\|", text, re.MULTILINE | re.IGNORECASE)]


def pause_return_problems(text: str) -> list:
    problems = pattern_problems(text, (r"retr(?:y|ied) (?:the step |it )?once",))
    match = re.search(r'"status":\s*"paused",\s*"pause":\s*\{([^}]*)\}', text)
    if not match:
        return problems + ["no paused return shape"]
    return problems + [f"the pause lacks {field}" for field in PAUSE_FIELDS if f'"{field}"' not in match.group(1)]


def timeout_table_problems(text: str) -> list:
    body = section(text, TIMEOUTS_HEADING)
    if body is None:
        return [f"no {TIMEOUTS_HEADING!r} section"]
    problems = [f"no timeout row for {step}" for step, timeout in TIMEOUT_ROWS
                if not re.search(rf"^\|\s*{step}\s*\|\s*{timeout}\s*\|", body, re.MULTILINE)]
    return problems + phrase_problems(body, ("1.5 times", "hang detection"))


def long_step_problems(text: str) -> list:
    problems = phrase_problems(text, ("timeout --signal=TERM --kill-after=30s", "/tmp/factory-{run_id}/testing/"))
    return problems + pattern_problems(text, (r"poll[^.]*foreground|foreground[^.]*poll",))


def heading_problems(text: str, *, needs_timeouts: bool) -> list:
    problems = [f"has a '## {match.group(1)}' heading" for match in CODEX_HEADING.finditer(text)]
    if needs_timeouts and not re.search(rf"^{TIMEOUTS_HEADING}\s*$", text, re.MULTILINE):
        problems.append(f"no {TIMEOUTS_HEADING!r} heading")
    return problems


def without_timeout_rows(text: str) -> str:
    body = section(text, TIMEOUTS_HEADING)
    if body is None:
        return text
    kept = "\n".join(line for line in body.split("\n") if not line.lstrip().startswith("|"))
    return text.replace(body, kept)


def evidence_rule_problems(text: str) -> list:
    problems = phrase_problems(text, ("evidence/{case}/", "p{pass}-{n:02d}-{label}", "r{rerun}-{n:02d}-{label}"))
    return problems + pattern_problems(
        text, (r"every case that runs[^.]*at least one viewport screenshot[^.]*expected-result step",)
    )


def closing_rule_problems(text: str) -> list:
    return pattern_problems(
        text, (r"a case that failed may pass only after a fix commit or a test repair confirmed by a `test checker repair`",)
    )


def product_code_problems(text: str) -> list:
    return phrase_problems(text, ("`test(e2e): M-", "`test_paths`")) + pattern_problems(
        text, (r"never changes? product code",)
    )


def credential_problems(text: str) -> list:
    problems = pattern_problems(text, (r"source the credentials file into (?:the|your) shell",
                                       r"variable expansion", r"never print, echo or cat"))
    for line in text.split("\n"):
        if CREDENTIAL_PRINT.search(line):
            problems.append(f"prints a credentials file: {line.strip()}")
    return problems


def tester_checker_problems(text: str) -> list:
    return phrase_problems(text, (*(f"`{description}`" for description in TESTER_CHECKERS), "{verify_model}"))


def results_path_problems(text: str) -> list:
    return pattern_problems(text, (r"only through `write_test_results`", r'act on every `"ok": false`'))


def return_status_problems(text: str) -> list:
    return phrase_problems(text, ('"status": "done"', '"status": "paused"'))


def rerun_section(text: str) -> str:
    match = re.search(r"^## .*`mode: rerun`.*$", text, re.MULTILINE)
    return (section(text, match.group(0)) or "") if match else ""


def rerun_mode_problems(text: str) -> list:
    body = rerun_section(text)
    if not body:
        return ["no `mode: rerun` section"]
    return phrase_problems(body, ("no fix rounds", "`--review`", "`r{n}`", "holds no track"))


def tester_tool_problems(text: str) -> list:
    named = [tool for tool in TEST_TOOLS if tool in text.lower()]
    return [f"names the test tool {tool}" for tool in named] + pattern_problems(text, (r"the instructions name the tools",))


def human_only_problems(text: str) -> list:
    return pattern_problems(text, (r"a human-only case gets no pass or fail",
                                   r"starting screen[^.]*reachable by following (?:its|the case's) steps"))


def end_step_problems(text: str) -> list:
    return pattern_problems(text, (r"end steps run at stage `end`", r"end-step failure[^.]*never a pause",
                                   r"no reset or restore of its own"))


def agent_file_problems(text: str, name: str, brief: str) -> list:
    problems = frontmatter_problems(text)
    if not re.search(rf"^name: {re.escape(name)}$", text.split("\n---\n", 1)[0], re.MULTILINE):
        problems.append(f"name is not {name}")
    body = text.split("\n---\n", 1)[-1]
    if f"prompt_templates/{brief}" not in body:
        problems.append(f"the body does not name prompt_templates/{brief}")
    return problems


class TesterBriefGuards(unittest.TestCase):
    def setUp(self):
        self.text = load(self, TESTER)
        self.agent = load(self, TESTER_AGENT)

    def test_R23_T1_fr12_failure_class_table(self):
        self.assertEqual(failure_class_problems(self.text), [])

    def test_R23_T2_fr83_environment_step_retried_once_then_paused(self):
        self.assertEqual(pause_return_problems(self.text), [])

    def test_R23_T3_fr82_timeout_table_lists_the_defaults_and_the_1_5_rule(self):
        self.assertEqual(timeout_table_problems(self.text), [])

    def test_R23_T4_fr82_long_steps_run_as_tracked_timeout_processes(self):
        self.assertEqual(long_step_problems(self.text), [])

    def test_R23_T5_fr82_no_codex_replaced_heading_in_the_tester_files(self):
        self.assertEqual(heading_problems(self.text, needs_timeouts=True), [])
        self.assertEqual(heading_problems(self.agent, needs_timeouts=False), [])

    def test_R23_T6_ac66_minutes_appear_only_inside_the_timeout_table(self):
        self.assertEqual(clock_limits(without_timeout_rows(self.text)), [])

    def test_R23_T7_ac36_every_case_that_runs_gets_a_screenshot(self):
        self.assertEqual(evidence_rule_problems(self.text), [])

    def test_R23_T8_fr13_brief_states_the_closing_rule(self):
        self.assertEqual(closing_rule_problems(self.text), [])

    def test_R23_T9_fr54_never_product_code_and_commits_under_test_paths(self):
        self.assertEqual(product_code_problems(self.text), [])

    def test_R23_T10_fr54_credentials_are_sourced_and_never_printed(self):
        self.assertEqual(credential_problems(self.text), [])

    def test_R23_T11_fr54_node_modules_link_rule(self):
        self.assertIn(NODE_MODULES_RULE, flat(self.text))

    def test_R23_T12_ac13_four_checkers_on_the_verify_tier(self):
        self.assertEqual(tester_checker_problems(self.text), [])

    def test_R23_T13_fr54_results_only_through_write_test_results(self):
        self.assertEqual(results_path_problems(self.text), [])

    def test_R23_T14_fr83_returns_done_or_paused(self):
        self.assertEqual(return_status_problems(self.text), [])

    def test_R23_T15_fr54_rerun_mode_differs_in_four_ways(self):
        self.assertEqual(rerun_mode_problems(self.text), [])

    def test_R23_T16_fr3_tester_names_no_test_tool(self):
        self.assertEqual(tester_tool_problems(self.text), [])

    def test_R23_T17_fr55_human_only_case_gets_no_pass_or_fail(self):
        self.assertEqual(human_only_problems(self.text), [])

    def test_R23_T18_ac67_end_steps_run_at_stage_end_and_never_pause(self):
        self.assertEqual(end_step_problems(self.text), [])

    def test_R23_T19_fr54_tester_files_are_vendor_neutral_and_codex_safe(self):
        for text in (self.text, self.agent):
            self.assertEqual(denied_words(text), [])
            self.assertEqual(codex_refused(text), [])

    def test_R23_T20_fr54_agent_frontmatter_and_brief(self):
        self.assertEqual(agent_file_problems(self.agent, "factory-tester", "tester.md"), [])

    def test_R23_T21_fr54_each_tester_guard_fails_on_a_broken_copy(self):
        renamed = self.text.replace(TIMEOUTS_HEADING, "## Synchronous Execution")
        problems = heading_problems(renamed, needs_timeouts=True)
        self.assertIn("has a '## Synchronous Execution' heading", problems)
        self.assertIn(f"no {TIMEOUTS_HEADING!r} heading", problems)
        printed = self.text + "\ncat ref/review/credentials.env\n"
        self.assertIn("prints a credentials file: cat ref/review/credentials.env", credential_problems(printed))
        clocked = self.text + "\nStop the case after 45 minutes.\n"
        self.assertEqual(clock_limits(without_timeout_rows(clocked)), ["45 minutes"])
        self.assertIn("names the test tool playwright", tester_tool_problems(self.text + "\nUse playwright.\n"))
        no_dispute = self.text.replace("test checker dispute M-<n>", "")
        self.assertIn("missing '`test checker dispute M-<n>`'", tester_checker_problems(no_dispute))
        no_flaky = "\n".join(line for line in self.text.split("\n") if not re.match(r"^\|\s*flaky\s*\|", line, re.I))
        self.assertEqual(failure_class_problems(no_flaky), ["no failure-class row for flaky"])

    def test_R23_T22_fr54_agent_guard_fails_on_a_list_description_or_no_skills(self):
        listed = re.sub(r"^description: .*$", "description:\n  - runs the testing phase", self.agent,
                        count=1, flags=re.MULTILINE)
        self.assertIn("description is not a single scalar line",
                      agent_file_problems(listed, "factory-tester", "tester.md"))
        no_skills = re.sub(r"^skills:\n  - cfab\n", "", self.agent, count=1, flags=re.MULTILINE)
        self.assertIn("skills does not list cfab", agent_file_problems(no_skills, "factory-tester", "tester.md"))

def fixer_scope_problems(text: str) -> list:
    return pattern_problems(text, (r"changes? product code only",
                                   r"never edits? `?e2e\.md`?, the instructions or a declared test path"))


def fixer_commit_problems(text: str) -> list:
    return phrase_problems(text, ("`fix(e2e): M-",)) + pattern_problems(text, (r"run the configured checks",))


def fixer_lens_problems(text: str) -> list:
    return phrase_problems(text, (*(f"`{lens}`" for lens in FIXER_LENSES), "{lens_model}", "lens.md"))


def fixer_checker_problems(text: str) -> list:
    problems = phrase_problems(text, ("`fix self-check checker M-<n>`", "{verify_model}", "checker.md"))
    return problems + pattern_problems(
        text, (r"only for (?:a )?merged findings? (?:that )?some lens guessed `medium` or above",)
    )


def fixer_unresolved_problems(text: str) -> list:
    return phrase_problems(text, ("`fix unresolved checker F-<n>`", "{verify_model}")) + pattern_problems(
        text, (r"unresolved use",)
    )


def fixer_pass_problems(text: str) -> list:
    return pattern_problems(text, (r"no cross-check sweep",
                                   r"at most one extra fix pass[^.]*verified by the configured checks only"))


def write_order_problems(text: str) -> list:
    findings_at, outcomes_at = text.find(FINDINGS_WRITE), text.find(OUTCOMES_WRITE)
    if findings_at < 0 or outcomes_at < 0:
        return ["a round write is missing"]
    return [] if findings_at < outcomes_at else ["testing_outcomes comes before write_findings"]


def qc_finding_problems(text: str) -> list:
    return phrase_problems(text, ("qc_finding",)) + pattern_problems(
        text, (r"whether an existing `?findings\.json`? item[^.]*described the defect",)
    )


def recommendation_rule_problems(text: str) -> list:
    return pattern_problems(text, (r"never writes? a recommendation",))


class FixerBriefGuards(unittest.TestCase):
    def setUp(self):
        self.text = load(self, FIXER)
        self.agent = load(self, FIXER_AGENT)

    def test_R24_T1_fr15_fixer_changes_product_code_only(self):
        self.assertEqual(fixer_scope_problems(self.text), [])

    def test_R24_T2_fr15_fix_e2e_prefix_and_configured_checks(self):
        self.assertEqual(fixer_commit_problems(self.text), [])

    def test_R24_T3_fr16_four_lenses_on_the_lens_tier(self):
        self.assertEqual(fixer_lens_problems(self.text), [])

    def test_R24_T4_fr16_checkers_on_the_verify_tier_for_medium_and_above(self):
        self.assertEqual(fixer_checker_problems(self.text), [])

    def test_R24_T5_fr16_open_check_failures_get_an_unresolved_checker(self):
        self.assertEqual(fixer_unresolved_problems(self.text), [])

    def test_R24_T6_fr16_no_sweep_and_at_most_one_extra_pass(self):
        self.assertEqual(fixer_pass_problems(self.text), [])

    def test_R24_T7_fr16_findings_written_before_outcomes(self):
        self.assertEqual(write_order_problems(self.text), [])

    def test_R24_T8_fr15_fixer_reports_the_qc_finding_behind_each_case(self):
        self.assertEqual(qc_finding_problems(self.text), [])

    def test_fixer_reports_only_the_items_routed_to_it(self):
        bullet = " ".join(self.text.split("- `items` lists", 1)[1].split("- `also_fixed`", 1)[0].split())
        self.assertIn("`route: triage`", bullet)
        self.assertIn("the call refuses them", bullet)

    def test_R24_T9_fr15_fixer_never_writes_a_recommendation(self):
        self.assertEqual(recommendation_rule_problems(self.text), [])

    def test_R24_T10_ac66_no_clock_limit_and_no_90_minute_wording(self):
        for text in (self.text, self.agent):
            self.assertEqual(clock_limits(text), [])

    def test_R24_T11_fr15_fixer_files_are_vendor_neutral_and_codex_safe(self):
        for text in (self.text, self.agent):
            self.assertEqual(denied_words(text), [])
            self.assertEqual(codex_refused(text), [])
            self.assertEqual(heading_problems(text, needs_timeouts=False), [])

    def test_R24_T12_fr15_agent_frontmatter_and_brief(self):
        self.assertEqual(agent_file_problems(self.agent, "factory-fixer", "fixer.md"), [])

    def test_R24_T13_fr16_each_fixer_guard_fails_on_a_broken_copy(self):
        no_lens_d = self.text.replace("fix self-check lens D", "")
        self.assertIn("missing '`fix self-check lens D`'", fixer_lens_problems(no_lens_d))
        self.assertEqual(clock_limits(self.text + "\nStop at a 90-minute limit.\n"), ["90-minute"])
        swept = re.sub(r"no cross-check sweep", "run a cross-check sweep", self.text, flags=re.IGNORECASE)
        self.assertIn("no match for 'no cross-check sweep'", fixer_pass_problems(swept))
        reordered = f"Call {OUTCOMES_WRITE} N first.\n" + self.text
        self.assertEqual(write_order_problems(reordered), ["testing_outcomes comes before write_findings"])
        self.assertEqual(denied_words(self.text + "\nRun the lenses on sonnet.\n"), ["sonnet"])

def bullet_after_expected_problems(block, where: str) -> list:
    if not block:
        return [f"no {where}"]
    lines = block.split("\n")
    expected = [i for i, line in enumerate(lines) if line.strip().startswith(EXPECTED_BULLET)]
    human = [i for i, line in enumerate(lines) if line.strip() == HUMAN_ONLY_BULLET]
    if not human:
        return [f"{where} lacks the Human-only bullet"]
    if not expected or human[0] < expected[0]:
        return [f"{where} puts the Human-only bullet before Expected Result"]
    return []


def qc_manual_step(text: str) -> str:
    match = re.search(r"^8\. \*\*Manual test plan\*\*[\s\S]*?(?=\n\n)", text, re.MULTILINE)
    return match.group(0) if match else ""


def triage_revision_step(text: str) -> str:
    match = re.search(r"^4\. \*\*Generate `\{factory_dir\}/e2e\.md` by REVISION[\s\S]*?(?=^5\. )", text, re.MULTILINE)
    return match.group(0) if match else ""


def qc_human_only_problems(text: str) -> list:
    return bullet_after_expected_problems(section(text, "## 7. Manual Test Plan"), "QC's case format")


def qc_step_problems(text: str) -> list:
    return [] if "Human-only" in qc_manual_step(text) else ["QC step 8 does not mention the Human-only bullet"]


def triage_human_only_problems(text: str) -> list:
    return bullet_after_expected_problems(fenced_block_after(text, "## e2e.md Format"), "the e2e.md format")


def qc_plan_procedure_problems(text: str) -> list:
    return pattern_problems(qc_manual_step(text), (
        r"every acceptance criterion in the RD",
        r"happy path first",
        r"error paths",
        r"Check every step against the dev branch",
        r"No step may write to production or to shared live infrastructure",
        r"coverage table",
        r"when the test config's `e2e` instructions describe how the project is tested",
    ))


def plan_layout_problems(block, where: str) -> list:
    block = block or ""
    problems = [f"{where} has no {name} section" for name in ("Test Environment", "Coverage")
                if not re.search(rf"^#{{2,3}} {name}$", block, re.MULTILINE)]
    return problems + [f"{where} has no {name} bullet" for name in ("Covers", "Environment", "Destructive", "Cleanup")
                       if f"- **{name}:**" not in block]


def triage_plan_check_problems(text: str) -> list:
    return pattern_problems(triage_revision_step(text), (
        r"unsafe under QC's safety rules, is also `revised`",
        r"rebuild the `Coverage` table",
        r"dispatch one agent described `test plan checker`",
        r"prompt_templates/plan-checker\.md",
        r"Apply every `must-fix` item",
        r"the plan check never fails the phase",
        r"the test config's `e2e` instructions when your test config has them",
    ))


def plan_checker_problems(text: str) -> list:
    return pattern_problems(text, (
        r"You are READ-ONLY",
        r"Never run a script, a build, an install, a deploy or a test case",
        r"shared live infrastructure[^.]*is a must-fix",
        r"A step that cannot reach its expected result as written[^.]*is a must-fix",
        r'"scores"',
        r"`severity` is `must-fix`",
        r"the test config's `e2e` instructions, when your prompt includes them",
        r"Search for every name a step uses[^.]*in the dev branch",
        r"A name that appears nowhere, and that the step does not create, is a must-fix",
        r"Walk the plan in order, as a tester would",
        r"cleanup or restore that undoes another case's setup[^.]*is a must-fix",
    ))


def triage_allowance_problems(text: str) -> list:
    return pattern_problems(triage_revision_step(text),
                            (r"carried_over[\s\S]*two other edits[^.]*`- \*\*Human-only:\*\* yes \(<reason>\)`"
                             r"[^.]*`- \*\*Isolation:\*\*`",))


def heading_pattern_problems(qc: str, triage: str) -> list:
    problems = [] if "### Test Case M-1: {Title}" in qc else ["qc.md lost '### Test Case M-1: {Title}'"]
    for needed in ("### Test Case M-001: {Title}", "^###\\s+Test Case M-\\d+"):
        if needed not in triage:
            problems.append(f"triage.md lost {needed!r}")
    return problems


def codex_span_problems(qc: str, triage: str) -> list:
    texts = {"qc.md": qc, "triage.md": triage, "triage.md background bullet": triage}
    return [f"{name} span changed" for name, span in CODEX_SPANS.items() if span not in texts[name]]


class HumanOnlyBulletGuards(unittest.TestCase):
    def setUp(self):
        self.qc = load(self, PROMPTS / "qc.md")
        self.triage = load(self, PROMPTS / "triage.md")

    def test_R25_T1_fr55_qc_case_format_carries_the_human_only_bullet(self):
        self.assertEqual(qc_human_only_problems(self.qc), [])

    def test_R25_T2_fr55_qc_step_8_mentions_the_bullet(self):
        self.assertEqual(qc_step_problems(self.qc), [])

    def test_R25_T3_fr55_triage_e2e_format_carries_the_bullet(self):
        self.assertEqual(triage_human_only_problems(self.triage), [])

    def test_R25_T4_fr55_triage_step_4_allows_the_bullet_on_a_carried_over_case(self):
        self.assertEqual(triage_allowance_problems(self.triage), [])

    def test_R25_T5_fr23_test_case_heading_pattern_is_unchanged(self):
        self.assertEqual(heading_pattern_problems(self.qc, self.triage), [])

    def test_R25_T6_fr50_codex_rewritten_spans_are_unchanged(self):
        self.assertEqual(codex_span_problems(self.qc, self.triage), [])

    def test_R25_T7_fr55_each_human_only_guard_fails_on_a_broken_copy(self):
        def without(text):
            return "\n".join(line for line in text.split("\n") if line.strip() != HUMAN_ONLY_BULLET)

        self.assertEqual(qc_human_only_problems(without(self.qc)), ["QC's case format lacks the Human-only bullet"])
        self.assertEqual(triage_human_only_problems(without(self.triage)),
                         ["the e2e.md format lacks the Human-only bullet"])
        step = triage_revision_step(self.triage)
        no_allowance = self.triage.replace(step, re.sub(r"[^.]*two other edits[^.]*\.", "", step))
        self.assertNotEqual(triage_allowance_problems(no_allowance), [])


class ManualPlanGuards(unittest.TestCase):
    def setUp(self):
        self.qc = load(self, PROMPTS / "qc.md")
        self.triage = load(self, PROMPTS / "triage.md")
        self.checker = load(self, PLAN_CHECKER)

    def test_qc_step_8_builds_the_plan_from_the_acceptance_criteria_and_checks_each_step(self):
        self.assertEqual(qc_plan_procedure_problems(self.qc), [])

    def test_qc_and_e2e_formats_carry_the_environment_coverage_and_safety_parts(self):
        self.assertEqual(plan_layout_problems(section(self.qc, "## 7. Manual Test Plan"), "QC's case format"), [])
        self.assertEqual(plan_layout_problems(fenced_block_after(self.triage, "## e2e.md Format"), "the e2e.md format"), [])

    def test_triage_step_4_corrects_unsafe_cases_and_runs_the_plan_checker(self):
        self.assertEqual(triage_plan_check_problems(self.triage), [])

    def test_the_plan_checker_is_read_only_and_answers_with_scores_and_items(self):
        self.assertEqual(plan_checker_problems(self.checker), [])

    def test_each_plan_guard_fails_on_a_broken_copy(self):
        self.assertNotEqual(qc_plan_procedure_problems(self.qc.replace("shared live infrastructure", "other systems")), [])
        self.assertEqual(plan_layout_problems("### Test Case M-1", "a bare case"), [
            "a bare case has no Test Environment section", "a bare case has no Coverage section",
            "a bare case has no Covers bullet", "a bare case has no Environment bullet",
            "a bare case has no Destructive bullet", "a bare case has no Cleanup bullet",
        ])
        self.assertNotEqual(triage_plan_check_problems(self.triage.replace("test plan checker", "plan reader")), [])
        self.assertNotEqual(plan_checker_problems(self.checker.replace("You are READ-ONLY", "You may edit")), [])
        self.assertNotEqual(plan_checker_problems(self.checker.replace("Walk the plan in order", "Read the plan")), [])
        self.assertNotEqual(plan_checker_problems(self.checker.replace("Search for every name a step uses", "Skim the steps")), [])
        self.assertNotEqual(qc_plan_procedure_problems(self.qc.replace("Use the project's test environment:** when", "Environment:** if")), [])


def whole_test_config_problems(text: str) -> list:
    qc = flat(skill_step(text, "9. **Dispatch QC sub-agent.**", "9b. **Contract decisions.**"))
    triage = flat(skill_step(text, "12. **Dispatch Triage sub-agent.**", "13. **Run-local finalize"))
    problems = [] if re.search(r"pass the project file whole, its `deploy` and `e2e` instructions included and never "
                               r"summarised", qc, re.IGNORECASE) else ["the QC dispatch does not pass the test config whole"]
    return problems + ([] if "passed whole" in triage else ["the triage dispatch does not pass the test config whole"])


def tester_pass_rule_problems(text: str) -> list:
    return pattern_problems(text, (r"a pass means every expected result was observed",
                                   r"record it `deferred` with failure class `cannot-run`",
                                   r"never record a pass whose `observed` leaves part of it for a person"))


def outside_cases_problems(text: str) -> list:
    return pattern_problems(text, (r"problems outside the cases", r'"outside_cases"',
                                   r"save its evidence in that case's folder",
                                   r"never a case result and starts no fix round"))


def rd_departure_problems(text: str) -> list:
    return pattern_problems(text, (r"## Departing from the RD", r"set `rd_departure` in `triage_outcomes`",
                                   r'"rd_departure"', r"never reaches that decision"))


def review_follow_up_problems(text: str) -> list:
    return pattern_problems(text, (r"`triage\.rd_departure`", r"carry no recommendation",
                                   r"`outside_cases` entry: a product problem the tester saw",
                                   r"recorded as an escape"))


class RunAuditFollowUpGuards(unittest.TestCase):
    def setUp(self):
        self.skill = load(self, FACTORY_SKILL)
        self.tester = load(self, TESTER)
        self.triage = load(self, PROMPTS / "triage.md")
        self.review = load(self, REVIEW_SKILL)

    def test_qc_and_triage_get_the_test_config_whole_with_its_e2e_instructions(self):
        self.assertEqual(whole_test_config_problems(self.skill), [])

    def test_a_tester_pass_needs_every_expected_result_observed(self):
        self.assertEqual(tester_pass_rule_problems(self.tester), [])

    def test_the_tester_reports_problems_outside_the_cases(self):
        self.assertEqual(outside_cases_problems(self.tester), [])

    def test_triage_flags_fixes_that_depart_from_the_rd(self):
        self.assertEqual(rd_departure_problems(self.triage), [])

    def test_review_shows_departures_and_problems_outside_the_cases(self):
        self.assertEqual(review_follow_up_problems(self.review), [])

    def test_each_follow_up_guard_fails_on_a_broken_copy(self):
        self.assertNotEqual(whole_test_config_problems(self.skill.replace("Pass the project file whole", "Pass it")), [])
        self.assertNotEqual(tester_pass_rule_problems(self.tester.replace("A pass means every", "A pass means some")), [])
        self.assertNotEqual(outside_cases_problems(self.tester.replace('"outside_cases"', '"extras"')), [])
        self.assertNotEqual(rd_departure_problems(self.triage.replace("## Departing from the RD", "## Notes")), [])
        self.assertNotEqual(review_follow_up_problems(self.review.replace("carry no recommendation", "carry one")), [])


STEP_1 = "1. **Load the factory context bundle.**"
STEP_2 = "2. **Resolve the repo branch.**"
STEP_3 = "3. **Generate a `run_id`**"
STEP_4 = "4. **Bookkeeping bootstrap.**"
STEP_5 = "5. **Dispatch Init sub-agent.**"
BUNDLE_KEYS = ("test_config", "test_config_state", "test_config_token", "testing")
TESTING_INPUT = "/tmp/factory-{run_id}/testing-input.json"
DEFAULT_TEST_CONFIG = (r"`test_config_state` is `configured`[^.]*otherwise[^.]*default "
                       r"\(lint, type-check and unit tests enabled with empty instructions")


def first_command(text: str, needle: str) -> str:
    return next((command for command in shell_commands(text) if needle in command), "")


def launch_steps(text: str) -> str:
    return skill_step(text, STEP_2, STEP_3) + skill_step(text, STEP_4, STEP_5)


def bundle_key_problems(text: str) -> list:
    step = skill_step(text, STEP_1, STEP_2)
    problems = [f"step 1 does not name `{key}`" for key in BUNDLE_KEYS if f"`{key}`" not in step]
    return problems + ([] if "top-level" in flat(step) else ["step 1 does not call them top-level keys"])


def feature_test_config_problems(text: str) -> list:
    problems = [line.strip() for line in text.split("\n")
                if "feature.test_config" in line and not re.search(r"\b(?:never|not)\b", line, re.IGNORECASE)]
    if re.search(r"feature metadata \([^)]*`test_config`", flat(skill_step(text, STEP_1, STEP_2))):
        problems.append("step 1 still reads test_config from the feature metadata")
    return problems


def config_choice_problems(text: str) -> list:
    steps = {
        "Execute": skill_step(text, "**7c. Dispatch Execute sub-agent.**", "**7d."),
        "QC": skill_step(text, "9. **Dispatch QC sub-agent.**", "9b. **Contract decisions.**"),
        "triage": skill_step(text, "12. **Dispatch Triage sub-agent.**", "13. **Run-local finalize"),
    }
    return [f"the {name} dispatch does not choose between the project file and the default"
            for name, body in steps.items() if not re.search(DEFAULT_TEST_CONFIG, flat(body))]


def tracks_in_use_problems(text: str) -> list:
    step = skill_step(text, STEP_2, STEP_3)
    return [] if "factory_bookkeeping tracks_in_use --project-name" in flat(step) else ["step 2 runs no tracks_in_use"]


def track_question_problems(text: str) -> list:
    step = skill_step(text, STEP_2, STEP_3)
    return phrase_problems(step, ("the AskUserQuestion tool",)) + pattern_problems(
        step, (r"third question[^.]*only when `testing\.applies` is true",))


def track_option_problems(text: str) -> list:
    step = skill_step(text, STEP_2, STEP_3)
    return phrase_problems(step, ('"No testing"', "taken by run {id8}, {status}", ", paused")) + pattern_problems(
        step, (r"every track[^.]*by its label",))


def no_track_problems(text: str) -> list:
    return pattern_problems(skill_step(text, STEP_2, STEP_3), (r'no tracks defined[^.]*"Run tests" and "No testing"',))


def many_track_problems(text: str) -> list:
    return pattern_problems(skill_step(text, STEP_2, STEP_3), (
        r"more than three tracks[^.]*question text lists every track with its id",
        r'options are the first three tracks plus "No testing"',
        r"free-text answer may name any other track id",
    ))


def authorisation_problems(text: str) -> list:
    return pattern_problems(skill_step(text, STEP_2, STEP_3), (
        r"choosing a track authorises everything the instructions do on it, so the run never asks again",))


def testing_input_problems(text: str) -> list:
    bootstrap = first_command(text, "factory_bookkeeping bootstrap")
    before = text[:text.index(bootstrap)] if bootstrap else text
    return pattern_problems(before, (r"bundle's top-level `test_config` to `/tmp/factory-\{run_id\}/testing-input\.json`",))


def bootstrap_flag_problems(text: str) -> list:
    bootstrap = first_command(text, "factory_bookkeeping bootstrap")
    flags = ("--test-track", "--test-config-file", "--epic-slug", "--feature-slug", "--rd-slug",
             "--client claude-code", f"--config {FACTORY_CONFIG}")
    problems = [f"the first bootstrap lacks {flag}" for flag in flags if flag not in bootstrap]
    return problems + pattern_problems(skill_step(text, STEP_4, STEP_5),
                                       (r"no track is chosen[^.]*`--test-status[^.]*--test-reason",))


def taken_and_skip_problems(text: str) -> list:
    return phrase_problems(launch_steps(text), ("--allow-taken-track", '`--test-status not_run --test-reason "skipped at launch"`'))


def not_applicable_problems(text: str) -> list:
    return pattern_problems(launch_steps(text), (
        r"`testing\.applies` is false[^.]*no track question",
        r"`testing\.verdict`[^.]*`testing\.reason`[^.]*`--test-status[^.]*`--test-reason",
    ))


def launch_anchor_problems(text: str) -> list:
    return [f"{anchor!r} appears {text.count(anchor)} times" for anchor in (STEP_1, STEP_2) if text.count(anchor) != 1]


class FactorySkillLaunchGuards(unittest.TestCase):
    def setUp(self):
        self.text = load(self, FACTORY_SKILL)

    def test_R26_T1_fr1_step_1_reads_the_four_top_level_test_keys(self):
        self.assertEqual(bundle_key_problems(self.text), [])

    def test_R26_T2_fr1_skill_never_reads_feature_test_config(self):
        self.assertEqual(feature_test_config_problems(self.text), [])

    def test_R26_T3_ac2_dispatches_pass_the_project_file_only_when_configured(self):
        self.assertEqual(config_choice_problems(self.text), [])

    def test_R26_T4_fr4_step_2_checks_held_tracks(self):
        self.assertEqual(tracks_in_use_problems(self.text), [])

    def test_R26_T5_fr4_third_question_through_the_ask_tool_when_testing_applies(self):
        self.assertEqual(track_question_problems(self.text), [])

    def test_R26_T6_ac6_tracks_by_label_plus_no_testing_with_taken_marking(self):
        self.assertEqual(track_option_problems(self.text), [])

    def test_R26_T7_fr4_no_tracks_offers_run_tests_and_no_testing(self):
        self.assertEqual(no_track_problems(self.text), [])

    def test_R26_T8_fr4_more_than_three_tracks_listed_in_the_question_text(self):
        self.assertEqual(many_track_problems(self.text), [])

    def test_R26_T9_fr4_choosing_a_track_authorises_the_instructions(self):
        self.assertEqual(authorisation_problems(self.text), [])

    def test_R26_T10_fr4_testing_input_written_before_bootstrap(self):
        self.assertEqual(testing_input_problems(self.text), [])

    def test_R26_T11_ac6_first_bootstrap_carries_the_test_flags_and_keeps_its_flags(self):
        self.assertEqual(bootstrap_flag_problems(self.text), [])

    def test_R26_T12_ac6_taken_track_and_no_testing_flags(self):
        self.assertEqual(taken_and_skip_problems(self.text), [])

    def test_R26_T13_ac2_no_question_when_testing_does_not_apply(self):
        self.assertEqual(not_applicable_problems(self.text), [])

    def test_R26_T14_fr4_guard_anchors_stay_verbatim(self):
        self.assertEqual(launch_anchor_problems(self.text), [])
        template_guard = OrchestratorSkillGuards("test_R19_T4_fr45_bootstrap_carries_slugs_client_and_config")
        template_guard.setUp()
        template_guard.test_R19_T4_fr45_bootstrap_carries_slugs_client_and_config()

    def test_R26_T15_fr4_each_launch_guard_fails_on_a_broken_copy(self):
        self.assertNotEqual(track_option_problems(self.text.replace('"No testing"', '"Skip"')), [])
        self.assertNotEqual(feature_test_config_problems(self.text + "\nRead feature.test_config first.\n"), [])
        step = skill_step(self.text, STEP_2, STEP_3)
        no_holds = self.text.replace(step, step.replace("factory_bookkeeping tracks_in_use", "factory_bookkeeping status"))
        self.assertEqual(tracks_in_use_problems(no_holds), ["step 2 runs no tracks_in_use"])
        bootstrap = first_command(self.text, "factory_bookkeeping bootstrap")
        no_track = self.text.replace(bootstrap, bootstrap.replace("--test-track", "--track"))
        self.assertIn("the first bootstrap lacks --test-track", bootstrap_flag_problems(no_track))
        reworded = self.text.replace(step, step.replace("the AskUserQuestion tool", "a question"))
        self.assertIn("missing 'the AskUserQuestion tool'", track_question_problems(reworded))


STEP_13 = "13. **Run-local finalize via `post_triage`.**"
STEP_14 = "14. **Record the run"
STEP_15 = "15. **Print summary**"
TESTING_HEADING = re.compile(r"^13T\. (?:\*\*)?Testing phase", re.MULTILINE)
T_LABEL = re.compile(r"\*\*T(\d+)\.")
REPLIES = ("resume", "skip testing", "cancel")
RESUME_START = "### `resume` — Resume an interrupted run"


def testing_step(text: str) -> str:
    match = TESTING_HEADING.search(text)
    if not match:
        return ""
    end = text.find(STEP_14, match.start())
    return text[match.start():end if end != -1 else len(text)]


def t_segments(step: str) -> dict:
    labels = list(T_LABEL.finditer(step))
    ends = [label.start() for label in labels[1:]] + [len(step)]
    segments = {}
    for label, end in zip(labels, ends):
        segments.setdefault(int(label.group(1)), step[label.start():end])
    return segments


def command_tokens(command: str) -> list:
    return [token for token in command.split() if token != "\\"]


def testing_step_position_problems(text: str) -> list:
    match = TESTING_HEADING.search(text)
    if not match:
        return ["no step headed '13T. Testing phase'"]
    problems = []
    if STEP_13 not in text or text.index(STEP_13) > match.start():
        problems.append("13T does not follow step 13")
    if STEP_14 not in text or text.index(STEP_14) < match.start():
        problems.append("13T does not precede step 14")
    return problems


def deferred_post_triage_problems(text: str) -> list:
    first = first_command(text, "factory_bookkeeping post_triage")
    problems = ["the first post_triage defers the finalize"] if "--defer-finalize" in first else []
    deferred = next((command for command in shell_commands(testing_step(text))
                     if "factory_bookkeeping post_triage" in command and "--defer-finalize" in command), "")
    if not deferred:
        return problems + ["13T has no post_triage --defer-finalize"]
    if [token for token in command_tokens(deferred) if token != "--defer-finalize"] != command_tokens(first):
        problems.append("13T's post_triage does not carry step 13's arguments")
    return problems


def phase_order_problems(text: str) -> list:
    step = testing_step(text)
    found = [int(label.group(1)) for label in T_LABEL.finditer(step)]
    problems = [f"no T{number} label" for number in range(1, 11) if number not in found]
    if found != sorted(set(found)):
        problems.append(f"the T labels run {found}")
    segments = t_segments(step)
    for number, needle in ((2, "testing_plan"), (3, "lock_e2e"), (4, "test_files --place"),
                           (9, "test_files --remove"), (10, "finalize")):
        if needle not in flat(segments.get(number, "")):
            problems.append(f"T{number} does not name {needle}")
    return problems


def testing_state_problems(text: str) -> list:
    step = testing_step(text)
    problems = pattern_problems(step, (r"`testing_state` records each stage and step before it starts",))
    command = first_command(step, "factory_bookkeeping testing_state")
    if "--stage" not in command or "--step" not in command:
        problems.append("13T has no testing_state command with --stage and --step")
    return problems


def finalize_problems(text: str) -> list:
    command = first_command(testing_step(text), "factory_bookkeeping finalize")
    if not command:
        return ["13T has no finalize command"]
    problems = [f"finalize lacks {flag}" for flag in ("--client claude-code", f"--config {FACTORY_CONFIG}")
                if flag not in command]
    if STEP_14 not in text or text.index(command) > text.index(STEP_14):
        problems.append("finalize does not come before step 14")
    return problems


def fix_round_problems(text: str) -> list:
    segment = flat(t_segments(testing_step(text)).get(6, ""))
    problems = pattern_problems(segment, (r"at most three rounds", r"makes no progress", r"fixer committed nothing"))
    positions = [segment.find(needle) for needle in ("factory-fixer", "rerun_set", "tester at stage `round-")]
    if -1 in positions or positions != sorted(positions):
        problems.append("rerun_set does not sit between the fixer and the tester's round stage")
    return problems


def final_pass_problems(text: str) -> list:
    return pattern_problems(t_segments(testing_step(text)).get(7, ""), (
        r"when any round ran, the final full pass runs",
        r"redeploy[^.]*only when HEAD moved since `last_deploy_head`",
    ))


def agent_failure_problems(text: str) -> list:
    return pattern_problems(testing_step(text), (
        r"tester or fixer dispatch[^.]*retried once",
        r"second tester failure records `not_run`[^.]*test agent failed at <stage>: <message>[^.]*goes to T9",
        r"second fixer failure ends the rounds",
    ))


def lock_failure_problems(text: str) -> list:
    return pattern_problems(t_segments(testing_step(text)).get(3, ""), (
        r"`e2e_missing` or `no_cases`[^.]*record `not_run` with that reason and go to T9",))


def pause_report_problems(text: str) -> list:
    step = testing_step(text)
    return phrase_problems(step, ("test_pause --set",)) + pattern_problems(step, (
        r"the step, the error, what was tried, what to check, the listed files by path only[^.]*test data[^.]*left behind",))


def pause_reply_problems(text: str) -> list:
    step = testing_step(text)
    problems = [f"no `{reply}` reply" for reply in REPLIES if f"`{reply}`" not in step]
    return problems + phrase_problems(step, ("ends its turn", "/cfab-factory resume {run_id}")) + pattern_problems(
        step, (r"writes no heartbeat",))


def pause_cancel_problems(text: str) -> list:
    row = next((line for line in testing_step(text).split("\n") if line.lstrip().startswith("| `cancel`")), "")
    if not row:
        return ["no `cancel` reply row"]
    positions = [row.find(needle) for needle in ("test_pause --clear cancel", "test_files --remove", "bookkeeping `cancel`")]
    problems = [] if -1 not in positions and positions == sorted(positions) else ["cancel does not clear, remove, then cancel"]
    return problems + pattern_problems(row, (r"end steps do not run, and the report says so",))


def resume_testing_problems(text: str) -> list:
    body = skill_step(text, RESUME_START, "### `status`")
    return phrase_problems(body, ("testing-input.json", "`testing.stage`", "`testing.step`", "`testing_pause`")) + \
        pattern_problems(body, (r"`testing` → reload the bundle with run-state's slugs", r"re-offer the pause"))


def tester_fixer_dispatch_problems(text: str) -> list:
    tester, fixer = dispatch_block(text, "factory-tester"), dispatch_block(text, "factory-fixer")
    needed = ((tester, "tester", ("model: {primary_model", "verify_model: {verify_model")),
              (fixer, "fixer", ("model: {primary_model", "lens_model: {lens_model", "verify_model: {verify_model")))
    return [f"the {name} dispatch lacks {field!r}" for block, name, fields in needed for field in fields
            if field not in block]


def agent_count_problems(text: str) -> list:
    body = skill_step(text, "## Available Sub-Agents", "## Required Reading")
    table = [line for line in body.split("\n") if line.startswith("| `factory-")]
    problems = [f"no table row for {agent}" for agent in ("factory-tester", "factory-fixer")
                if not any(f"`{agent}`" in row for row in table)]
    problems += pattern_problems(body, (r"eight specialized sub-agents", r"five phases"))
    if "Nested sub-agents ARE supported (Claude Code >= 2.1.172, depth limit 5):" not in flat(body):
        problems.append("the nested sub-agents sentence changed")
    return problems


def summary_problems(text: str) -> list:
    summary = skill_step(text, STEP_15, "---")
    return phrase_problems(summary, ("`test_status`", "track", "rounds", "pauses", "`testing_cost_usd`")) + \
        pattern_problems(summary, (r"`testing_cost_usd`[^.]*estimate",))


def no_testing_path_problems(text: str) -> list:
    return pattern_problems(text, (r'"No testing" or testing `n/a`[^.]*step 13 runs exactly as today, with no '
                                   r"`--defer-finalize`, no testing phase and no `finalize`",))


def finalize_anchor_problems(text: str) -> list:
    problems = [f"missing {anchor!r}" for anchor in (STEP_13, STEP_14, STEP_15) if anchor not in text]
    if STEP_15 in text and "\n---\n" not in text[text.index(STEP_15):]:
        problems.append("no --- rule after step 15")
    return problems


def testing_clock_problems(text: str) -> list:
    body = "\n".join((testing_step(text), skill_step(text, RESUME_START, "### `status`"), skill_step(text, STEP_15, "---")))
    lines = body.split("\n")
    rows = [line for line in lines if line.lstrip().startswith("|")]
    problems = clock_limits("\n".join(line for line in lines if not line.lstrip().startswith("|")))
    if "spending cap" in body.lower():
        problems.append("spending cap")
    if any(re.search(r"\bminutes?\b", row) for row in rows) and "hang detection" not in flat(body):
        problems.append("the step timeouts are not named as hang detection")
    return problems


class FactorySkillTestingPhaseGuards(unittest.TestCase):
    def setUp(self):
        self.text = load(self, FACTORY_SKILL)

    def test_R27_T1_fr11_step_13t_sits_between_steps_13_and_14(self):
        self.assertEqual(testing_step_position_problems(self.text), [])
        self.assertIn("13T. Testing phase", testing_step(self.text).replace("**", ""))

    def test_R27_T2_fr10_first_post_triage_unchanged_and_13t_defers(self):
        self.assertEqual(deferred_post_triage_problems(self.text), [])

    def test_R27_T3_fr11_t1_to_t10_in_order(self):
        self.assertEqual(phase_order_problems(self.text), [])

    def test_R27_T4_fr11_testing_state_before_each_stage_and_step(self):
        self.assertEqual(testing_state_problems(self.text), [])

    def test_R27_T5_fr10_finalize_carries_client_and_config_before_step_14(self):
        self.assertEqual(finalize_problems(self.text), [])
        self.assertEqual(client_without_config(self.text), [])

    def test_R27_T6_ac10_fix_rounds_capped_and_stop_on_no_progress(self):
        self.assertEqual(fix_round_problems(self.text), [])

    def test_R27_T7_ac11_final_pass_when_any_round_ran(self):
        self.assertEqual(final_pass_problems(self.text), [])

    def test_R27_T8_fr18_agent_failure_retried_once_never_fail(self):
        self.assertEqual(agent_failure_problems(self.text), [])

    def test_R27_T9_fr11_lock_failure_records_not_run_and_skips_to_t9(self):
        self.assertEqual(lock_failure_problems(self.text), [])

    def test_R27_T10_ac61_pause_report_names_step_error_tries_checks_files_and_data(self):
        self.assertEqual(pause_report_problems(self.text), [])

    def test_R27_T11_fr84_pause_replies_end_the_turn_without_heartbeat(self):
        self.assertEqual(pause_reply_problems(self.text), [])

    def test_R27_T12_ac62_cancel_at_a_pause_removes_files_and_skips_end_steps(self):
        self.assertEqual(pause_cancel_problems(self.text), [])

    def test_R27_T13_ac62_resume_in_testing_reloads_the_bundle_and_continues(self):
        self.assertEqual(resume_testing_problems(self.text), [])

    def test_R27_T14_ac13_tester_and_fixer_dispatched_on_primary_with_sub_tiers(self):
        self.assertEqual(tester_fixer_dispatch_problems(self.text), [])

    def test_R27_T15_fr14_agent_table_and_counts_cover_the_new_agents(self):
        self.assertEqual(agent_count_problems(self.text), [])

    def test_R27_T16_fr38_summary_reports_verdict_track_rounds_pauses_and_cost(self):
        self.assertEqual(summary_problems(self.text), [])

    def test_R27_T17_fr10_no_testing_and_n_a_run_step_13_as_today(self):
        self.assertEqual(no_testing_path_problems(self.text), [])

    def test_R27_T18_fr10_anchored_headings_and_rule_keep_their_text(self):
        self.assertEqual(finalize_anchor_problems(self.text), [])
        result = unittest.TestResult()
        unittest.defaultTestLoader.loadTestsFromTestCase(OrchestratorSkillGuards).run(result)
        self.assertEqual([str(test) for test, _ in result.failures + result.errors], [])

    def test_R27_T19_ac66_testing_text_sets_no_clock_limit_or_spending_cap(self):
        self.assertEqual(testing_clock_problems(self.text), [])

    def test_R27_T20_ac66_each_testing_guard_fails_on_a_broken_copy(self):
        step = testing_step(self.text)
        labels = {int(label.group(1)): label.start() for label in T_LABEL.finditer(step)}
        swapped = step[:labels[6]] + step[labels[7]:labels[8]] + step[labels[6]:labels[7]] + step[labels[8]:]
        self.assertTrue(any("T labels run" in problem for problem in phase_order_problems(self.text.replace(step, swapped))))
        self.assertIn("missing 'ends its turn'", pause_reply_problems(self.text.replace("ends its turn", "stops")))
        self.assertIn("no `skip testing` reply", pause_reply_problems(self.text.replace("skip testing", "skip")))
        finalize = first_command(step, "factory_bookkeeping finalize")
        no_client = self.text.replace(finalize, finalize.replace("--client claude-code", "--client"))
        self.assertIn("finalize lacks --client claude-code", finalize_problems(no_client))
        budget = self.text.replace(step, step + "\nThe phase has a 2-hour budget.\n")
        self.assertIn("budget", testing_clock_problems(budget))


CLEANUP_HEADING = "### `cleanup`"
CLEANUP_RACE_HEADING = "### Cleanup Race"
TEMPLATE_CLEANUP_GUARD = "test_R19_T13_fr42_v2_cleanup_calls_cfab_run_cleanup"
BOOKKEEPING_CLEANUP = "python -m factory_bookkeeping cleanup --run-id {run_id}"


def cleanup_section(text: str) -> str:
    return section(text, CLEANUP_HEADING) or ""


def cleanup_cli_problems(text: str) -> list:
    return [] if "cfab run cleanup {run_id}" in cleanup_section(text) else ["cleanup does not call the CLI gate"]


def bookkeeping_cleanup_problems(text: str) -> list:
    return [line.strip() for line in text.split("\n") if "factory_bookkeeping cleanup" in line]


def cleanup_confirm_problems(text: str) -> list:
    return pattern_problems(cleanup_section(text), (
        r"confirm with the user first",
        r"failed or cancelled run, add `--confirm` after the user confirms",
    ))


def cleanup_force_problems(text: str) -> list:
    return pattern_problems(cleanup_section(text), (
        r"explain[^.]*suggest `/cfab-review`",
        r"add `--force` only when the user explicitly asks to discard an unreviewed run",
    ))


def cleanup_race_problems(text: str) -> list:
    body = section(text, CLEANUP_RACE_HEADING) or ""
    return phrase_problems(body, ("cfab-ui deletes nothing",)) + pattern_problems(
        body, (r"refuses a running or paused run without `--force`",))


def run_template_cleanup_guard(skill_text: str) -> None:
    guard = OrchestratorSkillGuards(TEMPLATE_CLEANUP_GUARD)
    guard.skill = skill_text
    getattr(guard, TEMPLATE_CLEANUP_GUARD)()


class FactorySkillCleanupGuards(unittest.TestCase):
    def setUp(self):
        self.text = load(self, FACTORY_SKILL)

    def test_R28_T1_ac42_cleanup_section_calls_the_cli(self):
        self.assertEqual(cleanup_cli_problems(self.text), [])

    def test_R28_T2_ac42_no_bookkeeping_cleanup_call_remains(self):
        self.assertEqual(bookkeeping_cleanup_problems(self.text), [])

    def test_R28_T3_fr60_failed_and_cancelled_runs_add_confirm(self):
        self.assertEqual(cleanup_confirm_problems(self.text), [])

    def test_R28_T4_fr60_unreviewed_refusal_suggests_review_and_force_needs_an_ask(self):
        self.assertEqual(cleanup_force_problems(self.text), [])

    def test_R28_T5_ac21_cleanup_race_describes_the_gate(self):
        self.assertEqual(cleanup_race_problems(self.text), [])

    def test_R28_T6_ac42_template_cleanup_guard_asserts_the_cli_call(self):
        run_template_cleanup_guard(self.text)
        body = cleanup_section(self.text)
        old_call = self.text.replace(body, body.replace("cfab run cleanup {run_id}", BOOKKEEPING_CLEANUP))
        with self.assertRaises(AssertionError):
            run_template_cleanup_guard(old_call)

    def test_R28_T7_ac42_each_cleanup_guard_fails_on_a_broken_copy(self):
        body = cleanup_section(self.text)
        restored = self.text.replace(body, body + "\n   ```bash\n   " + BOOKKEEPING_CLEANUP + "\n   ```\n")
        self.assertEqual(bookkeeping_cleanup_problems(restored), [BOOKKEEPING_CLEANUP])
        no_confirm = self.text.replace(body, body.replace("`--confirm`", "a flag"))
        self.assertNotEqual(cleanup_confirm_problems(no_confirm), [])
        race = section(self.text, CLEANUP_RACE_HEADING) or ""
        no_ui = self.text.replace(race, race.replace("cfab-ui deletes nothing", "cfab-ui may delete runs"))
        self.assertIn("missing 'cfab-ui deletes nothing'", cleanup_race_problems(no_ui))


REVIEW_SKILL = SKILLS / "cfab-review/SKILL.md"
REVIEW_PATH_HEADING = "### The review path"
V2_DECISIONS_HEADING = "### v2 decisions"
REVIEW_CHECKLIST_HEADING = "## Review Checklist"
RUN_LIST_COLUMNS = ("Run", "Project", "Branch", "QC", "Triage", "Tests", "Manual", "Needs you", "Reviewed", "When")
NEEDS_YOU_ORDER = (
    "failing cases", "decisions", "RD amendments", "human-only, deferred and flaky cases", "backlog proposals",
)
V2_BRIEFING_LINES = ("Tests:", "QC:", "Executed:", "Needs you:", "Audit:")
V2_BRIEFING_LINE = re.compile(r"^\s*(Tests|QC|Executed|Needs you|Audit):")
V2_CHECKLIST_HEADINGS = (
    "## Failing cases", "## Passed cases", "## Fixed cases", "## Human-only, deferred and flaky cases",
    "## Decisions ({n} items)", "## RD amendments", "## Backlog proposals (schema version 1 only)", "## Audit", "## Additional Findings",
    "## Code Changes Made During Review", "## Review Reruns", "## Sign-off",
)
REVIEW_DECISION_TYPES = ("rd-conflict", "expectation-dispute", "contract", "scope", "unresolved")
RECOMMENDATION_LINE = "- recommendation: **{action}** ({confidence}) — {why}"
REVIEW_TOOLS = ("Bash(cfab *)", "Bash(python3 -m factory_bookkeeping *)")
LEGACY_DECISION_POINTS = (
    "The briefing surfaces the points where the run needs a human call, so\n"
    "the reviewer does not have to dig them out of the reports. Read the\n"
    "markdown and use judgement — there is no parser, and the sources below\n"
    "are pinned by section, not by wording.\n"
    "\n"
    "**Sources.**\n"
    "\n"
    "- `triage-report.md` — §7 (Items Requiring Human Judgment), §8 (Items\n"
    "  Triage Could Not Resolve) and Action Items.\n"
    "- `run-metrics.json`, when it exists — `disputes` (each entry's\n"
    "  `disputes[].stub_id` and `disputes[].reason`), `contract_gate.missing`\n"
    "  (each stub id no test covered) and `contract_gate.hash_ok` (a `false`\n"
    "  here is one item). `contract_gate.result` tells you what the exit gate\n"
    "  concluded. A `null` `contract_gate`, an empty list or a missing file\n"
    "  means there are no contract items.\n"
    "\n"
    "**One underlying item is one decision.** An Action Item that restates a\n"
    "§7 or §8 item merges into it; a merged decision is attributed to the\n"
    "first of §7, §8, Action Items in which it appears.\n"
    "\n"
    "**Informational items are never decisions.** Anything graded `Info` or\n"
    "`Informational` — in its own text or in its §2 row — is not a decision\n"
    "point, including in triage reports written before Triage stopped acting\n"
    "on Informational findings. Such items stay visible through `show triage`.\n"
    "\n"
    "**Categories:** `critical`, `warning`, `requirement-gap`, `contract`,\n"
    "`other` — `other` for an item that fits none of the first four (an\n"
    "unresolved failing check, for example).\n"
    "\n"
    "**Identifiers:** `D-1`, `D-2`, … assigned once, when the Decisions section\n"
    "is built, in this order: §7 items, §8 items, remaining Action Items,\n"
    "disputes (in file order), uncovered stub ids (in contract order), then\n"
    "the hash violation. They are never renumbered.\n"
    "\n"
    "**Contract item titles:** `Dispute on R2-T3`, `Uncovered stub R4-T1`,\n"
    "`Contract changed after lock`.\n"
    "\n"
    "**Dispositions:** `accept`, `fix`, `defer`. A decision's status is one of\n"
    "`undecided | accept | fix | defer`.\n"
    "\n"
    "**Default is hands-off** — present the decisions and wait for the\n"
    "reviewer to tell you what to do. Never act on a decision unprompted —\n"
    "not even one whose fix looks obvious.\n"
)


def fenced_blocks(text: str) -> list:
    fences = list(FENCE.finditer(text))
    return [text[opener.end():closer.start()] for opener, closer in zip(fences[0::2], fences[1::2])]


def review_part(text: str, heading: str) -> str:
    return section_outside_fences(text, heading) or ""


def review_path_problems(text: str) -> list:
    return pattern_problems(review_part(text, REVIEW_PATH_HEADING), (
        r"\*\*v2 path\*\* — `pipeline_version` is `v2` and the run dir has a `findings\.json`",
        r"\*\*Legacy path\*\* — `pipeline_version` is `v1` or absent, or the run dir has no `findings\.json`",
    ))


def legacy_body_problems(text: str) -> list:
    body = legacy_review_section(text).split("\n")
    if not body[0].startswith(LEGACY_REVIEW_HEADING):
        return [f"no {LEGACY_REVIEW_HEADING!r} heading"]
    position = 0
    for line in LEGACY_DECISION_POINTS.split("\n"):
        if not line.strip():
            continue
        try:
            position = body.index(line, position) + 1
        except ValueError:
            return [f"the legacy section lacks, in order, {line!r}"]
    return []


def legacy_recommendation_problems(text: str) -> list:
    return pattern_problems(legacy_review_section(text), (
        r"each decision[^.]*a confidence[^.]*labelled `\(review-generated\)`",
    ))


def run_list_problems(text: str) -> list:
    bootstrap = review_part(text, "## Bootstrap")
    header = next((line for line in bootstrap.split("\n") if re.search(r"#\s+Run\s+Project", line)), "")
    problems = [f"the run list lacks the {column!r} column" for column in RUN_LIST_COLUMNS if column not in header]
    return problems + pattern_problems(bootstrap, (r"\*\*Tests\*\* — the run's `test_status`[^.]*or `—` when it has none",))


def v2_briefing(text: str) -> str:
    return next((block for block in fenced_blocks(text)
                 if any(line.strip().startswith("Needs you:") for line in block.split("\n"))), "")


def briefing_entry(block: str, label: str) -> str:
    lines = block.split("\n")
    start = next((index for index, line in enumerate(lines) if line.strip().startswith(label)), None)
    if start is None:
        return ""
    entry = [lines[start]]
    for line in lines[start + 1:]:
        if V2_BRIEFING_LINE.match(line) or not line.strip():
            break
        entry.append(line)
    return flat("\n".join(entry))


def needs_you_order_problems(text: str) -> list:
    entry = briefing_entry(v2_briefing(text), "Needs you:")
    position = 0
    for group in NEEDS_YOU_ORDER:
        found = entry.find(group, position)
        if found < 0:
            return [f"'Needs you' lacks {group!r} after the groups before it"]
        position = found + len(group)
    return []


def briefing_line_problems(text: str) -> list:
    block = v2_briefing(text)
    if not block:
        return ["no v2 briefing block"]
    labels = [V2_BRIEFING_LINE.match(line).group(1) + ":" for line in block.split("\n") if V2_BRIEFING_LINE.match(line)]
    problems = [] if labels == list(V2_BRIEFING_LINES) else [f"the briefing lines run {labels}"]
    tests = briefing_entry(block, "Tests:")
    if "test-phase cost" not in tests or "estimate" not in tests:
        problems.append("the Tests line does not label the test-phase cost an estimate")
    return problems


def v2_checklist(text: str) -> str:
    return next((block for block in fenced_blocks(text) if "## Failing cases" in block), "")


def checklist_order_problems(text: str) -> list:
    headings = [line.rstrip() for line in v2_checklist(text).split("\n") if line.startswith("## ")]
    return [] if headings == list(V2_CHECKLIST_HEADINGS) else [f"the v2 checklist sections run {headings}"]


def checklist_entry_problems(text: str) -> list:
    block = v2_checklist(text)
    failing = block.split("## Failing cases", 1)[-1].split("\n## ", 1)[0]
    problems = [] if RECOMMENDATION_LINE in block else ["the v2 checklist shows no recommendation line"]
    if "- waiver:" not in failing:
        problems.append("failing-case entries carry no waiver line")
    return problems + pattern_problems(review_part(text, REVIEW_CHECKLIST_HEADING), (
        r"`\(review-generated\)` appended when review wrote it",
    ))


def decision_type_problems(text: str) -> list:
    body = review_part(text, V2_DECISIONS_HEADING)
    listed = re.findall(r"^\d+\. `([a-z-]+)`", body, re.M)
    problems = [] if listed == list(REVIEW_DECISION_TYPES) else [f"the decision types run {listed}"]
    return problems + [f"the v2 decisions do not name {token}" for token in ("`D-1`", "`A-1`", "`B-n`")
                       if token not in body]


def unresolved_problems(text: str) -> list:
    return pattern_problems(review_part(text, V2_DECISIONS_HEADING), (
        r"fix now through `fix <topic>`",
        r"accept the risk with a note",
        r"defer to backlog",
        r"failing checks or unmet requirements carry their fresh checker's recommendation and are handled the same way",
    ))


def decision_source_problems(text: str) -> list:
    return pattern_problems(review_part(text, V2_DECISIONS_HEADING), (
        r"`findings\.json` routes",
        r"`e2e-results\.json` items",
        r"never taken from `triage-report\.md` §7 or §8 prose on the v2 path",
    ))


def no_verdict_problems(text: str) -> list:
    return pattern_problems(review_part(text, REVIEW_PATH_HEADING), (
        r"without `e2e-results\.json`[^.]*`## Manual Test Plan`",
        r"no `test_status`[^.]*shows Tests `—`",
        r"`n/a` or `not_run` run[^.]*shows its verdict",
    ))


def legacy_tests_problems(text: str) -> list:
    return pattern_problems(legacy_review_section(text), (
        r"v1 and older runs show Tests `n/a`",
        r"`finish` still records the sign-off",
    ))


def review_frontmatter_problems(text: str) -> list:
    header = text.split("\n---\n", 1)[0]
    tools = re.search(r"^allowed-tools: (.+)$", header, re.M)
    problems = ["the description still says 'no subagents'"] if "no subagents" in description(text) else []
    problems += [f"allowed-tools lacks {tool}" for tool in REVIEW_TOOLS if tool not in (tools.group(1) if tools else "")]
    if "disable-model-invocation: true" not in header:
        problems.append("disable-model-invocation: true is gone")
    return problems


def rider_b_failures(text: str) -> list:
    failures = []
    # A fresh loader: the default one carries any -k filter the run was started with.
    for name in unittest.TestLoader().getTestCaseNames(RiderBReviewGuards):
        guard = RiderBReviewGuards(name)
        guard.review = text
        guard.legacy = legacy_review_section(text)
        try:
            getattr(guard, name)()
        except AssertionError:
            failures.append(name)
    return failures


class ReviewSkillModelGuards(unittest.TestCase):
    def setUp(self):
        self.text = load(self, REVIEW_SKILL)

    def test_R29_T1_fr39_path_chosen_by_pipeline_version_and_findings(self):
        self.assertEqual(review_path_problems(self.text), [])

    def test_R29_T2_fr64_decision_points_kept_verbatim_as_the_legacy_section(self):
        self.assertEqual(legacy_body_problems(self.text), [])

    def test_R29_T3_fr43_legacy_decisions_carry_a_review_generated_recommendation(self):
        self.assertEqual(legacy_recommendation_problems(self.text), [])

    def test_R29_T4_fr39_run_list_adds_tests_and_needs_you(self):
        self.assertEqual(run_list_problems(self.text), [])

    def test_R29_T5_fr40_needs_you_in_the_documented_order(self):
        self.assertEqual(needs_you_order_problems(self.text), [])

    def test_R29_T6_fr40_briefing_lines_in_order_with_the_cost_an_estimate(self):
        self.assertEqual(briefing_line_problems(self.text), [])

    def test_R29_T7_fr41_v2_checklist_sections_in_order(self):
        self.assertEqual(checklist_order_problems(self.text), [])

    def test_R29_T8_fr41_entries_persist_recommendations_and_failing_cases_carry_a_waiver(self):
        self.assertEqual(checklist_entry_problems(self.text), [])

    def test_R29_T9_fr42_five_decision_types_numbered_in_order(self):
        self.assertEqual(decision_type_problems(self.text), [])

    def test_R29_T10_fr42_unresolved_offers_fix_accept_or_defer(self):
        self.assertEqual(unresolved_problems(self.text), [])

    def test_R29_T11_fr42_v2_decisions_come_from_structured_files_never_triage_prose(self):
        self.assertEqual(decision_source_problems(self.text), [])

    def test_R29_T12_fr39_v2_run_without_a_verdict_shows_a_dash_and_the_manual_plan(self):
        self.assertEqual(no_verdict_problems(self.text), [])

    def test_R29_T13_fr64_legacy_runs_show_n_a_and_still_sign_off(self):
        self.assertEqual(legacy_tests_problems(self.text), [])

    def test_R29_T14_fr45_frontmatter_allows_bookkeeping_and_drops_no_subagents(self):
        self.assertEqual(review_frontmatter_problems(self.text), [])
        old = self.text.replace(REVIEW_TOOLS[1], "Bash(true)").replace("disable-model-invocation: true", "")
        self.assertEqual(len(review_frontmatter_problems(old)), 2)

    def test_R29_T15_fr64_rider_b_content_guards_read_the_legacy_section(self):
        self.assertEqual(rider_b_failures(self.text), [])
        legacy = legacy_review_section(self.text)
        moved = self.text.replace(legacy, legacy.replace(BRIEFING_LINE, "Decisions needed: {N}")) + BRIEFING_LINE
        self.assertEqual(rider_b_failures(moved), ["test_r23_review_carries_the_briefing_line"])

    def test_R29_T16_fr64_run_id_and_vendor_guards_read_the_whole_file(self):
        self.assertEqual(unexpected_run_id_prefixes(self.text), [])
        self.assertEqual(review_denied_words(self.text), [])
        self.assertEqual(review_denied_words(f"resolve_models {HARNESS_FLAG} --config x"), [])
        self.assertEqual(review_denied_words(self.text + "\nAsk claude for help.\n"), ["claude"])
        self.assertEqual(denied_words(f"resolve_models {HARNESS_FLAG}"), ["claude"])

    def test_R29_T17_fr39_fr41_each_review_model_guard_fails_on_a_broken_copy(self):
        bootstrap = review_part(self.text, "## Bootstrap")
        header = next(line for line in bootstrap.split("\n") if re.search(r"#\s+Run\s+Project", line))
        no_column = self.text.replace(header, header.replace("Needs you", ""))
        self.assertIn("the run list lacks the 'Needs you' column", run_list_problems(no_column))
        swapped = (self.text.replace("## Passed cases", "@@passed@@").replace("## Fixed cases", "## Passed cases")
                   .replace("@@passed@@", "## Fixed cases"))
        self.assertNotEqual(checklist_order_problems(swapped), [])
        decisions = review_part(self.text, V2_DECISIONS_HEADING)
        scope_line = next(line for line in decisions.split("\n") if re.match(r"^\d+\. `scope`", line))
        no_scope = self.text.replace(decisions, decisions.replace(scope_line + "\n", ""))
        self.assertNotEqual(decision_type_problems(no_scope), [])
        legacy = legacy_review_section(self.text)
        unlabelled = self.text.replace(legacy, legacy.replace("(review-generated)", "(generated)"))
        self.assertNotEqual(legacy_recommendation_problems(unlabelled), [])
        self.assertEqual(unexpected_run_id_prefixes(self.text + "\n| \"9f8e7d6c\" | Run select |\n"), ["9f8e7d6c"])
        trimmed = self.text.replace(legacy, legacy.replace("**Default is hands-off**", "**Default**"))
        self.assertNotEqual(legacy_body_problems(trimmed), [])


REVIEW_COMMANDS_HEADING = "## Commands"
NEW_REVIEW_COMMANDS = (
    "decide all as recommended", "show evidence M-n", "gallery", "rerun M-n", "rerun failing", "findings",
    "show finding F-n", "backlog", "dismiss <item> <reason>", "impact <item> <value>", "defer finding <n>",
)
MARK_HEADING = "### `mark N <status> [note]`"
DECIDE_HEADING = "### `decide N <action> [note]`"
DECIDE_ALL_HEADING = "### `decide all as recommended`"
RERUN_HEADING = "### `rerun M-n` / `rerun failing`"
FINISH_HEADING = "### `finish`"
GALLERY_HEADING = "### `gallery`"
RUN_TESTS_HEADING = "### `run tests`"
FIX_HEADING = "### `fix <topic>`"
RERUN_SEQUENCE = (
    ("review_worktree", lambda line: "factory_bookkeeping review_worktree" in line and "--remove" not in line),
    ("testing_plan --worktree", lambda line: "factory_bookkeeping testing_plan" in line and "--worktree" in line),
    ("test_files --place --worktree",
     lambda line: "factory_bookkeeping test_files" in line and "--place" in line and "--worktree" in line),
    ("the factory-tester dispatch", lambda line: "Use the factory-tester subagent" in line),
    ("write_test_results --review", lambda line: "write_test_results" in line and "--review" in line),
    ("test_files --remove", lambda line: "factory_bookkeeping test_files" in line and "--remove" in line),
    ("review_worktree --remove", lambda line: "factory_bookkeeping review_worktree" in line and "--remove" in line),
)
FINISH_ORDER = (
    "Re-read the checklist", "stop any running background tails", "List every undecided item",
    "Ask for the disposition", "missing case waiver", "run waiver", "Append the **Sign-off** entry",
    "record_outcomes", "cfab backlog file-review", "backlog-handoff.md", "cfab record-sign-off", "--reports {factory_dir}", "/cfab-planner",
)
HANDS_OFF_RULES = (
    "Never start a UI test on your own",
    "Never start UI automation, VM sessions, or stateful commands on your own",
    "only when the reviewer explicitly asks for it",
)


def review_command_problems(text: str) -> list:
    headings = "\n".join(line for line in review_part(text, REVIEW_COMMANDS_HEADING).split("\n")
                         if line.startswith("### "))
    return [f"the Commands section does not document `{command}`" for command in NEW_REVIEW_COMMANDS
            if f"`{command}`" not in headings]


def mark_waived_problems(text: str) -> list:
    return pattern_problems(review_part(text, MARK_HEADING), (r"`waived`[^.]*a note is required",))


def decide_problems(text: str) -> list:
    return pattern_problems(review_part(text, DECIDE_HEADING), (
        r"from the item type's action set",
        r"`decide N ok` records the recommended action",
    ))


def decide_all_problems(text: str) -> list:
    return pattern_problems(review_part(text, DECIDE_ALL_HEADING), (
        r"\bone confirmation\b",
        r"undecided decisions? and RD amendments? \(plus undecided schema version 1 backlog proposals?\) whose confidence is `high` or `medium`",
        r"lists the `low`-confidence items it leaves out",
    ))


def decide_all_case_problems(text: str) -> list:
    return pattern_problems(review_part(text, DECIDE_ALL_HEADING), (
        r"never touches failing, human-only, deferred or flaky cases",
    ))


def rerun_tier_problems(text: str) -> list:
    body = review_part(text, RERUN_HEADING)
    return phrase_problems(body, (
        "resolve_models", "--config ~/.cfab/factory/config.json", "as the factory's step 1 does",
        "Use the factory-tester subagent", "mode: rerun", "model: {primary_model}", "verify_model: {verify_model}",
    )) + pattern_problems(body, (r"a `default` value means omit",))


def rerun_sequence_problems(text: str) -> list:
    lines = review_part(text, RERUN_HEADING).split("\n")
    position = 0
    for name, matches in RERUN_SEQUENCE:
        found = next((index for index in range(position, len(lines)) if matches(lines[index])), None)
        if found is None:
            return [f"the rerun sequence lacks {name} after the steps before it"]
        position = found + 1
    tracks = next((index for index, line in enumerate(lines) if "factory_bookkeeping tracks_in_use" in line), None)
    first = next(index for index, line in enumerate(lines) if RERUN_SEQUENCE[0][1](line))
    problems = [] if tracks is not None and tracks < first else ["the track is not asked for before review_worktree"]
    return problems + pattern_problems("\n".join(lines), (r"with taken tracks marked",))


def rerun_failure_problems(text: str) -> list:
    return pattern_problems(review_part(text, RERUN_HEADING), (
        r"environment failure is reported to the user, who retries or stops",
    ))


def automation_rule_problems(text: str) -> list:
    policy = review_part(text, "### Playwright") + "\n" + review_part(text, "## Operating Principles")
    problems = pattern_problems(policy, (
        r"reruns the project's own cases when the reviewer asks",
        r"credentials stay session-only",
        r"listed files[^.]*are used only through the instructions",
    ))
    return problems + [f"the hands-off rule is still there: {rule!r}" for rule in HANDS_OFF_RULES if rule in flat(text)]


def finish_order_problems(text: str) -> list:
    body = flat(review_part(text, FINISH_HEADING))
    outcomes, sign_off = body.find("record_outcomes"), body.find("record-sign-off")
    problems = [] if 0 <= outcomes < sign_off else ["record_outcomes does not come before record-sign-off"]
    position = 0
    for token in FINISH_ORDER:
        found = body.find(token, position)
        if found < 0:
            return problems + [f"finish lacks {token!r} after the steps before it"]
        position = found + len(token)
    return problems


def finish_refusal_problems(text: str) -> list:
    return pattern_problems(review_part(text, FINISH_HEADING), (
        r"On a refusal[^.]*show it[^.]*fix what it names[^.]*call again",
        r"no `factory_runs\[\]` entry[^.]*run the factory's step 14 first",
    ))


def planner_handoff_problems(text: str) -> list:
    problems = [f"review calls a planner verb: {verb!r}" for verb in
                sorted(set(re.findall(r"cfab (?:create|refine)-[a-z-]+", text)))]
    return problems + pattern_problems(text, (
        r"never calls a planner verb",
        r"writes `backlog-handoff\.md` and prints a ready-to-run `/cfab-planner` request that names the file",
    ))


def gallery_problems(text: str) -> list:
    return pattern_problems(review_part(text, GALLERY_HEADING), (
        r"`\{factory_dir\}/evidence/gallery\.html`", r"relative image links grouped by case", r"prints its path",
    ))


def amend_waiver_problems(text: str) -> list:
    return pattern_problems(review_part(text, DECIDE_HEADING), (
        r"`expectation-dispute` as `amend`[^.]*waiver on its case[^.]*expectation amended per D-n: \{note\}",
    ))


def run_tests_problems(text: str) -> list:
    return pattern_problems(review_part(text, RUN_TESTS_HEADING), (
        r"only the failing, human-only, deferred and flaky cases",
    ))


def fix_rerun_problems(text: str) -> list:
    return pattern_problems(review_part(text, FIX_HEADING), (
        r"offer to rerun the cases that share a requirement with the case or decision the fix addresses",
    ))


class ReviewSkillCommandGuards(unittest.TestCase):
    def setUp(self):
        self.text = load(self, REVIEW_SKILL)

    def test_R30_T1_fr45_new_commands_documented(self):
        self.assertEqual(review_command_problems(self.text), [])

    def test_R30_T2_fr29_mark_gains_waived_with_a_required_note(self):
        self.assertEqual(mark_waived_problems(self.text), [])

    def test_R30_T3_fr46_decide_takes_the_type_actions_and_ok_takes_the_recommendation(self):
        self.assertEqual(decide_problems(self.text), [])

    def test_R30_T4_fr46_decide_all_one_confirmation_high_and_medium_only(self):
        self.assertEqual(decide_all_problems(self.text), [])

    def test_R30_T5_fr46_bulk_decide_never_touches_cases(self):
        self.assertEqual(decide_all_case_problems(self.text), [])

    def test_R30_T6_fr45_reruns_resolve_tiers_and_dispatch_the_tester_in_rerun_mode(self):
        self.assertEqual(rerun_tier_problems(self.text), [])

    def test_R30_T7_fr45_rerun_sequence_in_order_after_the_track_question(self):
        self.assertEqual(rerun_sequence_problems(self.text), [])

    def test_R30_T8_fr45_environment_failure_reported_for_retry_or_stop(self):
        self.assertEqual(rerun_failure_problems(self.text), [])

    def test_R30_T9_fr47_relaxed_automation_rule_and_session_only_credentials(self):
        self.assertEqual(automation_rule_problems(self.text), [])

    def test_R30_T10_fr48_finish_steps_in_order_with_outcomes_before_sign_off(self):
        self.assertEqual(finish_order_problems(self.text), [])

    def test_R30_T11_fr48_finish_retries_a_refusal_and_needs_a_recorded_run(self):
        self.assertEqual(finish_refusal_problems(self.text), [])

    def test_R30_T12_fr44_no_planner_verb_and_hand_off_through_a_file(self):
        self.assertEqual(planner_handoff_problems(self.text), [])

    def test_R30_T13_fr45_gallery_writes_a_static_page_in_evidence(self):
        self.assertEqual(gallery_problems(self.text), [])

    def test_R30_T14_ac25_amending_an_expectation_records_a_waiver(self):
        self.assertEqual(amend_waiver_problems(self.text), [])

    def test_R30_T15_fr46_run_tests_walks_only_cases_needing_a_human(self):
        self.assertEqual(run_tests_problems(self.text), [])

    def test_R30_T16_fr46_fix_offers_to_rerun_requirement_sharing_cases(self):
        self.assertEqual(fix_rerun_problems(self.text), [])

    def test_R30_T17_fr45_fr48_each_command_guard_fails_on_a_broken_copy(self):
        finish = review_part(self.text, FINISH_HEADING)
        no_sign_off = self.text.replace(finish, finish.replace("record-sign-off", "sign-off"))
        self.assertNotEqual(finish_order_problems(no_sign_off), [])
        outcomes_step = next(line for line in finish.split("\n") if line.startswith("5. "))
        moved = self.text.replace(finish, finish.replace(outcomes_step, "5. Skip ahead.") + "\nThen call `record_outcomes`.\n")
        self.assertIn("record_outcomes does not come before record-sign-off", finish_order_problems(moved))
        mark = review_part(self.text, MARK_HEADING)
        self.assertNotEqual(mark_waived_problems(self.text.replace(mark, mark.replace("`waived`", "`skip`"))), [])
        self.assertNotEqual(planner_handoff_problems(self.text.replace("backlog-handoff.md", "handoff")), [])
        self.assertIn("review calls a planner verb: 'cfab refine-plan'",
                      planner_handoff_problems(self.text + "\nRun `cfab refine-plan` to amend.\n"))


CFAB_SKILL_DOC = SKILLS / "cfab/SKILL.md"
PLANNER_SKILL_DOC = SKILLS / "cfab-planner/SKILL.md"
TEMPLATES_DIR = PROMPTS.parent
SCHEMA_DOCS = tuple(TEMPLATES_DIR / name for name in (
    "run-state-schema.md", "findings-schema.md", "testing-schema.md", "project-json-contract.md",
))
CHECK_KEYS = ("lint", "type_check", "unit_tests", "deploy", "smoke_test", "e2e", "manual")
REPORT_ARTIFACTS = (
    "report artifacts (`triage-report.md`, `e2e.md`, `qc-report.md`, `DIFF.md`, `test-contract.md`, "
    "`run-metrics.json` — only the ones that exist)"
)
WRITERS_SENTENCE = (
    "`record-factory-run` and `record-sign-off` are the only writers of those fields, and `mark-executed` is "
    "the only manual way to mark a feature executed."
)
WORKSPACE_FILES = (
    "e2e-results.json", "test-report.md", "review-checklist.md", "review-reruns.json", "backlog-handoff.md",
    "evidence/",
)
PLANNER_REFUSAL = r"refus[^.]*names? a run[^.]*finish `/cfab-review` with an approved sign-off"


def table_row(text: str, prefix: str) -> str:
    return next((line for line in text.split("\n") if line.startswith(prefix)), "")


def sign_off_row_problems(text: str) -> list:
    row = table_row(text, "| `record-sign-off").replace("\\|", "|")
    if not row:
        return ["no record-sign-off row in the planning verbs"]
    return [f"the record-sign-off row lacks {token!r}" for token in (
        "--run-id", "--outcome approved|changes-requested|blocked", "--waivers-file", "--run-waiver", "--reports",
    ) if token not in row]


def mark_executed_gate_problems(text: str) -> list:
    row = table_row(text, "| `mark-executed ")
    problems = [] if "dev_frd" in row else ["the mark-executed row lost dev_frd"]
    return problems + pattern_problems(row, (
        r"Refused with `PRECONDITION_ERROR` when any plan's latest run is `failing` or `not_run` without an "
        r"approved sign-off",
    ))


def record_run_gate_problems(text: str) -> list:
    row = table_row(text, "| `record-factory-run ")
    return phrase_problems(row, ("--test-status",)) + pattern_problems(row, (
        r"executed is withheld on a `failing` or `not_run` verdict without an approved sign-off",
    ))


def testconfig_row_problems(text: str) -> list:
    row = table_row(text, "| `testconfig set")
    if not row:
        return ["no testconfig set row in the knowledge verbs"]
    tokens = [f"`{key}`" for key in CHECK_KEYS] + ["`tracks`", "`files`", "--base-token", "base token"]
    return [f"the testconfig set row lacks {token!r}" for token in tokens if token not in row]


def cfab_section(text: str, number: int) -> str:
    match = re.search(rf"^## {number}\..*?(?=^## )", text, re.M | re.S)
    return match.group(0) if match else ""


def show_test_config_problems(text: str) -> list:
    body = cfab_section(text, 2)
    problems = phrase_problems(body, ("show test-config <project_id>",))
    return problems + [f"show test-config does not name `{key}`" for key in
                       ("project_id", "state", "token", "config", "testing", "error") if f"`{key}`" not in body]


def section_5_doc_problems(text: str) -> list:
    body = cfab_section(text, 5)
    return phrase_problems(body, (
        "`test_config_state`", "`test_config_token`", "`testing`", "At recording it also mirrors",
        "`findings.json`, `e2e-results.json` and `test-report.md`", "evidence folder",
        "is the **sign-off write crossing**", "`cfab run cleanup <run_id> [--confirm] [--force]",
        "**cleanup gate**", "its eight sub-agents",
    ))


def report_artifacts_problems(text: str) -> list:
    collapsed = " ".join(text.split())
    problems = [] if REPORT_ARTIFACTS in collapsed else ["the report artifacts sentence changed"]
    mirror = collapsed.split("report artifacts (", 1)[-1].split(")", 1)[0]
    return problems + (["findings.json is in the report artifacts parenthesis"] if "findings.json" in mirror else [])


def workspace_list_problems(text: str) -> list:
    body = cfab_section(text, 5)
    start = body.find("**`~/.cfab/factory/runs/{run_id}/`**")
    entry = body[start:body.find("\n- ", start + 1)] if start >= 0 else ""
    problems = [] if "`run-metrics.json`, " in entry else ["the workspace list lost '`run-metrics.json`, '"]
    return problems + [f"the workspace list lacks {name}" for name in WORKSPACE_FILES if f"`{name}`" not in entry]


def writers_sentence_problems(text: str) -> list:
    body = " ".join(cfab_section(text, 5).split())
    paragraph = body.split("**cfab-ui is view-only for the factory.**", 1)[-1]
    return [] if paragraph.split("---", 1)[0].strip().endswith(WRITERS_SENTENCE) else [
        "the view-only paragraph does not end with the writers sentence"]


def planner_section(text: str) -> str:
    return section(text, "### Mark Feature as Executed") or ""


def planner_refusal_problems(text: str) -> list:
    return pattern_problems(planner_section(text), (
        PLANNER_REFUSAL,
        r"`backlog-handoff\.md`[^.]*handled like any other planner request",
    ))


def findings_schema_problems(text: str) -> list:
    rows = {prefix: table_row(text, prefix) for prefix in ("| `stage` |", "| `round` | int |", "| `routed_from` |")}
    problems = [f"{prefix} does not name testing" for prefix in ("| `stage` |", "| `routed_from` |")
                if "`testing`" not in rows[prefix]]
    if "`1`–`3`" not in rows["| `round` | int |"]:
        problems.append("the round row does not give 1 to 3")
    testing_rows = [line for line in text.split("\n") if line.startswith("| `testing` | object")]
    if len(testing_rows) != 2:
        problems.append(f"{len(testing_rows)} testing object rows, not the top-level and per-item ones")
    return problems + phrase_problems(text, ("`fixed-in-testing`",))


class DocsGuards(unittest.TestCase):
    def setUp(self):
        self.cfab = load(self, CFAB_SKILL_DOC)
        self.planner = load(self, PLANNER_SKILL_DOC)

    def test_R31_T1_fr49_cfab_skill_has_the_record_sign_off_row(self):
        self.assertEqual(sign_off_row_problems(self.cfab), [])

    def test_R31_T2_fr28_mark_executed_row_documents_the_gate_and_keeps_dev_frd(self):
        self.assertEqual(mark_executed_gate_problems(self.cfab), [])

    def test_R31_T3_fr27_record_factory_run_row_documents_the_verdict_gate(self):
        self.assertEqual(record_run_gate_problems(self.cfab), [])

    def test_R31_T4_fr49_knowledge_verbs_have_the_testconfig_set_row(self):
        self.assertEqual(testconfig_row_problems(self.cfab), [])

    def test_R31_T5_fr8_section_2_documents_show_test_config(self):
        self.assertEqual(show_test_config_problems(self.cfab), [])

    def test_R31_T6_fr49_section_5_documents_bundle_mirror_sign_off_and_cleanup(self):
        self.assertEqual(section_5_doc_problems(self.cfab), [])

    def test_R31_T7_fr49_report_artifacts_sentence_stays_verbatim(self):
        self.assertEqual(report_artifacts_problems(self.cfab), [])
        guard = unittest.TestLoader().loadTestsFromName(
            "test_factory_templates.OrchestratorSkillGuards.test_R19_T15_fr44_record_factory_run_mirror_list_is_unchanged")
        result = unittest.TestResult()
        guard.run(result)
        self.assertEqual((result.testsRun, result.failures, result.errors), (1, [], []))

    def test_R31_T8_fr49_workspace_list_keeps_its_anchor_and_gains_the_new_files(self):
        self.assertEqual(workspace_list_problems(self.cfab), [])
        guard = unittest.TestLoader().loadTestsFromName(
            "test_view_only_docs.CfabSkillGuards.test_R8_T9_fr8_section_5_guard_tolerates_findings_json_in_the_file_list")
        result = unittest.TestResult()
        guard.run(result)
        self.assertEqual((result.testsRun, result.failures, result.errors), (1, [], []))

    def test_R31_T9_fr49_view_only_paragraph_ends_with_the_writers_sentence(self):
        from test_view_only_docs import VIEW_ONLY_PARAGRAPH, collapse, section_5
        self.assertTrue(VIEW_ONLY_PARAGRAPH.endswith(WRITERS_SENTENCE))
        self.assertIn(collapse(VIEW_ONLY_PARAGRAPH), collapse(section_5(self.cfab)))
        self.assertEqual(writers_sentence_problems(self.cfab), [])

    def test_R31_T10_fr49_planner_explains_the_refusal_and_handles_the_hand_off(self):
        self.assertEqual(planner_refusal_problems(self.planner), [])

    def test_R31_T11_fr28_planner_flow_still_accepts_dev_frd(self):
        from test_view_only_docs import lines_between
        flow = lines_between(self.planner, "Mark feature X as executed", "cfab mark-executed {epic} {feature}")
        self.assertIn("dev_frd", flow)

    def test_R31_T12_fr49_findings_schema_covers_the_testing_stage(self):
        self.assertEqual(findings_schema_problems(load(self, TEMPLATES_DIR / "findings-schema.md")), [])

    def test_R31_T13_fr6_docs_never_use_the_old_token_phrase(self):
        for path in (CFAB_SKILL_DOC, PLANNER_SKILL_DOC) + SCHEMA_DOCS:
            with self.subTest(doc=path.name):
                self.assertEqual(required_token_checks(load(self, path)), [])
        self.assertIn("base token", table_row(self.cfab, "| `testconfig set"))

    def test_R31_T14_fr49_each_doc_guard_fails_on_a_broken_copy(self):
        no_row = self.cfab.replace(table_row(self.cfab, "| `record-sign-off") + "\n", "")
        self.assertEqual(sign_off_row_problems(no_row), ["no record-sign-off row in the planning verbs"])
        planted = self.cfab.replace("report artifacts (", "report artifacts (`findings.json`, ")
        self.assertNotEqual(report_artifacts_problems(planted), [])
        reverted = self.cfab.replace("eight sub-agents", "five sub-agents")
        self.assertIn("missing 'its eight sub-agents'", section_5_doc_problems(reverted))
        flow = planner_section(self.planner)
        sentence = next(line for line in flow.split("\n") if re.search(PLANNER_REFUSAL, line, re.I))
        self.assertNotEqual(planner_refusal_problems(self.planner.replace(sentence, "")), [])


CFAB = Path(__file__).resolve().parents[3]
CLI_ROOT = CFAB / "cfab/cfab-cli"
BOOKKEEPING_DIR = TEMPLATES_DIR / "factory_bookkeeping"
BOOKKEEPING_TESTS_DIR = TEMPLATES_DIR / "tests"
DEPLOY_TESTS_DIR = Path(__file__).resolve().parent
REVIEW_SKILL_DOC = SKILLS / "cfab-review/SKILL.md"
CHANGED_PYTHON_FILES = (
    *(CLI_ROOT / "cfab_cli" / name for name in (
        "cli.py", "engine/executed.py", "engine/run_mirror.py", "engine/transaction.py",
        "verbs/knowledge/testconfig.py", "verbs/planning/executed.py", "verbs/planning/__init__.py",
        "verbs/planning/record_run.py", "verbs/planning/sign_off.py", "verbs/run.py", "views/context_views/cmd.py",
        "views/show_views/cmd.py", "views/test_config.py",
    )),
    *(CLI_ROOT / "tests" / name for name in (
        "test_executed_gate.py", "test_pipeline_compatibility.py", "test_r5_run_wrappers.py", "test_r9_testconfig.py",
        "test_read_runs.py", "test_record_factory_run_labels.py", "test_record_sign_off.py",
        "test_run_cleanup_gate.py", "test_run_mirror.py", "test_test_config_read.py", "test_testconfig_validation.py",
    )),
    *(BOOKKEEPING_DIR / name for name in (
        "artifacts.py", "e2e.py", "findings.py", "__main__.py", "metrics.py", "models.py", "outcomes.py", "passes.py",
        "paths.py", "phases.py", "scrub.py", "state.py", "testing.py", "usage_adapters/agy.py",
        "usage_adapters/claude_code.py", "usage.py",
    )),
    *(BOOKKEEPING_TESTS_DIR / name for name in (
        "conftest.py", "test_bootstrap_labels.py", "test_contract_lock.py", "test_e2e_lock.py", "test_finalize.py",
        "test_invariants.py", "test_models.py", "test_outcomes.py", "test_pass_plan.py",
        "test_r6_worktree_lifecycle.py", "test_replay_results.py", "test_run_state_artifacts.py",
        "test_run_state_design_rules.py", "test_scrub.py", "test_testing_files.py", "test_testing_findings.py",
        "test_testing_pause.py", "test_test_results.py", "test_tracks.py", "test_usage.py",
        "test_usage_adapter_agy.py", "test_usage_roles.py",
    )),
    *(DEPLOY_TESTS_DIR / name for name in (
        "test_agy_deploy.py", "test_closed_loop_guards.py", "test_codex_deploy.py", "test_factory_templates.py",
        "test_replay_guards.py", "test_view_only_docs.py",
    )),
)
# This feature changes no shell file; the list exists so a later shell change has a place to be named.
CHANGED_SHELL_FILES = ()
CHANGED_MARKDOWN_FILES = (
    AGENTS / "factory-fixer.md", AGENTS / "factory-tester.md",
    *(SKILLS / name / "SKILL.md" for name in ("cfab-factory", "cfab-planner", "cfab-review", "cfab")),
    CFAB / "cfab/deploy/codex/factory.md", CFAB / "cfab/deploy/codex/review.md",
    CFAB / "cfab/deploy/agy/factory.md", CFAB / "cfab/deploy/agy/runtime.md",
    *SCHEMA_DOCS,
    *(PROMPTS / name for name in (
        "case-agent.md", "fixer.md", "plan-checker.md", "qc.md", "test-checker.md", "tester.md", "triage.md",
    )),
)
NEW_MODULES = (
    "cfab_cli/views/test_config.py", "cfab_cli/engine/run_mirror.py", "cfab_cli/verbs/planning/sign_off.py",
    "factory_bookkeeping/e2e.py", "factory_bookkeeping/testing.py", "factory_bookkeeping/outcomes.py",
    "factory_bookkeeping/passes.py", "factory_bookkeeping/scrub.py",
)
NEW_TEST_FILES = (
    "test_test_config_read.py", "test_testconfig_validation.py", "test_executed_gate.py", "test_record_sign_off.py",
    "test_run_cleanup_gate.py", "test_run_mirror.py", "test_e2e_lock.py", "test_tracks.py", "test_testing_files.py",
    "test_testing_pause.py", "test_test_results.py", "test_testing_findings.py", "test_finalize.py",
    "test_outcomes.py", "test_closed_loop_guards.py", "test_pass_plan.py", "test_replay_results.py", "test_scrub.py",
    "test_replay_guards.py",
)
F1_PHASES = ["initialized", "executing", "qc", "triaging", "complete"]
RUN_STATUSES = {"running", "completed", "failed", "cancelled"}
RUN_STATE_WRITERS = {"write_run_state", "update_run_state", "finalize_run_state", "_write_terminal_state"}
REUSED_HELPERS = {
    "test_design_rules": {"python_comment_ids", "shell_comment_ids", "required_token_checks", "record_run_problems"},
    "test_factory_templates": {"denied_words"},
}
CLOCK_ONLY = re.compile(r"budget|wall-time|wall-clock|minutes remain|spending cap", re.IGNORECASE)
F1_ENTRY_KEY_TEST = "tests/test_record_factory_run.py::TestHappyPath::test_mirrors_written_and_entry_shape"


def module_literal(path: Path, name: str):
    for node in ast.parse(path.read_text(encoding="utf-8")).body:
        target = node.targets[0] if isinstance(node, ast.Assign) and len(node.targets) == 1 else getattr(node, "target", None)
        if isinstance(target, ast.Name) and target.id == name:
            return ast.literal_eval(node.value)
    return None


def _status_constants(node) -> set:
    if isinstance(node, ast.Dict):
        return {value.value for key, value in zip(node.keys, node.values)
                if isinstance(key, ast.Constant) and key.value == "status" and isinstance(value, ast.Constant)}
    if isinstance(node, ast.Call):
        return {keyword.value.value for keyword in node.keywords
                if keyword.arg == "status" and isinstance(keyword.value, ast.Constant)}
    return set()


def written_run_statuses(source: str) -> set:
    found = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Call):
            name = node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", "")
            if name in RUN_STATE_WRITERS:
                found |= _status_constants(node)
        elif isinstance(node, ast.Assign) and any(
                isinstance(target, ast.Name) and target.id in ("overrides", "fallback") for target in node.targets):
            found |= _status_constants(node.value)
    return found


def phases_problems(phases) -> list:
    if not isinstance(phases, list) or "testing" not in phases:
        return [f"PHASES lacks testing: {phases}"]
    problems = [] if [phase for phase in phases if phase != "testing"] == F1_PHASES else [f"PHASES changed: {phases}"]
    index = phases.index("testing")
    if index + 1 >= len(phases) or phases[index + 1] != "complete":
        problems.append("testing does not sit immediately before complete")
    return problems


def copied_helpers(source: str) -> list:
    reused = set().union(*REUSED_HELPERS.values())
    return sorted(node.name for node in ast.walk(ast.parse(source))
                  if isinstance(node, ast.FunctionDef) and node.name in reused)


def helper_import_problems(source: str) -> list:
    imported = {}
    for node in ast.parse(source).body:
        if isinstance(node, ast.ImportFrom):
            imported.setdefault(node.module, set()).update(alias.name for alias in node.names)
    return [f"{name} is not imported from {module}" for module, names in REUSED_HELPERS.items()
            for name in sorted(names) if name not in imported.get(module, set())]


def clock_wording_problems(name: str, text: str) -> list:
    problems = sorted({match.group(0).lower() for match in CLOCK_ONLY.finditer(text)})
    if name == "tester.md":
        return problems + clock_limits(without_timeout_rows(text))
    return problems + clock_limits(text)


def cli_env(home: Path) -> dict:
    # A temporary HOME hides the user site-packages, so their base is passed on explicitly.
    runtime = home / "xdg-runtime"
    runtime.mkdir(mode=0o700, exist_ok=True)
    kept = {name: value for name, value in os.environ.items()
            if name not in ("CFAB_SESSION_ID", "CFAB_SESSIONS") and not name.startswith(("CLAUDE", "ANTIGRAVITY"))}
    return {**kept, "CFAB_DIR": str(home / "store"), "HOME": str(home), "XDG_CONFIG_HOME": str(home / "xdg"),
            "XDG_DATA_HOME": str(home / "xdg-data"), "XDG_STATE_HOME": str(home / "xdg-state"),
            "XDG_RUNTIME_DIR": str(runtime), "CFAB_SESSIONS_RECORD": "off",
            "PYTHONUSERBASE": site.getuserbase(), "PYTHONPATH": str(CLI_ROOT)}


def run_cli(home: Path, *args: str) -> tuple:
    proc = subprocess.run([sys.executable, "-c", "from cfab_cli.cli import cli; cli()", *args],
                          env=cli_env(home), cwd=home, capture_output=True, text=True, timeout=300)
    return proc.returncode, json.loads(proc.stdout)


def seven_key_config(**overrides) -> dict:
    config = {key: {"enabled": False, "instructions": ""} for key in CHECK_KEYS}
    config.update(overrides)
    return config


def base_token_option_required(source: str) -> bool:
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Call) and getattr(node.func, "attr", "") == "option" and any(
                isinstance(arg, ast.Constant) and arg.value == "--base-token" for arg in node.args):
            return any(keyword.arg == "required" and getattr(keyword.value, "value", False) for keyword in node.keywords)
    raise AssertionError("no --base-token option")


class DesignRuleClosingGuards(unittest.TestCase):
    def test_R33_T1_fr51_run_status_vocabulary_unchanged(self):
        self.assertEqual(module_literal(BOOKKEEPING_DIR / "state.py", "TERMINAL_STATUSES"),
                         {"completed", "failed", "cancelled"})
        written = set().union(*(written_run_statuses(path.read_text(encoding="utf-8"))
                                for path in BOOKKEEPING_DIR.rglob("*.py")))
        self.assertLessEqual(written, RUN_STATUSES)
        self.assertLessEqual({"running", "completed", "failed", "cancelled"}, written)
        planted = (BOOKKEEPING_DIR / "testing.py").read_text(encoding="utf-8") + (
            '\n\ndef _pause_run(run_id):\n    state.update_run_state(run_id, status="paused")\n')
        self.assertIn("paused", written_run_statuses(planted))

    def test_R33_T2_fr51_phases_differ_from_f1_only_by_testing(self):
        self.assertEqual(phases_problems(module_literal(BOOKKEEPING_DIR / "phases.py", "PHASES")), [])
        self.assertNotEqual(phases_problems(F1_PHASES + ["testing"]), [])
        self.assertNotEqual(phases_problems(["initialized", "executing", "qc", "triaging", "testing", "review",
                                             "complete"]), [])

    def test_R33_T3_fr51_verdict_sets_and_report_filenames_unchanged(self):
        self.assertEqual(record_run_problems(RECORD_RUN.read_text(encoding="utf-8")), [])

    def test_R33_T4_fr51_no_changed_file_carries_the_token_phrase(self):
        for path in CHANGED_PYTHON_FILES + CHANGED_SHELL_FILES + CHANGED_MARKDOWN_FILES:
            with self.subTest(path=str(path.relative_to(CFAB))):
                self.assertEqual(required_token_checks(path.read_text(encoding="utf-8")), [])

    def test_R33_T5_fr51_base_token_stays_optional(self):
        self.assertFalse(base_token_option_required(
            (CLI_ROOT / "cfab_cli/verbs/knowledge/testconfig.py").read_text(encoding="utf-8")))
        with tempfile.TemporaryDirectory() as temp:
            home = Path(temp)
            (home / "store/knowledge/projects/proj").mkdir(parents=True)
            (home / "config.json").write_text(json.dumps(seven_key_config()))
            for _ in range(2):
                code, envelope = run_cli(home, "testconfig", "set", "proj", "--config-file", str(home / "config.json"))
                self.assertEqual((code, envelope["ok"]), (0, True), envelope)

    def test_R33_T6_fr51_the_seven_check_keys_are_still_required(self):
        self.assertEqual(module_literal(CLI_ROOT / "cfab_cli/views/test_config.py", "CHECK_KEYS"), CHECK_KEYS)
        with tempfile.TemporaryDirectory() as temp:
            home = Path(temp)
            (home / "store/knowledge/projects/proj").mkdir(parents=True)
            for key in CHECK_KEYS:
                config = seven_key_config()
                del config[key]
                (home / "config.json").write_text(json.dumps(config))
                code, envelope = run_cli(home, "testconfig", "set", "proj", "--config-file", str(home / "config.json"))
                with self.subTest(missing=key):
                    self.assertEqual((code, envelope["error"]["code"], envelope["error"]["details"]["key"]),
                                     (1, "PRECONDITION_ERROR", key))

    def test_R33_T7_fr51_factory_runs_entry_only_gains_fields(self):
        with tempfile.TemporaryDirectory() as temp:
            proc = subprocess.run(
                [sys.executable, "-m", "pytest", F1_ENTRY_KEY_TEST, "-q", "-p", "no:cacheprovider"],
                env=cli_env(Path(temp)), cwd=CLI_ROOT, capture_output=True, text=True, timeout=600)
        self.assertEqual(proc.returncode, 0, proc.stdout[-2000:])
        self.assertIn("1 passed", proc.stdout)

    def test_R33_T8_ac33_no_requirement_id_in_a_changed_comment_or_docstring(self):
        for path in CHANGED_PYTHON_FILES:
            with self.subTest(path=str(path.relative_to(CFAB))):
                self.assertEqual(python_comment_ids(path.read_text(encoding="utf-8")), [])
        for path in CHANGED_SHELL_FILES:
            with self.subTest(path=str(path.relative_to(CFAB))):
                self.assertEqual(shell_comment_ids(path.read_text(encoding="utf-8")), [])

    def test_R33_T9_ac33_comment_guard_list_covers_every_new_module_and_test(self):
        listed = [path.as_posix() for path in CHANGED_PYTHON_FILES]
        for name in NEW_MODULES + NEW_TEST_FILES:
            with self.subTest(name=name):
                self.assertTrue(any(path.endswith("/" + name) for path in listed))
        for path in CHANGED_PYTHON_FILES + CHANGED_SHELL_FILES + CHANGED_MARKDOWN_FILES:
            self.assertTrue(path.is_file(), path)

    def test_R33_T10_ac31_guard_helpers_are_imported_not_copied(self):
        source = Path(__file__).read_text(encoding="utf-8")
        self.assertEqual(copied_helpers(source), [])
        self.assertEqual(helper_import_problems(source), [])
        copied = source + "\n\ndef denied_words(text):\n    return []\n"
        self.assertEqual(copied_helpers(copied), ["denied_words"])

    def test_R33_T11_ac66_no_clock_limit_or_budget_in_new_text(self):
        for path in (TESTER, FIXER, TEST_CHECKER, CASE_AGENT, TESTER_AGENT, FIXER_AGENT):
            with self.subTest(path=path.name):
                self.assertEqual(clock_wording_problems(path.name, load(self, path)), [])
        self.assertEqual(testing_clock_problems(load(self, FACTORY_SKILL)), [])
        review = load(self, REVIEW_SKILL_DOC)
        self.assertEqual(clock_wording_problems("review", review_part(review, RERUN_HEADING)
                                                + review_part(review, FINISH_HEADING)), [])

    def test_R33_T12_ac31_new_prompts_and_agents_are_vendor_neutral(self):
        for path in (TESTER, FIXER, TEST_CHECKER, CASE_AGENT, TESTER_AGENT, FIXER_AGENT):
            with self.subTest(path=path.name):
                self.assertEqual(denied_words(load(self, path)), [])

    def test_R33_T13_ac33_comment_id_guard_fails_on_a_broken_copy(self):
        testing_source = (BOOKKEEPING_DIR / "testing.py").read_text(encoding="utf-8") + "\n# implements FR-12\n"
        self.assertEqual(len(python_comment_ids(testing_source)), 1)
        shell = (CFAB / "cfab/deploy/deploy-cfab-agents.sh").read_text(encoding="utf-8")
        self.assertEqual(shell_comment_ids(shell), [])
        self.assertEqual(len(shell_comment_ids(shell + "\n# see AC-31\n")), 1)

    def test_R33_T14_ac66_clock_guard_fails_on_a_broken_copy(self):
        self.assertIn("90 minutes", clock_wording_problems("fixer.md", load(self, FIXER) + "\nstop after 90 minutes\n"))
        skill = load(self, FACTORY_SKILL)
        step = testing_step(skill)
        self.assertIn("budget", testing_clock_problems(skill.replace(step, step + "\nThe phase has a $20 budget.\n")))

    def test_R33_T15_ac31_f1_design_rule_guards_still_pass(self):
        result = unittest.TestResult()
        unittest.TestLoader().loadTestsFromModule(test_design_rules).run(result)
        self.assertGreater(result.testsRun, 0)
        self.assertEqual([str(test) for test, _ in result.failures + result.errors], [])


class SharedGuardHelpers(unittest.TestCase):
    def test_fr51_clock_guard_bites_on_minutes_and_spares_ordinary_words(self):
        self.assertEqual(clock_limits("stop after 45 minutes"), ["45 minutes"])
        self.assertEqual(clock_limits("a 90-minute limit"), ["90-minute"])
        self.assertEqual(clock_limits("case M-1 minimal steps, a ten-minute call"), [])


if __name__ == "__main__":
    unittest.main()
