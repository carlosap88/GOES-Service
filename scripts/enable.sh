#!/usr/bin/env bash
set -euo pipefail
sudo systemctl enable --now goes-service-cycle.timer goes-service-cleanup.timer
