"""Guards that the CLI usage guide and the cfab skill describe cfab-ui as view-only.

Each guard is a function over text that returns what it found wrong, so the
same function is also shown to fail on a deliberately broken copy.

Run: python3 -m unittest discover -s cfab/deploy/tests -p 'test_*.py'
"""

from pathlib import Path
import re
import unittest

DEPLOY = Path(__file__).resolve().parents[1]
GUIDE = DEPLOY / "cfab/guides/factory-cli-usage.md"
CFAB_SKILL = DEPLOY / "claude-skills/cfab/SKILL.md"
PLANNER_SKILL = DEPLOY / "claude-skills/cfab-planner/SKILL.md"

BANNED_GUIDE_PHRASES = (
    "restart the cfab-ui backend",
    "systemctl --user restart cfab-ui",
    "cd cfab-ui/backend && pip install",
    "Parity with UI runs",
    "cleanup_run",
)
VIEW_ONLY_SENTENCE = "cfab-ui is view-only for the factory"
BANNED_SECTION_5_PHRASES = ("Remaining ungated second writer", "feature.json.lock")
VIEW_ONLY_PARAGRAPH = (
    "**cfab-ui is view-only for the factory.** It takes no lock and writes none of the "
    "factory's state: nothing under `factory/runs/` or `trees/`, and neither `factory_runs[]` "
    "nor `plans[].executed`. It only reads run dirs for display. `record-factory-run` and "
    "`record-sign-off` are the only writers of those fields, and `mark-executed` is the only "
    "manual way to mark a feature executed."
)
MARK_EXECUTED_ROW_PREFIX = "| `mark-executed "


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def collapse(text: str) -> str:
    return re.sub(r"\s+", " ", text)


def guide_problems(text: str) -> list:
    problems = [] if "cfab-desktop" in text else ["the guide never names cfab-desktop"]
    return problems + [f"the guide still says {p!r}" for p in BANNED_GUIDE_PHRASES if p in text]


def section_5(text: str) -> str:
    match = re.search(r"^## 5\..*?(?=^## )", text, re.M | re.S)
    return match.group(0) if match else ""


def section_5_problems(text: str) -> list:
    section = section_5(text)
    problems = [f"section 5 still says {p!r}" for p in BANNED_SECTION_5_PHRASES if p in section]
    if VIEW_ONLY_SENTENCE not in section:
        problems.append(f"section 5 lacks {VIEW_ONLY_SENTENCE!r}")
    return problems


def mark_executed_row(text: str):
    return next(
        (line for line in text.splitlines() if line.startswith(MARK_EXECUTED_ROW_PREFIX)), None
    )


def mark_executed_row_problems(text: str) -> list:
    row = mark_executed_row(text)
    if row is None:
        return ["the mark-executed row is missing"]
    return [] if "dev_frd" in row else ["the mark-executed row does not mention dev_frd"]


def lines_between(text: str, start_marker: str, end_marker: str) -> str:
    """From the first line holding start_marker to the first later line holding end_marker."""
    lines = text.splitlines()
    start = next(i for i, line in enumerate(lines) if start_marker in line)
    end = next(i for i in range(start + 1, len(lines)) if end_marker in lines[i])
    return "\n".join(lines[start:end + 1])


def bullet(text: str, prefix: str) -> str:
    """The bullet starting with prefix, up to the next line that starts a bullet."""
    lines = text.splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith(prefix))
    end = next(
        (i for i in range(start + 1, len(lines)) if lines[i].startswith("- ")), len(lines)
    )
    return "\n".join(lines[start:end])


class GuideGuards(unittest.TestCase):
    def test_R8_T1_fr7_ac5_guide_guard_finds_nothing_wrong(self):
        self.assertEqual(guide_problems(read(GUIDE)), [])

    def test_R8_T2_fr7_ac5_guide_guard_reports_a_guide_without_cfab_desktop(self):
        broken = read(GUIDE).replace("cfab-desktop", "the desktop app")

        problems = guide_problems(broken)

        self.assertEqual(len(problems), 1)
        self.assertIn("cfab-desktop", problems[0])

    def test_R8_T3_fr7_ac5_guide_guard_reports_each_banned_instruction(self):
        for phrase in BANNED_GUIDE_PHRASES:
            with self.subTest(phrase=phrase):
                broken = read(GUIDE) + "\n" + phrase + "\n"
                self.assertTrue(any(phrase in p for p in guide_problems(broken)))

    def test_R8_T4_fr7_guide_drops_ui_parity_and_factory_page_claims(self):
        text = collapse(read(GUIDE))

        self.assertNotIn("byte-equivalent to UI-launched runs", text)
        self.assertNotIn("cfab-ui Factory page", text)

    def test_R8_T5_fr7_guide_keeps_the_ctrl_c_cancel_fact(self):
        text = read(GUIDE)

        self.assertIn("Ctrl-C", text)
        self.assertIn("status=cancelled", text)


