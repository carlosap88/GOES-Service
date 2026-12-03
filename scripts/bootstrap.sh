#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."

"${GOES_PYTHON:-python3}" -m venv .venv
.venv/bin/python -m pip install -e '.[all]'
.venv/bin/goes-service --config config/settings.example.yaml config-check
printf 'Ejecute: .venv/bin/goes-service --config config/settings.example.yaml doctor\n'
