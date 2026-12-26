"""The deploy README, the cfab skill and the branch verb describe the ONNX search runtime."""

from __future__ import annotations

import re
import unittest
from pathlib import Path

DEPLOY = Path(__file__).resolve().parents[1]
README = DEPLOY / "README.md"
SKILL = DEPLOY / "claude-skills" / "cfab" / "SKILL.md"
BRANCH = DEPLOY.parent / "cfab-cli" / "cfab_cli" / "verbs" / "branch.py"

MODEL_HEADING = "### Operator commands: `cfab model`"
EXPORT_HEADING = "### Operator commands: `cfab export` and `cfab import`"
REBUILD_START = "`cfab rebuild [--fts-only] [--verbose]`"


def _sections(text: str) -> dict[str, str]:
    out: dict[str, str] = {}
    heading = None
    for line in text.splitlines():
        if line.startswith("#"):
            heading = line
            out[heading] = ""
        elif heading is not None:
            out[heading] += line + "\n"
    return out


def _model_entry(text: str) -> str:
    rest = text[text.index(MODEL_HEADING) + len(MODEL_HEADING):]
    end = re.search(r"^(## |### |---$)", rest, re.M)
    return rest[: end.start()] if end else rest


class ReadmeTests(unittest.TestCase):
    def setUp(self):
        self.text = README.read_text(encoding="utf-8")

    def test_R10_T1_readme_drops_the_torch_install_route(self):
        for banned in ("download.pytorch.org", "CPU-torch", "cfab-cli[search]"):
            self.assertNotIn(banned, self.text)

    def test_R10_T2_readme_names_the_model_verbs_variables_and_licence(self):
        for needed in ("cfab model fetch", "cfab model status", "CFAB_MODEL_DIR",
                       "CFAB_EMBED_THREADS", "Apache-2.0"):
            self.assertIn(needed, self.text)

    def test_R10_T3_readme_has_an_embedding_model_section(self):
        matches = [body for heading, body in _sections(self.text).items() if "Embedding model" in heading]
        self.assertTrue(matches, "no section whose heading names the embedding model")
        body = matches[0]
        for needed in ("sentence-transformers/all-MiniLM-L6-v2", "1110a243fdf4706b3f48f1d95db1a4f5529b4d41",
                       "--from", "--check", "--uninstall"):
            self.assertIn(needed, body)

    def test_R10_T4_readme_landing_places_include_the_model_directory(self):
        self.assertIn("cfab/models/all-MiniLM-L6-v2", self.text)


class SkillTests(unittest.TestCase):
    def setUp(self):
        self.text = SKILL.read_text(encoding="utf-8")

    def test_R10_T5_model_entry_sits_in_section_3_after_export_and_import(self):
        lines = self.text.splitlines()
        self.assertEqual(lines.count(MODEL_HEADING), 1)
        at = lines.index(MODEL_HEADING)
        self.assertGreater(at, lines.index(EXPORT_HEADING))
        fourth = next(i for i, line in enumerate(lines) if line.startswith("## 4."))
        self.assertLess(at, fourth)

    def test_R10_T6_entry_names_both_verbs_and_keeps_fetch_an_operator_command(self):
        entry = _model_entry(self.text)
        for needed in ("model status", "model fetch", "read-only", "only at the user's request"):
            self.assertIn(needed, entry)

    def test_R10_T7_entry_trips_neither_existing_skill_guard(self):
        entry = _model_entry(self.text).lower()
        self.assertNotIn("report artifacts (", entry)
        self.assertNotIn("conflict token", entry)

    def test_R10_T8_skill_no_longer_describes_a_cached_model(self):
        self.assertNotIn("locally-cached embedding model", self.text)

    def test_R10_T9_semantic_bullet_names_the_fetch_remedy(self):
        third = self.text[self.text.index("## 3."):self.text.index("## 4.")]
        start = third.index("- **`semantic`**")
        end = third.index("- **`", start + 1)
        bullet = third[start:end]
        self.assertIn("cfab model fetch", bullet)
        self.assertIn("disk", bullet)

    def test_R10_T11_export_and_import_entry_still_precedes_the_new_entry(self):
        headings = [line for line in self.text.splitlines() if line.startswith("### Operator commands:")]
        self.assertEqual(headings[:2], [EXPORT_HEADING, MODEL_HEADING])
        self.assertLess(self.text.index(REBUILD_START), self.text.index(EXPORT_HEADING))
        self.assertLess(self.text.index(REBUILD_START), self.text.index(MODEL_HEADING))


class BranchDocstringTests(unittest.TestCase):
    def test_R10_T10_branch_docstring_no_longer_lists_the_torch_stack(self):
        text = BRANCH.read_text(encoding="utf-8")
        for banned in ("sentence-transformers", "sentence_transformers", "torch"):
            self.assertNotIn(banned, text)


if __name__ == "__main__":
    unittest.main()
