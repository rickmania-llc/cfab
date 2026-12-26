"""Guards over the prompts, agents and skills that let a testing pass replay specs and drive cases at once.

Each guard is a function over text that returns what it found wrong, so the
same function is also shown to fail on a deliberately broken copy.

Run: python3 -m unittest discover -s cfab/deploy/tests -p 'test_replay_guards.py'
"""

import ast
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "cfab" / "templates" / "factory"))

from factory_bookkeeping import e2e  # noqa: E402
from test_design_rules import python_comment_ids  # noqa: E402
from test_closed_loop_guards import (  # noqa: E402
    BOOKKEEPING_DIR, BOOKKEEPING_TESTS_DIR, CASE_AGENT, CHANGED_MARKDOWN_FILES, CHANGED_PYTHON_FILES, CFAB,
    NEW_MODULES, NEW_TEST_FILES, RESUME_START, REVIEW_SKILL, agent_count_problems, clock_wording_problems,
    PLAN_CHECKER, TEST_CHECKER, TESTER, TESTER_AGENT, checker_brief_use_problems, clock_limits,
    codex_refused, codex_span_problems, flat, heading_pattern_problems, heading_problems, json_block_problems, load,
    pattern_problems, phrase_problems, rerun_mode_problems, rerun_section, tester_checker_problems,
    tester_tool_problems, timeout_table_problems, triage_allowance_problems, triage_revision_step, use_section,
    without_timeout_rows,
)
from test_factory_templates import (  # noqa: E402
    FACTORY_SKILL, PROMPTS, denied_words, dispatch_block, fenced_block_after, section, section_outside_fences, skill_step,
)

TRIAGE = PROMPTS / "triage.md"
QC = PROMPTS / "qc.md"
CASE_AGENT_PATH = "~/.cfab/templates/factory/prompt_templates/case-agent.md"
REPLAY_VARIABLES = ("CFAB_REPLAY_EVIDENCE", "CFAB_REPLAY_PREFIX", "CFAB_REPLAY_NAMES", "CFAB_REPLAY_OUTPUT")
ISOLATION_BULLET = "- **Isolation:**"
SHARED_CONDITIONS = (
    r"only reads, or it creates and changes only records it names itself",
    r"changes no setting, role, licence, service, server state or shared device",
    r"does not rely on state the product keeps per user while other cases sign in as the same user",
    r"expected result does not change when other cases add or remove their own records",
    r"needs nothing another case creates, changes or removes, and no other case needs what it leaves behind",
)


def without(text: str, pattern: str) -> str:
    """The text with a phrase cut out, however it is wrapped; fails when the phrase was not there."""
    broken, count = re.subn(pattern.replace(" ", r"\s+"), "", text, flags=re.IGNORECASE)
    if not count:
        raise AssertionError(f"nothing to remove for {pattern!r}")
    return broken


def case_format(triage: str) -> str:
    return fenced_block_after(triage, "## e2e.md Format") or ""


def isolation_bullet_problems(triage: str) -> list:
    bullets = re.findall(r"^- \*\*([^*]+):\*\*", case_format(triage).split("### Test Case", 1)[-1], re.MULTILINE)
    if bullets.count("Isolation") != 1:
        return [f"the case format has {bullets.count('Isolation')} Isolation bullets, not one"]
    if bullets[bullets.index("Isolation") - 1] != "Destructive" or bullets[bullets.index("Isolation") + 1] != "Steps":
        return ["the Isolation bullet is not between Destructive and Steps"]
    return []


def every_case_marked_problems(triage: str) -> list:
    prose = triage.split(case_format(triage), 1)[-1]
    problems = pattern_problems(prose, (r"every case carries `Isolation`",))
    optional = re.search(r"The [^.]*? bullets are optional", flat(prose))
    if not optional or "Isolation" in optional.group(0):
        problems.append("the list of optional bullets is missing or names Isolation")
    return problems


def template_isolation(triage: str, filled: str | None = None) -> str:
    """What the lock's own parser reads from the format's Isolation line, as printed or filled in."""
    line = next((line for line in case_format(triage).split("\n") if line.startswith(ISOLATION_BULLET)), "")
    line = line if filled is None else f"{ISOLATION_BULLET} {filled}"
    plan = f"### Test Case M-1: One\n\n- **Priority:** P0\n{line}\n- **Steps:**\n  1. Go.\n- **Expected Result:** Shown.\n"
    return e2e.parse_cases(plan)[0]["isolation"] if line else "no Isolation line"


def shared_condition_problems(triage: str) -> list:
    return pattern_problems(triage_revision_step(triage), SHARED_CONDITIONS)


def only_one_problems(triage: str) -> list:
    return pattern_problems(triage_revision_step(triage), (
        r"nothing the environment has only one of, such as", r"single app window", r"phone or emulator", r"fixed port",
        r"a second browser session is fine"))


def exclusive_rule_problems(triage: str) -> list:
    return pattern_problems(triage_revision_step(triage), (
        r"when in doubt, it is `exclusive`", r"`e2e` instructions call exclusive is `exclusive`"))


def allowance_problems(triage: str) -> list:
    problems = triage_allowance_problems(triage)
    return problems + (["still says one other edit"] if "one other edit" in flat(triage) else [])


def criterion(checker: str, name: str) -> str:
    match = re.search(rf"^\d\. \*\*{name}\.\*\*[\s\S]*?(?=^\d\. \*\*|^Score each)", checker, re.MULTILINE)
    return match.group(0) if match else ""


def wrong_shared_problems(checker: str) -> list:
    return pattern_problems(criterion(checker, "Safety"), (
        r"marked `shared` that breaks one of these rules, or that the instructions call exclusive[^.]*is a must-fix",))


def missing_mark_problems(checker: str) -> list:
    return pattern_problems(criterion(checker, "Safety"), (r"a case with no `Isolation` bullet[^.]*is a must-fix",))


def needless_exclusive_problems(checker: str) -> list:
    return pattern_problems(criterion(checker, "Economy"), (
        r"a case marked `exclusive` that meets all five rules is a should-fix",))


def mark_severity_problems(checker: str) -> list:
    """The answer format gives the marks the same severities as the criteria do."""
    answer = section_outside_fences(checker, "## Your answer") or ""
    problems = pattern_problems(answer, (
        r"`must-fix` for [^.;]*a wrong `shared` mark, a missing `Isolation` bullet",
        r"`should-fix` for [^.]*a needless `exclusive` mark"))
    return problems + (["any wrong mark is a must-fix"] if "wrong or missing `Isolation` mark" in flat(answer) else [])


def both_orders_problems(checker: str) -> list:
    return pattern_problems(criterion(checker, "Followability"), (
        r"Walk the plan in order, as a tester would",
        r"cleanup or restore that undoes another case's setup[^.]*is a must-fix",
        r"all `shared` cases first, then the `exclusive` ones, each in priority order",
        r"a precondition that fails in either order is a must-fix"))


