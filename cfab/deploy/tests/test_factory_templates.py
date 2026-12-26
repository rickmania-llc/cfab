"""Invariant and hygiene guards over the factory's prompt, agent, skill and config sources.

Each guard is a function over text that returns what it found wrong, so the
same function is also shown to fail on a deliberately broken copy.

Run: python3 -m unittest discover -s cfab/deploy/tests -p 'test_*.py'
"""

import json
from pathlib import Path
import re
import unittest

DEPLOY = Path(__file__).resolve().parents[1]
TEMPLATES = DEPLOY / "cfab/templates/factory"
PROMPTS = TEMPLATES / "prompt_templates"
AGENTS = DEPLOY / "claude-agents"
SKILLS = DEPLOY / "claude-skills"

DENYLIST = (
    "claude", "anthropic", "openai", "codex", "chatgpt", "gpt", "gemini",
    "opus", "sonnet", "haiku", "llama", "mistral", "copilot",
)
_DENIED = re.compile(r"(?<![A-Za-z0-9])(" + "|".join(DENYLIST) + r")(?![A-Za-z0-9])", re.IGNORECASE)

STUB_TAG_SENTENCE = (
    "- You MUST NOT weaken, delete, or skip any assertion in a test whose name carries a "
    "stub-ID tag (for example `[R3-T4]` or `R3_T4`) while fixing something else."
)
QC_FORBIDDEN = ("test-contract", "stub", "run-metrics", "contract_gate")
STUB_AUTHOR_PROMPT_PATH = "~/.cfab/templates/factory/prompt_templates/stub-author.md"


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def denied_words(text: str) -> list:
    return sorted({match.group(1).lower() for match in _DENIED.finditer(text)})


def foreground_rule_problems(text: str) -> list:
    problems = []
    if "Do NOT execute the tests" in text:
        problems.append("still forbids running tests")
    if not re.search(r"^## Foreground Test Execution\s*$", text, re.M):
        problems.append("no '## Foreground Test Execution' heading")
    for required in ("600000", "crashed: timeout"):
        if required not in text:
            problems.append(f"missing {required!r}")
    if re.search(r"^## Synchronous Execution\s*$", text, re.M):
        problems.append("has a '## Synchronous Execution' heading")
    return problems


def description(text: str) -> str:
    match = re.search(r"^description: (.+)$", text.split("\n---\n", 1)[0], re.M)
    return match.group(1) if match else ""


def sentence_count(text: str, sentence: str) -> int:
    return text.count(sentence)


def qc_contract_terms(text: str) -> list:
    return [term for term in QC_FORBIDDEN if term in text]


def qc_dispatch_block(skill_text: str) -> str:
    match = re.search(r"Use the factory-qc subagent:.*?```", skill_text, re.S)
    return match.group(0) if match else ""


def json_strings(value) -> list:
    """Every key and string value in a parsed JSON document."""
    if isinstance(value, dict):
        return [s for key, item in value.items() for s in [key, *json_strings(item)]]
    if isinstance(value, list):
        return [s for item in value for s in json_strings(item)]
    return [value] if isinstance(value, str) else []


class ExecuteTestRuleGuards(unittest.TestCase):
    def test_r17_execute_prompt_carries_the_foreground_rule(self):
        self.assertEqual(foreground_rule_problems(read(PROMPTS / "execute.md")), [])

    def test_r17_execute_agent_carries_the_foreground_rule(self):
        self.assertEqual(foreground_rule_problems(read(AGENTS / "factory-execute.md")), [])

    def test_r17_execute_agent_description_no_longer_says_scaffolding(self):
        self.assertNotIn("scaffolding", description(read(AGENTS / "factory-execute.md")))

    def test_r17_foreground_guard_fails_on_the_old_rule(self):
        broken = read(PROMPTS / "execute.md").replace(
            "## Foreground Test Execution", "## Synchronous Execution"
        ) + "\n**Do NOT execute the tests** — a downstream phase runs them.\n"
        problems = foreground_rule_problems(broken)
        self.assertIn("still forbids running tests", problems)
        self.assertIn("has a '## Synchronous Execution' heading", problems)
        self.assertIn("no '## Foreground Test Execution' heading", problems)


class TriageStubTagGuard(unittest.TestCase):
    def test_r17_triage_prompt_has_the_stub_tag_sentence_exactly_once(self):
        self.assertEqual(sentence_count(read(PROMPTS / "triage.md"), STUB_TAG_SENTENCE), 1)

    def test_r17_stub_tag_guard_fails_when_removed_or_duplicated(self):
        text = read(PROMPTS / "triage.md")
        self.assertEqual(sentence_count(text.replace(STUB_TAG_SENTENCE, ""), STUB_TAG_SENTENCE), 0)
        self.assertEqual(sentence_count(text + "\n" + STUB_TAG_SENTENCE + "\n", STUB_TAG_SENTENCE), 2)


