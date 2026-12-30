"""Requirement 3 tests: PC-5 likeness comparison, compared overrides, reopen/containment rules."""

from __future__ import annotations

from pathlib import Path

from tests.backlog_support import register_project_entry, seed_store


def _prob(
    title: str,
    *,
    path: str | None = None,
    line: int | None = None,
    symbol: str | None = None,
    check: str | None = None,
    evidence: list[dict] | None = None,
    run_id: str | None = "run-b",
    impact: str = "medium",
) -> dict:
    return {
        "title": title,
        "description": "",
        "impact": impact,
        "check": check,
        "place": {"path": path, "line": line, "symbol": symbol, "commit": None},
        "evidence": evidence or [],
        "run_id": run_id,
    }


def test_R3_T1_all_eleven_pc5_examples_match_documented_verdicts() -> None:
    from cfab_cli.engine import likeness as lk

    item4 = _prob(
        'lint: core-service/.eslintrc.json: ESLint couldn\'t find the plugin "eslint-plugin-acme"',
        path="core-service/.eslintrc.json",
        check="lint",
        run_id="run-a",
    )
    item9 = _prob(
        "readRows stops at the first empty line, so every later row is lost",
        path="src/import.py",
        line=42,
        symbol="readRows",
        run_id="run-a",
    )

    cases = [
        # 1
        (_prob('lint: core-service: eslint crash (ESLint couldn\'t find the plugin "eslint-plugin-acme")', evidence=[{"ref": "core-service/.eslintrc.json:3", "note": "x"}]), item4, "same"),
        # 2
        (_prob("lint: core-service, user-service: the same eslint-plugin-acme crash. Same at base.", evidence=[{"ref": "core-service/.eslintrc.json:3", "note": "x"}]), item4, "same"),
        # 3
        (_prob('lint: user-service/.eslintrc.json: ESLint couldn\'t find the plugin "eslint-plugin-acme"', path="user-service/.eslintrc.json"), item4, "maybe"),
        # 4
        (_prob("lint: core-service/.eslintrc.json: Definition for rule 'acme/no-raw-sql' was not found", path="core-service/.eslintrc.json"), item4, "maybe"),
        # 5
        (_prob('lint: core-service/.eslintrc.json: ESLint stops: Definition for rule "acme/no-raw-sql" was not found', path="core-service/.eslintrc.json"), item4, "maybe"),
        # 6
        (_prob("unit_tests: core-service/tests/orders.test.js: 3 tests fail", path="core-service/tests/orders.test.js"), item4, "no"),
        # 7
        (_prob("readRows drops each row after the first empty line", path="src/import.py"), item9, "same"),
        # 8
        (_prob("readRows stops reading when a row is too long", path="src/import.py"), item9, "maybe"),
        # 9
        (_prob("readRows opens the file without an encoding", path="src/import.py", symbol="readRows"), item9, "maybe"),
        # 10
        (_prob("writeReport never closes its handle", path="src/import.py", line=210, symbol="writeReport"), item9, "no"),
        # 11
        (_prob("readRows stops at the first empty line and loses each later row", path="src/export.py"), item9, "maybe"),
    ]

    for idx, (new_p, old_p, expected) in enumerate(cases, start=1):
        res = lk.compare_problems(new_p, old_p)
        assert res.verdict == expected, f"example {idx}: got {res}, expected {expected}"


