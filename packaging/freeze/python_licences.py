"""Write the licence texts of everything frozen into the CLI: the Python packages, Python itself and its libraries.

Runs in the freeze container. A package without a licence text stops the build rather than shipping without one.
"""

from __future__ import annotations

import argparse
import re
import sys
from importlib import metadata
from pathlib import Path

NOTICE_NAME = re.compile(r"(licen[cs]e|copying|notice|thirdpartynotices|authors)", re.IGNORECASE)
SOURCE_SUFFIXES = {".py", ".pyc", ".pyi", ".so", ".h"}
SKIPPED = {"pip", "cfab-cli"}
APACHE_TEXT = Path("/usr/share/common-licenses/Apache-2.0")
# Compiled into the standalone Python, or copied from Ubuntu by the freeze.
SYSTEM_PACKAGES = (
    "libbz2-1.0", "libedit2", "libexpat1", "libffi8", "libgcc-s1", "liblzma5", "libmpdec3", "libncursesw6",
    "libsqlite3-0", "libssl3", "libstdc++6", "libuuid1", "zlib1g",
)


def declared_licence(dist: metadata.Distribution) -> str:
    """The licence a package names in its metadata, in whichever of the three fields it uses."""
    meta = dist.metadata
    named = meta.get("License-Expression") or (meta.get("License") or "").strip().splitlines()[:1]
    if isinstance(named, list):
        named = named[0] if named else ""
    if not named:
        classifiers = [c.rsplit("::", 1)[1].strip() for c in meta.get_all("Classifier") or [] if c.startswith("License ::")]
        named = ", ".join(classifiers)
    return named


def notice_files(dist: metadata.Distribution) -> list[Path]:
    """Licence, notice and author files a package installed, those outside its dist-info folder included."""
    found = []
    for entry in dist.files or []:
        if NOTICE_NAME.search(entry.name) and entry.suffix not in SOURCE_SUFFIXES:
            path = Path(dist.locate_file(entry))
            if path.is_file():
                found.append(path)
    return sorted(found)


def package_section(dist: metadata.Distribution, apache_text: Path = APACHE_TEXT) -> str:
    """One package's heading and texts; raises LookupError when it has none and names no licence we hold."""
    name, licence = dist.metadata["Name"], declared_licence(dist)
    texts = [p.read_text(encoding="utf-8", errors="replace").strip() for p in notice_files(dist)]
    if not texts and "apache" in licence.lower():
        texts = [apache_text.read_text(encoding="utf-8").strip()]
    if not texts:
        raise LookupError(f"{name} {dist.version} ships no licence text (it declares {licence or 'nothing'!r})")
    return section(f"{name} {dist.version}" + (f" ({licence})" if licence else ""), texts)


def section(title: str, texts: list[str]) -> str:
    return "\n\n".join([f"{'=' * 80}\n{title}\n{'=' * 80}", *texts])


def installed() -> list[metadata.Distribution]:
    """Every package of this environment, build tools included: listing one too many is harmless."""
    dists = {d.metadata["Name"].lower(): d for d in metadata.distributions() if d.metadata["Name"].lower() not in SKIPPED}
    return [dists[name] for name in sorted(dists)]


def system_sections(doc_root: Path = Path("/usr/share/doc")) -> list[str]:
    """The Debian copyright file of each library; a missing one is an error, so the list cannot go stale unseen."""
    out = []
    for name in SYSTEM_PACKAGES:
        path = doc_root / name / "copyright"
        if not path.is_file():
            raise LookupError(f"{path} is missing: is {name} still installed in the freeze image?")
        out.append(section(f"{name} (library)", [path.read_text(encoding="utf-8", errors="replace").strip()]))
    return out


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--python-root", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        packages = [package_section(d) for d in installed()]
        python_text = next(args.python_root.glob("lib/python3.*/LICENSE.txt")).read_text(encoding="utf-8").strip()
        parts = [section("Python", [python_text]), *system_sections(), *packages]
    except (LookupError, StopIteration, OSError) as exc:
        print(f"error: {exc or 'the Python licence file was not found'}", file=sys.stderr)
        return 1
    intro = "The cfab command contains the software below, under these licences."
    args.out.write_text("\n\n\n".join([intro, *parts]) + "\n", encoding="utf-8")
    print(f"licence texts: Python, {len(SYSTEM_PACKAGES)} libraries, {len(packages)} packages")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
