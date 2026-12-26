"""Guards on the payload's text: bookkeeping is spelled python3, and the documents describe cfab setup."""

import contextlib
import importlib.util
import io
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

DEPLOY = Path(__file__).resolve().parents[1]
REPO = DEPLOY.parents[1]
FACTORY = DEPLOY / "cfab/templates/factory"
SCHEMAS = ("run-state-schema.md", "project-json-contract.md", "findings-schema.md", "testing-schema.md")
FACTORY_SKILL = DEPLOY / "claude-skills/cfab-factory/SKILL.md"
REVIEW_SKILL = DEPLOY / "claude-skills/cfab-review/SKILL.md"

# A "python" not followed by "3", then a space and -m or -c.
OLD_SPELLING = re.compile(r"\bpython -[mc]\b")


def _guarded_files() -> list:
    files = [p for root in (DEPLOY / "claude-skills", FACTORY / "prompt_templates", DEPLOY / "cfab/guides")
             for p in sorted(root.rglob("*")) if p.is_file() and "__pycache__" not in p.parts]
    return files + [FACTORY / name for name in SCHEMAS]


def _allowed_tools(text: str) -> str:
    return next(line for line in text.splitlines() if line.startswith("allowed-tools:"))


def _load_adapter():
    spec = importlib.util.spec_from_file_location("codex_adapter_for_docs", str(DEPLOY / "codex/deploy.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class BookkeepingSpelling(unittest.TestCase):
    def test_R15_T1_no_payload_document_spells_python_m_or_c(self):
        offenders = [f"{p.relative_to(DEPLOY)}:{n}" for p in _guarded_files()
                     for n, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1)
                     if OLD_SPELLING.search(line)]
        self.assertEqual(offenders, [])

    def test_R15_T2_bookkeeping_docstrings_and_test_conftest_spell_python3(self):
        for path in (FACTORY / "factory_bookkeeping/__init__.py", FACTORY / "factory_bookkeeping/__main__.py",
                     FACTORY / "tests/conftest.py"):
            text = path.read_text(encoding="utf-8")
            self.assertNotIn("python -m factory_bookkeeping", text, path.name)
            if "-m factory_bookkeeping" in text:
                self.assertIn("python3 -m factory_bookkeeping", text, path.name)

    def test_R15_T3_factory_skill_convention_names_python3_and_the_prefix(self):
        text = FACTORY_SKILL.read_text(encoding="utf-8")
        sentence = next(p for p in text.split("\n\n") if "PYTHONPATH=" in p and "factory_bookkeeping" in p)
        self.assertIn("python3 -m factory_bookkeeping", sentence)
        self.assertIn('PYTHONPATH="$HOME/.cfab/templates/factory"', sentence)

    def test_R15_T4_run_id_is_generated_with_python3_c(self):
        text = FACTORY_SKILL.read_text(encoding="utf-8")
        line = next(l for l in text.splitlines() if "run_id" in l and "uuid" in l)
        self.assertRegex(line, r"`python3 -c ")
        self.assertNotRegex(line, OLD_SPELLING)

    def test_R15_T5_review_allowed_tools_name_python3_in_both_patterns(self):
        line = _allowed_tools(REVIEW_SKILL.read_text(encoding="utf-8"))
        self.assertEqual(line.count("python3 -m factory_bookkeeping"), 2)
        self.assertNotIn("python -m", line)

    def test_R15_T6_review_tools_guard_follows_the_allowed_tools_line(self):
        spec = importlib.util.spec_from_file_location("closed_loop_guards", str(DEPLOY / "tests/test_closed_loop_guards.py"))
        guards = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(guards)
        line = _allowed_tools(REVIEW_SKILL.read_text(encoding="utf-8"))
        for tool in guards.REVIEW_TOOLS:
            self.assertIn(tool, line)
        self.assertIn("Bash(python3 -m factory_bookkeeping *)", guards.REVIEW_TOOLS)

    def test_R15_T7_adapter_holds_no_rewrite_and_renders_python3(self):
        source = (DEPLOY / "codex/deploy.py").read_text(encoding="utf-8")
        self.assertNotIn('replace("python -m factory_bookkeeping"', source)
        adapter = _load_adapter()
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            with contextlib.redirect_stdout(io.StringIO()):
                outputs, _ = adapter.render(home, home / ".codex", home / ".agents/skills")
        factory = [v.decode() for k, v in outputs.items() if k.startswith("skills/cfab-factory/")
                   and k.endswith("SKILL.md")]
        self.assertTrue(factory)
        self.assertIn("python3 -m factory_bookkeeping", factory[0])
        self.assertNotIn("python -m factory_bookkeeping", factory[0])

    def test_R15_T8_command_runs_with_python3_on_a_path_without_python(self):
        real = shutil.which("python3")
        self.assertIsNotNone(real)
        with tempfile.TemporaryDirectory() as tmp:
            bin_dir = Path(tmp) / "bin"
            bin_dir.mkdir()
            (bin_dir / "python3").symlink_to(real)
            env = {"PATH": str(bin_dir), "HOME": str(Path(tmp) / "home"), "CFAB_DIR": str(Path(tmp) / "store"),
                   "PYTHONPATH": str(FACTORY)}
            self.assertIsNone(shutil.which("python", path=env["PATH"]))
            proc = subprocess.run(["python3", "-m", "factory_bookkeeping", "--help"], env=env,
                                  capture_output=True, text=True, timeout=60)
            self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_R15_T9_deploy_readme_does_not_spell_python_m_factory_bookkeeping(self):
        self.assertNotIn("python -m factory_bookkeeping", (DEPLOY / "README.md").read_text(encoding="utf-8"))

    def test_R15_T10_guard_pattern_flags_only_python_without_the_3(self):
        lines = ["python -m factory_bookkeeping", "python -c 'x'", "python3 -m factory_bookkeeping", "python3 -c 'x'"]
        self.assertEqual([bool(OLD_SPELLING.search(l)) for l in lines], [True, True, False, False])


SKILL = DEPLOY / "claude-skills/cfab/SKILL.md"
SETUP_HEADING = "### Operator commands: `cfab setup`"
MODEL_HEADING = "### Operator commands: `cfab model`"


def _setup_entry(text: str) -> str:
    rest = text[text.index(SETUP_HEADING) + len(SETUP_HEADING):]
    end = re.search(r"^(## |### |---$)", rest, re.M)
    return rest[: end.start()] if end else rest


class SetupDocuments(unittest.TestCase):
    def setUp(self):
        self.skill = SKILL.read_text(encoding="utf-8")

    def test_R17_T1_setup_entry_sits_in_section_3_after_the_model_entry(self):
        lines = self.skill.splitlines()
        self.assertEqual(lines.count(SETUP_HEADING), 1)
        at = lines.index(SETUP_HEADING)
        self.assertGreater(at, lines.index(MODEL_HEADING))
        self.assertLess(at, next(i for i, line in enumerate(lines) if line.startswith("## 4.")))

    def test_R17_T2_setup_entry_names_its_modes(self):
        entry = _setup_entry(self.skill)
        for flag in ("--check", "--dry-run", "--remove"):
            self.assertIn(flag, entry)

    def test_R17_T3_setup_entry_says_check_is_read_only_and_agents_never_run_setup(self):
        entry = _setup_entry(self.skill)
        self.assertIn("`setup --check` is read-only", entry)
        self.assertIn("an agent never runs it as a step of its own workflow", entry)

    def test_R17_T4_setup_entry_trips_neither_existing_skill_guard(self):
        entry = _setup_entry(self.skill).lower()
        self.assertNotIn("report artifacts (", entry)
        self.assertNotIn("conflict token", entry)

    def test_R17_T5_section_7_says_only_setup_creates_the_store(self):
        section = self.skill[self.skill.index("## 7."):self.skill.index("## Quick decision guide")]
        self.assertIn("The store is created only by `cfab setup`", section)
        self.assertIn("PRECONDITION_ERROR", section)

    def test_R17_T6_deploy_readme_names_setup_its_modes_and_export(self):
        text = (DEPLOY / "README.md").read_text(encoding="utf-8")
        for needed in ("cfab setup", "--check", "--remove", "cfab export"):
            self.assertIn(needed, text)
        self.assertNotIn("cfab-branch init", text)

    def test_R17_T7_branch_readme_has_no_init_instruction_or_pre_branch_backup(self):
        text = (REPO / "cfab/branch-lib/README.md").read_text(encoding="utf-8")
        self.assertNotIn("cfab-branch init", text)
        self.assertNotIn(".cfab-pre-branch", text)

    def test_R17_T10_branch_verb_docstring_names_the_packaged_library(self):
        source = (REPO / "cfab/cfab-cli/cfab_cli/verbs/branch.py").read_text(encoding="utf-8")
        docstring = source.split('"""')[1]
        self.assertNotIn("pipx inject", docstring)
        self.assertIn("cfab_cli.branchlib", docstring)


if __name__ == "__main__":
    unittest.main()
