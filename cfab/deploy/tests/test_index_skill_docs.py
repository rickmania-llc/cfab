"""The /cfab-index skill, its two agents and the documents that describe or hand off to them."""

from __future__ import annotations

import re
import unittest
from pathlib import Path

DEPLOY = Path(__file__).resolve().parents[1]
SKILLS = DEPLOY / "claude-skills"
AGENTS = DEPLOY / "claude-agents"
GATEWAY = SKILLS / "cfab" / "SKILL.md"
KNOWLEDGE_INDEX = AGENTS / "knowledge-index.md"
MAPPER = AGENTS / "index-mapper.md"
FINALIZER = AGENTS / "index-finalizer.md"
TEMPLATES = DEPLOY / "cfab" / "templates" / "meta"
SPELLING = "### Portable Spelling"
SKILL = SKILLS / "cfab-index" / "SKILL.md"
KNOWLEDGE = SKILLS / "cfab-knowledge" / "SKILL.md"
SKILLS_README = SKILLS / "README.md"
LEGACY_COMMANDS = ("add", "run", "finalize", "status", "reset", "list", "init", "remove")
EXCLUDE_OPTION = re.compile(r"--(?:add|remove|set)-exclude((?:\s+[^\s`|\]]+)*)")


def _read(test: unittest.TestCase, path: Path) -> str:
    if not path.is_file():
        test.fail(f"{path.relative_to(DEPLOY.parent.parent)} does not exist")
    return path.read_text(encoding="utf-8")


def _rows(text: str, start: str) -> list[str]:
    return [ln for ln in text.splitlines() if ln.startswith(start)]


def _paragraph(text: str, start: str) -> str:
    rest = text[text.index(start):]
    end = rest.find("\n\n")
    return rest if end < 0 else rest[:end]


def _bullet(text: str, start: str) -> str:
    rest = text[text.index(start):]
    end = re.search(r"\n(?:- |\n|#)", rest)
    return rest if end is None else rest[: end.start()]


def _sentences(text: str) -> list[str]:
    return re.split(r"(?<=[.!?])\s+", " ".join(text.split()))


def _frontmatter(text: str) -> tuple[dict, list[str]]:
    """The top-level keys of the frontmatter, their raw values, and its raw lines."""
    lines = text.split("\n")
    assert lines[0] == "---", "no frontmatter"
    end = lines.index("---", 1)
    raw = lines[1:end]
    keys: dict = {}
    current = None
    for line in raw:
        if line.startswith("  - ") and current is not None:
            keys[current] = (keys[current] or []) + [line[4:].strip()]
        elif ":" in line and not line.startswith(" "):
            current, _, value = line.partition(":")
            keys[current] = value.strip() or None
    return keys, raw


def _body(text: str) -> str:
    lines = text.split("\n")
    return "\n".join(lines[lines.index("---", 1) + 1:])


def _section(text: str, heading: str) -> str:
    """From *heading* to the next heading of the same or a higher level, outside fences."""
    level = len(heading) - len(heading.lstrip("#"))
    lines = text.split("\n")
    start = lines.index(heading)
    fenced = False
    for i in range(start + 1, len(lines)):
        if lines[i].lstrip().startswith("```"):
            fenced = not fenced
        if not fenced and re.match(r"^#{1,%d} " % level, lines[i]):
            return "\n".join(lines[start:i])
    return "\n".join(lines[start:])


def _first_fence_after(text: str, heading: str) -> str:
    rest = text[text.index(heading + "\n"):]
    match = re.search(r"^([ \t]*)```[^\n]*\n.*?^\1```[ \t]*$", rest, re.M | re.S)
    assert match, f"no fenced block after {heading!r}"
    return match.group(0)


def _claude_command_lines(text: str) -> list[str]:
    """The lower-case word used as a command: a fenced line, a code span, or followed by an option."""
    found = []
    fenced = False
    for line in text.splitlines():
        if line.lstrip().startswith("```"):
            fenced = not fenced
            continue
        if fenced and re.match(r"^\s*(?:\$\s*)?claude(?:\s|$)", line):
            found.append(line)
    found += re.findall(r"`claude(?:\s[^`]*)?`", text)
    found += re.findall(r"\bclaude\s+--?[a-z]", text)
    return found


def _bad_exclude_examples(text: str) -> list[str]:
    bad = []
    for match in EXCLUDE_OPTION.finditer(text):
        words = match.group(1).split()
        if words and not (words[0].startswith("-") or words[0].startswith("PATTERN")):
            bad.append(match.group(0))
    return bad


