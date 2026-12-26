#!/usr/bin/env bash
# Entry of the freeze container: install the snapshot's CLI, freeze it, add the model, then check the folder.
# Mounts: /src the build folder (read-only), /out the frozen folder, /model-cache the model cache.
# Usage: freeze.sh VERSION COMMIT
set -euo pipefail
unset PYTHONPATH
export PYTHONDONTWRITEBYTECODE=1

VERSION="$1"; COMMIT="$2"
HOME="$(mktemp -d)"; export HOME
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK" "$HOME"' EXIT

# pip builds a local project inside its source folder, so it installs from a copy; the three folders
# sit side by side so the payload and branch-lib links resolve.
mkdir -p "$WORK/cfab"
cp -a /src/cfab/cfab-cli /src/cfab/branch-lib /src/cfab/deploy "$WORK/cfab/"
echo "==> Installing the CLI into the freeze venv"
/opt/venv/bin/pip install --quiet --no-cache-dir --disable-pip-version-check --no-deps --no-build-isolation \
  "$WORK/cfab/cfab-cli"
/opt/venv/bin/pip check
echo "==> Model cache"
/opt/venv/bin/cfab model fetch --dest /model-cache

echo "==> Freezing (PyInstaller)"
/opt/venv/bin/pyinstaller --clean --noconfirm --log-level WARN \
  --distpath "$WORK/dist" --workpath "$WORK/build" /src/packaging/freeze/cfab.spec
MODELS="$WORK/dist/cfab/_internal/cfab_cli/models/all-MiniLM-L6-v2"
mkdir -p "$MODELS"
cp /model-cache/model.onnx /model-cache/tokenizer.json /src/packaging/model/LICENSE /src/packaging/model/NOTICE "$MODELS/"

find /out -mindepth 1 -delete
cp -a "$WORK/dist/cfab/." /out/
/opt/venv/bin/python /src/packaging/freeze/python_licences.py --python-root /opt/python \
  --out /out/THIRD-PARTY-LICENSES.txt
echo "==> Checking the frozen folder"
bash /src/packaging/freeze/verify-bundle.sh /out "$VERSION" /src/packaging/tests/fixtures/knowledge "$COMMIT"
