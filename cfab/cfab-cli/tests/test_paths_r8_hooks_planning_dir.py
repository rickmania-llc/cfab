"""The epics-registry builder targets the store's own planning dir."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.conftest import write_json


def _registry(epic_slugs: list[str]) -> dict:
    return {
        "version": "1.0",
        "epics": [
            {"slug": s, "name": s, "status": "active", "created_at": "x", "updated_at": "x"}
            for s in epic_slugs
        ],
    }


def _slugs(registry: dict) -> list[str]:
    return [e["slug"] for e in registry["epics"]]


def test_R1_T1_none_cfab_dir_reads_store_epics_json(cfab_dir: Path) -> None:
    write_json(cfab_dir / "planning" / "epics.json", _registry(["e0"]))
    from cfab_cli.engine.hooks import build_epics_registry_sync

    registry = build_epics_registry_sync("e1", {"name": "E1", "status": "active"}, cfab_dir=None)

    assert _slugs(registry) == ["e0", "e1"]


def test_R1_T2_registry_never_read_from_store_parent(cfab_dir: Path) -> None:
    write_json(cfab_dir / "planning" / "epics.json", _registry(["e0"]))
    write_json(cfab_dir.parent / "planning" / "epics.json", _registry(["decoy"]))
    from cfab_cli.engine.hooks import build_epics_registry_sync

    registry = build_epics_registry_sync("e1", {"name": "E1", "status": "active"}, cfab_dir=None)

    assert "decoy" not in _slugs(registry)
    assert "e0" in _slugs(registry)


def test_R1_T3_cfab_dir_looked_up_at_call_time(
    cfab_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from cfab_cli import config
    from cfab_cli.engine.hooks import build_epics_registry_sync

    other = tmp_path / "other"
    write_json(other / "planning" / "epics.json", _registry(["other-epic"]))
    monkeypatch.setattr(config, "CFAB_DIR", other)

    registry = build_epics_registry_sync("e1", {"name": "E1", "status": "active"}, cfab_dir=None)

    assert "other-epic" in _slugs(registry)
    assert "e1" in _slugs(registry)


def test_R1_T4_explicit_cfab_dir_targets_its_planning_dir(cfab_dir: Path, tmp_path: Path) -> None:
    write_json(cfab_dir / "planning" / "epics.json", _registry(["env-epic"]))
    explicit = tmp_path / "explicit"
    write_json(explicit / "planning" / "epics.json", _registry(["explicit-epic"]))
    from cfab_cli.engine.hooks import build_epics_registry_sync

    registry = build_epics_registry_sync("e1", {"name": "E1", "status": "active"}, cfab_dir=explicit)

    assert _slugs(registry) == ["explicit-epic", "e1"]
    assert "env-epic" not in _slugs(registry)


def test_R1_T5_missing_epics_json_yields_fresh_registry(cfab_dir: Path) -> None:
    from cfab_cli.engine.hooks import build_epics_registry_sync

    registry = build_epics_registry_sync("e1", {"name": "E1", "status": "active"}, cfab_dir=None)

    assert registry["version"] == "1.0"
    assert len(registry["epics"]) == 1
    entry = registry["epics"][0]
    assert (entry["slug"], entry["name"], entry["status"]) == ("e1", "E1", "active")


def test_R1_T6_registry_builder_writes_no_file(cfab_dir: Path) -> None:
    from cfab_cli.engine.hooks import build_epics_registry_sync

    build_epics_registry_sync("e1", {"name": "E1", "status": "active"}, cfab_dir=None)

    assert not (cfab_dir / "planning").exists()
    assert not (cfab_dir.parent / "planning").exists()