class IsolationGuards(unittest.TestCase):
    def setUp(self):
        self.triage = load(self, TRIAGE)
        self.qc = load(self, QC)
        self.checker = load(self, PLAN_CHECKER)

    def test_R8_T1_the_case_format_carries_the_bullet_between_destructive_and_steps(self):
        self.assertEqual(isolation_bullet_problems(self.triage), [])

    def test_R8_T2_every_case_must_carry_it(self):
        self.assertEqual(every_case_marked_problems(self.triage), [])

    def test_R8_T3_the_formats_own_line_is_read_by_the_locks_parser(self):
        self.assertEqual(template_isolation(self.triage), "exclusive")
        self.assertEqual(template_isolation(self.triage, "shared"), "shared")

    def test_R8_T4_step_4_names_the_five_conditions(self):
        self.assertEqual(shared_condition_problems(self.triage), [])

    def test_R8_T5_step_4_names_what_the_environment_has_only_one_of(self):
        self.assertEqual(only_one_problems(self.triage), [])

    def test_R8_T6_doubt_and_the_projects_own_list_are_exclusive(self):
        self.assertEqual(exclusive_rule_problems(self.triage), [])

    def test_R8_T7_a_carried_over_case_allows_exactly_two_edits(self):
        self.assertEqual(allowance_problems(self.triage), [])

    def test_R8_T8_a_wrong_shared_mark_is_a_must_fix(self):
        self.assertEqual(wrong_shared_problems(self.checker), [])

    def test_R8_T9_a_missing_mark_is_a_must_fix(self):
        self.assertEqual(missing_mark_problems(self.checker), [])

    def test_R8_T10_a_needless_exclusive_mark_is_a_should_fix(self):
        self.assertEqual(needless_exclusive_problems(self.checker), [])

    def test_fr2_the_answer_format_keeps_the_marks_severities(self):
        self.assertEqual(mark_severity_problems(self.checker), [])
        self.assertNotEqual(mark_severity_problems(
            self.checker.replace("a wrong `shared` mark", "a wrong or missing `Isolation` mark")), [])
        self.assertNotEqual(mark_severity_problems(without(self.checker, r"a needless `exclusive` mark")), [])

    def test_R8_T11_the_plan_is_walked_in_both_orders(self):
        self.assertEqual(both_orders_problems(self.checker), [])

    def test_R8_T12_the_qc_plan_does_not_carry_the_mark(self):
        self.assertIsNotNone(section(self.qc, "## 7. Manual Test Plan"))
        self.assertNotIn("**Isolation", self.qc)

    def test_R8_T13_the_pinned_spans_and_the_case_heading_do_not_move(self):
        self.assertEqual(codex_span_problems(self.qc, self.triage), [])
        self.assertEqual(heading_pattern_problems(self.qc, self.triage), [])

    def test_R8_T14_each_triage_guard_fails_on_a_broken_copy(self):
        self.assertNotEqual(isolation_bullet_problems(without(self.triage, r"- \*\*Isolation:\*\* [^\n]*")), [])
        self.assertNotEqual(every_case_marked_problems(without(self.triage, r"every case carries `Isolation`")), [])
        for condition in SHARED_CONDITIONS:
            self.assertEqual(shared_condition_problems(without(self.triage, condition)),
                             [f"no match for {condition!r}"])
        self.assertNotEqual(only_one_problems(without(self.triage, r"nothing the environment has only one of")), [])
        self.assertNotEqual(only_one_problems(without(self.triage, r"such as")), [])
        self.assertNotEqual(exclusive_rule_problems(without(self.triage, r"when in doubt, it is `exclusive`")), [])
        self.assertNotEqual(exclusive_rule_problems(without(self.triage, r"`e2e` instructions call exclusive")), [])
        self.assertNotEqual(allowance_problems(without(self.triage, r"two other edits")), [])

    def test_R8_T15_each_plan_checker_guard_fails_on_a_broken_copy(self):
        self.assertNotEqual(wrong_shared_problems(without(self.checker, r"marked `shared`")), [])
        self.assertNotEqual(missing_mark_problems(without(self.checker, r"with no `Isolation` bullet")), [])
        self.assertNotEqual(needless_exclusive_problems(without(self.checker, r"marked `exclusive`")), [])
        self.assertNotEqual(both_orders_problems(without(self.checker, r"all `shared` cases first")), [])


def spec_verdict_problems(text: str) -> list:
    return phrase_problems(use_section(text, "spec"), ("`confirmed`", "`rejected`"))


def spec_sorting_problems(text: str) -> list:
    return pattern_problems(use_section(text, "spec"), (
        r"list every expected result of the case", r"`asserted`[^.;]*\bline\b", r"`look`", r"`missing`"))


def spec_rejection_problems(text: str) -> list:
    return pattern_problems(use_section(text, "spec"), (
        r"`rejected`[^.]*expected result is `missing`", r"an assertion cannot fail", r"a writing rule is broken",
        r"put back everything", r"a literal secret or address"))


def spec_hash_problems(text: str) -> list:
    return pattern_problems(use_section(text, "spec"), (r"`sha256sum`", r"hash of the file you read"))


def spec_record_problems(text: str) -> list:
    return pattern_problems(use_section(text, "spec"), (
        r'"use": "spec", "case"', r'"check": \{"verdict", "by", "why", "sha256"\}', r'"look"',
        r'"results": \[\{"expected", "status", "where"\}\]'))


def spec_input_problems(text: str) -> list:
    return pattern_problems(section(text, "## Inputs") or "", (
        r"the spec's path", r"`testing_plan_path`[^.;]*what counts as an error"))


def read_only_problems(text: str) -> list:
    return pattern_problems(section(text, "## What you must not do") or "", (
        r"You are READ-ONLY", r"no commits", r"Do not reach the test environment", r"read a credentials file"))


class SpecUseGuards(unittest.TestCase):
    def setUp(self):
        self.text = load(self, TEST_CHECKER)

    def test_R9_T1_the_brief_has_a_fourth_use(self):
        self.assertEqual(checker_brief_use_problems(self.text), [])

    def test_R9_T2_it_returns_confirmed_or_rejected(self):
        self.assertEqual(spec_verdict_problems(self.text), [])

    def test_R9_T3_it_sorts_every_expected_result(self):
        self.assertEqual(spec_sorting_problems(self.text), [])

    def test_R9_T4_it_names_what_makes_a_spec_rejected(self):
        self.assertEqual(spec_rejection_problems(self.text), [])

    def test_R9_T5_it_hashes_the_file_it_read(self):
        self.assertEqual(spec_hash_problems(self.text), [])

    def test_R9_T6_it_describes_its_record_in_prose(self):
        self.assertEqual(spec_record_problems(self.text), [])
        self.assertNotIn("```", use_section(self.text, "spec"))

    def test_R9_T7_it_names_its_two_extra_inputs(self):
        self.assertEqual(spec_input_problems(self.text), [])

    def test_R9_T8_the_brief_still_ends_with_exactly_one_json_block(self):
        self.assertEqual(json_block_problems(self.text), [])

    def test_R9_T9_the_checker_stays_read_only(self):
        self.assertEqual(read_only_problems(self.text), [])

    def test_R9_T10_the_brief_keeps_to_the_wording_rules(self):
        self.assertEqual([denied_words(self.text), clock_limits(self.text), codex_refused(self.text)], [[], [], []])
        self.assertFalse([problem for problem in tester_tool_problems(self.text) if "test tool" in problem])

    def test_R9_T11_each_spec_use_guard_fails_on_a_broken_copy(self):
        no_section = self.text.replace(use_section(self.text, "spec"), "")
        self.assertIn("no spec use section", checker_brief_use_problems(no_section))
        for guard in (spec_verdict_problems, spec_sorting_problems, spec_rejection_problems, spec_hash_problems,
                      spec_record_problems):
            self.assertNotEqual(guard(no_section), [], guard.__name__)
        self.assertNotEqual(spec_sorting_problems(self.text.replace("`missing`", "gone")), [])
        self.assertNotEqual(spec_hash_problems(self.text.replace("sha256sum", "a hash")), [])
        self.assertNotEqual(spec_input_problems(without(self.text, r"the spec's path")), [])
        self.assertNotEqual(spec_input_problems(without(self.text, r"what counts as an error")), [])
        self.assertNotEqual(read_only_problems(without(self.text, r"You are READ-ONLY")), [])
        self.assertNotEqual(read_only_problems(without(self.text, r"read a credentials file")), [])
        self.assertIn("2 fenced json blocks, not exactly one",
                      json_block_problems(self.text + '\n```json\n{"use": "spec"}\n```\n'))


