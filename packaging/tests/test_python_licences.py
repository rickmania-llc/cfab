"""python_licences.py: which texts each frozen package contributes, and when the build must stop."""

import importlib.util
import tempfile
import unittest
from importlib import metadata
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1] / "freeze" / "python_licences.py"


def _load():
    spec = importlib.util.spec_from_file_location("python_licences_under_test", str(SOURCE))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class PythonLicences(unittest.TestCase):
    def setUp(self):
        self.licences = _load()
        self._tmp = tempfile.TemporaryDirectory()
        self.site = Path(self._tmp.name)
        self.apache = self.site / "Apache-2.0"
        self.apache.write_text("the Apache text\n", encoding="utf-8")

    def tearDown(self):
        self._tmp.cleanup()

    def _package(self, header: str, files: dict) -> metadata.Distribution:
        info = self.site / "demo-1.0.dist-info"
        paths = {"demo-1.0.dist-info/METADATA": f"Metadata-Version: 2.1\nName: demo\nVersion: 1.0\n{header}\n", **files}
        for rel, text in paths.items():
            (self.site / rel).parent.mkdir(parents=True, exist_ok=True)
            (self.site / rel).write_text(text, encoding="utf-8")
        (info / "RECORD").write_text("".join(f"{rel},,\n" for rel in paths), encoding="utf-8")
        return metadata.Distribution.at(info)

    def _section(self, dist):
        return self.licences.package_section(dist, self.apache)

    def test_texts_inside_and_outside_the_metadata_folder_are_included(self):
        text = self._section(self._package("License-Expression: MIT", {
            "demo-1.0.dist-info/licenses/LICENSE": "text of demo",
            "demo/ThirdPartyNotices.txt": "notices of demo",
            "demo/licenses.py": "not_this = 1",
        }))
        self.assertIn("demo 1.0 (MIT)", text)
        self.assertIn("text of demo", text)
        self.assertIn("notices of demo", text)
        self.assertNotIn("not_this", text)

    def test_an_apache_package_without_a_text_gets_the_standard_one(self):
        for header in ("License: Apache 2.0", "License-Expression: Apache-2.0",
                       "Classifier: License :: OSI Approved :: Apache Software License"):
            with self.subTest(header=header):
                self.assertIn("the Apache text", self._section(self._package(header, {})))

    def test_any_other_package_without_a_text_is_an_error(self):
        with self.assertRaisesRegex(LookupError, "demo 1.0 ships no licence text"):
            self._section(self._package("License: MIT", {}))

    def test_a_library_without_its_copyright_file_is_an_error(self):
        with self.assertRaisesRegex(LookupError, "is missing"):
            self.licences.system_sections(self.site)


if __name__ == "__main__":
    unittest.main()
