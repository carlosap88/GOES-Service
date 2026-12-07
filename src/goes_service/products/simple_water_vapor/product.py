from __future__ import annotations

import re
import time
from pathlib import Path
from typing import Any, Mapping

import numpy as np
from PIL import Image

from goes_service.core.atomic import update_latest_image
from goes_service.core.image_names import archived_filename
from goes_service.domain.exceptions import MissingProductInputError
from goes_service.domain.models import ProductResult, RunStatus, Scan
from goes_service.products.base import BaseProduct
from goes_service.products.common.output_paths import latest_filename, product_directory
from goes_service.products.common.boundaries import apply_boundaries
from goes_service.products.common.header import add_product_header
from goes_service.products.common.overlays import apply_image_overlay
from goes_service.products.common.remap import (
    read_projection,
    remap_brightness_temperature,
)

_REQUIRED_CHANNELS = (8, 10, 13)
_DEFAULT_RANGES_C = {
    13: (-70.86, 5.81),
    8: (-58.49, -30.48),
    10: (-28.03, -12.12),
}
_DEFAULT_LEGEND_PATH = (
    "assets/legends/simple_water_vapor/interpretation_rgb.png"
)


def _channel_from_name(path: Path) -> int | None:
    """Extrae el canal ABI desde nombres NOAA como ``...-M6C13_G19_...``."""
    name = path.name.upper()

    match = re.search(r"(?:^|[-_])M\d+C(\d{2})(?=[_.-])", name)
    if match:
        return int(match.group(1))

    match = re.search(r"(?:^|[-_])C(\d{2})(?=[_.-])", name)
    return int(match.group(1)) if match else None


def _files_by_channel(scan: Scan) -> dict[int, Path]:
    files: dict[int, Path] = {}
    for value in scan.metadata.get("files", []):
        path = Path(value)
        channel = _channel_from_name(path)
        if channel is not None:
            files[channel] = path
    return files


def _safe_component(value: Any, fallback: str) -> str:
    text = str(value or "").strip().upper()
    text = re.sub(r"[^A-Z0-9._-]+", "_", text).strip("._-")
    return text or fallback


def _domain(config: Mapping[str, Any]) -> list[float]:
    value = config.get("_domain", config.get("domain"))
    if isinstance(value, Mapping):
        value = [
            value.get("left", value.get("west")),
            value.get("bottom", value.get("south")),
            value.get("right", value.get("east")),
            value.get("top", value.get("north")),
        ]
    if not isinstance(value, (list, tuple)) or len(value) != 4:
        raise ValueError("El dominio debe tener el formato [oeste, sur, este, norte].")

    domain = [float(item) for item in value]
    west, south, east, north = domain
    if not (-180.0 <= west < east <= 180.0):
        raise ValueError("El dominio longitudinal es inválido.")
    if not (-90.0 <= south < north <= 90.0):
        raise ValueError("El dominio latitudinal es inválido.")
    return domain


def _domain_id(config: Mapping[str, Any]) -> str:
    value = config.get("_domain", config.get("domain"))
    if isinstance(value, Mapping):
        value = value.get("id") or value.get("domain_id") or value.get("name")
    return _safe_component(value or config.get("domain_id"), "DOMAIN")


def _source_id(config: Mapping[str, Any], scan: Scan, source_file: Path) -> str:
    metadata = scan.metadata or {}
    explicit = (
        config.get("_source_id")
        or config.get("source_id")
        or metadata.get("source")
        or metadata.get("satellite")
        or metadata.get("platform")
    )
    if explicit:
        return _safe_component(explicit, "GOES")
    match = re.search(r"(?:^|_)G(\d{2})(?:_|\.)", source_file.name.upper())
    return f"GOES{match.group(1)}" if match else "GOES"


def _normalize_inverted(values_c: np.ndarray, minimum_c: float, maximum_c: float) -> np.ndarray:
    if maximum_c <= minimum_c:
        raise ValueError("El máximo del canal RGB debe ser mayor que el mínimo.")
    normalized = (np.asarray(values_c, dtype=np.float32) - minimum_c) / (
        maximum_c - minimum_c
    )
    normalized = np.nan_to_num(normalized, nan=0.0, posinf=1.0, neginf=0.0)
    return 1.0 - np.clip(normalized, 0.0, 1.0)


