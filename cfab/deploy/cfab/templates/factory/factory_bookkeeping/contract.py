"""contract.py — the run's test contract: format, applicability, lock and exit gate.

The stub author writes ``{factory_dir}/test-contract.md``; this module is
the only place that decides anything about it. Every regex below is the
single definition of its form — prompts quote them, code imports them.
Nothing here raises to a caller: malformed input yields an empty or
"not lockable" answer, never an exception.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import findings, paths, progress, state

logger = logging.getLogger(__name__)

STUB_ID = r"R[1-9]\d*-T[1-9]\d*"
BRACKET_TAG_RE = r"\[(R[1-9]\d*-T[1-9]\d*)\]"
IDENT_TAG_RE = r"(?<![A-Z0-9])R([1-9]\d*)_T([1-9]\d*)(?!\d)"

REQUIREMENT_HEADING_RE = r"^##\s+Requirement\s+(\d+)\s*:\s*(.+?)\s*$"
STUB_HEADING_RE = r"^###\s+(R([1-9]\d*)-T([1-9]\d*))\s*:\s*(.+?)\s*$"
CATEGORY_RE = r"^-\s*\*\*Category\*\*:\s*(happy_path|edge|error_path|must_not_happen)\s*$"
COMPLETION_MARKER_RE = r"<!--\s*test_contract_complete:\s*stub_count=(\d+)\s*-->\s*\Z"

CATEGORIES = ("happy_path", "edge", "error_path", "must_not_happen")

MAX_AUTHOR_ATTEMPTS = 2
READ_ONLY_MODE = 0o444
WRITABLE_MODE = 0o644
GIT_TIMEOUT_S = 60
UNTRACKED_MAX_BYTES = 1024 * 1024

UNIT_TEST_PLAN_HEADING_RE = r"^##\s+Unit Test Plan\s*$"
NO_UNIT_TESTS_DECLARATION_RE = (
    r"(?i)\bno\s+unit\s+tests\s+(?:are\s+|will\s+be\s+)?(?:to\s+be\s+written|required|needed|planned)"
    r"\s+(?:for|in)\s+this\s+(?:RD|feature|plan)\b"
)
NO_UNIT_TESTS_MARKER_RE = r"<!--\s*unit_tests:\s*none\s*-->"
REAL_PLAN_SUBHEADING_RE = (
    r"^###\s+(?:\d+(?:\.\d+)*\.?\s+)?(?:Per-Requirement\s+Test\s+Scenarios|Coverage\s+Policy)\b"
)

_REQUIREMENT_HEADING = re.compile(REQUIREMENT_HEADING_RE, re.MULTILINE)
_STUB_HEADING = re.compile(STUB_HEADING_RE, re.MULTILINE)
_CATEGORY = re.compile(CATEGORY_RE, re.MULTILINE)
_COMPLETION_MARKER = re.compile(COMPLETION_MARKER_RE, re.MULTILINE)
_UNIT_TEST_PLAN_HEADING = re.compile(UNIT_TEST_PLAN_HEADING_RE, re.MULTILINE | re.IGNORECASE)
_NO_UNIT_TESTS_DECLARATION = re.compile(NO_UNIT_TESTS_DECLARATION_RE)
_NO_UNIT_TESTS_MARKER = re.compile(NO_UNIT_TESTS_MARKER_RE, re.IGNORECASE)
_REAL_PLAN_SUBHEADING = re.compile(REAL_PLAN_SUBHEADING_RE, re.MULTILINE | re.IGNORECASE)
_TOP_SECTION_BOUNDARY = re.compile(r"^#{1,2}\s", re.MULTILINE)
_SECTION_BOUNDARY = re.compile(r"^#{2,3}\s", re.MULTILINE)
_FENCE_OPEN = re.compile(r"^ {0,3}(`{3,}|~{3,})")
_FENCE_CLOSE = re.compile(r"^ {0,3}(`{3,}|~{3,})[ \t]*$")
_BRACKET_TAG = re.compile(BRACKET_TAG_RE)
_IDENT_TAG = re.compile(IDENT_TAG_RE)
# POSIX ERE has no lookbehind, so the identifier form keeps one leading
# character in the match for IDENT_TAG_RE to re-check.
_GREP_PATTERNS = (
    r"\[R[1-9][0-9]*-T[1-9][0-9]*\]",
    r"(^|[^A-Z0-9])R[1-9][0-9]*_T[1-9][0-9]*",
)


def strip_fenced_blocks(text: str) -> str:
    """Remove fenced code blocks so headings quoted inside them are never parsed.

    A fence closes only on a line of the same character that is at least
    as long as the opener, so a four-backtick block may quote a
    three-backtick one.
    """
    kept: list[str] = []
    fence: tuple[str, int] | None = None
    for line in text.splitlines(keepends=True):
        bare = line.rstrip("\r\n")
        if fence is None:
            opener = _FENCE_OPEN.match(bare)
            if opener and not (opener.group(1)[0] == "`" and "`" in bare[opener.end():]):
                fence = (opener.group(1)[0], len(opener.group(1)))
                continue
            kept.append(line)
            continue
        closer = _FENCE_CLOSE.match(bare)
        if closer and closer.group(1)[0] == fence[0] and len(closer.group(1)) >= fence[1]:
            fence = None
    return "".join(kept)


def _empty_parse() -> dict[str, Any]:
    return {
        "stub_ids": [],
        "stub_count": 0,
        "marker_stub_count": None,
        "complete": False,
        "category_counts": {category: 0 for category in CATEGORIES},
        "duplicate_ids": [],
        "requirement_numbers": [],
    }


def parse_contract(text: str) -> dict[str, Any]:
    """Parse contract markdown into stub ids, counts and completeness; never raises."""
    result = _empty_parse()
    if not isinstance(text, str) or not text:
        return result
    try:
        marker = _COMPLETION_MARKER.search(text)
        body = strip_fenced_blocks(text)

        requirement_numbers: list[int] = []
        for match in _REQUIREMENT_HEADING.finditer(body):
            number = int(match.group(1))
            if number not in requirement_numbers:
                requirement_numbers.append(number)

        stub_ids: list[str] = []
        duplicate_ids: list[str] = []
        category_counts = {category: 0 for category in CATEGORIES}
        for match in _STUB_HEADING.finditer(body):
            stub_id = match.group(1)
            if stub_id in stub_ids:
                if stub_id not in duplicate_ids:
                    duplicate_ids.append(stub_id)
                continue
            stub_ids.append(stub_id)
            boundary = _SECTION_BOUNDARY.search(body, match.end())
            section = body[match.end(): boundary.start() if boundary else len(body)]
            category = _CATEGORY.search(section)
            if category:
                category_counts[category.group(1)] += 1

        result.update(
            stub_ids=stub_ids,
            stub_count=len(stub_ids),
            marker_stub_count=int(marker.group(1)) if marker else None,
            complete=marker is not None,
            category_counts=category_counts,
            duplicate_ids=duplicate_ids,
            requirement_numbers=requirement_numbers,
        )
    except Exception as exc:  # noqa: BLE001 — malformed input must never raise
        logger.warning("parse_contract: unparseable contract: %s", exc)
        return _empty_parse()
    return result


def rd_has_unit_test_plan(rd_path: Path | str | None) -> tuple[bool, str | None]:
    """Decide deterministically whether the RD carries a ``## Unit Test Plan`` that asks for tests."""
    if not rd_path:
        return False, "rd_unreadable"
    try:
        text = Path(rd_path).expanduser().read_text(encoding="utf-8", errors="replace")
    except (OSError, ValueError, TypeError):
        return False, "rd_unreadable"
    if not text.strip():
        return False, "rd_unreadable"
    body = strip_fenced_blocks(text)
    heading = _UNIT_TEST_PLAN_HEADING.search(body)
    if not heading:
        return False, "no_unit_test_plan"
    if _declares_no_unit_tests(body, heading.end()):
        return False, "no_unit_tests_declared"
    return True, None


