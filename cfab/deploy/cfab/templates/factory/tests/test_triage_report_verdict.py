"""A triage report carrying the Informational summary line and sub-heading parses to the same verdict as before."""

from __future__ import annotations

from pathlib import Path

import pytest

ALLOWED = ("clean", "partial", "unresolved")

HEAD = """# Triage Report

**Project:** inventory
**Plan:** /work/plans/1-batch-import-plan.md
**Date:** 2026-01-05
**Iterations used:** 1/5

---

"""
VERDICT = "## Verdict: {verdict}\n\n---\n\n"
BODY = """## 1. Executive Summary

**Overall status:** {verdict}

One Warning fixed in a single iteration.

**Recommendation:** review the batch import change

---

## 2. Findings Disposition

| ID | Source (QC section) | Severity | Classification | Outcome | Resolution Notes |
|----|---------------------|----------|----------------|---------|------------------|
| F-1 | QC §4 | Warning | fix | fixed | guarded the empty batch |
{summary}
---

## 4. Triage Delta Self-Verification

- **Run:** yes
- **Findings:** 1 raised, 0 confirmed, 0 refuted

### Confirmed findings & resolution
None.

### Refuted (Verified False Positives)
None.
{subsection}
---

## Action Items

- [ ] Review the batch import change
"""
SUMMARY = "\n3 Informational findings not triaged — see QC report §4\n\n"
SUBSECTION = "\n### Informational (not acted on)\n- Unused helper in the import module — `src/inventory/import.ts:4` — lens\n\n"


def _report(verdict: str, *, with_additions: bool, with_heading: bool = True) -> str:
    return (
        HEAD
        + (VERDICT.format(verdict=verdict) if with_heading else "")
        + BODY.format(
            verdict=verdict,
            summary=SUMMARY if with_additions else "\n",
            subsection=SUBSECTION if with_additions else "\n",
        )
    )


def _parse(reports, tmp_path: Path, text: str):
    path = tmp_path / "triage-report.md"
    path.write_text(text, encoding="utf-8")
    return reports.parse_verdict_heading(path, allowed_values=ALLOWED)


class TestR23VerdictParseUnchanged:
    @pytest.mark.parametrize("verdict", ALLOWED)
    def test_summary_line_and_subheading_do_not_change_the_verdict(
        self, bookkeeping_modules, tmp_path: Path, verdict: str
    ) -> None:
        reports = bookkeeping_modules.reports

        with_additions = _parse(reports, tmp_path, _report(verdict, with_additions=True))
        without = _parse(reports, tmp_path, _report(verdict, with_additions=False))

        assert with_additions == without == verdict

    @pytest.mark.parametrize("verdict", ALLOWED)
    def test_overall_status_fallback_still_parses(self, bookkeeping_modules, tmp_path: Path, verdict: str) -> None:
        text = _report(verdict, with_additions=True, with_heading=False)

        assert _parse(bookkeeping_modules.reports, tmp_path, text) == verdict
