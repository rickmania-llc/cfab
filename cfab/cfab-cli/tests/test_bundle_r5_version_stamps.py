"""Version stamps in the bundle manifest and the schema-bump comment."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.bundle_support import clean_bundle_env  # noqa: F401

pytestmark = pytest.mark.usefixtures("cfab_dir")

BUMP_LINE = (
    "# Bump on any change to the knowledge or planning JSON layout; whatever conversion the change "
    "needs must also run on imported bundles, not only on local stores."
)


def _build():
    from cfab_cli.engine import bundle

    return bundle.build_manifest(projects=[], integrations=[], planning={
        "epic_count": 0, "file_count": 0, "bytes": 0, "latest_updated_at": None,
    }, files={})


def test_R4_T1_fr5_manifest_versions_equal_constants():
    from cfab_cli import manifest, version

    built = _build()
    assert built.store_schema_version == manifest.STORE_SCHEMA_VERSION == 1
    assert built.cfab_version == manifest.CLI_VERSION == version.PRODUCT_VERSION


def test_R4_T2_fr5_patched_schema_constant_changes_manifest(monkeypatch):
    from cfab_cli import manifest

    monkeypatch.setattr(manifest, "STORE_SCHEMA_VERSION", 7)
    assert _build().store_schema_version == 7


def test_R4_T3_fr5_patched_cli_version_changes_manifest(monkeypatch):
    from cfab_cli import manifest

    monkeypatch.setattr(manifest, "CLI_VERSION", "9.9.9")
    assert _build().cfab_version == "9.9.9"


def test_R4_T4_fr5_schema_bump_comment_is_the_single_line():
    import cfab_cli.manifest as mod

    lines = Path(mod.__file__).read_text(encoding="utf-8").splitlines()
    index = next(i for i, line in enumerate(lines) if line.startswith("STORE_SCHEMA_VERSION"))
    comments = []
    for line in reversed(lines[:index]):
        if not line.startswith("#"):
            break
        comments.insert(0, line)
    assert comments == [BUMP_LINE]
    assert "The gateway-owned schema version." not in "\n".join(lines)


def test_R4_T5_fr5_schema_version_is_not_bumped():
    from cfab_cli import manifest

    assert manifest.STORE_SCHEMA_VERSION == 1