def _declares_no_unit_tests(body: str, start: int) -> bool:
    """Read the section up to the next ``##`` heading; scenarios or a coverage policy always mean a real plan."""
    boundary = _TOP_SECTION_BOUNDARY.search(body, start)
    section = body[start: boundary.start() if boundary else len(body)]
    if _REAL_PLAN_SUBHEADING.search(section):
        return False
    return bool(_NO_UNIT_TESTS_DECLARATION.search(section) or _NO_UNIT_TESTS_MARKER.search(section))


def _now_utc() -> str:
    return datetime.now(timezone.utc).isoformat()


def _as_int(value: Any) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) else 0


def _contract_record(prior: Any, **changes: Any) -> dict[str, Any]:
    record: dict[str, Any] = {
        "status": None,
        "reason": None,
        "sha256": None,
        "stub_count": 0,
        "marker_stub_count": None,
        "stub_ids": [],
        "category_counts": {category: 0 for category in CATEGORIES},
        "duplicate_ids": [],
        "author_attempts": _as_int(prior.get("author_attempts")) if isinstance(prior, dict) else 0,
        "locked_at": None,
    }
    record.update(changes)
    return record


def _prior_contract(run_state: dict[str, Any]) -> dict[str, Any]:
    prior = run_state.get("test_contract")
    return prior if isinstance(prior, dict) else {}