class LensAndCheckerBriefGuards(unittest.TestCase):
    def test_R15_T1_fr24_lens_brief_reports_every_finding_with_an_impact_guess(self):
        problems = lens_brief_problems(read(PROMPTS / "lens.md"))
        self.assertNotIn("no impact guess values", problems)
        self.assertNotIn("does not report every finding ungraded", problems)

    def test_R15_T2_fr24_lens_brief_lets_a_b_and_c_read_callers(self):
        self.assertNotIn("lenses A, B and C may not read callers", lens_brief_problems(read(PROMPTS / "lens.md")))

    def test_R15_T3_fr24_lens_brief_keeps_probes_in_the_probe_folder(self):
        self.assertNotIn("probe folder rule missing", lens_brief_problems(read(PROMPTS / "lens.md")))

    def test_R15_T4_fr24_lens_brief_treats_comments_commits_and_rd_claims_as_claims(self):
        self.assertNotIn("claims are not treated as claims", lens_brief_problems(read(PROMPTS / "lens.md")))

    def test_R15_T5_fr24_lens_brief_forbids_checked_all_fine_entries(self):
        self.assertNotIn("missing the 'checked, all fine' prohibition", lens_brief_problems(read(PROMPTS / "lens.md")))

    def test_R15_T6_fr24_lens_brief_has_a_generalist_sweep_section(self):
        self.assertNotIn("no generalist sweep section", lens_brief_problems(read(PROMPTS / "lens.md")))

    def test_lens_c_covers_authentication_and_authorization(self):
        text = read(PROMPTS / "lens.md")
        self.assertNotIn("lens C does not cover authentication and authorization", lens_brief_problems(text))
        broken = text.replace("authentication and\n  authorization", "access control")
        self.assertIn("lens C does not cover authentication and authorization", lens_brief_problems(broken))

    def test_R15_T7_fr24_lens_brief_hands_lenses_no_plan_rd_or_frd(self):
        text = read(PROMPTS / "lens.md")
        for term in ("plan_path", "rd_path", "FRD"):
            self.assertNotIn(term, text)

    def test_R15_T8_fr24_lens_brief_defines_the_lens_record(self):
        self.assertEqual(lens_brief_problems(read(PROMPTS / "lens.md")), [])

    def test_R15_T9_fr24_lens_guard_fails_on_a_broken_copy(self):
        text = read(PROMPTS / "lens.md")
        broken = re.sub(r"Never add a \"checked, all fine\" entry", "Add a short summary", text)
        broken = re.sub(r"## Generalist sweep — find any bug", "## Sweep", broken)
        problems = lens_brief_problems(broken)
        self.assertIn("missing the 'checked, all fine' prohibition", problems)
        self.assertIn("no generalist sweep section", problems)

    def test_R15_T10_fr26_checker_brief_carries_the_routing_table(self):
        problems = checker_brief_problems(read(PROMPTS / "checker.md"))
        self.assertFalse([p for p in problems if p.startswith("routing table")])

    def test_R15_T11_fr26_checker_brief_states_when_to_write_recommendation_and_if_unfixed(self):
        problems = checker_brief_problems(read(PROMPTS / "checker.md"))
        self.assertNotIn("no recommendation rule", problems)
        self.assertNotIn("no if_unfixed rule", problems)

    def test_R15_T12_fr26_checker_brief_names_its_four_uses_and_roles(self):
        problems = checker_brief_problems(read(PROMPTS / "checker.md"))
        self.assertFalse([p for p in problems if " use for " in p])

    def test_R15_T13_fr26_checker_brief_gives_the_rd_plan_and_merge_base(self):
        problems = checker_brief_problems(read(PROMPTS / "checker.md"))
        self.assertFalse([p for p in problems if p.startswith("inputs lack")])

    def test_checker_brief_limits_rd_required_to_defects_no_fix_can_avoid(self):
        text = read(PROMPTS / "checker.md")
        self.assertNotIn("rd-required is not limited to defects no fix can avoid", checker_brief_problems(text))
        broken = text.replace("so every fix would break a", "so fixing it would break a")
        self.assertIn("rd-required is not limited to defects no fix can avoid", checker_brief_problems(broken))

    def test_R15_T14_fr26_checker_brief_keeps_origin_and_impact_on_a_rejection(self):
        self.assertNotIn("a rejected finding drops origin and impact", checker_brief_problems(read(PROMPTS / "checker.md")))

    def test_R15_T15_fr26_checker_guard_fails_on_a_broken_copy(self):
        text = read(PROMPTS / "checker.md")
        broken = re.sub(r"^\| R6 \|.*$\n", "", text, flags=re.M).replace("unresolved-checker", "unresolved")
        problems = checker_brief_problems(broken)
        self.assertIn("routing table lacks R6", problems)
        self.assertIn("no unresolved-checker use for unresolved checker F-n", problems)

    def test_R15_T16_fr26_both_briefs_end_in_exactly_one_json_block(self):
        for name in ("lens.md", "checker.md"):
            with self.subTest(name=name):
                self.assertRegex(read(PROMPTS / name), ONE_JSON_BLOCK)

    def test_R15_T19_fr36_neither_brief_carries_client_mechanics_or_a_clock(self):
        for name in ("lens.md", "checker.md"):
            with self.subTest(name=name):
                self.assertEqual(client_mechanics(read(PROMPTS / name)), [])
        self.assertEqual(client_mechanics("Stop when the budget is spent."), ["budget"])


QC_ISOLATED = (PROMPTS / "qc.md", AGENTS / "factory-qc.md", PROMPTS / "lens.md", PROMPTS / "checker.md")
CONTRACT_CHECKER_AGENT = AGENTS / "factory-contract-checker.md"
CONTRACT_CHECKER_PROMPT = PROMPTS / "contract-checker.md"
CONTRACT_CHECKER_PROMPT_PATH = "~/.cfab/templates/factory/prompt_templates/contract-checker.md"


def frontmatter_problems(text: str) -> list:
    """What breaks the scalar frontmatter the Codex generator can read."""
    if not text.startswith("---\n") or "\n---\n" not in text[4:]:
        return ["no frontmatter"]
    header = text[4:].split("\n---\n", 1)[0]
    problems = []
    if not re.search(r"^name: [a-z][a-z0-9-]*$", header, re.M):
        problems.append("name is not a scalar slug")
    match = re.search(r"^description: (.*)$", header, re.M)
    if not match or not match.group(1).strip() or match.group(1).strip() in ("|", ">", "|-", ">-"):
        problems.append("description is not a single scalar line")
    if not re.search(r"^skills:\n(?:  - .*\n)*  - cfab$", header, re.M):
        problems.append("skills does not list cfab")
    return problems


class QcIsolationGuards(unittest.TestCase):
    def test_r17_every_qc_file_names_no_contract_terms(self):
        for path in QC_ISOLATED:
            with self.subTest(path=path.name):
                self.assertEqual(qc_contract_terms(read(path)), [])

    def test_R18_T9_fr37_isolation_does_not_cover_the_contract_checker(self):
        self.assertNotIn(CONTRACT_CHECKER_AGENT, QC_ISOLATED)
        self.assertNotIn(CONTRACT_CHECKER_PROMPT, QC_ISOLATED)
        self.assertIn("test-contract", read(CONTRACT_CHECKER_PROMPT))

    def test_R15_T17_fr24_lens_and_checker_briefs_name_no_contract_terms(self):
        for name in ("lens.md", "checker.md"):
            with self.subTest(name=name):
                self.assertEqual(qc_contract_terms(read(PROMPTS / name)), [])
        planted = read(PROMPTS / "checker.md") + "\nAlso read each stub.\n"
        self.assertEqual(qc_contract_terms(planted), ["stub"])

    def test_r17_qc_prompt_names_no_contract_terms(self):
        self.assertEqual(qc_contract_terms(read(PROMPTS / "qc.md")), [])

    def test_r17_qc_agent_names_no_contract_terms(self):
        self.assertEqual(qc_contract_terms(read(AGENTS / "factory-qc.md")), [])

    def test_r17_orchestrator_qc_dispatch_block_names_no_contract_terms(self):
        block = qc_dispatch_block(read(SKILLS / "cfab-factory/SKILL.md"))
        self.assertIn("test_config", block)
        self.assertEqual(qc_contract_terms(block), [])

    def test_r17_qc_guard_fails_on_a_planted_term(self):
        planted = read(PROMPTS / "qc.md") + "\nAlso read the run's test-contract.md.\n"
        self.assertEqual(qc_contract_terms(planted), ["test-contract"])


class VendorNeutralityGuards(unittest.TestCase):
    GUARDED = (
        PROMPTS / "stub-author.md",
        AGENTS / "factory-stub-author.md",
        PROMPTS / "execute.md",
        PROMPTS / "lens.md",
        PROMPTS / "checker.md",
        PROMPTS / "qc.md",
        AGENTS / "factory-qc.md",
    )

    def test_R15_T18_fr24_lens_and_checker_briefs_name_no_vendor_or_model(self):
        for name in ("lens.md", "checker.md"):
            with self.subTest(name=name):
                self.assertEqual(denied_words(read(PROMPTS / name)), [])
        self.assertEqual(denied_words(read(PROMPTS / "lens.md") + "\nRun this on sonnet.\n"), ["sonnet"])

    def test_r17_stub_author_prompt_names_no_vendor_or_model(self):
        self.assertEqual(denied_words(read(PROMPTS / "stub-author.md")), [])

    def test_r17_stub_author_agent_names_no_vendor_or_model(self):
        self.assertEqual(denied_words(read(AGENTS / "factory-stub-author.md")), [])

    def test_r17_execute_prompt_names_no_vendor_or_model(self):
        self.assertEqual(denied_words(read(PROMPTS / "execute.md")), [])

    def test_r17_config_example_strings_name_no_vendor_or_model(self):
        data = json.loads(read(TEMPLATES / "config.example.json"))
        self.assertEqual([s for s in json_strings(data) if denied_words(s)], [])

    def test_r17_denylist_bites_on_a_planted_word(self):
        for path in self.GUARDED:
            with self.subTest(path=path.name):
                self.assertEqual(denied_words(read(path) + "\nRun this under Claude Code.\n"), ["claude"])
        planted = json.loads(read(TEMPLATES / "config.example.json"))
        planted["_doc"] += " For example 'sonnet'."
        self.assertEqual([s for s in json_strings(planted) if denied_words(s)], [planted["_doc"]])

    def test_r17_denylist_matches_whole_words_only(self):
        self.assertEqual(denied_words("opusculum, gptlike, a codexed note"), [])
        self.assertEqual(denied_words("the GPT-5 and Opus models"), ["gpt", "opus"])


