"""Tests for G2 / G3 / G17 — prose + project-linkage authoring through the gateway.

G2  — create-feature --objective/--scope fill the frd.md template (not placeholders).
G3  — create-quest --related-projects/--related-systems land in quest.json.
G17 — create-feature --related-projects/--related-systems/--related-integrations
      land in feature.json.
"""

from __future__ import annotations

import json
from pathlib import Path

from click.testing import CliRunner

from cfab_cli.cli import cli


def invoke(cfab_dir: Path, args: list[str], input: str | None = None) -> dict:
    runner = CliRunner()
    result = runner.invoke(
        cli,
        args,
        input=input,
        catch_exceptions=False,
        obj={"human": False, "cfab_dir": cfab_dir},
    )
    return json.loads(result.output)


def _read(cfab_dir: Path, *parts: str) -> dict:
    return json.loads(cfab_dir.joinpath("planning", "epics", *parts).read_text())


class TestCreateQuestRelatedG3:
    def test_related_projects_and_systems_persisted(self, cfab_dir: Path) -> None:
        invoke(cfab_dir, ["create-epic", "e1", "E1"])
        data = invoke(
            cfab_dir,
            [
                "create-quest", "e1", "q1", "Q1", "summary",
                "--related-projects", "atlas-portal, cfab",
                "--related-systems", "device-status",
            ],
        )
        assert data["ok"] is True
        q = _read(cfab_dir, "e1", "quests", "q1", "quest.json")
        assert q["related_projects"] == ["atlas-portal", "cfab"]
        assert q["related_systems"] == ["device-status"]

    def test_defaults_empty(self, cfab_dir: Path) -> None:
        invoke(cfab_dir, ["create-epic", "e2", "E2"])
        invoke(cfab_dir, ["create-quest", "e2", "q2", "Q2", "summary"])
        q = _read(cfab_dir, "e2", "quests", "q2", "quest.json")
        assert q["related_projects"] == []
        assert q["related_systems"] == []


class TestCreateFeatureLinkageG17:
    def test_related_fields_persisted(self, cfab_dir: Path) -> None:
        invoke(cfab_dir, ["create-epic", "e3", "E3"])
        data = invoke(
            cfab_dir,
            [
                "create-feature", "e3", "f1", "F1",
                "--related-projects", "atlas-portal,cfab",
                "--related-systems", "admin-dashboard",
                "--related-integrations", "internal-api-proxy",
            ],
        )
        assert data["ok"] is True
        f = _read(cfab_dir, "e3", "features", "f1", "feature.json")
        assert f["related_projects"] == ["atlas-portal", "cfab"]
        assert f["related_systems"] == ["admin-dashboard"]
        assert f["related_integrations"] == ["internal-api-proxy"]

    def test_dev_frd_has_related_fields(self, cfab_dir: Path) -> None:
        invoke(cfab_dir, ["create-epic", "e4", "E4"])
        invoke(
            cfab_dir,
            ["create-feature", "e4", "f2", "F2", "--dev-frd", "--related-projects", "cfab"],
        )
        f = _read(cfab_dir, "e4", "features", "f2", "feature.json")
        assert f["related_projects"] == ["cfab"]
        assert f["related_systems"] == []


class TestCreateFeatureFrdProseG2:
    def test_objective_and_scope_authored(self, cfab_dir: Path) -> None:
        invoke(cfab_dir, ["create-epic", "e5", "E5"])
        invoke(
            cfab_dir,
            [
                "create-feature", "e5", "f3", "F3",
                "--objective", "Deliver the widget pipeline.",
                "--scope", "In: widgets. Out: gadgets.",
            ],
        )
        frd = (cfab_dir / "planning" / "epics" / "e5" / "features" / "f3" / "frd.md").read_text()
        assert "Deliver the widget pipeline." in frd
        assert "In: widgets. Out: gadgets." in frd
        assert "<!-- Describe the feature's goal here -->" not in frd
        assert "<!-- Define what is in scope and out of scope -->" not in frd

    def test_defaults_keep_placeholders(self, cfab_dir: Path) -> None:
        invoke(cfab_dir, ["create-epic", "e6", "E6"])
        invoke(cfab_dir, ["create-feature", "e6", "f4", "F4"])
        frd = (cfab_dir / "planning" / "epics" / "e6" / "features" / "f4" / "frd.md").read_text()
        assert "<!-- Describe the feature's goal here -->" in frd
        assert "<!-- Define what is in scope and out of scope -->" in frd
