"""Which backlog items a run confirmed as fixed, and what an approved sign-off makes of that."""

from __future__ import annotations

import copy
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..validation.errors import PreconditionError, ValidationError
from . import backlog as bl
from . import backlog_trail
from . import problem_filing as pf
from . import problem_place as pp
from .backlog_repo import RepoFacts
from .backlog_trail import NOT_CONFIRMED
from .executed import canonical_case_id
from .hooks import now_utc
from .transaction import Transaction

FILE_NAME = "backlog-items.json"
SCHEMA_VERSION = 1
RESULTS = ("gone", "still_there", "unclear")
NOT_CHECKED = "this run did not check it"
_FAILED_RESULTS = ("fail", "blocked")


def _usable(record: Any) -> bool:
    if not isinstance(record, dict) or record.get("result") not in RESULTS or not bl.is_uid(record.get("uid")):
        return False
    commit = record.get("commit")
    if not isinstance(commit, str) or not bl.HEX_SHA_RE.fullmatch(commit):
        return False
    evidence = record.get("evidence")
    return record["result"] != "gone" or (isinstance(evidence, list) and any(isinstance(e, dict) and e.get("ref") for e in evidence))


def read_records(path: Path, run_id: str) -> dict[str, dict[str, Any]] | None:
    """The records of a file by unique ID, or None when it is missing, broken or of another run."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or data.get("schema_version") != SCHEMA_VERSION or data.get("run_id") != run_id:
        return None
    rows = data.get("items")
    return {row["uid"]: row for row in rows if _usable(row)} if isinstance(rows, list) else None


def put_back_by_run(item: dict[str, Any], run_id: str) -> bool:
    """True when the item is open because an approved sign-off of this run did not find it confirmed."""
    if item.get("state") != "open":
        return False
    for entry in reversed(item.get("history") or []):
        if isinstance(entry, dict) and entry.get("from") != entry.get("to"):
            return entry.get("action") == "reopened" and entry.get("run_id") == run_id
    return False


def _run_place(cfab_dir: Path, run_id: str, reports: Path, epic: str, feature: str) -> tuple[str | None, str | None]:
    """The run's project and dev branch, from its folder or else from the feature's entry of the run."""
    projects = pp.registered_projects(cfab_dir)
    project_id, _root, _worktree, _base, branch = pf._resolve_registered_run_project(reports, projects)
    camel = pf._read_json_optional_dict(reports / "project.json") or {}
    if project_id is None and isinstance(camel.get("projectRoot"), str):
        project_id = pp.resolve_run_project(projects, camel["projectRoot"], camel.get("projectName"))
    if branch is None and isinstance(camel.get("devBranch"), str):
        branch = camel["devBranch"]
    data = pf._read_json_optional_dict(cfab_dir / "planning" / "epics" / epic / "features" / feature / "feature.json") or {}
    entry = next((r for r in data.get("factory_runs") or [] if isinstance(r, dict) and r.get("run_id") == run_id), {})
    return project_id or entry.get("project_id"), branch or entry.get("dev_branch")


class RunRepos:
    """The repository of each item's project: at the run's branch for the run's own, else at HEAD."""

    def __init__(self, cfab_dir: Path, run_id: str, reports: Path, epic: str, feature: str) -> None:
        self._roots = {p.project_id: p.root for p in pp.registered_projects(cfab_dir)}
        self._project, self._branch = _run_place(cfab_dir, run_id, reports, epic, feature)
        self._facts: dict[str, RepoFacts] = {}

    def of(self, project_id: str) -> RepoFacts:
        if project_id not in self._facts:
            root = self._roots.get(project_id)
            own = project_id == self._project
            if not own and self._project in self._roots:
                # Two projects of one repository share the run's branch.
                run_root = self._roots[self._project]
                top = pp.git_toplevel(root) if root is not None and root.is_dir() else None
                own = top is not None and run_root is not None and run_root.is_dir() and top == pp.git_toplevel(run_root)
            self._facts[project_id] = RepoFacts(root, self._branch if own else None)
        return self._facts[project_id]


def _record_faults(record: dict[str, Any], name: str, item: dict[str, Any], repo: RepoFacts) -> list[dict[str, str]]:
    if record.get("result") not in RESULTS:
        return [{"item": name, "field": "result", "message": f"invalid result {record.get('result')!r}: expected {', '.join(RESULTS)}"}]
    faults = repo.check_faults(record, name, item)
    fields = {fault["field"] for fault in faults}
    commit, fixed_in = record.get("commit"), record.get("fixed_in")
    if "commit" not in fields and not repo.contains(commit):
        faults.append({"item": name, "field": "commit", "message": f"commit {commit!r} is not contained in the run's branch"})
    if fixed_in is not None and not fields & {"commit", "fixed_in"} and not repo.contains(fixed_in, commit):
        faults.append({"item": name, "field": "fixed_in", "message": f"fixed_in {fixed_in!r} is not contained in {commit!r}"})
    cases = record.get("cases")
    if cases is not None and (not isinstance(cases, list) or any(canonical_case_id(case) is None for case in cases)):
        faults.append({"item": name, "field": "cases", "message": "cases must be a list of case ids such as M-3"})
    return faults


