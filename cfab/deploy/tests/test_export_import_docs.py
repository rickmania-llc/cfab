"""Guards on the cfab skill's entry for the export and import operator commands."""

import importlib.util
import re
import tempfile
import unittest
from pathlib import Path

DEPLOY = Path(__file__).resolve().parents[1]
SKILL = DEPLOY / "claude-skills/cfab/SKILL.md"
ENTRY_HEADING = "### Operator commands: `cfab export` and `cfab import`"
REBUILD_START = "`cfab rebuild [--fts-only]"

REQUIRED_STATEMENTS = (
    ("the --preview flag", ("--preview",)),
    ("the --decisions flag", ("--decisions",)),
    ("the --replace-newer flag", ("--replace-newer",)),
    ("the --replace-all flag", ("--replace-all",)),
    ("the password statement", ("CFAB_BUNDLE_PASSWORD", "never from argv")),
    ("the operator-command statement", ("only when the user asks",)),
    ("the backup statement", ("goes through `cfab export`, never by copying store directories",)),
    ("the working-state statement", ("`$CFAB_DIR/.import-staging/`", "Agents never read, edit or delete anything there")),
    ("the retry statement", ("`LOCK_TIMEOUT`", "retry the same call")),
    ("the password-relay statement", ("relayed to the user once", "never written to a file, a memory, a log")),
    ("the epic export form", ("--epic",)),
    ("the required-quest statement", ("quests_added",)),
    ("the epic apply mode", ("epic bundle", "--replace-all")),
)

EPIC_SYNOPSIS = "cfab export --epic <slug> [--features a,b] [--quests c,d] --out <file.zip> [--force] [--encrypt]"
EPIC_IMPORT_SENTENCE = (
    "An epic bundle is applied with `--replace-all` only; it overwrites the bundled features and quests and "
    "creates the epic when it is missing."
)

OPERATOR_SENTENCE = (
    "an agent runs either one only when the user asks for it, never as a step of its own workflow."
)
BACKUP_SENTENCE = "Backing up or sharing the store goes through `cfab export`, never by copying store directories."
WORKING_STATE_SENTENCE = (
    "`$CFAB_DIR/.import-staging/` (staged trees, `records/<swap_id>.json` swap records, a decrypt temp "
    "file) is import's working state, not corruption. A swap record left by an interrupted import is "
    "settled by the CLI itself on its next start. Agents never read, edit or delete anything there."
)
RETRY_SENTENCE = (
    "If the lock timeout (30 s) passes first the verb returns `LOCK_TIMEOUT` (exit 4); the response is to "
    "retry the same call, not to work around it."
)
RELAY_SENTENCE = (
    "The password in an encrypted export's `data.password` is relayed to the user once, in the reply, and "
    "never written to a file, a memory, a log, a store artifact or a later command line."
)


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def collapse(text: str) -> str:
    return re.sub(r"\s+", " ", text)


def section(text: str, number: int) -> str:
    match = re.search(rf"^## {number}\..*?(?=^## )", text, re.M | re.S)
    return match.group(0) if match else ""


def entry(text: str) -> str:
    """The entry: from its heading to the next heading or rule."""
    start = text.find(ENTRY_HEADING)
    if start < 0:
        return ""
    rest = text[start + len(ENTRY_HEADING):]
    end = re.search(r"^(#{2,3} |---$)", rest, re.M)
    return text[start:start + len(ENTRY_HEADING) + (end.start() if end else len(rest))]


def export_import_problems(text: str) -> list:
    body = entry(text)
    if not body:
        return ["the export/import entry is missing"]
    problems = []
    third = section(text, 3)
    if ENTRY_HEADING not in third:
        problems.append("the export/import entry is not in section 3")
    elif REBUILD_START not in third or third.index(REBUILD_START) > third.index(ENTRY_HEADING):
        problems.append("the export/import entry does not follow the cfab rebuild paragraph")
    flat = collapse(body)
    for verb in ("cfab export", "cfab import"):
        if verb not in flat:
            problems.append(f"the entry never names {verb}")
    for label, needles in REQUIRED_STATEMENTS:
        if not all(needle in flat for needle in needles):
            problems.append(f"the entry lacks {label}")
    return problems


