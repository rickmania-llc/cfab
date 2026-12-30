"""Pure Markdown renderer for project backlogs."""

from __future__ import annotations

import re
from typing import Any, Mapping

from . import backlog as bl
from . import private_text as pt

FORMAT_VERSION = 1
NOT_DESCRIBED = "not described"

_GROUP_HEADINGS: tuple[tuple[str, str], ...] = (
    ("critical", "Critical"),
    ("high", "High"),
    ("medium", "Medium"),
    ("low", "Low"),
)

_INLINE_SPECIAL_RE = re.compile(r"([\\*_\[\]<>&])")
_AT_MENTION_RE = re.compile(r"(?<![A-Za-z0-9_\\])@(?=[A-Za-z])")
_ISSUE_REF_RE = re.compile(r"(?<![A-Za-z0-9_\\])([#!~%])(?=\d)")
_FENCE_OPEN_RE = re.compile(r"^( {0,3})(`{3,}|~{3,})(.*)$")
_LIST_UL_RE = re.compile(r"^( *- )(.*)$")
_LIST_OL_RE = re.compile(r"^( *\d+\. )(.*)$")
_LINE_START_SPECIAL_RE = re.compile(r"^( *)([#+\-=|])")
_SENTINEL_RE = re.compile(r"\x00CFABPRIV\d+\x00")


def _escape_prose_segment(segment: str) -> str:
    """Escape Markdown inline specials and autolinks outside code while keeping sentinels intact."""
    out: list[str] = []
    pos = 0
    for m in _SENTINEL_RE.finditer(segment):
        out.append(_escape_plain(segment[pos:m.start()]))
        out.append(m.group(0))
        pos = m.end()
    out.append(_escape_plain(segment[pos:]))
    return "".join(out)


def _escape_plain(text: str) -> str:
    text = _INLINE_SPECIAL_RE.sub(r"\\\1", text)
    text = text.replace("`", r"\`")
    text = _AT_MENTION_RE.sub(r"\\@", text)
    text = _ISSUE_REF_RE.sub(r"\\\1", text)
    return text


def _split_inline_code(line: str) -> list[tuple[bool, str]]:
    """Split a line into (is_code, chunk) segments, matching paired backtick runs."""
    result: list[tuple[bool, str]] = []
    i = 0
    n = len(line)
    prose_start = 0
    while i < n:
        if line[i] == "`":
            j = i
            while j < n and line[j] == "`":
                j += 1
            ticks = line[i:j]
            # Find matching closing backtick run of exact same length.
            search = j
            close_pos = -1
            while search < n:
                idx = line.find(ticks, search)
                if idx == -1:
                    break
                before_ok = idx == 0 or line[idx - 1] != "`"
                after_ok = idx + len(ticks) == n or line[idx + len(ticks)] != "`"
                if before_ok and after_ok:
                    close_pos = idx
                    break
                search = idx + 1
            if close_pos != -1:
                if i > prose_start:
                    result.append((False, line[prose_start:i]))
                result.append((True, line[i:close_pos + len(ticks)]))
                i = close_pos + len(ticks)
                prose_start = i
                continue
            i = j
            continue
        i += 1
    if prose_start < n:
        result.append((False, line[prose_start:]))
    return result


