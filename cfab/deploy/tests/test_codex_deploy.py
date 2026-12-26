"""Terminal adapter contracts and deployment ownership, using temporary homes.

Run: python3 -m unittest discover -s cfab/deploy/tests -p 'test_codex_*.py'
"""

import argparse
import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import re
import tempfile
import tomllib
import unittest
from unittest.mock import patch

MODULE = Path(__file__).resolve().parents[1] / "codex/deploy.py"
SETUP_CODEX = Path(__file__).resolve().parents[2] / "cfab-cli/cfab_cli/setup/codex.py"
CLAUDE_ONLY_AGENTS = {"index-mapper", "index-finalizer"}
SKIP_LINES = [
    "  SKIP skills/cfab-index (Claude Code only)",
    "  SKIP skills/cfab-sessions (Claude Code only)",
    "  SKIP agents/index-mapper (Claude Code only)",
    "  SKIP agents/index-finalizer (Claude Code only)",
]
spec = importlib.util.spec_from_file_location("codex_deploy", MODULE)
deploy = importlib.util.module_from_spec(spec)
spec.loader.exec_module(deploy)


class CodexDeployTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="cfab codex ")
        self.addCleanup(self.temp.cleanup)
        self.home = Path(self.temp.name)
        self.codex = self.home / ".codex"
        self.skills = self.home / ".agents/skills"
        self.codex.mkdir()
        self.config = self.codex / "config.toml"
        self.config.write_text('model = "user-model"\n')
        self.claude = self.home / ".claude/agents/plan-writer.md"
        self.claude.parent.mkdir(parents=True)
        self.claude.write_text("existing Claude agent\n")
        self.store = self.home / ".cfab/planning/epics.json"
        self.store.parent.mkdir(parents=True)
        self.store.write_text('{"epics": []}\n')

    def run_deploy(self, **kwargs):
        args = argparse.Namespace(home=self.home, codex_home=None, check=False,
                                  uninstall=False, dry_run=False, yes=True)
        for key, value in kwargs.items():
            setattr(args, key, value)
        with patch.object(deploy, "prerequisite"), contextlib.redirect_stdout(io.StringIO()):
            return deploy.run(args)

    def run_output(self, **kwargs):
        args = argparse.Namespace(home=self.home, codex_home=None, check=False,
                                  uninstall=False, dry_run=False, yes=True)
        for key, value in kwargs.items():
            setattr(args, key, value)
        out = io.StringIO()
        with patch.object(deploy, "prerequisite"), contextlib.redirect_stdout(out):
            code = deploy.run(args)
        return code, out.getvalue()

    def snapshot(self):
        return {str(p.relative_to(self.home)): p.read_bytes()
                for p in self.home.rglob("*") if p.is_file()}

    def test_render_has_all_roles_gateway_contracts_and_resolvable_prompts(self):
        files, block = deploy.render(self.home, self.codex, self.skills)
        sources = [p for p in (deploy.DEPLOY / "claude-agents").glob("*.md") if p.stem not in CLAUDE_ONLY_AGENTS]
        agents = {key: tomllib.loads(data.decode()) for key, data in files.items()
                  if key.startswith("agents/")}
        self.assertEqual(len(agents), len(sources))
        for agent in agents.values():
            self.assertTrue(agent["name"])
            self.assertTrue(agent["description"])
            self.assertIn("cfab", agent["developer_instructions"])
            self.assertIn("post_cascade", agent["developer_instructions"])
            self.assertNotIn("model", agent)
            self.assertNotIn("@@", agent["developer_instructions"])
        for phase in ("init", "execute", "qc", "triage"):
            key = f"skills/cfab-factory/references/prompts/{phase}.md"
            self.assertIn(key, files)
            prompt_path = str(self.skills / "cfab-factory/references/prompts" / f"{phase}.md")
            self.assertIn(prompt_path, agents[f"agents/factory-{phase}.toml"]["developer_instructions"])
            self.assertNotIn(b"run_in_background", files[key])
            self.assertNotIn(b"subagent_type", files[key])
            self.assertNotIn(b"CLAUDE_CODE_MAX", files[key])
            self.assertNotIn(b"depth-5", files[key])
        factory = files["skills/cfab-factory/references/workflow.md"]
        self.assertNotIn(b"--pid $$", factory)
        self.assertIn(str(self.codex / "cfab/factory-config.json").encode(), factory)
        self.assertIn("$cfab-planner", block)
        for name in ("cfab", "cfab-planner", "cfab-knowledge", "cfab-factory", "cfab-review"):
            expected = b"true" if name == "cfab" else b"false"
            self.assertIn(b"allow_implicit_invocation: " + expected,
                          files[f"skills/{name}/agents/openai.yaml"])

    def test_r15_stub_author_agent_and_prompt_are_rendered(self):
        files, _ = deploy.render(self.home, self.codex, self.skills)
        self.assertIn("agents/factory-stub-author.toml", files)
        self.assertIn("skills/cfab-factory/references/prompts/stub-author.md", files)
        instructions = tomllib.loads(files["agents/factory-stub-author.toml"].decode())["developer_instructions"]
        self.assertIn(str(self.skills / "cfab-factory/references/prompts/stub-author.md"), instructions)
        self.assertNotIn("~/.cfab/templates/factory/prompt_templates/", instructions)

    def test_r15_every_rendered_prompt_is_free_of_client_mechanics(self):
        files, _ = deploy.render(self.home, self.codex, self.skills)
        sources = sorted((deploy.DEPLOY / "cfab/templates/factory/prompt_templates").glob("*.md"))
        for source in sources:
            key = f"skills/cfab-factory/references/prompts/{source.name}"
            self.assertIn(key, files)
            for forbidden in (b"run_in_background", b"subagent_type", b"depth-5"):
                self.assertNotIn(forbidden, files[key], f"{forbidden!r} in {key}")

    def test_R15_T20_fr38_lens_and_checker_briefs_render_as_translated_prompts(self):
        files, _ = deploy.render(self.home, self.codex, self.skills)
        for name in ("lens.md", "checker.md"):
            key = f"skills/cfab-factory/references/prompts/{name}"
            self.assertIn(key, files)
            for forbidden in (b"run_in_background", b"subagent_type", b"depth-5"):
                self.assertNotIn(forbidden, files[key])

    def test_R16_T13_fr38_translated_qc_prompt_carries_no_client_mechanics(self):
        files, _ = deploy.render(self.home, self.codex, self.skills)
        qc = files["skills/cfab-factory/references/prompts/qc.md"].decode()
        for forbidden in ("run_in_background", "subagent_type", "depth-5", "Nested sub-agents are supported"):
            self.assertNotIn(forbidden, qc)

    def test_R18_T1_fr38_contract_checker_frontmatter_parses_as_the_generator_reads_it(self):
        meta, _ = deploy.frontmatter(deploy.DEPLOY / "claude-agents/factory-contract-checker.md")
        self.assertEqual(meta["name"], "factory-contract-checker")
        self.assertTrue(meta["description"])
        self.assertNotIn("\n", meta["description"])

    def test_R18_T7_R18_T8_fr38_contract_checker_renders_with_its_prompt(self):
        files, _ = deploy.render(self.home, self.codex, self.skills)
        self.assertIn("skills/cfab-factory/references/prompts/contract-checker.md", files)
        agent = tomllib.loads(files["agents/factory-contract-checker.toml"].decode())
        instructions = agent["developer_instructions"]
        self.assertIn(str(self.skills / "cfab-factory/references/prompts/contract-checker.md"), instructions)
        self.assertIn("post_cascade", instructions)
        self.assertNotIn("@@", instructions)
        self.assertNotIn("model", agent)
        sources = [p for p in (deploy.DEPLOY / "claude-agents").glob("*.md") if p.stem not in CLAUDE_ONLY_AGENTS]
        self.assertEqual(len([key for key in files if key.startswith("agents/")]), len(sources))
        self.assertIn(deploy.DEPLOY / "claude-agents/factory-contract-checker.md", sources)

    def _section(self, text, heading):
        match = re.search(rf"{re.escape(heading)}\n.*?(?=\n## |\Z)", text, re.S)
        self.assertIsNotNone(match, heading)
        return match.group(0)

    def test_r15_execute_foreground_section_translates_without_lens_or_skeptic(self):
        sources = (
            (deploy.DEPLOY / "cfab/templates/factory/prompt_templates/execute.md").read_text(),
            deploy.frontmatter(deploy.DEPLOY / "claude-agents/factory-execute.md")[1],
        )
        for source in sources:
            translated = deploy.translate(source, self.codex, self.skills)
            section = self._section(translated, "## Foreground Test Execution")
            self.assertIn("real ten-minute deadline", section)
            self.assertIn("crashed: timeout", section)
            self.assertNotIn("lens", section.lower())
            self.assertNotIn("skeptic", section.lower())
            self.assertNotIn("run_in_background", translated)
            self.assertNotIn("## Synchronous Execution", translated)

    WAVES = "run lens and checker tasks in bounded native subagent waves; wait for each wave before the next."

    def test_R20_T1_fr38_qc_synchronous_section_uses_the_waves_wording(self):
        source = (deploy.DEPLOY / "cfab/templates/factory/prompt_templates/qc.md").read_text()
        translated = deploy.translate(source, self.codex, self.skills)
        section = self._section(translated, "## Synchronous Execution")
        self.assertIn(self.WAVES, section)
        self.assertNotIn("calibration skeptic", translated)

    def test_R20_T2_fr38_triage_background_bullet_uses_the_waves_wording(self):
        source = (deploy.DEPLOY / "cfab/templates/factory/prompt_templates/triage.md").read_text()
        translated = deploy.translate(source, self.codex, self.skills)
        self.assertIn(self.WAVES, translated)
        self.assertNotIn("calibration skeptic", translated)

    def test_R20_T3_fr38_qc_and_triage_agents_use_the_waves_wording(self):
        for name in ("factory-qc.md", "factory-triage.md"):
            with self.subTest(name=name):
                body = deploy.frontmatter(deploy.DEPLOY / "claude-agents" / name)[1]
                translated = deploy.translate(body, self.codex, self.skills)
                self.assertIn(self.WAVES, translated)
                self.assertNotIn("calibration skeptic", translated)

    def test_R20_T4_fr9_workflow_resolves_models_with_the_codex_client_and_config(self):
        files, _ = deploy.render(self.home, self.codex, self.skills)
        workflow = files["skills/cfab-factory/references/workflow.md"].decode()
        self.assertIn(f"resolve_models --client codex --config {self.codex / 'cfab/factory-config.json'}", workflow)
        self.assertNotIn("--client claude-code", workflow)
        self.assertNotIn("~/.cfab/factory/config.json", workflow)

    def test_R20_T5_fr38_render_includes_the_contract_checker_and_new_prompts(self):
        files, _ = deploy.render(self.home, self.codex, self.skills)
        self.assertIn("agents/factory-contract-checker.toml", files)
        for name in ("lens.md", "checker.md", "contract-checker.md"):
            self.assertIn(f"skills/cfab-factory/references/prompts/{name}", files)
        instructions = tomllib.loads(files["agents/factory-contract-checker.toml"].decode())["developer_instructions"]
        self.assertIn(str(self.skills / "cfab-factory/references/prompts/contract-checker.md"), instructions)

    def _codex_factory(self):
        return (deploy.DEPLOY / "codex/factory.md").read_text()

    def test_R20_T6_fr9_codex_factory_resolves_models_and_stops_on_failure(self):
        text = re.sub(r"\s+", " ", self._codex_factory())
        self.assertIn("resolve_models --client codex --config @@CODEX_HOME@@/cfab/factory-config.json", text)
        self.assertIn("prints its warnings", text)
        self.assertIn("on `ok: false`", text)
        self.assertIn("Choosing a model for a tier is an edit to `@@CODEX_HOME@@/cfab/factory-config.json`", text)

    def test_R20_T7_fr9_codex_factory_names_no_concrete_model(self):
        self.assertIsNone(re.search(r"gpt-|opus|sonnet|haiku|fable|claude-|\bo[0-9]\w*", self._codex_factory(), re.I))

    def test_R20_T8_fr38_codex_factory_describes_workers_and_sweep(self):
        text = re.sub(r"\s+", " ", self._codex_factory())
        self.assertIn("Lens and checker workers return records; QC and triage write `findings.json` only through bookkeeping", text)
        self.assertIn("the contract checker is a role like the others", text)
        self.assertIn("with `verify` unset (as with no config at all) every role runs on the session model", text)
        self.assertIn("QC reports the sweep as skipped", text)
        self.assertNotIn("Lens/skeptic workers", text)

    def test_R20_T9_fr38_check_after_a_render_reports_no_drift(self):
        self.assertEqual(self.run_deploy(), 0)
        self.assertEqual(self.run_deploy(check=True), 0)

    def test_r15_factory_workflow_uses_the_codex_client_and_config(self):
        files, _ = deploy.render(self.home, self.codex, self.skills)
        workflow = files["skills/cfab-factory/references/workflow.md"].decode()
        self.assertIn("--client codex", workflow)
        self.assertNotIn("--client claude-code", workflow)
        self.assertIn(f"--config {self.codex / 'cfab/factory-config.json'}", workflow)
        self.assertNotIn("~/.cfab/factory/config.json", workflow)

    def test_r15_prompt_path_list_is_derived_from_the_source_tree(self):
        tree = self.home / "source-tree"
        prompts = tree / "cfab/templates/factory/prompt_templates"
        prompts.mkdir(parents=True)
        (prompts / "extra-phase.md").write_text("extra\n")
        text = "Read ~/.cfab/templates/factory/prompt_templates/extra-phase.md first."
        with patch.object(deploy, "DEPLOY", tree):
            translated = deploy.translate(text, self.codex, self.skills)
        self.assertIn(str(self.skills / "cfab-factory/references/prompts/extra-phase.md"), translated)
        self.assertNotIn("~/.cfab/templates", translated)

    def test_R17_T17_fr38_background_bullet_translates_without_a_skeptic(self):
        templates = importlib.util.spec_from_file_location("factory_templates", MODULE.parents[1] / "tests/test_factory_templates.py")
        guards = importlib.util.module_from_spec(templates)
        templates.loader.exec_module(guards)
        translated = deploy.translate(guards.BACKGROUND_RUN_BULLET, self.codex, self.skills)
        self.assertNotIn("run_in_background", translated)
        self.assertNotIn("skeptic", translated)

    def test_R17_T18_fr38_translated_triage_prompt_has_no_mechanics_skeptic_or_informational(self):
        files, _ = deploy.render(self.home, self.codex, self.skills)
        triage = files["skills/cfab-factory/references/prompts/triage.md"].decode()
        for forbidden in ("run_in_background", "calibration skeptic", "Informational"):
            self.assertNotIn(forbidden, triage)
        self.assertIn("Use bounded native Codex subagent waves as described in the runtime conventions.", triage)

    def test_r23_review_workflow_carries_the_decision_points(self):
        files, _ = deploy.render(self.home, self.codex, self.skills)
        workflow = files["skills/cfab-review/references/workflow.md"].decode()
        self.assertIn("Decisions needed:", workflow)
        self.assertIn("## Decisions (", workflow)

    def test_toml_preserves_quotes_backslashes_unicode_and_newlines(self):
        body = 'Read "x".\nPath C:\\new\\tree.\nLiteral \\n, $(), ``` and """.\n→\n'
        result = deploy.toml_agent("sample", 'A "quoted" description', body)
        self.assertEqual(tomllib.loads(result.decode())["developer_instructions"], body)

    def test_dry_run_and_check_are_read_only(self):
        before = self.snapshot()
        self.assertEqual(self.run_deploy(dry_run=True), 0)
        self.assertEqual(self.run_deploy(check=True), 3)
        self.assertEqual(self.snapshot(), before)

    def test_install_idempotence_preserves_other_clients_and_live_store(self):
        before = self.snapshot()
        self.assertEqual(self.run_deploy(), 0)
        installed = self.snapshot()
        for path, content in before.items():
            self.assertEqual(installed[path], content)
        self.assertEqual(self.run_deploy(), 0)
        self.assertEqual(self.snapshot(), installed)
        self.assertEqual(self.run_deploy(check=True), 0)

    def test_bootstrap_uses_active_override_and_preserves_user_instructions(self):
        default = self.codex / "AGENTS.md"
        override = self.codex / "AGENTS.override.md"
        default.write_text("Default user instructions\n")
        override.write_text("Temporary user instructions\n")
        self.run_deploy()
        self.assertEqual(default.read_text(), "Default user instructions\n")
        self.assertTrue(override.read_text().startswith("Temporary user instructions\n"))
        self.assertIn(deploy.BEGIN, override.read_text())
        self.run_deploy(uninstall=True)
        self.assertEqual(override.read_text().strip(), "Temporary user instructions")
        self.assertEqual(default.read_text(), "Default user instructions\n")

    def test_bootstrap_moves_when_override_appears(self):
        self.run_deploy()
        override = self.codex / "AGENTS.override.md"
        override.write_text("New override\n")
        self.assertEqual(self.run_deploy(check=True), 3)
        self.run_deploy()
        self.assertFalse((self.codex / "AGENTS.md").exists())
        self.assertIn(deploy.BEGIN, override.read_text())
        self.assertEqual(self.run_deploy(check=True), 0)

    def test_uninstall_preserves_edited_and_unrelated_files(self):
        self.run_deploy()
        edited = self.skills / "cfab/SKILL.md"
        edited.write_text("User's modified CFAB skill\n")
        unrelated = self.skills / "another-skill/SKILL.md"
        unrelated.parent.mkdir()
        unrelated.write_text("Unrelated skill\n")
        self.assertEqual(self.run_deploy(uninstall=True), 3)
        self.assertEqual(edited.read_text(), "User's modified CFAB skill\n")
        self.assertEqual(unrelated.read_text(), "Unrelated skill\n")
        self.assertFalse((self.skills / "cfab-factory").exists())
        self.assertFalse(list((self.codex / "agents").glob("*.toml")))
        self.assertEqual(self.claude.read_text(), "existing Claude agent\n")

    def test_uninstall_without_source_checkout(self):
        self.run_deploy()
        with patch.object(deploy, "DEPLOY", self.home / "missing-source"):
            self.assertEqual(self.run_deploy(uninstall=True), 0)
        self.assertFalse(list(self.skills.glob("cfab*")))
        self.assertTrue(self.skills.is_dir())
        self.assertEqual(self.config.read_text(), 'model = "user-model"\n')

    def test_changed_owned_file_is_backed_up_before_redeploy(self):
        self.run_deploy()
        agent = self.codex / "agents/plan-writer.toml"
        edited = b"User's local changes\n"
        agent.write_bytes(edited)
        self.assertEqual(self.run_deploy(check=True), 3)
        self.run_deploy()
        backup = self.codex / "cfab/backups" / deploy.digest(edited)
        self.assertEqual(backup.read_bytes(), edited)
        self.assertEqual(self.run_deploy(check=True), 0)

    def test_unmanaged_collision_fails_before_any_write(self):
        other = self.codex / "agents/plan-writer.toml"
        other.parent.mkdir()
        other.write_text("User's unrelated agent\n")
        before = self.snapshot()
        with self.assertRaisesRegex(ValueError, "Unmanaged"):
            self.run_deploy()
        self.assertEqual(self.snapshot(), before)

    def test_manifest_cannot_escape_target_roots(self):
        self.run_deploy()
        path = self.codex / "cfab/deploy-manifest.json"
        manifest = json.loads(path.read_text())
        manifest["artifacts"]["agents/../../config.toml"] = deploy.digest(self.config.read_bytes())
        path.write_text(json.dumps(manifest))
        before = self.snapshot()
        with self.assertRaisesRegex(ValueError, "Invalid manifest"):
            self.run_deploy(uninstall=True)
        self.assertEqual(self.snapshot(), before)

    def test_symlinked_skill_is_not_followed(self):
        self.skills.mkdir(parents=True)
        other = self.home / "unrelated"
        other.mkdir()
        (other / "SKILL.md").write_text("Unrelated skill\n")
        (self.skills / "cfab").symlink_to(other, target_is_directory=True)
        with self.assertRaisesRegex(ValueError, "symlinked"):
            self.run_deploy()
        self.assertEqual((other / "SKILL.md").read_text(), "Unrelated skill\n")

    def test_R32_T1_fr50_tester_and_fixer_roles_render_with_resolvable_prompts(self):
        files, _ = deploy.render(self.home, self.codex, self.skills)
        for role, prompt in (("factory-tester", "tester.md"), ("factory-fixer", "fixer.md")):
            with self.subTest(role=role):
                self.assertIn(f"agents/{role}.toml", files)
                self.assertIn(f"skills/cfab-factory/references/prompts/{prompt}", files)
                instructions = tomllib.loads(files[f"agents/{role}.toml"].decode())["developer_instructions"]
                self.assertIn(str(self.skills / "cfab-factory/references/prompts" / prompt), instructions)
                self.assertNotIn("~/.cfab/templates/factory/prompt_templates/", instructions)

    def test_R32_T2_fr50_translated_tester_keeps_its_timeouts_section(self):
        files, _ = deploy.render(self.home, self.codex, self.skills)
        rendered = timeouts_section(files["skills/cfab-factory/references/prompts/tester.md"].decode())
        source = timeouts_section((deploy.DEPLOY / "cfab/templates/factory/prompt_templates/tester.md").read_text())
        self.assertTrue(source)
        self.assertEqual(rendered, source)
        self.assertNotIn("do not detach", rendered)

    def test_R32_T3_fr50_translated_factory_skill_uses_user_input_and_dollar_commands(self):
        files, _ = deploy.render(self.home, self.codex, self.skills)
        workflow = files["skills/cfab-factory/references/workflow.md"].decode()
        branch_step = workflow.split("2. **Resolve the repo branch.**", 1)[1].split("\n3. ", 1)[0]
        self.assertIn("the available user-input capability", branch_step)
        self.assertIn("**Track** (third question)", branch_step)
        self.assertNotIn("the AskUserQuestion tool", workflow)
        self.assertIn("$cfab-factory resume {run_id}", workflow)

    def test_R32_T4_fr50_factory_notes_cover_testing_on_codex(self):
        notes = " ".join((deploy.DEPLOY / "codex/factory.md").read_text().split())
        for phrase in ("`factory-tester`", "`factory-fixer`", "track question through the user-input capability",
                       "ends its turn", "tracked `timeout` processes", "poll that session until it exits",
                       "`playwright-cli` and SSH run from the Codex shell exactly as the project's instructions say"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, notes)

    def test_R32_T5_fr50_review_notes_cover_reruns_and_sign_off(self):
        notes = " ".join((deploy.DEPLOY / "codex/review.md").read_text().split())
        self.assertIn("Reruns go through the tester role", notes)
        self.assertIn("`mode: rerun`", notes)
        self.assertIn("At `finish`, record the sign-off with `cfab record-sign-off", notes)

    def test_R32_T6_fr50_new_prompts_render_without_client_mechanics(self):
        files, _ = deploy.render(self.home, self.codex, self.skills)
        for name in ("tester.md", "fixer.md", "test-checker.md"):
            key = f"skills/cfab-factory/references/prompts/{name}"
            self.assertIn(key, files)
            for forbidden in (b"run_in_background", b"subagent_type", b"depth-5"):
                self.assertNotIn(forbidden, files[key], f"{forbidden!r} in {key}")

    def test_R32_T7_fr50_notes_launch_no_nested_cli_and_pass_no_alias(self):
        for name in ("factory.md", "review.md"):
            text = (deploy.DEPLOY / "codex" / name).read_text()
            with self.subTest(notes=name):
                self.assertEqual(NESTED_CLI.findall(text), [])
                self.assertEqual(MODEL_ALIAS.findall(text), [])
        self.assertTrue(NESTED_CLI.search("then run `codex exec` for the tester"))
        self.assertTrue(MODEL_ALIAS.search("dispatch it with model: sonnet"))

    def test_R32_T8_fr50_check_after_regeneration_reports_no_drift(self):
        self.assertEqual(self.run_deploy(), 0)
        for role in ("factory-tester", "factory-fixer"):
            self.assertTrue((self.codex / "agents" / f"{role}.toml").is_file())
        self.assertEqual(self.run_deploy(check=True), 0)

    def test_R32_T9_fr50_rendering_never_touches_the_real_codex_home(self):
        # A decoy stands in for the user's home, so the test never reads the real one.
        outer = tempfile.TemporaryDirectory(prefix="cfab codex real ")
        self.addCleanup(outer.cleanup)
        real = Path(outer.name) / ".codex"
        (real / "agents").mkdir(parents=True)
        (real / "AGENTS.md").write_text("their notes\n")
        (real / "agents" / "factory-tester.toml").write_text("their agent\n")
        self.assertFalse(real == self.codex or real.is_relative_to(self.home))
        before = owned_snapshot(real)
        with patch.dict(os.environ, {"CODEX_HOME": str(real), "HOME": outer.name}):
            deploy.render(self.home, self.codex, self.skills)
            self.assertEqual(self.run_deploy(), 0)
            self.assertEqual(self.run_deploy(check=True), 0)
        self.assertEqual(owned_snapshot(real), before)
        manifest = json.loads((self.codex / "cfab/deploy-manifest.json").read_text())
        for key in manifest["artifacts"]:
            self.assertTrue(deploy.destination(key, self.codex, self.skills).is_relative_to(self.home))

    def test_R32_T10_fr50_role_count_follows_the_source_agents(self):
        sources = {path.stem for path in (deploy.DEPLOY / "claude-agents").glob("*.md")}
        self.assertTrue({"factory-tester", "factory-fixer"} <= sources)
        files, _ = deploy.render(self.home, self.codex, self.skills)
        roles = {Path(key).stem for key in files if key.startswith("agents/")}
        self.assertEqual(roles, sources - CLAUDE_ONLY_AGENTS)

    def test_R12_T1_the_render_includes_the_case_agents_brief(self):
        files, _ = deploy.render(self.home, self.codex, self.skills)
        self.assertIn("skills/cfab-factory/references/prompts/case-agent.md", files)

    def test_R12_T2_the_briefs_path_resolves_wherever_it_is_named(self):
        files, _ = deploy.render(self.home, self.codex, self.skills)
        prompts = {name: files[f"skills/cfab-factory/references/prompts/{name}"].decode()
                   for name in ("tester.md", "case-agent.md")}
        self.assertIn(str(self.skills / "cfab-factory/references/prompts/case-agent.md"), prompts["tester.md"])
        self.assertIn(str(self.skills / "cfab-factory/references/prompts/tester.md"), prompts["case-agent.md"])
        for name, text in prompts.items():
            self.assertNotIn("~/.cfab/templates/factory/prompt_templates/", text, name)

    def test_R12_T3_the_translated_tester_keeps_the_batch_rules(self):
        files, _ = deploy.render(self.home, self.codex, self.skills)
        text = files["skills/cfab-factory/references/prompts/tester.md"].decode()
        self.assertEqual(batch_rule_problems(text), [])
        for rule in BATCH_RULES:
            self.assertEqual(batch_rule_problems(" ".join(text.split()).replace(rule, "")), [f"missing {rule!r}"])

    def test_R12_T4_the_translated_timeouts_section_holds_the_replay_row(self):
        files, _ = deploy.render(self.home, self.codex, self.skills)
        rendered = timeouts_section(files["skills/cfab-factory/references/prompts/tester.md"].decode())
        source = timeouts_section((deploy.DEPLOY / "cfab/templates/factory/prompt_templates/tester.md").read_text())
        self.assertEqual(rendered, source)
        self.assertIn("| replay | 3 minutes for each spec, at least 10 minutes |", rendered)

    def test_R12_T5_the_notes_describe_case_agents(self):
        self.assertEqual(case_agent_note_problems((deploy.DEPLOY / "codex/factory.md").read_text()), [])

    def test_R12_T12_the_note_guard_fails_on_a_broken_copy(self):
        notes = " ".join((deploy.DEPLOY / "codex/factory.md").read_text().split())
        for phrase in CASE_AGENT_NOTES:
            self.assertEqual(case_agent_note_problems(notes.replace(phrase, "")), [f"missing {phrase!r}"])

    def test_R15_T1_render_leaves_out_the_index_skill_and_its_agents(self):
        files, _ = deploy.render(self.home, self.codex, self.skills)
        self.assertFalse([key for key in files if key.startswith(("skills/cfab-index/", "skills/cfab-sessions/"))])
        self.assertNotIn("agents/index-mapper.toml", files)
        self.assertNotIn("agents/index-finalizer.toml", files)

    def test_R15_T2_rendered_agents_are_the_sources_less_the_two_and_the_five_skills_stay(self):
        files, _ = deploy.render(self.home, self.codex, self.skills)
        sources = {path.stem for path in (deploy.DEPLOY / "claude-agents").glob("*.md")}
        names = {tomllib.loads(data.decode())["name"] for key, data in files.items() if key.startswith("agents/")}
        self.assertEqual(names, sources - CLAUDE_ONLY_AGENTS)
        for name in ("cfab", "cfab-planner", "cfab-knowledge", "cfab-factory", "cfab-review"):
            for part in ("SKILL.md", "references/workflow.md", "agents/openai.yaml"):
                self.assertIn(f"skills/{name}/{part}", files)

    def test_R15_T3_run_prints_one_skip_line_per_left_out_source(self):
        for kwargs in ({}, {"dry_run": True}, {"check": True}):
            _, output = self.run_output(**kwargs)
            lines = output.splitlines()
            for line in SKIP_LINES:
                self.assertEqual(lines.count(line), 1, (kwargs, line))

    def test_R15_T4_skip_lines_are_neither_a_change_nor_a_kept_file(self):
        source = SETUP_CODEX.read_text(encoding="utf-8")
        change = re.compile(re.search(r'_CHANGE = re\.compile\(r"(.+?)"\)', source).group(1))
        keep = re.compile(re.search(r'_KEEP = re\.compile\(r"(.+?)"\)', source).group(1))
        for line in SKIP_LINES:
            self.assertIsNone(change.match(line), line)
            self.assertIsNone(keep.match(line), line)
            self.assertFalse(line.lstrip().startswith(("WRITE", "REMOVE", "KEEP")), line)

    def test_R15_T5_uninstall_prints_no_skip_line(self):
        self.assertEqual(self.run_deploy(), 0)
        _, output = self.run_output(uninstall=True)
        self.assertNotIn("SKIP", output)

    def test_R15_T6_knowledge_workflow_says_the_initial_index_is_claude_code_only(self):
        files, _ = deploy.render(self.home, self.codex, self.skills)
        workflow = re.sub(r"\s+", " ", files["skills/cfab-knowledge/references/workflow.md"].decode())
        found = [s for s in re.split(r"(?<=[.!?])\s+", workflow)
                 if "initial index of a project runs in Claude Code only" in s]
        self.assertTrue(found)
        self.assertNotIn("$cfab-index", workflow)
        self.assertNotIn("/cfab-index", workflow)
        for sentence in found:
            self.assertNotIn("Codex only", sentence)

    def test_R15_T7_deploy_then_check_has_no_drift_and_the_manifest_omits_the_left_out(self):
        self.assertEqual(self.run_deploy(), 0)
        self.assertEqual(self.run_deploy(check=True), 0)
        manifest = json.loads((self.codex / "cfab/deploy-manifest.json").read_text())
        for key in manifest["artifacts"]:
            self.assertFalse(key.startswith(("skills/cfab-index/", "skills/cfab-sessions/")), key)
            self.assertNotIn(key, ("agents/index-mapper.toml", "agents/index-finalizer.toml"))


