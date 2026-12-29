"""Unit tests for the Antigravity (agy) plugin adapter in cfab/deploy/agy/deploy.py."""

from __future__ import annotations

import argparse
import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

DEPLOY = Path(__file__).resolve().parents[1]
ADAPTER = DEPLOY / "agy" / "deploy.py"


def _load_adapter():
    spec = importlib.util.spec_from_file_location("agy_deploy_under_test", str(ADAPTER))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


CASE_AGENT_NOTES = ("Case agents need write tools, unlike checkers", "EnableWriteTools: true",
                    "only their case's evidence, spec and result file")


BATCH_RULES = ("Wait for every agent of a batch before the next one", "`serial` first",
               "drive again, alone, every case that came back `fail`")


def _flat(text: str) -> str:
    return " ".join(text.split())


def _notes(name: str) -> str:
    return _flat((DEPLOY / "agy" / name).read_text(encoding="utf-8"))


def batch_rule_problems(text: str) -> list[str]:
    return [f"missing {rule!r}" for rule in BATCH_RULES if rule not in text]


def case_agent_note_problems(notes: str) -> list[str]:
    return [f"missing {phrase!r}" for phrase in CASE_AGENT_NOTES if phrase not in notes]


def _fake_store(root: Path) -> Path:
    store = root / "store"
    for rel in (
        "templates/factory/factory_bookkeeping/__main__.py",
        "templates/factory/run-state-schema.md",
        "templates/factory/project-json-contract.md",
    ):
        target = store / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("# stub\n", encoding="utf-8")
    return store


def _fake_bin(root: Path) -> Path:
    bin_dir = root / "bin"
    bin_dir.mkdir(exist_ok=True)
    for name in ("cfab", "agy"):
        exe = bin_dir / name
        exe.write_text(f"#!/bin/sh\necho '{name} 1.0.0'\n", encoding="utf-8")
        exe.chmod(0o755)
    return bin_dir


