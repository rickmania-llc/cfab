"""bundle_inputs.py: the payload data list and the hidden-import list the freeze uses."""

import ast
import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path

PACKAGING = Path(__file__).resolve().parents[1]
REPO = PACKAGING.parent
SOURCE = PACKAGING / "freeze" / "bundle_inputs.py"
FAKE_PAYLOAD = {
    "cfab/templates/factory/factory_bookkeeping/__init__.py": "",
    "cfab/templates/factory/factory_bookkeeping/state.py":
        "import json\nimport os\nfrom collections.abc import Mapping\n",
    "codex/deploy.py": "import hashlib\n",
    "BUILD.json": "{}\n",
    "claude-agents/a.md": "# a\n",
    "cfab/templates/factory/factory_bookkeeping/__pycache__/state.cpython-312.pyc": "",
    "codex/stray.pyc": "",
    "claude-agents/.pytest_cache/v/cache/nodeids": "[]\n",
}


def _load():
    spec = importlib.util.spec_from_file_location("bundle_inputs_under_test", str(SOURCE))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _write(root: Path, files: dict) -> Path:
    for rel, text in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return root


class Inputs(unittest.TestCase):
    def setUp(self):
        self.bundle = _load()
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.payload = _write(self.tmp / "payload", FAKE_PAYLOAD)

    def tearDown(self):
        self._tmp.cleanup()

    def _sources(self, *texts):
        paths = []
        for i, text in enumerate(texts):
            path = self.tmp / f"src{i}.py"
            path.write_text(text, encoding="utf-8")
            paths.append(path)
        return paths

    def _landed(self):
        return {f"{dest}/{Path(src).name}": src for src, dest in self.bundle.payload_datas(self.payload)}

    def test_R5_T1_payload_data_holds_every_payload_file(self):
        landed = self._landed()
        for rel in ("cfab/templates/factory/factory_bookkeeping/__init__.py",
                    "cfab/templates/factory/factory_bookkeeping/state.py",
                    "codex/deploy.py", "BUILD.json", "claude-agents/a.md"):
            self.assertIn(f"cfab_cli/payload/{rel}", landed)
            self.assertEqual(Path(landed[f"cfab_cli/payload/{rel}"]), self.payload / rel)

    def test_R5_T2_payload_data_leaves_out_caches(self):
        for src, dest in self.bundle.payload_datas(self.payload):
            for text in (src, dest):
                self.assertNotIn("__pycache__", text)
                self.assertNotIn(".pytest_cache", text)
            self.assertFalse(src.endswith(".pyc"), src)
            self.assertFalse(dest.endswith(".pyc"), dest)

    def test_R5_T3_hidden_imports_hold_the_stdlib_modules_the_sources_import(self):
        names = self.bundle.hidden_imports(self.bundle.payload_sources(self.payload))
        for name in ("json", "os", "collections.abc", "hashlib"):
            self.assertIn(name, names)

    def test_R5_T4_tomllib_is_always_listed(self):
        self.assertIn("tomllib", self.bundle.hidden_imports(self._sources("import json\n")))

    def test_R5_T5_bookkeeping_and_relative_imports_are_never_listed(self):
        names = self.bundle.hidden_imports(self._sources(
            "from . import state\nfrom .state import load\nimport factory_bookkeeping\nimport factory_bookkeeping.state\n"))
        for name in names:
            self.assertFalse(name.startswith("factory_bookkeeping"), name)
            self.assertFalse(name.startswith("."), name)
        self.assertNotIn("state", names)
        self.assertNotIn("load", names)

    def test_R5_T6_third_party_modules_are_not_listed(self):
        names = self.bundle.hidden_imports(self._sources("import yaml\nfrom click import echo\n"))
        self.assertNotIn("yaml", names)
        self.assertNotIn("click", names)

    def test_R5_T7_imports_inside_a_function_or_under_a_condition_are_listed(self):
        names = self.bundle.hidden_imports(self._sources(
            "def f():\n    import uuid\n",
            "import sys\nif sys.version_info >= (3, 11):\n    import tomllib\n",
            "try:\n    import fcntl\nexcept ImportError:\n    pass\n"))
        for name in ("uuid", "tomllib", "fcntl"):
            self.assertIn(name, names)

    def test_R5_T8_a_module_imported_by_several_sources_is_listed_once(self):
        names = self.bundle.hidden_imports(self._sources("import json\n", "import json\n", "import json\n"))
        self.assertEqual(names.count("json"), 1)

    def test_R5_T9_the_real_payload_sources_give_the_listed_modules(self):
        deploy = REPO / "cfab" / "deploy"
        sources = [p for p in (deploy / "cfab/templates/factory/factory_bookkeeping").rglob("*.py")
                   if "__pycache__" not in p.parts] + [deploy / "codex/deploy.py"]
        names = self.bundle.hidden_imports(sources)
        for name in ("argparse", "collections.abc", "contextlib", "copy", "datetime", "errno", "fcntl", "hashlib",
                     "html", "json", "logging", "math", "os", "pathlib", "re", "shutil", "stat", "subprocess",
                     "sys", "tempfile", "time", "tomllib", "typing", "uuid"):
            self.assertIn(name, names)
        self.assertFalse([n for n in names if n.startswith("factory_bookkeeping")])

    def test_R5_T10_bundle_inputs_imports_only_the_standard_library(self):
        tree = ast.parse(SOURCE.read_text(encoding="utf-8"))
        tops = set()
        for node in tree.body:
            if isinstance(node, ast.Import):
                tops.update(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.level == 0:
                tops.add(node.module.split(".")[0])
        self.assertTrue(tops)
        self.assertEqual(sorted(t for t in tops if t not in sys.stdlib_module_names), [])
        self.assertNotIn("PyInstaller", tops)

    def test_R5_T15_payload_sources_finds_bookkeeping_and_the_adapter_only(self):
        rels = sorted(p.relative_to(self.payload).as_posix() for p in self.bundle.payload_sources(self.payload))
        self.assertEqual(rels, ["cfab/templates/factory/factory_bookkeeping/__init__.py",
                                "cfab/templates/factory/factory_bookkeeping/state.py", "codex/deploy.py"])


if __name__ == "__main__":
    unittest.main()