class AgentChecks:
    """Checks the two worker agents share."""

    def assert_frontmatter(self, text: str, stem: str) -> dict:
        keys, raw = _frontmatter(text)
        self.assertEqual(keys.get("name"), stem)
        (line,) = [ln for ln in raw if ln.startswith("description:")]
        value = line[len("description:"):].strip()
        self.assertTrue(value.startswith('"') and value.endswith('"') and len(value) > 2, value)
        self.assertNotIn('"', value[1:-1])
        self.assertNotIn("\\", value)
        self.assertIn("cfab", keys.get("skills") or [])
        for key in ("tools", "model", "permissionMode"):
            self.assertNotIn(key, keys)
        return keys

    def assert_citing_source(self, text: str) -> None:
        for needle in ("project-id:path/inside/repo", "Citing source", "cfab project path"):
            self.assertIn(needle, text)
        self.assertNotIn("{project-path}", text)

    def assert_no_forbidden(self, text: str) -> None:
        self.assertNotIn("--dangerously-skip-permissions", text)
        self.assertEqual(_claude_command_lines(text), [])
        self.assertNotIn("python -m", text)
        self.assertNotIn("python -c", text)
        self.assertEqual(_bad_exclude_examples(text), [])


class GatewaySkillTests(unittest.TestCase):
    def setUp(self):
        self.text = _read(self, GATEWAY)

    def test_R3_T1_progress_bullet_describes_the_skipped_report(self):
        bullet = _bullet(self.text, "- `index progress <project_id>`")
        for word in ("skipped", "named_index_md", "backslash_in_name", "top_count", "20"):
            self.assertIn(word, bullet)

    def test_R3_T2_older_codemap_rows_name_invalid_path_and_dotdot(self):
        for verb in ("index update-codemap", "index refine-codemap", "index prune-codemap"):
            rows = _rows(self.text, f"| `{verb} ")
            self.assertEqual(len(rows), 1, verb)
            self.assertIn("invalid_path", rows[0], verb)
            self.assertIn("..", rows[0], verb)
        self.assertIn("root", _rows(self.text, "| `index prune-codemap ")[0])

    def test_R3_T3_write_node_and_finalize_rows_name_the_new_refusals(self):
        (write_row,) = _rows(self.text, "| `index write-node ")
        self.assertIn("skipped", write_row)
        self.assertIn("machine_path", write_row)
        (finalize_row,) = _rows(self.text, "| `index finalize ")
        self.assertIn("machine_path", finalize_row)

    def test_R3_T4_initial_index_paragraph_gives_the_portable_spellings(self):
        paragraph = _paragraph(self.text, "**The initial-index verbs.**")
        self.assertIn("$HOME/", paragraph)
        self.assertIn("project-id:path", paragraph)
        sentences = [
            s for s in _sentences(paragraph)
            if "index update-codemap" in s and "index refine-codemap" in s and "no such check" in s
        ]
        self.assertTrue(sentences, "no sentence says the two older verbs make no such check")

    def test_R3_T5_no_banned_string_in_the_changed_passages(self):
        # The factory guards need "report artifacts (" in section 5, so only the changed passages are held to it.
        passages = [
            _bullet(self.text, "- `index progress <project_id>`"),
            _paragraph(self.text, "**The initial-index verbs.**"),
        ] + [
            _rows(self.text, f"| `{verb} ")[0]
            for verb in ("index update-codemap", "index refine-codemap", "index prune-codemap",
                         "index write-node", "index finalize")
        ]
        for passage in passages:
            for banned in ("report artifacts (", "@@", "conflict token", "python -m", "python -c"):
                self.assertNotIn(banned, passage)
        for banned in ("@@", "conflict token", "python -m", "python -c"):
            self.assertNotIn(banned, self.text)