CASE_AGENT_DUTIES = (
    r"drive your one case", r"your own named session", r"close it when you finish",
    r"start every name you create with your name prefix", r"write evidence only under your case's folder",
    r"write the spec when your inputs ask for one", r"end by writing your result file", r"answer with that file's path")
CASE_AGENT_BANS = (
    r"never build or deploy", r"restart a service", r"run an end step", r"\bcommit\b",
    r"a bookkeeping command other than `scrub`", r"classify a failure", r"repair a test", r"return `flaky`",
    r"dispatch an agent", r"read run-state", r"another case's folder")
WRITE_RULE = (
    r"you change no file except your case's evidence, its spec, your result file and your own file in the replay folder",
    r"never product code, `e2e\.md`, the test config or a results file")
STOP_RULES = (
    r"`needs-exclusive` before a step that would break the case's `shared` mark",
    r"`environment` when the environment stops answering")
CASE_AGENT_INPUTS = (
    r"the case id and its text", r"`testing_plan_path`", r"`worktree_path`", r"`factory_dir`", r"`run_id`",
    r"the evidence prefix", r"your label", r"your name prefix", r"whether to write a spec", r"your result file")
SPEC_RULES = {
    "home": (r"`\{factory_dir\}/specs/M-<n>\.<extension>`", r"holds one case", r"creates its own preconditions",
             r"in any order"),
    "asserts": (r"against the real environment", r"never mocks a product response",
                r"asserts every expected result a script can check", r"a screenshot at each expected-result step",
                r"fails on what the instructions count as an error"),
    "literals": (*REPLAY_VARIABLES, r"no address, credential, evidence path or name prefix as a literal"),
    "restores": (r"puts everything back, also when it fails midway", r"`Cleanup`", r"restore in `Destructive`",
                 r"removes what it created"),
    "hiding": (r"no skip, focus or expected-failure marker", r"no assertion sits behind a condition or a swallowed error",
               r"no step waits a fixed time where it could wait for a state"),
    "proof": (r"evidence going to a scratch folder", r"a passing case's spec passes",
              r"a failing case's spec fails at the expected result that failed"),
    "none": (r"human-only", r"outside what the runner reaches", r"preconditions cannot be created by the spec itself",
             r"record the reason"),
}
DELEGATION_RULE = (r"test checkers and (?:the )?case agents ONLY", r"Nothing else may be delegated")
DELETIONS = (
    r"before anything else touches the environment, delete this pass's leftovers",
    r"delete the case's result file before every dispatch",
    r"before you return paused, delete the replay folder and every `CFAB_REPLAY_OUTPUT` folder")
PASS_STEPS = (
    "Call `pass_plan`", "delete this pass's leftovers", "`--replay-failed`", "Drive the `batches`", "`serial` first",
    "then the cases sent back", "Repair, prove and recheck specs", "`human_only`", "Classify every failure, then write")
BATCH_RULES = {
    "dispatch": (r"`case agent a<k> M-<n>`", re.escape(CASE_AGENT_PATH),
                 r"wait for every agent of a batch before the next one"),
    "alone": (r"drive again, alone, every case that came back `fail` and every `needs-exclusive` case",
              r"second result is the one you classify and write"),
    "not repeated": (r"`observed` says it failed beside other cases", r"`parallel\.not_repeated`"),
    "environment": (r"run the reach step again", r"fails twice, return paused at `reach`",
                    r"the batch's unfinished cases run again"),
    "bad file": (r"missing or invalid file gets one fresh dispatch", r"after a second, drive the case yourself"),
}
REPLAY_RULES = {
    "folder": (r"delete and recreate the replay folder", r"`\.gitignore` holding `\*` first",
               r"delete the folder when the replay ends"),
    "invocation": (r"one invocation, one worker, no retries, no traces and no videos",),
    "counts": (r"the runner's report names it", r"it holds at least one test", r"every test in it ran and passed",
               r"none was skipped or marked as an expected failure", r"A report's own \"ok\" is not enough"),
    "log": (r"`T` is a path inside `\$CFAB_REPLAY_OUTPUT`", r"poll only `\$T\.exit`",
            r"never read the log's tail", r"read failure text only through `scrub`",
            r"copy none of it into evidence, observations or answers", r"delete the output folder once read"),
    "reach": (r"every spec fails the same way at its first step, run the reach step before driving anything",
              r"its failure pauses"),
}


CUT_OFF_RULES = (
    r"hit its timeout, was stopped or died with its session", r"before anything else touches the environment, take every",
    r"spec without a result: do its case's `Cleanup` and the restore in `Destructive`",
    r"remove the records whose names start with", r"run the reach step again", r"return paused at `reach`",
    r"the same holds for a proof run")