def test_R3_T2_matrix_cells_match_on_both_sides_of_every_threshold() -> None:
    from cfab_cli.engine import likeness as lk

    # (a) same check, same file
    assert lk.compare_problems(
        _prob("unit_tests: R4-T1005 fails on timeout", path="tests/a.py"),
        _prob("unit_tests: R4-T1005 assertion mismatch", path="tests/a.py", run_id="run-a"),
    ).verdict == "same"
    assert lk.compare_problems(
        _prob("unit_tests: R4-T1005 fails on timeout", path="tests/a.py"),
        _prob("unit_tests: R4-T1006 fails on timeout", path="tests/a.py", run_id="run-a"),
    ).verdict == "no"
    assert lk.compare_problems(
        _prob("lint: broken `my_rule` crash", path="a.py"),
        _prob("lint: unexpected `my_rule` abort", path="a.py", run_id="run-a"),
    ).verdict == "same"
    # overlap 0.60 (3 of 5) -> same; overlap 0.59 (4 of 7 = 0.571 < 0.60) -> maybe
    assert lk.compare_problems(
        _prob("lint: alpha beta gamma delta epsilon", path="a.py"),
        _prob("lint: alpha beta gamma zeta theta", path="a.py", run_id="run-a"),
    ).verdict == "same"
    assert lk.compare_problems(
        _prob("lint: alpha beta gamma delta epsilon kappa lambda", path="a.py"),
        _prob("lint: alpha beta gamma delta zeta theta omega", path="a.py", run_id="run-a"),
    ).verdict == "maybe"

    # (b) same check, different files
    assert lk.compare_problems(
        _prob('lint: plugin "eslint-plugin-acme" missing', path="a.json"),
        _prob('lint: plugin "eslint-plugin-acme" missing', path="b.json", run_id="run-a"),
    ).verdict == "maybe"
    assert lk.compare_problems(
        _prob("type_check: TS2345 argument mismatch", path="a.ts"),
        _prob("type_check: TS2345 argument mismatch", path="b.ts", run_id="run-a"),
    ).verdict == "no"

    # (c) different checks, same file, identical text -> no
    assert lk.compare_problems(
        _prob("lint: plugin-alpha-beta breaks badly", path="a.py"),
        _prob("unit_tests: plugin-alpha-beta breaks badly", path="a.py", run_id="run-a"),
    ).verdict == "no"

    # (d) two findings, same file
    # 1 mark + overlap 0.50 (2/4) + 2 common words -> same
    assert lk.compare_problems(
        _prob("parseRow alpha beta gamma delta", path="a.py"),
        _prob("parseRow alpha beta zeta theta", path="a.py", run_id="run-a"),
    ).verdict == "same"
    # 1 mark + overlap 0.40 (2/5 < 0.50) -> maybe
    assert lk.compare_problems(
        _prob("parseRow alpha beta gamma delta epsilon", path="a.py"),
        _prob("parseRow alpha beta zeta theta kappa", path="a.py", run_id="run-a"),
    ).verdict == "maybe"
    # overlap 0.70 (7/10 or 4/5 = 0.80) + 4 common words -> same; 4/6 = 0.667 -> maybe
    assert lk.compare_problems(
        _prob("alpha beta gamma delta epsilon", path="a.py"),
        _prob("alpha beta gamma delta zeta", path="a.py", run_id="run-a"),
    ).verdict == "same"
    assert lk.compare_problems(
        _prob("alpha beta gamma delta epsilon kappa", path="a.py"),
        _prob("alpha beta gamma delta zeta theta", path="a.py", run_id="run-a"),
    ).verdict == "maybe"
    # 2 shared marks, 0 overlap -> maybe
    assert lk.compare_problems(
        _prob("parseRow loadChunk alpha", path="a.py"),
        _prob("parseRow loadChunk omega", path="a.py", run_id="run-a"),
    ).verdict == "maybe"
    # same symbol -> maybe
    assert lk.compare_problems(
        _prob("alpha beta", path="a.py", symbol="read_rows"),
        _prob("gamma delta", path="a.py", symbol="read_rows", run_id="run-a"),
    ).verdict == "maybe"
    # lines 10 apart -> maybe; 11 apart -> no
    assert lk.compare_problems(
        _prob("alpha beta", path="a.py", line=20),
        _prob("gamma delta", path="a.py", line=30, run_id="run-a"),
    ).verdict == "maybe"
    assert lk.compare_problems(
        _prob("alpha beta", path="a.py", line=20),
        _prob("gamma delta", path="a.py", line=31, run_id="run-a"),
    ).verdict == "no"

    # (e) two findings, different files
    # non-code mark + overlap 0.60 (3/5) + 3 common words -> maybe
    assert lk.compare_problems(
        _prob("parseRow alpha beta gamma delta epsilon", path="a.py"),
        _prob("parseRow alpha beta gamma zeta theta", path="b.py", run_id="run-a"),
    ).verdict == "maybe"
    # code-only mark + overlap 0.60 + 3 common words -> no
    assert lk.compare_problems(
        _prob("TS2345 alpha beta gamma delta epsilon", path="a.py"),
        _prob("TS2345 alpha beta gamma zeta theta", path="b.py", run_id="run-a"),
    ).verdict == "no"
    # overlap 0.80 (5/6 = 0.833) + 5 common words -> maybe; 5/7 = 0.714 < 0.80 -> no
    assert lk.compare_problems(
        _prob("alpha beta gamma delta epsilon kappa", path="a.py"),
        _prob("alpha beta gamma delta epsilon zeta", path="b.py", run_id="run-a"),
    ).verdict == "maybe"
    assert lk.compare_problems(
        _prob("alpha beta gamma delta epsilon kappa lambda", path="a.py"),
        _prob("alpha beta gamma delta epsilon zeta theta", path="b.py", run_id="run-a"),
    ).verdict == "no"

    # (f) one check failure and one finding
    assert lk.compare_problems(
        _prob("lint: parseRow fails badly", path="a.py"),
        _prob("parseRow drops records", path="a.py", run_id="run-a"),
    ).verdict == "maybe"
    assert lk.compare_problems(
        _prob("lint: alpha beta gamma delta", path="a.py"),
        _prob("alpha beta zeta theta", path="a.py", run_id="run-a"),
    ).verdict == "maybe"
    assert lk.compare_problems(
        _prob("lint: parseRow fails badly", path="a.py"),
        _prob("parseRow drops records", path="b.py", run_id="run-a"),
    ).verdict == "no"