def _rd_path(run_id: str, cfab_dir: Path | str | None) -> str | None:
    try:
        with open(paths.get_project_json_path(run_id, cfab_dir), "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return None
    return data.get("rdPath") if isinstance(data, dict) else None


def _patch_test_contract(
    run_id: str, record: dict[str, Any], cfab_dir: Path | str | None
) -> str | None:
    """Persist the record; return None on success or the failure's class name."""
    try:
        state.update_run_state(run_id, cfab_dir=cfab_dir, test_contract=record)
    except Exception as exc:  # noqa: BLE001 — bookkeeping never gates the run
        logger.warning("test_contract patch failed for %s: %s", run_id, exc)
        return type(exc).__name__
    return None


def make_writable(path: Path) -> None:
    """Best-effort restore of owner write permission on a contract file."""
    try:
        os.chmod(path, WRITABLE_MODE)
    except OSError as exc:
        logger.warning("could not make %s writable: %s", path, exc)


def contract_status(run_id: str, *, cfab_dir: Path | str | None = None) -> dict[str, Any]:
    """Decide whether the stub author must run before Execute."""
    run_state = state.read_run_state(run_id, cfab_dir=cfab_dir)
    if run_state is None:
        logger.warning("contract_status: no run-state.json for %s", run_id)
        return {
            "applicable": False,
            "status": None,
            "reason": "run_state_missing",
            "action": "execute",
            "test_contract": "none",
        }
    prior = _prior_contract(run_state)

    applicable, reason = rd_has_unit_test_plan(_rd_path(run_id, cfab_dir))
    if not applicable:
        _patch_test_contract(
            run_id, _contract_record(prior, status="not_applicable", reason=reason), cfab_dir
        )
        return {
            "applicable": False,
            "status": "not_applicable",
            "reason": reason,
            "action": "execute",
            "test_contract": "none",
        }

    contract_path = paths.get_test_contract_path(run_id, cfab_dir)
    status = prior.get("status")
    if status == "locked":
        # A recorded hash is never replaced, so a vanished contract is not
        # re-authored; the exit gate records the violation instead.
        present = contract_path.is_file()
        return {
            "applicable": True,
            "status": "locked",
            "reason": None if present else "missing",
            "action": "execute",
            "test_contract": "locked" if present else "none",
        }
    if status == "unavailable":
        return {
            "applicable": True,
            "status": "unavailable",
            "reason": prior.get("reason"),
            "action": "execute",
            "test_contract": "none",
        }

    if contract_path.exists():
        make_writable(contract_path)
    return {
        "applicable": True,
        "status": None,
        "reason": prior.get("reason") if status is None else None,
        "action": "dispatch_stub_author",
        "test_contract": "none",
    }


def _unlockable_reason(data: bytes | None, parsed: dict[str, Any]) -> str | None:
    if data is None:
        return "missing"
    if not parsed["complete"]:
        return "no_marker"
    if parsed["stub_count"] == 0:
        return "no_stubs"
    return None


def lock_contract(run_id: str, *, cfab_dir: Path | str | None = None) -> dict[str, Any]:
    """Hash and freeze the contract, or count a failed authoring attempt."""
    run_state = state.read_run_state(run_id, cfab_dir=cfab_dir)
    if run_state is None:
        logger.warning("lock_contract: no run-state.json for %s", run_id)
        return {
            "locked": False,
            "reason": "run_state_missing",
            "stub_count": 0,
            "action": "execute",
            "test_contract": "none",
        }
    prior = _prior_contract(run_state)
    contract_path = paths.get_test_contract_path(run_id, cfab_dir)

    if prior.get("status") == "locked":
        # Never re-hash: re-locking would launder a modified contract.
        return {
            "locked": True,
            "reason": None,
            "stub_count": _as_int(prior.get("stub_count")),
            "action": "execute",
            "test_contract": "locked" if contract_path.is_file() else "none",
        }
    if prior.get("status") in ("unavailable", "not_applicable"):
        return {
            "locked": False,
            "reason": prior.get("reason"),
            "stub_count": 0,
            "action": "execute",
            "test_contract": "none",
        }

    try:
        data: bytes | None = contract_path.read_bytes()
    except OSError:
        data = None
    parsed = parse_contract(data.decode("utf-8", errors="replace")) if data is not None else _empty_parse()
    diagnostics = {
        "stub_count": parsed["stub_count"],
        "marker_stub_count": parsed["marker_stub_count"],
        "category_counts": parsed["category_counts"],
        "duplicate_ids": parsed["duplicate_ids"],
    }

    reason = _unlockable_reason(data, parsed)
    if reason is not None:
        attempts = _as_int(prior.get("author_attempts")) + 1
        exhausted = attempts >= MAX_AUTHOR_ATTEMPTS
        record = _contract_record(
            prior,
            status="unavailable" if exhausted else None,
            reason=reason,
            author_attempts=attempts,
            **diagnostics,
        )
        failure = _patch_test_contract(run_id, record, cfab_dir)
        # Without a persisted attempt count the retry bound cannot hold,
        # so an unrecorded failure never asks for another author run.
        retry = not exhausted and failure is None
        return {
            "locked": False,
            "reason": reason,
            "stub_count": parsed["stub_count"],
            "action": "dispatch_stub_author" if retry else "execute",
            "test_contract": "none",
        }

    record = _contract_record(
        prior,
        status="locked",
        reason=None,
        sha256=hashlib.sha256(data).hexdigest(),
        stub_ids=parsed["stub_ids"],
        locked_at=_now_utc(),
        **diagnostics,
    )
    failure = _patch_test_contract(run_id, record, cfab_dir)
    if failure is not None:
        return {
            "locked": False,
            "reason": failure,
            "stub_count": parsed["stub_count"],
            "action": "execute",
            "test_contract": "none",
        }
    # Recorded first, read-only second: a frozen file always has a hash on record.
    try:
        os.chmod(contract_path, READ_ONLY_MODE)
    except OSError as exc:
        logger.warning("lock_contract: chmod failed for %s: %s", contract_path, exc)
    return {
        "locked": True,
        "reason": None,
        "stub_count": parsed["stub_count"],
        "action": "execute",
        "test_contract": "locked",
    }


def find_tags(text: str) -> set[str]:
    """Return every stub id tagged in ``text``, identifier tags normalised to ``R<n>-T<m>``."""
    found = {match.group(1) for match in _BRACKET_TAG.finditer(text)}
    found.update(f"R{match.group(1)}-T{match.group(2)}" for match in _IDENT_TAG.finditer(text))
    return found


def _git(worktree: Path, *args: str) -> bytes:
    completed = subprocess.run(
        ["git", "-C", str(worktree), *args],
        check=True,
        capture_output=True,
        timeout=GIT_TIMEOUT_S,
    )
    return completed.stdout


def _added_lines(diff_text: str) -> list[str]:
    """Collect the ``+`` lines inside hunks; a hunk line may itself begin with ``++``."""
    added: list[str] = []
    in_hunk = False
    for line in diff_text.splitlines():
        if line.startswith("diff --git "):
            in_hunk = False
        elif line.startswith("@@"):
            in_hunk = True
        elif in_hunk and line.startswith("+"):
            added.append(line[1:])
    return added


def _untracked_texts(worktree: Path) -> list[str]:
    listing = _git(worktree, "ls-files", "--others", "--exclude-standard", "-z")
    texts: list[str] = []
    for raw_name in listing.split(b"\0"):
        if not raw_name:
            continue
        path = worktree / os.fsdecode(raw_name)
        try:
            if not path.is_file() or path.stat().st_size > UNTRACKED_MAX_BYTES:
                continue
            texts.append(path.read_bytes().decode("utf-8", errors="replace"))
        except OSError:
            continue
    return texts


def _grep_worktree(worktree: Path) -> set[str]:
    command = ["git", "-C", str(worktree), "grep", "-I", "--untracked", "-h", "-o", "-E"]
    for pattern in _GREP_PATTERNS:
        command += ["-e", pattern]
    completed = subprocess.run(command, capture_output=True, timeout=GIT_TIMEOUT_S)
    # git grep exits 1 when nothing matches; only higher codes are failures.
    if completed.returncode not in (0, 1):
        raise subprocess.CalledProcessError(
            completed.returncode, command, completed.stdout, completed.stderr
        )
    return find_tags(completed.stdout.decode("utf-8", errors="replace"))


def scan_tags(worktree: Path, base_branch: str) -> tuple[set[str], str]:
    """Find stub tags in text added on the dev branch; fall back to the whole worktree.

    Earlier runs leave identically numbered tags behind, so only lines added since the
    merge base (committed or not) and untracked files count; the fallback reports ``worktree``.
    """
    try:
        merge_base = _git(worktree, "merge-base", base_branch, "HEAD").decode().strip()
        diff_text = _git(
            worktree, "diff", "--no-color", "--no-ext-diff", "-U0", merge_base, "--"
        ).decode("utf-8", errors="replace")
        texts = _added_lines(diff_text) + _untracked_texts(worktree)
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired, OSError, UnicodeDecodeError) as exc:
        logger.warning("contract_gate: added-lines scan failed, scanning the worktree: %s", exc)
        return _grep_worktree(worktree), "worktree"
    return find_tags("\n".join(texts)), "added_lines"