def confirm(
    cfab_dir: Path,
    run_id: str,
    resolved: list[tuple[str, int, dict[str, Any]]],
    *,
    by: str,
) -> tuple[Path, dict[str, str], list[str]]:
    """Store check records for a run, and name each result and the items without a record."""
    reports, epic, feature, _project = pf.locate_run_reports(cfab_dir, run_id)
    if reports is None or not epic or not feature:
        raise PreconditionError(f"Unknown run '{run_id}'", details={"reason": "unknown_run", "run_id": run_id})
    loaded, _broken = backlog_trail.read_all_backlogs(cfab_dir)
    ours = {
        (pid, num): item
        for pid, backlog in loaded.items()
        for num, item in sorted(backlog.items.items())
        if item.get("merged_into") is None
        and (bl.is_plan_for(item.get("plan"), epic, feature) or put_back_by_run(item, run_id))
    }
    strangers = [bl.item_name(pid, num) for pid, num, _ in resolved if (pid, num) not in ours]
    if strangers:
        raise PreconditionError(
            f"Not planned for {epic}/{feature}: {', '.join(strangers)}",
            details={"reason": "item_not_planned", "items": strangers, "feature": f"{epic}/{feature}"},
        )

    repos = RunRepos(cfab_dir, run_id, reports, epic, feature)
    faults: list[dict[str, Any]] = []
    fresh: dict[str, dict[str, Any]] = {}
    stamp = now_utc()
    for index, (pid, num, record) in enumerate(resolved):
        name, item, repo = bl.item_name(pid, num), ours[(pid, num)], repos.of(pid)
        found = _record_faults(record, name, item, repo)
        faults.extend({"index": index, **fault} for fault in found)
        if found:
            continue
        note = record.get("note")
        fresh[item["uid"]] = {
            "item": name,
            "uid": item["uid"],
            "result": record["result"],
            "commit": repo.full_sha(record["commit"]),
            "fixed_in": repo.full_sha(record["fixed_in"]) if record.get("fixed_in") else None,
            "note": note.strip() if isinstance(note, str) and note.strip() else None,
            "evidence": [e for e in record.get("evidence") or [] if isinstance(e, dict)],
            "cases": [canonical_case_id(case) for case in record.get("cases") or []],
            "by": by,
            "at": stamp,
        }
    if faults:
        raise ValidationError(
            f"{len(faults)} fault(s) in the check records", details={"reason": "invalid_check_records", "faults": faults}
        )

    path = reports / FILE_NAME
    if fresh:
        with Transaction(cfab_dir, lock_files=[path]) as txn:
            records = {**(read_records(path, run_id) or {}), **fresh}
            txn.write_json(path, {"schema_version": SCHEMA_VERSION, "run_id": run_id, "items": list(records.values())})
    else:
        records = read_records(path, run_id) or {}
    missing = [bl.item_name(pid, num) for (pid, num), item in ours.items() if item.get("uid") not in records]
    return path, {row["item"]: row["result"] for row in fresh.values()}, missing


def verdict(
    record: dict[str, Any] | None, last_results: dict[str, Any], changed: set[str] | None, checkable: bool
) -> str | None:
    """Why a run does not confirm an item, or None when it does."""
    if record is None:
        return NOT_CHECKED
    if record["result"] != "gone":
        found = "the check still found the problem" if record["result"] == "still_there" else "the check could not tell"
        return record.get("note") or found
    for case in record.get("cases") or []:
        if last_results.get(case) in _FAILED_RESULTS:
            return f"its case {case} failed"
    if not checkable:
        return None
    if changed is None:
        return "the commit of its check is not in the repository any more"
    paths = {bl._parse_evidence_ref(entry.get("ref"))[0] for entry in record["evidence"] if isinstance(entry, dict)}
    return "the code changed after the check" if paths & changed else None


def trail_of_run(cfab_dir: Path, run_id: str) -> dict[str, Any]:
    """The trail of a run, with the check records it left."""
    reports, epic, feature, _project = pf.locate_run_reports(cfab_dir, run_id)
    if reports is None and epic is None:
        raise PreconditionError(f"Unknown run '{run_id}'", details={"reason": "unknown_run", "run_id": run_id})
    records: dict[str, dict[str, Any]] = {}
    approved = False
    if epic and feature:
        folder = cfab_dir / "planning" / "epics" / epic / "features" / feature
        data = pf._read_json_optional_dict(folder / "feature.json") or {}
        entry = next((r for r in data.get("factory_runs") or [] if isinstance(r, dict) and r.get("run_id") == run_id), {})
        approved = (entry.get("sign_off") or {}).get("outcome") == "approved"
        records = read_records(folder / "factory-runs" / run_id / FILE_NAME, run_id) or {}
    if reports is not None:
        records = read_records(reports / FILE_NAME, run_id) or records
    return backlog_trail.trail_of_run(cfab_dir, run_id, epic, feature, records, approved)