def test_R3_T3_compared_overrides_same_as_and_caps_rejected_offered_at_maybe() -> None:
    from cfab_cli.engine import backlog as bl
    from cfab_cli.engine import likeness as lk

    item1 = bl.make_item(
        number=1, title="Completely unrelated title", item_type="bug", impact="medium",
        place={"path": "src/other.py", "line": 1, "symbol": None, "commit": None},
        sightings=[{"at": "2026-01-01T00:00:00Z", "source": {"kind": "run", "run_id": "run-a", "finding": "B-1"}, "how": "filed", "check": None, "title": "Completely unrelated title", "description": "", "impact": "medium", "place": {"path": "src/other.py", "line": 1, "symbol": None, "commit": None}, "evidence": []}],
    )
    item2 = bl.make_item(
        number=2, title="readRows stops at the first empty line, so every later row is lost", item_type="bug", impact="medium",
        place={"path": "src/import.py", "line": 5, "symbol": "readRows", "commit": None},
        sightings=[{"at": "2026-01-01T00:00:00Z", "source": {"kind": "run", "run_id": "run-a", "finding": "B-2"}, "how": "filed", "check": None, "title": "readRows stops at the first empty line, so every later row is lost", "description": "", "impact": "medium", "place": {"path": "src/import.py", "line": 5, "symbol": "readRows", "commit": None}, "evidence": []}],
    )
    items = {1: item1, 2: item2}

    prob = _prob("readRows drops each row after the first empty line", path="src/import.py", run_id="run-b")
    dec1 = lk.match_against_items(
        "inventory-service",
        prob,
        items,
        compared={"offered": ["inventory-service-1"], "same_as": "inventory-service-1", "by": "known checker 1"},
    )
    assert dec1.outcome == "same"
    assert dec1.target_number == 1
    assert dec1.how == "known"

    # Now rejected offered item 2 cannot become "same", only "maybe"
    dec2 = lk.match_against_items(
        "inventory-service",
        prob,
        items,
        compared={"offered": ["inventory-service-2"], "same_as": None, "by": "known checker 1"},
    )
    assert dec2.outcome == "maybe"
    assert dec2.target_number is None
    assert 2 in dec2.maybe_numbers


