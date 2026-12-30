"""Pure likeness comparison between backlog problems and sightings."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Mapping

from . import backlog as bl

TOOL_NAMES: frozenset[str] = frozenset({
    "eslint", "prettier", "pytest", "junit", "mypy", "ruff", "flake8", "pylint",
    "vitest", "jest", "tsc", "npm", "javascript", "typescript", "nodejs",
    "github", "gitlab",
})

STOP_WORDS: frozenset[str] = frozenset({
    # Articles, pronouns, prepositions, conjunctions, and forms of be/do/have
    "the", "and", "for", "with", "from", "into", "about", "over", "after", "before",
    "under", "above", "between", "through", "during", "without", "within", "along",
    "across", "behind", "beyond", "out", "off", "but", "nor", "yet", "then", "else",
    "when", "while", "where", "than", "because", "until", "unless",
    "you", "she", "they", "him", "her", "them", "your", "his", "its", "our", "their",
    "this", "that", "these", "those", "who", "whom", "whose", "which", "what",
    "each", "every", "any", "all", "some", "both", "such",
    "are", "was", "were", "been", "being", "does", "did", "doing", "done",
    "have", "has", "had", "having", "can", "could", "will", "would", "shall",
    "should", "may", "might", "must", "not",
    # Common report words
    "test", "fail", "failing", "failure", "error", "line", "file", "suite",
    "base", "merge", "existing", "same", "new", "old", "identity",
})

# Threshold constants in one place for tuning and testing
CHECK_SAME_OVERLAP = 0.6
FINDING_SAME_MARK_OVERLAP = 0.5
FINDING_SAME_MARK_WORDS = 2
FINDING_SAME_OVERLAP = 0.7
FINDING_SAME_WORDS = 4
FINDING_MAYBE_MARK_OVERLAP = 0.2
FINDING_MAYBE_MARKS = 2
FINDING_MAYBE_OVERLAP = 0.4
FINDING_MAYBE_WORDS = 2
FINDING_MAYBE_LINE_DISTANCE = 10
DIFF_FILE_MARK_OVERLAP = 0.6
DIFF_FILE_MARK_WORDS = 3
DIFF_FILE_OVERLAP = 0.8
DIFF_FILE_WORDS = 5
MIXED_OVERLAP = 0.5
MIXED_WORDS = 2
MAYBE_LIMIT = 3

_CHECK_PREFIX_RE = re.compile(r"^\s*(lint|type_check|unit_tests)\s*:\s*", re.IGNORECASE)
_PATH_TOKEN_RE = re.compile(
    r"(?<![A-Za-z0-9_])(?:[A-Za-z0-9_.-]+/)+[A-Za-z0-9_.-]+(?::\d+(?:-\d+)?)?(?![A-Za-z0-9_])"
)
_QUOTED_MARK_RE = re.compile(r"`([^`]{3,80})`|\"([^\"]{3,80})\"|(?<![A-Za-z0-9_])'([^']{3,80})'(?![A-Za-z0-9_])")
_TEST_NAME_RE = re.compile(r"\b(?:[A-Za-z0-9_]+-)?[A-Z]+\d+-T\d+\b")
_CODE_MARK_RE = re.compile(r"\b[A-Z]{1,6}-?\d{2,6}\b")
_HYPHEN_MARK_RE = re.compile(r"\b[A-Za-z0-9]+(?:-[A-Za-z0-9]+){2,}\b")
_UNDERSCORE_MARK_RE = re.compile(r"\b[A-Za-z][A-Za-z0-9]*_[A-Za-z0-9_]+\b")
_CAMEL_MARK_RE = re.compile(r"\b[A-Za-z]*[a-z][A-Z][A-Za-z0-9]*\b")
_WORD_RE = re.compile(r"[a-z]{3,}")
_REF_LINE_SUFFIX_RE = re.compile(r":\d+(?:-\d+)?$")

VERDICT_RANK: dict[str, int] = {"no": 0, "maybe": 1, "same": 2}


@dataclass(frozen=True)
class Signature:
    check: str | None
    file: str | None
    line: int | None
    symbol: str | None
    marks: frozenset[str]
    code_marks: frozenset[str]
    non_code_marks: frozenset[str]
    test_names: frozenset[str]
    words: frozenset[str]


@dataclass(frozen=True)
class ComparisonResult:
    verdict: str  # "same" | "maybe" | "no"
    overlap: float
    common_words: int
    common_marks: int


@dataclass(frozen=True)
class MatchDecision:
    outcome: str  # "same" | "maybe" | "no"
    target_number: int | None
    overlap: float
    maybe_numbers: list[int]
    how: str  # "filed" | "like" | "known"


def _follow_renames(path: str | None, renames: Mapping[str, str] | None) -> str | None:
    if not path or not renames:
        return path
    cur = path
    seen: set[str] = set()
    while cur in renames and cur not in seen:
        seen.add(cur)
        cur = renames[cur]
    return cur


def _relative_ref_path(ref: Any) -> str | None:
    if not isinstance(ref, str):
        return None
    cleaned = ref.strip()
    if not cleaned or "://" in cleaned or cleaned.startswith(("/", "~", "\\")):
        return None
    stripped = _REF_LINE_SUFFIX_RE.sub("", cleaned)
    if not stripped or ".." in stripped.split("/"):
        return None
    if "/" not in stripped and "." not in stripped:
        return None
    return stripped


def problem_file(problem: Mapping[str, Any]) -> str | None:
    """Resolve a problem's relative file path from place.path, falling back to evidence refs."""
    place = problem.get("place")
    if isinstance(place, Mapping):
        path = place.get("path")
        if isinstance(path, str) and path.strip():
            return path.strip()
    direct_path = problem.get("path")
    if isinstance(direct_path, str) and direct_path.strip():
        return direct_path.strip()
    for ev in problem.get("evidence") or []:
        if isinstance(ev, Mapping):
            candidate = _relative_ref_path(ev.get("ref"))
            if candidate is not None:
                return candidate
    return None


