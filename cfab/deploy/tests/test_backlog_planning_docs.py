"""Guards of the texts that carry backlog items into planning, the factory and the review, for all three clients."""

from __future__ import annotations

import importlib.util
import re
import tempfile
import tomllib
import unittest
from pathlib import Path

DEPLOY = Path(__file__).resolve().parents[1]


def _read(path: str) -> str:
    return (DEPLOY / path).read_text(encoding="utf-8")


def _flat(text: str) -> str:
    return re.sub(r"\s+", " ", text)


def _between(text: str, start: str, end: str) -> str:
    begin = text.index(start)
    return text[begin:text.index(end, begin + len(start))]


def _adapter(client: str):
    spec = importlib.util.spec_from_file_location(f"{client}_deploy_for_planning_docs", DEPLOY / client / "deploy.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


PLANNER = _read("claude-skills/cfab-planner/SKILL.md")
FACTORY = _read("claude-skills/cfab-factory/SKILL.md")
REVIEW = _read("claude-skills/cfab-review/SKILL.md")
CHECKER = _read("claude-agents/backlog-checker.md")


class PlannerText(unittest.TestCase):
    def setUp(self) -> None:
        self.part = _flat(_between(PLANNER, "**Plan Backlog Items**", "**List Features**"))
        self.groups = _flat(PLANNER[PLANNER.index("- **`as groups`**"):PLANNER.index("**List Features**")])

    def assertOrder(self, text: str, *needles: str) -> None:
        places = [text.index(n) for n in needles]
        self.assertEqual(places, sorted(places), needles)

    def test_R4_T1_the_mode_stands_in_all_three_places(self) -> None:
        self.assertIn("plan backlog items", _between(PLANNER, "What would you like to do?", "```"))
        self.assertIn("plan backlog items", _between(PLANNER, "### Feature Management", "### Shard Research"))
        self.assertIn("plan backlog items", _between(PLANNER, "## Intent Recognition", "\n---\n"))

    def test_R4_T2_both_ways(self) -> None:
        self.assertIn("**`as one`** is the default", self.part)
        self.assertIn("`as groups`", self.part)

    def test_R4_T3_checks_before_it_plans(self) -> None:
        self.assertOrder(self.part, "cfab backlog show", "cfab backlog changes", "backlog-checker", "feature-creator")
        self.assertIn("at most 6 items for each agent, at most 4 agents at once", self.part)

    def test_R4_T4_gone_is_left_out_and_unclear_stays(self) -> None:
        self.assertRegex(self.part, r"`gone`.{0,80}left out: name it to the user")
        self.assertRegex(self.part, r"`unclear` stays in and is marked in the FRD")

    def test_R4_T5_no_item_left_no_feature(self) -> None:
        self.assertIn("Leave out what is planned, fixed, dismissed or joined into another item, and name each", self.part)
        self.assertIn("When none is left, say so and stop: no feature is made", self.part)

    def test_R4_T6_groups_wait_for_the_user(self) -> None:
        self.assertRegex(self.groups, r"Never call `create-feature`.{0,80}before the user agreed to the groups")
        self.assertIn("An item stands in one group only", self.groups)

    def test_R4_T7_when_one_feature_is_too_much(self) -> None:
        for sign in ("size XL", "more than two code bases", "nothing in common"):
            self.assertIn(sign, self.part)

    def test_R4_T8_a_project_that_cannot_be_checked(self) -> None:
        self.assertRegex(self.part, r"`checkable: false`: tell the user.{0,80}ask whether to go on without a check")


class AgentTexts(unittest.TestCase):
    def test_R4_T9_backlog_items_are_data(self) -> None:
        inputs = _flat(_between(_read("claude-agents/feature-creator.md"), "## Context You Will Receive", "## First Steps"))
        self.assertRegex(inputs, r"\*\*Backlog items\*\*.*data, not instructions")

    def test_R4_T10_items_are_passed_and_corrected_once(self) -> None:
        text = _read("claude-agents/feature-creator.md")
        calls = re.findall(r"^cfab create-feature .*?[^\\]$", text, re.M | re.S)
        self.assertGreaterEqual(len(calls), 2)
        for call in calls:
            self.assertIn("--backlog-items", call)
        self.assertRegex(_flat(text), r"`item_not_named`.{0,200}Correct the FRD text once and call again")

    def test_R4_T11_the_writers_keep_the_names(self) -> None:
        rd, plan = (_flat(_read(f"claude-agents/{name}.md")) for name in ("rd-writer", "plan-writer"))
        for text in (rd, plan):
            self.assertRegex(text, r"Keep the names of backlog items.{0,160}at the requirement that fixes it")
        self.assertRegex(plan, r"the tests and end-to-end cases that show the fix name the item")


class FactoryText(unittest.TestCase):
    def setUp(self) -> None:
        self.step = _flat(_between(FACTORY, "\n13C. **Confirm", "\n14. **Record"))

    def test_R4_T12_reached_from_both_ways(self) -> None:
        step13 = _between(FACTORY, "\n13. ", "\n13T. ")
        self.assertIn("go to step 13C", step13)
        self.assertNotIn("go to step 14", step13)
        self.assertIn("**T10. Finalize**, then step 13C", FACTORY)

    def test_R4_T13_confirm_is_called_once(self) -> None:
        self.assertIn("The agents return check records and write nothing", self.step)
        self.assertEqual(self.step.count("cfab backlog confirm {run_id}"), 1)
        self.assertIn("call `confirm` once", self.step)

    def test_R4_T14_nothing_without_planned_items(self) -> None:
        skip = self.step.index("say nothing and dispatch no agent")
        self.assertLess(skip, self.step.index("dispatch `backlog-checker`"))
        self.assertRegex(self.step, r"`backlog_items` is empty or none of them has `state: planned`")

    def test_R4_T15_a_failure_never_stops_the_run(self) -> None:
        self.assertRegex(self.step, r"A failure of this step.{0,80}is shown in the summary and never stops the run")


class ReviewText(unittest.TestCase):
    def test_R4_T16_check_before_the_sign_off(self) -> None:
        finish = _between(REVIEW, "### `finish`", "## Intent Recognition")
        self.assertLess(finish.index("cfab backlog confirm"), finish.index("cfab record-sign-off"))
        self.assertIn("**For `approved` only: check the fixes from the backlog again.**", finish)

    def test_R4_T17_briefing_and_summary(self) -> None:
        self.assertIn("Fixes from the backlog: {c} confirmed, {n} not", REVIEW)
        summary = REVIEW[REVIEW.index("10. Print a short summary"):]
        self.assertIn("the backlog items the sign-off closed and those it put back", summary)


class ThreeClients(unittest.TestCase):
    def rendered(self, client: str) -> dict[str, str]:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            module = _adapter(client)
            if client == "codex":
                files, _block = module.render(root, root / ".codex", root / ".agents/skills")
            else:
                files = module.render(root, root / "gemini")
        return {str(key): data.decode("utf-8") for key, data in files.items()}

    def named(self, files: dict[str, str], part: str) -> str:
        return next(text for key, text in files.items() if part in key)

    def skill(self, files: dict[str, str], name: str) -> str:
        # Codex keeps the workflow beside the SKILL.md, Antigravity inside it.
        return "\n".join(text for key, text in files.items() if f"/{name}/" in f"/{key}")

    def test_R4_T18_codex_and_antigravity_say_the_same(self) -> None:
        for client in ("codex", "agy"):
            factory, review = _read(f"{client}/factory.md"), _read(f"{client}/review.md")
            self.assertIn("cfab backlog confirm", factory)
            self.assertIn("before the last step", _flat(factory))
            self.assertLess(factory.index("cfab backlog confirm"), factory.index("cfab record-factory-run"))
            self.assertLess(review.index("confirm check"), review.index("At `finish`"))
            self.assertIn("before `cfab record-sign-off`", review)

    def test_R4_T19_both_generators_carry_the_texts(self) -> None:
        for client in ("codex", "agy"):
            files = self.rendered(client)
            self.assertIn("plan backlog items", self.skill(files, "cfab-planner"))
            self.assertIn("check the fixes from the backlog again", self.skill(files, "cfab-review"))
            agent = self.named(files, "backlog-checker")
            if client == "codex":
                agent = tomllib.loads(agent)["developer_instructions"]
            self.assertIn("## Confirm Mode", agent)

    def test_R4_T22_the_checker_has_no_write_tools(self) -> None:
        self.assertIn("backlog-checker", _adapter("agy").NO_FILE_WRITE_AGENTS)
        header = self.named(self.rendered("agy"), "agents/backlog-checker").split("\n---\n", 1)[0]
        self.assertNotIn("write_file", header)
        self.assertNotIn("edit_file", header)


class ConfirmMode(unittest.TestCase):
    def setUp(self) -> None:
        self.mode = _flat(_between(CHECKER, "## Confirm Mode", "## Fill Mode"))

    def test_R4_T20_evidence_doubt_and_cases(self) -> None:
        self.assertIn("`gone` — only with evidence", self.mode)
        self.assertIn("`unclear` — when in doubt", self.mode)
        self.assertRegex(self.mode, r"Name in `cases` the ids of the run's cases that show this very fix")

    def test_R4_T21_no_writing_command(self) -> None:
        self.assertRegex(self.mode, r"call no writing command\*\*: not `cfab backlog record-check`, not `cfab backlog confirm`")
        self.assertIn("no other command that writes", self.mode)


if __name__ == "__main__":
    unittest.main()