def test_R3_T5_fixed_and_dismissed_reopen_and_containment_rules() -> None:
    from cfab_cli.engine import backlog as bl

    sha = "a" * 40
    # Fixed item with fix_contained=True -> reopens
    it1 = bl.make_item(number=1, title="Bug", item_type="bug", impact="medium")
    bl.close_item(it1, commit=sha, feature=None, by="user", note="fixed")
    s1 = bl.empty_backlog_summary()
    bl.record_sighting_on_item("inventory-service", it1, _prob("Bug", impact="medium"), how="like", source={"kind": "run", "run_id": "run-b", "finding": "B-1"}, by="factory", now="2026-01-05T00:00:00Z", summary=s1, fix_contained=True)
    assert it1["state"] == "open"
    assert it1["history"][-1]["note"] == "found again"
    assert "inventory-service-1" in s1["seen_again"] and "inventory-service-1" in s1["reopened"]

    # Fixed item with fix_contained=False -> stays fixed
    it1b = bl.make_item(number=1, title="Bug", item_type="bug", impact="medium")
    bl.close_item(it1b, commit=sha, feature=None, by="user", note="fixed")
    s1b = bl.empty_backlog_summary()
    bl.record_sighting_on_item("inventory-service", it1b, _prob("Bug", impact="medium"), how="like", source={"kind": "run", "run_id": "run-b", "finding": "B-1"}, by="factory", now="2026-01-05T00:00:00Z", summary=s1b, fix_contained=False)
    assert it1b["state"] == "fixed"
    assert s1b["reopened"] == [] and "inventory-service-1" in s1b["seen_again"]

    # Fixed item with fix_contained=None (unknown) -> reopens
    it1c = bl.make_item(number=1, title="Bug", item_type="bug", impact="medium")
    bl.close_item(it1c, commit=sha, feature=None, by="user", note="fixed")
    s1c = bl.empty_backlog_summary()
    bl.record_sighting_on_item("inventory-service", it1c, _prob("Bug", impact="medium"), how="like", source={"kind": "run", "run_id": "run-b", "finding": "B-1"}, by="factory", now="2026-01-05T00:00:00Z", summary=s1c, fix_contained=None)
    assert it1c["state"] == "open"
    assert "inventory-service-1" in s1c["reopened"]

    # Dismissed item (medium) seen at low or medium -> stays dismissed
    for imp in ("low", "medium"):
        it2 = bl.make_item(number=2, title="Dismissed", item_type="bug", impact="medium")
        bl.dismiss_item(it2, reason="ok", by="user")
        s2 = bl.empty_backlog_summary()
        bl.record_sighting_on_item("inventory-service", it2, _prob("Dismissed", impact=imp), how="like", source={"kind": "run", "run_id": "run-b", "finding": "B-2"}, by="factory", now="2026-01-05T00:00:00Z", summary=s2)
        assert it2["state"] == "dismissed"
        assert "inventory-service-2" in s2["seen_again"] and "inventory-service-2" in s2["still_dismissed"]

    # Dismissed item (medium) seen at high -> reopens, records seen_higher, keeps impact "medium"
    it2h = bl.make_item(number=2, title="Dismissed", item_type="bug", impact="medium")
    bl.dismiss_item(it2h, reason="ok", by="user")
    s2h = bl.empty_backlog_summary()
    bl.record_sighting_on_item("inventory-service", it2h, _prob("Dismissed", impact="high"), how="like", source={"kind": "run", "run_id": "run-b", "finding": "B-2"}, by="factory", now="2026-01-05T00:00:00Z", summary=s2h)
    assert it2h["state"] == "open"
    assert it2h["impact"] == "medium"
    assert "inventory-service-2" in s2h["seen_again"]
    assert "inventory-service-2" in s2h["reopened"]
    assert {"item": "inventory-service-2", "impact": "high"} in s2h["seen_higher"]