def _singularize(word: str) -> str:
    if len(word) >= 4 and word.endswith("s") and not word.endswith("ss"):
        return word[:-1]
    return word


def _normalize_mark(raw: str) -> str | None:
    norm = raw.strip().lower()
    if len(norm) < 3 or len(norm) > 80 or norm in TOOL_NAMES:
        return None
    return norm


def extract_signature(problem: Mapping[str, Any], *, renames: Mapping[str, str] | None = None) -> Signature:
    """Extract check, file, marks, test names, and normalized words from a problem dict."""
    raw_title = str(problem.get("title") or "")
    explicit_check = problem.get("check")
    check: str | None = explicit_check.lower() if isinstance(explicit_check, str) and explicit_check else None

    m_check = _CHECK_PREFIX_RE.match(raw_title)
    if m_check:
        if check is None:
            check = m_check.group(1).lower()
        rest = raw_title[m_check.end():]
    else:
        rest = raw_title

    place = problem.get("place") if isinstance(problem.get("place"), Mapping) else {}
    file_path = _follow_renames(problem_file(problem), renames)
    raw_line = place.get("line") if isinstance(place, Mapping) else problem.get("line")
    line = raw_line if isinstance(raw_line, int) and not isinstance(raw_line, bool) else None
    raw_symbol = place.get("symbol") if isinstance(place, Mapping) else problem.get("symbol")
    symbol = raw_symbol.strip().lower() if isinstance(raw_symbol, str) and raw_symbol.strip() else None

    # Extract quoted/backtick marks before stripping paths so quoted rules like 'acme/no-raw-sql' stay intact.
    code_marks: set[str] = set()
    non_code_marks: set[str] = set()
    test_names: set[str] = set()

    def _collect_quoted(match: re.Match[str]) -> str:
        inner = next(g for g in match.groups() if g is not None)
        norm = _normalize_mark(inner)
        if norm:
            if _CODE_MARK_RE.fullmatch(inner.strip()):
                code_marks.add(norm)
            else:
                non_code_marks.add(norm)
        return " "

    work = _QUOTED_MARK_RE.sub(_collect_quoted, rest)

    # Strip file paths from remaining text.
    work = _PATH_TOKEN_RE.sub(" ", work)

    # Extract test names before code marks so R4-T1005 is classified as a test name, not a generic code.
    def _collect_test(match: re.Match[str]) -> str:
        test_names.add(match.group(0).lower())
        return " "

    work = _TEST_NAME_RE.sub(_collect_test, work)

    def _collect_code(match: re.Match[str]) -> str:
        norm = _normalize_mark(match.group(0))
        if norm:
            code_marks.add(norm)
        return " "

    work = _CODE_MARK_RE.sub(_collect_code, work)

    def _collect_non_code(match: re.Match[str]) -> str:
        norm = _normalize_mark(match.group(0))
        if norm:
            non_code_marks.add(norm)
        return " "

    work = _HYPHEN_MARK_RE.sub(_collect_non_code, work)
    work = _UNDERSCORE_MARK_RE.sub(_collect_non_code, work)
    work = _CAMEL_MARK_RE.sub(_collect_non_code, work)

    words: set[str] = set()
    for token in _WORD_RE.findall(work.lower()):
        if token in TOOL_NAMES or token in STOP_WORDS:
            continue
        stem = _singularize(token)
        if len(stem) < 3 or stem in TOOL_NAMES or stem in STOP_WORDS:
            continue
        words.add(stem)

    all_marks = frozenset(code_marks | non_code_marks)
    return Signature(
        check=check,
        file=file_path,
        line=line,
        symbol=symbol,
        marks=all_marks,
        code_marks=frozenset(code_marks),
        non_code_marks=frozenset(non_code_marks),
        test_names=frozenset(test_names),
        words=frozenset(words),
    )