class MapperTests(AgentChecks, unittest.TestCase):
    def setUp(self):
        self.text = _read(self, MAPPER)

    def test_R4_T1_frontmatter(self):
        self.assert_frontmatter(self.text, "index-mapper")

    def test_R4_T2_code_map_format_equals_knowledge_index(self):
        theirs = _first_fence_after(_read(self, KNOWLEDGE_INDEX), "### Code-Map Format")
        self.assertEqual(_first_fence_after(self.text, "### Code-Map Format"), theirs)

    def test_R4_T3_names_the_commands_and_fields_of_its_steps(self):
        self.assertTrue(re.search(r"cfab index next \S+ --unit", self.text))
        for needle in ("cfab index write-node", "cfab show code-map", "child_nodes", "cfab project path",
                       "on_baseline"):
            self.assertIn(needle, self.text)

    def test_R4_T4_machine_path_handling_and_its_limit(self):
        for needle in ("machine_path", "details.tokens", "$HOME/"):
            self.assertIn(needle, self.text)
        limit = [s for s in _sentences(self.text) if re.search(r"\bthree\b", s, re.I) and "write" in s]
        self.assertTrue(limit, "no sentence states the limit of three writes of one directory")

    def test_R4_T5_citing_source_block(self):
        self.assert_citing_source(self.text)

    def test_R4_T6_no_maintenance_verb_and_no_forbidden_string(self):
        self.assertNotIn("index update-codemap", self.text)
        self.assertNotIn("index refine-codemap", self.text)
        self.assert_no_forbidden(self.text)



def _level_two(text: str) -> list[str]:
    return [ln.rstrip() for ln in text.splitlines() if ln.startswith("## ") and "Template Usage Notes" not in ln]


class FinalizerTests(AgentChecks, unittest.TestCase):
    def setUp(self):
        self.text = _read(self, FINALIZER)

    def test_R5_T1_frontmatter_names_both_tasks(self):
        keys = self.assert_frontmatter(self.text, "index-finalizer")
        for needle in ("orientation", "finalize", "/cfab-index"):
            self.assertIn(needle, keys["description"])

    def test_R5_T2_names_both_verbs_the_four_options_fd3_and_the_limit(self):
        for needle in ("cfab index orient", "cfab index finalize", "--overview-file", "--tech-stack-file",
                       "--description", "--components-json", "/dev/fd/3"):
            self.assertIn(needle, self.text)
        self.assertTrue("8,000" in self.text or "8000" in self.text)

    def test_R5_T3_machine_path_handling(self):
        for needle in ("machine_path", "details.tokens", "$HOME/"):
            self.assertIn(needle, self.text)

    def test_R5_T4_overview_outline_equals_the_template(self):
        block = _first_fence_after(self.text, "### Overview Outline")
        self.assertEqual(_level_two(block), _level_two(_read(self, TEMPLATES / "overview.md")))

    def test_R5_T5_tech_stack_outline_equals_the_template(self):
        block = _first_fence_after(self.text, "### Tech-Stack Outline")
        self.assertEqual(_level_two(block), _level_two(_read(self, TEMPLATES / "tech-stack.md")))

    def test_R5_T6_spelling_rule_is_the_mappers_word_for_word(self):
        self.assertEqual(_section(self.text, SPELLING), _section(_read(self, MAPPER), SPELLING))

    def test_R5_T7_citing_source_block(self):
        self.assert_citing_source(self.text)

    def test_R5_T8_composes_no_index_json_keys_and_no_forbidden_string(self):
        self.assertNotIn('"files"', self.text)
        self.assertNotIn('"systems"', self.text)
        self.assert_no_forbidden(self.text)



class SkillFrameTests(unittest.TestCase):
    def setUp(self):
        self.text = _read(self, SKILL)

    def test_R6_T1_frontmatter(self):
        keys, raw = _frontmatter(self.text)
        self.assertEqual(keys.get("name"), "cfab-index")
        self.assertEqual(keys.get("name"), SKILL.parent.name)
        (line,) = [ln for ln in raw if ln.startswith("description:")]
        value = line[len("description:"):].strip()
        self.assertTrue(value.startswith('"') and value.endswith('"'), value)
        self.assertNotIn('"', value[1:-1])
        self.assertLessEqual(len(value[1:-1]), 1536)
        self.assertIn("initial index", value)
        self.assertEqual(keys.get("allowed-tools"), "Bash(cfab *)")
        for key in ("disable-model-invocation", "context", "model"):
            self.assertNotIn(key, keys)

    def test_R6_T2_worker_cap_default_and_range(self):
        self.assertIn("--workers", self.text)
        self.assertRegex(self.text, r"default(?: is)? 4\b")
        self.assertRegex(self.text, r"\b1 to 8\b")

    def test_R6_T3_no_forbidden_string_or_legacy_command(self):
        for banned in ("--dangerously-skip-permissions", "metaIndex.json", "--max-dirs", "--max-files",
                       "python -m", "python -c"):
            self.assertNotIn(banned, self.text)
        self.assertEqual(_claude_command_lines(self.text), [])
        for command in LEGACY_COMMANDS:
            self.assertNotIn(f"cfab-index {command}", self.text)

    def test_R6_T4_body_has_no_argument_placeholder(self):
        self.assertNotIn("$ARGUMENTS", _body(self.text))

    def test_R6_T5_only_PATTERN_follows_an_exclusion_option(self):
        for path in (SKILL, MAPPER, FINALIZER, KNOWLEDGE):
            self.assertEqual(_bad_exclude_examples(_read(self, path)), [], path.name)

    def test_F6_settings_rules_cover_only_the_verbs_a_run_calls(self):
        permissions = _section(self.text, "## Permissions")
        rules = set(re.findall(r'"Bash\(cfab ([^)]*?) \*\)"', permissions))
        self.assertEqual(rules, {"list", "show", "project path", "index progress", "index next",
                                 "index write-node", "index orient", "index finalize", "index fail"})
        self.assertIn("Never suggest `Bash(cfab *)`", permissions)



