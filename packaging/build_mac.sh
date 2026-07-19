#!/bin/sh
# Build the macOS desktop app. Result: dist/Download Web Media.app
set -e
cd "$(dirname "$0")/.."
PYTHON="${PYTHON:-.venv/bin/python}"
if [ ! -x "$PYTHON" ]; then
  PYTHON=python3
fi
"$PYTHON" -m pip install -r requirements.txt -r requirements-desktop.txt
"$PYTHON" -m PyInstaller --noconfirm desktop.spec
echo "Built: dist/Download Web Media.app"