def compare_signatures(sig_a: Signature, sig_b: Signature) -> ComparisonResult:
    """Apply the symmetric likeness matrix to two extracted signatures."""
    same_file = sig_a.file is not None and sig_b.file is not None and sig_a.file == sig_b.file
    common_words_set = sig_a.words & sig_b.words
    shorter = min(len(sig_a.words), len(sig_b.words))
    overlap = (len(common_words_set) / shorter) if shorter > 0 else 0.0
    common_words = len(common_words_set)
    common_marks_set = sig_a.marks & sig_b.marks
    common_marks = len(common_marks_set)
    common_non_code = len(sig_a.non_code_marks & sig_b.non_code_marks)

    # Both are check failures
    if sig_a.check is not None and sig_b.check is not None:
        if sig_a.check != sig_b.check:
            return ComparisonResult("no", overlap, common_words, common_marks)
        if same_file:
            if sig_a.test_names and sig_b.test_names and not (sig_a.test_names & sig_b.test_names):
                return ComparisonResult("no", overlap, common_words, common_marks)
            if (sig_a.test_names & sig_b.test_names) or common_marks > 0 or overlap >= CHECK_SAME_OVERLAP:
                return ComparisonResult("same", overlap, common_words, common_marks)
            return ComparisonResult("maybe", overlap, common_words, common_marks)
        if common_non_code > 0:
            return ComparisonResult("maybe", overlap, common_words, common_marks)
        return ComparisonResult("no", overlap, common_words, common_marks)

    # One check failure and one finding
    if (sig_a.check is None) != (sig_b.check is None):
        if same_file and (common_marks > 0 or (overlap >= MIXED_OVERLAP and common_words >= MIXED_WORDS)):
            return ComparisonResult("maybe", overlap, common_words, common_marks)
        return ComparisonResult("no", overlap, common_words, common_marks)

    # Both are findings
    if same_file:
        if (
            (common_marks > 0 and overlap >= FINDING_SAME_MARK_OVERLAP and common_words >= FINDING_SAME_MARK_WORDS)
            or (overlap >= FINDING_SAME_OVERLAP and common_words >= FINDING_SAME_WORDS)
        ):
            return ComparisonResult("same", overlap, common_words, common_marks)
        same_symbol = sig_a.symbol is not None and sig_b.symbol is not None and sig_a.symbol == sig_b.symbol
        close_lines = (
            sig_a.line is not None
            and sig_b.line is not None
            and abs(sig_a.line - sig_b.line) <= FINDING_MAYBE_LINE_DISTANCE
        )
        if (
            (common_marks > 0 and overlap >= FINDING_MAYBE_MARK_OVERLAP)
            or common_marks >= FINDING_MAYBE_MARKS
            or (overlap >= FINDING_MAYBE_OVERLAP and common_words >= FINDING_MAYBE_WORDS)
            or same_symbol
            or close_lines
        ):
            return ComparisonResult("maybe", overlap, common_words, common_marks)
        return ComparisonResult("no", overlap, common_words, common_marks)

    # Different files or missing file
    if (
        (common_non_code > 0 and overlap >= DIFF_FILE_MARK_OVERLAP and common_words >= DIFF_FILE_MARK_WORDS)
        or (overlap >= DIFF_FILE_OVERLAP and common_words >= DIFF_FILE_WORDS)
    ):
        return ComparisonResult("maybe", overlap, common_words, common_marks)
    return ComparisonResult("no", overlap, common_words, common_marks)