BROKEN_COPIES = (
    ("parallel_input_problems", r"Absent means 1"),
    ("parallel_input_problems", r"a lower number when the instructions give one"),
    ("one_kind_problems", r"only one kind of work touches the environment at a time"),
    ("one_kind_problems", r"do not touch the environment while a batch runs"),
    ("one_write_problems", r"by you only"),
    ("one_write_problems", r"`outside_cases` included"),
    ("one_write_problems", r"fill `parallel`"),
    ("results_example_problems", r', "not_repeated": \["M-2"\]'),
    ("results_example_problems", r'"method": "manual",'),
    ("replay_expired_problems", r"is not a failed environment step"),
    ("screenshot_check_problems", r"open the screenshots of the cases in `check_screenshots`"),
    ("screenshot_check_problems", r"joins `--replay-failed`"),
    ("after_replay_problems", r"is driven by hand"),
    ("after_replay_problems", r"run the unchanged spec once more, alone"),
    ("after_replay_problems", r"flaky rule"),
    ("spec_repair_problems", r"never into `test_repair`"),
    ("spec_repair_problems", r"only after the last batch"),
    ("rejected_twice_problems", r'"reason": "rejected twice: '),
    ("replay_spec_commit_problems", r"A replay spec is never committed"),
    ("left_running_problems", r"before the first step of any stage"),
    ("left_running_problems", r'echo \$\$ > "\$0\.pid"; '),
    ("left_running_problems", r'pkill -TERM -s "\$S"'),
    ("cut_off_problems", r"when `restore-owed\.txt` exists"),
    ("left_running_problems", r'\[ "\$\(cat "\$D/run\.exit" 2>/dev/null \|\| echo 999\)" -lt 124 \] \|\|'),
    ("left_running_problems", r"when you return paused while it exists"),
    ("cut_off_problems", r"is put back before anything else runs"),
    ("replay_folder_problems", r"without specs, before the first case is driven"),
    ("replay_folder_problems", r"copies its file in"),
    ("case_order_problems", r"the batches, then the cases driven alone"),
    ("replay_evidence_problems", r"a driven case also gets an observation"),
    ("replay_evidence_problems", r"a replayed case needs only the screenshots its spec took"),
    *(("cut_off_problems", rule) for rule in CUT_OFF_RULES),
)


def ordered_problems(text: str, phrases: tuple) -> list:
    """Every phrase is there and each comes after the one before it."""
    flattened, position, problems = flat(text), 0, []
    for phrase in phrases:
        found = flattened.find(phrase, position)
        if found < 0:
            problems.append(f"{phrase!r} is missing or out of order")
        else:
            position = found + len(phrase)
    return problems


def tester_section(text: str, heading: str) -> str:
    return section_outside_fences(text, f"## {heading}") or ""


def spec_rule_problems(brief: str, rules: str) -> list:
    return pattern_problems(tester_section(brief, "Writing the Spec"), SPEC_RULES[rules])


def named_section_problems(brief: str, tester: str) -> list:
    """The sections of tester.md the brief sends its reader to, each of which must be a heading there."""
    listed = re.search(r"these sections of[^:]*tester\.md`:(.*?)\n\n(?!-)", brief, re.DOTALL)
    named = re.findall(r"\*\*([^*]+)\*\*", listed.group(1)) if listed else []
    headings = set(re.findall(r"^## (.+)$", tester, re.MULTILINE))
    needed = ("Credentials and Listed Files", "Cases", "The `node_modules` Hazard")
    return [f"does not name {name}" for name in needed if name not in map(flat, named)] + [
        f"names {flat(name)}, which tester.md does not have" for name in named if flat(name) not in headings]


def json_example(text: str, heading: str) -> dict:
    """The one json block of a section, read as json."""
    blocks = re.findall(r"^```json\n(.*?)^```$", tester_section(text, heading), re.DOTALL | re.MULTILINE)
    return json.loads(blocks[0]) if len(blocks) == 1 else {}


def result_file_problems(brief: str) -> list:
    example = json_example(brief, "Your Result File")
    problems = [f"the result file lacks {key}" for key in ("answer", "why", "outside_cases", "case", "spec")
                if key not in example]
    problems += [f"the result file's case lacks {key}"
                 for key in ("id", "result", "method", "observed", "evidence", "deferred")
                 if key not in (example.get("case") or {})]
    problems += [f"the result file's spec lacks {key}" for key in ("path", "note") if key not in (example.get("spec") or {})]
    return problems + pattern_problems(tester_section(brief, "Your Result File"), (
        r"`answer` is `done`, `needs-exclusive` or `environment`", r"`pass`, `fail` or `deferred`"))


def wording_problems(text: str) -> list:
    tools = [problem for problem in tester_tool_problems(text) if "test tool" in problem]
    return [*denied_words(text), *codex_refused(text), *tools, *heading_problems(text, needs_timeouts=False)]


def delegation_problems(text: str) -> list:
    return pattern_problems(text, DELEGATION_RULE)


def parallel_input_problems(tester: str) -> list:
    return pattern_problems(tester_section(tester, "Inputs"), (
        r"`parallel_cases` — optional; [^.]*\. Absent means 1", r"a lower number when the instructions give one",
        r"1 when your harness cannot run its agents at the same time"))


def pass_order_problems(tester: str) -> list:
    return ordered_problems(tester_section(tester, "The Pass Plan"), PASS_STEPS)


def one_kind_problems(tester: str) -> list:
    return pattern_problems(tester, (
        r"only one kind of work touches the environment at a time: a replay, a batch, or one case driven alone",
        r"do not touch the environment while a batch runs"))


def batch_problems(tester: str, rules: str) -> list:
    return pattern_problems(tester_section(tester, "Parallel Cases"), BATCH_RULES[rules])


def deletion_problems(tester: str) -> list:
    return pattern_problems(tester, DELETIONS)


def one_write_problems(tester: str) -> list:
    return pattern_problems(tester, (
        r"`write_test_results` is called once per stage, by you only", r"merge the case agents' files, `outside_cases` included",
        r"fill `parallel`"))


def results_example_problems(tester: str) -> list:
    example = json_example(tester, "Writing Results")
    problems = [f"parallel lacks {key}" for key in ("max", "not_repeated") if key not in (example.get("parallel") or {})]
    return problems + [f"no case carries {key}" for key in ("method", "spec")
                       if not any(key in case for case in example.get("cases") or [])]


def stage_row_problems(tester: str) -> list:
    rows = {row.split("|")[1].strip(): row for row in tester_section(tester, "Stages").split("\n") if row.startswith("| `")}
    problems = [f"the {name} row does not name replays" for name in ("`round-1` … `round-3`", "`final`")
                if "replay" not in rows.get(name, "")]
    return problems + (["the initial row names replays"] if "replay" in rows.get("`initial`", "replay") else [])


def replay_problems(tester: str, rules: str) -> list:
    return pattern_problems(tester_section(tester, "Replays"), REPLAY_RULES[rules])


def replay_timeout_problems(tester: str) -> list:
    return ["no replay row" if problem == "no timeout row for replay" else problem
            for problem in timeout_table_problems(tester)]


def replay_expired_problems(tester: str) -> list:
    return pattern_problems(tester, (
        r"a replay that hits its timeout is not a failed environment step: the specs without a result count as not passed",))


def cut_off_problems(tester: str) -> list:
    """What an interrupted runner changed is put back, whether it timed out, was stopped or died."""
    return pattern_problems(tester_section(tester, "Replays"), CUT_OFF_RULES) + pattern_problems(
        tester_section(tester, "The Pass Plan"), (r"when `restore-owed\.txt` exists, put back what the runs it names changed",)
    ) + pattern_problems(tester_section(tester, "Environment Step Timeouts"), (
        r"what they changed is put back before anything else runs",))


def shell_block(tester: str, heading: str, marker: str) -> str:
    blocks = re.findall(r"^[ ]*```bash\n(.*?)^[ ]*```$", section(tester, heading) or "", re.DOTALL | re.MULTILINE)
    return next((block for block in blocks if marker in block), "")