def _gate_record(**fields: Any) -> dict[str, Any]:
    record: dict[str, Any] = {
        "result": None,
        "reason": None,
        "hash_ok": None,
        "covered": [],
        "disputed": [],
        "missing": [],
        "scan_scope": "none",
        "attempt": 1,
        "redispatched": False,
        "first_checked_at": None,
        "checked_at": None,
    }
    record.update(fields)
    return record


def _evaluate_gate(
    run_id: str, run_state: dict[str, Any], cfab_dir: Path | str | None
) -> tuple[dict[str, Any], bool]:
    """Return the gate's findings and whether the contract file is still on disk."""
    contract_record = run_state.get("test_contract")
    if not isinstance(contract_record, dict) or not contract_record:
        applicable, reason = rd_has_unit_test_plan(_rd_path(run_id, cfab_dir))
        if not applicable:
            return {"result": "not_applicable", "reason": reason}, False
        return {"result": "skipped", "reason": "contract_unavailable"}, False
    status = contract_record.get("status")
    if status == "not_applicable":
        return {"result": "not_applicable", "reason": contract_record.get("reason")}, False
    if status != "locked":
        return {"result": "skipped", "reason": "contract_unavailable"}, False

    contract_path = paths.get_test_contract_path(run_id, cfab_dir)
    try:
        current_hash: str | None = hashlib.sha256(contract_path.read_bytes()).hexdigest()
    except OSError:
        current_hash = None
    present = current_hash is not None
    hash_ok = present and current_hash == contract_record.get("sha256")

    worktree = run_state.get("worktree_path")
    if not worktree or not Path(worktree).is_dir():
        return {"result": "error", "reason": "worktree_missing", "hash_ok": hash_ok}, present

    try:
        found, scope = scan_tags(Path(worktree), run_state.get("base_branch") or "")
        disputed_ids = {
            dispute["stub_id"] for dispute in progress.parse_disputes(paths.get_run_dir(run_id, cfab_dir))
        }
    except Exception as exc:  # noqa: BLE001 — a failure past the hash check must not discard its verdict
        logger.warning("contract_gate: coverage check failed for %s: %s", run_id, exc)
        return {"result": "error", "reason": type(exc).__name__, "hash_ok": hash_ok}, present
    stub_ids = [stub_id for stub_id in contract_record.get("stub_ids") or [] if isinstance(stub_id, str)]
    missing = [stub_id for stub_id in stub_ids if stub_id not in found and stub_id not in disputed_ids]
    if not hash_ok:
        result = "violation"
    elif missing:
        result = "missing"
    else:
        result = "pass"
    return {
        "result": result,
        "reason": None,
        "hash_ok": hash_ok,
        "covered": [stub_id for stub_id in stub_ids if stub_id in found],
        "disputed": [stub_id for stub_id in stub_ids if stub_id in disputed_ids],
        "missing": missing,
        "scan_scope": scope,
    }, present


