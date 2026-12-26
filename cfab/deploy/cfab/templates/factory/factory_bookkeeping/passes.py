"""passes.py — what a testing pass may replay, and what a replay may claim.

A case's spec is a script a checker compared with the case. It counts only
while the file is the one that was checked, so everything that looks at a
file, a hash or this pass's evidence prefix lives here and runs on new input
only: a stored result stays valid after its spec changed.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path, PurePosixPath
from typing import Any

from . import e2e, findings, paths, state

RESULTS_FILENAME = "e2e-results.json"
REVIEW_RERUNS_FILENAME = "review-reruns.json"
SPECS_DIRNAME = "specs"
REPLAY = "replay"
MANUAL = "manual"
METHODS = (REPLAY, MANUAL)
REPLAY_NOT_PASS = "replay_not_pass"
REPLAY_UNOBSERVED = "replay_unobserved"
STALE_EVIDENCE = "stale_evidence"
UNCHECKED_SPEC = "unchecked_spec"
SCREENSHOT_SUFFIXES = (".png",)
_EVIDENCE_NAME = re.compile(r"^([pr])(\d+)-\d+-(.+)\.[A-Za-z0-9]+$")
_PRIORITY_RANK = {"P0": 0, "P1": 1, "P2": 2}


def _read_json(path: Path) -> tuple[Any, str | None]:
    try:
        return json.loads(path.read_text(encoding="utf-8")), None
    except FileNotFoundError:
        return None, None
    except (OSError, ValueError) as exc:
        return None, f"cannot read {path.name}: {exc}"


def _case_number(case_id: str) -> int:
    canonical = findings.canonical_case_id(case_id)
    return int(canonical[2:]) if canonical else 0


def pass_number(results: dict[str, Any] | None) -> int:
    return len((results or {}).get("passes") or []) + 1


def rerun_number(reruns: dict[str, Any] | None) -> int:
    return len((reruns or {}).get("reruns") or []) + 1


def is_confirmed(spec: Any) -> bool:
    check = spec.get("check") if isinstance(spec, dict) else None
    return isinstance(check, dict) and check.get("verdict") == "confirmed"


def _is_checked_file(spec: dict[str, Any], factory_dir: Path) -> bool:
    """Whether the spec's file is still the one its checker hashed; a link could change behind the hash."""
    path = spec.get("path")
    if not isinstance(path, str):
        return False
    target = factory_dir / path
    try:
        if target.resolve() != factory_dir.resolve() / path or not target.is_file():
            return False
        return hashlib.sha256(target.read_bytes()).hexdigest() == spec["check"].get("sha256")
    except (OSError, ValueError):
        return False


def is_usable(spec: Any, factory_dir: Path) -> bool:
    return is_confirmed(spec) and _is_checked_file(spec, factory_dir)


def latest_specs(results: dict[str, Any] | None, reruns: dict[str, Any] | None) -> dict[str, dict[str, Any]]:
    """Each case's latest spec record: the factory's, then each rerun's in order."""
    specs: dict[str, dict[str, Any]] = {}
    for document in (results or {}, *((reruns or {}).get("reruns") or [])):
        for case in document.get("cases") or []:
            if isinstance(case.get("spec"), dict):
                specs[case.get("id")] = case["spec"]
    return specs


def _is_fresh_screenshot(raw: str, case_id: str, prefix: str) -> bool:
    parts = PurePosixPath(raw).parts
    if len(parts) != 3 or parts[0] != paths.EVIDENCE_DIRNAME or findings.canonical_case_id(parts[1]) != case_id:
        return False
    name = _EVIDENCE_NAME.match(parts[2])
    return name is not None and parts[2].lower().endswith(SCREENSHOT_SUFFIXES) \
        and f"{name.group(1)}{int(name.group(2))}" == prefix


def new_input_problems(cases: list[dict[str, Any]], results: dict[str, Any] | None, reruns: dict[str, Any] | None,
                       factory_dir: Path, prefix: str) -> list[dict[str, Any]]:
    """What a new write may not claim; never run on stored results, whose specs may have changed since."""
    problems: list[dict[str, Any]] = []
    recorded = latest_specs(results, reruns)

    def refuse(case_id: str, field: str, code: str, why: str) -> None:
        problems.append({"id": case_id, "field": field, "message": f"{code}: {why}"})

    for case in cases:
        case_id = case["id"]
        given = case.get("spec")
        replayed = case.get("method") == REPLAY
        if is_confirmed(given) and not is_usable(given, factory_dir):
            refuse(case_id, "spec", UNCHECKED_SPEC,
                   f"{given.get('path')} is missing, is a link or is not the file its check hashed")
        elif replayed and not is_usable(given if given is not None else recorded.get(case_id), factory_dir):
            refuse(case_id, "spec", UNCHECKED_SPEC,
                   f"{case_id} has no spec that a checker confirmed and that is unchanged since, so it cannot be replayed")
        if not replayed:
            continue
        if case.get("result") != "pass":
            refuse(case_id, "result", REPLAY_NOT_PASS,
                   f"a replay can only be a pass, not {case.get('result')}; drive {case_id} by hand")
        if not (case.get("observed") or "").strip():
            refuse(case_id, "observed", REPLAY_UNOBSERVED, "say what the replay asserted and what its screenshots show")
        if not any(_is_fresh_screenshot(raw, case_id, prefix) for raw in case.get("evidence") or []):
            refuse(case_id, "evidence", STALE_EVIDENCE,
                   f"no .png named {prefix}-<nn>-<label> in {case_id}'s own evidence folder is listed")
    return problems