def left_running_problems(tester: str) -> list:
    problems = pattern_problems(tester_section(tester, "Environment Steps"), (
        r"before the first step of any stage, stop what an earlier attempt left running",))
    if 'echo $$ > "$0.pid"' not in shell_block(tester, "## Environment Step Timeouts", "nohup setsid"):
        problems.append("the tracked process records no pid")
    if '-lt 124 ] ||' not in shell_block(tester, "## Environment Steps", "restore-owed.txt"):
        problems.append("a run that was cut off is not noted")
    problems += pattern_problems(tester_section(tester, "Environment Steps"), (
        r"when you return paused while it exists, `check` names the runs in it too",))
    if "pkill -TERM -s" not in shell_block(tester, "## Environment Steps", "*.pid"):
        problems.append("nothing stops a recorded process")
    return problems


def replay_folder_problems(tester: str) -> list:
    return pattern_problems(tester_section(tester, "Replays"), (
        r"create it again, without specs, before the first case is driven",
        r"every later run of one spec, a proof run or an unchanged spec run once more, copies its file in"))


def case_order_problems(tester: str) -> list:
    """One order only: the cases section must not contradict the batches-first order of the pass plan."""
    body = tester_section(tester, "Cases")
    return pattern_problems(body, (r"the batches, then the cases driven alone",)) + (
        ["gives a second order"] if re.search(r"P0, then P1", flat(body)) else [])


def replay_evidence_problems(tester: str) -> list:
    return pattern_problems(tester_section(tester, "Cases"), (
        r"a driven case also gets an observation", r"a replayed case needs only the screenshots its spec took"))


def screenshot_check_problems(tester: str) -> list:
    return pattern_problems(tester, (
        r"open the screenshots of the cases in `check_screenshots`",
        r"one that does not show what the case expects joins `--replay-failed`"))


def after_replay_problems(tester: str) -> list:
    return pattern_problems(tester, (
        r"a case whose replay did not count is driven by hand", r"run the unchanged spec once more, alone",
        r"if it passes now[^.]*flaky rule"))


def spec_repair_problems(tester: str) -> list:
    return pattern_problems(tester, (
        r"repaired spec goes to `test checker spec M-<n>`, never into `test_repair`", r"only after the last batch"))


def evidence_folder_problems(tester: str) -> list:
    """Runs the launch block, because whether a home-relative run folder expands depends on the shell's quoting."""
    with tempfile.TemporaryDirectory() as home:
        block = shell_block(tester, "## Replays", "CFAB_REPLAY_EVIDENCE").replace("{factory_dir}", "~/runs/r1")
        script = re.sub(r"<[^>]+>", "p1", block.replace("/tmp/factory-{run_id}/testing", home))
        ran = subprocess.run(["bash", "-c", script + '\nprintf %s "$CFAB_REPLAY_EVIDENCE"'], capture_output=True,
                             text=True, cwd=home, env={"PATH": os.environ["PATH"], "HOME": home}, timeout=30)
        expected = f"{home}/runs/r1/evidence"
        return [] if ran.stdout == expected else [f"the evidence folder is {ran.stdout!r}, not {expected!r}"]


def replay_spec_commit_problems(tester: str) -> list:
    """The brief commits tests but never a replay spec, so no line may call both by the same word."""
    named = [f"calls a committed test a spec: {phrase!r}" for phrase in ("committed spec", "commit — a spec")
             if phrase in flat(tester)]
    return named + pattern_problems(tester_section(tester, "Commits"), (r"a replay spec is never committed",))


def rejected_twice_problems(tester: str) -> list:
    return tester_checker_problems(tester) + phrase_problems(
        tester_section(tester, "Test Checkers"), ('{"path": null, "reason": "rejected twice: ',))


class CaseAgentGuards(unittest.TestCase):
    def setUp(self):
        self.text = load(self, CASE_AGENT)
        self.tester = load(self, TESTER)

    def test_R10_T1_it_lists_what_the_agent_does(self):
        self.assertEqual(pattern_problems(self.text, CASE_AGENT_DUTIES), [])

    def test_R10_T2_it_lists_what_the_agent_never_does(self):
        self.assertEqual(pattern_problems(tester_section(self.text, "What you must not do"), CASE_AGENT_BANS), [])

    def test_R10_T3_it_changes_nothing_but_its_own_four_places(self):
        self.assertEqual(pattern_problems(self.text, WRITE_RULE), [])

    def test_R10_T4_it_stops_on_two_conditions(self):
        self.assertEqual(pattern_problems(self.text, STOP_RULES), [])

    def test_R10_T5_the_sections_it_points_at_exist(self):
        self.assertEqual(named_section_problems(self.text, self.tester), [])

    def test_R10_T6_it_gives_the_result_files_shape(self):
        self.assertEqual(result_file_problems(self.text), [])

    def test_R10_T7_it_lists_its_inputs(self):
        self.assertEqual(pattern_problems(tester_section(self.text, "Inputs"), CASE_AGENT_INPUTS), [])

    def test_R10_T8_a_spec_has_a_home_and_holds_one_case(self):
        self.assertEqual(spec_rule_problems(self.text, "home"), [])

    def test_R10_T9_what_a_spec_must_assert(self):
        self.assertEqual(spec_rule_problems(self.text, "asserts"), [])

    def test_R10_T10_the_four_variables_and_no_literals(self):
        self.assertEqual(spec_rule_problems(self.text, "literals"), [])

    def test_R10_T11_a_spec_puts_everything_back(self):
        self.assertEqual(spec_rule_problems(self.text, "restores"), [])

    def test_R10_T12_nothing_may_hide_a_failure(self):
        self.assertEqual(spec_rule_problems(self.text, "hiding"), [])

    def test_R10_T13_a_spec_is_proved_once(self):
        self.assertEqual(spec_rule_problems(self.text, "proof"), [])

    def test_R10_T14_when_a_case_has_no_spec(self):
        self.assertEqual(spec_rule_problems(self.text, "none"), [])

    def test_R10_T15_the_spec_rules_live_in_one_place(self):
        self.assertEqual(pattern_problems(self.tester, (r"\*\*Writing the Spec\*\* section of `\S*case-agent\.md`",)), [])
        self.assertNotRegex(flat(self.tester), r"skip, focus")

    def test_R10_T16_it_is_neutral(self):
        self.assertEqual(wording_problems(self.text), [])
        self.assertEqual(clock_limits(self.text), [])

    def test_R10_T45_each_case_agent_guard_fails_on_a_broken_copy(self):
        for part in (*CASE_AGENT_DUTIES, *CASE_AGENT_BANS, *WRITE_RULE, *STOP_RULES):
            broken = without(self.text, part)
            self.assertIn(f"no match for {part!r}", pattern_problems(broken, (part,)))
        for name, rules in SPEC_RULES.items():
            for rule in rules:
                self.assertIn(f"no match for {rule!r}", spec_rule_problems(without(self.text, rule), name))
        renamed = self.text.replace("**Credentials and Listed Files**", "**Secrets**")
        self.assertEqual(named_section_problems(renamed, self.tester), [
            "does not name Credentials and Listed Files", "names Secrets, which tester.md does not have"])
        self.assertNotEqual(result_file_problems(self.text.replace('"outside_cases"', '"others"')), [])
        self.assertNotEqual(wording_problems(self.text + "\nRun playwright.\n"), [])


