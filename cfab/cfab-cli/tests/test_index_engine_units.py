"""Unit forming: the static partition of a plan and what is remaining, ready and done."""

from __future__ import annotations

import subprocess
import sys
import types
from pathlib import Path

import pytest

PACKAGE_ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def ie() -> types.SimpleNamespace:
    for name in list(sys.modules):
        if name.startswith("cfab_cli"):
            del sys.modules[name]
    from cfab_cli.index_engine import plan, units

    return types.SimpleNamespace(plan=plan, units=units)


def plan_of(ie, counts: dict[str, int]):
    """A plan whose directories hold the given number of files; a zero-file directory gets a deeper keeper."""
    entries = []
    for directory, n in counts.items():
        prefix = "" if directory == "." else directory + "/"
        entries += [("100644", f"{prefix}f{i:03d}") for i in range(n)]
    built = ie.plan.build_plan(entries, "c", [])
    missing = set(counts) - set(built.directories)
    assert not missing, f"fixture directories with no file below them: {missing}"
    return built


def by_id(units):
    return {u.id: u for u in units}


def fixture_40(ie, reverse: bool = False):
    entries = []
    for a in range(3):
        for b in range(4):
            for c in range(2):
                entries.append(("100644", f"t{a}/m{b}/l{c}/f.txt"))
            entries.append(("100644", f"t{a}/m{b}/g.txt"))
    for a in range(3):
        entries.append(("100644", f"t{a}/x.txt"))
    entries.append(("100644", "root.txt"))
    if reverse:
        entries.reverse()
    built = ie.plan.build_plan(entries, "c", [])
    assert len(built) == 40
    return built, entries


def large_plan(ie):
    entries = []
    for a in range(10):
        for b in range(9):
            for c in range(8):
                n = (a * 7 + b * 3 + c) % 9
                entries += [("100644", f"p{a}/q{b}/r{c}/f{i}") for i in range(n)]
                entries.append(("100644", f"p{a}/q{b}/r{c}/keep"))
            entries += [("100644", f"p{a}/q{b}/g{i}") for i in range((a + b) % 4)]
        entries += [("100644", f"p{a}/big{i}") for i in range(100 if a == 3 else 2)]
    built = ie.plan.build_plan(entries, "c", [])
    assert len(built) >= 800
    assert built.files_total >= 3000
    return built


def assert_properties(ie, built, units, max_dirs, max_files):
    members = [m for u in units for m in u.members]
    assert sorted(members) == sorted(built.directories)
    assert len(members) == len(set(members))
    for u in units:
        assert len(u.members) <= max_dirs
        files = sum(len(built.directories[m].files) for m in u.members)
        assert files == u.file_count
        if files > max_files:
            assert len(u.members) == 1
        parents = {ie.plan.parent_of(r) for r in u.roots}
        assert len(parents) <= 1
        assert u.id == sorted(u.roots)[0]


def test_R2_T1_one_directory_is_one_unit(ie):
    built = plan_of(ie, {".": 3})
    units = ie.units.form_units(built, 12, 80)
    assert len(units) == 1
    (u,) = units
    assert (u.id, list(u.roots), list(u.members)) == (".", ["."], ["."])


def test_R2_T2_small_subtree_is_one_unit_remaining_deepest_first(ie):
    built = plan_of(ie, {".": 1, "a": 1, "a/b": 1, "c": 1})
    units = ie.units.form_units(built, ie.units.DEFAULT_UNIT_MAX_DIRS, ie.units.DEFAULT_UNIT_MAX_FILES)
    assert [u.id for u in units] == ["."]
    assert ie.units.remaining(units[0], set()) == ["a/b", "a", "c", "."]


def test_R2_T3_max_dirs_one_gives_one_directory_per_unit(ie):
    built = plan_of(ie, {".": 1, "a": 1, "a/b": 1, "c": 1, "c/d": 1})
    units = ie.units.form_units(built, 1, 80)
    assert [u.id for u in units] == [".", "a", "a/b", "c", "c/d"]
    assert all(len(u.members) == 1 for u in units)


def r2_t4_plan(ie):
    return plan_of(ie, {".": 0, **{f"c{i:02d}": 1 for i in range(1, 16)}})


def test_R2_T4_parent_absorbs_up_to_max_dirs_and_bundles_the_rest(ie):
    units = by_id(ie.units.form_units(r2_t4_plan(ie), 12, 80))
    assert set(units["."].members) == {"."} | {f"c{i:02d}" for i in range(1, 12)}
    assert len(units["."].members) == 12
    assert list(units["c12"].roots) == ["c12", "c13", "c14", "c15"]
    assert sorted(units["c12"].members) == ["c12", "c13", "c14", "c15"]
    assert set(units) == {".", "c12"}