def compare_problems(
    new_problem: Mapping[str, Any],
    old_problem: Mapping[str, Any],
    *,
    old_renames: Mapping[str, str] | None = None,
) -> ComparisonResult:
    """Compare two problem dicts, following *old_renames* on the older problem's path."""
    sig_new = extract_signature(new_problem)
    sig_old = extract_signature(old_problem, renames=old_renames)
    return compare_signatures(sig_new, sig_old)


def _sighting_run_id(sighting: Mapping[str, Any]) -> str | None:
    src = sighting.get("source")
    if isinstance(src, Mapping):
        rid = src.get("run_id")
        if isinstance(rid, str) and rid:
            return rid
    return None


def _resolve_item_ref_for_project(project_id: str, ref: Any, items: Mapping[int, dict[str, Any]]) -> int | None:
    if not isinstance(ref, str):
        return None
    parsed = bl.parse_item_ref(ref)
    if parsed is None:
        return None
    pid, num = parsed
    if pid != project_id or num not in items:
        return None
    return bl.standing_number(dict(items), num)


def match_against_items(
    project_id: str,
    new_problem: Mapping[str, Any],
    items: Mapping[int, dict[str, Any]],
    *,
    renames_by_commit: Mapping[str, Mapping[str, str]] | None = None,
    compared: Mapping[str, Any] | None = None,
    signatures: dict[tuple[int, int], Signature] | None = None,
) -> MatchDecision:
    """Compare *new_problem* against every sighting in *items*, applying compared overrides first.

    A caller with many new problems and the same items passes *signatures* to keep the old side's work.
    """
    items_dict = dict(items)
    offered_standing: set[int] = set()
    if isinstance(compared, Mapping):
        for ref in compared.get("offered") or []:
            standing = _resolve_item_ref_for_project(project_id, ref, items_dict)
            if standing is not None:
                offered_standing.add(standing)
        same_as_standing = _resolve_item_ref_for_project(project_id, compared.get("same_as"), items_dict)
        if same_as_standing is not None:
            return MatchDecision("same", same_as_standing, 1.0, [], "known")

    new_run_id = new_problem.get("run_id")
    if not new_run_id and isinstance(new_problem.get("source"), Mapping):
        new_run_id = new_problem["source"].get("run_id")
    sig_new = extract_signature(new_problem)

    # Best result per standing item: (verdict_rank, overlap, common_marks)
    best_by_standing: dict[int, tuple[int, float, int]] = {}

    for num, item in items_dict.items():
        standing = bl.standing_number(items_dict, num)
        sightings = item.get("sightings") or []
        candidates = sightings if sightings else [item]
        for index, s in enumerate(candidates):
            if not isinstance(s, Mapping):
                continue
            s_run = _sighting_run_id(s)
            if new_run_id and s_run and str(new_run_id) == str(s_run):
                continue
            s_place = s.get("place") if isinstance(s.get("place"), Mapping) else {}
            s_commit = s_place.get("commit") if isinstance(s_place, Mapping) else None
            renames = renames_by_commit.get(s_commit) if (renames_by_commit and isinstance(s_commit, str)) else None
            sig_old = signatures.get((num, index)) if signatures is not None else None
            if sig_old is None:
                sig_old = extract_signature(s, renames=renames)
                if signatures is not None:
                    signatures[(num, index)] = sig_old
            res = compare_signatures(sig_new, sig_old)
            rank = VERDICT_RANK[res.verdict]
            if standing in offered_standing and rank == VERDICT_RANK["same"]:
                rank = VERDICT_RANK["maybe"]
            if rank == 0:
                continue
            score = (rank, res.overlap, res.common_marks)
            prev = best_by_standing.get(standing)
            if prev is None or score > prev:
                best_by_standing[standing] = score

    same_matches = [
        (score[1], -standing, standing)
        for standing, score in best_by_standing.items()
        if score[0] == VERDICT_RANK["same"]
    ]
    if same_matches:
        same_matches.sort(reverse=True)
        best_overlap, _, best_standing = same_matches[0]
        return MatchDecision("same", best_standing, best_overlap, [], "like")

    maybe_matches = [
        (score[1], score[2], -standing, standing)
        for standing, score in best_by_standing.items()
        if score[0] == VERDICT_RANK["maybe"]
    ]
    if maybe_matches:
        maybe_matches.sort(reverse=True)
        top_maybes = [m[3] for m in maybe_matches[:MAYBE_LIMIT]]
        return MatchDecision("maybe", None, maybe_matches[0][0], top_maybes, "filed")

    return MatchDecision("no", None, 0.0, [], "filed")
