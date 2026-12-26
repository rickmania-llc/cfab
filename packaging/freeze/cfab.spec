# -*- mode: python -*-
# One-folder freeze of the installed cfab_cli, executable `cfab`. Run by freeze.sh inside the freeze image.
import os
import sys
from pathlib import Path

sys.path.insert(0, SPECPATH)
from bundle_inputs import hidden_imports, payload_datas, payload_sources  # noqa: E402
from PyInstaller.utils.hooks import collect_submodules  # noqa: E402

import cfab_cli  # noqa: E402

PAYLOAD = Path(cfab_cli.__file__).resolve().parent / "payload"

a = Analysis(
    [os.path.join(SPECPATH, "entry.py")],
    datas=payload_datas(PAYLOAD),
    hiddenimports=collect_submodules("cfab_cli", filter=lambda name: ".payload" not in name)
    + hidden_imports(payload_sources(PAYLOAD)),
    # Bookkeeping runs from the store's copy or the payload's data copy, never from one frozen into the archive.
    excludes=["factory_bookkeeping"],
)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="cfab", console=True, strip=False, upx=False)
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name="cfab")