def test_R2_T5_neighbouring_bundles_could_not_have_been_one(ie):
    counts = {".": 1}
    for top in "abcde":
        counts[top] = 1
        for i in range(4):
            counts[f"{top}/s{i}"] = 1
    units = by_id(ie.units.form_units(plan_of(ie, counts), 12, 80))
    assert len(units["."].members) == 11
    assert {m.split("/")[0] for m in units["."].members} == {".", "a", "b"}
    assert list(units["c"].roots) == ["c", "d"]
    assert len(units["c"].members) == 10
    assert list(units["e"].roots) == ["e"]
    assert len(units["e"].members) == 5
    assert len(units["c"].members) + len(units["e"].members) > 12


def test_R2_T6_large_child_set_aside_and_later_smaller_child_absorbed(ie):
    units = by_id(ie.units.form_units(plan_of(ie, {".": 0, "a": 70, "b": 30, "c": 5}), 12, 80))
    assert sorted(units["."].members) == [".", "a", "c"]
    assert units["."].file_count == 75
    assert list(units["b"].members) == ["b"]


def test_R2_T7_unit_stops_growing_at_max_files(ie):
    units = by_id(ie.units.form_units(plan_of(ie, {".": 10, "x": 50, "y": 25}), 12, 80))
    assert sorted(units["."].members) == [".", "x"]
    assert units["."].file_count == 60
    assert list(units["y"].members) == ["y"]


def test_R2_T8_group_of_exactly_max_files_is_absorbed(ie):
    units = ie.units.form_units(plan_of(ie, {".": 0, "a": 0, "a/b": 80}), 12, 80)
    assert len(units) == 1
    assert sorted(units[0].members) == [".", "a", "a/b"]
    assert units[0].file_count == 80


def test_R2_T9_directory_over_max_files_is_a_unit_by_itself(ie):
    units = ie.units.form_units(plan_of(ie, {".": 2, "huge": 120, "huge/inner": 3}), 12, 80)
    assert sorted(tuple(u.members) for u in units) == [(".",), ("huge",), ("huge/inner",)]


def test_R2_T10_empty_directory_counts_as_one_directory_and_zero_files(ie):
    leaves = [f"e{i:02d}" for i in range(1, 13)]
    # A git plan cannot hold a fileless leaf, so the plan is built by hand.
    zero = types.SimpleNamespace(directories={
        ".": ie.plan.PlanDir(".", (), tuple(leaves)),
        **{leaf: ie.plan.PlanDir(leaf, ("one",) if leaf == "e12" else (), ()) for leaf in leaves},
    })
    units = by_id(ie.units.form_units(zero, 12, 80))
    assert set(units["."].members) == {"."} | {f"e{i:02d}" for i in range(1, 12)}
    assert units["."].file_count == 0
    assert list(units["e12"].members) == ["e12"]
    assert units["e12"].file_count == 1


def test_R2_T11_every_directory_in_exactly_one_unit(ie):
    built, _ = fixture_40(ie)
    units = ie.units.form_units(built, 12, 80)
    members = [m for u in units for m in u.members]
    assert sorted(members) == sorted(built.directories)
    assert len(members) == len(set(members))


def test_R2_T12_bundle_roots_are_siblings_and_ids_unique(ie):
    units = ie.units.form_units(r2_t4_plan(ie), 12, 80)
    bundle = by_id(units)["c12"]
    assert {ie.plan.parent_of(r) for r in bundle.roots} == {"."}
    for u in units:
        assert u.id == sorted(u.roots)[0]
    assert len({u.id for u in units}) == len(units)


def test_R2_T13_same_plan_and_limits_give_identical_result(ie):
    built, _ = fixture_40(ie)
    assert ie.units.form_units(built, 12, 80) == ie.units.form_units(built, 12, 80)


def test_R2_T14_entry_order_does_not_change_the_partition(ie):
    forward, _ = fixture_40(ie)
    backward, _ = fixture_40(ie, reverse=True)
    assert ie.units.form_units(forward, 12, 80) == ie.units.form_units(backward, 12, 80)


def test_R2_T15_remaining_is_deepest_first(ie):
    unit = ie.units.Unit(id=".", roots=(".",), members=(".", "a", "a/b", "a/b/c", "d"), file_count=0)
    assert ie.units.remaining(unit, set()) == ["a/b/c", "a/b", "a", "d", "."]


def r2_t16(ie):
    built = plan_of(ie, {".": 1, "a": 1})
    return built, ie.units.form_units(built, 1, 80)


def test_R2_T16_unit_waits_on_an_undocumented_child_outside_it(ie):
    built, units = r2_t16(ie)
    assert [u.id for u in ie.units.ready_units(units, built, set())] == ["a"]
    assert [u.id for u in ie.units.ready_units(units, built, {"a"})] == ["."]


