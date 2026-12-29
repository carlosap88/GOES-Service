from __future__ import annotations

from io import BytesIO
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from PIL import Image

from goes_service.domain.models import ProductResult, RunStatus, Scan
from goes_service.products.base import BaseProduct
from goes_service.products.common.header import add_product_header

from .processor import compose_truecolor, read_projection, remap_band

_CHANNEL_RE = re.compile(r"C(?P<channel>\d{2})")


class TrueColorProduct(BaseProduct):
    name = "truecolor_native"

    def __init__(self, output_root: Path):
        self.output_root = output_root

    @staticmethod
    def _channel_files(scan: Scan) -> dict[int, Path]:
        files: dict[int, Path] = {}
        for value in scan.metadata.get("files", []):
            path = Path(value)
            match = _CHANNEL_RE.search(path.name)
            if match:
                files[int(match.group("channel"))] = path
        return files

    @staticmethod
    def _observation_time(scan: Scan) -> datetime:
        return scan.observed_at or datetime.now(timezone.utc)

    def process(
        self,
        scan: Scan,
        config: Mapping[str, Any],
        *,
        dry_run: bool = False,
    ) -> ProductResult:
        started = time.monotonic()
        channels = self._channel_files(scan)
        missing = [channel for channel in (1, 2, 3) if channel not in channels]
        if missing:
            raise ValueError(f"TrueColor requiere C01, C02 y C03; faltan: {missing}")

        regions = config.get("regions_config") or {
            "peru": {
                "domain": [-86.0, -20.0, -62.0, 2.0],
                "resolution": 0.5,
                "enabled": True,
            }
        }
        output_dir = self.output_root / str(config.get("output_subdir", "truecolor"))
        outputs: list[Path] = []

        for region_name, region in regions.items():
            if not bool(region.get("enabled", True)):
                continue

            slug = str(region_name).strip().lower().replace(" ", "_")
            output = output_dir / f"{scan.scan_id}_{slug}.png"
            outputs.append(output)

            if dry_run:
                continue

            domain = [float(value) for value in region["domain"]]
            resolution = float(region.get("resolution", 0.5))
            projection = read_projection(channels[1])

            ch01 = remap_band(channels[1], domain, resolution, projection)
            ch02 = remap_band(channels[2], domain, resolution, projection)
            ch03 = remap_band(channels[3], domain, resolution, projection)

            rgb = compose_truecolor(
                ch01,
                ch02,
                ch03,
                domain,
                self._observation_time(scan),
                projection,
                config,
            )

            output.parent.mkdir(parents=True, exist_ok=True)

            figure = plt.figure(
                figsize=tuple(config.get("figure_size", [12, 10]))
            )
            axis = figure.add_axes((0.0, 0.0, 1.0, 1.0))

            extent = [domain[0], domain[2], domain[1], domain[3]]
            axis.imshow(rgb, extent=extent, origin="upper")
            axis.set_xlim(domain[0], domain[2])
            axis.set_ylim(domain[1], domain[3])
            axis.set_axis_off()

            with BytesIO() as buffer:
                try:
                    figure.savefig(
                        buffer,
                        format="png",
                        dpi=int(config.get("dpi", 150)),
                        bbox_inches="tight",
                        pad_inches=0,
                    )
                finally:
                    plt.close(figure)
                buffer.seek(0)
                with Image.open(buffer) as rendered:
                    image = add_product_header(rendered.convert("RGB"), scan, "RGB TRUE COLOR")
                image.save(output, format="PNG")

            latest = output_dir / f"{slug}_latest.png"
            latest.write_bytes(output.read_bytes())
            outputs.append(latest)

        return ProductResult(
            product=str(config.get("_product_name", self.name)),
            scan_id=scan.scan_id,
            status=RunStatus.SUCCEEDED,
            outputs=tuple(outputs),
            message=f"TrueColor nativo generado para {len(outputs)} salidas",
            duration_seconds=time.monotonic() - started,
        )
    