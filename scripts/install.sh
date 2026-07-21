#!/usr/bin/env bash
set -euo pipefail
VERSION=2.0.0
PREFIX=/opt/goes-service
USER_NAME=${GOES_USER:-ws-modelamiento}
RELEASE="$PREFIX/releases/$VERSION"
sudo mkdir -p "$PREFIX/releases" /etc/goes-service
sudo rsync -a --delete ./ "$RELEASE/"
sudo python3 -m venv "$RELEASE/.venv"
sudo "$RELEASE/.venv/bin/pip" install -e "$RELEASE"
sudo ln -sfn "$RELEASE" "$PREFIX/current"
sudo cp systemd/*.service systemd/*.timer /etc/systemd/system/
sudo cp -n config/settings.example.yaml /etc/goes-service/settings.yaml || true
sudo chown -R "$USER_NAME":"$USER_NAME" "$PREFIX" /etc/goes-service
sudo systemctl daemon-reload
printf 'Instalado. Revise /etc/goes-service/settings.yaml; no se activaron timers.\n'
