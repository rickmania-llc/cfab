"""validate / doctor read-only diagnostic verbs (R6b).

These commands walk the store and REPORT drift without writing anything.
They replace the planner's ad-hoc reconcile EDIT (D4): atomic cascades (R3)
make drift impossible by construction, so the gateway only ever needs to
*report* "clean," never to repair.

There is NO reconcile verb on the surface.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import click

from ..config import CFAB_DIR
from ..engine.backlog import validate_backlogs
from ..io.json_ops import read_json_optional
from ..views import roadmap_model as rm
from .. import envelope as env
from .planning.hand_off import hand_off_problems


def _check_epic(
    epic_dir: Path,
    epic_slug: str,
    issues: list[str],
) -> None:
    """Check a single epic for drift."""
    epic_file = epic_dir / "epic.json"
    epic_data = read_json_optional(epic_file)
    if epic_data is None:
        issues.append(f"epic/{epic_slug}: epic.json missing")
        return

    # Check each quest is present
    for quest_entry in epic_data.get("quests", []):
        q_slug = quest_entry.get("slug", "")
        quest_file = epic_dir / "quests" / q_slug / "quest.json"
        quest_data = read_json_optional(quest_file)
        if quest_data is None:
            issues.append(f"epic/{epic_slug}/quest/{q_slug}: quest.json missing")
            continue
        # Check status sync
        if quest_data.get("status") != quest_entry.get("status"):
            issues.append(
                f"epic/{epic_slug}/quest/{q_slug}: status mismatch — "
                f"quest.json={quest_data.get('status')!r} vs epic.json={quest_entry.get('status')!r}"
            )

    # Check each feature
    for feat_entry in epic_data.get("features", []):
        f_slug = feat_entry.get("slug", "")
        feature_file = epic_dir / "features" / f_slug / "feature.json"
        feature_data = read_json_optional(feature_file)
        if feature_data is None:
            issues.append(f"epic/{epic_slug}/feature/{f_slug}: feature.json missing")
            continue
        # Check status sync
        if feature_data.get("status") != feat_entry.get("status"):
            issues.append(
                f"epic/{epic_slug}/feature/{f_slug}: status mismatch — "
                f"feature.json={feature_data.get('status')!r} vs epic.json={feat_entry.get('status')!r}"
            )
        # Check 1-RD-1-Plan FK
        rd_slugs = {rd.get("slug") for rd in feature_data.get("rds", [])}
        plan_rd_slugs = {p.get("rd_slug") for p in feature_data.get("plans", [])}
        orphan_plans = plan_rd_slugs - rd_slugs
        if orphan_plans:
            issues.append(
                f"epic/{epic_slug}/feature/{f_slug}: plans[] reference unknown rd_slug(s): {orphan_plans}"
            )
        for run in feature_data.get("factory_runs") or []:
            for problem in hand_off_problems(run) if isinstance(run, dict) else []:
                issues.append(
                    f"epic/{epic_slug}/feature/{f_slug}: factory_runs[{run.get('run_id')}].hand_off{problem}"
                )


def _check_roadmaps(epic_dir: Path, epic_slug: str, issues: list[str]) -> None:
    """Check every folder under the epic's ``roadmaps/``, a leftover without roadmap.json included."""
    root = epic_dir / "roadmaps"
    if not root.is_dir():
        return
    for folder in sorted(p for p in root.iterdir() if p.is_dir()):
        prefix = f"epic/{epic_slug}/roadmap/{folder.name}: "
        roadmap_path = folder / "roadmap.json"
        if not roadmap_path.is_file():
            issues.append(prefix + "roadmap.json missing")
        else:
            doc, problems = rm.validate_bytes(roadmap_path.read_bytes(), slug=folder.name)
            for problem in problems:
                if problem["reason"] == "unreadable":
                    issues.append(prefix + f"roadmap.json unreadable: {problem['message']}")
                else:
                    issues.append(prefix + f"{problem['reason']} at {problem['path'] or '(top)'}: {problem['message']}")
            items = (doc or {}).get("items")
            for item in items if isinstance(items, list) else []:
                feature = item.get("feature") if isinstance(item, dict) else None
                if rm.safe_epic(feature) and not (epic_dir / "features" / feature / "feature.json").is_file():
                    issues.append(prefix + f"item {item.get('id')} links missing feature {feature}")
        _check_roadmap_log(folder / "log.json", prefix, issues)


