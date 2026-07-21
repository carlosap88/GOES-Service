from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any, Mapping

from goes_service.core.errors import ProductError
from goes_service.domain.models import ProductResult, RunStatus, Scan
from goes_service.utils.subprocess import run_command

from .base import BaseProduct


class LegacySubprocessProduct(BaseProduct):
    name = "legacy_subprocess"

    def __init__(self, project_root: Path, output_root: Path):
        self.project_root = project_root
        self.output_root = output_root

    def process(self, scan: Scan, config: Mapping[str, Any], *, dry_run: bool = False):
        start = time.monotonic()
        command = [str(value) for value in config.get("command", [])]
        if not command:
            raise ProductError("Falta command para producto legacy_subprocess")
        env = {
            "GOES_READY_MARKER": str(scan.path),
            "GOES_SCAN_PATH": str(scan.path),
            "GOES_SCAN_ID": str(scan.metadata.get("native_scan_id", scan.scan_id)),
            "GOES_SCAN_KEY": scan.scan_id,
            "GOES_SATELLITE": scan.satellite,
            "GOES_SCAN_FILES_JSON": json.dumps(scan.metadata.get("files", [])),
            "GOES_OUTPUT_ROOT": str(self.output_root),
        }
        result = run_command(
            command,
            timeout=int(config.get("timeout_seconds", 1800)),
            cwd=self.project_root,
            env=env,
            dry_run=dry_run,
        )
        if result.returncode != 0:
            raise ProductError(result.stderr or result.stdout or f"Código {result.returncode}")
        return ProductResult(
            str(config.get("_product_name", "legacy")),
            scan.scan_id,
            RunStatus.SUCCEEDED,
            (),
            result.stdout[-2000:],
            time.monotonic() - start,
        )
