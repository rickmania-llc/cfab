"""index.json carries no machine path in its schema docs, and remote URLs lose their credentials."""

from __future__ import annotations

from pathlib import Path

import pytest

CFAB_ROOT = Path(__file__).resolve().parents[2]
SCHEMA_COPIES = [
    "deploy/cfab/templates/meta/project-index-schema.md",
]


def _text(rel: str) -> str:
    return (CFAB_ROOT / rel).read_text(encoding="utf-8")


@pytest.mark.parametrize("rel", SCHEMA_COPIES)
def test_R13_T1_schema_copies_show_no_path_key(rel: str) -> None:
    assert '"path":' not in _text(rel)


@pytest.mark.parametrize("rel", SCHEMA_COPIES)
def test_R13_T2_schema_field_table_lists_no_path(rel: str) -> None:
    assert not [line for line in _text(rel).splitlines() if line.startswith("| `path` |")]


@pytest.mark.parametrize("url, expected", [
    ("https://user:token@github.com/acme/alpha.git", "https://github.com/acme/alpha.git"),
    ("https://token@github.com/acme/beta.git", "https://github.com/acme/beta.git"),
    ("http://u:p@host:8443/x.git", "http://host:8443/x.git"),
    ("HTTPS://u:p@host/x.git", "https://host/x.git"),
    ("https://host/x.git", "https://host/x.git"),
    ("git@github.com:acme/gamma.git", "git@github.com:acme/gamma.git"),
    ("ssh://git@host/x.git", "ssh://git@host/x.git"),
])
def test_R13_git_remote_sanitizer_matches_cfab_cli(url: str, expected: str) -> None:
    from cfab_cli.engine.path_migration import sanitize_remote_url

    assert sanitize_remote_url(url) == expected