CLIENT_MECHANICS = ("run_in_background", "subagent_type", "depth-5", "wall-time", "budget")
ONE_JSON_BLOCK = re.compile(r"ends with exactly one fenced `json` block", re.I)


def client_mechanics(text: str) -> list:
    return [term for term in CLIENT_MECHANICS if term in text]


def lens_brief_problems(text: str) -> list:
    """What the shared lens brief is missing of the five rules, the sweep section and the record."""
    problems = []
    if not re.search(r"`critical`, `high`, `medium` or `low`", text):
        problems.append("no impact guess values")
    if not re.search(r"every finding is\s+reported", text) or not re.search(r"No grade\s+gates reporting", text):
        problems.append("does not report every finding ungraded")
    if not re.search(r"Lenses A, B and C may read the callers", text):
        problems.append("lenses A, B and C may not read callers")
    if "only in the probe folder" not in text or not re.search(r"Never write a\s+probe, or any file, in the worktree", text):
        problems.append("probe folder rule missing")
    if not re.search(r"Comments, commit messages and RD claims[\s\S]{0,200}?are claims to check, not facts", text):
        problems.append("claims are not treated as claims")
    if not re.search(r"Never add a \"checked, all fine\" entry", text):
        problems.append("missing the 'checked, all fine' prohibition")
    if not re.search(r"^## .*find any bug", text, re.M | re.I):
        problems.append("no generalist sweep section")
    if not re.search(r"Lens C — Security & Types:\*\*[\s\S]{0,200}?authentication and\s+authorization: every "
                     r"route's guards and their order", text):
        problems.append("lens C does not cover authentication and authorization")
    for field in ("agent", "wave", "findings", "title", "path", "line", "end_line", "description", "evidence", "impact_guess"):
        if f'"{field}"' not in text:
            problems.append(f"record lacks {field}")
    if not ONE_JSON_BLOCK.search(text):
        problems.append("does not end in exactly one json block")
    return problems


CHECKER_ROUTES = (("R1", "audit"), ("R2", "triage"), ("R3", "minor"), ("R4", "backlog"),
                  ("R5", "minor"), ("R6", "decision"), ("R7", "audit"), ("R8", "triage"))


def checker_brief_problems(text: str) -> list:
    """What the shared checker brief is missing of the routing table, the recommendation rule and its uses."""
    problems = []
    for rule, route in CHECKER_ROUTES:
        if not re.search(rf"^\| {rule} \|.*\| {route} \|$", text, re.M):
            problems.append(f"routing table lacks {rule}")
    if not re.search(r"Write `recommendation` exactly when your\s+record routes R4, R6 or R8", text):
        problems.append("no recommendation rule")
    if not re.search(r"Write `if_unfixed`\s+exactly when it routes R2", text) or "Otherwise write neither" not in text:
        problems.append("no if_unfixed rule")
    for description, role in (("checker M-n", "checker"), ("checker P-n", "checker"),
                              ("scope checker S-n", "scope-checker"), ("unresolved checker F-n", "unresolved-checker")):
        if not re.search(rf"`{description}`.*\| `{role}` \|$", text, re.M):
            problems.append(f"no {role} use for {description}")
    for needed in ("the RD path and the plan path", "merge-base SHA"):
        if needed not in text:
            problems.append(f"inputs lack {needed}")
    if not re.search(r"A rejected finding still records origin and impact as judged for the\s+claim", text):
        problems.append("a rejected finding drops origin and impact")
    if not re.search(r"so every fix would break a\s+stated requirement", text):
        problems.append("rd-required is not limited to defects no fix can avoid")
    if not ONE_JSON_BLOCK.search(text):
        problems.append("does not end in exactly one json block")
    return problems


LENS_BRIEF_PATH = "~/.cfab/templates/factory/prompt_templates/lens.md"
CHECKER_BRIEF_PATH = "~/.cfab/templates/factory/prompt_templates/checker.md"
QC_DESCRIPTIONS = ("lens A wave 1", "cross-check sweep", "checker M-", "checker P-", "scope checker S-", "traceability")
NESTED_SENTENCE = re.compile(r"Nested\s+sub-agents\s+are\s+supported[\s\S]*?depth-5\s+limit\.")


def qc_find_section(text: str) -> str:
    match = re.search(r"\*\*6a\. Find\.\*\*(.*?)\*\*6b\.", text, re.S)
    return match.group(1) if match else ""


def qc_flow_problems(text: str) -> list:
    """What the QC prompt lost of the find-merge-check flow, the bookkeeping write and the report shape."""
    problems = []
    find = qc_find_section(text)
    if not find:
        problems.append("no 6a find section")
    for tier in ("{lens_model}", "{cross_check_model}"):
        if tier not in find:
            problems.append(f"find section lacks {tier}")
    if "{verify_model}" not in text:
        problems.append("no verify tier for checkers")
    for term in ("plan_path", "rd_path", "FRD"):
        if term in find:
            problems.append(f"lenses are handed {term}")
    for path in (LENS_BRIEF_PATH, CHECKER_BRIEF_PATH):
        if path not in text:
            problems.append(f"does not name {path}")
    if not re.search(r"batches of at most 8\s+agents per message", text):
        problems.append("no batch bound of 8")
    for needed in ("QC FAILED: checker record for M-", "write_findings", "--stage qc", "render_findings",
                   "--section qc", "base_checkout", "no cross_check model configured",
                   "/tmp/qc-{run_id}/inventory.txt", "/tmp/qc-{run_id}/probes/",
                   "600000", "### Test Case M-"):
        if needed not in text:
            problems.append(f"missing {needed}")
    if not re.search(r"eight lenses", text) or "lens_waves: 2" not in text:
        problems.append("no eight lenses for lens_waves 2")
    for description in QC_DESCRIPTIONS:
        if description not in text:
            problems.append(f"no dispatch description {description}")
    if "The verdict is bookkeeping's derived value; never adjust it." not in text:
        problems.append("the verdict is not bookkeeping's")
    if "Informational" in text:
        problems.append("Informational heading or label")
    if "skeptic" in text.lower():
        problems.append("a skeptic step remains")
    for term in ("wall-time", "minutes remain", "budget"):
        if term in text:
            problems.append(f"clock wording {term}")
    block = fenced_block_after(text, "## Report Format") or ""
    numbered = [line[:5] for line in block.split("\n") if re.match(r"^## \d\. ", line)]
    if numbered != [f"## {n}." for n in range(1, 9)]:
        problems.append(f"report sections changed: {numbered}")
    if text.count("## Synchronous Execution") != 1:
        problems.append("not exactly one Synchronous Execution heading")
    if not re.search(r"each\s+numbered decision the RD records", text):
        problems.append("traceability skips the RD's numbered decisions")
    if not re.search(r"A row is \*\*met\*\* only when it has no gaps", text):
        problems.append("a met traceability row may carry gaps")
    if "A documentation check" not in text:
        problems.append("no documentation check")
    if "dispatch ONE checker for all of them" not in text:
        problems.append("one checker per pre-existing failure")
    if not re.search(r"guessed `low` gets no checker", text):
        problems.append("low findings still get a checker each")
    if not NESTED_SENTENCE.search(text):
        problems.append("the nested sub-agent sentence is gone")
    return problems


