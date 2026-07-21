#!/usr/bin/env bash
set -euo pipefail
SOURCE=${1:-/home/ws-modelamiento/Produccion/Process_GOES}
DEST=${2:-$(pwd)/assets/legacy}
mkdir -p "$DEST"
for item in remap.py Shapefiles Logos Colortables Labels; do
  if [[ -e "$SOURCE/$item" ]]; then cp -a "$SOURCE/$item" "$DEST/"; fi
done
printf 'Assets importados desde %s hacia %s\n' "$SOURCE" "$DEST"
