#!/usr/bin/env bash
set -euo pipefail
ROOT=$(basename "$PWD")
cd ..
zip -qr "${ROOT}.zip" "$ROOT" -x '*/.venv/*' '*/__pycache__/*' '*/.pytest_cache/*' '*/runtime/*' '*/logs/*'