def _refused(error: str, **fields: Any) -> dict[str, Any]:
    return {"ok": False, "error": error, **fields}


def _parse_ids(text: str, known: dict[str, Any]) -> tuple[list[str], list[str]]:
    """The canonical ids named in a comma-separated list, and the entries that name no locked case."""
    named: list[str] = []
    unknown: list[str] = []
    for raw in filter(None, (part.strip() for part in text.split(","))):
        case_id = findings.canonical_case_id(raw)
        (named if case_id in known else unknown).append(case_id or raw)
    return list(dict.fromkeys(named)), list(dict.fromkeys(unknown))


def _latest_results(results: dict[str, Any], reruns: dict[str, Any]) -> dict[str, Any]:
    return {case.get("id"): case.get("result")
            for document in (results, *(reruns.get("reruns") or [])) for case in document.get("cases") or []}


def _batches(shared: list[str], size: int) -> tuple[list[list[str]], list[str]]:
    """Batches of ``size``, and the leftover: an agent of its own for one last case would save nothing."""
    if size < 2:
        return [], shared
    batches = [shared[start:start + size] for start in range(0, len(shared), size)]
    return (batches[:-1], batches[-1]) if batches and len(batches[-1]) == 1 else (batches, [])


def pass_plan(
    run_id: str,
    stage: str,
    cases: str,
    *,
    parallel: int = 1,
    replay_failed: str | None = None,
    review: bool = False,
    cfab_dir: Path | str | None = None,
) -> dict[str, Any]:
    """Every runnable named case is in one of replay, batches and serial; ``replay_failed``, even empty, ends the replay."""
    record = e2e.recorded_lock(state.read_run_state(run_id, cfab_dir=cfab_dir))
    if record is None and review:
        record = e2e.unlocked_record(run_id, cfab_dir=cfab_dir)
    if record is None:
        return _refused("not_locked")
    locked = {summary["id"]: summary for summary in e2e.case_summaries(record)}
    named, unknown = (list(locked), []) if cases.strip() == "all" else _parse_ids(cases, locked)
    failed, unknown_failed = _parse_ids(replay_failed or "", locked)
    if unknown or unknown_failed:
        return _refused("unknown_case", cases=list(dict.fromkeys([*unknown, *unknown_failed])))
    factory_dir = paths.get_run_dir(run_id, cfab_dir)
    documents = []
    for name in (RESULTS_FILENAME, *((REVIEW_RERUNS_FILENAME,) if review else ())):
        document, problem = _read_json(factory_dir / name)
        if problem or not isinstance(document, dict | None):
            return _refused("results_unreadable", message=problem or f"{name} must be a JSON object")
        documents.append(document or {})
    results, reruns = documents[0], documents[1] if review else {}

    def ordered(ids: set[str]) -> list[str]:
        return sorted(ids, key=lambda case_id: (
            _PRIORITY_RANK.get(str(locked[case_id]["priority"]), len(_PRIORITY_RANK)), _case_number(case_id)))

    mentioned = {*named, *failed}
    obsolete = {case_id for case_id in mentioned if locked[case_id]["obsolete"]}
    human_only = {case_id for case_id in mentioned if locked[case_id]["human_only"] is not None} - obsolete
    runnable = {case_id for case_id, case in locked.items() if not case["obsolete"] and case["human_only"] is None}
    specs = latest_specs(results, reruns)
    usable = {case_id for case_id in runnable if is_usable(specs.get(case_id), factory_dir)}
    latest = _latest_results(results, reruns)

    if review or stage == "final":
        replayed = {case_id for case_id in usable & set(named) if latest.get(case_id) != "fail"}
    else:
        replayed = usable if stage.startswith("round-") else set()
    driven = ((set(named) - replayed) | set(failed)) & runnable
    replay = [] if replay_failed is not None else ordered(replayed)
    looks = {case_id: specs[case_id]["look"] for case_id in replay if specs[case_id].get("look")}
    batches, leftover = _batches(
        [case_id for case_id in ordered(driven) if locked[case_id]["isolation"] == e2e.SHARED], parallel)
    return {
        "ok": True,
        "stage": stage,
        "prefix": f"r{rerun_number(reruns)}" if review else f"p{pass_number(results)}",
        "parallel": parallel,
        "replay": replay,
        "look": looks,
        "check_screenshots": [case_id for case_id in replay
                              if stage == "final" or case_id in looks or latest.get(case_id) != "pass"],
        "batches": batches,
        "serial": ordered({case_id for case_id in driven if locked[case_id]["isolation"] != e2e.SHARED} | set(leftover)),
        "needs_spec": [case_id for case_id in ordered(driven) if case_id not in usable
                       and (case_id not in specs or specs[case_id].get("path") is not None)],
        "human_only": ordered(human_only),
        "obsolete": ordered(obsolete),
    }