def compose_simple_water_vapor(
    band13_k: np.ndarray,
    band08_k: np.ndarray,
    band10_k: np.ndarray,
    config: Mapping[str, Any] | None = None,
) -> np.ndarray:
    """Compone el RGB Simple Water Vapor de CIRA/NOAA a partir de B13/B08/B10."""
    settings = dict(config or {})
    ranges = settings.get("channel_ranges_c", {})

    def limits(channel: int) -> tuple[float, float]:
        default_min, default_max = _DEFAULT_RANGES_C[channel]
        value = ranges.get(str(channel), ranges.get(channel, {})) if isinstance(ranges, Mapping) else {}
        if isinstance(value, Mapping):
            return (
                float(value.get("minimum", value.get("min", default_min))),
                float(value.get("maximum", value.get("max", default_max))),
            )
        return default_min, default_max

    band13_c = np.asarray(band13_k, dtype=np.float32) - np.float32(273.15)
    band08_c = np.asarray(band08_k, dtype=np.float32) - np.float32(273.15)
    band10_c = np.asarray(band10_k, dtype=np.float32) - np.float32(273.15)

    red = _normalize_inverted(band13_c, *limits(13))
    green = _normalize_inverted(band08_c, *limits(8))
    blue = _normalize_inverted(band10_c, *limits(10))

    rgb = np.dstack((red, green, blue)).astype(np.float32, copy=False)
    valid = np.isfinite(band13_k) & np.isfinite(band08_k) & np.isfinite(band10_k)
    rgb[~valid] = 0.0
    return np.clip(rgb, 0.0, 1.0)


def _atomic_save(path: Path, image: Image.Image) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".part")
    image.save(temporary, format="PNG", optimize=True, dpi=(300, 300))
    temporary.replace(path)


class SimpleWaterVaporProduct(BaseProduct):
    """Genera el compuesto ABI Simple Water Vapor RGB con B13, B08 y B10."""

    required_channels = _REQUIRED_CHANNELS

    name = "simple_water_vapor"

    def __init__(self, project_root: Path, output_root: Path) -> None:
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
        result_name = str(config.get("_product_name", self.name)).strip()
        files = _files_by_channel(scan)
        missing = [channel for channel in _REQUIRED_CHANNELS if channel not in files]
        if missing:
            available = ", ".join(f"B{channel:02d}" for channel in sorted(files)) or "ninguno"
            raise MissingProductInputError(
                "Simple Water Vapor RGB requiere B08, B10 y B13; "
                f"faltan: {', '.join(f'B{channel:02d}' for channel in missing)}. "
                f"Canales detectados: {available}."
            )

        product_id = _safe_component(
            config.get("product_id") or config.get("_product_id") or "GOES_SIMPLE_WATER_VAPOR",
            "GOES_SIMPLE_WATER_VAPOR",
        )
        domain_id = _domain_id(config)
        source_id = _source_id(config, scan, files[13])
        layer = config.get("_label_layer")
        output_id = f"{product_id}__{layer}" if layer else product_id
        output_dir = product_directory(
            self.output_root, domain_id, source_id, output_id,
            str(config.get("_output_layout", "standard")),
        )
        output = output_dir / archived_filename(source_id, output_id, scan.observed_at, scan.scan_id)
        latest = output_dir / latest_filename(source_id, output_id)
        write_latest = config.get("_write_latest", True)
        outputs = (output, latest) if write_latest else (output,)

        if dry_run:
            return ProductResult(
                result_name,
                scan.scan_id,
                RunStatus.SKIPPED,
                outputs,
                "dry-run: Simple Water Vapor RGB no generado",
                time.monotonic() - started,
            )

        domain = _domain(config)
        resolution = float(config.get("resolution", config.get("resolution_km", 2.0)))
        projection = read_projection(files[13])
        band13 = remap_brightness_temperature(files[13], domain, resolution, projection)
        band08 = remap_brightness_temperature(files[8], domain, resolution, projection)
        band10 = remap_brightness_temperature(files[10], domain, resolution, projection)

        rgb = compose_simple_water_vapor(band13, band08, band10, config)
        image = Image.fromarray(np.rint(rgb * 255.0).astype(np.uint8), mode="RGB")
        image = apply_boundaries(image, domain, self.project_root, config)

        overlay_config = config.get("interpretation_legend", config.get("legend", {}))
        if isinstance(overlay_config, Mapping):
            overlay_settings = {"position": "bottom_right", "width_percent": 24, **overlay_config}
            width = float(overlay_settings.get("width_fraction", overlay_settings["width_percent"]))
            # Migrate the former shipped defaults in copied site configurations.
            if width in (20, 30, 0.20, 0.30):
                overlay_settings["width_fraction"] = 0.24
            image = apply_image_overlay(
                image,
                self.project_root,
                overlay_settings,
                default_path=str(_DEFAULT_LEGEND_PATH),
            )

        image = add_product_header(image, scan, "RGB SIMPLE WATER VAPOR", source_id)
        _atomic_save(output, image)
        if write_latest:
            update_latest_image(output, latest)

        return ProductResult(
            result_name,
            scan.scan_id,
            RunStatus.SUCCEEDED,
            outputs,
            (
                f"{product_id}: Simple Water Vapor RGB generado con B13/B08/B10; "
                "leyenda aplicada"
            ),
            time.monotonic() - started,
        )