def config_example_problems(text: str) -> list:
    """What the config example gets wrong: the tier shape, the sweep and lens-wave defaults, and the doc wording."""
    data = json.loads(text)
    problems = []
    tiers = data.get("model_tiers", {})
    for tier in ("primary", "lens", "verify"):
        if tiers.get(tier) != "default":
            problems.append(f"{tier} is not 'default'")
    if "cross_check" not in tiers or tiers["cross_check"] is not None:
        problems.append("cross_check is not null")
    if "lens_waves" not in data:
        problems.append("missing lens_waves")
    elif data["lens_waves"] != 1:
        problems.append("lens_waves is not 1")
    doc = data.get("_doc", "")
    if "checker" not in doc:
        problems.append("_doc does not name the checkers")
    if "skeptic" in doc.lower():
        problems.append("_doc still names skeptics")
    if [s for s in json_strings(data) if denied_words(s)]:
        problems.append("names a vendor or model")
    return problems


class QcFlowGuards(unittest.TestCase):
    def setUp(self):
        self.qc = read(PROMPTS / "qc.md")
        self.agent = read(AGENTS / "factory-qc.md")

    def test_R16_T1_fr24_fr26_qc_dispatches_each_agent_on_its_tier(self):
        problems = qc_flow_problems(self.qc)
        for problem in ("find section lacks {lens_model}", "find section lacks {cross_check_model}", "no verify tier for checkers"):
            self.assertNotIn(problem, problems)
        self.assertRegex(self.qc, r"`checker M-<n>`, dispatched with `model: \{verify_model\}`")

    def test_qc_traceability_scores_decisions_and_documentation_and_checks_only_what_matters(self):
        prefixes = ("traceability", "a met", "no doc", "one checker", "low")
        self.assertEqual([p for p in qc_flow_problems(self.qc) if p.startswith(prefixes)], [])
        broken = self.qc.replace("each\n     numbered decision the RD records", "each step").replace("A documentation check", "A check")
        broken = broken.replace("guessed `low` gets no checker", "guessed `low` gets a checker")
        problems = qc_flow_problems(broken)
        for problem in ("traceability skips the RD's numbered decisions", "no documentation check",
                        "low findings still get a checker each"):
            self.assertIn(problem, problems)

    def test_R16_T2_fr24_qc_names_the_lens_and_checker_briefs(self):
        self.assertIn(LENS_BRIEF_PATH, self.qc)
        self.assertIn(CHECKER_BRIEF_PATH, self.qc)

    def test_R16_T3_fr24_qc_passes_lenses_no_plan_rd_or_frd(self):
        find = qc_find_section(self.qc)
        self.assertTrue(find)
        for term in ("plan_path", "rd_path", "FRD"):
            self.assertNotIn(term, find)

    def test_R16_T4_fr26_qc_bounds_batches_retries_once_and_names_bookkeeping(self):
        self.assertRegex(self.qc, r"batches of at most 8\s+agents per message")
        for needed in ("QC FAILED: checker record for M-", "write_findings", "--stage qc", "render_findings",
                       "--section qc", "base_checkout"):
            self.assertIn(needed, self.qc)

    def test_R16_T5_fr15_qc_states_eight_lenses_and_the_skipped_sweep(self):
        self.assertIn("eight lenses", self.qc)
        self.assertIn("lens_waves: 2", self.qc)
        self.assertIn("no cross_check model configured", self.qc)

    def test_R16_T6_fr16_qc_uses_the_agreed_dispatch_descriptions(self):
        for description in QC_DESCRIPTIONS:
            self.assertIn(description, self.qc)

    def test_R16_T8_fr28_qc_takes_the_verdict_from_bookkeeping(self):
        self.assertIn("The verdict is bookkeeping's derived value; never adjust it.", self.qc)
        self.assertRegex(self.qc, r"qc_status`?\s+that\s+`write_findings`\s+printed, verbatim, into both\s+`## Verdict:` and the Section 1 `\*\*Overall status:\*\*`")

    def test_R16_T9_fr23_qc_writes_the_inventory_and_probes_under_tmp(self):
        self.assertIn("/tmp/qc-{run_id}/inventory.txt", self.qc)
        self.assertIn("/tmp/qc-{run_id}/probes/", self.qc)

    def test_R16_T10_fr34_no_informational_and_no_skeptic_in_qc(self):
        for text in (self.qc, self.agent):
            self.assertNotIn("Informational", text)
            self.assertNotIn("skeptic", text.lower())

    def test_R16_T11_fr29_report_keeps_its_eight_sections_and_test_case_format(self):
        self.assertFalse([p for p in qc_flow_problems(self.qc) if p.startswith("report sections changed")])
        self.assertIn("### Test Case M-", self.qc)

    def test_R16_T12_fr38_codex_rewritten_spans_are_intact(self):
        self.assertEqual(self.qc.count("## Synchronous Execution"), 1)
        self.assertEqual(self.agent.count("## Synchronous Execution"), 1)
        self.assertRegex(self.qc, NESTED_SENTENCE)

    def test_R16_T14_fr37_qc_files_are_contract_blind_and_vendor_neutral(self):
        for text in (self.qc, self.agent):
            self.assertEqual(qc_contract_terms(text), [])
            self.assertEqual(denied_words(text), [])

    def test_R16_T15_fr37_qc_agent_names_findings_json_and_keeps_write_and_edit_disallowed(self):
        self.assertIn("findings.json", self.agent)
        self.assertRegex(self.agent, r"Never write `findings\.json` directly")
        disallowed = section(self.agent, "## Disallowed Tools")
        self.assertIn("`Write`", disallowed)
        self.assertIn("`Edit`", disallowed)
        header = self.agent.split("\n---\n", 1)[0]
        self.assertEqual(len(re.findall(r"^description: ", header, re.M)), 1)
        self.assertNotRegex(header, r"^description: [|>]")

    def test_R16_T16_fr36_qc_sets_no_clock_limit_and_keeps_the_call_timeout(self):
        for term in ("wall-time", "minutes remain", "budget"):
            self.assertNotIn(term, self.qc)
        self.assertIn("600000", self.qc)

    def test_R16_T17_fr28_qc_flow_guard_fails_on_a_broken_copy(self):
        self.assertEqual(qc_flow_problems(self.qc), [])
        broken = self.qc.replace("{verify_model}", "") + "\n### Informational\n"
        problems = qc_flow_problems(broken)
        self.assertIn("no verify tier for checkers", problems)
        self.assertIn("Informational heading or label", problems)