def run_gate(run_id: str, *, cfab_dir: Path | str | None = None) -> dict[str, Any]:
    """Check stub coverage and the contract hash after Execute; authorise at most one re-dispatch."""
    now = _now_utc()
    run_state = state.read_run_state(run_id, cfab_dir=cfab_dir)
    if run_state is None:
        logger.warning("contract_gate: no run-state.json for %s", run_id)
        return {"result": "error", "hash_ok": None, "missing": [], "redispatch": False}

    prior = run_state.get("contract_gate")
    prior = prior if isinstance(prior, dict) else {}
    try:
        findings, contract_present = _evaluate_gate(run_id, run_state, cfab_dir)
    except Exception as exc:  # noqa: BLE001 — the gate never blocks the run
        logger.warning("contract_gate: evaluation failed for %s: %s", run_id, exc)
        findings, contract_present = {"result": "error", "reason": type(exc).__name__}, False

    already_redispatched = bool(prior.get("redispatched"))
    attempt = 2 if already_redispatched else 1
    # Execute cannot translate stubs from a contract that is gone.
    redispatch = attempt == 1 and bool(findings.get("missing")) and contract_present
    record = _gate_record(
        **findings,
        attempt=attempt,
        redispatched=already_redispatched or redispatch,
        first_checked_at=prior.get("first_checked_at") or now,
        checked_at=now,
    )
    try:
        state.update_run_state(run_id, cfab_dir=cfab_dir, contract_gate=record)
    except Exception as exc:  # noqa: BLE001
        logger.warning("contract_gate: patch failed for %s: %s", run_id, exc)
        # An unrecorded authorisation could be granted again on the next call.
        redispatch = False
    return {
        "result": record["result"],
        "hash_ok": record["hash_ok"],
        "missing": record["missing"],
        "redispatch": redispatch,
    }