def test_R3_T6_symmetry_and_extreme_titles() -> None:
    from cfab_cli.engine import likeness as lk

    samples = [
        _prob("", path="a.py"),
        _prob("the and is test fail error", path="a.py"),
        _prob("src/a/b.py", path="a.py"),
        _prob("TS2345", path="a.py"),
        _prob("eslint pytest mypy ruff vitest jest tsc npm", path="a.py"),
        _prob("word " * 600, path="a.py"),
    ]
    for i, a in enumerate(samples):
        for j, b in enumerate(samples):
            ra = lk.compare_problems(a, b)
            rb = lk.compare_problems(b, a)
            assert ra.verdict == rb.verdict, (i, j, ra, rb)
            assert abs(ra.overlap - rb.overlap) < 1e-9

    # Tool-name-only titles never count as marks or words and never falsely return "same"
    sig = lk.extract_signature(_prob("eslint pytest mypy", path="a.py"))
    assert sig.marks == frozenset()
    assert sig.words == frozenset()
    assert lk.compare_problems(_prob("eslint pytest mypy", path="a.py"), _prob("eslint pytest mypy", path="a.py", run_id="run-a")).verdict == "no"


def test_R3_T7_evidence_file_fallback_and_chained_renames() -> None:
    from cfab_cli.engine import likeness as lk

    old_p = _prob(
        "readRows stops at the first empty line, so every later row is lost",
        path=None,
        evidence=[{"ref": "src/old_v1.py:12", "note": "x"}],
        run_id="run-a",
    )
    new_p = _prob(
        "readRows drops each row after the first empty line",
        path=None,
        evidence=[{"ref": "src/new.py:12", "note": "y"}],
        run_id="run-b",
    )
    renames = {"src/old_v1.py": "src/old_v2.py", "src/old_v2.py": "src/new.py"}
    res = lk.compare_problems(new_p, old_p, old_renames=renames)
    assert res.verdict == "same"


def test_R3_T8_tie_breaking_joined_items_maybe_cap_and_sequential_filing() -> None:
    from cfab_cli.engine import backlog as bl
    from cfab_cli.engine import likeness as lk

    def mk(num: int, title: str, *, path: str = "src/a.py", merged_into: int | None = None, line: int | None = None) -> dict:
        return bl.make_item(
            number=num, title=title, item_type="bug", impact="medium", merged_into=merged_into,
            place={"path": path, "line": line, "symbol": None, "commit": None},
            sightings=[{"at": "2026-01-01T00:00:00Z", "source": {"kind": "run", "run_id": f"run-{num}", "finding": "B-1"}, "how": "filed", "check": None, "title": title, "description": "", "impact": "medium", "place": {"path": path, "line": line, "symbol": None, "commit": None}, "evidence": []}],
        )

    # Tie-breaking: item 1 has overlap 0.80, items 2 and 3 have overlap 1.00 -> item 2 wins (lowest number)
    items = {
        1: mk(1, "parseRow alpha beta gamma delta kappa"),
        2: mk(2, "parseRow alpha beta gamma delta epsilon"),
        3: mk(3, "parseRow alpha beta gamma delta epsilon"),
    }
    prob = _prob("parseRow alpha beta gamma delta epsilon", path="src/a.py", run_id="run-new")
    dec = lk.match_against_items("inventory-service", prob, items)
    assert dec.outcome == "same" and dec.target_number == 2

    # Joined item 4 merged into 1 -> attaches to standing item 1
    items_j = {
        1: mk(1, "completely different title", path="src/z.py"),
        4: mk(4, "parseRow alpha beta gamma delta epsilon", path="src/a.py", merged_into=1),
    }
    dec_j = lk.match_against_items("inventory-service", prob, items_j)
    assert dec_j.outcome == "same" and dec_j.target_number == 1

    # Maybe cap of 3 best-first among 5 maybe items
    items_m = {n: mk(n, f"parseRow unique{n} extra{n}", path="src/a.py", line=10 + (n - 5)) for n in range(5, 10)}
    prob_m = _prob("parseRow something else entirely", path="src/a.py", line=10, run_id="run-new")
    dec_m = lk.match_against_items("inventory-service", prob_m, items_m)
    assert dec_m.outcome == "maybe"
    assert len(dec_m.maybe_numbers) == 3

    # Sequential filing in one call: run A then run B into empty backlog -> 1 item with 2 sightings
    empty_items: dict[int, dict] = {}
    summary = bl.empty_backlog_summary()
    p_a = _prob("readRows stops at the first empty line, so every later row is lost", path="src/import.py", run_id="run-A")
    p_b = _prob("readRows drops each row after the first empty line", path="src/import.py", run_id="run-B")
    dec_a = lk.match_against_items("inventory-service", p_a, empty_items)
    assert dec_a.outcome == "no"
    it_new = bl.make_item(
        number=1, title=p_a["title"], item_type="bug", impact="medium", place=p_a["place"],
        sightings=[{"at": "2026-01-01T00:00:00Z", "source": {"kind": "run", "run_id": "run-A", "finding": "B-1"}, "how": "filed", "check": None, "title": p_a["title"], "description": "", "impact": "medium", "place": p_a["place"], "evidence": []}],
    )
    empty_items[1] = it_new
    dec_b = lk.match_against_items("inventory-service", p_b, empty_items)
    assert dec_b.outcome == "same" and dec_b.target_number == 1
    bl.record_sighting_on_item("inventory-service", empty_items[1], p_b, how="like", source={"kind": "run", "run_id": "run-B", "finding": "B-1"}, by="factory", now="2026-01-02T00:00:00Z", summary=summary)
    assert len(empty_items[1]["sightings"]) == 2