def forbidden_strings(body: str) -> list:
    found = [s for s in ("report artifacts (", "@@") if s in body]
    if re.search(r"conflict[ _-]?token", body, re.I):
        found.append("conflict token")
    if re.search(r"(^|[\s(\[`'\"])/cfab", body):
        found.append("bare /cfab word")
    return found


def without(text: str, sentence: str) -> str:
    flat = collapse(text)
    assert sentence in flat, sentence
    return flat.replace(sentence, "")


class ExportImportDocGuards(unittest.TestCase):
    def setUp(self):
        self.text = read(SKILL)

    def test_R31_T1_fr29_guard_finds_nothing_wrong(self):
        self.assertEqual(export_import_problems(self.text), [])

    def test_R31_T2_fr29_entry_follows_rebuild_in_section_3(self):
        third = section(self.text, 3)
        self.assertLess(third.index(REBUILD_START), third.index(ENTRY_HEADING))
        self.assertLess(self.text.index(ENTRY_HEADING), self.text.index("## 4."))
        body = collapse(entry(self.text))
        self.assertIn("cfab export", body)
        self.assertIn("cfab import", body)

    def test_R31_T3_fr29_guard_reports_a_missing_flag(self):
        for flag in ("--preview", "--decisions", "--replace-newer", "--replace-all"):
            with self.subTest(flag=flag):
                problems = export_import_problems(self.text.replace(flag, ""))
                self.assertTrue(any(flag in p for p in problems), problems)

    def test_R31_T4_fr29_guard_reports_the_password_variable_missing(self):
        problems = export_import_problems(self.text.replace("CFAB_BUNDLE_PASSWORD", "the environment"))
        self.assertIn("the entry lacks the password statement", problems)

    def test_R31_T5_fr29_guard_reports_the_operator_rule_missing(self):
        problems = export_import_problems(without(self.text, OPERATOR_SENTENCE))
        self.assertIn("the entry lacks the operator-command statement", problems)

    def test_R31_T6_fr29_guard_reports_the_backup_rule_missing(self):
        problems = export_import_problems(without(self.text, BACKUP_SENTENCE))
        self.assertIn("the entry lacks the backup statement", problems)

    def test_R31_T7_fr29_guard_reports_the_working_state_rule_missing(self):
        problems = export_import_problems(without(self.text, WORKING_STATE_SENTENCE))
        self.assertIn("the entry lacks the working-state statement", problems)

    def test_R31_T8_fr29_guard_reports_the_retry_rule_missing(self):
        problems = export_import_problems(without(self.text, RETRY_SENTENCE))
        self.assertIn("the entry lacks the retry statement", problems)

    def test_R31_T9_fr29_guard_reports_the_password_relay_rule_missing(self):
        problems = export_import_problems(without(self.text, RELAY_SENTENCE))
        self.assertIn("the entry lacks the password-relay statement", problems)

    def test_R31_T10_fr29_guard_reports_an_entry_outside_section_3(self):
        body = entry(self.text)
        moved = self.text.replace(body, "", 1)
        sixth = moved.index("## 6.")
        moved = moved[:sixth] + body + "\n" + moved[sixth:]
        self.assertIn("the export/import entry is not in section 3", export_import_problems(moved))

    def test_R31_T11_fr29_codex_render_carries_the_entry(self):
        spec = importlib.util.spec_from_file_location("codex_deploy_for_docs", DEPLOY / "codex/deploy.py")
        deploy = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(deploy)
        with tempfile.TemporaryDirectory(prefix="cfab codex docs ") as temp:
            home = Path(temp)
            codex = home / ".codex"
            codex.mkdir()
            (codex / "config.toml").write_text('model = "user-model"\n')
            files, _block = deploy.render(home, codex, home / ".agents/skills")
        workflow = files["skills/cfab/references/workflow.md"]
        workflow = workflow.decode("utf-8") if isinstance(workflow, bytes) else workflow
        self.assertIn("cfab export", workflow)
        self.assertIn("cfab import", workflow)
        self.assertNotIn("@@", workflow)

    def test_R31_T12_fr29_entry_avoids_strings_other_guards_anchor_on(self):
        self.assertEqual(forbidden_strings(entry(self.text)), [])

    def test_R31_T13_fr29_numbered_headings_are_unchanged(self):
        headings = [line for line in self.text.splitlines() if line.startswith("## ")]
        self.assertEqual([h.split(" ", 2)[1] for h in headings[:7]], [f"{n}." for n in range(1, 8)])
        self.assertEqual(headings[7:], ["## Quick decision guide"])

    def test_R9_T1_fr23_guard_finds_nothing_wrong_with_the_epic_statements(self):
        labels = [label for label, _needles in REQUIRED_STATEMENTS]
        for label in ("the epic export form", "the required-quest statement", "the epic apply mode"):
            self.assertIn(label, labels)
        self.assertEqual(export_import_problems(self.text), [])

    def test_R9_T2_fr23_entry_carries_the_epic_export_synopsis(self):
        self.assertIn(EPIC_SYNOPSIS, collapse(entry(self.text)))

    def test_R9_T3_fr23_entry_carries_the_epic_import_sentence(self):
        self.assertIn(EPIC_IMPORT_SENTENCE, collapse(entry(self.text)))

    def test_R9_T4_fr23_entry_says_required_quests_are_added_and_reported(self):
        flat = collapse(entry(self.text))
        sentence = next(s for s in re.split(r"(?<=\.) ", flat) if "quests_added" in s)
        self.assertIn("every quest a selected feature needs", sentence)

    def test_R9_T5_fr23_guard_reports_a_missing_epic_export_form(self):
        problems = export_import_problems(self.text.replace("--epic", ""))
        self.assertIn("the entry lacks the epic export form", problems)

    def test_R9_T6_fr23_guard_reports_a_missing_required_quest_statement(self):
        problems = export_import_problems(self.text.replace("quests_added", ""))
        self.assertIn("the entry lacks the required-quest statement", problems)

    def test_R9_T7_fr23_guard_reports_a_missing_epic_apply_mode(self):
        stripped = without(self.text, EPIC_IMPORT_SENTENCE)
        self.assertNotIn("epic bundle", collapse(entry(stripped)))
        self.assertIn("the entry lacks the epic apply mode", export_import_problems(stripped))

    def test_R9_T8_fr23_existing_sentences_still_match(self):
        flat = collapse(entry(self.text))
        for sentence in (OPERATOR_SENTENCE, BACKUP_SENTENCE, WORKING_STATE_SENTENCE, RETRY_SENTENCE, RELAY_SENTENCE):
            with self.subTest(sentence=sentence[:30]):
                self.assertIn(sentence, flat)

    def test_R9_T9_fr23_new_text_sits_inside_the_entry(self):
        flat = collapse(entry(self.text))
        for needle in ("--epic", "quests_added", EPIC_IMPORT_SENTENCE):
            self.assertIn(needle, flat)
        headings = [line for line in self.text.splitlines() if line.startswith("## ")]
        self.assertEqual([h.split(" ", 2)[1] for h in headings[:7]], [f"{n}." for n in range(1, 8)])
        self.assertEqual(headings[7:], ["## Quick decision guide"])

    def test_R9_T10_fr23_entry_holds_no_forbidden_string(self):
        self.assertEqual(forbidden_strings(entry(self.text)), [])

    def test_R9_T11_fr23_codex_render_carries_the_epic_export_form(self):
        spec = importlib.util.spec_from_file_location("codex_deploy_for_epic_docs", DEPLOY / "codex/deploy.py")
        deploy = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(deploy)
        with tempfile.TemporaryDirectory(prefix="cfab codex docs ") as temp:
            home = Path(temp)
            codex = home / ".codex"
            codex.mkdir()
            (codex / "config.toml").write_text('model = "user-model"\n')
            files, _block = deploy.render(home, codex, home / ".agents/skills")
        workflow = files["skills/cfab/references/workflow.md"]
        workflow = workflow.decode("utf-8") if isinstance(workflow, bytes) else workflow
        self.assertIn("--epic", workflow)
        self.assertIn("quests_added", workflow)

    def test_fr29_forbidden_string_check_catches_each_string(self):
        for bad in ("see report artifacts (x)", "a @@ marker", "a conflict-token", "run /cfab-factory"):
            with self.subTest(bad=bad):
                self.assertTrue(forbidden_strings(bad))


if __name__ == "__main__":
    unittest.main()