def _check_roadmap_log(log_path: Path, prefix: str, issues: list[str]) -> None:
    if not log_path.is_file():
        issues.append(prefix + "log.json missing")
        return
    try:
        log = json.loads(log_path.read_bytes().decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        issues.append(prefix + f"log.json unreadable: {exc}")
        return
    if not isinstance(log, dict) or not isinstance(log.get("entries"), list):
        issues.append(prefix + "log.json unreadable: not an object with an entries list")
        return
    if rm.is_newer_schema(log):
        issues.append(prefix + f"log.json unreadable: newer_schema ({rm.NEWER_SCHEMA_MESSAGE})")
        return
    for index, entry in enumerate(log["entries"]):
        for key in ("seq", "at", "summary"):
            if not isinstance(entry, dict) or key not in entry:
                issues.append(prefix + f"log entry {index} lacks {key}")


def _store_issues(cfab_dir: Path) -> list[str]:
    planning_dir = cfab_dir / "planning"
    epics_file = planning_dir / "epics.json"

    issues: list[str] = []

    # An absent epics.json registry is an *empty* store, not drift: there is no
    # inconsistency to report, so it is clean.  This is the report-only stance
    # (read-views R7 / RD lines 484-487): validate reports discrepancies the
    # gateway's atomic cascades would otherwise prevent; an empty registry is
    # the legitimate initial state, with nothing to reconcile.  A present but
    # unreadable registry (JSON decode error) still surfaces via read_json_optional.
    registry = read_json_optional(epics_file)
    if registry is not None:
        for epic_entry in registry.get("epics", []):
            epic_slug = epic_entry.get("slug", "")
            epic_dir = planning_dir / "epics" / epic_slug
            _check_epic(epic_dir, epic_slug, issues)
            if rm.safe_epic(epic_slug):
                _check_roadmaps(epic_dir, epic_slug, issues)
    issues.extend(validate_backlogs(cfab_dir))
    return issues


@click.command("validate")
@click.pass_context
def validate_cmd(ctx: click.Context) -> None:
    """Walk the store and report consistency drift.  READ-ONLY — never mutates.

    Reports "clean" if no issues found, lists all drift otherwise.
    Exit code 0 = clean; exit code 1 = drift found.
    """
    issues = _store_issues(ctx.obj.get("cfab_dir", CFAB_DIR))
    result: dict[str, Any] = {
        "clean": len(issues) == 0,
        "issues": issues,
    }

    if issues:
        sys.stdout.write(json.dumps({"ok": False, "verb": "validate", "result": result}, indent=2))
        sys.stdout.write("\n")
        sys.exit(1)
    else:
        sys.stdout.write(json.dumps({"ok": True, "verb": "validate", "result": result}, indent=2))
        sys.stdout.write("\n")
        sys.exit(0)


@click.command("doctor")
@click.pass_context
def doctor_cmd(ctx: click.Context) -> None:
    """Check the store as 'validate' does, and the session helper of this account.  READ-ONLY.

    Works without a store. Exit code 0 = nothing is wrong; exit code 1 = something is.
    """
    from ..setup import session_checks

    found = session_checks.findings()
    issues = _store_issues(ctx.obj.get("cfab_dir", CFAB_DIR)) + [each.message for each in found]
    result = {"clean": not issues, "issues": issues, "sessions": [each._asdict() for each in found]}
    sys.stdout.write(json.dumps({"ok": not issues, "verb": "doctor", "result": result}, indent=2) + "\n")
    sys.exit(1 if issues else 0)
