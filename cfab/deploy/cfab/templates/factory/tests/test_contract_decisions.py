"""contract_items and add_contract_decision: contract decisions recorded outside QC."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from tests.findings_fixtures import good_merged, qc_input, rec

RUN_ID = "run-0001"
TEMPLATES_FACTORY_DIR = Path(__file__).resolve().parent.parent
ISO = re.compile(r"^\d{4}-\d{2}-\d{2}T")
LOCKED = {"status": "locked", "reason": None, "sha256": "ab" * 32, "stub_ids": ["R2-T3", "R4-T1"]}
DISPUTE_LINE = "- **Dispute**: [R2-T3] contradicts the RD"


@pytest.fixture
def run(bookkeeping_modules, fake_cfab) -> Path:
    bookkeeping_modules.state.write_run_state(
        RUN_ID, status="running", phase="qc", project_name="inventory", project_root="/work/inventory",
        worktree_path="/work/trees/inventory-run-0001", plan_path="/work/plan.md", base_branch="main",
        dev_branch="dev-batch-import", started_at="2026-01-05T09:00:00+00:00",
    )
    return fake_cfab / "factory" / "runs" / RUN_ID


def _contract(mods, run: Path, *, test_contract=None, gate=None, dispute: bool = False) -> None:
    fields = {}
    if test_contract is not None:
        fields["test_contract"] = test_contract
    if gate is not None:
        fields["contract_gate"] = gate
    if fields:
        mods.state.update_run_state(RUN_ID, **fields)
    if dispute:
        (run / "progress.md").write_text(
            f"# Progress\n\n## Requirement 2: Import\n\n- **Status**: complete\n{DISPUTE_LINE}\n", encoding="utf-8")


def _gate(result: str, *, hash_ok: bool = True, missing=()) -> dict:
    return {"result": result, "reason": None, "hash_ok": hash_ok, "covered": [], "disputed": [], "missing": list(missing)}


def _cli(mods, capsys, argv) -> tuple[int, dict]:
    rc = mods.main.main(argv)
    return rc, json.loads(capsys.readouterr().out.strip().splitlines()[-1])


def _items(mods, capsys) -> dict:
    rc, payload = _cli(mods, capsys, ["contract_items", "--run-id", RUN_ID])
    assert rc == 0
    return payload


def _record(key: str = "C-1", action: str = "fix", *, by_role: str = "contract-checker", stub_id: str = "R2-T3") -> dict:
    recommendation = rec("contract", action, by_role, by=f"contract checker {key}")
    return {"key": key, "type": "dispute", "stub_id": stub_id, "title": f"Dispute on {stub_id}",
            "description": "The stub pins a rounded total the RD does not ask for.",
            "location": {"path": "tests/test_import.py", "line": 12, "end_line": 20}, "recommendation": recommendation}


def _add(mods, capsys, tmp_path, record: dict, name: str = "record.json") -> tuple[int, dict]:
    path = tmp_path / name
    path.write_text(json.dumps(record), encoding="utf-8")
    return _cli(mods, capsys, ["add_contract_decision", "--run-id", RUN_ID, "--input", str(path)])


def _qc_write(mods, capsys, tmp_path, payload=None) -> None:
    path = tmp_path / "qc-input.json"
    path.write_text(json.dumps(payload or qc_input(merged_items=[good_merged("M-1", "real", "new", "high")])), encoding="utf-8")
    _, result = _cli(mods, capsys, ["write_findings", "--run-id", RUN_ID, "--stage", "qc", "--input", str(path)])
    assert result["ok"] is True


def _doc(run: Path) -> dict:
    return json.loads((run / "findings.json").read_text(encoding="utf-8"))


def _contract_items(document: dict) -> list:
    return [item for item in document["items"] if item["kind"] == "contract"]


class TestContractItems:
    def test_R13_T1_fr37_lists_a_dispute_with_its_review_title(self, bookkeeping_modules, run, capsys) -> None:
        _contract(bookkeeping_modules, run, test_contract=LOCKED, gate=_gate("pass"), dispute=True)

        payload = _items(bookkeeping_modules, capsys)

        assert payload["ok"] is True
        assert payload["items"] == [{"key": "C-1", "type": "dispute", "stub_id": "R2-T3",
                                     "reason": "contradicts the RD", "title": "Dispute on R2-T3"}]

    def test_R13_T2_fr37_lists_an_uncovered_stub(self, bookkeeping_modules, run, capsys) -> None:
        _contract(bookkeeping_modules, run, test_contract=LOCKED, gate=_gate("missing", missing=["R4-T1"]))

        items = _items(bookkeeping_modules, capsys)["items"]

        assert [(i["type"], i["stub_id"], i["title"]) for i in items] == [("uncovered", "R4-T1", "Uncovered stub R4-T1")]

    def test_R13_T3_fr37_lists_a_hash_violation(self, bookkeeping_modules, run, capsys) -> None:
        _contract(bookkeeping_modules, run, test_contract=LOCKED, gate=_gate("violation", hash_ok=False))

        items = _items(bookkeeping_modules, capsys)["items"]

        assert [(i["type"], i["stub_id"], i["title"]) for i in items] == [("hash", None, "Contract changed after lock")]

    def test_R13_T4_fr37_numbers_several_items_with_distinct_keys(self, bookkeeping_modules, run, capsys) -> None:
        _contract(bookkeeping_modules, run, test_contract=LOCKED,
                  gate=_gate("violation", hash_ok=False, missing=["R4-T1"]), dispute=True)

        items = _items(bookkeeping_modules, capsys)["items"]

        assert sorted(item["key"] for item in items) == ["C-1", "C-2", "C-3"]
        assert [item["type"] for item in items] == ["dispute", "uncovered", "hash"]

    def test_R13_T5_fr37_empty_for_a_not_applicable_contract(self, bookkeeping_modules, run, capsys) -> None:
        _contract(bookkeeping_modules, run, test_contract={"status": "not_applicable", "reason": "no_unit_test_plan"},
                  dispute=True)

        payload = _items(bookkeeping_modules, capsys)

        assert payload["ok"] is True and payload["items"] == []

    def test_R13_T6_fr37_empty_without_contract_keys(self, bookkeeping_modules, run, capsys) -> None:
        payload = _items(bookkeeping_modules, capsys)

        assert payload["ok"] is True and payload["items"] == []

    def test_R13_T7_fr37_lists_a_dispute_before_the_gate_runs(self, bookkeeping_modules, run, capsys) -> None:
        _contract(bookkeeping_modules, run, test_contract=LOCKED, dispute=True)

        items = _items(bookkeeping_modules, capsys)["items"]

        assert [(item["type"], item["stub_id"]) for item in items] == [("dispute", "R2-T3")]

    def test_fr37_missing_run_lists_nothing(self, bookkeeping_modules, fake_cfab, capsys) -> None:
        rc, payload = _cli(bookkeeping_modules, capsys, ["contract_items", "--run-id", "run-missing"])

        assert rc == 0 and payload["ok"] is True and payload["items"] == []


class TestAddContractDecision:
    def test_R13_T8_fr37_upserts_a_contract_decision(self, bookkeeping_modules, run, tmp_path, capsys) -> None:
        _qc_write(bookkeeping_modules, capsys, tmp_path)

        _, payload = _add(bookkeeping_modules, capsys, tmp_path, _record())

        assert payload["ok"] is True
        document = _doc(run)
        [item] = _contract_items(document)
        assert (item["stage"], item["rule"], item["route"], item["decision_type"]) == ("contract", "contract", "decision", "contract")
        assert item["contract_ref"] == {"type": "dispute", "stub_id": "R2-T3"}
        assert item["id"].startswith("F-") and item["title"] == "Dispute on R2-T3"
        assert ISO.match(document["stages"]["contract"])

    def test_R13_T9_fr37_same_key_replaces_and_keeps_its_id(self, bookkeeping_modules, run, tmp_path, capsys) -> None:
        _qc_write(bookkeeping_modules, capsys, tmp_path, qc_input(merged_items=[
            good_merged("M-1", "real", "new", "high"), good_merged("M-2", "real", "new", "low"),
            good_merged("M-3", "real", "new", "medium")]))
        _add(bookkeeping_modules, capsys, tmp_path, _record())
        first_id = _contract_items(_doc(run))[0]["id"]
        assert first_id == "F-4"

        _add(bookkeeping_modules, capsys, tmp_path, _record(action="accept"))

        items = _contract_items(_doc(run))
        assert len(items) == 1 and items[0]["key"] == "C-1"
        assert items[0]["recommendation"]["action"] == "accept" and items[0]["id"] == first_id

    def test_R13_T10_fr32_rejects_a_non_contract_checker_recommender(self, bookkeeping_modules, run, tmp_path, capsys) -> None:
        _qc_write(bookkeeping_modules, capsys, tmp_path)
        before = (run / "findings.json").read_bytes()

        _, payload = _add(bookkeeping_modules, capsys, tmp_path, _record(by_role="checker"))

        assert payload["ok"] is False and (run / "findings.json").read_bytes() == before

    def test_R13_T11_fr31_rejects_an_action_outside_fix_accept_defer(self, bookkeeping_modules, run, tmp_path, capsys) -> None:
        _qc_write(bookkeeping_modules, capsys, tmp_path)
        before = (run / "findings.json").read_bytes()
        record = _record()
        record["recommendation"]["action"] = "keep"

        _, payload = _add(bookkeeping_modules, capsys, tmp_path, record)

        assert payload["ok"] is False and (run / "findings.json").read_bytes() == before

    def test_R13_T12_fr37_rejects_when_findings_json_is_missing(self, bookkeeping_modules, run, tmp_path, capsys) -> None:
        rc, payload = _add(bookkeeping_modules, capsys, tmp_path, _record())

        assert rc == 0 and payload["ok"] is False
        assert not (run / "findings.json").exists()

    def test_R13_T13_fr28_never_changes_qc_status(self, bookkeeping_modules, run, tmp_path, capsys) -> None:
        _qc_write(bookkeeping_modules, capsys, tmp_path, qc_input())
        assert _doc(run)["qc"]["qc_status"] == "clean"

        _add(bookkeeping_modules, capsys, tmp_path, _record())

        assert _doc(run)["qc"]["qc_status"] == "clean"

    def test_R13_T14_fr37_leaves_qc_and_triage_items_unchanged(self, bookkeeping_modules, run, tmp_path, capsys) -> None:
        _qc_write(bookkeeping_modules, capsys, tmp_path)
        triage_input = tmp_path / "triage.json"
        triage_input.write_text(json.dumps({"agents": [], "merged": [good_merged("M-1", "real", "new", "low")]}), encoding="utf-8")
        _cli(bookkeeping_modules, capsys, ["write_findings", "--run-id", RUN_ID, "--stage", "triage", "--input", str(triage_input)])
        before = _doc(run)["items"]

        _add(bookkeeping_modules, capsys, tmp_path, _record())

        assert _doc(run)["items"][: len(before)] == before

    def test_R13_T15_fr37_two_concurrent_decisions_both_land(self, bookkeeping_modules, run, fake_cfab, tmp_path, capsys) -> None:
        _qc_write(bookkeeping_modules, capsys, tmp_path)
        paths = []
        for key, stub in (("C-1", "R2-T3"), ("C-2", "R4-T1")):
            path = tmp_path / f"{key}.json"
            path.write_text(json.dumps(_record(key, stub_id=stub)), encoding="utf-8")
            paths.append(path)
        env = {**os.environ, "PYTHONPATH": str(TEMPLATES_FACTORY_DIR), "CFAB_DIR": str(fake_cfab)}

        procs = [subprocess.Popen([sys.executable, "-m", "factory_bookkeeping", "add_contract_decision", "--run-id", RUN_ID,
                                   "--input", str(path)], env=env, cwd=TEMPLATES_FACTORY_DIR, stdout=subprocess.PIPE)
                 for path in paths]
        for proc in procs:
            proc.communicate(timeout=120)

        assert sorted(item["key"] for item in _contract_items(_doc(run))) == ["C-1", "C-2"]

    @pytest.mark.parametrize(
        "mutate,word",
        [
            (lambda r: r.update(key=""), "key"),
            (lambda r: r.update(type="rumour"), "type"),
            (lambda r: r.update(stub_id=5), "stub_id"),
            (lambda r: r.update(recommendation=None), "recommendation"),
            (lambda r: r.update(location="here"), "location"),
            (lambda r: r.update(description=5), "description"),
        ],
    )
    def test_fr37_malformed_records_are_rejected(self, bookkeeping_modules, run, tmp_path, capsys, mutate, word) -> None:
        _qc_write(bookkeeping_modules, capsys, tmp_path)
        record = _record()
        mutate(record)

        _, payload = _add(bookkeeping_modules, capsys, tmp_path, record)

        assert payload["ok"] is False and word in json.dumps(payload["errors"])

    def test_fr37_the_title_follows_the_type(self, bookkeeping_modules, run, tmp_path, capsys) -> None:
        _qc_write(bookkeeping_modules, capsys, tmp_path)
        record = {**_record(), "type": "hash", "stub_id": None, "title": "Something else"}

        _add(bookkeeping_modules, capsys, tmp_path, record)

        assert _contract_items(_doc(run))[0]["title"] == "Contract changed after lock"

    def test_fr37_unreadable_record_is_rejected(self, bookkeeping_modules, run, tmp_path, capsys) -> None:
        _qc_write(bookkeeping_modules, capsys, tmp_path)

        _, payload = _cli(bookkeeping_modules, capsys, ["add_contract_decision", "--run-id", RUN_ID,
                                                       "--input", str(tmp_path / "absent.json")])

        assert payload["ok"] is False

    def test_fr37_a_command_crash_is_reported_as_ok_false(self, bookkeeping_modules, run, tmp_path, capsys, monkeypatch) -> None:
        def boom(*_a, **_k):
            raise RuntimeError("synthetic")

        monkeypatch.setattr(bookkeeping_modules.findings, "add_contract_decision", boom)
        monkeypatch.setattr(bookkeeping_modules.contract, "contract_items", boom)

        _, added = _add(bookkeeping_modules, capsys, tmp_path, _record())
        _, listed = _cli(bookkeeping_modules, capsys, ["contract_items", "--run-id", RUN_ID])

        assert added["ok"] is False and listed["ok"] is False
