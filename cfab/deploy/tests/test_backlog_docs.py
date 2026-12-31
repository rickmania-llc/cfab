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

    def test_R13_T2_cfab_backlog_skill_frontmatter_and_six_jobs(self) -> None:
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
            "cfab backlog compare",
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


class Requirement14DocumentsAndConsistencyGuards(unittest.TestCase):
    def test_R14_T1_docs_describe_backlogs_gated_data_project_id_and_r2_disclosure(self) -> None:
        readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn("cfab-backlog", readme)
        self.assertIn("cfab export --full", readme)
        your_data = readme.split("## Your data", 1)[1].split("## ", 1)[0]
        self.assertIn("backlog", your_data.lower())
        self.assertIn("cfab export --full", your_data)

        for rel in (
            "cfab/deploy/codex/runtime.md",
            "cfab/deploy/codex/bootstrap.md",
            "cfab/deploy/agy/runtime.md",
            "cfab/deploy/agy/bootstrap.md",
            "cfab/deploy/cfab/CLAUDE.md",
            "cfab/deploy/claude-skills/cfab/SKILL.md",
        ):
            txt = (REPO_ROOT / rel).read_text(encoding="utf-8")
            self.assertIn("backlogs/", txt, f"missing backlogs/ gated-data mention in {rel}")

        guide = (REPO_ROOT / "cfab" / "deploy" / "cfab" / "guides" / "factory-cli-usage.md").read_text(encoding="utf-8")
        self.assertIn("project_id", guide)

        skill = (SKILLS / "cfab" / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("findings", skill)
        self.assertRegex(skill.lower(), r"(?s)planning and epic exports.{0,160}findings")
        sec5 = skill.split("## 5.", 1)[1].split("## 6.", 1)[0]
        self.assertIn("backlogs/", sec5)

    def test_R14_T2_cfab_backlog_help_subcommands_and_flags_agree_with_skill(self) -> None:
        import sys

        cli_root = REPO_ROOT / "cfab" / "cfab-cli"
        sys.path.insert(0, str(cli_root))
        try:
            from cfab_cli.cli import cli

            backlog_cmd = cli.commands["backlog"]
            expected_subs = {
                "list", "show", "add", "change", "dismiss", "close", "reopen", "plan",
                "merge", "unmerge", "changes", "record-check", "known", "file-run",
                "file-review", "gather", "fill", "markdown", "confirm", "trail", "counts",
            "compare", "proposals", "proposal", "discard", "propose", "decide", "accept", "answer",
            }
            actual_subs = set(backlog_cmd.commands.keys())
            self.assertEqual(actual_subs, expected_subs)

            skill = (SKILLS / "cfab" / "SKILL.md").read_text(encoding="utf-8")
            for sub_name in sorted(expected_subs):
                self.assertIn(f"`backlog {sub_name}", skill, f"missing `backlog {sub_name}` in cfab/SKILL.md")
                sub = backlog_cmd.commands[sub_name]
                for param in sub.params:
                    for opt in getattr(param, "opts", ()):
                        if opt.startswith("--") and opt not in ("--help",):
                            self.assertIn(opt, skill, f"flag {opt} of backlog {sub_name} missing from cfab/SKILL.md")
        finally:
            sys.path.remove(str(cli_root))

    def test_R10_T18_the_cfab_skill_names_every_verb_and_option_of_a_row(self) -> None:
        import sys

        cli_root = REPO_ROOT / "cfab" / "cfab-cli"
        sys.path.insert(0, str(cli_root))
        try:
            from cfab_cli.cli import cli

            commands = cli.commands["backlog"].commands
        finally:
            sys.path.remove(str(cli_root))
        skill = (SKILLS / "cfab" / "SKILL.md").read_text(encoding="utf-8")
        for name in ("counts", "trail", "confirm", "compare", "proposals", "proposal", "propose", "decide", "accept", "discard", "answer"):
            row = re.search(rf"(?m)^\| `backlog {name}[ `].*$", skill)
            self.assertIsNotNone(row, name)
            for param in commands[name].params:
                for opt in param.opts:
                    if opt.startswith("--") and opt != "--help":
                        self.assertRegex(row.group(0), rf"{opt}(?![\w-])", name)

    def test_R14_T3_store_part_lists_agree_on_backlogs_across_components(self) -> None:
        import sys

        branch_root = REPO_ROOT / "cfab" / "branch-lib"
        cli_root = REPO_ROOT / "cfab" / "cfab-cli"
        sys.path.insert(0, str(branch_root))
        sys.path.insert(0, str(cli_root))
        try:
            from cfab_branch import config as bcfg
            from cfab_cli.engine import bundle
            from cfab_cli.setup import assets

            self.assertIn("backlogs", bcfg.VERSIONED_CONTENT_DIRS)
            self.assertIn("backlogs", assets.BRANCH_DIRS)
            self.assertIn("backlogs", bundle.BACKLOGS_PREFIX)
        finally:
            sys.path.remove(str(cli_root))
            sys.path.remove(str(branch_root))

        for rel in ("codex/runtime.md", "agy/runtime.md"):
            self.assertIn("backlogs/", (DEPLOY / rel).read_text(encoding="utf-8"), rel)

    def test_R14_T4_no_stale_backup_wording_or_v2_backlog_filing_prompts(self) -> None:
        for rel in ("README.md", "cfab/deploy/README.md", "cfab/branch-lib/README.md"):
            txt = (REPO_ROOT / rel).read_text(encoding="utf-8")
            self.assertNotIn("--all-projects --include-planning", txt, f"stale backup command in {rel}")

        for rel in (
            "cfab/deploy/claude-skills/cfab-review/SKILL.md",
            "cfab/deploy/codex/review.md",
            "cfab/deploy/agy/review.md",
        ):
            txt = (REPO_ROOT / rel).read_text(encoding="utf-8")
            self.assertNotIn("Filing writes nothing", txt, f"stale v1 wording in {rel}")
            self.assertNotRegex(txt, r"(?m)^\| `file B-n`", f"stale v2 file B-n command in {rel}")


if __name__ == "__main__":
    unittest.main()
