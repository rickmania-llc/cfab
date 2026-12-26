"""Design-rule and hygiene guards over every Python and shell file this feature creates or changes.

Each guard is a function over text that returns what it found wrong, so the
same function is also shown to fail on a deliberately broken copy.

Run: python3 -m unittest discover -s cfab/deploy/tests -p 'test_design_rules.py'
"""

import ast
import io
from pathlib import Path
import re
import tokenize
import unittest

DEPLOY = Path(__file__).resolve().parents[1]
CFAB = DEPLOY.parent
RECORD_RUN = CFAB / "cfab-cli/cfab_cli/verbs/planning/record_run.py"
BOOKKEEPING = DEPLOY / "cfab/templates/factory/factory_bookkeeping"
BOOKKEEPING_TESTS = DEPLOY / "cfab/templates/factory/tests"

CHANGED_PYTHON = (
    RECORD_RUN,
    CFAB / "cfab-cli/tests/test_pipeline_compatibility.py",
    CFAB / "cfab-cli/tests/test_record_factory_run_labels.py",
    DEPLOY / "codex/deploy.py",
    BOOKKEEPING / "__main__.py",
    BOOKKEEPING / "artifacts.py",
    BOOKKEEPING / "contract.py",
    BOOKKEEPING / "findings.py",
    BOOKKEEPING / "models.py",
    BOOKKEEPING / "paths.py",
    BOOKKEEPING / "state.py",
    BOOKKEEPING / "usage.py",
    BOOKKEEPING / "usage_adapters/claude_code.py",
    BOOKKEEPING_TESTS / "conftest.py",
    BOOKKEEPING_TESTS / "findings_fixtures.py",
    BOOKKEEPING_TESTS / "git_helpers.py",
    BOOKKEEPING_TESTS / "test_base_checkout.py",
    BOOKKEEPING_TESTS / "test_bootstrap_labels.py",
    BOOKKEEPING_TESTS / "test_config_required.py",
    BOOKKEEPING_TESTS / "test_contract_decisions.py",
    BOOKKEEPING_TESTS / "test_contract_declared_none.py",
    BOOKKEEPING_TESTS / "test_findings_render.py",
    BOOKKEEPING_TESTS / "test_findings_routing.py",
    BOOKKEEPING_TESTS / "test_findings_triage.py",
    BOOKKEEPING_TESTS / "test_findings_validate.py",
    BOOKKEEPING_TESTS / "test_findings_write_qc.py",
    BOOKKEEPING_TESTS / "test_models.py",
    BOOKKEEPING_TESTS / "test_run_state_artifacts.py",
    BOOKKEEPING_TESTS / "test_run_state_design_rules.py",
    BOOKKEEPING_TESTS / "test_terminal_capture.py",
    BOOKKEEPING_TESTS / "test_usage.py",
    BOOKKEEPING_TESTS / "test_usage_roles.py",
    DEPLOY / "tests/test_codex_deploy.py",
    DEPLOY / "tests/test_design_rules.py",
    DEPLOY / "tests/test_factory_templates.py",
)
CHANGED_SHELL = (
    DEPLOY / "deploy-cfab-agents.sh",
    DEPLOY / "tests/deploy-cfab-agents.test.sh",
)

REQUIREMENT_ID = re.compile(r"\b(FR|AC|SC|OQ)-[0-9]+")
KNOWN_CONSTANTS = {
    "QC_ALLOWED_VALUES": ("clean", "warnings", "blockers"),
    "TRIAGE_ALLOWED_VALUES": ("clean", "partial", "unresolved"),
    "REPORT_FILES": ("triage-report.md", "e2e.md", "qc-report.md", "DIFF.md", "test-contract.md", "run-metrics.json"),
}
TEST_CONFIG_WRITE = re.compile(
    r"(open|write_text|write_bytes|atomic_write_json|json\.dump|copyfile|copy2?)\s*\([^)]*test-config\.json"
    r"|>>?\s*\S*test-config\.json"
)
MANDATORY_TOKEN = re.compile(r"conflict[ _-]?token", re.I)


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def record_run_problems(text: str) -> list:
    """Constants of record_run.py that no longer equal their known literal values."""
    values = {}
    for node in ast.parse(text).body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            if node.targets[0].id in KNOWN_CONSTANTS:
                values[node.targets[0].id] = ast.literal_eval(node.value)
    return [name for name, literal in KNOWN_CONSTANTS.items() if values.get(name) != literal]


def test_config_writes(text: str) -> list:
    return [match.group(0) for match in TEST_CONFIG_WRITE.finditer(text)]