def test_R3_T9_compared_with_missing_offered_item_degrades_cleanly() -> None:
    from cfab_cli.engine import likeness as lk

    prob = _prob("Some brand new bug", path="src/a.py", run_id="run-b")
    dec = lk.match_against_items(
        "inventory-service",
        prob,
        {},
        compared={"offered": ["inventory-service-99"], "same_as": None, "by": "known checker 1"},
    )
    assert dec.outcome == "no"
    assert dec.target_number is None


def test_R3_T10_never_merges_same_run_findings_and_never_mutates_impact() -> None:
    from cfab_cli.engine import backlog as bl
    from cfab_cli.engine import likeness as lk

    run_id = "11111111-1111-4111-8111-111111111111"
    it1 = bl.make_item(
        number=1, title="readRows drops every row", item_type="bug", impact="medium",
        place={"path": "src/import.py", "line": 5, "symbol": "readRows", "commit": None},
        sightings=[{"at": "2026-01-01T00:00:00Z", "source": {"kind": "run", "run_id": run_id, "finding": "B-1"}, "how": "filed", "check": None, "title": "readRows drops every row", "description": "", "impact": "medium", "place": {"path": "src/import.py", "line": 5, "symbol": "readRows", "commit": None}, "evidence": []}],
    )
    items = {1: it1}

    # Same run -> not compared against item 1
    same_run_prob = _prob("readRows drops every row", path="src/import.py", line=5, symbol="readRows", run_id=run_id)
    dec_same_run = lk.match_against_items("inventory-service", same_run_prob, items)
    assert dec_same_run.outcome == "no"

    # Different run with critical impact -> matches item 1, does NOT overwrite stored impact "medium"
    other_run_prob = _prob("readRows drops every row", path="src/import.py", line=5, symbol="readRows", run_id="22222222-2222-4222-8222-222222222222", impact="critical")
    dec_other = lk.match_against_items("inventory-service", other_run_prob, items)
    assert dec_other.outcome == "same" and dec_other.target_number == 1
    summary = bl.empty_backlog_summary()
    bl.record_sighting_on_item("inventory-service", it1, other_run_prob, how="like", source={"kind": "run", "run_id": "22222222-2222-4222-8222-222222222222", "finding": "B-1"}, by="factory", now="2026-01-02T00:00:00Z", summary=summary)
    assert it1["impact"] == "medium"
    assert {"item": "inventory-service-1", "impact": "critical"} in summary["seen_higher"]
