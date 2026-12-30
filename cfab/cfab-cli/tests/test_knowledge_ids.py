"""An id that is not a plain name never becomes a path."""

import json

import pytest
from click.testing import CliRunner

from cfab_cli.cli import cli

CALLS = [
    ["index", "update-codemap", "{id}", "."],
    ["index", "refine-codemap", "{id}", "."],
    ["index", "prune-codemap", "{id}", "src"],
    ["system", "add", "{id}", "orders"],
    ["system", "add", "shop", "{id}"],
    ["system", "refine", "{id}", "orders"],
    ["system", "refine", "shop", "{id}"],
    ["system", "sync", "{id}", "orders"],
    ["system", "sync", "shop", "{id}"],
    ["system", "delete", "{id}", "orders"],
    ["system", "delete", "shop", "{id}"],
    ["candidate", "explore", "{id}"],
    ["candidate", "remove", "{id}", "orders"],
    ["testconfig", "set", "{id}", "--config-file", "-"],
    ["integration", "add", "{id}", "--projects", "a,b", "--type", "custom", "--status", "active"],
    ["integration", "refine", "{id}"],
    ["integration", "sync", "{id}"],
    ["integration", "delete", "{id}"],
]


def tree(root):
    return {str(path.relative_to(root)): path.read_bytes() if path.is_file() else None for path in root.rglob("*")}


@pytest.mark.parametrize("call", CALLS, ids=lambda call: " ".join(call[:4]))
@pytest.mark.parametrize("kind", ["climbs", "absolute"])
def test_an_id_that_leaves_the_store_is_refused(tmp_path, monkeypatch, call, kind):
    store, outside = tmp_path / "store", tmp_path / "outside"
    (store / "knowledge" / "projects" / "shop" / "systems").mkdir(parents=True)
    (outside / "code-map" / "src").mkdir(parents=True)
    (outside / "code-map" / "src" / "index.md").write_text("keep")
    (tmp_path / "outside.md").write_text("keep")
    monkeypatch.setenv("CFAB_DIR", str(store))
    bad = str(outside) if kind == "absolute" else "../../../outside"
    before = tree(tmp_path)
    done = CliRunner().invoke(cli, [each.format(id=bad) for each in call], input="# Body\n", obj={"cfab_dir": store})
    answer = json.loads(done.stdout)
    assert done.exit_code == 1 and answer["ok"] is False
    assert answer["verb"] == " ".join(call[:2])
    assert answer["error"]["code"] == "VALIDATION_ERROR" and answer["error"]["details"]["reason"] == "invalid_id"
    assert {k: v for k, v in tree(tmp_path).items() if k.startswith("outside")} == {k: v for k, v in before.items() if k.startswith("outside")}
