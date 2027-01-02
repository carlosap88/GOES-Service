#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."

PREFIX=/opt/goes-service
CONFIG=/etc/goes-service/settings.yaml
STATE=/var/lib/goes-service
USER_NAME=${GOES_USER:-ws-modelamiento}
PYTHON=$(command -v "${GOES_PYTHON:-python3}")
GROUP_NAME=$(id -gn "$USER_NAME")
REVISION=$(git rev-parse HEAD)
SHORT_REVISION=$(git rev-parse --short HEAD)
VERSION=$(git show HEAD:VERSION)
RELEASE="$PREFIX/releases/$VERSION-$SHORT_REVISION"

sudo install -d -m 0755 "$PREFIX/releases" /etc/goes-service
sudo install -d -m 0750 -o "$USER_NAME" -g "$GROUP_NAME" "$STATE"
if ! sudo test -f "$RELEASE/.installed"; then
    # Never replace a release directory that might be in use.
    if ! sudo mkdir "$RELEASE"; then
        printf 'Revise la instalación incompleta en %s antes de reintentar.\n' "$RELEASE" >&2
        exit 1
    fi
    install_release() {
        git archive "$REVISION" | sudo tar -x -C "$RELEASE"
        sudo "$PYTHON" -m venv "$RELEASE/.venv"
        sudo "$RELEASE/.venv/bin/python" -m pip install "$RELEASE[aws,science,dropbox]"
        sudo "$RELEASE/.venv/bin/goes-service" --config "$RELEASE/config/settings.example.yaml" config-check
        sudo touch "$RELEASE/.installed"
    }
    trap 'sudo rm -rf -- "$RELEASE"' EXIT
    install_release
    trap - EXIT
fi

if ! sudo test -e "$CONFIG"; then
    sed -e "s|\./runtime/|$STATE/runtime/|g" \
        -e "s|\./data/|$STATE/data/|g" \
        -e "s|\./logs|$STATE/logs|g" \
        -e "s|\./assets|$PREFIX/current/assets|g" \
        -e "s|directory: \./domains|directory: $PREFIX/current/config/domains|" \
        -e "/^service:/a\  project_root: $PREFIX/current" \
        "$RELEASE/config/settings.example.yaml" |
        sudo install -m 0640 -g "$GROUP_NAME" /dev/stdin "$CONFIG"
fi

for unit in "$RELEASE"/systemd/*.service; do
    sed -e "s/^User=.*/User=$USER_NAME/" -e "s/^Group=.*/Group=$GROUP_NAME/" "$unit" |
        sudo install -m 0644 /dev/stdin "/etc/systemd/system/$(basename "$unit")"
done
sudo install -m 0644 "$RELEASE"/systemd/*.timer /etc/systemd/system/
sudo ln -sfnT "$RELEASE" "$PREFIX/current"
sudo systemctl daemon-reload
printf 'Instalado %s. Revise %s antes de habilitar los timers.\n' "$RELEASE" "$CONFIG"
