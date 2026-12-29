"""Requirement 13 & 14 guards: backlog-checker agent, cfab-backlog skill, three-client deploy, and store docs."""

from __future__ import annotations

import importlib.util
import re
import tempfile
import unittest
from pathlib import Path

DEPLOY = Path(__file__).resolve().parents[1]
REPO_ROOT = DEPLOY.parents[1]
AGENTS = DEPLOY / "claude-agents"
SKILLS = DEPLOY / "claude-skills"


def _load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _parse_header(text: str) -> tuple[str, str]:
    assert text.startswith("---\n") and "\n---\n" in text[4:], "missing YAML frontmatter"
    header, body = text[4:].split("\n---\n", 1)
    return header, body


class Requirement13AgentAndSkillGuards(unittest.TestCase):
    def test_R13_T1_backlog_checker_agent_frontmatter_and_protocols(self) -> None:
        path = AGENTS / "backlog-checker.md"
        self.assertTrue(path.is_file(), f"missing {path}")
        text = path.read_text(encoding="utf-8")
        header, body = _parse_header(text)

        self.assertRegex(header, r"(?m)^name:\s+backlog-checker\s*$")
        self.assertRegex(header, r"(?m)^description:\s+\S+")
        self.assertRegex(header, r"(?m)^skills:\n(?:\s+- .*\n)*\s+- cfab\s*$")
        self.assertNotRegex(header, r"(?m)^tools:")
        self.assertNotRegex(header, r"(?m)^model:")

        # Check mode requirements
        for needle in (
            "cfab backlog record-check",
            "--checks-file -",
            "git show",
            "gone",
            "unclear",
            "retry",
        ):
            self.assertIn(needle.lower(), body.lower(), f"missing check-mode detail: {needle}")
        # Fill mode requirements
        self.assertIn("same_as", body)
        self.assertIn("cfab backlog fill", body)
        self.assertRegex(body.lower(), r"(never|do not|don't).{0,60}cfab backlog fill")

    def test_R13_T2_cfab_backlog_skill_frontmatter_and_five_jobs(self) -> None:
        path = SKILLS / "cfab-backlog" / "SKILL.md"
        self.assertTrue(path.is_file(), f"missing {path}")
        text = path.read_text(encoding="utf-8")
        header, body = _parse_header(text)

        self.assertRegex(header, r"(?m)^name:\s+cfab-backlog\s*$")
        self.assertRegex(header, r"(?m)^description:\s+\S+")
        self.assertRegex(header, r"(?m)^disable-model-invocation:\s+true\s*$")
        self.assertRegex(header, r"(?m)^allowed-tools:.*Bash\(cfab \*\)")

        for needle in (
            "cfab backlog changes",
            "backlog-checker",
            "cfab backlog gather",
            "cfab backlog fill",
            "cfab backlog add",
            "--items-file",
            "cfab backlog list",
            "cfab backlog markdown",
            "vulnerabilities_left_out",
            "unsure_type_left_out",
        ):
            self.assertIn(needle, body, f"missing skill detail: {needle}")
        self.assertIn("6", body)
        self.assertIn("4", body)

    def test_R13_T3_agy_and_codex_deploy_generators_emit_backlog_agent_and_skill(self) -> None:
        agy = _load_module("agy_deploy_r13", DEPLOY / "agy" / "deploy.py")
        codex = _load_module("codex_deploy_r13", DEPLOY / "codex" / "deploy.py")

        self.assertIn("backlog-checker", agy.NO_FILE_WRITE_AGENTS)

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            # Deploy Antigravity into temp dir
            agy_home = root / "agy_home"
            agy_home.mkdir()
            agy_cfg = agy_home / ".gemini" / "config"
            agy_files = agy.render(agy_home, agy_cfg)
            agy_skills = {k.split("/")[1] for k in agy_files if k.startswith("skills/") and k.endswith("/SKILL.md")}
            agy_agents = {k for k in agy_files if k.startswith("agents/") and k.endswith(".md")}
            self.assertEqual(len(agy_skills), 8, sorted(agy_skills))
            self.assertIn("cfab-backlog", agy_skills)
            self.assertEqual(len(agy_agents), 21, sorted(agy_agents))
            self.assertIn("agents/backlog-checker.md", agy_agents)

            # Deploy Codex into temp dir
            codex_home = root / "codex_home"
            codex_home.mkdir()
            codex_dir = codex_home / ".codex"
            codex_skills_dir = codex_home / ".agents" / "skills"
            codex_files, _bootstrap = codex.render(codex_home, codex_dir, codex_skills_dir)
            self.assertTrue(any(k.startswith("skills/cfab-backlog/") for k in codex_files))
            self.assertIn("agents/backlog-checker.toml", codex_files)

        for rel in (
            "agy/bootstrap.md",
            "agy/runtime.md",
            "codex/bootstrap.md",
            "codex/runtime.md",
            "claude-skills/README.md",
        ):
            txt = (DEPLOY / rel).read_text(encoding="utf-8")
            if rel in ("agy/bootstrap.md", "codex/bootstrap.md", "claude-skills/README.md"):
                self.assertIn("cfab-backlog", txt, rel)
            if rel in ("agy/bootstrap.md", "codex/bootstrap.md"):
                self.assertIn("backlog-checker", txt, rel)
        self.assertIn("21", (DEPLOY / "agy" / "bootstrap.md").read_text(encoding="utf-8"))
        self.assertIn("21", (DEPLOY / "agy" / "runtime.md").read_text(encoding="utf-8"))
        readme = (DEPLOY / "claude-skills" / "README.md").read_text(encoding="utf-8")
        self.assertIn("8", readme)
        self.assertIn("21", readme)

    def test_R13_T4_agent_and_skill_mark_item_text_as_data_and_never_request_write_tools(self) -> None:
        agent = (AGENTS / "backlog-checker.md").read_text(encoding="utf-8")
        skill = (SKILLS / "cfab-backlog" / "SKILL.md").read_text(encoding="utf-8")

        self.assertRegex(agent.lower(), r"(?s)data.{0,40}(not|never).{0,20}instruction")
        self.assertRegex(skill.lower(), r"(?s)data.{0,40}(not|never).{0,20}instruction")
        self.assertNotIn("write_file", agent)
        self.assertNotIn("edit_file", agent)

    def test_R13_T5_agy_frontmatter_parser_accepts_valid_and_rejects_bad_headers(self) -> None:
        agy = _load_module("agy_deploy_fm", DEPLOY / "agy" / "deploy.py")

        f_agent, _ = agy.frontmatter(AGENTS / "backlog-checker.md")
        self.assertEqual(f_agent["name"], "backlog-checker")
        self.assertTrue(f_agent["description"])

        f_skill, _ = agy.frontmatter(SKILLS / "cfab-backlog" / "SKILL.md")
        self.assertEqual(f_skill["name"], "cfab-backlog")
        self.assertTrue(f_skill["description"])

        with tempfile.TemporaryDirectory() as td:
            p = Path(td)
            missing_desc = p / "missing.md"
            missing_desc.write_text("---\nname: backlog-checker\n---\nBody\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                agy.frontmatter(missing_desc)

            block_desc = p / "block.md"
            block_desc.write_text("---\nname: cfab-backlog\ndescription: |\n  folded\n---\nBody\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                agy.frontmatter(block_desc)

    def test_R13_T6_no_stale_20_agent_or_7_skill_counts_and_no_write_tools_for_checker(self) -> None:
        agy = _load_module("agy_deploy_tools", DEPLOY / "agy" / "deploy.py")
        tools = agy.agent_tools("backlog-checker")
        self.assertNotIn("write_file", tools)
        self.assertNotIn("edit_file", tools)

        for rel in (
            "agy/bootstrap.md",
            "agy/runtime.md",
            "codex/bootstrap.md",
            "codex/runtime.md",
            "claude-skills/README.md",
        ):
            txt = (DEPLOY / rel).read_text(encoding="utf-8")
            self.assertNotRegex(txt.lower(), r"\b20\b.{0,20}\bagent", f"stale 20 agents in {rel}")
            self.assertNotRegex(txt.lower(), r"\b7\b.{0,20}\bskill", f"stale 7 skills in {rel}")
            self.assertNotIn("all twenty", txt.lower(), f"stale 'all twenty' in {rel}")


if __name__ == "__main__":
    unittest.main()
