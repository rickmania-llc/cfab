"""Triage-phase regression + coverage tests.

Added during the factory Triage phase to resolve QC warnings:

* W1 — excluded / unknown verbs must emit the structured ``UNKNOWN_VERB``
  JSON envelope on stdout with exit code 3 (not Click's plain-text exit 2).
* W2 — the multi-file commit must be all-or-nothing: an in-commit
  ``os.replace`` failure must roll back so zero partial state is observable.
* W3 — raise change-set coverage by exercising the knowledge verb bodies
  (system / integration / candidate), their error paths, the create-rd /
  refine-rd cascade, and the io modules' error branches end-to-end.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest
from click.testing import CliRunner

from cfab_cli.cli import cli
from cfab_cli.engine.transaction import Transaction, TransactionError
from cfab_cli.io.json_ops import (
    JsonReadError,
    JsonWriteError,
    read_json,
    read_json_optional,
    write_json,
    update_json,
)
from cfab_cli.io.markdown_ops import (
    MarkdownReadError,
    MarkdownWriteError,
    read_markdown,
    read_markdown_optional,
    write_markdown,
)
from tests.conftest import make_epic, make_feature, read_json as read_json_helper, seed_projects


def _invoke(args, cfab_dir, input_text=None):
    runner = CliRunner()
    return runner.invoke(
        cli, args, input=input_text, obj={"human": False, "cfab_dir": cfab_dir}
    )


def _json_out(result):
    return json.loads(result.output)


# ===========================================================================
# W1 — structured unknown-verb contract (exit code 3, UNKNOWN_VERB envelope)
# ===========================================================================


class TestUnknownVerbContract:
    """Excluded / unknown verbs emit structured JSON with exit code 3 (W1)."""

    TOP_LEVEL_EXCLUDED = [
        # Note: 'search' is a registered command (search-absorption feature),
        # 'list'/'show'/'context'/'project' are registered read-views groups
        # (read-views feature), and 'run' is a registered gateway group (D1
        # execution-gateway-surface R5) — they are NOT excluded and must not
        # appear here. Mirrors tests/test_r7_scope_exclusions.py::EXCLUDED_VERB_NAMES.
        "transaction",
        "commit",
        "lock",
        "reconcile",
        "finalize",
        "reset",
        "remove",
    ]

    # Registered read-views/gateway groups: invoking them with no subcommand
    # yields Click's usage error (exit 2), NOT the UNKNOWN_VERB envelope (exit 3).
    REGISTERED_READ_GROUPS = ["list", "show", "context", "project", "run"]

    @pytest.mark.parametrize("verb", TOP_LEVEL_EXCLUDED)
    def test_top_level_excluded_verb_structured_error(self, verb, cfab_dir):
        result = _invoke([verb], cfab_dir)
        assert result.exit_code == 3, f"{verb}: expected exit 3, got {result.exit_code}"
        data = _json_out(result)
        assert data["ok"] is False
        assert data["error"]["code"] == "UNKNOWN_VERB"
        assert data["verb"] == verb

    @pytest.mark.parametrize("verb", REGISTERED_READ_GROUPS)
    def test_registered_read_group_is_not_unknown_verb(self, verb, cfab_dir):
        """`list`/`show`/`context`/`project`/`run` are registered gateway groups.

        Post read-views (and R5's `run` group), invoking the bare group name
        is a Click usage error (missing subcommand — exit 5 as of R7's usage-
        error hardening, previously exit 2) — explicitly NOT the UNKNOWN_VERB
        envelope (exit 3). This replaces the pre-read-views assertion that
        these tokens were excluded verbs. Mirrors test_r7_scope_exclusions.py.
        """
        result = _invoke([verb], cfab_dir)
        assert result.exit_code != 3, (
            f"{verb}: registered read-views group must not yield UNKNOWN_VERB exit 3"
        )

    def test_project_path_boundary(self, cfab_dir):
        """`project path` is a registered read-views command (R4), not an
        excluded verb.

        The source-code boundary (R5) is enforced by what the view *returns*
        (a {project_id, path, branch, exists} map, never source bytes), not by
        rejecting the verb. `project path` with a missing id is a Click usage
        error (exit 5 as of R7's usage-error hardening, previously exit 2),
        NOT the UNKNOWN_VERB envelope (exit 3).
        """
        result = _invoke(["project", "path"], cfab_dir)
        assert result.exit_code != 3, (
            "`project path` is registered (R4) and must not yield UNKNOWN_VERB exit 3"
        )

    @pytest.mark.parametrize(
        "sub", ["run", "remove"]
    )
    def test_index_excluded_subcommands(self, sub, cfab_dir):
        """index run|remove → structured error exit 3."""
        result = _invoke(["index", sub], cfab_dir)
        assert result.exit_code == 3
        data = _json_out(result)
        assert data["error"]["code"] == "UNKNOWN_VERB"
        assert data["verb"] == f"index {sub}"

    @pytest.mark.parametrize("sub", ["finalize", "reset"])
    def test_index_registered_subcommands(self, sub, cfab_dir):
        """A registered index sub-command with no argument is not an unknown verb."""
        result = _invoke(["index", sub], cfab_dir)
        assert result.exit_code != 3
        try:
            code = _json_out(result).get("error", {}).get("code")
        except ValueError:
            code = None
        assert code != "UNKNOWN_VERB"

    def test_arbitrary_unknown_verb(self, cfab_dir):
        result = _invoke(["totally-bogus-verb"], cfab_dir)
        assert result.exit_code == 3
        assert _json_out(result)["error"]["code"] == "UNKNOWN_VERB"

    def test_registered_verb_not_affected(self, cfab_dir):
        """A registered verb is dispatched normally (regression guard)."""
        result = _invoke(["create-epic", "my-epic", "My Epic"], cfab_dir)
        assert result.exit_code == 0
        data = _json_out(result)
        assert data["ok"] is True
        assert data["verb"] == "create-epic"


# ===========================================================================
# W2 — in-commit atomicity: rename-loop rollback yields zero partial state
# ===========================================================================


class TestInCommitAtomicity:
    """An os.replace failure mid-rename-loop rolls back (W2)."""

    def _patch_nth_replace_failure(self, monkeypatch, fail_on_nth):
        real_replace = os.replace
        state = {"n": 0}

        def flaky(src, dst, *a, **k):
            # Only count/fault the tmp→target renames (suffix ".tmp"), so the
            # backup moves (target→.bak) are allowed through.
            if str(src).endswith(".tmp"):
                state["n"] += 1
                if state["n"] == fail_on_nth:
                    raise OSError("injected rename failure")
            return real_replace(src, dst, *a, **k)

        monkeypatch.setattr(os, "replace", flaky)

    def test_second_rename_failure_rolls_back_existing_targets(
        self, tmp_path, monkeypatch
    ):
        """Two pre-existing targets; the 2nd rename fails → both restored."""
        cfab_dir = tmp_path / "cfab"
        f1 = tmp_path / "a.json"
        f2 = tmp_path / "b.json"
        f1.write_text('{"v": "old1"}\n', encoding="utf-8")
        f2.write_text('{"v": "old2"}\n', encoding="utf-8")

        self._patch_nth_replace_failure(monkeypatch, fail_on_nth=2)

        with pytest.raises(TransactionError):
            with Transaction(cfab_dir) as txn:
                txn.write_json(f1, {"v": "new1"})
                txn.write_json(f2, {"v": "new2"})

        assert json.loads(f1.read_text())["v"] == "old1", "f1 not rolled back"
        assert json.loads(f2.read_text())["v"] == "old2", "f2 not rolled back"

    def test_rollback_removes_newly_created_target(self, tmp_path, monkeypatch):
        """A target that did not exist before must be removed on rollback."""
        cfab_dir = tmp_path / "cfab"
        existing = tmp_path / "exists.json"
        fresh = tmp_path / "fresh.json"  # does NOT exist before
        existing.write_text('{"v": "old"}\n', encoding="utf-8")

        # Fail on the 2nd tmp→target rename (the fresh file).
        self._patch_nth_replace_failure(monkeypatch, fail_on_nth=2)

        with pytest.raises(TransactionError):
            with Transaction(cfab_dir) as txn:
                txn.write_json(existing, {"v": "new"})
                txn.write_json(fresh, {"v": "created"})

        assert json.loads(existing.read_text())["v"] == "old"
        assert not fresh.exists(), "newly-created target left behind after rollback"

    def test_no_tmp_or_bak_leftovers_after_failed_commit(
        self, tmp_path, monkeypatch
    ):
        """Failed commit leaves no .tmp or .bak sidecars."""
        cfab_dir = tmp_path / "cfab"
        f1 = tmp_path / "a.json"
        f2 = tmp_path / "b.json"
        f1.write_text('{"v": "old1"}\n', encoding="utf-8")
        f2.write_text('{"v": "old2"}\n', encoding="utf-8")

        self._patch_nth_replace_failure(monkeypatch, fail_on_nth=2)

        with pytest.raises(TransactionError):
            with Transaction(cfab_dir) as txn:
                txn.write_json(f1, {"v": "new1"})
                txn.write_json(f2, {"v": "new2"})

        leftovers = [
            p.name
            for p in tmp_path.iterdir()
            if p.name.endswith(".tmp") or p.name.endswith(".bak")
        ]
        assert leftovers == [], f"leftover sidecars: {leftovers}"

    def test_no_bak_leftovers_after_success(self, tmp_path):
        """A successful overwrite leaves no .bak sidecars."""
        cfab_dir = tmp_path / "cfab"
        target = tmp_path / "x.json"
        target.write_text('{"v": "old"}\n', encoding="utf-8")

        with Transaction(cfab_dir) as txn:
            txn.write_json(target, {"v": "new"})

        assert json.loads(target.read_text())["v"] == "new"
        baks = list(tmp_path.glob("*.bak"))
        assert baks == [], f"leftover .bak files: {baks}"

    def test_mixed_json_and_markdown_rollback(self, tmp_path, monkeypatch):
        """Rollback works across a mixed json+markdown staged set."""
        cfab_dir = tmp_path / "cfab"
        j = tmp_path / "data.json"
        m = tmp_path / "doc.md"
        j.write_text('{"v": "old"}\n', encoding="utf-8")
        m.write_text("# old\n", encoding="utf-8")

        # json writes are flushed first, then markdown; fail on the 2nd
        # tmp→target rename overall.
        self._patch_nth_replace_failure(monkeypatch, fail_on_nth=2)

        with pytest.raises(TransactionError):
            with Transaction(cfab_dir) as txn:
                txn.write_json(j, {"v": "new"})
                txn.write_markdown(m, "# new\n")

        assert json.loads(j.read_text())["v"] == "old"
        assert m.read_text() == "# old\n"


# ===========================================================================
# W3 — knowledge verb coverage: system add|refine|sync|delete (end-to-end)
# ===========================================================================


class TestSystemVerbs:
    def test_system_add_creates_file_and_systems_partition(self, cfab_dir):
        result = _invoke(
            ["system", "add", "projA", "auth", "--name", "Auth System", "--body-file", "-"],
            cfab_dir,
            input_text="# Auth\n",
        )
        assert result.exit_code == 0, result.output
        data = _json_out(result)
        assert data["ok"] is True
        sys_file = cfab_dir / "knowledge" / "projects" / "projA" / "systems" / "auth.md"
        index_file = cfab_dir / "knowledge" / "projects" / "projA" / "index.json"
        assert sys_file.read_text() == "# Auth\n"
        index = read_json_helper(index_file)
        assert any(s["slug"] == "auth" for s in index["systems"])

    def test_system_add_does_not_touch_files_partition(self, cfab_dir):
        """system add writes ONLY systems[]; pre-existing files[] untouched (D10/P6)."""
        index_file = cfab_dir / "knowledge" / "projects" / "projB" / "index.json"
        index_file.parent.mkdir(parents=True, exist_ok=True)
        write_json(index_file, {"files": [{"path": "x.py"}], "components": ["c"], "systems": []})

        result = _invoke(
            ["system", "add", "projB", "db", "--body-file", "-"],
            cfab_dir,
            input_text="# DB\n",
        )
        assert result.exit_code == 0, result.output
        index = read_json_helper(index_file)
        assert index["files"] == [{"path": "x.py"}], "files[] partition was clobbered"
        assert index["components"] == ["c"]
        assert any(s["slug"] == "db" for s in index["systems"])

    def test_system_refine_existing(self, cfab_dir):
        _invoke(
            ["system", "add", "projA", "auth", "--body-file", "-"],
            cfab_dir, input_text="# v1\n",
        )
        result = _invoke(
            ["system", "refine", "projA", "auth", "--body-file", "-"],
            cfab_dir, input_text="# v2\n",
        )
        assert result.exit_code == 0, result.output
        sys_file = cfab_dir / "knowledge" / "projects" / "projA" / "systems" / "auth.md"
        assert sys_file.read_text() == "# v2\n"

    def test_system_refine_missing_is_precondition_error(self, cfab_dir):
        result = _invoke(
            ["system", "refine", "projA", "nope", "--body-file", "-"],
            cfab_dir, input_text="# x\n",
        )
        assert result.exit_code == 1
        data = _json_out(result)
        assert data["error"]["code"] == "PRECONDITION_ERROR"

    def test_system_sync_updates_files_list(self, cfab_dir):
        _invoke(
            ["system", "add", "projA", "auth", "--body-file", "-"],
            cfab_dir, input_text="# v1\n",
        )
        result = _invoke(
            ["system", "sync", "projA", "auth", "--body-file", "-",
             "--files-json", '["auth/login.py", "auth/token.py"]'],
            cfab_dir, input_text="# synced\n",
        )
        assert result.exit_code == 0, result.output
        index_file = cfab_dir / "knowledge" / "projects" / "projA" / "index.json"
        index = read_json_helper(index_file)
        entry = next(s for s in index["systems"] if s["slug"] == "auth")
        assert entry["files"] == ["auth/login.py", "auth/token.py"]
        # R3/G12: synced_at is not part of the agent schema — assert agent fields instead
        assert "entry_points" in entry
        assert "indexed" in entry
        assert "description" in entry

    def test_system_sync_invalid_files_json(self, cfab_dir):
        _invoke(
            ["system", "add", "projA", "auth", "--body-file", "-"],
            cfab_dir, input_text="# v1\n",
        )
        result = _invoke(
            ["system", "sync", "projA", "auth", "--body-file", "-",
             "--files-json", "{not valid json"],
            cfab_dir, input_text="# x\n",
        )
        assert result.exit_code == 1
        assert _json_out(result)["error"]["code"] == "PRECONDITION_ERROR"

    def test_system_sync_missing_system(self, cfab_dir):
        result = _invoke(
            ["system", "sync", "projA", "ghost", "--body-file", "-",
             "--files-json", "[]"],
            cfab_dir, input_text="# x\n",
        )
        assert result.exit_code == 1
        assert _json_out(result)["error"]["code"] == "PRECONDITION_ERROR"

    def test_system_delete_removes_file_and_entry(self, cfab_dir):
        _invoke(
            ["system", "add", "projA", "auth", "--body-file", "-"],
            cfab_dir, input_text="# v1\n",
        )
        result = _invoke(["system", "delete", "projA", "auth"], cfab_dir)
        assert result.exit_code == 0, result.output
        sys_file = cfab_dir / "knowledge" / "projects" / "projA" / "systems" / "auth.md"
        index_file = cfab_dir / "knowledge" / "projects" / "projA" / "index.json"
        assert not sys_file.exists()
        index = read_json_helper(index_file)
        assert all(s["slug"] != "auth" for s in index["systems"])

    def test_system_delete_missing(self, cfab_dir):
        result = _invoke(["system", "delete", "projA", "ghost"], cfab_dir)
        assert result.exit_code == 1
        assert _json_out(result)["error"]["code"] == "PRECONDITION_ERROR"

    def test_system_add_body_file_not_found(self, cfab_dir):
        result = _invoke(
            ["system", "add", "projA", "auth", "--body-file", "/no/such/file.md"],
            cfab_dir,
        )
        # A missing body-file is a precondition failure → non-zero exit and
        # nothing written to the store.
        assert result.exit_code != 0
        assert not (cfab_dir / "knowledge" / "projects" / "projA" / "systems" / "auth.md").exists()


# ===========================================================================
# W3 — integration add|refine|delete (end-to-end)
# ===========================================================================


class TestIntegrationVerbs:
    def test_integration_add(self, cfab_dir):
        seed_projects(cfab_dir, ["proj-a", "proj-b"])
        result = _invoke(
            ["integration", "add", "auth-billing", "--name", "Auth↔Billing",
             "--projects", "proj-a,proj-b", "--type", "rest_api", "--status", "active",
             "--body-file", "-"],
            cfab_dir, input_text="# Integration\n",
        )
        assert result.exit_code == 0, result.output
        integ_file = cfab_dir / "knowledge" / "integrations" / "auth-billing.md"
        index_file = cfab_dir / "knowledge" / "integrations" / "index.json"
        assert integ_file.read_text() == "# Integration\n"
        index = read_json_helper(index_file)
        # R4/G14: entries now keyed by 'id' (not 'slug')
        assert any(i["id"] == "auth-billing" for i in index["integrations"])

    def test_integration_add_appends_to_global_index(self, cfab_dir):
        seed_projects(cfab_dir, ["proj-a", "proj-b"])
        _invoke(["integration", "add", "a-b", "--projects", "proj-a,proj-b",
                 "--type", "rest_api", "--status", "active", "--body-file", "-"],
                cfab_dir, input_text="# a-b\n")
        _invoke(["integration", "add", "c-d", "--projects", "proj-a,proj-b",
                 "--type", "rest_api", "--status", "active", "--body-file", "-"],
                cfab_dir, input_text="# c-d\n")
        index_file = cfab_dir / "knowledge" / "integrations" / "index.json"
        index = read_json_helper(index_file)
        # R4/G14: entries now keyed by 'id'
        ids = {i["id"] for i in index["integrations"]}
        assert {"a-b", "c-d"} <= ids

    def test_integration_refine(self, cfab_dir):
        seed_projects(cfab_dir, ["proj-a", "proj-b"])
        _invoke(["integration", "add", "a-b", "--projects", "proj-a,proj-b",
                 "--type", "rest_api", "--status", "active", "--body-file", "-"],
                cfab_dir, input_text="# v1\n")
        result = _invoke(["integration", "refine", "a-b", "--body-file", "-"], cfab_dir, input_text="# v2\n")
        assert result.exit_code == 0, result.output
        integ_file = cfab_dir / "knowledge" / "integrations" / "a-b.md"
        assert integ_file.read_text() == "# v2\n"

    def test_integration_refine_missing(self, cfab_dir):
        result = _invoke(["integration", "refine", "ghost", "--body-file", "-"], cfab_dir, input_text="# x\n")
        assert result.exit_code == 1
        assert _json_out(result)["error"]["code"] == "PRECONDITION_ERROR"

    def test_integration_delete(self, cfab_dir):
        seed_projects(cfab_dir, ["proj-a", "proj-b"])
        _invoke(["integration", "add", "a-b", "--projects", "proj-a,proj-b",
                 "--type", "rest_api", "--status", "active", "--body-file", "-"],
                cfab_dir, input_text="# v1\n")
        result = _invoke(["integration", "delete", "a-b"], cfab_dir)
        assert result.exit_code == 0, result.output
        integ_file = cfab_dir / "knowledge" / "integrations" / "a-b.md"
        index_file = cfab_dir / "knowledge" / "integrations" / "index.json"
        assert not integ_file.exists()
        index = read_json_helper(index_file)
        # R4/G14: entries are id-keyed; R5/G15: delete now filters on id
        assert all(i["id"] != "a-b" for i in index["integrations"])

    def test_integration_delete_missing(self, cfab_dir):
        result = _invoke(["integration", "delete", "ghost"], cfab_dir)
        assert result.exit_code == 1
        assert _json_out(result)["error"]["code"] == "PRECONDITION_ERROR"

    def test_integration_add_body_file_not_found(self, cfab_dir):
        result = _invoke(
            ["integration", "add", "a-b", "--body-file", "/no/such.md"], cfab_dir
        )
        assert result.exit_code != 0
        assert not (cfab_dir / "knowledge" / "integrations" / "a-b.md").exists()


# ===========================================================================
# W3 — candidate explore|remove (end-to-end, incl. CANDIDATES.json shapes)
# ===========================================================================


class TestCandidateVerbs:
    def test_candidate_explore_overwrites(self, cfab_dir):
        # R6/G16: path is now …/systems/CANDIDATES.json
        body = json.dumps({"candidates": [{"slug": "x", "name": "X"}]})
        result = _invoke(["candidate", "explore", "projA", "--candidates-file", "-"], cfab_dir, input_text=body)
        assert result.exit_code == 0, result.output
        path = cfab_dir / "knowledge" / "projects" / "projA" / "systems" / "CANDIDATES.json"
        data = read_json_helper(path)
        assert data["candidates"][0]["slug"] == "x"

    def test_candidate_explore_is_destructive(self, cfab_dir):
        # R6/G16: path is now …/systems/CANDIDATES.json
        first = json.dumps({"candidates": [{"slug": "old"}]})
        _invoke(["candidate", "explore", "projA", "--candidates-file", "-"], cfab_dir, input_text=first)
        second = json.dumps({"candidates": [{"slug": "new"}]})
        _invoke(["candidate", "explore", "projA", "--candidates-file", "-"], cfab_dir, input_text=second)
        path = cfab_dir / "knowledge" / "projects" / "projA" / "systems" / "CANDIDATES.json"
        data = read_json_helper(path)
        slugs = {c["slug"] for c in data["candidates"]}
        assert slugs == {"new"}, "explore must destructively overwrite [+P8]"

    def test_candidate_explore_invalid_json(self, cfab_dir):
        result = _invoke(["candidate", "explore", "projA", "--candidates-file", "-"], cfab_dir, input_text="{bad json")
        assert result.exit_code == 1
        assert _json_out(result)["error"]["code"] == "PRECONDITION_ERROR"

    def test_candidate_explore_file_not_found(self, cfab_dir):
        result = _invoke(["candidate", "explore", "projA", "--candidates-file", "/no/such.json"], cfab_dir)
        assert result.exit_code != 0
        # R6/G16: correct path is now …/systems/CANDIDATES.json
        assert not (cfab_dir / "knowledge" / "projects" / "projA" / "systems" / "CANDIDATES.json").exists()

    def test_candidate_remove(self, cfab_dir):
        # R6/G16: path is now …/systems/CANDIDATES.json
        body = json.dumps({"candidates": [{"slug": "a"}, {"slug": "b"}]})
        _invoke(["candidate", "explore", "projA", "--candidates-file", "-"], cfab_dir, input_text=body)
        result = _invoke(["candidate", "remove", "projA", "a"], cfab_dir)
        assert result.exit_code == 0, result.output
        path = cfab_dir / "knowledge" / "projects" / "projA" / "systems" / "CANDIDATES.json"
        data = read_json_helper(path)
        slugs = {c["slug"] for c in data["candidates"]}
        assert slugs == {"b"}

    def test_candidate_remove_missing_file(self, cfab_dir):
        result = _invoke(["candidate", "remove", "projA", "x"], cfab_dir)
        assert result.exit_code == 1
        assert _json_out(result)["error"]["code"] == "PRECONDITION_ERROR"

    def test_candidate_remove_slug_not_found(self, cfab_dir):
        body = json.dumps({"candidates": [{"slug": "a"}]})
        _invoke(["candidate", "explore", "projA", "--candidates-file", "-"], cfab_dir, input_text=body)
        result = _invoke(["candidate", "remove", "projA", "ghost"], cfab_dir)
        assert result.exit_code == 1
        assert _json_out(result)["error"]["code"] == "PRECONDITION_ERROR"

    def test_candidate_remove_top_level_list_shape_is_error(self, cfab_dir):
        """`candidate remove` on a top-level-list CANDIDATES.json returns a
        structured error (it expects the ``{"candidates": [...]}`` shape).

        NOTE: this documents existing behaviour observed during Triage — the
        ``remove`` body does ``candidates_data.get("candidates", ...)`` which
        does not handle a top-level JSON list.  It is out of scope for the
        three QC warnings (W1/W2/W3) and is flagged for human judgement in the
        triage report (see I5), not fixed here.

        R6/G16: path is now …/systems/CANDIDATES.json.
        """
        body = json.dumps([{"slug": "a"}, {"slug": "b"}])
        _invoke(["candidate", "explore", "projA", "--candidates-file", "-"], cfab_dir, input_text=body)
        result = _invoke(["candidate", "remove", "projA", "a"], cfab_dir)
        assert result.exit_code != 0
        data = _json_out(result)
        assert data["ok"] is False
        # the store must remain the destructively-written top-level list
        # R6/G16: correct path is now …/systems/CANDIDATES.json
        path = cfab_dir / "knowledge" / "projects" / "projA" / "systems" / "CANDIDATES.json"
        stored = read_json_helper(path)
        assert {c["slug"] for c in stored} == {"a", "b"}

    def test_candidate_module_has_no_reindex_hook(self):
        """CANDIDATES.json is not searchable; no reindex seam [+P8]."""
        import cfab_cli.verbs.knowledge.candidate as candidate_mod
        assert not hasattr(candidate_mod, "_hook_reindex")


# ===========================================================================
# W3 — create-rd / refine-rd cascade through the CLI
# ===========================================================================


class TestRdCascade:
    def _ready_feature(self, cfab_dir):
        make_epic(cfab_dir, "ep")
        make_feature(cfab_dir, "ep", "feat", status="ready")

    def test_create_rd_marks_feature_rds_complete(self, cfab_dir):
        self._ready_feature(cfab_dir)
        result = _invoke(
            ["create-rd", "ep", "feat", "1-backend", "RD One", "--scope", "backend", "--body-file", "-"],
            cfab_dir, input_text="# RD One\n",
        )
        assert result.exit_code == 0, result.output
        feat = read_json_helper(
            cfab_dir / "planning" / "epics" / "ep" / "features" / "feat" / "feature.json"
        )
        assert feat["status"] == "rds_complete"
        assert any(r["slug"] == "1-backend" for r in feat["rds"])

    def test_create_rd_rejected_when_feature_not_ready(self, cfab_dir):
        make_epic(cfab_dir, "ep")
        make_feature(cfab_dir, "ep", "feat", status="defined")
        feat_path = cfab_dir / "planning" / "epics" / "ep" / "features" / "feat" / "feature.json"
        before = feat_path.read_text(encoding="utf-8")
        result = _invoke(
            ["create-rd", "ep", "feat", "1-backend", "RD", "--scope", "backend", "--body-file", "-"],
            cfab_dir, input_text="# RD\n",
        )
        assert result.exit_code != 0
        assert feat_path.read_text(encoding="utf-8") == before, "store mutated on rejection"

    def test_refine_rd_preserves_status(self, cfab_dir):
        self._ready_feature(cfab_dir)
        _invoke(
            ["create-rd", "ep", "feat", "1-backend", "RD One", "--scope", "backend", "--body-file", "-"],
            cfab_dir, input_text="# RD One\n",
        )
        result = _invoke(
            ["refine-rd", "ep", "feat", "1-backend", "--body-file", "-"],
            cfab_dir, input_text="# RD One (refined)\n",
        )
        assert result.exit_code == 0, result.output
        rd_md = cfab_dir / "planning" / "epics" / "ep" / "features" / "feat" / "rds" / "1-backend.md"
        assert "refined" in rd_md.read_text()


# ===========================================================================
# W3 — io modules: error branches (json_ops + markdown_ops)
# ===========================================================================


class TestJsonOpsErrors:
    def test_read_json_missing(self, tmp_path):
        with pytest.raises(JsonReadError):
            read_json(tmp_path / "nope.json")

    def test_read_json_invalid(self, tmp_path):
        p = tmp_path / "bad.json"
        p.write_text("{not valid", encoding="utf-8")
        with pytest.raises(JsonReadError):
            read_json(p)

    def test_read_json_optional_missing_returns_none(self, tmp_path):
        assert read_json_optional(tmp_path / "absent.json") is None

    def test_read_json_optional_invalid_raises(self, tmp_path):
        p = tmp_path / "bad.json"
        p.write_text("{nope", encoding="utf-8")
        with pytest.raises(JsonReadError):
            read_json_optional(p)

    def test_write_json_non_serialisable(self, tmp_path):
        with pytest.raises(JsonWriteError):
            write_json(tmp_path / "x.json", {"k": object()})

    def test_write_json_creates_parents(self, tmp_path):
        target = tmp_path / "deep" / "nested" / "x.json"
        write_json(target, {"k": 1})
        assert read_json(target) == {"k": 1}

    def test_update_json_shallow_merge(self, tmp_path):
        p = tmp_path / "x.json"
        write_json(p, {"a": 1, "b": {"keep": True}})
        out = update_json(p, {"b": {"new": True}, "c": 3})
        assert out["c"] == 3
        # shallow merge: nested b is replaced wholesale (documented footgun)
        assert out["b"] == {"new": True}

    def test_update_json_missing_file_raises(self, tmp_path):
        with pytest.raises(JsonReadError):
            update_json(tmp_path / "absent.json", {"a": 1})


class TestMarkdownOpsErrors:
    def test_read_markdown_missing(self, tmp_path):
        with pytest.raises(MarkdownReadError):
            read_markdown(tmp_path / "nope.md")

    def test_read_markdown_optional_missing_returns_none(self, tmp_path):
        assert read_markdown_optional(tmp_path / "absent.md") is None

    def test_read_markdown_optional_present(self, tmp_path):
        p = tmp_path / "x.md"
        p.write_text("# Hi\n", encoding="utf-8")
        assert read_markdown_optional(p) == "# Hi\n"

    def test_write_markdown_creates_parents(self, tmp_path):
        target = tmp_path / "deep" / "doc.md"
        write_markdown(target, "# Deep\n")
        assert read_markdown(target) == "# Deep\n"

    def test_write_markdown_permission_error(self, tmp_path):
        target = tmp_path / "ro" / "doc.md"
        target.parent.mkdir()
        # Make the directory read-only so the write fails.
        target.parent.chmod(0o500)
        try:
            with pytest.raises(MarkdownWriteError):
                write_markdown(target, "# x\n")
        finally:
            target.parent.chmod(0o700)


# ===========================================================================
# W3 — index update-codemap / refine-codemap (end-to-end)
# ===========================================================================


class TestIndexVerbs:
    def _proj_dir(self, cfab_dir, proj="projA"):
        return cfab_dir / "knowledge" / "projects" / proj

    def test_update_codemap_writes_files_and_components(self, cfab_dir):
        # Pre-register the project so the freshness-update branch runs (D6).
        projects_json = cfab_dir / "knowledge" / "projects.json"
        write_json(projects_json, {"projects": [{"id": "projA", "status": "stale"}]})

        result = _invoke(
            ["index", "update-codemap", "projA", "src",
             "--index-md-file", "-",
             "--files-json", '[{"path": "src/a.py"}]',
             "--components-json", '["comp-a"]'],
            cfab_dir, input_text="# Code Map\n",
        )
        assert result.exit_code == 0, result.output
        data = _json_out(result)
        assert data["ok"] is True
        proj = self._proj_dir(cfab_dir)
        index = read_json_helper(proj / "index.json")
        assert index["files"] == [{"path": "src/a.py"}]
        assert index["components"] == ["comp-a"]
        assert (proj / "code-map" / "src" / "index.md").read_text() == "# Code Map\n"
        # projects.json freshness primitive ran and updated the existing entry (D6)
        projects = read_json_helper(projects_json)
        entry = next(p for p in projects["projects"] if p["id"] == "projA")
        assert entry["status"] == "complete"
        assert "indexed_at" in entry

    def test_update_codemap_preserves_systems_partition(self, cfab_dir):
        """update-codemap writes ONLY files[]+components[]; systems[] preserved (D10/P6)."""
        proj = self._proj_dir(cfab_dir)
        index_file = proj / "index.json"
        index_file.parent.mkdir(parents=True, exist_ok=True)
        write_json(index_file, {"files": [], "components": [], "systems": [{"slug": "keepme"}]})

        result = _invoke(
            ["index", "update-codemap", "projA", "src",
             "--index-md-file", "-",
             "--files-json", '[{"path": "x.py"}]',
             "--components-json", '["c"]'],
            cfab_dir, input_text="# CM\n",
        )
        assert result.exit_code == 0, result.output
        index = read_json_helper(index_file)
        assert index["systems"] == [{"slug": "keepme"}], "systems[] partition clobbered"
        assert index["files"] == [{"path": "x.py"}]

    def test_update_codemap_with_diff_content(self, cfab_dir):
        result = _invoke(
            ["index", "update-codemap", "projA", "src",
             "--index-md-file", "-",
             "--files-json", "[]",
             "--components-json", "[]",
             "--diff-content", "# DIFF\n"],
            cfab_dir, input_text="# CM\n",
        )
        assert result.exit_code == 0, result.output
        diff_md = self._proj_dir(cfab_dir) / "DIFF.md"
        assert diff_md.read_text() == "# DIFF\n"
        assert str(diff_md) in _json_out(result)["post_cascade"]["files_touched"]

    def test_update_codemap_invalid_files_json(self, cfab_dir):
        result = _invoke(
            ["index", "update-codemap", "projA", "src",
             "--index-md-file", "-",
             "--files-json", "{bad", "--components-json", "[]"],
            cfab_dir, input_text="# CM\n",
        )
        assert result.exit_code == 1
        assert _json_out(result)["error"]["code"] == "PRECONDITION_ERROR"

    def test_update_codemap_strips_leading_slash_in_source(self, cfab_dir):
        result = _invoke(
            ["index", "update-codemap", "projA", "/nested/src",
             "--index-md-file", "-",
             "--files-json", "[]", "--components-json", "[]"],
            cfab_dir, input_text="# CM\n",
        )
        assert result.exit_code == 0, result.output
        cm = self._proj_dir(cfab_dir) / "code-map" / "nested" / "src" / "index.md"
        assert cm.exists()

    def test_refine_codemap_writes_only_index_md(self, cfab_dir):
        # First create an index.json + systems so we can prove refine doesn't touch it.
        proj = self._proj_dir(cfab_dir)
        index_file = proj / "index.json"
        index_file.parent.mkdir(parents=True, exist_ok=True)
        write_json(index_file, {"files": [{"path": "a"}], "systems": [{"slug": "s"}]})
        before = index_file.read_text(encoding="utf-8")

        result = _invoke(
            ["index", "refine-codemap", "projA", "src", "--index-md-file", "-"],
            cfab_dir, input_text="# Refined\n",
        )
        assert result.exit_code == 0, result.output
        cm = proj / "code-map" / "src" / "index.md"
        assert cm.read_text() == "# Refined\n"
        # index.json untouched
        assert index_file.read_text(encoding="utf-8") == before
        # projects.json must NOT be created by refine-codemap
        assert not (cfab_dir / "knowledge" / "projects.json").exists()

    def test_update_codemap_index_md_file_not_found(self, cfab_dir):
        result = _invoke(
            ["index", "update-codemap", "projA", "src",
             "--index-md-file", "/no/such.md",
             "--files-json", "[]", "--components-json", "[]"],
            cfab_dir,
        )
        assert result.exit_code != 0
        assert not (self._proj_dir(cfab_dir) / "index.json").exists()

    def test_refine_codemap_index_md_file_not_found(self, cfab_dir):
        result = _invoke(
            ["index", "refine-codemap", "projA", "src", "--index-md-file", "/no/such.md"],
            cfab_dir,
        )
        assert result.exit_code != 0
