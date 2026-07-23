#!/usr/bin/env bash
set -Eeuo pipefail

PROJECT_ROOT="${1:-$(pwd)}"
PACKAGE_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BACKUP_DIR="${PROJECT_ROOT}/migration_backup_$(date +%Y%m%d_%H%M%S)"

mkdir -p "${BACKUP_DIR}"

backup_if_exists() {
    local relative="$1"
    if [[ -e "${PROJECT_ROOT}/${relative}" ]]; then
        mkdir -p "${BACKUP_DIR}/$(dirname "${relative}")"
        cp -a "${PROJECT_ROOT}/${relative}" "${BACKUP_DIR}/${relative}"
    fi
}

copy_file() {
    local relative="$1"
    mkdir -p "${PROJECT_ROOT}/$(dirname "${relative}")"
    cp "${PACKAGE_ROOT}/${relative}" "${PROJECT_ROOT}/${relative}"
    echo "Instalado: ${relative}"
}

backup_if_exists "src/goes_service/adapters/providers/__init__.py"

copy_file "src/goes_service/adapters/providers/native.py"
copy_file "src/goes_service/adapters/providers/__init__.py"
copy_file "src/goes_service/application/download_factory.py"
copy_file "tests/unit/test_native_download_provider.py"
copy_file "tests/unit/test_download_factory.py"
copy_file "config/provider.native_noaa.example.yaml"
copy_file "config/paths.native.example.yaml"

echo
echo "No se reemplazó automáticamente settings.yaml."
echo "Integre los bloques YAML de ejemplo conservando workflow, products,"
echo "publishers y retention."
echo
echo "Respaldo: ${BACKUP_DIR}"
echo "Siguiente paso: editar application/container.py según INTEGRATION.md"