class CfabSkillGuards(unittest.TestCase):
    def test_R8_T6_fr8_ac5_section_5_guard_finds_nothing_wrong(self):
        text = read(CFAB_SKILL)
        section = section_5(text)

        self.assertEqual(section_5_problems(text), [])
        self.assertIn(VIEW_ONLY_SENTENCE, section)
        self.assertNotIn("Remaining ungated second writer", section)
        self.assertNotIn("feature.json.lock", section)

    def test_R8_T7_fr8_ac5_section_5_guard_reports_old_paragraph_lock_or_missing_view_only(self):
        text = read(CFAB_SKILL)
        section = section_5(text)
        insert_at = text.index(section) + len(section)

        def with_line(line: str) -> str:
            return text[:insert_at] + line + "\n\n" + text[insert_at:]

        old_paragraph = section_5_problems(with_line("Remaining ungated second writer."))
        lock = section_5_problems(with_line("feature.json.lock"))
        without_view_only = section.replace(VIEW_ONLY_SENTENCE, "")
        no_view_only = section_5_problems(text.replace(section, without_view_only))

        self.assertTrue(any("Remaining ungated second writer" in p for p in old_paragraph))
        self.assertTrue(any("feature.json.lock" in p for p in lock))
        self.assertTrue(any(VIEW_ONLY_SENTENCE in p for p in no_view_only))

    def test_R8_T8_fr8_section_5_guard_only_looks_inside_section_5(self):
        text = read(CFAB_SKILL)
        heading = re.search(r"^## 6\..*$", text, re.M)
        planted = text[:heading.end()] + "\nfeature.json.lock\n" + text[heading.end():]

        self.assertEqual(section_5_problems(planted), [])

    def test_R8_T9_fr8_section_5_guard_tolerates_findings_json_in_the_file_list(self):
        text = read(CFAB_SKILL)
        start = text.index(section_5(text))
        at = text.index("`run-metrics.json`, ", start) + len("`run-metrics.json`, ")
        planted = text[:at] + "`findings.json`, " + text[at:]

        self.assertEqual(section_5_problems(planted), [])

    def test_R8_T10_fr8_section_5_carries_the_view_only_paragraph_verbatim(self):
        self.assertIn(collapse(VIEW_ONLY_PARAGRAPH), collapse(section_5(read(CFAB_SKILL))))

    def test_R8_T11_fr3_mark_executed_row_mentions_dev_frd(self):
        text = read(CFAB_SKILL)

        self.assertEqual(mark_executed_row_problems(text), [])
        self.assertIn("dev_frd", mark_executed_row(text))

    def test_R8_T12_fr3_row_guard_reports_a_row_without_dev_frd(self):
        text = read(CFAB_SKILL)
        row = mark_executed_row(text)
        broken = text.replace(row, row.replace("dev_frd", ""))

        self.assertTrue(any("dev_frd" in p for p in mark_executed_row_problems(broken)))

    def test_R8_T13_fr3_row_guard_reports_a_missing_row(self):
        text = read(CFAB_SKILL)
        broken = text.replace(mark_executed_row(text) + "\n", "")

        self.assertEqual(mark_executed_row_problems(broken), ["the mark-executed row is missing"])


class MarkExecutedDocGuards(unittest.TestCase):
    def test_R8_T14_fr3_planner_mark_executed_flow_accepts_dev_frd(self):
        flow = lines_between(
            read(PLANNER_SKILL),
            "Mark feature X as executed",
            "cfab mark-executed {epic} {feature}",
        )

        self.assertIn("dev_frd", flow)


if __name__ == "__main__":
    unittest.main()