class TestAgyDeployRender(unittest.TestCase):
    def setUp(self) -> None:
        self.mod = _load_adapter()
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.home = self.root / "home"
        self.gemini = self.root / "gemini-config"
        self.home.mkdir()

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_R12_T6_renders_all_6_skills_20_agents_13_prompts_plugin_json_and_rules(self) -> None:
        outputs = self.mod.render(self.home, self.gemini)
        self.assertIn("plugin.json", outputs)
        self.assertIn("rules/AGENTS.md", outputs)

        manifest = json.loads(outputs["plugin.json"].decode("utf-8"))
        self.assertEqual(manifest["name"], "cfab")
        self.assertRegex(manifest["version"], r"^\d+\.\d+\.\d+$")

        skill_files = sorted(k for k in outputs if k.startswith("skills/") and k.endswith("/SKILL.md"))
        self.assertEqual(
            skill_files,
            [
                "skills/cfab-backlog/SKILL.md",
                "skills/cfab-factory/SKILL.md",
                "skills/cfab-index/SKILL.md",
                "skills/cfab-knowledge/SKILL.md",
                "skills/cfab-planner/SKILL.md",
                "skills/cfab-review/SKILL.md",
                "skills/cfab-sessions/SKILL.md",
                "skills/cfab/SKILL.md",
            ],
        )

        agent_files = sorted(k for k in outputs if k.startswith("agents/") and k.endswith(".md"))
        self.assertEqual(len(agent_files), 21)
        self.assertIn("agents/index-mapper.md", agent_files)
        self.assertIn("agents/index-finalizer.md", agent_files)
        self.assertIn("agents/factory-qc.md", agent_files)

        prompt_files = sorted(k for k in outputs if k.startswith("skills/cfab-factory/references/prompts/"))
        self.assertEqual(len(prompt_files), 13)
        self.assertIn("skills/cfab-factory/references/prompts/case-agent.md", prompt_files)

    def _prompt(self, name: str) -> str:
        outputs = self.mod.render(self.home, self.gemini)
        return outputs[f"skills/cfab-factory/references/prompts/{name}"].decode("utf-8")

    def test_R12_T7_the_case_agent_briefs_path_resolves(self) -> None:
        for name in ("tester.md", "case-agent.md"):
            self.assertNotIn("~/.cfab/templates/factory/prompt_templates/", self._prompt(name), name)
        self.assertIn("references/prompts/case-agent.md", self._prompt("tester.md"))

    def test_R12_T8_the_translated_tester_keeps_the_batch_rules(self) -> None:
        text = _flat(self._prompt("tester.md"))
        self.assertEqual(batch_rule_problems(text), [])
        for rule in BATCH_RULES:
            self.assertEqual(batch_rule_problems(text.replace(rule, "")), [f"missing {rule!r}"])

    def test_R12_T9_the_notes_give_case_agents_write_tools(self) -> None:
        for name in ("factory.md", "runtime.md"):
            self.assertEqual(case_agent_note_problems(_notes(name)), [], name)
        self.assertIn("use 1 for `parallel_cases`", _notes("factory.md"))

    def test_R12_T10_checkers_stay_read_only_in_the_notes(self) -> None:
        self.assertIn("Lens and checker workers return structured records only (spawn them read-only with "
                      "`define_subagent(..., EnableWriteTools=false, EnableSubagentTools=false)`", _notes("factory.md"))
        self.assertIn("read-only nested workers (such as QC lenses, checkers,", _notes("runtime.md"))

    def test_R12_T11_rendering_touches_only_the_folders_it_was_given(self) -> None:
        def tree() -> dict[str, bytes]:
            return {str(path): path.read_bytes() for path in self.root.rglob("*") if path.is_file()}

        decoy = self.root / "real-home" / ".cfab" / "templates" / "factory"
        decoy.mkdir(parents=True)
        (decoy / "config.json").write_text("{}", encoding="utf-8")
        before = tree()
        with patch.dict(os.environ, {"HOME": str(self.root / "real-home")}):
            self.mod.render(self.home, self.gemini)
        self.assertEqual(tree(), before)

    def test_R12_T12_the_note_guard_fails_on_a_broken_copy(self) -> None:
        for name in ("factory.md", "runtime.md"):
            for phrase in CASE_AGENT_NOTES:
                self.assertEqual(case_agent_note_problems(_notes(name).replace(phrase, "")), [f"missing {phrase!r}"])

    def test_factory_translation_targets_agy_and_keeps_slash_commands(self) -> None:
        outputs = self.mod.render(self.home, self.gemini)
        factory_skill = outputs["skills/cfab-factory/SKILL.md"].decode("utf-8")
        factory_workflow = outputs["skills/cfab-factory/references/workflow.md"].decode("utf-8")
        qc_prompt = outputs["skills/cfab-factory/references/prompts/qc.md"].decode("utf-8")

        self.assertIn("--client agy", factory_skill)
        self.assertIn("--client agy", factory_workflow)
        self.assertNotIn("--client claude-code", factory_workflow)
        self.assertIn(str(self.gemini / "cfab/factory-config.json"), factory_skill)
        self.assertIn("python3 -m factory_bookkeeping", factory_workflow)
        self.assertNotIn("python -m factory_bookkeeping", factory_workflow)
        self.assertNotIn("--pid $$", factory_workflow)
        self.assertIn("/cfab-factory", factory_workflow)
        self.assertNotIn("$cfab-factory", factory_workflow)
        self.assertNotIn("run_in_background: true", qc_prompt)
        self.assertIn("invoke_subagent", qc_prompt)

    def test_rules_file_stays_well_under_antigravity_24kb_limit(self) -> None:
        outputs = self.mod.render(self.home, self.gemini)
        rules_bytes = outputs["rules/AGENTS.md"]
        self.assertLess(len(rules_bytes), 24_000)

    def test_agents_declare_explicit_tools_per_role(self) -> None:
        outputs = self.mod.render(self.home, self.gemini)

        def frontmatter(agent: str) -> str:
            text = outputs[f"agents/{agent}.md"].decode("utf-8")
            return text.split("\n---\n", 1)[0]

        # All agents must declare run_command + subagent: true so agy does not load them read-only.
        for key in outputs:
            if key.startswith("agents/") and key.endswith(".md"):
                fm = frontmatter(Path(key).stem)
                self.assertIn("subagent: true", fm, key)
                self.assertIn("  - run_command", fm, key)
                self.assertIn("  - read_file", fm, key)

        # Write-enabled phase agents without nested subagents
        for agent in ("factory-init", "factory-stub-author", "factory-execute", "rd-writer", "index-mapper"):
            fm = frontmatter(agent)
            self.assertIn("  - write_file", fm, agent)
            self.assertIn("  - edit_file", fm, agent)
            self.assertNotIn("  - invoke_subagent", fm, agent)

        # Read-only worktree inspector with nested subagents
        qc_fm = frontmatter("factory-qc")
        self.assertNotIn("  - write_file", qc_fm)
        self.assertNotIn("  - edit_file", qc_fm)
        self.assertIn("  - invoke_subagent", qc_fm)
        self.assertIn("  - define_subagent", qc_fm)

        # Read-only contract checker without write or nested subagents
        cc_fm = frontmatter("factory-contract-checker")
        self.assertNotIn("  - write_file", cc_fm)
        self.assertNotIn("  - edit_file", cc_fm)
        self.assertNotIn("  - invoke_subagent", cc_fm)

        # Write + nested subagent phases
        for agent in ("factory-triage", "factory-tester", "factory-fixer"):
            fm = frontmatter(agent)
            self.assertIn("  - write_file", fm, agent)
            self.assertIn("  - edit_file", fm, agent)
            self.assertIn("  - invoke_subagent", fm, agent)
            self.assertIn("  - define_subagent", fm, agent)