NEGATION = re.compile(r"\b(?:no|not|nothing|never)\b", re.I)


class SkillPlanTests(unittest.TestCase):
    def setUp(self):
        self.text = _read(self, SKILL)

    def test_R7_T1_lookup_and_registration_with_its_refusals(self):
        for needle in ("cfab list projects", "cfab register-project", "--id", "--name", "already_registered",
                       "id_taken", "invalid_id", "not_a_git_work_tree", "cfab unarchive-project"):
            self.assertIn(needle, self.text)

    def test_R7_T2_plan_sources_and_the_configure_call(self):
        for needle in ("cfab index progress", "plan.exclude_source", "excluded", "skipped", "warnings",
                       "cfab index configure", "--add-exclude", "--remove-exclude", "--set-exclude",
                       "--clear-excludes", "--excludes-from-machine"):
            self.assertIn(needle, self.text)

    def test_R7_T3_no_worker_before_the_go_ahead(self):
        found = [
            s for s in _sentences(self.text)
            if re.search(r"go[- ]ahead", s, re.I) and re.search(r"dispatch|worker", s, re.I) and NEGATION.search(s)
        ]
        self.assertTrue(found, "no sentence says no worker is dispatched before the go-ahead")

    def test_R7_T4_no_pattern_of_its_own(self):
        found = [
            s for s in _sentences(self.text)
            if "pattern" in s.lower() and re.search(r"\bown\b", s) and NEGATION.search(s)
        ]
        self.assertTrue(found, "no sentence says the skill adds no pattern of its own")



class SkillStateTests(unittest.TestCase):
    def setUp(self):
        self.text = _read(self, SKILL)

    def test_R8_T1_names_every_state_and_reason_it_explains(self):
        for needle in ("needs_reset", "plan_unavailable", "project_unresolved", "no_commit", "baseline_unavailable",
                       "git_failed", "exclude_list_missing", "run_state_present", "files_mismatch",
                       "index_json_unreadable", "on_baseline", "in_progress", "LOCK_TIMEOUT"):
            self.assertIn(needle, self.text)

    def test_R8_T2_confirmed_reset_follows_the_users_confirmation(self):
        found = [s for s in _sentences(self.text) if "index reset" in s and "--confirm" in s]
        self.assertTrue(found, "no sentence names the confirmed reset")
        for sentence in found:
            rest = sentence.replace("--confirm", "")
            self.assertTrue(re.search(r"confirm|\byes\b", rest, re.I), sentence)

    def test_R8_T3_names_plan_available(self):
        self.assertIn("plan.available", self.text)

    def test_R8_T4_reset_procedure_starts_unconfirmed(self):
        self.assertIn("confirmation_required", self.text)



class SkillLoopTests(unittest.TestCase):
    def setUp(self):
        self.text = _read(self, SKILL)

    def test_R9_T1_names_the_loop_command_states_agents_and_measures(self):
        self.assertTrue(re.search(r"cfab index next \S+ --batch \S+(?: [^`\n]*)? --summary", self.text))
        for needle in ("needs_orientation", "units", "finalize", "complete", "needs_reset", "index-mapper",
                       "index-finalizer", "directory_count", "cfab index fail"):
            self.assertIn(needle, self.text)

    def test_R9_T2_index_fail_only_when_the_user_gives_it_up(self):
        found = [s for s in _sentences(self.text)
                 if "index fail" in s and re.search(r"\bonly\b", s) and "give it up" in s.lower()]
        self.assertTrue(found, "no sentence says index fail runs only for give it up")

    def test_R9_T3_waits_for_every_worker_of_a_round(self):
        found = [s for s in _sentences(self.text)
                 if re.search(r"\bwait", s, re.I) and re.search(r"\b(?:every|all)\b", s) and "round" in s]
        self.assertTrue(found, "no sentence says the skill waits for every worker of a round")

    def test_R9_T4_three_answers_for_stuck_units(self):
        lower = self.text.lower()
        for answer in ("leave it", "give it up", "try again now"):
            self.assertIn(answer, lower)



