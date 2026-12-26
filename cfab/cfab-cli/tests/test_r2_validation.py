"""Tests for R2: Schema / validation layer."""

from __future__ import annotations

import pytest

from cfab_cli.validation.schemas import (
    validate_timestamp,
    validate_rd_slug,
    validate_rd_slug_and_path,
    validate_artifact,
    FeatureModel,
    EpicsRegistryModel,
    QuestModel,
)
from cfab_cli.validation.errors import ValidationError


class TestTimestampValidator:
    """Strict ISO 8601 timestamp validation."""

    def test_valid_timestamp(self) -> None:
        assert validate_timestamp("2026-03-20T15:30:00Z") == "2026-03-20T15:30:00Z"

    def test_valid_midnight(self) -> None:
        assert validate_timestamp("2026-03-20T00:00:00Z") == "2026-03-20T00:00:00Z"

    def test_valid_last_second(self) -> None:
        """T23:59:59Z must be accepted."""
        assert validate_timestamp("2026-03-20T23:59:59Z") == "2026-03-20T23:59:59Z"

    def test_t24_rejected(self) -> None:
        """T24:00:00Z is INVALID per schemas.md."""
        with pytest.raises(ValidationError) as exc_info:
            validate_timestamp("2026-03-20T24:00:00Z")
        assert "24" in str(exc_info.value)

    def test_missing_z_suffix_rejected(self) -> None:
        """Z suffix is required."""
        with pytest.raises(ValidationError):
            validate_timestamp("2026-03-20T15:30:00")

    def test_wrong_format_rejected(self) -> None:
        with pytest.raises(ValidationError):
            validate_timestamp("20260320T153000Z")

    def test_non_string_rejected(self) -> None:
        with pytest.raises(ValidationError):
            validate_timestamp(1234567890)  # type: ignore


class TestRdSlugValidator:
    """RD slug regex: ^[0-9]+-[a-z][a-z0-9-]*$"""

    def test_valid_slug(self) -> None:
        assert validate_rd_slug("1-my-rd") == "1-my-rd"
        assert validate_rd_slug("10-inventory-service") == "10-inventory-service"

    def test_valid_slug_alphanumeric(self) -> None:
        assert validate_rd_slug("2-backend-v2") == "2-backend-v2"

    def test_invalid_no_order(self) -> None:
        with pytest.raises(ValidationError):
            validate_rd_slug("my-rd")

    def test_invalid_uppercase(self) -> None:
        with pytest.raises(ValidationError):
            validate_rd_slug("1-MyRD")

    def test_invalid_starts_with_digit_after_dash(self) -> None:
        """Second segment must start with a lowercase letter."""
        with pytest.raises(ValidationError):
            validate_rd_slug("1-2-rd")


class TestRdSlugAndPath:
    """Path correspondence: path must equal rds/{slug}.md."""

    def test_valid_path(self) -> None:
        validate_rd_slug_and_path("1-backend", "rds/1-backend.md")  # should not raise

    def test_path_mismatch(self) -> None:
        with pytest.raises(ValidationError):
            validate_rd_slug_and_path("1-backend", "rds/1-frontend.md")


