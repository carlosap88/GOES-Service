#!/usr/bin/env bash
set -euo pipefail
TARGET=${1:?Uso: rollback.sh VERSION}
sudo ln -sfn "/opt/goes-service/releases/$TARGET" /opt/goes-service/current
sudo systemctl restart goes-service-cycle.timer
