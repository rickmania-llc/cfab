"""Requirement 12 tests: PC-9 Markdown format, escaping, round-trip reader, filters, and security (R12-T1..T3, T5, T6, T9..T11)."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from tests.shop_support import Shop
from tests.backlog_support import init_git_repo, invoke, register_project_entry, seed_store

REPO_ROOT = Path(__file__).resolve().parents[3]

PC9_FIXTURE = (
    "<!-- cfab-backlog 1 -->\n"
    "# Backlog of Inventory Service\n"
    "\n"
    "Project `inventory-service`, 2026-01-15, commit `3f9c2ab14d07`. 2 items: 1 high, 1 medium.\n"
    "\n"
    "Tick the box of an item when it is fixed, and write the commit or a remark behind \"Note:\". "
    "You can reorder, translate or delete items, but please leave the hidden comment of each item in its place. "
    "Problems that are not in the list can be added at the end, in the form shown there.\n"
    "\n"
    "## High\n"
    "\n"
    "- [ ] **inventory-service-4: Every import fails when the folder is missing**\n"
    "  <!-- cfab-item 0b8e6d1f7a2c4c39a5d4e8f1b2c3d4e5 -->\n"
    "  - Type: bug. State: open.\n"
    "  - Place: `src/import_rows.py`, line 12, `open_folder`, seen at `3f9c2ab14d07`\n"
    "  - Problem: The folder is opened before it is made.\n"
    "\n"
    "    A second start works, because the first one made it.\n"
    "  - If it is not fixed: The first import on a new machine always fails.\n"
    "  - Note:\n"
    "\n"
    "## Medium\n"
    "\n"
    "- [ ] **inventory-service-12: read\\_rows drops every row after an empty line**\n"
    "  <!-- cfab-item 7f3c9a52b1e84d0c9b6a2f1d8e4c7a90 -->\n"
    "  - Type: bug. State: planned.\n"
    "  - Place: `src/import_rows.py`, line 5, `read_rows`, seen at `3f9c2ab14d07`\n"
    "  - Problem: The loop ends at the first empty line instead of skipping it.\n"
    "  - If it is not fixed: An import with an empty line loses the rest of the file without a message.\n"
    "  - Note:\n"
    "\n"
    "## New problems\n"
    "\n"
    "Add each new problem below this example, in the same form:\n"
    "\n"
    "```markdown\n"
    "- [ ] **A short title**\n"
    "  - Type: bug, fix or vulnerability. Impact: critical, high, medium or low.\n"
    "  - Place: file, line, function\n"
    "  - Problem: What is wrong.\n"
    "  - If it is not fixed: What happens.\n"
    "  - Note:\n"
    "```\n"
)


def _parse_markdown_items(md: str) -> dict[str, tuple[bool, str]]:
    """Minimal round-trip reader: maps uid -> (checked, note_text)."""
    result: dict[str, tuple[bool, str]] = {}
    lines = md.splitlines()
    i = 0
    while i < len(lines):
        m_box = re.match(r"^- \[([ xX])\] ", lines[i])
        if m_box and i + 1 < len(lines):
            m_uid = re.match(r"^\s*<!-- cfab-item ([0-9a-f]{32}) -->\s*$", lines[i + 1])
            if m_uid:
                checked = m_box.group(1).lower() == "x"
                uid = m_uid.group(1)
                note = ""
                j = i + 2
                while j < len(lines) and not lines[j].startswith("- [") and not lines[j].startswith("## "):
                    m_note = re.match(r"^\s+- Note:(.*)$", lines[j])
                    if m_note:
                        note = m_note.group(1).strip()
                    j += 1
                result[uid] = (checked, note)
                i = j
                continue
        i += 1
    return result


def test_R12_T1_markdown_matches_pc9_fixture_byte_for_byte() -> None:
    from cfab_cli.engine.backlog_markdown import render_backlog_markdown

    head = "3f9c2ab14d07aaaaaaaaaaaaaaaaaaaaaaaaaaaa"
    items = [
        {
            "number": 4,
            "uid": "0b8e6d1f7a2c4c39a5d4e8f1b2c3d4e5",
            "title": "Every import fails when the folder is missing",
            "type": "bug",
            "type_sure": True,
            "impact": "high",
            "state": "open",
            "description": "The folder is opened before it is made.\n\nA second start works, because the first one made it.",
            "consequence": "The first import on a new machine always fails.",
            "place": {"path": "src/import_rows.py", "line": 12, "symbol": "open_folder", "commit": head},
            "sightings": [],
        },
        {
            "number": 12,
            "uid": "7f3c9a52b1e84d0c9b6a2f1d8e4c7a90",
            "title": "read_rows drops every row after an empty line",
            "type": "bug",
            "type_sure": True,
            "impact": "medium",
            "state": "planned",
            "description": "The loop ends at the first empty line instead of skipping it.",
            "consequence": "An import with an empty line loses the rest of the file without a message.",
            "place": {"path": "src/import_rows.py", "line": 5, "symbol": "read_rows", "commit": head},
            "sightings": [],
        },
    ]
    md, warnings = render_backlog_markdown(
        project_id="inventory-service",
        project_name="Inventory Service",
        items=items,
        utc_date="2026-01-15",
        head_commit=head,
    )
    assert warnings == []
    assert md.encode("utf-8") == PC9_FIXTURE.encode("utf-8")
    assert md.endswith("\n") and not md.endswith("\n\n")


def test_R12_T2_groups_sorting_states_missing_fields_and_empty_list(cfab_dir: Path, tmp_path: Path) -> None:
    from cfab_cli.engine import backlog as bl
    from cfab_cli.engine.transaction import Transaction

    seed_store(cfab_dir)
    repo = tmp_path / "inventory-service"
    sha = init_git_repo(repo)
    register_project_entry(cfab_dir, "inventory-service", repo)

    fix_sha = "abcdef1234567890abcdef1234567890abcdef12"
    bl.write_new_items(
        cfab_dir,
        "inventory-service",
        [
            {"title": "Fixed critical", "type": "bug", "impact": "critical", "place": {"path": "src/c.py", "line": 1, "symbol": None, "commit": sha}},
            {"title": "Dismissed high", "type": "bug", "impact": "high", "place": {"path": "src/h.py", "line": 2, "symbol": None, "commit": sha}},
            {"title": "Empty place medium", "type": "bug", "impact": "medium", "consequence": "", "place": {"path": None, "line": None, "symbol": None, "commit": None}},
            {"title": "Path only low", "type": "bug", "impact": "low", "place": {"path": "src/a.py", "line": None, "symbol": None, "commit": None}},
        ],
        by="factory",
    )
    loaded = bl.load_backlog(cfab_dir, "inventory-service")
    bl.close_item(loaded.items[1], commit=fix_sha, feature=None, by="user")
    bl.dismiss_item(loaded.items[2], reason="secret internal reason", by="user")
    with Transaction(cfab_dir, lock_files=[bl.backlog_meta_path(cfab_dir, "inventory-service")]) as txn:
        bl.stage_backlog_writes(txn, cfab_dir, "inventory-service", loaded.meta, {1: loaded.items[1], 2: loaded.items[2]})

    out = tmp_path / "out.md"
    code, env = invoke(cfab_dir, ["backlog", "markdown", "inventory-service", "--state", "all", "--out", str(out)])
    assert code == 0, env
    text = out.read_text(encoding="utf-8")

    # Group order: Critical < High < Medium < Low
    pos = [text.index(h) for h in ("## Critical", "## High", "## Medium", "## Low")]
    assert pos == sorted(pos)
    assert "- [x] **inventory-service-1: Fixed critical**" in text
    assert "State: fixed in abcdef123456." in text
    assert "- [ ] **inventory-service-2: Dismissed high**" in text
    assert "State: dismissed." in text
    assert "secret internal reason" not in text
    assert "Place: not known" in text
    assert "If it is not fixed: not described" in text
    assert "- Place: `src/a.py`\n" in text

    # Empty list (filter matching 0 items)
    empty_out = tmp_path / "empty.md"
    c2, e2 = invoke(cfab_dir, ["backlog", "markdown", "inventory-service", "--words", "nonexistentwordxyz", "--out", str(empty_out)])
    assert c2 == 0, e2
    etext = empty_out.read_text(encoding="utf-8")
    assert "0 items." in etext
    assert "## High" not in etext and "## Medium" not in etext
    assert "## New problems" in etext


def test_R12_T3_round_trip_reader_recovers_after_reorder_translate_delete_and_edit() -> None:
    from cfab_cli.engine.backlog_markdown import render_backlog_markdown

    u1 = "11111111111111111111111111111111"
    u2 = "22222222222222222222222222222222"
    u3 = "33333333333333333333333333333333"
    items = [
        {"number": 1, "uid": u1, "title": "First bug", "type": "bug", "type_sure": True, "impact": "high", "state": "open", "description": "d1", "consequence": "c1", "place": {"path": None, "line": None, "symbol": None, "commit": None}, "sightings": []},
        {"number": 2, "uid": u2, "title": "Second bug", "type": "bug", "type_sure": True, "impact": "high", "state": "open", "description": "d2", "consequence": "c2", "place": {"path": None, "line": None, "symbol": None, "commit": None}, "sightings": []},
        {"number": 3, "uid": u3, "title": "Third bug", "type": "bug", "type_sure": True, "impact": "high", "state": "open", "description": "d3", "consequence": "c3", "place": {"path": None, "line": None, "symbol": None, "commit": None}, "sightings": []},
    ]
    md, _ = render_backlog_markdown(
        project_id="inventory-service", project_name="Inventory Service",
        items=items, utc_date="2026-01-15", head_commit=None,
    )

    # Extract each item block, delete item 2, swap 3 & 1, translate 1, tick 3 + add note
    blocks = re.split(r"(?m)(?=^- \[ \] \*\*inventory-service-)", md)
    head_part = blocks[0]
    tail_split = blocks[3].split("\n## New problems", 1)
    b1, b3 = blocks[1], tail_split[0]
    tail = "\n## New problems" + tail_split[1]

    b1_edited = b1.replace("First bug", "Premier bogue")
    b3_edited = b3.replace("- [ ] ", "- [x] ", 1).replace("  - Note:", "  - Note: Fixed in deadbeef")
    edited = head_part + b3_edited + "\n" + b1_edited + tail

    parsed = _parse_markdown_items(edited)
    assert u2 not in parsed
    assert parsed[u1] == (False, "")
    assert parsed[u3] == (True, "Fixed in deadbeef")


def test_R12_T5_vulnerabilities_and_unsure_type_excluded_counted_and_controlled(cfab_dir: Path, tmp_path: Path) -> None:
    from cfab_cli.engine import backlog as bl
    from cfab_cli.sessionlib import work

    seed_store(cfab_dir)
    repo = tmp_path / "inventory-service"
    init_git_repo(repo)
    register_project_entry(cfab_dir, "inventory-service", repo)

    specs = (
        [{"title": f"Sure bug {i}", "type": "bug", "type_sure": True, "impact": "medium"} for i in range(2)]
        + [{"title": f"Sure vuln {i}", "type": "vulnerability", "type_sure": True, "impact": "high"} for i in range(5)]
        + [{"title": "Unsure bug", "type": "bug", "type_sure": False, "impact": "medium"}]
        + [{"title": "Unsure vuln", "type": "vulnerability", "type_sure": False, "impact": "high"}]
    )
    bl.write_new_items(cfab_dir, "inventory-service", specs, by="factory")

    out_a = tmp_path / "a.md"
    ca, ea = invoke(cfab_dir, ["backlog", "markdown", "inventory-service", "--out", str(out_a)])
    assert ca == 0, ea
    assert ea["data"]["items"] == 2
    assert ea["data"]["vulnerabilities_left_out"] == 5
    assert ea["data"]["unsure_type_left_out"] == 2

    out_b = tmp_path / "b.md"
    cb, eb = invoke(cfab_dir, ["backlog", "markdown", "inventory-service", "--type", "vulnerability", "--out", str(out_b)])
    assert cb == 0, eb
    assert eb["data"]["items"] == 5
    assert eb["data"]["vulnerabilities_left_out"] == 0
    assert eb["data"]["unsure_type_left_out"] == 1

    out_c = tmp_path / "c.md"
    cc, ec = invoke(cfab_dir, ["backlog", "markdown", "inventory-service", "--with-vulnerabilities", "--out", str(out_c)])
    assert cc == 0, ec
    assert ec["data"]["items"] == 9
    assert ec["data"]["vulnerabilities_left_out"] == 0
    assert ec["data"]["unsure_type_left_out"] == 0

    assert "backlog markdown" in work.UNLINKED
    skill = (REPO_ROOT / "cfab" / "deploy" / "claude-skills" / "cfab" / "SKILL.md").read_text(encoding="utf-8")
    assert "backlog markdown" in skill


def test_R12_T6_markdown_escaping_protects_structure_and_preserves_code_and_lists() -> None:
    from cfab_cli.engine.backlog_markdown import render_backlog_markdown

    desc = (
        "Chars: \\ * _ [ ] < > & `unmatched\n"
        "# heading\n"
        "+ plus\n"
        "= eq\n"
        "| pipe\n"
        "Ping @team on #12 !7 ~4 %2\n"
        "Injected <!-- cfab-item 11111111111111111111111111111111 -->\n"
        "- [ ] fake box\n"
        "1. first item\n"
        "Inline `foo_bar *baz*` stays raw.\n"
        "````\n"
        "```\n"
        "<!-- cfab-item 22222222222222222222222222222222 -->\n"
        "````\n"
        "```python\n"
        "unclosed_fence = 1"
    )
    item = {
        "number": 1,
        "uid": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
        "title": "Line one\nLine two",
        "type": "bug", "type_sure": True, "impact": "medium", "state": "open",
        "description": desc, "consequence": "ok",
        "place": {"path": None, "line": None, "symbol": None, "commit": None}, "sightings": [],
    }
    md, _ = render_backlog_markdown(
        project_id="inventory-service", project_name="Inventory Service",
        items=[item], utc_date="2026-01-15", head_commit=None,
    )
    assert "**inventory-service-1: Line one Line two**" in md
    assert r"\@team" in md and r"\#12" in md and r"\!7" in md and r"\~4" in md and r"\%2" in md
    assert r"\<!-- cfab-item 11111111111111111111111111111111" in md or r"\<-- " in md or "<!-- cfab-item 11111111111111111111111111111111 -->" not in md
    assert "- \\[ \\] fake box" in md
    assert "1. first item" in md
    assert "`foo_bar *baz*`" in md
    assert "    ````" in md
    # Unclosed python fence was automatically closed before `- If it is not fixed:`
    idx_py = md.index("```python")
    idx_cons = md.index("- If it is not fixed:")
    assert "    ```" in md[idx_py:idx_cons]


def test_R12_T9_markdown_refuses_existing_out_without_force_and_missing_parent(cfab_dir: Path, tmp_path: Path) -> None:
    seed_store(cfab_dir)
    repo = tmp_path / "inventory-service"
    init_git_repo(repo)
    register_project_entry(cfab_dir, "inventory-service", repo)

    existing = tmp_path / "existing.md"
    existing.write_text("keep me\n", encoding="utf-8")
    c1, e1 = invoke(cfab_dir, ["backlog", "markdown", "inventory-service", "--out", str(existing)])
    assert c1 == 1 and e1["error"]["code"] == "VALIDATION_ERROR"
    assert existing.read_text(encoding="utf-8") == "keep me\n"

    missing = tmp_path / "missing-dir" / "list.md"
    c2, e2 = invoke(cfab_dir, ["backlog", "markdown", "inventory-service", "--out", str(missing)])
    assert c2 == 1 and e2["error"]["code"] == "VALIDATION_ERROR"
    assert not missing.exists()


def test_R12_T10_markdown_refuses_out_inside_store_directly_or_via_symlink(cfab_dir: Path, tmp_path: Path) -> None:
    seed_store(cfab_dir)
    repo = tmp_path / "inventory-service"
    init_git_repo(repo)
    register_project_entry(cfab_dir, "inventory-service", repo)

    direct = cfab_dir / "list.md"
    c1, e1 = invoke(cfab_dir, ["backlog", "markdown", "inventory-service", "--out", str(direct)])
    assert c1 == 1 and e1["error"]["code"] == "VALIDATION_ERROR"
    assert not direct.exists()

    link_dir = tmp_path / "link-to-store"
    link_dir.symlink_to(cfab_dir / "planning")
    via_link = link_dir / "list.md"
    c2, e2 = invoke(cfab_dir, ["backlog", "markdown", "inventory-service", "--out", str(via_link)])
    assert c2 == 1 and e2["error"]["code"] == "VALIDATION_ERROR"
    assert not (cfab_dir / "planning" / "list.md").exists()


def test_R12_T11_markdown_never_leaks_excluded_counts_private_text_or_internal_metadata(
    cfab_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from cfab_cli.engine import backlog as bl
    from cfab_cli.engine.transaction import Transaction

    seed_store(cfab_dir)
    repo = tmp_path / "inventory-service"
    sha = init_git_repo(repo)
    register_project_entry(cfab_dir, "inventory-service", repo)
    assert invoke(cfab_dir, ["create-epic", "store-ops", "Store Ops", "--description", "d"])[0] == 0
    frd = tmp_path / "frd.md"
    frd.write_text("# Stock Alerts\n", encoding="utf-8")
    assert invoke(cfab_dir, ["create-feature", "store-ops", "stock-alerts", "Stock Alerts", "--frd-file", str(frd)])[0] == 0

    planted_login = "zarkonuser"
    planted_host = "zarkon-workstation"
    planted_run = "99999999-8888-4777-8666-555555555555"
    monkeypatch.setenv("USER", planted_login)
    monkeypatch.setattr("socket.gethostname", lambda: planted_host)

    specs = (
        [{"title": f"Secret vuln {i}", "type": "vulnerability", "type_sure": True, "impact": "high"} for i in range(5)]
        + [{"title": "Unsure item", "type": "bug", "type_sure": False, "impact": "medium"}]
        + [{
            "title": "Public bug",
            "type": "bug", "type_sure": True, "impact": "medium",
            "description": f"Found on {planted_host} by {planted_login} in /home/{planted_login}/work/x.py during {planted_run} for store-ops/stock-alerts",
            "consequence": "Breaks imports.",
            "place": {"path": "src/import_rows.py", "line": 3, "symbol": "read_rows", "commit": sha},
            "last_check": {"at": "2026-01-10T00:00:00Z", "commit": sha, "by": "cfab-review", "result": "still_there", "note": "checked locally", "evidence": [{"ref": "src/import_rows.py:3", "note": "secret-ev"}]},
            "sightings": [{"at": "2026-01-10T00:00:00Z", "source": {"kind": "run", "run_id": planted_run, "finding": "F-1"}, "how": "filed", "check": None, "title": "Sighting secret", "description": "Sighting body", "impact": "medium", "place": {"path": "src/import_rows.py", "line": 3, "symbol": None, "commit": sha}, "evidence": [{"ref": "src/import_rows.py:3", "note": "ev"}]}],
        }]
    )
    bl.write_new_items(cfab_dir, "inventory-service", specs, by="cfab-review")
    loaded = bl.load_backlog(cfab_dir, "inventory-service")
    bl.plan_item(loaded.items[7], "store-ops", "stock-alerts", by="cfab-review")
    with Transaction(cfab_dir, lock_files=[bl.backlog_meta_path(cfab_dir, "inventory-service")]) as txn:
        bl.stage_backlog_writes(txn, cfab_dir, "inventory-service", loaded.meta, {7: loaded.items[7]})

    out = tmp_path / "public.md"
    code, env = invoke(cfab_dir, ["backlog", "markdown", "inventory-service", "--out", str(out)])
    assert code == 0, env
    md = out.read_text(encoding="utf-8")
    body_before_example = md.split("## New problems", 1)[0]
    assert "vulnerabilit" not in body_before_example.lower()
    for forbidden in (
        "Secret vuln", "Unsure item", "left out", "omitted", "missing",
        planted_login, planted_host, planted_run, "store-ops/stock-alerts",
        "checked locally", "cfab-review", "Sighting secret", "secret-ev",
    ):
        assert forbidden.lower() not in md.lower(), f"leaked {forbidden!r} into markdown!"


@pytest.fixture
def shop(cfab_dir, tmp_path):
    store = Shop(cfab_dir, tmp_path)
    store.add_six()
    return store


def _markdown_of(shop, items: str, *extra: str) -> tuple[dict, str]:
    out = shop.tmp / "chosen.md"
    answer = shop.ok("backlog", "markdown", "shop-api", "--items", items, "--out", str(out), *extra)
    return answer, out.read_text("utf-8")


def _named_in(text: str) -> list[str]:
    return sorted(re.findall(r"^- \[[ x]\] \*\*(shop-api-\d+):", text, re.M))


def _refused_items(shop, *args: str, **want) -> None:
    out = shop.tmp / "chosen.md"
    shop.refused("backlog", "markdown", "shop-api", "--out", str(out), *args, **want)
    assert not out.exists()


def test_R9_T25_only_the_named_items(shop):
    _answer, text = _markdown_of(shop, "shop-api-1,shop-api-3")
    assert _named_in(text) == ["shop-api-1", "shop-api-3"] and "## New problems" in text


def test_R9_T26_items_with_a_filter(shop):
    for given in (["--impact", "high"], ["--state", "all"]):
        _refused_items(shop, "--items", "shop-api-1", *given, code="VALIDATION_ERROR")


def test_R9_T27_an_unknown_item(shop):
    _refused_items(shop, "--items", "shop-api-1,shop-api-99", reason="unknown_item")


def test_R9_T28_an_item_of_another_project(shop):
    shop.second_project()
    _refused_items(shop, "--items", "cart-web-1", reason="unknown_item")


def _seventh(shop, **fields) -> None:
    shop.add([{"title": "A key is in the page", "type": "bug", "impact": "high", **fields}])


def test_R9_T29_a_named_vulnerability(shop):
    _seventh(shop, type="vulnerability")
    answer, text = _markdown_of(shop, "shop-api-1,shop-api-7")
    assert _named_in(text) == ["shop-api-1"] and answer["vulnerabilities_left_out"] == 1


def test_R9_T30_a_named_item_of_an_unsure_type(shop):
    _seventh(shop)
    shop.edit_item(7, type_sure=False)
    answer, text = _markdown_of(shop, "shop-api-1,shop-api-7")
    assert _named_in(text) == ["shop-api-1"] and answer["unsure_type_left_out"] == 1


def test_R9_T31_a_vulnerability_on_request(shop):
    _seventh(shop, type="vulnerability")
    assert _named_in(_markdown_of(shop, "shop-api-7", "--with-vulnerabilities")[1]) == ["shop-api-7"]


def test_R9_T32_whatever_its_state(shop):
    shop.ok("backlog", "close", "shop-api-2", "--commit", shop.start)
    assert "- [x] **shop-api-2:" in _markdown_of(shop, "shop-api-2")[1]
