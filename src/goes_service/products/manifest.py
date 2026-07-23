from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path
from typing import Any, Mapping

from goes_service.core.atomic import atomic_write_text
from goes_service.domain.models import ProductResult, RunStatus, Scan

from .base import BaseProduct


class ManifestProduct(BaseProduct):
    name = "manifest"

    def __init__(self, output_root: Path):
        self.output_root = output_root

    def process(
        self,
        scan: Scan,
        config: Mapping[str, Any],
        *,
        dry_run: bool = False,
    ) -> ProductResult:
        start = time.monotonic()
        result_name = str(
            config.get("_product_name", self.name)
        ).strip() or self.name

        output = (
            self.output_root
            / str(config.get("output_subdir", "manifest"))
            / f"{scan.scan_id}.json"
        )
        files = [Path(value) for value in scan.metadata.get("files", [])]
        payload = {
            "scan_id": scan.scan_id,
            "native_scan_id": scan.metadata.get("native_scan_id"),
            "ready_marker": str(scan.path),
            "satellite": scan.satellite,
            "observed_at": (
                scan.observed_at.isoformat()
                if scan.observed_at
                else None
            ),
            "channels": scan.metadata.get("channels", []),
            "files": [],
        }

        if not dry_run:
            for path in files:
                payload["files"].append(
                    {
                        "path": str(path),
                        "size": path.stat().st_size,
                        "sha256": hashlib.sha256(
                            path.read_bytes()
                        ).hexdigest(),
                    }
                )

            atomic_write_text(
                output,
                json.dumps(payload, indent=2, ensure_ascii=False),
            )

        return ProductResult(
            result_name,
            scan.scan_id,
            RunStatus.SUCCEEDED,
            (output,),
            "manifest de escaneo generado",
            time.monotonic() - start,
        )