class TesterPassGuards(unittest.TestCase):
    def setUp(self):
        self.text = load(self, TESTER)
        self.agent = load(self, TESTER_AGENT)

    def test_R10_T17_the_tester_may_delegate_to_two_kinds_of_agent(self):
        self.assertEqual(delegation_problems(self.text), [])

    def test_R10_T18_the_agent_file_carries_the_same_rule(self):
        self.assertEqual(delegation_problems(self.agent), [])
        self.assertEqual(phrase_problems(self.agent, ("`parallel_cases`",)), [])

    def test_R10_T19_case_agents_are_dispatched_one_per_case(self):
        self.assertEqual(batch_problems(self.text, "dispatch"), [])

    def test_R10_T20_parallel_cases_defaults_to_1(self):
        self.assertEqual(parallel_input_problems(self.text), [])

    def test_R10_T21_the_pass_plan_keeps_its_eight_steps_in_order(self):
        self.assertEqual(pass_order_problems(self.text), [])

    def test_R10_T22_one_kind_of_work_touches_the_environment_at_a_time(self):
        self.assertEqual(one_kind_problems(self.text), [])

    def test_R10_T23_a_batch_failure_is_driven_again_alone(self):
        self.assertEqual(batch_problems(self.text, "alone"), [])

    def test_R10_T24_a_batch_failure_that_does_not_repeat_is_reported(self):
        self.assertEqual(batch_problems(self.text, "not repeated"), [])

    def test_R10_T25_an_environment_answer_leads_to_the_reach_step(self):
        self.assertEqual(batch_problems(self.text, "environment"), [])

    def test_R10_T26_a_bad_result_file_gets_one_fresh_dispatch(self):
        self.assertEqual(batch_problems(self.text, "bad file"), [])

    def test_R10_T27_stale_files_are_deleted_before_they_can_be_read(self):
        self.assertEqual(deletion_problems(self.text), [])

    def test_R10_T28_one_write_per_stage(self):
        self.assertEqual(one_write_problems(self.text), [])

    def test_R10_T29_the_results_example_shows_the_new_fields(self):
        self.assertEqual(results_example_problems(self.text), [])

    def test_R10_T30_the_stages_table_names_replays(self):
        self.assertEqual(stage_row_problems(self.text), [])

    def test_R10_T31_the_replay_folder_is_prepared_and_deleted(self):
        self.assertEqual(replay_problems(self.text, "folder"), [])

    def test_R10_T32_how_the_runner_is_invoked(self):
        self.assertEqual(replay_problems(self.text, "invocation"), [])

    def test_R10_T33_a_reports_own_ok_is_not_a_pass(self):
        self.assertEqual(replay_problems(self.text, "counts"), [])

    def test_R10_T34_the_replay_log_is_never_read_directly(self):
        self.assertEqual(replay_problems(self.text, "log"), [])

    def test_R10_T35_the_timeout_table_has_a_replay_row(self):
        self.assertEqual(replay_timeout_problems(self.text), [])

    def test_R10_T36_no_minutes_outside_the_timeout_table(self):
        self.assertEqual(clock_limits(without_timeout_rows(self.text)), [])

    def test_R10_T37_a_replay_that_hits_its_timeout_pauses_nothing(self):
        self.assertEqual(replay_expired_problems(self.text), [])

    def test_fr7_what_an_interrupted_runner_changed_is_put_back(self):
        self.assertEqual(cut_off_problems(self.text), [])

    def test_fr8_a_runner_left_behind_is_stopped_before_the_stage(self):
        self.assertEqual(left_running_problems(self.text), [])

    @unittest.skipUnless(all(map(shutil.which, ("setsid", "pkill", "pgrep", "timeout"))), "needs the Linux process tools")
    def test_fr8_the_briefs_commands_stop_only_the_process_they_started(self):
        with tempfile.TemporaryDirectory() as folder:
            def script(block: str) -> str:
                return textwrap.dedent(block).replace("/tmp/factory-{run_id}/testing", folder)

            launch = script(shell_block(self.text, "## Environment Step Timeouts", "nohup setsid"))
            run = Path(folder, "replay-p1-1")
            run.mkdir()
            for name, command in (("replay-p1-1/run", "sleep 300"), ("r1-done-1", "true")):
                started = launch.replace("<tag>-<step>-<attempt>", name).replace("<N>", "300").replace("<command>", command)
                subprocess.run(["bash", "-c", started], check=True, timeout=30)
            deadline = time.monotonic() + 20
            while not ((run / "run.pid").is_file() and (run / "run.pid").read_text().strip()
                       and Path(folder, "r1-done-1.exit").is_file()):
                self.assertLess(time.monotonic(), deadline, "the tracked processes did not start")
                time.sleep(0.05)
            for name, code in (("replay-p1-2", "1"), ("proof-p1-M-4-1", "137"), ("proof-p1-M-5-1", "124")):
                Path(folder, name).mkdir()
                Path(folder, name, "run.exit").write_text(f"{code}\n")
            session = (run / "run.pid").read_text().strip()
            bystander = subprocess.Popen(["sleep", "300"], start_new_session=True)
            try:
                Path(folder, "stale.pid").write_text(f"{bystander.pid}\n")
                self.assertEqual(Path(folder, "r1-done-1.exit").read_text(), "0\n")

                subprocess.run(["bash", "-c", script(shell_block(self.text, "## Environment Steps", "*.pid"))], timeout=60)

                self.assertEqual(subprocess.run(["pgrep", "-s", session], capture_output=True).returncode, 1)
                self.assertIsNone(bystander.poll())
                self.assertFalse((run / "run.exit").exists())
                self.assertEqual(list(Path(folder).rglob("*.pid")), [])
                self.assertEqual(sorted(Path(folder, "restore-owed.txt").read_text().split()),
                                 ["proof-p1-M-4-1", "proof-p1-M-5-1", "replay-p1-1"])
            finally:
                bystander.kill()
                bystander.wait()
                subprocess.run(["pkill", "-KILL", "-s", session])

    def test_fr10_a_spec_that_runs_again_finds_a_folder(self):
        self.assertEqual(replay_folder_problems(self.text), [])

    def test_fr5_the_cases_section_gives_no_second_order(self):
        self.assertEqual(case_order_problems(self.text), [])
        self.assertNotEqual(case_order_problems(
            self.text.replace("gives the order: the batches", "gives the order: P0, then P1, then P2. The batches")), [])

    def test_fr10_only_a_driven_case_needs_an_observation_file(self):
        self.assertEqual(replay_evidence_problems(self.text), [])

    def test_R10_T38_every_spec_failing_at_once_leads_to_the_reach_step(self):
        self.assertEqual(replay_problems(self.text, "reach"), [])

    def test_R10_T39_the_named_screenshots_are_opened_before_the_write(self):
        self.assertEqual(screenshot_check_problems(self.text), [])

    def test_R10_T40_a_failed_replay_is_driven_by_hand(self):
        self.assertEqual(after_replay_problems(self.text), [])

    def test_R10_T41_a_repaired_spec_is_never_a_test_repair(self):
        self.assertEqual(spec_repair_problems(self.text), [])

    def test_fr4_the_replay_evidence_folder_is_absolute(self):
        self.assertEqual(evidence_folder_problems(self.text), [])
        self.assertNotEqual(evidence_folder_problems(self.text.replace('"$FACTORY_DIR/', '"{factory_dir}/')), [])

    def test_fr17_a_replay_spec_is_never_committed(self):
        self.assertEqual(replay_spec_commit_problems(self.text), [])
        self.assertNotIn("committed spec", flat(load(self, TEST_CHECKER)))
        self.assertNotEqual(replay_spec_commit_problems(self.text.replace("commit — a test,", "commit — a spec,")), [])

    def test_R10_T42_all_four_checker_descriptions_are_named(self):
        self.assertEqual(rejected_twice_problems(self.text), [])

    def test_R10_T43_rerun_mode_keeps_its_four_differences(self):
        self.assertEqual(rerun_mode_problems(self.text), [])
        self.assertEqual(phrase_problems(rerun_section(self.text), ("exactly four differences", "replays")), [])

    def test_R10_T44_the_tester_files_stay_neutral(self):
        for text in (self.text, self.agent):
            self.assertEqual(wording_problems(text), [])

    def test_R10_T46_each_tester_guard_fails_on_a_broken_copy(self):
        self.assertNotEqual(delegation_problems(self.text.replace("case agents", "helpers")), [])
        for deletion in DELETIONS:
            self.assertEqual(deletion_problems(without(self.text, deletion)), [f"no match for {deletion!r}"])
        for name, rules in BATCH_RULES.items():
            for rule in rules:
                self.assertIn(f"no match for {rule!r}", batch_problems(without(self.text, rule), name))
        for name, rules in REPLAY_RULES.items():
            for rule in rules:
                self.assertIn(f"no match for {rule!r}", replay_problems(without(self.text, rule), name))
        no_row = re.sub(r"^\| replay \|.*\n", "", self.text, flags=re.MULTILINE)
        self.assertEqual(replay_timeout_problems(no_row), ["no replay row"])
        self.assertIn("missing '`test checker spec M-<n>`'",
                      tester_checker_problems(self.text.replace("test checker spec M-<n>", "")))
        body = tester_section(self.text, "The Pass Plan")
        early = body.replace("Repair, prove and recheck specs", "Tidy up").replace(
            "Drive the `batches`", "Repair, prove and recheck specs. Drive the `batches`")
        self.assertNotEqual(pass_order_problems(self.text.replace(body, early)), [])
        self.assertNotEqual(stage_row_problems(self.text.replace("replay", "rerun")), [])

    def test_fr17_every_other_tester_guard_fails_on_a_broken_copy(self):
        for guard, part in BROKEN_COPIES:
            with self.subTest(guard=guard, part=part):
                self.assertNotEqual(globals()[guard](without(self.text, part)), [])
        self.assertNotEqual(wording_problems(self.text + "\nRun playwright.\n"), [])