def contract_items(run_id: str, *, cfab_dir: Path | str | None = None) -> list[dict[str, Any]]:
    """The contract items a run leaves for a decision: disputes, uncovered stubs, then a changed contract.

    Read from run-state and ``progress.md`` only, so QC never sees the contract. Empty unless a contract was locked.
    """
    run_state = state.read_run_state(run_id, cfab_dir=cfab_dir) or {}
    record = run_state.get("test_contract")
    if not isinstance(record, dict) or record.get("status") != "locked":
        return []
    gate = run_state.get("contract_gate") if isinstance(run_state.get("contract_gate"), dict) else {}
    entries = [("dispute", dispute["stub_id"], dispute["reason"])
               for dispute in progress.parse_disputes(paths.get_run_dir(run_id, cfab_dir))]
    entries += [("uncovered", stub_id, "no test added on the dev branch carries this stub's tag")
                for stub_id in gate.get("missing") or [] if isinstance(stub_id, str)]
    if gate.get("hash_ok") is False:
        entries.append(("hash", None, "test-contract.md no longer matches the hash recorded at lock"))
    return [
        {"key": f"C-{index}", "type": kind, "stub_id": stub_id, "reason": reason,
         "title": findings.contract_title(kind, stub_id)}
        for index, (kind, stub_id, reason) in enumerate(entries, 1)
    ]
