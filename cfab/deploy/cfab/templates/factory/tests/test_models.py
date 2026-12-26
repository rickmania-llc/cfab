"""resolve_models: model tiers resolved and validated from each harness's own config."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

CONFIG_EXAMPLE = Path(__file__).resolve().parent.parent / "config.example.json"
AGY_EXAMPLE = CONFIG_EXAMPLE.parents[3] / "agy" / "factory-config.example.json"

DEFAULT_TIERS = {"primary": "default", "lens": "default", "verify": "default", "cross_check": None}


def _config(tmp_path: Path, payload, name: str = "config.json") -> Path:
    path = tmp_path / name
    path.write_text(payload if isinstance(payload, str) else json.dumps(payload), encoding="utf-8")
    return path


def _run(mods, capsys, client: str, config: Path | str) -> tuple[int, dict]:
    rc = mods.main.main(["resolve_models", "--client", client, "--config", str(config)])
    out = capsys.readouterr().out
    lines = [line for line in out.splitlines() if line.strip()]
    assert len(lines) == 1
    return rc, json.loads(lines[0])


def _codes(payload: dict, key: str = "errors") -> list:
    return [(entry["code"], entry["tier"], entry["value"]) for entry in payload[key]]


class TestResolution:
    def test_R4_T1_fr11_resolves_the_deployed_shape_config(self, bookkeeping_modules, tmp_path, capsys) -> None:
        config = _config(tmp_path, {"model_tiers": {"primary": "default", "lens": "opus", "verify": "opus"}, "lens_waves": 1})

        rc, payload = _run(bookkeeping_modules, capsys, "claude-code", config)

        assert rc == 0
        assert payload["ok"] is True
        assert payload["command"] == "resolve_models"
        assert payload["client"] == "claude-code"
        assert payload["config_found"] is True
        assert payload["tiers"] == {"primary": "default", "lens": "opus", "verify": "opus", "cross_check": None}
        assert payload["lens_waves"] == 1
        assert payload["cross_check_enabled"] is False
        assert payload["warnings"] == [] and payload["errors"] == []

    def test_R4_T2_fr11_missing_file_resolves_to_defaults(self, bookkeeping_modules, tmp_path, capsys) -> None:
        rc, payload = _run(bookkeeping_modules, capsys, "claude-code", tmp_path / "absent.json")

        assert rc == 0
        assert payload["ok"] is True and payload["config_found"] is False
        assert payload["tiers"] == DEFAULT_TIERS
        assert payload["lens_waves"] == 1 and payload["cross_check_enabled"] is False

    def test_R4_T3_fr11_config_without_tiers_resolves_to_defaults(self, bookkeeping_modules, tmp_path, capsys) -> None:
        config = _config(tmp_path, {"usage_prices": {"unit": "usd_per_million_tokens", "models": {}}})

        rc, payload = _run(bookkeeping_modules, capsys, "claude-code", config)

        assert rc == 0 and payload["ok"] is True and payload["config_found"] is True
        assert payload["tiers"] == DEFAULT_TIERS

    def test_R4_T4_fr11_accepts_lens_waves_2(self, bookkeeping_modules, tmp_path, capsys) -> None:
        rc, payload = _run(bookkeeping_modules, capsys, "claude-code", _config(tmp_path, {"lens_waves": 2}))

        assert rc == 0 and payload["ok"] is True and payload["lens_waves"] == 2

    def test_R4_T23_fr13_does_not_check_prices_at_launch(self, bookkeeping_modules, tmp_path, capsys) -> None:
        config = _config(tmp_path, {"model_tiers": {"verify": "haiku"},
                                    "usage_prices": {"unit": "usd_per_million_tokens", "models": {}}})

        rc, payload = _run(bookkeeping_modules, capsys, "claude-code", config)

        assert rc == 0 and payload["ok"] is True and payload["tiers"]["verify"] == "haiku"

    @pytest.mark.parametrize("value", ["default", "opus", "sonnet", "haiku", "fable"])
    def test_R4_T24_fr13_accepts_every_known_claude_code_value(self, bookkeeping_modules, tmp_path, capsys, value) -> None:
        rc, payload = _run(bookkeeping_modules, capsys, "claude-code", _config(tmp_path, {"model_tiers": {"lens": value}}))

        assert rc == 0 and payload["ok"] is True and payload["tiers"]["lens"] == value

    def test_R4_T25_fr13_accepts_codex_patterns_and_defaults_an_absent_verify(self, bookkeeping_modules, tmp_path, capsys) -> None:
        first = _config(tmp_path, {"model_tiers": {"primary": "gpt-6.1-sol", "lens": "o4-mini"}}, "a.json")
        second = _config(tmp_path, {"model_tiers": {"verify": "codex-mini-latest"}}, "b.json")

        rc1, payload1 = _run(bookkeeping_modules, capsys, "codex", first)
        rc2, payload2 = _run(bookkeeping_modules, capsys, "codex", second)

        assert (rc1, rc2) == (0, 0)
        assert payload1["ok"] is True and payload2["ok"] is True
        assert payload1["tiers"]["verify"] == "default"
        assert payload2["tiers"]["verify"] == "codex-mini-latest"

    @pytest.mark.parametrize("value", ["default", "inherit", "pro", "flash", "flash_lite"])
    def test_agy_accepts_native_subagent_tiers(self, bookkeeping_modules, tmp_path, capsys, value) -> None:
        rc, payload = _run(bookkeeping_modules, capsys, "agy", _config(tmp_path, {"model_tiers": {"verify": value}}))

        assert rc == 0 and payload["ok"] is True and payload["tiers"]["verify"] == value

    @pytest.mark.parametrize("value", ["opus", "claude-sonnet-5", "gpt-5", "codex-mini"])
    def test_agy_rejects_other_harness_models(self, bookkeeping_modules, tmp_path, capsys, value) -> None:
        rc, payload = _run(bookkeeping_modules, capsys, "agy", _config(tmp_path, {"model_tiers": {"lens": value}}))

        assert rc == 2 and payload["ok"] is False
        assert ("other_provider_model", "lens", value) in _codes(payload)

    @pytest.mark.parametrize("client", ["claude-code", "codex"])
    def test_gemini_model_in_other_harness_is_other_provider(self, bookkeeping_modules, tmp_path, capsys, client) -> None:
        rc, payload = _run(bookkeeping_modules, capsys, client, _config(tmp_path, {"model_tiers": {"lens": "gemini-4-neon-high"}}))

        assert rc == 2 and payload["ok"] is False
        assert ("other_provider_model", "lens", "gemini-4-neon-high") in _codes(payload)

    def test_R4_T28_fr11_reports_the_config_path_as_absolute(self, bookkeeping_modules, tmp_path, capsys, monkeypatch) -> None:
        _config(tmp_path, {}, "cfg.json")
        monkeypatch.chdir(tmp_path)

        _, payload = _run(bookkeeping_modules, capsys, "claude-code", "cfg.json")

        assert payload["config"] == os.path.join(os.path.abspath(tmp_path), "cfg.json")

    def test_fr11_models_record_drops_the_status_fields(self, bookkeeping_modules, tmp_path) -> None:
        result = bookkeeping_modules.models.resolve_models("claude-code", tmp_path / "absent.json")

        record = bookkeeping_modules.models.models_record(result)

        assert list(record) == ["client", "config", "config_found", "tiers", "lens_waves", "cross_check_enabled", "effort",
                                "testing"]


class TestConfigErrors:
    @pytest.mark.parametrize("text", ["{not json", "[1, 2]"])
    def test_R4_T5_R4_T7_fr11_rejects_unparseable_or_non_object_config(self, bookkeeping_modules, tmp_path, capsys, text) -> None:
        rc, payload = _run(bookkeeping_modules, capsys, "claude-code", _config(tmp_path, text))

        assert rc == 2 and payload["ok"] is False and payload["errors"]

    def test_R4_T6_fr11_rejects_non_object_model_tiers(self, bookkeeping_modules, tmp_path, capsys) -> None:
        rc, payload = _run(bookkeeping_modules, capsys, "claude-code", _config(tmp_path, {"model_tiers": ["opus"]}))

        assert rc == 2 and payload["ok"] is False and payload["errors"]

    @pytest.mark.parametrize("waves", [0, 3])
    def test_R4_T8_fr11_rejects_lens_waves_outside_one_and_two(self, bookkeeping_modules, tmp_path, capsys, waves) -> None:
        rc, payload = _run(bookkeeping_modules, capsys, "claude-code", _config(tmp_path, {"lens_waves": waves}))

        assert rc == 2 and payload["ok"] is False
        assert any("lens_waves" in (entry["tier"] or "") or "lens_waves" in entry["message"] for entry in payload["errors"])

    @pytest.mark.parametrize("waves", [True, "2", 2.0])
    def test_R4_T9_fr11_rejects_boolean_string_or_float_lens_waves(self, bookkeeping_modules, tmp_path, capsys, waves) -> None:
        rc, payload = _run(bookkeeping_modules, capsys, "claude-code", _config(tmp_path, {"lens_waves": waves}))

        assert rc == 2 and payload["ok"] is False

    def test_fr11_rejects_an_unreadable_config(self, bookkeeping_modules, tmp_path, capsys) -> None:
        directory = tmp_path / "config.json"
        directory.mkdir()

        rc, payload = _run(bookkeeping_modules, capsys, "claude-code", directory)

        assert rc == 2 and payload["ok"] is False and payload["config_found"] is True

    def test_R4_T10_fr11_writes_nothing(self, bookkeeping_modules, fake_cfab, tmp_path, capsys) -> None:
        valid = _config(tmp_path, {"model_tiers": {"lens": "opus"}}, "valid.json")
        malformed = _config(tmp_path, "{not json", "malformed.json")
        missing = tmp_path / "missing.json"
        before = {path: path.read_bytes() for path in (valid, malformed)}

        for config in (valid, malformed, missing):
            _run(bookkeeping_modules, capsys, "claude-code", config)

        assert {path: path.read_bytes() for path in (valid, malformed)} == before
        assert not missing.exists()
        runs = fake_cfab / "factory" / "runs"
        assert not runs.exists() or not any(runs.iterdir())


class TestTierValues:
    def test_R4_T11_fr13_claude_alias_in_codex_config_is_other_provider(self, bookkeeping_modules, tmp_path, capsys) -> None:
        rc, payload = _run(bookkeeping_modules, capsys, "codex", _config(tmp_path, {"model_tiers": {"verify": "opus"}}))

        assert rc == 2 and payload["ok"] is False
        assert ("other_provider_model", "verify", "opus") in _codes(payload)

    def test_R4_T12_fr13_claude_name_in_codex_config_is_other_provider(self, bookkeeping_modules, tmp_path, capsys) -> None:
        rc, payload = _run(bookkeeping_modules, capsys, "codex", _config(tmp_path, {"model_tiers": {"lens": "claude-x"}}))

        assert rc == 2
        assert ("other_provider_model", "lens", "claude-x") in _codes(payload)

    def test_R4_T13_fr13_codex_name_in_claude_code_config_is_other_provider(self, bookkeeping_modules, tmp_path, capsys) -> None:
        rc, payload = _run(bookkeeping_modules, capsys, "claude-code",
                           _config(tmp_path, {"model_tiers": {"primary": "gpt-6.1-sol"}}))

        assert rc == 2
        assert ("other_provider_model", "primary", "gpt-6.1-sol") in _codes(payload)

    @pytest.mark.parametrize("client", ["claude-code", "codex"])
    def test_R4_T14_fr13_unknown_value_is_unknown_tier_value(self, bookkeeping_modules, tmp_path, capsys, client) -> None:
        rc, payload = _run(bookkeeping_modules, capsys, client, _config(tmp_path, {"model_tiers": {"lens": "banana"}}))

        assert rc == 2
        assert ("unknown_tier_value", "lens", "banana") in _codes(payload)

    @pytest.mark.parametrize("value", [5, ""])
    def test_R4_T15_fr13_numeric_or_empty_value_is_unknown_tier_value(self, bookkeeping_modules, tmp_path, capsys, value) -> None:
        rc, payload = _run(bookkeeping_modules, capsys, "claude-code", _config(tmp_path, {"model_tiers": {"verify": value}}))

        assert rc == 2
        assert [(code, tier) for code, tier, _ in _codes(payload)] == [("unknown_tier_value", "verify")]

    def test_R4_T16_fr13_unknown_client_is_rejected(self, bookkeeping_modules, tmp_path, capsys) -> None:
        rc, payload = _run(bookkeeping_modules, capsys, "cursor", _config(tmp_path, {}))

        assert rc == 2 and payload["ok"] is False
        assert "unknown_client" in [entry["code"] for entry in payload["errors"]]

    def test_R4_T17_fr13_every_invalid_tier_is_reported(self, bookkeeping_modules, tmp_path, capsys) -> None:
        config = _config(tmp_path, {"model_tiers": {"primary": "banana", "lens": "gpt-6.1-sol"}})

        _, payload = _run(bookkeeping_modules, capsys, "claude-code", config)

        assert sorted(_codes(payload)) == [
            ("other_provider_model", "lens", "gpt-6.1-sol"),
            ("unknown_tier_value", "primary", "banana"),
        ]

    def test_R4_T18_fr13_error_entries_have_code_tier_value_and_message(self, bookkeeping_modules, tmp_path, capsys) -> None:
        config = _config(tmp_path, {"model_tiers": {"primary": "banana", "lens": "gpt-6.1-sol"}})

        _, payload = _run(bookkeeping_modules, capsys, "claude-code", config)

        assert payload["ok"] is False and payload["command"] == "resolve_models"
        assert isinstance(payload["warnings"], list) and isinstance(payload["errors"], list)
        for entry in payload["errors"]:
            assert {"code", "tier", "value", "message"} <= set(entry)
            assert isinstance(entry["message"], str) and entry["message"]

    def test_R4_T29_fr13_claude_alias_as_codex_cross_check_is_other_provider(self, bookkeeping_modules, tmp_path, capsys) -> None:
        rc, payload = _run(bookkeeping_modules, capsys, "codex", _config(tmp_path, {"model_tiers": {"cross_check": "sonnet"}}))

        assert rc == 2
        assert ("other_provider_model", "cross_check", "sonnet") in _codes(payload)

    def test_fr13_explicit_null_tier_means_default(self, bookkeeping_modules, tmp_path, capsys) -> None:
        rc, payload = _run(bookkeeping_modules, capsys, "claude-code", _config(tmp_path, {"model_tiers": {"lens": None}}))

        assert rc == 0 and payload["tiers"]["lens"] == "default"


class TestWarnings:
    def test_R4_T19_fr13_cross_check_equal_to_lens_warns(self, bookkeeping_modules, tmp_path, capsys) -> None:
        rc, payload = _run(bookkeeping_modules, capsys, "claude-code",
                           _config(tmp_path, {"model_tiers": {"lens": "opus", "cross_check": "opus"}}))

        assert rc == 0 and payload["ok"] is True and payload["cross_check_enabled"] is True
        assert [entry["code"] for entry in payload["warnings"]] == ["cross_check_equals_lens"]

    def test_R4_T20_fr15_cross_check_default_is_enabled_and_warns_with_default_lens(self, bookkeeping_modules, tmp_path, capsys) -> None:
        rc, payload = _run(bookkeeping_modules, capsys, "claude-code",
                           _config(tmp_path, {"model_tiers": {"lens": "default", "cross_check": "default"}}))

        assert rc == 0 and payload["ok"] is True
        assert payload["tiers"]["cross_check"] == "default" and payload["cross_check_enabled"] is True
        assert [entry["code"] for entry in payload["warnings"]] == ["cross_check_equals_lens"]

    def test_R4_T21_fr15_differing_cross_check_enables_without_warning(self, bookkeeping_modules, tmp_path, capsys) -> None:
        _, payload = _run(bookkeeping_modules, capsys, "claude-code",
                          _config(tmp_path, {"model_tiers": {"lens": "opus", "cross_check": "default"}}))

        assert payload["cross_check_enabled"] is True and payload["warnings"] == []

    def test_R4_T22_fr15_null_cross_check_keeps_the_sweep_off(self, bookkeeping_modules, tmp_path, capsys) -> None:
        _, payload = _run(bookkeeping_modules, capsys, "claude-code",
                          _config(tmp_path, {"model_tiers": {"lens": "default", "cross_check": None}}))

        assert payload["cross_check_enabled"] is False
        assert payload["tiers"]["cross_check"] is None and payload["warnings"] == []

    @pytest.mark.parametrize("client", ["claude-code", "codex"])
    def test_R4_T26_R4_T27_fr13_unknown_tier_key_warns_and_leaves_verify_default(self, bookkeeping_modules, tmp_path, capsys, client) -> None:
        rc, payload = _run(bookkeeping_modules, capsys, client, _config(tmp_path, {"model_tiers": {"verfy": "opus"}}))

        assert rc == 0 and payload["ok"] is True and payload["errors"] == []
        assert payload["tiers"]["verify"] == "default" and "verfy" not in payload["tiers"]
        assert len(payload["warnings"]) == 1
        warning = payload["warnings"][0]
        assert warning["code"] == "unknown_tier_key"
        assert warning["tier"] == "verfy" and "verfy" in warning["message"]


PHASES = ["init", "stub_author", "execute", "qc", "triage", "contract_checker", "tester", "fixer"]


class TestEffort:
    def test_no_effort_block_leaves_every_phase_to_inherit(self, bookkeeping_modules, tmp_path, capsys) -> None:
        rc, payload = _run(bookkeeping_modules, capsys, "claude-code", _config(tmp_path, {}))

        assert rc == 0
        assert payload["effort"] == {phase: None for phase in PHASES}

    def test_default_applies_to_every_phase_and_a_phase_key_overrides_it(self, bookkeeping_modules, tmp_path, capsys) -> None:
        config = _config(tmp_path, {"effort": {"default": "medium", "qc": "high", "tester": "inherit"}})

        rc, payload = _run(bookkeeping_modules, capsys, "claude-code", config)

        assert rc == 0 and payload["warnings"] == []
        expected = {phase: "medium" for phase in PHASES}
        expected.update(qc="high", tester=None)
        assert payload["effort"] == expected

    @pytest.mark.parametrize("effort", [{"default": "extreme"}, {"qc": 3}, "medium"])
    def test_an_unknown_level_or_a_non_object_block_stops_the_run(self, bookkeeping_modules, tmp_path, capsys, effort) -> None:
        rc, payload = _run(bookkeeping_modules, capsys, "claude-code", _config(tmp_path, {"effort": effort}))

        assert rc == 2 and payload["ok"] is False
        assert [entry["code"] for entry in payload["errors"]] == ["invalid_effort"]

    def test_an_unknown_phase_key_warns_and_is_ignored(self, bookkeeping_modules, tmp_path, capsys) -> None:
        rc, payload = _run(bookkeeping_modules, capsys, "claude-code", _config(tmp_path, {"effort": {"default": "low", "lens": "high"}}))

        assert rc == 0
        assert _codes(payload, "warnings") == [("unknown_effort_key", "lens", "high")]
        assert payload["effort"] == {phase: "low" for phase in PHASES}


class TestParallelCases:
    TIER = "testing.parallel_cases"

    @pytest.mark.parametrize("payload", [None, {}, {"testing": {}}])
    def test_R2_T1_without_the_setting_the_value_is_3(self, bookkeeping_modules, tmp_path, capsys, payload) -> None:
        config = tmp_path / "absent.json" if payload is None else _config(tmp_path, payload)

        rc, result = _run(bookkeeping_modules, capsys, "claude-code", config)

        assert rc == 0 and result["ok"] is True
        assert result["testing"] == {"parallel_cases": 3}
        assert result["warnings"] == [] and result["errors"] == []

    @pytest.mark.parametrize("value", [1, 2, 3, 4])
    def test_R2_T2_one_to_four_are_accepted(self, bookkeeping_modules, tmp_path, capsys, value) -> None:
        rc, result = _run(bookkeeping_modules, capsys, "claude-code",
                          _config(tmp_path, {"testing": {"parallel_cases": value}}))

        assert rc == 0 and result["testing"] == {"parallel_cases": value}

    def _refused(self, mods, capsys, tmp_path, value) -> None:
        rc, result = _run(mods, capsys, "claude-code", _config(tmp_path, {"testing": {"parallel_cases": value}}))

        assert rc == 2 and result["ok"] is False
        assert _codes(result) == [("invalid_parallel_cases", self.TIER, value)]

    @pytest.mark.parametrize("value", [0, 5, -1])
    def test_R2_T3_an_integer_out_of_range_is_refused(self, bookkeeping_modules, tmp_path, capsys, value) -> None:
        self._refused(bookkeeping_modules, capsys, tmp_path, value)

    def test_R2_T4_a_boolean_is_refused(self, bookkeeping_modules, tmp_path, capsys) -> None:
        self._refused(bookkeeping_modules, capsys, tmp_path, True)

    @pytest.mark.parametrize("value", ["3", 3.0, None])
    def test_R2_T5_a_string_a_float_and_null_are_refused(self, bookkeeping_modules, tmp_path, capsys, value) -> None:
        self._refused(bookkeeping_modules, capsys, tmp_path, value)

    @pytest.mark.parametrize("value", [3, ["parallel_cases"], "3", None])
    def test_R2_T6_a_testing_value_that_is_not_an_object_is_refused(
        self, bookkeeping_modules, tmp_path, capsys, value
    ) -> None:
        rc, result = _run(bookkeeping_modules, capsys, "claude-code", _config(tmp_path, {"testing": value}))

        assert rc == 2 and result["ok"] is False
        assert [entry["code"] for entry in result["errors"]] == ["invalid_testing"]

    def test_R2_T7_an_unknown_key_is_a_warning(self, bookkeeping_modules, tmp_path, capsys) -> None:
        rc, result = _run(bookkeeping_modules, capsys, "claude-code",
                          _config(tmp_path, {"testing": {"parallel_cases": 2, "paralel": 4}}))

        assert rc == 0 and result["testing"] == {"parallel_cases": 2}
        assert [(entry["code"], entry["value"]) for entry in result["warnings"]] == [("unknown_testing_key", 4)]

    def test_R2_T8_a_bad_value_is_reported_beside_another_bad_setting(
        self, bookkeeping_modules, tmp_path, capsys
    ) -> None:
        _, result = _run(bookkeeping_modules, capsys, "claude-code",
                         _config(tmp_path, {"lens_waves": 3, "testing": {"parallel_cases": 5}}))

        assert {entry["code"] for entry in result["errors"]} == {"invalid_lens_waves", "invalid_parallel_cases"}

    def test_R2_T9_the_models_record_ends_with_testing(self, bookkeeping_modules, tmp_path) -> None:
        models = bookkeeping_modules.models

        record = models.models_record(
            models.resolve_models("claude-code", _config(tmp_path, {"testing": {"parallel_cases": 2}})))

        assert list(record) == ["client", "config", "config_found", "tiers", "lens_waves", "cross_check_enabled",
                                "effort", "testing"]
        assert record["testing"] == {"parallel_cases": 2}

    def test_R2_T12_the_shipped_example_holds_and_explains_the_block(self) -> None:
        example = json.loads(CONFIG_EXAMPLE.read_text(encoding="utf-8"))

        assert example["testing"] == {"parallel_cases": 3}
        assert "testing" in example["_doc"] and "parallel_cases" in example["_doc"]

    def test_R2_T14_the_antigravity_example_resolves_to_3(self, bookkeeping_modules, capsys) -> None:
        assert "testing" in json.loads(AGY_EXAMPLE.read_text(encoding="utf-8"))

        rc, result = _run(bookkeeping_modules, capsys, "agy", AGY_EXAMPLE)

        assert rc == 0 and result["testing"] == {"parallel_cases": 3}