NESTED_CLI = re.compile(r"\b(?:codex|claude)\s+(?:exec|-p|--print|--model)\b|\bnested\s+`?(?:codex|claude)\b", re.I)
MODEL_ALIAS = re.compile(r"\b(?:opus|sonnet|haiku)\b", re.I)


BATCH_RULES = ("Wait for every agent of a batch before the next one", "`serial` first",
               "drive again, alone, every case that came back `fail`")
CASE_AGENT_NOTES = ("case agents are nested workers of the tester", "write only their case's evidence, spec and result file",
                    "use 1 for `parallel_cases` when no slot is free")


def batch_rule_problems(text: str) -> list:
    return [f"missing {rule!r}" for rule in BATCH_RULES if rule not in " ".join(text.split())]


def case_agent_note_problems(notes: str) -> list:
    return [f"missing {phrase!r}" for phrase in CASE_AGENT_NOTES if phrase not in " ".join(notes.split())]


def timeouts_section(text: str) -> str:
    match = re.search(r"^## Environment Step Timeouts\n.*?(?=^## |\Z)", text, re.M | re.S)
    return match.group(0) if match else ""


def owned_snapshot(codex_home: Path) -> dict:
    # Only the paths the generator owns: other Codex sessions may be writing the rest of a real home.
    paths = [codex_home / "cfab/deploy-manifest.json", codex_home / "AGENTS.md", codex_home / "AGENTS.override.md"]
    paths += sorted((codex_home / "agents").glob("*.toml")) if (codex_home / "agents").is_dir() else []
    return {str(path): (path.stat().st_mtime_ns, path.stat().st_size) for path in paths if path.is_file()}


if __name__ == "__main__":
    unittest.main()