class TestAgyDeployLifecycle(unittest.TestCase):
    def setUp(self) -> None:
        self.mod = _load_adapter()
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.home = self.root / "home"
        self.gemini = self.root / "gemini-config"
        self.home.mkdir()
        self.store = _fake_store(self.root)
        self.bin_dir = _fake_bin(self.root)
        self._orig_env = (os.environ.get("CFAB_DIR"), os.environ.get("PATH"))
        os.environ["CFAB_DIR"] = str(self.store)
        os.environ["PATH"] = f"{self.bin_dir}{os.pathsep}{os.environ.get('PATH', '')}"

    def tearDown(self) -> None:
        cfab_dir, path = self._orig_env
        if cfab_dir is None:
            os.environ.pop("CFAB_DIR", None)
        else:
            os.environ["CFAB_DIR"] = cfab_dir
        if path is None:
            os.environ.pop("PATH", None)
        else:
            os.environ["PATH"] = path
        self.tmp.cleanup()

    def _run(self, *, check=False, uninstall=False, dry_run=False, yes=True) -> tuple[int, str]:
        args = argparse.Namespace(
            check=check,
            uninstall=uninstall,
            dry_run=dry_run,
            yes=yes,
            home=self.home,
            gemini_config=self.gemini,
            skip_prerequisite_commands=True,
        )
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = self.mod.run(args)
        return code, buf.getvalue()

    def test_dry_run_writes_nothing_and_deploy_then_check_is_clean(self) -> None:
        code, out = self._run(dry_run=True)
        self.assertEqual(code, 0)
        self.assertIn("DRY RUN", out)
        self.assertFalse((self.gemini / "plugins" / "cfab").exists())

        code, _ = self._run()
        self.assertEqual(code, 0)
        self.assertTrue((self.gemini / "plugins" / "cfab" / "plugin.json").is_file())
        self.assertTrue((self.gemini / "cfab" / "deploy-manifest.json").is_file())

        code, out = self._run(check=True)
        self.assertEqual(code, 0)
        self.assertIn("matches source", out)

    def test_check_detects_drift_and_uninstall_keeps_edited_files(self) -> None:
        self.assertEqual(self._run()[0], 0)
        edited = self.gemini / "plugins" / "cfab" / "rules" / "AGENTS.md"
        edited.write_text("# user edit\n", encoding="utf-8")

        code, out = self._run(check=True)
        self.assertEqual(code, 3)
        self.assertIn("drift detected", out)

        code, out = self._run(uninstall=True)
        self.assertEqual(code, 3)
        self.assertIn("KEEP edited artifact", out)
        self.assertTrue(edited.is_file())
        self.assertFalse((self.gemini / "plugins" / "cfab" / "plugin.json").exists())

    def test_clean_uninstall_removes_plugin_and_manifest(self) -> None:
        self.assertEqual(self._run()[0], 0)
        code, _ = self._run(uninstall=True)
        self.assertEqual(code, 0)
        self.assertFalse((self.gemini / "plugins" / "cfab").exists())
        self.assertFalse((self.gemini / "cfab" / "deploy-manifest.json").exists())

    def test_refuses_unmanaged_existing_file(self) -> None:
        unmanaged = self.gemini / "plugins" / "cfab" / "plugin.json"
        unmanaged.parent.mkdir(parents=True)
        unmanaged.write_text('{"name": "someone-else"}\n', encoding="utf-8")
        with self.assertRaises(ValueError) as ctx:
            self._run()
        self.assertIn("Unmanaged file", str(ctx.exception))

    def test_validates_with_real_agy_cli_when_available(self) -> None:
        real_agy = shutil.which("agy", path=self._orig_env[1] or "")
        if not real_agy:
            self.skipTest("agy binary not installed")
        self.assertEqual(self._run()[0], 0)
        proc = subprocess.run(
            [real_agy, "plugin", "validate", "--strict", "--json", str(self.gemini / "plugins" / "cfab")],
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        report = json.loads(proc.stdout)
        self.assertEqual(report["components"]["agents"], 21)
        self.assertEqual(report["components"]["skills"], 8)
        self.assertEqual(report["components"]["rules"], 1)


if __name__ == "__main__":
    unittest.main()
