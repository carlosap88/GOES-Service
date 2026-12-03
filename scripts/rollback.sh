#!/usr/bin/env bash
set -euo pipefail
TARGET=${1:?Uso: rollback.sh VERSION-REVISION}
if [[ ! "$TARGET" =~ ^[[:alnum:]._-]+$ || "$TARGET" == "." || "$TARGET" == ".." ]]; then
    printf 'Identificador de release inválido.\n' >&2
    exit 1
fi
RELEASE="/opt/goes-service/releases/$TARGET"
sudo test -x "$RELEASE/.venv/bin/goes-service"
sudo ln -sfnT "$RELEASE" /opt/goes-service/current
printf 'Release activo: %s.\n' "$RELEASE"
