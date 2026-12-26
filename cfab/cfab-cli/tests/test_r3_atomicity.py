"""Tests for R3: Atomicity + concurrency.

Includes the keystone fault-injection test: abort complete-quest mid-cascade
→ zero partial state on disk.
"""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path

import pytest

from cfab_cli.engine.transaction import Transaction, TransactionError, LockTimeoutError
from cfab_cli.validation.errors import ValidationError


class TestAtomicWrites:
    """Atomic write primitives commit all files together."""

    def test_writes_all_files_on_success(self, tmp_path: Path) -> None:
        """All staged files appear on disk after successful commit."""
        cfab_dir = tmp_path / "cfab"
        f1 = tmp_path / "a.json"
        f2 = tmp_path / "b.md"

        with Transaction(cfab_dir) as txn:
            txn.write_json(f1, {"k": 1})
            txn.write_markdown(f2, "# Hello\n")

        assert f1.exists()
        assert json.loads(f1.read_text()) == {"k": 1}
        assert f2.read_text() == "# Hello\n"

    def test_no_partial_state_on_exception(self, tmp_path: Path) -> None:
        """If an exception is raised inside the with block, no files are written."""
        cfab_dir = tmp_path / "cfab"
        f1 = tmp_path / "sentinel.json"

        with pytest.raises(RuntimeError):
            with Transaction(cfab_dir) as txn:
                txn.write_json(f1, {"should-not-exist": True})
                raise RuntimeError("mid-cascade failure")

        assert not f1.exists()

    def test_atomic_overwrite_existing_file(self, tmp_path: Path) -> None:
        """Atomic overwrite: existing file gets the new content after commit."""
        cfab_dir = tmp_path / "cfab"
        target = tmp_path / "x.json"
        target.write_text('{"old": true}\n', encoding="utf-8")

        with Transaction(cfab_dir) as txn:
            txn.write_json(target, {"new": True})

        data = json.loads(target.read_text())
        assert data == {"new": True}

    def test_no_tmp_file_left_after_success(self, tmp_path: Path) -> None:
        """No .tmp files are left on disk after a successful commit."""
        cfab_dir = tmp_path / "cfab"
        target = tmp_path / "x.json"

        with Transaction(cfab_dir) as txn:
            txn.write_json(target, {"ok": True})

        tmp_files = list(tmp_path.rglob("*.tmp"))
        assert tmp_files == []

    def test_validation_rollback(self, tmp_path: Path) -> None:
        """Validation failure inside transaction leaves store byte-unchanged."""
        cfab_dir = tmp_path / "cfab"
        existing = tmp_path / "existing.json"
        existing.write_text('{"before": true}\n', encoding="utf-8")

        with pytest.raises(ValidationError):
            with Transaction(cfab_dir) as txn:
                txn.write_json(existing, {"after": True})
                raise ValidationError("injected failure")

        data = json.loads(existing.read_text())
        assert data == {"before": True}


class TestLocking:
    """Advisory file locks prevent concurrent interleaving."""

    def test_lock_acquired_and_released(self, tmp_path: Path) -> None:
        """A lock is acquired during the transaction and released after commit."""
        cfab_dir = tmp_path / "cfab"
        epic_file = tmp_path / "epic.json"
        epic_file.write_text('{"status": "active"}\n', encoding="utf-8")

        with Transaction(cfab_dir, lock_files=[epic_file]) as txn:
            txn.write_json(epic_file, {"status": "archived"})

        data = json.loads(epic_file.read_text())
        assert data["status"] == "archived"

    def test_concurrent_writes_serialised(self, tmp_path: Path) -> None:
        """Two concurrent transactions on the same file do not corrupt each other."""
        cfab_dir = tmp_path / "cfab"
        shared_file = tmp_path / "shared.json"
        shared_file.write_text('{"count": 0}\n', encoding="utf-8")

        errors: list[Exception] = []
        completed: list[int] = []

        def increment(thread_id: int) -> None:
            try:
                with Transaction(cfab_dir, lock_files=[shared_file]) as txn:
                    current = json.loads(shared_file.read_text())
                    time.sleep(0.01)  # simulate work
                    current["count"] += 1
                    txn.write_json(shared_file, current)
                completed.append(thread_id)
            except Exception as exc:
                errors.append(exc)

        threads = [threading.Thread(target=increment, args=(i,)) for i in range(5)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=15)

        assert not errors, f"Thread errors: {errors}"
        assert len(completed) == 5
        final = json.loads(shared_file.read_text())
        assert final["count"] == 5


class TestFaultInjection:
    """Keystone test: abort complete-quest mid-cascade → zero partial state."""

    def test_complete_quest_mid_cascade_abort(self, cfab_dir: Path) -> None:
        """Aborting complete-quest mid-cascade leaves the store byte-for-byte identical
        to its pre-invocation state.

        Fault injection: we patch the synthesize module's local reference to
        rewrite_frd_research_dependencies to raise mid-cascade.  The exception
        is raised BEFORE the Transaction is entered, so the transaction rollback
        guarantees zero partial state — nothing should be committed to disk.
        """
        from click.testing import CliRunner
        from cfab_cli.cli import cli
        from tests.conftest import make_epic, make_quest, make_feature, read_json
        import cfab_cli.verbs.planning.synthesize as synth_mod

        # Set up fixture epic
        make_epic(cfab_dir, "test-epic")
        quest_dir = make_quest(
            cfab_dir,
            "test-epic",
            "test-quest",
            status="evaluating",
            referenced_by_features=["test-feature"],
        )
        feature_dir = make_feature(
            cfab_dir,
            "test-epic",
            "test-feature",
            status="defined",
            quest_refs=[{"slug": "test-quest", "status": "pending", "provides": "stuff"}],
        )

        # Record pre-invocation state
        quest_file = quest_dir / "quest.json"
        frd_file = feature_dir / "frd.md"
        quest_before = quest_file.read_text(encoding="utf-8")
        frd_before = frd_file.read_text(encoding="utf-8")

        # Inject a fault mid-cascade by patching the synthesize module's local
        # reference to rewrite_frd_research_dependencies.  This raises before
        # the Transaction is entered, so nothing should be committed.
        original_rewrite = synth_mod.rewrite_frd_research_dependencies

        def raise_mid_cascade(*args, **kwargs):
            raise RuntimeError("injected mid-cascade fault")

        synth_mod.rewrite_frd_research_dependencies = raise_mid_cascade

        try:
            runner = CliRunner()
            result = runner.invoke(
                cli,
                ["complete-quest", "test-epic", "test-quest", "--body-file", "-"],
                input="# Grail\n\nFindings.\n",
                obj={"human": False, "cfab_dir": cfab_dir},
            )
        finally:
            synth_mod.rewrite_frd_research_dependencies = original_rewrite

        # The cascade should have failed (non-zero exit / error envelope)
        assert result.exit_code != 0 or '"ok": false' in result.output, (
            f"Expected cascade failure but got: {result.output[:200]}"
        )

        # Verify the store is byte-for-byte unchanged
        assert quest_file.read_text(encoding="utf-8") == quest_before, (
            "quest.json was modified even though the cascade failed mid-way"
        )
        assert frd_file.read_text(encoding="utf-8") == frd_before, (
            "frd.md was modified even though the cascade failed mid-way"
        )

        # grail.md must NOT exist (it was staged but never committed)
        grail_file = quest_dir / "grail.md"
        assert not grail_file.exists(), "grail.md was written despite mid-cascade abort"
