#!/usr/bin/env bash
set -euo pipefail
sudo systemctl disable --now goes-service-cycle.timer goes-service-cleanup.timer || true