@dataclass
class SignOffItems:
    """What a sign-off knows before the locks, and what it did to the items under them."""

    cfab_dir: Path
    run_id: str
    epic: str
    feature: str
    approved: bool
    reasons: dict[str, str | None] = field(default_factory=dict)
    records: dict[str, dict[str, Any]] = field(default_factory=dict)
    source: Path | None = None
    concerned: list[str] = field(default_factory=list)
    broken: list[str] = field(default_factory=list)

    @classmethod
    def gather(
        cls, cfab_dir: Path, run_id: str, epic: str, feature: str, *, approved: bool, folders: list[Path],
        last_results: dict[str, Any],
    ) -> "SignOffItems":
        """Read the record and ask Git; the first folder that has the file decides."""
        found = cls(cfab_dir, run_id, epic, feature, approved)
        found.source = next((folder / FILE_NAME for folder in folders if (folder / FILE_NAME).is_file()), None)
        found.records = (read_records(found.source, run_id) or {}) if found.source is not None else {}
        states = ("run-state.json", "project.json")
        reports = next((folder for folder in folders if any((folder / name).is_file() for name in states)), folders[-1])
        repos = RunRepos(cfab_dir, run_id, reports, epic, feature)
        for uid, record in found.records.items():
            ref = bl.parse_item_ref(record.get("item"))
            repo = repos.of(ref[0]) if ref is not None else RepoFacts(None)
            gone_here = record["result"] == "gone" and repo.top is not None
            changed = repo.changed_since(record["commit"]) if gone_here else None
            found.reasons[uid] = verdict(record, last_results, changed, repo.top is not None)
        found.scan()
        return found

    def _looks_at(self, item: dict[str, Any]) -> bool:
        return (
            backlog_trail.belongs_to_feature(item, self.epic, self.feature)
            or put_back_by_run(item, self.run_id)
            or item.get("uid") in self.records
        )

    def scan(self) -> list[str]:
        """Name the projects whose backlogs this sign-off has to lock."""
        loaded, broken = backlog_trail.read_all_backlogs(self.cfab_dir)
        self.broken = sorted(broken)
        self.concerned = [pid for pid, backlog in loaded.items() if any(map(self._looks_at, backlog.items.values()))]
        return self.concerned

    def lock_files(self) -> list[Path]:
        return [bl.backlog_meta_path(self.cfab_dir, pid) for pid in self.concerned] if self.approved else []

    def grew(self) -> bool:
        """True when an item of another backlog joined the feature since the scan."""
        if not self.approved:
            return False
        before = set(self.concerned)
        return not set(self.scan()) <= before

    def apply(self, txn: Transaction, *, more_plans: bool, by: str, now: str) -> tuple[dict[str, Any], list[str]]:
        """Stage every change of state, and tell what became of each item."""
        answer: dict[str, Any] = {"fixed": [], "reopened": [], "still_planned": [], "untouched": [], "problem": None}
        touched: list[str] = []
        broken = set(self.broken)
        for pid in self.concerned:
            try:
                loaded = bl.load_backlog(self.cfab_dir, pid)
            except PreconditionError:
                broken.add(pid)
                continue
            dirty: dict[int, dict[str, Any]] = {}
            for num, item in sorted(loaded.items.items()):
                if self._looks_at(item) and self._settle(item, bl.item_name(pid, num), answer, more_plans, by, now):
                    dirty[num] = item
            touched.extend(
                bl.stage_backlog_writes(txn, self.cfab_dir, pid, loaded.meta, dirty, all_numbers=set(loaded.items), now=now)
            )
        if broken:
            answer["problem"] = f"The backlog of {', '.join(sorted(broken))} cannot be read; its items were left as they are"
        return answer, touched

    def _settle(
        self, item: dict[str, Any], name: str, answer: dict[str, Any], more_plans: bool, by: str, now: str
    ) -> bool:
        """Change one item as the run's record says; True when it changed."""
        planned = item.get("state") == "planned" and bl.is_plan_for(item.get("plan"), self.epic, self.feature)
        put_back = put_back_by_run(item, self.run_id)
        if item.get("merged_into") is not None or not (planned or put_back):
            answer["untouched"].append(name)
            return False
        record = self.records.get(item.get("uid"))
        why = self.reasons.get(item.get("uid"), NOT_CHECKED)
        if not self.approved or (why is not None and (more_plans or put_back)):
            answer["still_planned" if planned else "untouched"].append(name)
            return False
        if record is not None and (why is None or record["result"] != "gone"):
            item["last_check"] = {key: copy.deepcopy(record.get(key)) for key in ("at", "commit", "by", "result", "note", "evidence")}
        if why is None:
            bl.close_item(
                item, commit=record.get("fixed_in") or record["commit"], feature={"epic": self.epic, "feature": self.feature},
                by=by, note=record.get("note"), now=now, run_id=self.run_id,
            )
            answer["fixed"].append(name)
        else:
            bl.reopen_item(item, by=by, note=f"{NOT_CONFIRMED}: {why}", now=now, run_id=self.run_id)
            answer["reopened"].append({"item": name, "why": why})
        return True