class ConfigExampleGuards(unittest.TestCase):
    def test_R4_T30_fr10_config_example_has_null_cross_check_and_one_lens_wave(self):
        data = json.loads(read(TEMPLATES / "config.example.json"))
        self.assertIsNone(data["model_tiers"]["cross_check"])
        self.assertEqual(data["lens_waves"], 1)
        for tier in ("primary", "lens", "verify"):
            self.assertEqual(data["model_tiers"][tier], "default")

    def test_R4_T31_fr10_config_example_doc_names_checkers_and_stays_neutral(self):
        text = read(TEMPLATES / "config.example.json")
        data = json.loads(text)
        self.assertIn("checker", data["_doc"])
        self.assertNotIn("skeptic", data["_doc"])
        self.assertEqual([s for s in json_strings(data) if denied_words(s)], [])
        self.assertEqual(config_example_problems(text), [])

    def test_R2_T13_config_example_names_no_vendor_model_or_clock_limit(self):
        text = read(TEMPLATES / "config.example.json")
        self.assertIn("parallel_cases", text)
        self.assertEqual([s for s in json_strings(json.loads(text)) if denied_words(s)], [])
        self.assertEqual(clock_words(text), [])
        self.assertEqual(clock_words(text + " a 90 minute budget"), ["90", "budget"])

    def test_R4_T32_fr10_config_example_guard_fails_on_a_broken_copy(self):
        data = json.loads(read(TEMPLATES / "config.example.json"))
        data["_doc"] = data["_doc"].replace("checkers", "calibration skeptics")
        del data["lens_waves"]
        problems = config_example_problems(json.dumps(data))
        self.assertIn("_doc still names skeptics", problems)
        self.assertIn("missing lens_waves", problems)


class ContractCheckerGuards(unittest.TestCase):
    def setUp(self):
        self.agent = read(CONTRACT_CHECKER_AGENT)
        self.prompt = read(CONTRACT_CHECKER_PROMPT)

    def test_R18_T1_fr37_contract_checker_has_scalar_frontmatter_and_the_cfab_skill(self):
        self.assertEqual(frontmatter_problems(self.agent), [])
        self.assertRegex(self.agent, r"^---\nname: factory-contract-checker\n")

    def test_R18_T2_fr37_contract_checker_points_at_its_prompt(self):
        self.assertIn(CONTRACT_CHECKER_PROMPT_PATH, self.agent)
        self.assertTrue(CONTRACT_CHECKER_PROMPT.is_file())

    def test_R18_T3_fr37_prompt_names_the_command_role_actions_and_titles(self):
        for needed in ("add_contract_decision", "contract-checker", "`fix`", "`accept`", "`defer`",
                       "Dispute on", "Uncovered stub", "Contract changed after lock"):
            self.assertIn(needed, self.prompt)

    def test_R18_T4_fr37_prompt_writes_the_record_to_tmp(self):
        self.assertIn("/tmp/contract-{run_id}-{key}.json", self.prompt)

    def test_R18_T5_fr37_contract_checker_reads_its_inputs_and_leaves_the_worktree_alone(self):
        for text in (self.agent, self.prompt):
            for needed in ("test-contract.md", "Dispute", "progress.md", "plan", "RD"):
                self.assertIn(needed, text)
            self.assertRegex(text, r"(?i)worktree is read-only|read-only for the worktree|worktree.{0,40}never change")

    def test_R18_T6_fr37_contract_checker_names_no_vendor_or_model(self):
        for text in (self.agent, self.prompt):
            self.assertEqual(denied_words(text), [])
        self.assertEqual(denied_words(self.prompt + "\nUse opus.\n"), ["opus"])

    def test_R18_T10_fr38_contract_checker_prompt_has_no_client_mechanics(self):
        for term in ("run_in_background", "subagent_type", "depth-5"):
            self.assertNotIn(term, self.prompt)

    def test_R18_T11_fr38_frontmatter_guard_fails_on_a_block_scalar(self):
        broken = self.agent.replace(
            self.agent.split("\n")[2], "description: >\n  Rules on one contract item\n  of a factory run."
        )
        self.assertIn("description is not a single scalar line", frontmatter_problems(broken))


FACTORY_SKILL = SKILLS / "cfab-factory/SKILL.md"
CFAB_SKILL = SKILLS / "cfab/SKILL.md"
FACTORY_CONFIG = "~/.cfab/factory/config.json"


def shell_commands(text: str) -> list:
    """Every line joined with its backslash continuation lines."""
    commands, current = [], []
    for line in text.split("\n"):
        current.append(line)
        if not line.rstrip().endswith("\\"):
            commands.append("\n".join(current))
            current = []
    if current:
        commands.append("\n".join(current))
    return commands


def client_without_config(text: str) -> list:
    return [command for command in shell_commands(text) if "--client claude-code" in command and "--config" not in command]


def dispatch_block(skill_text: str, agent: str) -> str:
    match = re.search(rf"Use the {re.escape(agent)} subagent:.*?```", skill_text, re.S)
    return match.group(0) if match else ""


def skill_step(skill_text: str, start: str, end: str) -> str:
    match = re.search(rf"{re.escape(start)}(.*?){re.escape(end)}", skill_text, re.S)
    return match.group(1) if match else ""


