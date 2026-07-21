#!/usr/bin/env bash
set -euo pipefail
python3 -m venv .venv
. .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -e '.[dev]'
cp -n config/settings.example.yaml config/settings.yaml || true
mkdir -p data/{input,output,cache,temp,published} runtime/state/{READY,PROCESSING,DONE,ERROR} logs assets/legacy
printf 'Bootstrap completado. Ejecute: . .venv/bin/activate && goes-service doctor\n'
