"""The cfab skill and the data-system document describe the index engine's verbs."""

from __future__ import annotations

import re
import unittest
from pathlib import Path

DEPLOY = Path(__file__).resolve().parents[1]
SKILL = DEPLOY / "claude-skills" / "cfab" / "SKILL.md"

STARTER = {
    "node_modules", ".git", "__pycache__", ".venv", "venv", ".pytest_cache", ".nyc_output",
    "coverage", ".next", ".nuxt", ".svelte-kit", ".cache", ".idea", ".vscode", "dist", "build",
    "target", "vendor", "tmp", "temp", "logs", ".env",
}
MADE_UP = {"gen-out", "scratch-notes", "third_party"}
NUMBERED = [
    "## 1. Write verbs — state intent, the gateway does the cascade",
    "## 2. Read views — `list` / `show` / `context`",
    "## 3. `cfab search` — the only knowledge-discovery mechanism",
    "## 4. `cfab project path <id>` — the source-code boundary",
    "## 5. Execution workspace — the agent-owned/gated boundary",
    "## 6. The output contract — parse, don't re-read",
    "## 7. Environment",
]
OPERATOR = [
    "### Operator commands: `cfab export` and `cfab import`",
    "### Operator commands: `cfab model`",
    "### Operator commands: `cfab setup`",
]


def _row(text: str, start: str) -> str:
    (line,) = [ln for ln in text.splitlines() if ln.startswith(start)]
    return line


def _section(text: str, heading: str) -> str:
    rest = text[text.index(heading) + len(heading):]
    end = re.search(r"^#{2,3} ", rest, re.M)
    return rest[: end.start()] if end else rest


def _sentences(text: str) -> list[str]:
    return re.split(r"(?<=[.!?])\s+", " ".join(text.split()))


class SkillTests(unittest.TestCase):
    def setUp(self):
        self.text = SKILL.read_text(encoding="utf-8")

    def test_R16_T1_names_the_nine_commands(self):
        for verb in ("register-project", "index configure", "index orient", "index next", "index progress",
                     "index write-node", "index fail", "index finalize", "index reset"):
            self.assertIn(verb, self.text)

    def test_R16_T2_excluded_paragraph_names_only_index_run_and_remove(self):
        start = self.text.index("**Excluded from the agent path**")
        paragraph = self.text[start:self.text.index("\n\n", start)]
        for needed in ("index run", "index remove", "transaction", "commit", "lock", "reconcile"):
            self.assertIn(needed, paragraph)
        for banned in ("index finalize", "index reset", "legacy bulk-indexer surface"):
            self.assertNotIn(banned, paragraph)

    def test_R16_T3_index_only_sentence_is_gone_and_index_status_stays(self):
        self.assertNotIn("there is no `index status` command; `index` only", self.text)
        self.assertIn("show index-status", self.text)

    def test_R16_T4_views_text_names_states_options_and_reports(self):
        for needed in ("needs_orientation", "`units`", "`finalize`", "`complete`", "needs_reset", "--batch",
                       "--unit", "--summary", "plan.exclude_source", "excluded", "details.reason"):
            self.assertIn(needed, self.text)

    def test_R16_T5_views_text_names_every_problem_code(self):
        for code in ("not_complete", "missing_nodes", "files_mismatch", "run_state_present", "missing_artifact",
                     "nodes_without_run_state", "exclude_list_missing", "plan_unavailable"):
            self.assertIn(code, self.text)

    def test_R16_T6_configure_row_names_the_list_options_and_when_they_apply(self):
        row = _row(self.text, "| `index configure")
        for option in ("--add-exclude", "--remove-exclude", "--set-exclude", "--clear-excludes",
                       "--excludes-from-machine"):
            self.assertIn(option, row)
        self.assertRegex(row, r"only before (?:a|its|the) run starts")

    def test_R16_T7_update_codemap_row_names_the_refused_statuses(self):
        row = _row(self.text, "| `index update-codemap")
        for status in ("pending", "in_progress", "failed"):
            self.assertIn(status, row)

    def test_R16_T8_exclusion_paragraph_names_the_machine_list_commands(self):
        for sub in ("set", "add", "remove", "reset"):
            self.assertIn(f"config index-excludes {sub}", self.text)
        self.assertIn("config show", self.text)
        self.assertRegex(" ".join(self.text.split()), r"a run reads the project's list only")

    def test_R16_T9_index_reset_runs_only_when_the_user_asks(self):
        found = [s for s in _sentences(self.text) if "index reset" in s and "only when the user asks" in s]
        self.assertTrue(found, "no sentence says index reset runs only when the user asks")

    def test_R16_T10_numbered_and_operator_headings_keep_their_order(self):
        headings = [ln for ln in self.text.splitlines() if ln.startswith("#")]
        self.assertEqual([h for h in headings if re.match(r"^## \d+\. ", h)], NUMBERED)
        self.assertEqual([h for h in headings if h.startswith("### Operator commands")], OPERATOR)

    def test_R16_T11_report_artifacts_and_banned_strings(self):
        first = self.text.index("report artifacts (")
        self.assertGreater(first, self.text.index("## 5. Execution workspace"))
        self.assertLess(self.text.rfind("record-factory-run", 0, first), first)
        self.assertGreater(self.text.rfind("record-factory-run", 0, first), self.text.index("## 5. Execution workspace"))
        for banned in ("python -m", "python -c", "@@", "conflict token"):
            self.assertNotIn(banned, self.text)


class ExampleExclusionTests(unittest.TestCase):
    def test_R16_T13_example_patterns_are_starter_or_made_up_names(self):
        option = re.compile(
            r"(?:--add-exclude|--remove-exclude|--set-exclude|config index-excludes (?:set|add|remove))"
            r"((?:\s+[^\s`|\]]+)+)"
        )
        for path in (SKILL,):
            text = path.read_text(encoding="utf-8")
            for match in option.finditer(text):
                for word in match.group(1).split():
                    if word.startswith("-") or word.isupper() or word.startswith(("PATTERN", "[")):
                        break
                    self.assertIn(word.strip("`.,;:()"), STARTER | MADE_UP, f"{path.name}: {match.group(0)!r}")


if __name__ == "__main__":
    unittest.main()