class OrchestratorSkillGuards(unittest.TestCase):
    def setUp(self):
        self.skill = read(FACTORY_SKILL)
        self.step_1 = skill_step(self.skill, "1. **Load the factory context bundle.**", "2. **Resolve the repo branch.**")

    def test_R19_T1_fr11_step_1_resolves_tiers_through_resolve_models(self):
        flat = re.sub(r"\s*\\\n\s*", " ", self.step_1)
        self.assertIn(f"resolve_models --client claude-code --config {FACTORY_CONFIG}", flat)
        for placeholder in ("{primary_model}", "{lens_model}", "{verify_model}", "{cross_check_model}", "{lens_waves}"):
            self.assertIn(placeholder, self.step_1)
        self.assertRegex(re.sub(r"\s+", " ", self.step_1), r"`\"default\"` means omit the model parameter")
        self.assertRegex(re.sub(r"\s+", " ", self.step_1), r"null `cross_check` means no sweep")

    def test_R19_T2_fr11_step_1_stops_before_bootstrap_on_ok_false(self):
        flat = re.sub(r"\s+", " ", self.step_1)
        self.assertIn("On `ok: false`, stop the run here — no bootstrap — and print every entry of `errors`", flat)
        self.assertIn("print every entry of `warnings`", flat)

    def test_R19_T3_fr11_resume_resolves_models_first(self):
        resume = skill_step(self.skill, "### `resume` — Resume an interrupted run", "### `status`")
        flat = re.sub(r"\s*\\\n\s*", " ", resume)
        self.assertIn(f"resolve_models --client claude-code --config {FACTORY_CONFIG}", flat)
        self.assertLess(flat.index("resolve_models"), flat.index("re-dispatch"))
        self.assertIn("ok: false", flat)

    def test_R19_T4_fr45_bootstrap_carries_slugs_client_and_config(self):
        bootstrap = next(command for command in shell_commands(self.skill) if "factory_bookkeeping bootstrap" in command)
        for flag in ("--epic-slug", "--feature-slug", "--rd-slug", "--client claude-code", f"--config {FACTORY_CONFIG}"):
            self.assertIn(flag, bootstrap)

    def test_R19_T5_fr12_every_client_flag_has_a_config(self):
        self.assertEqual(client_without_config(self.skill), [])
        self.assertGreaterEqual(sum("--client claude-code" in c for c in shell_commands(self.skill)), 5)

    def test_R19_T6_fr12_client_config_guard_fails_on_a_broken_copy(self):
        post_triage = next(command for command in shell_commands(self.skill) if "factory_bookkeeping post_triage" in command)
        broken_command = post_triage.replace(f" \\\n      --config {FACTORY_CONFIG}", "")
        self.assertNotEqual(broken_command, post_triage)
        broken = self.skill.replace(post_triage, broken_command)
        reported = client_without_config(broken)
        self.assertEqual(len(reported), 1)
        self.assertIn("post_triage", reported[0])

    def test_R19_T7_fr37_agent_table_drops_the_time_limit_and_adds_the_contract_checker(self):
        table = [line for line in self.skill.split("\n") if line.startswith("| `factory-")]
        self.assertFalse([row for row in table if "90 min" in row])
        self.assertTrue([row for row in table if "`factory-contract-checker`" in row])

    def test_R19_T8_fr11_qc_dispatch_passes_lens_waves_and_cross_check_and_no_contract_term(self):
        block = qc_dispatch_block(self.skill)
        for needed in ("lens_waves", "cross_check_model", "test_config"):
            self.assertIn(needed, block)
        self.assertEqual(qc_contract_terms(block), [])

    def test_R19_T9_fr36_triage_dispatch_has_no_cross_check_or_time_figure(self):
        block = dispatch_block(self.skill, "factory-triage")
        self.assertIn("lens_model", block)
        self.assertIn("verify_model", block)
        for absent in ("cross_check_model", "minutes"):
            self.assertNotIn(absent, block)
        self.assertNotRegex(block, r"\b90\b")

    def test_R19_T10_fr37_step_9b_dispatches_contract_checkers(self):
        step = skill_step(self.skill, "9b. **Contract decisions.**", "10. **Post-QC bookkeeping.**")
        self.assertTrue(step)
        self.assertLess(self.skill.index("Use the factory-qc subagent:"), self.skill.index("9b. **Contract decisions.**"))
        flat = re.sub(r"\s+", " ", step)
        for needed in ("contract_items", "factory-contract-checker", "{verify_model", "batches of at most 8",
                       "retried once", "A second failure is printed in the step 15 summary"):
            self.assertIn(needed, flat)

    def test_R19_T11_fr11_tiers_go_to_the_right_agents(self):
        self.assertIn("model: {verify_model", dispatch_block(self.skill, "factory-init"))
        self.assertIn("model: {primary_model", dispatch_block(self.skill, "factory-stub-author"))
        self.assertIn("model: {primary_model", dispatch_block(self.skill, "factory-execute"))
        self.assertIn("model: {verify_model", dispatch_block(self.skill, "factory-contract-checker"))

    def test_R19_T12_fr13_skill_lists_findings_unpriced_models_and_the_skip_reason(self):
        tree = skill_step(self.skill, "## Pipeline Structure", "## Available Sub-Agents")
        self.assertIn("findings.json", tree)
        summary = skill_step(self.skill, "15. **Print summary**", "---")
        self.assertIn("unpriced_models", summary)
        self.assertIn("no_unit_tests_declared", self.skill)

    def test_R19_T13_fr42_v2_cleanup_calls_cfab_run_cleanup(self):
        cleanup = section(self.skill, "### `cleanup`")
        self.assertIn("cfab run cleanup {run_id}", cleanup)
        self.assertNotIn("factory_bookkeeping cleanup", cleanup)

    def test_R19_T14_fr37_cfab_skill_lists_findings_json_in_the_run_workspace(self):
        text = read(CFAB_SKILL)
        workspace = skill_step(text, "- **`~/.cfab/factory/runs/{run_id}/`**", "- **`~/.cfab/trees/")
        self.assertIn("`findings.json`", workspace)

    def test_R19_T15_fr44_record_factory_run_mirror_list_is_unchanged(self):
        text = re.sub(r"\s+", " ", read(CFAB_SKILL))
        self.assertIn("report artifacts (`triage-report.md`, `e2e.md`, `qc-report.md`, `DIFF.md`, "
                      "`test-contract.md`, `run-metrics.json` — only the ones that exist)", text)
        mirror = text.split("report artifacts (", 1)[1].split(")", 1)[0]
        self.assertNotIn("findings.json", mirror)


class StubAuthorAgentGuards(unittest.TestCase):
    def test_r17_stub_author_agent_points_at_its_prompt(self):
        self.assertIn(STUB_AUTHOR_PROMPT_PATH, read(AGENTS / "factory-stub-author.md"))

    def test_r17_stub_author_prompt_exists_beside_the_other_phase_prompts(self):
        self.assertTrue((PROMPTS / "stub-author.md").is_file())


DISPOSITION_SUMMARY_LINE = "{N} QC items not routed to triage — see QC report §4"
NOT_ROUTED_SUBHEADING = "### Not routed to triage"
REPORT_HEADINGS = [
    "## Verdict: clean | partial | unresolved",
    "## 1. Executive Summary",
    "## 2. Findings Disposition",
    "## 3. Fix Iterations",
    "## 4. Triage Delta Self-Verification",
    "## 5. Final Test State",
    "## 6. Manual Test Suite Revision Notes",
    "## 7. Items Requiring Human Judgment",
    "## 8. Items Triage Could Not Resolve",
    "## Action Items",
]
# The Codex adapter rewrites this bullet by regex; it must stay byte-identical.
BACKGROUND_RUN_BULLET = (
    "- You MUST NOT call the Bash tool with `run_in_background: true`. Run\n"
    "  every command in the foreground with an explicit `timeout`\n"
    "  parameter (hard ceiling 600000 ms / 10 minutes per call). The Phase\n"
    "  2.5 Agent fan-out is exempt — sub-agents are not Bash backgrounding.\n"
    "  Dispatch the self-check lenses and checkers in parallel batches of at\n"
    "  most 8 agents per message, and wait for every agent in a batch before\n"
    "  the next batch."
)
ITERATION_CAP_BULLET = "- You MUST NOT exceed 5 iterations of the fix-test loop. The cap is\n  hard."
SINGLE_LENS_PASS_BULLET = (
    "- You MUST NOT run the Phase 2.5 lens pass more than once per run.\n"
    "  Fixes made in response to self-verification findings are verified\n"
    "  by the configured checks only — never by a second lens pass."
)
PER_CALL_TIMEOUT = "hard ceiling 600000 ms / 10 minutes per call"
CLOCK_WORDS = re.compile(r"\b90\b|wall-time|minutes remain|budget", re.I)
NEEDS_DECISION_GROUNDS = (
    "a new dependency", "a schema migration", "a coordinated multi-service change", "an architectural redesign",
    "a product decision", "evidence that the checker misjudged",
)
TRIAGE_SECTIONS = ("triage-disposition", "triage-self-check", "triage-decisions", "triage-unresolved", "triage-actions")