PARALLEL_LINE = "- parallel_cases: {parallel_cases}"


def run_step_1(skill: str) -> str:
    return skill_step(skill, "**Also resolve the model tiers**", "2. **Resolve the repo branch.**")


def setting_mapping_problems(skill: str) -> list:
    return pattern_problems(run_step_1(skill), (r"`testing\.parallel_cases` → `\{parallel_cases\}`",))


def resume_mapping_problems(skill: str) -> list:
    return pattern_problems(skill_step(skill, RESUME_START, "### `status`"), (
        r"map the tiers, efforts and `\{parallel_cases\}` as in `run`",))


def dispatch_line_problems(skill: str) -> list:
    return [] if PARALLEL_LINE in dispatch_block(skill, "factory-tester") else ["the tester dispatch lacks parallel_cases"]


def parameter_list_problems(skill: str) -> list:
    return pattern_problems(skill_step(skill, "### Sub-Agent Dispatch Protocol", "Wait for the sub-agent to complete"), (
        r"`testing_plan_path`, `mode`, `stage`, `cases`, `parallel_cases` and \(after a pause\) `resume_from` for the tester",))


def kept_setting_problems(review: str) -> list:
    return pattern_problems(review, (r"keep `tiers\.primary` as [^.]*\.verify[^.]*\.tester[^.]*`testing\.parallel_cases` as `\{parallel_cases\}`",))


def show_test_problems(review: str) -> list:
    return pattern_problems(section(review, "### `show test N`") or "", (
        r"for each result, whether it was replayed or driven",))


def case_agent_note_problems(skill: str) -> list:
    body = skill_step(skill, "## Available Sub-Agents", "## Required Reading")
    problems = pattern_problems(body, (r"`factory-tester` dispatches its test checkers and case agents",))
    row = next((line for line in body.split("\n") if line.startswith("| `factory-tester`")), "")
    return problems + ([] if "case agents" in row else ["the factory-tester row does not name case agents"])


def effort_note_problems(skill: str) -> list:
    return pattern_problems(run_step_1(skill), (
        r"\(lenses, checkers, test checkers, case agents\) run at that agent's effort",))


class SkillGuards(unittest.TestCase):
    def setUp(self):
        self.factory = load(self, FACTORY_SKILL)
        self.review = load(self, REVIEW_SKILL)

    def test_R11_T1_run_maps_the_setting(self):
        self.assertEqual(setting_mapping_problems(self.factory), [])

    def test_R11_T2_resume_maps_it_as_run_does(self):
        self.assertEqual(resume_mapping_problems(self.factory), [])

    def test_R11_T3_the_tester_dispatch_carries_it(self):
        self.assertEqual(dispatch_line_problems(self.factory), [])

    def test_R11_T4_the_parameter_list_names_it_for_the_tester(self):
        self.assertEqual(parameter_list_problems(self.factory), [])

    def test_R11_T5_review_keeps_it_from_its_own_resolution(self):
        self.assertEqual(kept_setting_problems(self.review), [])

    def test_R11_T6_the_rerun_dispatch_carries_it(self):
        self.assertEqual(dispatch_line_problems(self.review), [])

    def test_R11_T7_show_test_tells_a_replay_from_a_drive(self):
        self.assertEqual(show_test_problems(self.review), [])

    def test_R11_T8_the_nested_note_and_the_tester_row_name_case_agents(self):
        self.assertEqual(case_agent_note_problems(self.factory), [])

    def test_R11_T9_the_effort_note_covers_case_agents(self):
        self.assertEqual(effort_note_problems(self.factory), [])

    def test_R11_T10_the_agent_count_and_the_pinned_sentence_do_not_change(self):
        self.assertEqual(agent_count_problems(self.factory), [])

    def test_R11_T11_the_fixer_is_not_given_the_setting(self):
        block = dispatch_block(self.factory, "factory-fixer")
        self.assertIn("- round:", block)
        self.assertNotIn("parallel_cases", block)

    def test_R11_T12_each_skill_guard_fails_on_a_broken_copy(self):
        for guard, text, part in (
            (setting_mapping_problems, self.factory, r"`testing\.parallel_cases` →"),
            (resume_mapping_problems, self.factory, r"efforts and `\{parallel_cases\}`"),
            (dispatch_line_problems, self.factory, r"- parallel_cases: \{parallel_cases\}"),
            (parameter_list_problems, self.factory, r"`cases`, `parallel_cases`"),
            (kept_setting_problems, self.review, r"`testing\.parallel_cases` as"),
            (dispatch_line_problems, self.review, r"- parallel_cases: \{parallel_cases\}"),
            (show_test_problems, self.review, r"whether it was replayed or driven"),
            (case_agent_note_problems, self.factory, r"test checkers and case agents"),
            (effort_note_problems, self.factory, r"test checkers, case agents"),
        ):
            with self.subTest(guard=guard.__name__, part=part):
                self.assertNotEqual(guard(without(text, part)), [])