def test_R2_T17_done_unit_is_neither_ready_nor_returned(ie):
    built, units = r2_t16(ie)
    unit_a = by_id(units)["a"]
    assert ie.units.is_done(unit_a, {"a"}) is True
    assert ie.units.is_ready(unit_a, built, {"a"}) is False
    assert unit_a not in ie.units.ready_units(units, built, {"a"})


def test_R2_T18_child_nodes_list_documented_child_outside_the_unit(ie):
    built = plan_of(ie, {".": 1, "a": 1, "b": 1})
    unit = ie.units.Unit(id=".", roots=(".",), members=(".", "a"), file_count=2)
    assert ie.units.child_nodes(unit, built, {"b"}) == ["b"]


def test_R2_T19_child_nodes_list_documented_child_inside_the_unit(ie):
    built = plan_of(ie, {"a": 1, "a/x": 1})
    unit = ie.units.Unit(id="a", roots=("a",), members=("a", "a/x"), file_count=2)
    assert ie.units.child_nodes(unit, built, {"a/x"}) == ["a/x"]
    assert ie.units.remaining(unit, {"a/x"}) == ["a"]


def test_R2_T20_undocumented_child_is_not_a_child_node(ie):
    built = plan_of(ie, {"a": 1, "a/x": 1, "a/y": 1})
    unit = ie.units.Unit(id="a", roots=("a",), members=("a", "a/x", "a/y"), file_count=3)
    assert ie.units.child_nodes(unit, built, set()) == []


def simulate(ie, built, units, batch: int, check_order: bool = True):
    documented: set[str] = set()
    rounds = 0
    while len(documented) < len(built.directories):
        ready = ie.units.ready_units(units, built, documented)
        assert ready, "a directory is undocumented but no unit is ready"
        for unit in ready[:batch]:
            for directory in ie.units.remaining(unit, documented):
                if check_order:
                    assert all(c in documented for c in built.directories[directory].children)
                documented.add(directory)
        rounds += 1
        assert rounds < 10_000
    return documented


def test_R2_T21_ready_units_share_nothing_and_wait_on_nothing_of_each_other(ie):
    built, _ = fixture_40(ie)
    units = ie.units.form_units(built, 3, 80)
    documented: set[str] = set()
    for _ in range(3):
        for unit in ie.units.ready_units(units, built, documented)[:2]:
            documented.update(ie.units.remaining(unit, documented))
    ready = ie.units.ready_units(units, built, documented)
    assert len(ready) >= 2
    for one in ready:
        for other in ready:
            if one is other:
                continue
            assert not set(one.members) & set(other.members)
            for member in one.members:
                for child in built.directories[member].children:
                    assert not (child in other.members and child not in documented)


def test_R2_T22_while_anything_is_undocumented_a_unit_is_ready(ie):
    built, _ = fixture_40(ie)
    units = ie.units.form_units(built, 12, 80)
    assert simulate(ie, built, units, batch=1) == set(built.directories)


def test_R2_T23_chain_of_300_forms_without_recursion_error(ie):
    entries = [("100644", "/".join(f"d{i}" for i in range(1, depth + 1)) + "/f") for depth in range(1, 301)]
    built = ie.plan.build_plan(entries, "c", [])
    assert len(built) == 301
    units = ie.units.form_units(built, 12, 80)
    members = [m for u in units for m in u.members]
    assert sorted(members) == sorted(built.directories)
    assert all(len(u.members) <= 12 for u in units)


@pytest.mark.parametrize("limits", [(12, 80), (1, 80), (30, 80)])
def test_R2_T24_large_plan_keeps_every_property(ie, limits):
    built = large_plan(ie)
    units = ie.units.form_units(built, *limits)
    assert_properties(ie, built, units, *limits)


def test_R2_T25_four_at_a_time_documents_the_large_plan_bottom_up(ie):
    built = large_plan(ie)
    units = ie.units.form_units(built, 12, 80)
    assert simulate(ie, built, units, batch=4) == set(built.directories)


def test_R2_T26_default_limits(ie):
    assert ie.units.DEFAULT_UNIT_MAX_DIRS == 12
    assert ie.units.DEFAULT_UNIT_MAX_FILES == 80


def test_R2_T27_units_module_imports_nothing_heavy():
    code = (
        "import sys\n"
        "import cfab_cli.index_engine.units\n"
        "print(','.join(m for m in ('click', 'cfab_cli.engine', 'cfab_cli.search') if m in sys.modules))\n"
    )
    completed = subprocess.run(
        [sys.executable, "-c", code], cwd=str(PACKAGE_ROOT), capture_output=True, text=True, check=True
    )
    assert completed.stdout.strip() == ""