def _escape_line_outside_fence(
    line: str,
    ctx: pt.PrivateTextContext | None,
    found_out: list[dict[str, str]],
) -> str:
    """Scrub private text (including inside inline code) and escape Markdown outside inline code."""
    m_ul = _LIST_UL_RE.match(line)
    m_ol = _LIST_OL_RE.match(line)
    prefix = ""
    body = line
    is_list = False
    if m_ul:
        prefix, body, is_list = m_ul.group(1), m_ul.group(2), True
    elif m_ol:
        prefix, body, is_list = m_ol.group(1), m_ol.group(2), True

    parts = _split_inline_code(body)
    rendered_parts: list[str] = []
    for is_code, chunk in parts:
        if is_code:
            cleaned, found = pt.scrub_text(chunk, ctx)
            found_out.extend(found)
            rendered_parts.append(cleaned)
        else:
            scrubbed, sentinels, found = pt.scrub_text_with_sentinels(chunk, ctx)
            found_out.extend(found)
            escaped = _escape_prose_segment(scrubbed)
            for token, repl in sentinels.items():
                escaped = escaped.replace(token, repl)
            rendered_parts.append(escaped)

    joined = "".join(rendered_parts)
    if is_list:
        return prefix + joined
    # Escape line-leading Markdown block starters (#, +, -, =, |) when not already escaped.
    if joined and _LINE_START_SPECIAL_RE.match(joined):
        joined = _LINE_START_SPECIAL_RE.sub(r"\1\\\2", joined, count=1)
    return joined


def _render_title(raw: str, ctx: pt.PrivateTextContext | None, found_out: list[dict[str, str]]) -> str:
    one_line = " ".join(str(raw or "").replace("\r", "\n").splitlines()).strip()
    parts = _split_inline_code(one_line)
    out: list[str] = []
    for is_code, chunk in parts:
        if is_code:
            cleaned, found = pt.scrub_text(chunk, ctx)
            found_out.extend(found)
            out.append(cleaned)
        else:
            scrubbed, sentinels, found = pt.scrub_text_with_sentinels(chunk, ctx)
            found_out.extend(found)
            escaped = _escape_prose_segment(scrubbed)
            for token, repl in sentinels.items():
                escaped = escaped.replace(token, repl)
            out.append(escaped)
    return "".join(out)


def _match_fence_open(line: str) -> tuple[str, int] | None:
    """Return (fence_char, fence_len) if *line* opens a CommonMark fenced code block."""
    m = _FENCE_OPEN_RE.match(line)
    if not m:
        return None
    fence = m.group(2)
    info = m.group(3)
    if fence[0] == "`" and "`" in info:
        return None
    return fence[0], len(fence)


def _is_fence_close(line: str, fence_char: str, fence_len: int) -> bool:
    """CommonMark §4.5: closing fence has at most 3 leading spaces and only trailing spaces/tabs."""
    m = re.match(r"^ {0,3}(" + re.escape(fence_char) + r"+)[ \t]*$", line)
    return bool(m and len(m.group(1)) >= fence_len)


