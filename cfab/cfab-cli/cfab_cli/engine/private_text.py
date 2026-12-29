"""Pure private-text detector and scrubber for exported backlog Markdown."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

ORDINARY_LOGINS: frozenset[str] = frozenset({"admin", "dev", "root", "test", "ubuntu", "user"})

_SYSTEM_PATH_RE = re.compile(
    r"(?<![A-Za-z0-9_])(?:"
    r"file://[^\s`\"'<>)\]]+"
    r"|~/[^\s`\"'<>)\]]*"
    r"|[A-Za-z]:[\\/][^\s`\"'<>)\]]+"
    r"|/(?:home|Users|root|tmp|var|etc|opt|usr|srv|mnt|media|run)(?:/[^\s`\"'<>)\]]*)"
    r")"
)
_HOME_USER_RE = re.compile(r"/(?:home|Users)/([A-Za-z0-9._-]{3,})(?:/|$)")
_UUID_RE = re.compile(r"(?<![0-9a-fA-F])[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}(?![0-9a-fA-F])")
_PRIVATE_IP_RE = re.compile(
    r"(?<![0-9.])(?:"
    r"10\.(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)\.(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)\.(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)"
    r"|192\.168\.(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)\.(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)"
    r"|172\.(?:1[6-9]|2\d|3[0-1])\.(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)\.(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)"
    r")(?![0-9.])"
)
_AT_ADDR_RE = re.compile(r"(?<![A-Za-z0-9._%+-])([A-Za-z0-9._%+-]+)@([A-Za-z0-9.-]+)(?![A-Za-z0-9.-])")


_DOMAIN_LABEL_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]*[a-z0-9])?$")
_VERSION_HOST_RE = re.compile(r"^v?\d+(?:\.\d+)+(?:-[a-z0-9.-]+)?$")


def _looks_like_email_domain(host_lower: str) -> bool:
    """True for plausible email hostnames, excluding package/action versions like 18.2.0 or v4.1.0."""
    if "." not in host_lower or _VERSION_HOST_RE.match(host_lower):
        return False
    labels = host_lower.split(".")
    if any(not _DOMAIN_LABEL_RE.fullmatch(lbl) for lbl in labels):
        return False
    tld = labels[-1]
    return bool(re.fullmatch(r"[a-z]{2,}", tld) or tld.startswith("xn--"))


@dataclass
class PrivateTextContext:
    project_id: str = ""
    project_root: str | None = None
    other_projects: dict[str, str | None] = field(default_factory=dict)
    store_root: str | None = None
    extra_store_roots: list[str] = field(default_factory=list)
    login_name: str | None = None
    git_user_name: str | None = None
    git_user_email: str | None = None
    hostnames: list[str] = field(default_factory=list)
    run_ids: set[str] = field(default_factory=set)
    sighting_finding_ids: set[str] = field(default_factory=set)
    epic_features: set[str] = field(default_factory=set)


def _trim_path_punctuation(raw: str) -> str:
    return raw.rstrip(".,;:!?")


def _collect_spans(text: str, ctx: PrivateTextContext) -> list[tuple[int, int, str, str, str]]:
    """Collect (start, end, kind, replacement, matched_text) candidate spans over *text*."""
    spans: list[tuple[int, int, str, str, str]] = []

    def add_span(start: int, end: int, kind: str, replacement: str) -> None:
        if end > start:
            spans.append((start, end, kind, replacement, text[start:end]))

    # 1. Project root (subpath -> relative path; bare root -> [path])
    if ctx.project_root:
        pr = ctx.project_root.rstrip("/")
        if pr:
            pat = re.compile(r"(?<![A-Za-z0-9_])" + re.escape(pr) + r"/([^\s`\"'<>)\]]+)")
            for m in pat.finditer(text):
                full_trimmed = _trim_path_punctuation(m.group(0))
                rel_trimmed = _trim_path_punctuation(m.group(1))
                end = m.start() + len(full_trimmed)
                add_span(m.start(), end, "path", rel_trimmed)
            bare_pat = re.compile(r"(?<![A-Za-z0-9_])" + re.escape(pr) + r"/?(?![A-Za-z0-9_/-])")
            for m in bare_pat.finditer(text):
                trimmed = _trim_path_punctuation(m.group(0))
                add_span(m.start(), m.start() + len(trimmed), "path", "[path]")

    # 2. Store roots & other registered project roots -> [path]
    for root in [ctx.store_root, *ctx.extra_store_roots, *(r for r in ctx.other_projects.values() if r)]:
        if not root:
            continue
        cleaned_root = root.rstrip("/")
        if not cleaned_root:
            continue
        pat = re.compile(r"(?<![A-Za-z0-9_])" + re.escape(cleaned_root) + r"(?:/[^\s`\"'<>)\]]*)?")
        for m in pat.finditer(text):
            trimmed = _trim_path_punctuation(m.group(0))
            add_span(m.start(), m.start() + len(trimmed), "path", "[path]")

    # 3. Home/temp/system paths, ~/, file://, Windows drive letters -> [path]
    home_names: set[str] = set()
    for m in _SYSTEM_PATH_RE.finditer(text):
        trimmed = _trim_path_punctuation(m.group(0))
        add_span(m.start(), m.start() + len(trimmed), "path", "[path]")
        hm = _HOME_USER_RE.search(trimmed)
        if hm:
            home_names.add(hm.group(1))

    # 4. Other registered project citations (<project>:<path>) -> [other project]
    for pid in ctx.other_projects:
        if not pid or pid == ctx.project_id:
            continue
        pat = re.compile(r"(?<![A-Za-z0-9_-])" + re.escape(pid) + r":[^\s`\"'<>)\]]+")
        for m in pat.finditer(text):
            trimmed = _trim_path_punctuation(m.group(0))
            add_span(m.start(), m.start() + len(trimmed), "other_project", "[other project]")

    # 5. Hostnames (long and short) & user@host vs emails
    known_hosts = {h.strip().lower() for h in ctx.hostnames if isinstance(h, str) and len(h.strip()) >= 3}
    for h in list(known_hosts):
        if "." in h:
            short = h.split(".", 1)[0]
            if len(short) >= 3:
                known_hosts.add(short)
    known_hosts.discard("localhost")

    for m in _AT_ADDR_RE.finditer(text):
        raw_full = _trim_path_punctuation(m.group(0))
        end = m.start() + len(raw_full)
        local_part, host_part = raw_full.split("@", 1)
        host_lower = host_part.lower()
        if not host_lower:
            continue
        if _PRIVATE_IP_RE.fullmatch(host_lower):
            add_span(m.start(), end, "computer", "[computer]")
        elif host_lower in known_hosts or "." not in host_lower:
            # user@host -> [computer]
            if host_lower != "localhost" and (host_lower in known_hosts or (ctx.login_name and local_part.lower() == ctx.login_name.lower())):
                add_span(m.start(), end, "computer", "[computer]")
        elif _looks_like_email_domain(host_lower):
            # Email address -> [name]
            add_span(m.start(), end, "name", "[name]")

    for h in sorted(known_hosts, key=len, reverse=True):
        pat = re.compile(r"(?<![A-Za-z0-9_-])" + re.escape(h) + r"(?![A-Za-z0-9_-])", re.IGNORECASE)
        for m in pat.finditer(text):
            add_span(m.start(), m.end(), "computer", "[computer]")

    for m in _PRIVATE_IP_RE.finditer(text):
        add_span(m.start(), m.end(), "computer", "[computer]")

    # 6. Names: distinctive login, discovered home folder names, git user.name, git user.email
    name_tokens: set[str] = set()
    if ctx.login_name and len(ctx.login_name) >= 3 and ctx.login_name.lower() not in ORDINARY_LOGINS:
        name_tokens.add(ctx.login_name)
    for hn in home_names:
        if len(hn) >= 3 and hn.lower() not in ORDINARY_LOGINS:
            name_tokens.add(hn)
    if ctx.git_user_name and len(ctx.git_user_name.strip()) >= 3:
        name_tokens.add(ctx.git_user_name.strip())
    if ctx.git_user_email and len(ctx.git_user_email.strip()) >= 3:
        name_tokens.add(ctx.git_user_email.strip())

    for token in sorted(name_tokens, key=len, reverse=True):
        pat = re.compile(r"(?<![A-Za-z0-9_])" + re.escape(token) + r"(?![A-Za-z0-9_])", re.IGNORECASE)
        for m in pat.finditer(text):
            add_span(m.start(), m.end(), "name", "[name]")

    # 7. IDs: UUIDs, 8-char run prefixes, sighting finding IDs
    for m in _UUID_RE.finditer(text):
        add_span(m.start(), m.end(), "id", "[id]")

    run_prefixes: set[str] = set()
    for rid in ctx.run_ids:
        if isinstance(rid, str) and len(rid) >= 8:
            pref = rid[:8].lower()
            if re.fullmatch(r"[0-9a-f]{8}", pref):
                run_prefixes.add(pref)
    for pref in run_prefixes:
        pat = re.compile(r"(?<![0-9a-fA-F])" + re.escape(pref) + r"(?![0-9a-fA-F])", re.IGNORECASE)
        for m in pat.finditer(text):
            add_span(m.start(), m.end(), "id", "[id]")

    for fid in sorted(ctx.sighting_finding_ids, key=len, reverse=True):
        if not fid:
            continue
        pat = re.compile(r"(?<![A-Za-z0-9_-])" + re.escape(fid) + r"(?![A-Za-z0-9_-])")
        for m in pat.finditer(text):
            add_span(m.start(), m.end(), "id", "[id]")

    # 8. Plans: <epic>/<feature> and <epic>/<feature>/<...>
    for ef in sorted(ctx.epic_features, key=len, reverse=True):
        if not ef or "/" not in ef:
            continue
        pat = re.compile(r"(?<![A-Za-z0-9_-])" + re.escape(ef) + r"(?:/[A-Za-z0-9._-]+)*(?![A-Za-z0-9_-])")
        for m in pat.finditer(text):
            trimmed = _trim_path_punctuation(m.group(0))
            add_span(m.start(), m.start() + len(trimmed), "plan", "[plan]")

    return spans


def resolve_spans(spans: list[tuple[int, int, str, str, str]]) -> list[tuple[int, int, str, str, str]]:
    """Select non-overlapping spans giving longest matches precedence, then leftmost."""
    ordered = sorted(spans, key=lambda s: (-(s[1] - s[0]), s[0]))
    chosen: list[tuple[int, int, str, str, str]] = []
    for cand in ordered:
        c_start, c_end = cand[0], cand[1]
        if any(not (c_end <= s[0] or c_start >= s[1]) for s in chosen):
            continue
        chosen.append(cand)
    chosen.sort(key=lambda s: s[0])
    return chosen


def scrub_text_with_sentinels(
    text: str,
    ctx: PrivateTextContext | None,
) -> tuple[str, dict[str, str], list[dict[str, str]]]:
    """Replace private spans with escape-proof sentinels, returning (text, sentinel_map, found_list)."""
    if not text or ctx is None:
        return text, {}, []
    chosen = resolve_spans(_collect_spans(text, ctx))
    if not chosen:
        return text, {}, []
    parts: list[str] = []
    sentinels: dict[str, str] = {}
    found: list[dict[str, str]] = []
    cursor = 0
    for idx, (start, end, kind, replacement, matched) in enumerate(chosen):
        parts.append(text[cursor:start])
        token = f"\x00CFABPRIV{idx}\x00"
        sentinels[token] = replacement
        parts.append(token)
        found.append({"kind": kind, "text": matched})
        cursor = end
    parts.append(text[cursor:])
    return "".join(parts), sentinels, found


def scrub_text(text: str, ctx: PrivateTextContext | None) -> tuple[str, list[dict[str, str]]]:
    """Replace every private span in *text* and return (cleaned_text, found_warnings)."""
    scrubbed, sentinels, found = scrub_text_with_sentinels(text, ctx)
    for token, repl in sentinels.items():
        scrubbed = scrubbed.replace(token, repl)
    return scrubbed, found
