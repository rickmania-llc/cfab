"""The product version: read once from the package's own payload/BUILD.json, else the dev placeholder."""

from __future__ import annotations

import ast
import importlib.util
import json
import os
import re
import shutil
import sys
import tomllib
import types
from pathlib import Path

import pytest
from click.testing import CliRunner

CLI_ROOT = Path(__file__).resolve().parents[1]
VERSION_SRC = CLI_ROOT / "cfab_cli" / "version.py"
BUILD = {"version": "0.2.7", "commit": "0123456789abcdef0123456789abcdef01234567", "dirty": False,
         "built_at": "2026-11-15T10:00:00Z"}


class Product:
    """Imports the CLI afresh with its version module reading a payload folder under tmp_path."""

    def __init__(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        self.pkg = tmp_path / "package"
        self.payload = self.pkg / "payload"
        self.payload.mkdir(parents=True)
        self.mp = monkeypatch

    @property
    def build_file(self) -> Path:
        return self.payload / "BUILD.json"

    def write(self, data=None, raw: str | None = None) -> "Product":
        self.build_file.write_text(raw if raw is not None else json.dumps(data), encoding="utf-8")
        return self

    def load(self) -> types.ModuleType:
        # A copy of the real module beside this test's payload folder, imported as cfab_cli.version.
        import cfab_cli

        for name in list(sys.modules):
            if name.startswith("cfab_cli.") and not name.startswith("cfab_cli.branchlib"):
                self.mp.delitem(sys.modules, name)
                # `from cfab_cli import x` reads the package attribute before sys.modules.
                if name.count(".") == 1:
                    self.mp.delattr(cfab_cli, name.split(".", 1)[1], raising=False)
        copy = self.pkg / "version.py"
        shutil.copyfile(VERSION_SRC, copy)
        spec = importlib.util.spec_from_file_location("cfab_cli.version", copy)
        mod = importlib.util.module_from_spec(spec)
        self.mp.setitem(sys.modules, "cfab_cli.version", mod)
        spec.loader.exec_module(mod)
        self.mp.setattr(cfab_cli, "version", mod, raising=False)
        return mod


@pytest.fixture
def product(tmp_path, monkeypatch) -> Product:
    return Product(tmp_path, monkeypatch)


def _invoke(args):
    from cfab_cli.cli import cli

    return CliRunner().invoke(cli, args, obj={})


def _setup_check(payload: Path) -> dict:
    result = _invoke(["setup", "--check", "--payload", str(payload)])
    assert result.exit_code == 0, result.output
    return json.loads(result.stdout)["data"]


def _run_setup(payload: Path) -> None:
    result = _invoke(["setup", "--payload", str(payload)])
    assert result.exit_code == 0, result.output


def test_R2_T1_version_option_prints_the_stamped_version(product):
    product.write(BUILD).load()
    result = _invoke(["--version"])
    assert result.output == "cfab, version 0.2.7\n"
    assert result.exit_code == 0


def test_R2_T2_cli_version_equals_the_product_version(product):
    product.write(BUILD).load()
    from cfab_cli import manifest

    assert manifest.CLI_VERSION == "0.2.7"


def test_R2_T3_store_manifest_from_a_write_verb_carries_the_version(setup_account, product):
    product.write(BUILD).load()
    _run_setup(setup_account.small_payload())
    result = _invoke(["create-epic", "e1", "E1"])
    assert result.exit_code == 0, result.output
    store = setup_account.roots().store_path
    manifest = json.loads((store / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["cli_version"] == "0.2.7"


def test_R2_T4_export_manifest_carries_the_version(cfab_dir, product):
    product.write(BUILD).load()
    from cfab_cli.engine import bundle

    built = bundle.build_manifest(projects=[], integrations=[], planning={
        "epic_count": 0, "file_count": 0, "bytes": 0, "latest_updated_at": None,
    }, files={})
    assert built.cfab_version == "0.2.7"


def test_R2_T5_setup_record_carries_the_version(setup_account, product):
    product.write(BUILD).load()
    payload = setup_account.small_payload()
    _run_setup(payload)
    assert _setup_check(payload)["record"]["cli_version"] == "0.2.7"


def test_R2_T6_no_build_file_gives_the_dev_placeholder(product):
    product.load()
    result = _invoke(["--version"])
    assert result.output == "cfab, version 0.0.0.dev0\n"
    from cfab_cli import manifest

    assert manifest.CLI_VERSION == "0.0.0.dev0"


def test_R2_T7_no_build_file_setup_record_carries_the_placeholder(setup_account, product):
    product.load()
    payload = setup_account.small_payload()
    _run_setup(payload)
    assert _setup_check(payload)["record"]["cli_version"] == "0.0.0.dev0"


def test_R2_T20_no_build_file_store_manifest_carries_the_placeholder(setup_account, product):
    product.load()
    _run_setup(setup_account.small_payload())
    result = _invoke(["create-epic", "e1", "E1"])
    assert result.exit_code == 0, result.output
    store = setup_account.roots().store_path
    manifest = json.loads((store / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["cli_version"] == "0.0.0.dev0"


def test_R2_T21_no_build_file_export_manifest_carries_the_placeholder(cfab_dir, product):
    product.load()
    from cfab_cli.engine import bundle

    built = bundle.build_manifest(projects=[], integrations=[], planning={
        "epic_count": 0, "file_count": 0, "bytes": 0, "latest_updated_at": None,
    }, files={})
    assert built.cfab_version == "0.0.0.dev0"


def test_R2_T8_invalid_json_gives_the_placeholder_silently(product, capfd):
    mod = product.write(raw="{").load()
    assert mod.PRODUCT_VERSION == "0.0.0.dev0"
    captured = capfd.readouterr()
    assert captured.err == ""


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads a mode-000 file")
def test_R2_T9_unreadable_file_gives_the_placeholder(product):
    product.write(BUILD).build_file.chmod(0)
    try:
        mod = product.load()
    finally:
        product.build_file.chmod(0o644)
    assert mod.PRODUCT_VERSION == "0.0.0.dev0"


@pytest.mark.parametrize("raw", ['["0.2.7"]', '"0.2.7"'])
def test_R2_T10_a_file_that_is_not_an_object_gives_the_placeholder(product, raw):
    assert product.write(raw=raw).load().PRODUCT_VERSION == "0.0.0.dev0"


@pytest.mark.parametrize("data", [{"commit": "abc"}, {"version": ""}, {"version": 27}, {"version": None},
                                  {"version": ["0.2.7"]}])
def test_R2_T11_an_unusable_version_field_gives_the_placeholder(product, data):
    assert product.write(data).load().PRODUCT_VERSION == "0.0.0.dev0"


def test_R2_T12_payload_option_does_not_change_the_version(setup_account, product):
    product.write(BUILD).load()
    other = setup_account.small_payload("other-payload")
    (other / "BUILD.json").write_text(json.dumps({**BUILD, "version": "9.9.9"}), encoding="utf-8")
    _setup_check(other)
    assert _invoke(["--version"]).output == "cfab, version 0.2.7\n"
    from cfab_cli import manifest

    assert manifest.CLI_VERSION == "0.2.7"


def test_R2_T13_the_file_is_read_once_at_import(product):
    mod = product.write(BUILD).load()
    product.write({**BUILD, "version": "0.3.0"})
    assert mod.PRODUCT_VERSION == "0.2.7"


def test_R2_T14_reading_the_version_never_creates_the_file(product):
    product.load()
    _invoke(["--version"])
    assert not product.build_file.exists()


def test_R2_T15_user_agent_carries_the_version(product):
    product.write(BUILD).load()
    from cfab_cli.search import model_store

    assert model_store.user_agent() == "cfab-cli/0.2.7"


def test_R2_T16_user_agent_needs_no_package_metadata(product, monkeypatch):
    import importlib.metadata

    def missing(name):
        raise importlib.metadata.PackageNotFoundError(name)

    monkeypatch.setattr(importlib.metadata, "version", missing)
    product.write(BUILD).load()
    from cfab_cli.search import model_store

    assert model_store.user_agent() == "cfab-cli/0.2.7"


def test_R2_T17_user_agent_without_a_build_file_carries_the_placeholder(product):
    product.load()
    from cfab_cli.search import model_store

    assert model_store.user_agent() == "cfab-cli/0.0.0.dev0"


@pytest.mark.parametrize("name", ["cli.py", "manifest.py"])
def test_R2_T18_no_version_literal_remains(name):
    text = (CLI_ROOT / "cfab_cli" / name).read_text(encoding="utf-8")
    literals = {node.value for node in ast.walk(ast.parse(text))
                if isinstance(node, ast.Constant) and isinstance(node.value, str)
                and re.search(r"\d+\.\d+\.\d+", node.value)}
    assert "0.1.0" not in text
    assert literals <= {"0.0.0.dev0"}


def test_R2_T19_pyproject_version_is_the_placeholder():
    path = CLI_ROOT / "pyproject.toml"
    assert tomllib.loads(path.read_text(encoding="utf-8"))["project"]["version"] == "0.0.0.dev0"
    assert "0.1.0" not in path.read_text(encoding="utf-8")


def test_R2_T22_the_real_version_module_reads_its_own_payload_folder():
    from cfab_cli import version

    assert version.PAYLOAD_DIR == VERSION_SRC.parent / "payload"


@pytest.mark.parametrize("raw, expected", [
    (None, "0.0.0.dev0"), ("{", "0.0.0.dev0"), ('["0.2.7"]', "0.0.0.dev0"), ('{"version": 27}', "0.0.0.dev0"),
    ('{"version": ""}', "0.0.0.dev0"), (json.dumps(BUILD), "0.2.7"),
])
def test_R2_T23_read_product_version_on_each_kind_of_file(tmp_path, raw, expected):
    from cfab_cli import version

    if raw is not None:
        (tmp_path / "BUILD.json").write_text(raw, encoding="utf-8")
    assert version.read_product_version(tmp_path) == expected
