"""The deploy script and the documents no longer present the legacy indexer as a current tool."""

from __future__ import annotations

import re
import unittest
from pathlib import Path

DEPLOY = Path(__file__).resolve().parents[1]
CFAB = DEPLOY.parent
SCRIPT = DEPLOY / "deploy-cfab-agents.sh"
README = DEPLOY / "README.md"
TEMPLATES_README = DEPLOY / "cfab" / "templates" / "README.md"
INDEXER_INSTRUCTIONS = DEPLOY / "cfab" / "templates" / "meta" / "indexer-instructions.md"
SCHEMA = DEPLOY / "cfab" / "templates" / "meta" / "project-index-schema.md"
PROJECTS_README = DEPLOY / "cfab" / "knowledge" / "projects" / "README.md"


def _read(test: unittest.TestCase, path: Path) -> str:
    if not path.is_file():
        test.fail(f"{path} does not exist")
    return path.read_text(encoding="utf-8")


class RetirementDocTests(unittest.TestCase):
    def test_R17_T6_script_drops_the_rule_and_keeps_the_retired_command_files(self):
        text = _read(self, SCRIPT)
        # The uninstall prompt says live knowledge and planning are NEVER touched; only the indexer's rule went.
        for line in text.splitlines():
            if "cfab-index" in line:
                self.assertNotIn("NEVER touched", line)
                self.assertNotIn("untouched", line)
        self.assertNotIn("binding decision 1", text)
        retired = re.search(r"OLD_COMMANDS=\((.*?)\)", text, re.S)
        self.assertTrue(retired and "cfab-index.md" in retired.group(1))

    def test_R17_T7_readme_drops_the_guarantee_and_names_the_uninstall(self):
        text = _read(self, README)
        self.assertNotIn("The legacy `cfab-index` Python CLI is never touched", text)
        self.assertIn("pipx uninstall cfab-index", text)

    def test_R17_T9_templates_and_projects_documents_describe_the_new_path(self):
        self.assertNotIn("cfab-index CLI (New)", _read(self, TEMPLATES_README))
        self.assertNotIn("separate setup step", _read(self, INDEXER_INSTRUCTIONS))
        self.assertNotIn("separate setup step", _read(self, PROJECTS_README))
        schema = " ".join(_read(self, SCHEMA).split())
        self.assertNotRegex(schema, r"(?i)\bcreate (?:the )?`?index\.json`?")
        self.assertIn("index finalize", schema)


if __name__ == "__main__":
    unittest.main()
