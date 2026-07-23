from __future__ import annotations

import time
from pathlib import Path
from typing import Any, Mapping

import numpy as np
from PIL import Image

from goes_service.domain.models import ProductResult, RunStatus, Scan
from goes_service.products.base import BaseProduct

from .processor import (
    compose_truecolor,
    read_projection,
    remap_band,
)


def _channel_from_name(path: Path) -> int | None:
    name = path.name
    for token in name.split("_"):
        if token.startswith("M") and "C" in token:
            try:
                return int(token.rsplit("C", 1)[1][:2])
            except (ValueError, IndexError):
                pass
    marker = "C"
    for i in range(len(name) - 2):
        if name[i] == marker and name[i + 1:i + 3].isdigit():
            return int(name[i + 1:i + 3])
    return None


def _files_by_channel(scan: Scan) -> dict[int, Path]:
    files: dict[int, Path] = {}
    for value in scan.metadata.get("files", []):
        path = Path(value)
        channel = _channel_from_name(path)
        if channel is not None:
            files[channel] = path
    return files


def _domain(config: Mapping[str, Any]) -> list[float]:
    value = config.get("domain", [-82.0, -20.0, -68.0, 1.0])
    if isinstance(value, Mapping):
        value = [
            value.get("west", -82.0),
            value.get("south", -20.0),
            value.get("east", -68.0),
            value.get("north", 1.0),
        ]
    if not isinstance(value, (list, tuple)) or len(value) != 4:
        raise ValueError(
            "products.truecolor.domain debe tener "
            "[oeste, sur, este, norte]."
        )
    return [float(item) for item in value]


def _save_rgb(path: Path, rgb: np.ndarray) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    data = np.asarray(rgb, dtype=np.float32)

    if data.ndim != 3 or data.shape[2] != 3:
        raise ValueError(
            f"TrueColor produjo una matriz inválida: {data.shape}"
        )

    data = np.nan_to_num(data, nan=0.0, posinf=1.0, neginf=0.0)
    data = np.clip(data, 0.0, 1.0)
    image = Image.fromarray(
        np.rint(data * 255.0).astype(np.uint8),
        mode="RGB",
    )

    temporary = path.with_suffix(path.suffix + ".part")
    image.save(temporary, format="PNG", optimize=True)
    temporary.replace(path)


class TrueColorProduct(BaseProduct):
    """Producto TrueColor ABI basado en C01, C02 y C03."""

    name = "truecolor"

    def __init__(
        self,
        project_root: Path,
        output_root: Path,
    ):
        self.project_root = Path(project_root)
        self.output_root = Path(output_root)

    def process(
        self,
        scan: Scan,
        config: Mapping[str, Any],
        *,
        dry_run: bool = False,
    ) -> ProductResult:
        started = time.monotonic()
        files = _files_by_channel(scan)
        missing = [channel for channel in (1, 2, 3) if channel not in files]

        if missing:
            raise ValueError(
                f"TrueColor requiere C01, C02 y C03; faltan: {missing}"
            )

        output = (
            self.output_root
            / str(config.get("output_subdir", "truecolor"))
            / f"{scan.scan_id}.png"
        )

        if dry_run:
            return ProductResult(
                self.name,
                scan.scan_id,
                RunStatus.SKIPPED,
                (output,),
                "dry-run: TrueColor no generado",
                time.monotonic() - started,
            )

        observation_time = scan.observed_at
        if observation_time is None:
            raise ValueError(
                f"El escaneo {scan.scan_id} no tiene observed_at."
            )

        domain = _domain(config)
        resolution = float(config.get("resolution", 2.0))
        if resolution <= 0:
            raise ValueError("resolution debe ser mayor que cero.")

        projection = read_projection(files[2])

        ch01 = remap_band(files[1], domain, resolution, projection)
        ch02 = remap_band(files[2], domain, resolution, projection)
        ch03 = remap_band(files[3], domain, resolution, projection)

        rgb = compose_truecolor(
            ch01=ch01,
            ch02=ch02,
            ch03=ch03,
            domain=domain,
            observation_time=observation_time,
            projection=projection,
            config=config,
        )
        _save_rgb(output, rgb)

        return ProductResult(
            self.name,
            scan.scan_id,
            RunStatus.SUCCEEDED,
            (output,),
            "imagen TrueColor generada",
            time.monotonic() - started,
        )