def _render_multiline_field(
    raw: str,
    ctx: pt.PrivateTextContext | None,
    found_out: list[dict[str, str]],
) -> tuple[list[str], bool]:
    """Render a multi-line description or consequence, returning (lines, starts_with_fence)."""
    text = str(raw or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    if not text:
        return [NOT_DESCRIBED], False
    raw_lines = text.split("\n")
    out_lines: list[str] = []
    fence_char: str | None = None
    fence_len = 0
    starts_with_fence = _match_fence_open(raw_lines[0]) is not None

    for line in raw_lines:
        if fence_char is not None:
            if _is_fence_close(line, fence_char, fence_len):
                out_lines.append(line)
                fence_char = None
                fence_len = 0
            else:
                cleaned, found = pt.scrub_text(line, ctx)
                found_out.extend(found)
                out_lines.append(cleaned)
            continue

        opened = _match_fence_open(line)
        if opened is not None:
            fence_char, fence_len = opened
            cleaned, found = pt.scrub_text(line, ctx)
            found_out.extend(found)
            out_lines.append(cleaned)
            continue

        out_lines.append(_escape_line_outside_fence(line, ctx, found_out))

    if fence_char is not None:
        out_lines.append(fence_char * fence_len)
    return out_lines, starts_with_fence


def _backtick_wrap(value: str) -> str:
    if "`" not in value:
        return f"`{value}`"
    ticks = "`" * (max(len(m.group(0)) for m in re.finditer(r"`+", value)) + 1)
    return f"{ticks} {value} {ticks}"


def _one_line(value: Any) -> str:
    return " ".join(str(value or "").replace("\r", "\n").splitlines()).strip()


def _format_place(
    place: Mapping[str, Any] | None,
    ctx: pt.PrivateTextContext | None,
    found_out: list[dict[str, str]],
) -> str:
    if not isinstance(place, Mapping) or not place.get("path"):
        return "not known"
    raw_path = _one_line(place["path"])
    if not raw_path:
        return "not known"
    cleaned_path, found = pt.scrub_text(raw_path, ctx)
    found_out.extend(found)
    parts = [_backtick_wrap(_one_line(cleaned_path))]
    line = place.get("line")
    if isinstance(line, int) and not isinstance(line, bool):
        parts.append(f"line {line}")
    symbol = place.get("symbol")
    if isinstance(symbol, str) and symbol.strip():
        sym_clean, sym_found = pt.scrub_text(_one_line(symbol), ctx)
        found_out.extend(sym_found)
        sym_flat = _one_line(sym_clean)
        if sym_flat:
            parts.append(_backtick_wrap(sym_flat))
    commit = place.get("commit")
    if isinstance(commit, str) and commit.strip():
        commit_flat = _one_line(commit)[:12]
        if commit_flat:
            parts.append(f"seen at {_backtick_wrap(commit_flat)}")
    return ", ".join(parts)


def _format_state(item: Mapping[str, Any]) -> str:
    state = str(item.get("state") or "open")
    if state == "fixed":
        res = item.get("resolution") if isinstance(item.get("resolution"), Mapping) else {}
        commit = res.get("commit") if isinstance(res.get("commit"), str) and res.get("commit").strip() else None
        if commit:
            return f"fixed in {commit.strip()[:12]}"
        return "fixed"
    if state == "dismissed":
        return "dismissed"
    return state


def _item_context(item: Mapping[str, Any], base_ctx: pt.PrivateTextContext | None) -> pt.PrivateTextContext | None:
    if base_ctx is None:
        return None
    run_ids = set(base_ctx.run_ids)
    fids = set(base_ctx.sighting_finding_ids)
    for s in item.get("sightings") or []:
        if isinstance(s, Mapping):
            src = s.get("source")
            if isinstance(src, Mapping):
                if isinstance(src.get("run_id"), str) and src["run_id"].strip():
                    run_ids.add(src["run_id"].strip())
                if isinstance(src.get("finding"), str) and src["finding"].strip():
                    fids.add(src["finding"].strip())
    return pt.PrivateTextContext(
        project_id=base_ctx.project_id,
        project_root=base_ctx.project_root,
        other_projects=dict(base_ctx.other_projects),
        store_root=base_ctx.store_root,
        extra_store_roots=list(base_ctx.extra_store_roots),
        login_name=base_ctx.login_name,
        git_user_name=base_ctx.git_user_name,
        git_user_email=base_ctx.git_user_email,
        hostnames=list(base_ctx.hostnames),
        run_ids=run_ids,
        sighting_finding_ids=fids,
        epic_features=set(base_ctx.epic_features),
    )


def render_item(
    project_id: str,
    item: Mapping[str, Any],
    ctx: pt.PrivateTextContext | None,
    warnings: list[dict[str, Any]],
) -> list[str]:
    """Render one item as a list entry, and tell about every private text that was replaced."""
    lines: list[str] = []
    num = int(item.get("number") or 0)
    name = bl.item_name(project_id, num)
    uid = str(item.get("uid") or "")
    box = "x" if item.get("state") == "fixed" else " "
    item_ctx = _item_context(item, ctx)

    title_found: list[dict[str, str]] = []
    title_md = _render_title(str(item.get("title") or ""), item_ctx, title_found)
    if title_found:
        warnings.append({"item": name, "field": "title", "found": title_found})

    place_found: list[dict[str, str]] = []
    place_md = _format_place(item.get("place"), item_ctx, place_found)
    if place_found:
        warnings.append({"item": name, "field": "place", "found": place_found})

    desc_found: list[dict[str, str]] = []
    desc_lines, desc_fence = _render_multiline_field(str(item.get("description") or ""), item_ctx, desc_found)
    if desc_found:
        warnings.append({"item": name, "field": "description", "found": desc_found})

    cons_found: list[dict[str, str]] = []
    cons_lines, cons_fence = _render_multiline_field(str(item.get("consequence") or ""), item_ctx, cons_found)
    if cons_found:
        warnings.append({"item": name, "field": "consequence", "found": cons_found})

    lines.append(f"- [{box}] **{name}: {title_md}**")
    lines.append(f"  <!-- cfab-item {uid} -->")
    lines.append(f"  - Type: {item.get('type')}. State: {_format_state(item)}.")
    lines.append(f"  - Place: {place_md}")
    if desc_fence:
        lines.append("  - Problem:")
        for extra in desc_lines:
            lines.append(f"    {extra}" if extra else "")
    else:
        lines.append(f"  - Problem: {desc_lines[0]}")
        for extra in desc_lines[1:]:
            lines.append(f"    {extra}" if extra else "")
    if cons_fence:
        lines.append("  - If it is not fixed:")
        for extra in cons_lines:
            lines.append(f"    {extra}" if extra else "")
    else:
        lines.append(f"  - If it is not fixed: {cons_lines[0]}")
        for extra in cons_lines[1:]:
            lines.append(f"    {extra}" if extra else "")
    lines.append("  - Note:")
    return lines


def render_backlog_markdown(
    *,
    project_id: str,
    project_name: str,
    items: list[Mapping[str, Any]],
    utc_date: str,
    head_commit: str | None,
    private_ctx: pt.PrivateTextContext | None = None,
) -> tuple[str, list[dict[str, Any]]]:
    """Render *items* into the UTF-8 Markdown document and return (markdown, warnings)."""
    warnings: list[dict[str, Any]] = []

    by_impact: dict[str, list[Mapping[str, Any]]] = {imp: [] for imp, _ in _GROUP_HEADINGS}
    for item in items:
        imp = str(item.get("impact") or "low")
        if imp in by_impact:
            by_impact[imp].append(item)
    for imp in by_impact:
        by_impact[imp].sort(key=lambda it: int(it.get("number") or 0))

    total = len(items)
    commit_text = f"commit `{head_commit[:12]}`" if head_commit else "commit not known"
    if total == 0:
        count_text = "0 items."
    else:
        breakdown = ", ".join(f"{len(by_impact[imp])} {imp}" for imp, _ in _GROUP_HEADINGS if by_impact[imp])
        noun = "item" if total == 1 else "items"
        count_text = f"{total} {noun}: {breakdown}."

    lines: list[str] = [
        f"<!-- cfab-backlog {FORMAT_VERSION} -->",
        f"# Backlog of {project_name}",
        "",
        f"Project `{project_id}`, {utc_date}, {commit_text}. {count_text}",
        "",
        (
            'Tick the box of an item when it is fixed, and write the commit or a remark behind "Note:". '
            "You can reorder, translate or delete items, but please leave the hidden comment of each item in its place. "
            "Problems that are not in the list can be added at the end, in the form shown there."
        ),
    ]

    for imp, heading in _GROUP_HEADINGS:
        group_items = by_impact[imp]
        if not group_items:
            continue
        lines.extend(["", f"## {heading}", ""])
        for idx, item in enumerate(group_items):
            if idx > 0:
                lines.append("")
            lines.extend(render_item(project_id, item, private_ctx, warnings))

    lines.extend([
        "",
        "## New problems",
        "",
        "Add each new problem below this example, in the same form:",
        "",
        "```markdown",
        "- [ ] **A short title**",
        "  - Type: bug, fix or vulnerability. Impact: critical, high, medium or low.",
        "  - Place: file, line, function",
        "  - Problem: What is wrong.",
        "  - If it is not fixed: What happens.",
        "  - Note:",
        "```",
    ])
    return "\n".join(lines) + "\n", warnings
