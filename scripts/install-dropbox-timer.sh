#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."

project=$(pwd -P)
account=$(id -un)
group=$(id -gn)
executable="$project/.venv/bin/goes-service"
config=$(realpath -- "${1:-config/settings.yaml}")
test -x "$executable"
test -r "$config"

sed -e "s|^User=.*|User=$account|" \
    -e "s|^Group=.*|Group=$group|" \
    -e "s|^WorkingDirectory=.*|WorkingDirectory=$project|" \
    -e "s|^ExecStart=.*|ExecStart=\"$executable\" --config \"$config\" publish-media|" \
    systemd/goes-service-dropbox.service |
    sudo install -m 0644 /dev/stdin /etc/systemd/system/goes-service-dropbox.service
sudo install -m 0644 systemd/goes-service-dropbox.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now goes-service-dropbox.timer
