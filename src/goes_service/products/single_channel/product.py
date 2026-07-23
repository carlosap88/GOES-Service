from __future__ import annotations

import time
from pathlib import Path
from typing import Any, Mapping

import numpy as np
from PIL import Image, ImageOps

from goes_service.domain.models import ProductResult, RunStatus, Scan
from goes_service.products.base import BaseProduct
from goes_service.products.common.remap import (
    read_projection,
    remap_brightness_temperature,
    remap_reflectance,
)

from .enhancements import enhance_single_channel


def _channel_from_name(path: Path) -> int | None:
    """Extrae el canal ABI desde el nombre de un archivo GOES."""

    name = path.name
    for token in name.split("_"):
        if token.startswith("M") and "C" in token:
            try:
                return int(token.rsplit("C", 1)[1][:2])
            except (ValueError, IndexError):
                pass

    for index in range(len(name) - 2):
        if name[index] == "C" and name[index + 1:index + 3].isdigit():
            return int(name[index + 1:index + 3])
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
    """Obtiene el dominio inyectado por el servicio de configuración."""

    value = config.get("_domain", config.get("domain"))
    if value is None:
        raise ValueError(
            "SingleChannelProduct requiere un dominio operativo en "
            "config['_domain'] o config['domain']."
        )

    if isinstance(value, Mapping):
        value = [
            value.get("left", value.get("west")),
            value.get("bottom", value.get("south")),
            value.get("right", value.get("east")),
            value.get("top", value.get("north")),
        ]

    if not isinstance(value, (list, tuple)) or len(value) != 4:
        raise ValueError(
            "El dominio debe tener el formato [oeste, sur, este, norte]."
        )

    domain = [float(item) for item in value]
    west, south, east, north = domain
    if not (-180 <= west < east <= 180):
        raise ValueError("El dominio longitudinal es inválido.")
    if not (-90 <= south < north <= 90):
        raise ValueError("El dominio latitudinal es inválido.")
    return domain


def _resolution(config: Mapping[str, Any]) -> float:
    value = float(config.get("resolution", config.get("resolution_km", 2.0)))
    if value <= 0:
        raise ValueError("La resolución debe ser mayor que cero.")
    return value


def _normalize(
    array: np.ndarray,
    percentile_low: float,
    percentile_high: float,
) -> np.ndarray:
    valid = array[np.isfinite(array)]
    if valid.size == 0:
        raise ValueError("El canal no contiene valores válidos.")

    lower = float(np.nanpercentile(valid, percentile_low))
    upper = float(np.nanpercentile(valid, percentile_high))
    if not np.isfinite(lower) or not np.isfinite(upper) or upper <= lower:
        lower = float(np.nanmin(valid))
        upper = float(np.nanmax(valid))
    if upper <= lower:
        return np.zeros(array.shape, dtype=np.uint8)

    scaled = (array - lower) / (upper - lower)
    scaled = np.nan_to_num(scaled, nan=0.0, posinf=1.0, neginf=0.0)
    return np.rint(np.clip(scaled, 0.0, 1.0) * 255.0).astype(np.uint8)


def _atomic_save(path: Path, image: Image.Image) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".part")
    image.save(temporary, format="PNG", optimize=True)
    temporary.replace(path)


def _save_reflective(
    path: Path,
    reflectance: np.ndarray,
    config: Mapping[str, Any],
) -> None:
    low = float(config.get("percentile_low", 1.0))
    high = float(config.get("percentile_high", 99.0))
    if not 0 <= low < high <= 100:
        raise ValueError("percentile_low/high deben cumplir 0 <= low < high <= 100.")

    image = Image.fromarray(_normalize(reflectance, low, high), mode="L")
    variant = str(config.get("variant", "standard")).strip().lower()
    if variant == "alternative":
        image = ImageOps.invert(image)
    elif variant != "standard":
        raise ValueError(f"Variante no soportada: {variant!r}.")
    _atomic_save(path, image)


def _save_thermal(
    path: Path,
    temperature_k: np.ndarray,
    channel: int,
    config: Mapping[str, Any],
) -> None:
    variant = str(config.get("variant", "standard")).strip().lower()
    rgb = enhance_single_channel(
        temperature_k,
        channel=channel,
        variant=variant,
        config=config,
    )
    pixels = np.rint(np.clip(rgb, 0.0, 1.0) * 255.0).astype(np.uint8)
    _atomic_save(path, Image.fromarray(pixels, mode="RGB"))


class SingleChannelProduct(BaseProduct):
    """Genera un canal ABI sectorizado, calibrado y realzado."""

    name = "single_channel"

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

        try:
            channel = int(config["channel"])
        except KeyError as exc:
            raise ValueError("SingleChannelProduct requiere config['channel'].") from exc
        except (TypeError, ValueError) as exc:
            raise ValueError(f"Canal ABI inválido: {config.get('channel')!r}.") from exc

        if not 1 <= channel <= 16:
            raise ValueError(f"El canal ABI debe estar entre 1 y 16: {channel}.")

        files = _files_by_channel(scan)
        if channel not in files:
            available = ", ".join(f"C{value:02d}" for value in sorted(files)) or "ninguno"
            raise ValueError(
                f"El escaneo {scan.scan_id} no contiene C{channel:02d}. "
                f"Canales disponibles: {available}."
            )

        product_id = str(
            config.get("product_id")
            or config.get("_product_id")
            or f"GOES_CH{channel:02d}"
        ).strip().upper()
        output_subdir = str(config.get("output_subdir", "single_channel")).strip()
        output = (
            self.output_root
            / output_subdir
            / product_id.lower()
            / scan.scan_id
            / f"{scan.scan_id}_C{channel:02d}.png"
        )
        outputs = (output,)

        if dry_run:
            return ProductResult(
                result_name,
                scan.scan_id,
                RunStatus.SKIPPED,
                outputs,
                f"dry-run: C{channel:02d} no generado",
                time.monotonic() - started,
            )

        source = files[channel]
        domain = _domain(config)
        resolution = _resolution(config)
        projection = read_projection(source)

        if channel <= 6:
            data = remap_reflectance(source, domain, resolution, projection)
            _save_reflective(output, data, config)
            physical_quantity = "reflectancia"
        else:
            data = remap_brightness_temperature(source, domain, resolution, projection)
            _save_thermal(output, data, channel, config)
            physical_quantity = "temperatura de brillo"

        return ProductResult(
            result_name,
            scan.scan_id,
            RunStatus.SUCCEEDED,
            outputs,
            f"{product_id}: C{channel:02d} generado con {physical_quantity}",
            time.monotonic() - started,
        )
