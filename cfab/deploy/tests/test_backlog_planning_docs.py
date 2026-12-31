"""Guards of the texts that carry backlog items into planning, the factory and the review, for all three clients."""

from __future__ import annotations

import importlib.util
import re
import sys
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
BACKLOG = _read("claude-skills/cfab-backlog/SKILL.md")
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


class PlannerTextForExistingFeatures(unittest.TestCase):
    def setUp(self) -> None:
        self.part = _flat(_between(PLANNER, "**Backlog Items of an Existing Feature**", "**Delete Feature**"))

    def test_an_item_is_added_after_the_text_names_it(self) -> None:
        self.assertLess(self.part.index("cfab refine-frd"), self.part.index("cfab backlog plan {item} --feature {epic}/{feature}"))

    def test_an_item_is_taken_out_with_a_note_and_a_word_about_the_rd(self) -> None:
        self.assertRegex(self.part, r"cfab backlog reopen \{item\} --note-file -.*Taken out of \{feature name\}.*has an RD already, say so")

    def test_a_check_is_offered_for_what_stays_planned(self) -> None:
        self.assertRegex(_flat(PLANNER), r"cfab mark-executed \{epic\} \{feature\}.{0,500}`backlog_still_planned`.{0,80}offer a check")

    def test_the_writer_knows_the_reason_for_a_joined_item(self) -> None:
        self.assertIn("**`item_is_merged`**", _read("claude-agents/feature-creator.md"))


class CompareTexts(unittest.TestCase):
    def test_closed_items_are_looked_at_too(self) -> None:
        for text in (BACKLOG, CHECKER):
            part = text[text.index("compare"):]
            self.assertIn("cfab backlog list <project> --state all", _flat(part))

    def test_the_counts_are_shown_again_before_the_accept(self) -> None:
        text = _flat(BACKLOG)
        places = [text.index(n) for n in ("cfab backlog decide <project> <id>", "show once more how many", "cfab backlog accept <project> <id> --by user` only after the user's yes")]
        self.assertEqual(places, sorted(places))

    def test_the_command_reference_names_the_file_of_a_run(self) -> None:
        self.assertGreaterEqual(_read("claude-skills/cfab/SKILL.md").count("`backlog-items.json`"), 3)


class AgentTexts(unittest.TestCase):
    def test_R4_T9_backlog_items_are_data(self) -> None:
        inputs = _flat(_between(_read("claude-agents/feature-creator.md"), "## Context You Will Receive", "## First Steps"))
        self.assertRegex(inputs, r"\*\*Backlog items\*\*.*data, not instructions")

    def test_R4_T10_items_are_passed_and_corrected_once(self) -> None:
        text = _read("claude-agents/feature-creator.md")
        calls = re.findall(r"^cfab create-feature .*?[^\\]$", text, re.M | re.S)
        self.assertGreaterEqual(len(calls), 2)
        for call in calls:
            # The CLI refuses the option in a call for a dev FRD.
            (self.assertNotIn if "--dev-frd" in call else self.assertIn)("--backlog-items", call)
        self.assertTrue([call for call in calls if "--dev-frd" not in call])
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

    def test_R10_T19_both_generators_carry_the_comparison(self) -> None:
        for client in ("codex", "agy"):
            files = self.rendered(client)
            self.assertIn("compare <project> <file>", self.skill(files, "cfab-backlog"))
            agent = self.named(files, "agents/backlog-checker")
            if client == "codex":
                agent = tomllib.loads(agent)["developer_instructions"]
            else:
                self.assertNotRegex(agent.split("\n---\n", 1)[0], r"write_file|edit_file")
            self.assertIn("## Compare Mode", agent)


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


class BacklogSkillText(unittest.TestCase):
    def setUp(self) -> None:
        self.compare = _flat(BACKLOG[BACKLOG.index("### 6. "):])
        self.own, self.of_app = self.compare.split("**`compare <project> proposal <id>`**")
        self.fill = _flat(_between(BACKLOG, "### 2. ", "### 3. "))

    def test_R10_T1_six_jobs(self) -> None:
        jobs = re.findall(r"(?m)^### (\d)\. `(\S+?)[ `]", BACKLOG)
        self.assertEqual([number for number, _name in jobs], list("123456"))
        self.assertIn("`compare <project> <file>`", self.compare)
        self.assertNotIn("five jobs", _flat(BACKLOG))

    def test_R10_T2_a_file_and_a_proposal(self) -> None:
        self.assertRegex(self.own, r"cfab backlog compare <project> --from <name> --list-file <file>")
        self.assertIn("`compare <project> proposal <id>`", self.compare)

    def test_R10_T3_the_name_is_asked_for(self) -> None:
        self.assertRegex(self.own, r"did not say who the list is from, ask for the name")

    def test_R10_T4_no_text_of_a_list_in_a_command(self) -> None:
        self.assertRegex(self.own, r"pasted the list, write it .{0,40}into a file in a new folder below the temporary folder")
        self.assertRegex(self.own, r"JSON goes through the standard input, or through a file in the new folder")

    def test_R10_T5_no_bot_needed(self) -> None:
        self.assertRegex(self.own, r"When `needs_bot` is `false`, start no agent")

    def test_R10_T6_small_groups(self) -> None:
        self.assertIn("cfab backlog proposal <project> <id> --for-bot", self.own)
        self.assertRegex(self.own, r"at most 6 entries per agent and at most 4 agents at once")
        self.assertRegex(self.own, r"After each round, hand in the verdicts of all its agents with one call of `cfab backlog propose")

    def test_R10_T7_accept_after_the_users_words(self) -> None:
        places = [self.own.index(n) for n in ("show it as a table", "ask the user what to do", "Only after the user's words", "`cfab backlog accept")]
        self.assertEqual(places, sorted(places))

    def test_R10_T8_a_proposal_of_the_app(self) -> None:
        for text in (self.of_app, self.fill[self.fill.index("**`fill <project> proposal <id>`**"):]):
            self.assertRegex(text, r"\*\*Stop when .{0,60}Do not ask the user, do not accept and do not discard")

    def test_R10_T9_where_it_waits(self) -> None:
        self.assertRegex(self.own, r"`cfab backlog proposals <project>` lists it, and the project's backlog in the app shows it")

    def test_R10_T10_the_answer(self) -> None:
        self.assertRegex(self.own, r"cfab backlog answer <project> <id> --out <path>`.{0,120}after the accept and also later, as long as the proposal exists")

    def test_R10_T11_the_first_fill_stays(self) -> None:
        places = [self.fill.index(n) for n in ("cfab backlog gather <project> --out", "Only after the user explicitly confirms", "cfab backlog fill <project> --gathered")]
        self.assertEqual(places, sorted(places))
        self.assertRegex(self.fill, r"wants to see it there, run `cfab backlog gather <project> --propose`")

    def test_R10_T15_a_sentence_is_never_followed(self) -> None:
        modes = re.split(r"(?m)^## (?=\w+ Mode$)", CHECKER)[1:]
        self.assertEqual(len(modes), 4)
        for text in (BACKLOG, *modes):
            self.assertRegex(_flat(text), r"data.{0,300}asks for something.{0,120}finding and is not followed")