TEMPLATES = BOOKKEEPING_DIR.parent
RESULT_NAMES = ("isolation", "method", "spec", "path", "look", "check", "sha256", "reason", "replayed", "driven",
                "max_parallel", "not_repeated", "parallel", "pass_details")
COMMAND_NAMES = ("pass_plan", "scrub", "replay_not_pass", "replay_unobserved", "stale_evidence", "unchecked_spec",
                 "not_locked", "unknown_case", "results_unreadable")
RUN_STATE_NAMES = ("testing: {parallel_cases}", "isolation", "case_agent")
THIS_FEATURE = (
    "case-agent.md", "passes.py", "scrub.py", "test_pass_plan.py", "test_replay_results.py", "test_scrub.py",
    "test_replay_guards.py")
SHIPPED = (
    *CHANGED_MARKDOWN_FILES, *(BOOKKEEPING_DIR / name for name in (
        "__main__.py", "e2e.py", "models.py", "passes.py", "scrub.py", "testing.py", "usage.py",
        "usage_adapters/agy.py", "usage_adapters/claude_code.py")),
    *(BOOKKEEPING_TESTS_DIR / name for name in (
        "test_pass_plan.py", "test_replay_results.py", "test_scrub.py", "fixtures/results-before-replays.json")),
    TEMPLATES / "config.example.json", CFAB / "cfab/deploy/agy/factory-config.example.json",
    CFAB / "cfab/deploy/tests/test_replay_guards.py",
)
# Names that must never ship, by hash; this one is made up, to show the guard works.
PRIVATE_NAMES = {"5113785ac9c805fb"}
PLANTED_NAME = "-".join(("northwind", "dock"))
REAL_ADDRESS = re.compile(r"\b(?!10\.|127\.|192\.0\.2\.|198\.51\.100\.|203\.0\.113\.)(?:\d{1,3}\.){3}\d{1,3}\b")


def missing_names(text: str, names: tuple) -> list:
    return [f"does not name {name}" for name in names if not re.search(rf"(?<!\w){re.escape(name)}(?!\w)", flat(text))]


def private_names(text: str) -> list:
    """Private names, by hash, among the words, hyphenated words and word pairs; and addresses of real hosts."""
    hyphenated = re.findall(r"[a-z0-9]+(?:-[a-z0-9]+)*", text.lower())
    words = re.findall(r"[a-z0-9]+", text.lower())
    candidates = {*hyphenated, *words, *(" ".join(pair) for pair in zip(words, words[1:]))}
    return sorted(name for name in candidates if hashlib.sha256(name.encode()).hexdigest()[:16] in PRIVATE_NAMES
                  ) + REAL_ADDRESS.findall(text)


def module_level_imports(source: str) -> set:
    names = set()
    for node in ast.parse(source).body:
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            names |= {part for alias in node.names for part in alias.name.split(".")}
            names |= set((getattr(node, "module", None) or "").split("."))
    return names


class ClosingGuards(unittest.TestCase):
    def setUp(self):
        self.testing_schema = load(self, TEMPLATES / "testing-schema.md")
        self.run_state_schema = load(self, TEMPLATES / "run-state-schema.md")

    def test_R13_T1_the_schema_names_what_results_and_passes_gained(self):
        self.assertEqual(missing_names(self.testing_schema, RESULT_NAMES), [])

    def test_R13_T2_the_schema_names_the_new_commands_and_every_refusal(self):
        self.assertEqual(missing_names(self.testing_schema, COMMAND_NAMES), [])

    def test_R13_T3_the_run_state_schema_names_what_run_state_gained(self):
        self.assertEqual(missing_names(self.run_state_schema, RUN_STATE_NAMES), [])

    def test_R13_T4_the_shared_guards_walk_the_new_files(self):
        listed = CHANGED_PYTHON_FILES + CHANGED_MARKDOWN_FILES
        for name in THIS_FEATURE:
            self.assertIn(name, [path.name for path in listed])
        for name in THIS_FEATURE[1:]:
            self.assertTrue(any(new.endswith(name) for new in NEW_MODULES + NEW_TEST_FILES), name)
        for path in (*listed, *SHIPPED):
            self.assertTrue(path.is_file(), path)

    def test_R13_T5_no_shipped_file_names_a_private_project_host_or_product(self):
        for path in SHIPPED:
            with self.subTest(path=path.name):
                self.assertEqual(private_names(path.read_text(encoding="utf-8")), [])
        self.assertEqual(private_names(load(self, CASE_AGENT) + f"\nAs in {PLANTED_NAME}.\n"), [PLANTED_NAME])
        address = ".".join(("172", "20", "0", "9"))
        self.assertEqual(private_names(f"deploy to {address}"), [address])

    def test_R13_T6_no_prompt_names_a_test_tool(self):
        for path in (CASE_AGENT, TESTER, TEST_CHECKER, TRIAGE, PLAN_CHECKER):
            with self.subTest(path=path.name):
                self.assertFalse([p for p in tester_tool_problems(load(self, path)) if "test tool" in p])

    def test_R13_T7_no_source_comment_cites_an_id(self):
        for path in CHANGED_PYTHON_FILES:
            with self.subTest(path=path.name):
                self.assertEqual(python_comment_ids(path.read_text(encoding="utf-8")), [])

    def test_R13_T8_no_new_text_gives_a_clock_limit(self):
        for path in (CASE_AGENT, TEST_CHECKER, TESTER, TEMPLATES / "config.example.json",
                     BOOKKEEPING_DIR / "passes.py", BOOKKEEPING_DIR / "scrub.py"):
            with self.subTest(path=path.name):
                self.assertEqual(clock_wording_problems(path.name, load(self, path)), [])

    def test_R13_T9_passes_never_imports_testing_at_module_level(self):
        source = load(self, BOOKKEEPING_DIR / "passes.py")
        self.assertNotIn("testing", module_level_imports(source))
        self.assertIn("testing", module_level_imports("from . import testing\n"))

    def test_R13_T10_each_documentation_guard_fails_on_a_broken_copy(self):
        self.assertEqual(missing_names(self.testing_schema.replace("stale_evidence", ""), COMMAND_NAMES),
                         ["does not name stale_evidence"])
        self.assertEqual(missing_names(self.run_state_schema.replace("case_agent", ""), RUN_STATE_NAMES),
                         ["does not name case_agent"])


if __name__ == "__main__":
    unittest.main()