BRIEFING_LINE = "Decisions needed: {N}  ({c} critical, {w} warning, {g} requirement gaps, {d} contract)"
REVIEW_COMMANDS = ("`decisions`", "`show decision N`", "`decide N <accept|fix|defer> [note]`")
DISPOSITIONS = ("`accept`", "`fix`", "`defer`")
SOURCE_TOKENS = (
    "triage §7", "triage §8", "triage action-items",
    "run-metrics disputes", "run-metrics uncovered", "run-metrics hash",
)
METRICS_READER_NAMES = (
    "run-metrics.json", "test-contract.md", "disputes", "contract_gate.missing", "contract_gate.hash_ok",
)
INVENTED_RUN_ID_PREFIXES = {"0a1b2c3d", "4e5f6a7b"}
LEGACY_REVIEW_HEADING = "## Legacy decision points (v1 and older runs)"
HARNESS_FLAG = "--client claude-code"


def section(text: str, heading_prefix: str):
    """The block from the first heading starting with ``heading_prefix`` to the next heading at its level or above."""
    level = len(heading_prefix) - len(heading_prefix.lstrip("#"))
    lines = text.split("\n")
    for index, line in enumerate(lines):
        if line.startswith(heading_prefix):
            body = [line]
            for later in lines[index + 1:]:
                match = re.match(r"^(#{1,6}) ", later)
                if match and len(match.group(1)) <= level:
                    break
                body.append(later)
            return "\n".join(body)
    return None


def section_outside_fences(text: str, heading_prefix: str):
    """Like ``section``, but a heading inside a fenced block (a template's ``## ...`` line) does not end it."""
    level = len(heading_prefix) - len(heading_prefix.lstrip("#"))
    lines = text.split("\n")
    for index, line in enumerate(lines):
        if line.startswith(heading_prefix):
            body = [line]
            fenced = False
            for later in lines[index + 1:]:
                if re.match(r"^\s*```", later):
                    fenced = not fenced
                match = None if fenced else re.match(r"^(#{1,6}) ", later)
                if match and len(match.group(1)) <= level:
                    break
                body.append(later)
            return "\n".join(body)
    return None


def legacy_review_section(text: str) -> str:
    return section_outside_fences(text, LEGACY_REVIEW_HEADING) or ""


def review_denied_words(text: str) -> list:
    # The rerun tier step must pass the harness id to resolve_models; nothing else may name one.
    return denied_words(text.replace(HARNESS_FLAG, "--client"))


def fenced_block_after(text: str, heading: str):
    start = text.find(heading)
    if start < 0:
        return None
    opening = text.find("```markdown\n", start)
    if opening < 0:
        return None
    body_start = opening + len("```markdown\n")
    closing = text.find("\n```", body_start)
    return text[body_start:closing] if closing >= 0 else None


def clock_words(text: str) -> list:
    return sorted({match.group(0).lower() for match in CLOCK_WORDS.finditer(text)})


def report_format_problems(text: str) -> list:
    block = fenced_block_after(text, "## Triage Report Format")
    if block is None:
        return ["no embedded triage report format"]
    problems = []
    headings = [line for line in block.split("\n") if line.startswith("## ")]
    if headings != REPORT_HEADINGS:
        problems.append(f"report ## headings changed: {headings}")
    section_2 = block.split("## 2. Findings Disposition", 1)[-1].split("## 3. ", 1)[0]
    if DISPOSITION_SUMMARY_LINE not in section_2:
        problems.append("the section 2 summary line is missing")
    section_4 = block.split("## 4. Triage Delta Self-Verification", 1)[-1].split("## 5. ", 1)[0]
    if NOT_ROUTED_SUBHEADING not in section_4:
        problems.append("the section 4 Not routed to triage sub-heading is missing")
    if "### Informational (not acted on)" in block:
        problems.append("the retired Informational sub-heading is back")
    if "**Overall status:**" not in block:
        problems.append("the **Overall status:** line is missing")
    return problems


def unexpected_run_id_prefixes(text: str) -> list:
    return sorted(set(re.findall(r"\b[0-9a-fA-F]{8}\b", text)) - INVENTED_RUN_ID_PREFIXES)