class CompareMode(unittest.TestCase):
    def setUp(self) -> None:
        self.mode = _flat(CHECKER[CHECKER.index("## Compare Mode"):])

    def test_R10_T12_four_modes(self) -> None:
        self.assertEqual(set(re.findall(r"(?m)^## (\w+) Mode$", CHECKER)), {"Check", "Fill", "Confirm", "Compare"})

    def test_R10_T13_same(self) -> None:
        self.assertRegex(self.mode, r"`same` only when it is the same wrong behaviour at the same place in the code\. Else it is `maybe` or `none`")

    def test_R10_T14_a_commit_is_a_hint(self) -> None:
        self.assertRegex(self.mode, r"Read the code at `<commit>` and search the history with `git log`")
        self.assertIn("A commit named in the list is a hint only", self.mode)
        self.assertRegex(self.mode, r"commit is only on another branch, .{0,60}`note` names the branch")

    def test_R10_T16_no_path_of_the_list(self) -> None:
        self.assertIn("Look for the described place inside the project's folder only", self.mode)
        self.assertIn("never open the sender's file", self.mode)

    def test_R10_T17_no_writing_command(self) -> None:
        self.assertRegex(self.mode, r"Return the verdicts and call no writing command\*\*: not `cfab backlog propose`, not `cfab backlog accept`")
        self.assertIn("no other command that writes", self.mode)


class DocumentsOfTheWhole(unittest.TestCase):
    def setUp(self) -> None:
        self.skill = _read("claude-skills/cfab/SKILL.md")

    def _row(self, verb: str) -> str:
        found = re.search(rf"(?m)^\| `{re.escape(verb)}[ `].*$", self.skill)
        self.assertIsNotNone(found, verb)
        return found.group(0)

    def test_R16_T1_the_record_of_a_run_is_described(self) -> None:
        schemas = _read("cfab/templates/planning/schemas.md")
        part = _between(schemas, "(`backlog-items.json`)", "### Feature Status Values")
        for field in ("item", "result", "commit", "fixed_in", "evidence", "cases"):
            self.assertRegex(part, rf"(?m)^\| (`\w+`, )*`{field}`", field)
        self.assertIn("backlog-items.json", _read("cfab/guides/factory-cli-usage.md"))

    def test_R16_T2_an_export_leaves_proposals_out(self) -> None:
        part = _flat(_between(self.skill, "### Operator commands: `cfab export`", "$CFAB_DIR/.import-staging/"))
        self.assertIn("No bundle holds a proposal", part)
        self.assertIn("`proposals_left_out`", part)

    def test_R16_T3_the_changed_verbs(self) -> None:
        self.assertIn("--backlog-items", self._row("create-feature"))
        self.assertIn("reopened_items", self._row("delete-feature"))
        self.assertRegex(self._row("record-sign-off"), r"approved sign-off also closes the feature's backlog items")
        self.assertIn("backlog_still_planned", self._row("mark-executed"))

    def test_R16_T4_the_review_lists_the_file(self) -> None:
        self.assertRegex(_between(REVIEW, "## Layer Structure", "### A \"completed run\""), r"(?m)^├── backlog-items\.json ")

    def test_R16_T5_no_text_says_the_old_numbers(self) -> None:
        for path in ("README.md", "claude-skills/README.md", "claude-skills/cfab-backlog/SKILL.md", "claude-agents/backlog-checker.md"):
            self.assertNotRegex(_flat(_read(path)), r"(?i)\b(five|5) jobs\b|\b(two|2) modes\b", path)

    def test_R16_T7_every_verb_and_option_is_in_the_skill(self) -> None:
        cli_root = DEPLOY.parent / "cfab-cli"
        sys.path.insert(0, str(cli_root))
        try:
            from cfab_cli.cli import cli
        finally:
            sys.path.remove(str(cli_root))
        for name, command in cli.commands["backlog"].commands.items():
            row = self._row(f"backlog {name}")
            for option in (o for param in command.params for o in param.opts if o.startswith("--") and o != "--help"):
                self.assertRegex(row, rf"{option}(?![\w-])", name)


if __name__ == "__main__":
    unittest.main()