class SkillReportTests(unittest.TestCase):
    def setUp(self):
        self.text = _read(self, SKILL)

    def test_R10_T1_orientation_stored_and_the_next_steps(self):
        self.assertIn("orientation_stored", self.text)
        found = [s for s in _sentences(self.text) if "/cfab-knowledge" in s and "explore" in s and "add" in s]
        self.assertTrue(any(
            s.index("/cfab-knowledge") < s.index("explore") < s.index("add", s.index("explore")) for s in found
        ), "no sentence names /cfab-knowledge, then explore, then add")

    def test_R10_T2_semantic_search_waits_for_a_rebuild_the_user_runs(self):
        self.assertTrue([s for s in _sentences(self.text) if "cfab rebuild" in s and "semantic" in s])
        fenced = False
        for line in self.text.splitlines():
            if line.lstrip().startswith("```"):
                fenced = not fenced
                continue
            if fenced:
                self.assertFalse(line.strip().startswith("cfab rebuild"), line)



SKILL_NAME = re.compile(r"(?<![\w-])cfab-index(?![\w-])")


class KnowledgeHandOffTests(unittest.TestCase):
    def setUp(self):
        self.text = _read(self, KNOWLEDGE)

    def section(self) -> str:
        self.assertIn("### Initial Index", self.text.split("\n"))
        return _section(self.text, "### Initial Index")

    def test_R11_T1_frontmatter_unchanged(self):
        keys, _ = _frontmatter(self.text)
        self.assertEqual(keys.get("disable-model-invocation"), "true")
        self.assertEqual(keys.get("allowed-tools"), "Bash(cfab *)")

    def test_R11_T2_freshness_values_include_not_indexed(self):
        self.assertIn("not-indexed", self.text)

    def test_R11_T3_initial_index_section_before_index_domain(self):
        lines = self.text.split("\n")
        self.assertIn("### Initial Index", lines)
        self.assertLess(lines.index("### Initial Index"), lines.index("### Index Domain"))
        section = self.section()
        self.assertRegex(section, r"no projects")
        self.assertRegex(section, r"not registered")
        self.assertRegex(section, r"not `?complete`?")
        self.assertIn("cfab index progress", section)

    def test_R11_T4_skill_named_only_inside_the_section(self):
        section = self.section()
        self.assertIsNone(SKILL_NAME.search(self.text.replace(section, "")))
        self.assertIn("/cfab-index", section)
        for line in section.split("\n")[1:]:
            self.assertFalse(line.startswith("#"), line)

    def test_R11_T5_retired_sentences_are_gone(self):
        self.assertNotIn("separate setup step outside this orchestrator's scope", self.text)
        self.assertNotIn("Run initial index first", self.text)

    def test_R11_T6_index_update_requires_complete(self):
        start = self.text.index("**Index Update**")
        block = self.text[start:self.text.index("**Index Refine**", start)]
        precondition = [ln for ln in block.splitlines() if "Precondition" in ln]
        self.assertTrue(precondition and "complete" in precondition[0], precondition)
        self.assertNotIn("git_commit", block.split("2.", 1)[0])

    def test_R11_T7_actions_menu_lists_init(self):
        self.assertIn("init, update, refine, diff, status", self.text)



class SkillsReadmeTests(unittest.TestCase):
    def test_R14_T3_lists_the_skill_counts_twenty_and_names_the_unflagged_orchestrator(self):
        text = _read(self, SKILLS_README)
        self.assertIn("cfab-index/", text)
        self.assertIn("/cfab-index", text)
        self.assertRegex(text, r"\b(?:twenty-one|21)\b")
        self.assertNotIn("fourteen", text.lower())
        conventions = _section(text, "## Frontmatter conventions")
        self.assertIn("cfab-index", conventions)
        self.assertIn("disable-model-invocation", conventions)


if __name__ == "__main__":
    unittest.main()