class TestFeatureModel:
    """Feature.json schema validation including 1-RD-1-Plan FK."""

    def _base_feature(self) -> dict:
        return {
            "slug": "my-feature",
            "name": "My Feature",
            "status": "defined",
            "type": "standard",
            "created_at": "2026-01-01T00:00:00Z",
            "updated_at": "2026-01-01T00:00:00Z",
            "quest_refs": [],
            "rds": [],
            "plans": [],
        }

    def test_valid_feature(self) -> None:
        feature = validate_artifact(FeatureModel, self._base_feature(), "feature.json")
        assert feature.slug == "my-feature"

    def test_invalid_status(self) -> None:
        data = self._base_feature()
        data["status"] = "not-a-real-status"
        with pytest.raises(ValidationError):
            validate_artifact(FeatureModel, data)

    def test_invalid_type(self) -> None:
        data = self._base_feature()
        data["type"] = "unknown-type"
        with pytest.raises(ValidationError):
            validate_artifact(FeatureModel, data)

    def test_rd_order_uniqueness(self) -> None:
        """Two RDs with the same order number should fail."""
        data = self._base_feature()
        data["status"] = "rds_complete"
        data["rds"] = [
            {"slug": "1-backend", "name": "N", "scope": "s", "status": "complete",
             "path": "rds/1-backend.md", "created_at": "2026-01-01T00:00:00Z", "updated_at": "2026-01-01T00:00:00Z"},
            {"slug": "1-frontend", "name": "N", "scope": "s", "status": "complete",
             "path": "rds/1-frontend.md", "created_at": "2026-01-01T00:00:00Z", "updated_at": "2026-01-01T00:00:00Z"},
        ]
        with pytest.raises(ValidationError):
            validate_artifact(FeatureModel, data)

    def test_plan_rd_slug_fk_violation(self) -> None:
        """Plan references unknown rd_slug → FK violation."""
        data = self._base_feature()
        data["status"] = "complete"
        data["rds"] = [
            {"slug": "1-backend", "name": "N", "scope": "s", "status": "complete",
             "path": "rds/1-backend.md", "created_at": "2026-01-01T00:00:00Z", "updated_at": "2026-01-01T00:00:00Z"},
        ]
        data["plans"] = [
            {"slug": "2-other-plan", "name": "N", "rd_slug": "2-other", "status": "complete",
             "path": "plans/2-other-plan.md", "created_at": "2026-01-01T00:00:00Z", "updated_at": "2026-01-01T00:00:00Z"},
        ]
        with pytest.raises(ValidationError):
            validate_artifact(FeatureModel, data)

    def test_one_rd_one_plan_violation(self) -> None:
        """Two plans for the same RD → 1-RD-1-Plan violation."""
        data = self._base_feature()
        data["status"] = "complete"
        data["rds"] = [
            {"slug": "1-backend", "name": "N", "scope": "s", "status": "complete",
             "path": "rds/1-backend.md", "created_at": "2026-01-01T00:00:00Z", "updated_at": "2026-01-01T00:00:00Z"},
        ]
        data["plans"] = [
            {"slug": "1-backend-plan", "name": "N", "rd_slug": "1-backend", "status": "complete",
             "path": "plans/1-backend-plan.md", "created_at": "2026-01-01T00:00:00Z", "updated_at": "2026-01-01T00:00:00Z"},
            {"slug": "1-backend-plan-v2", "name": "N", "rd_slug": "1-backend", "status": "complete",
             "path": "plans/1-backend-plan-v2.md", "created_at": "2026-01-01T00:00:00Z", "updated_at": "2026-01-01T00:00:00Z"},
        ]
        with pytest.raises(ValidationError):
            validate_artifact(FeatureModel, data)

    def test_stories_field_ignored(self) -> None:
        """GAP-V2: 'stories' field must NOT be honored — only 'requirements'."""
        # A feature with a 'stories' key in plans[] should still validate if
        # 'requirements' is present (or absent). The validator should not fail
        # on the presence of a 'stories' key (extra='allow'), and should not
        # require 'stories'.
        data = self._base_feature()
        data["status"] = "rds_complete"
        data["rds"] = [
            {"slug": "1-backend", "name": "N", "scope": "s", "status": "complete",
             "path": "rds/1-backend.md", "created_at": "2026-01-01T00:00:00Z", "updated_at": "2026-01-01T00:00:00Z"},
        ]
        data["plans"] = [
            # Has 'stories' (stale) AND 'requirements' (live truth)
            {"slug": "1-backend-plan", "name": "N", "rd_slug": "1-backend", "status": "complete",
             "path": "plans/1-backend-plan.md", "requirements": 5, "stories": 5,
             "created_at": "2026-01-01T00:00:00Z", "updated_at": "2026-01-01T00:00:00Z"},
        ]
        # Should not raise
        validate_artifact(FeatureModel, data)

    def test_gap_v1_footer_mislabel_does_not_fail(self) -> None:
        """GAP-V1: schemas.md v1.5 footer mislabel must not cause validation failure."""
        # The validator does NOT consume schemas.md at runtime, so the footer
        # mislabel is simply irrelevant. We assert the validator doesn't fail
        # on any feature field because of it (no-op test, but documents intent).
        data = self._base_feature()
        validate_artifact(FeatureModel, data)  # should not raise

    def test_missing_required_field(self) -> None:
        """Missing required field raises ValidationError."""
        data = self._base_feature()
        del data["slug"]
        with pytest.raises(ValidationError):
            validate_artifact(FeatureModel, data)

    def test_invalid_layer_enum(self) -> None:
        """Invalid RD layer raises ValidationError."""
        data = self._base_feature()
        data["status"] = "rds_complete"
        data["rds"] = [
            {"slug": "1-backend", "name": "N", "scope": "s", "status": "complete",
             "layer": "invalid-layer", "path": "rds/1-backend.md",
             "created_at": "2026-01-01T00:00:00Z", "updated_at": "2026-01-01T00:00:00Z"},
        ]
        with pytest.raises(ValidationError):
            validate_artifact(FeatureModel, data)

    def test_validation_failure_leaves_store_unchanged(self, cfab_dir, tmp_path) -> None:
        """A validation failure inside a transaction leaves the store byte-unchanged."""
        from cfab_cli.engine.transaction import Transaction
        from cfab_cli.validation.errors import ValidationError as VE

        marker = cfab_dir / "sentinel.json"
        marker.write_text('{"original": true}\n', encoding="utf-8")

        with pytest.raises(VE):
            with Transaction(cfab_dir) as txn:
                txn.write_json(marker, {"modified": True})
                raise VE("injected failure")

        # Sentinel must be unchanged
        import json
        data = json.loads(marker.read_text())
        assert data == {"original": True}