def required_token_checks(text: str) -> list:
    return [line.strip() for line in text.splitlines() if MANDATORY_TOKEN.search(line)]


def python_comment_ids(source: str) -> list:
    """Requirement ids in Python comments and docstrings; names and other strings are exempt."""
    found = []
    for token in tokenize.generate_tokens(io.StringIO(source).readline):
        if token.type == tokenize.COMMENT and REQUIREMENT_ID.search(token.string):
            found.append(f"line {token.start[0]}: {token.string.strip()}")
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            doc = ast.get_docstring(node, clean=False)
            if doc and REQUIREMENT_ID.search(doc):
                found.append(f"docstring of {getattr(node, 'name', 'module')}: {doc.strip()[:60]}")
    return found


def shell_comment(line: str):
    """The ``#`` comment on a shell line, if any: a ``#`` outside quotes that starts a word."""
    quote = None
    for index, char in enumerate(line):
        if quote:
            if char == quote:
                quote = None
            continue
        if char in "'\"":
            quote = char
        elif char == "#" and (index == 0 or line[index - 1].isspace()):
            return line[index:]
    return None


def shell_comment_ids(source: str) -> list:
    found = []
    for number, line in enumerate(source.splitlines(), 1):
        comment = shell_comment(line)
        if comment and REQUIREMENT_ID.search(comment):
            found.append(f"line {number}: {comment.strip()}")
    return found


class RecordRunGuards(unittest.TestCase):
    def test_R28_T2_ac23_record_run_constants_are_unchanged(self):
        self.assertEqual(record_run_problems(read(RECORD_RUN)), [])

    def test_R28_T3_ac23_constants_guard_fails_on_a_broken_copy(self):
        text = read(RECORD_RUN)
        broken = text.replace('QC_ALLOWED_VALUES = ("clean", "warnings", "blockers")',
                              'QC_ALLOWED_VALUES = ("clean", "warnings", "blocked")')
        self.assertNotEqual(broken, text)
        self.assertEqual(record_run_problems(broken), ["QC_ALLOWED_VALUES"])


class DesignRuleGuards(unittest.TestCase):
    def test_fr39_every_listed_file_exists(self):
        for path in CHANGED_PYTHON + CHANGED_SHELL:
            self.assertTrue(path.is_file(), path)

    def test_R28_T4_ac23_no_changed_file_writes_test_config(self):
        for path in CHANGED_PYTHON + CHANGED_SHELL:
            with self.subTest(path=path.name):
                self.assertEqual(test_config_writes(read(path)), [])
        name = "test-config" + ".json"
        planted = read(BOOKKEEPING / "findings.py") + f'\nopen("{name}", "w")\n'
        self.assertEqual(len(test_config_writes(planted)), 1)

    def test_R28_T5_ac23_no_changed_file_requires_a_conflict_marker(self):
        for path in CHANGED_PYTHON + CHANGED_SHELL:
            with self.subTest(path=path.name):
                self.assertEqual(required_token_checks(read(path)), [])
        key, words = "conflict" + "_token", "conflict" + " token"
        planted = read(BOOKKEEPING / "findings.py") + (
            f'\nif not payload.get("{key}"):\n    raise ValueError("a {words} is required")\n'
        )
        self.assertEqual(len(required_token_checks(planted)), 2)


class CommentIdGuards(unittest.TestCase):
    def test_R28_T7_ac25_no_requirement_id_in_a_comment_or_docstring(self):
        for path in CHANGED_PYTHON:
            with self.subTest(path=path.name):
                self.assertEqual(python_comment_ids(read(path)), [])
        for path in CHANGED_SHELL:
            with self.subTest(path=path.name):
                self.assertEqual(shell_comment_ids(read(path)), [])

    def test_R28_T8_ac25_ids_in_comments_and_docstrings_are_flagged(self):
        python = '# see FR-27\ndef route():\n    """Implements SC-5."""\n    return 1\n'
        shell = "rm -f x  # AC-27 cleanup\n"
        self.assertEqual(len(python_comment_ids(python)), 2)
        self.assertEqual(len(shell_comment_ids(shell)), 1)

    def test_R28_T9_ac25_names_strings_and_shell_expansions_are_exempt(self):
        python = 'def test_fr27_r4_routes_preexisting_high_to_backlog(): pass\nlabel = "FR-12"\n'
        shell = 'n=${#items[@]}\necho "FR-1"\necho \'# AC-3 in quotes\'\n'
        self.assertEqual(python_comment_ids(python), [])
        self.assertEqual(shell_comment_ids(shell), [])


if __name__ == "__main__":
    unittest.main()