class TriageRouteGuards(unittest.TestCase):
    def setUp(self):
        self.triage = read(PROMPTS / "triage.md")
        self.agent = read(AGENTS / "factory-triage.md")
        self.phase_25 = section(self.triage, "### Phase 2.5")
        self.phase_3 = section(self.triage, "### Phase 3")

    def test_R17_T1_ac21_no_clock_wording_in_triage(self):
        for text in (self.triage, self.agent):
            self.assertEqual(clock_words(text), [])

    def test_R17_T2_ac21_clock_guard_fails_on_a_broken_copy(self):
        broken = self.triage + "\nYou MUST NOT exceed the 90-minute wall-time budget.\n"
        self.assertEqual(clock_words(broken), ["90", "budget", "wall-time"])

    def test_R17_T3_ac21_termination_reasons_are_exactly_three(self):
        line = next(line for line in self.triage.splitlines() if "**Termination reason:**" in line)
        self.assertEqual(re.findall(r'"([a-z-]+)"', line), ["all-fixed", "iteration-cap", "no-progress"])
        self.assertNotIn("wall-time", line)

    def test_R17_T4_fr36_phase_25_skips_only_without_commits(self):
        skip = self.phase_25.split("2. **Compute", 1)[0]
        self.assertIn("only when you made no commits", skip)
        self.assertNotRegex(skip, r"minute|remain")

    def test_R17_T5_fr36_self_check_runs_four_lenses_and_a_checker_per_finding(self):
        for letter in "ABCD":
            self.assertIn(f"self-check lens {letter}", self.phase_25)
        self.assertIn("{lens_model}", self.phase_25)
        self.assertIn("prompt_templates/lens.md", self.phase_25)
        self.assertIn("self-check checker M-", self.phase_25)
        self.assertIn("{verify_model}", self.phase_25)
        self.assertIn("prompt_templates/checker.md", self.phase_25)
        self.assertIn("one checker per merged finding whose impact guess is\n   `critical`, `high` or `medium`", self.phase_25)
        self.assertIn('"check": null', self.phase_25)
        self.assertRegex(self.phase_25, r"batches of at most 8\s+agents per message")
        self.assertNotIn("cross-check sweep", self.triage)
        self.assertNotIn("{cross_check_model}", self.triage)

    def test_R17_T6_fr36_self_check_writes_twice_and_allows_one_extra_iteration(self):
        self.assertGreaterEqual(self.phase_25.count("write_findings --stage triage"), 2)
        self.assertIn("cumulative", self.phase_25)
        self.assertIn("AT MOST ONE", self.phase_25)
        self.assertRegex(self.phase_25, r"fewer than 5 iterations have been used")
        self.assertRegex(self.phase_25, r"verified by the configured checks only")

    def test_R17_T7_ac21_kept_constraints_appear_exactly_once(self):
        for kept in (ITERATION_CAP_BULLET, SINGLE_LENS_PASS_BULLET, PER_CALL_TIMEOUT, BACKGROUND_RUN_BULLET):
            self.assertEqual(self.triage.count(kept), 1, kept)
        self.assertEqual(sentence_count(self.triage, STUB_TAG_SENTENCE), 1)

    def test_R17_T8_ac19_no_info_grade_in_triage(self):
        for text in (self.triage, self.agent):
            self.assertNotRegex(text, r"\bInfo\b|\bInformational\b")

    def test_R17_T9_ac19_nothing_forbids_touching_a_finding_or_reverting_scope(self):
        for retired in ("touch in passing", "MUST NOT auto-revert scope-creep", "flag_only"):
            self.assertNotIn(retired, self.triage)
        self.assertNotIn("skeptic", self.triage.lower())

    def test_R17_T10_fr34_triage_works_from_the_triage_route(self):
        self.assertIn("every item\n   with `route: triage` in findings.json", self.triage)
        self.assertIn("never writes findings.json and never changes a route", re.sub(r"\s+", " ", self.triage))

    def test_R17_T11_fr34_rubric_attempts_every_item_with_listed_grounds(self):
        flat = re.sub(r"\s+", " ", self.triage)
        for state in ("fixed", "attempted_unsuccessful", "needs_decision"):
            self.assertIn(f"`{state}`", flat)
        for ground in NEEDS_DECISION_GROUNDS:
            self.assertIn(ground, flat)
        self.assertIn("Attempt every item", flat)

    def test_R17_T12_fr35_phase_3_dispatches_unresolved_checkers_and_one_outcomes_call(self):
        self.assertIn("unresolved checker F-", self.phase_3)
        self.assertIn("{verify_model}", self.phase_3)
        self.assertIn("triage_outcomes", self.phase_3)
        self.assertRegex(self.phase_3, r"call, once")

    def test_R17_T13_fr34_report_keeps_its_headings_and_carries_the_new_lines(self):
        self.assertEqual(report_format_problems(self.triage), [])

    def test_R17_T14_fr34_report_guard_fails_on_broken_copies(self):
        for old, new, expected in (
            ("## 7. Items Requiring Human Judgment", "## 7. Decisions", "report ## headings changed"),
            ("— see QC report §4", "- see QC report §4", "the section 2 summary line is missing"),
            (NOT_ROUTED_SUBHEADING + "\n", "", "the section 4 Not routed to triage sub-heading is missing"),
        ):
            with self.subTest(change=old):
                problems = report_format_problems(self.triage.replace(old, new, 1))
                self.assertTrue(any(problem.startswith(expected) for problem in problems), problems)

    def test_r23_report_guard_fails_on_a_renamed_added_or_renumbered_heading(self):
        for old, new in (
            ("## 7. Items Requiring Human Judgment", "## 7. Decisions"),
            ("## Action Items", "## 9. Extras\n\n## Action Items"),
            ("## 5. Final Test State", "## 6. Final Test State"),
        ):
            with self.subTest(change=new):
                self.assertTrue(report_format_problems(self.triage.replace(old, new, 1)))

    def test_r23_report_guard_fails_without_the_em_dash_or_section_mark(self):
        for old, new in (("— see QC report §4", "- see QC report §4"), ("QC report §4", "QC report section 4")):
            with self.subTest(change=new):
                self.assertIn(
                    "the section 2 summary line is missing",
                    report_format_problems(self.triage.replace(old, new)),
                )

    def test_R17_T15_fr34_report_sections_and_verdict_come_from_bookkeeping(self):
        for name in TRIAGE_SECTIONS:
            self.assertIn(name, self.triage)
        self.assertRegex(re.sub(r"\s+", " ", self.triage),
                         r"The verdict heading and the `\*\*Overall status:\*\*` line carry `triage_outcomes`' `triage_status`")

    def test_R17_T16_fr37_triage_agent_describes_the_new_flow(self):
        self.assertIn("triage_outcomes", self.agent)
        self.assertIn("unresolved checker", self.agent)
        self.assertRegex(self.agent, r"Never write `findings\.json` or a recommendation")
        header = self.agent.split("\n---\n", 1)[0]
        self.assertEqual(len(re.findall(r"^description: ", header, re.M)), 1)
        self.assertNotRegex(header, r"^description: [|>]")
        self.assertEqual(self.agent.count("## Synchronous Execution"), 1)
        self.assertIn("NEVER call the Bash tool with `run_in_background: true`.", section(self.agent, "## Synchronous Execution"))

    def test_r23_triage_agent_is_reconciled(self):
        self.assertNotIn("classify every finding", self.agent)
        self.assertNotRegex(self.agent, r"\bInformational\b")
        self.assertIn("route: triage", self.agent)
        self.assertIsNotNone(section(self.agent, "## Synchronous Execution"))

    def test_r23_codex_rewritten_bullet_and_stub_tag_sentence_are_intact(self):
        self.assertEqual(self.triage.count(BACKGROUND_RUN_BULLET), 1)
        self.assertEqual(sentence_count(self.triage, STUB_TAG_SENTENCE), 1)
        self.assertRegex(self.triage, NESTED_SENTENCE)

    def test_fr37_triage_files_name_no_vendor_or_model(self):
        for text in (self.triage, self.agent):
            self.assertEqual(denied_words(text), [])


class RiderBReviewGuards(unittest.TestCase):
    # The decision content now belongs to the legacy path; the prefix and vendor guards still read the whole file.
    def setUp(self):
        self.review = read(SKILLS / "cfab-review/SKILL.md")
        self.legacy = legacy_review_section(self.review)

    def test_r23_review_carries_the_briefing_line(self):
        self.assertIn(BRIEFING_LINE, self.legacy)

    def test_r23_review_carries_the_three_commands(self):
        for command in REVIEW_COMMANDS:
            with self.subTest(command=command):
                self.assertIn(command, self.legacy)

    def test_r23_review_carries_the_three_dispositions(self):
        for disposition in DISPOSITIONS:
            with self.subTest(disposition=disposition):
                self.assertIn(disposition, self.legacy)

    def test_r23_review_carries_the_decisions_section_heading(self):
        self.assertIn("## Decisions (", self.legacy)

    def test_r23_review_carries_the_six_source_tokens(self):
        for token in SOURCE_TOKENS:
            with self.subTest(token=token):
                self.assertIn(token, self.legacy)

    def test_r23_review_names_the_measurement_readers(self):
        for name in METRICS_READER_NAMES:
            with self.subTest(name=name):
                self.assertIn(name, self.legacy)

    def test_r23_review_excludes_informational_items(self):
        self.assertRegex(self.legacy, re.compile(r"Informational items are never decisions", re.I))

    def test_r23_review_never_acts_on_a_decision_unprompted(self):
        self.assertRegex(self.legacy, re.compile(r"never act on a decision unprompted", re.I))

    def test_r23_review_quotes_only_invented_run_id_prefixes(self):
        self.assertEqual(unexpected_run_id_prefixes(self.review), [])

    def test_r23_run_id_guard_fails_on_a_planted_prefix(self):
        planted = self.review + "\n| \"9f8e7d6c\" | Run select |\n"
        self.assertEqual(unexpected_run_id_prefixes(planted), ["9f8e7d6c"])

    def test_r23_review_names_no_vendor_or_model(self):
        self.assertEqual(review_denied_words(self.review), [])


if __name__ == "__main__":
    unittest.main()
