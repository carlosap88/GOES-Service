from __future__ import annotations

import re
import shutil
import time
from pathlib import Path
from typing import Any, Mapping

import numpy as np
from PIL import Image, ImageOps

from goes_service.domain.exceptions import MissingProductInputError
from goes_service.domain.models import ProductResult, RunStatus, Scan
from goes_service.products.base import BaseProduct
from goes_service.products.common.boundaries import apply_boundaries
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


def _safe_component(value: Any, fallback: str) -> str:
    text = str(value or "").strip().upper()
    text = re.sub(r"[^A-Z0-9._-]+", "_", text).strip("._-")
    return text or fallback


def _domain_id(config: Mapping[str, Any]) -> str:
    domain = config.get("_domain", config.get("domain"))
    if isinstance(domain, Mapping):
        value = domain.get("id") or domain.get("domain_id") or domain.get("name")
        return _safe_component(value, "DOMAIN")
    return _safe_component(config.get("domain_id"), "DOMAIN")


def _source_id(
    config: Mapping[str, Any],
    scan: Scan,
    source_file: Path,
) -> str:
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
    if match:
        return f"GOES{match.group(1)}"
    return "GOES"


def _timestamp(scan: Scan) -> str:
    if scan.observed_at is not None:
        return scan.observed_at.strftime("%Y%m%dT%H%M%SZ")
    return _safe_component(scan.scan_id, "SCAN")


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
        raise ValueError("El dominio debe tener el formato [oeste, sur, este, norte].")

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


def _atomic_copy(source: Path, destination: Path) -> None:
    """Actualiza latest.png sin dejar un archivo parcialmente escrito."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_suffix(destination.suffix + ".part")
    shutil.copyfile(source, temporary)
    temporary.replace(destination)


def _reflective_image(
    reflectance: np.ndarray,
    config: Mapping[str, Any],
) -> Image.Image:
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
    return image


def _thermal_image(
    temperature_k: np.ndarray,
    channel: int,
    config: Mapping[str, Any],
) -> Image.Image:
    variant = str(config.get("variant", "standard")).strip().lower()
    rgb = enhance_single_channel(
        temperature_k,
        channel=channel,
        variant=variant,
        config=config,
    )
    pixels = np.rint(np.clip(rgb, 0.0, 1.0) * 255.0).astype(np.uint8)
    return Image.fromarray(pixels, mode="RGB")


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
            raise MissingProductInputError(
                f"El escaneo {scan.scan_id} no contiene C{channel:02d}. "
                f"Canales disponibles: {available}."
            )

        product_id = _safe_component(
            config.get("product_id")
            or config.get("_product_id")
            or f"GOES_CH{channel:02d}",
            f"GOES_CH{channel:02d}",
        )
        source = files[channel]
        domain_id = _domain_id(config)
        source_id = _source_id(config, scan, source)
        timestamp = _timestamp(scan)
        output_dir = self.output_root / domain_id / source_id / product_id
        output = output_dir / f"{source_id}_{product_id}_{timestamp}.png"
        latest = output_dir / "latest.png"
        outputs = (output, latest)

        if dry_run:
            return ProductResult(
                result_name,
                scan.scan_id,
                RunStatus.SKIPPED,
                outputs,
                f"dry-run: C{channel:02d} no generado",
                time.monotonic() - started,
            )

        domain = _domain(config)
        resolution = _resolution(config)
        projection = read_projection(source)

        if channel <= 6:
            data = remap_reflectance(source, domain, resolution, projection)
            image = _reflective_image(data, config)
            physical_quantity = "reflectancia"
        else:
            data = remap_brightness_temperature(source, domain, resolution, projection)
            image = _thermal_image(data, channel, config)
            physical_quantity = "temperatura de brillo"

        image = apply_boundaries(image, domain, self.project_root, config)
        _atomic_save(output, image)
        _atomic_copy(output, latest)

        return ProductResult(
            result_name,
            scan.scan_id,
            RunStatus.SUCCEEDED,
            outputs,
            (
                f"{product_id}: C{channel:02d} generado con {physical_quantity} "
                f"en {domain_id}/{source_id}/{product_id}; latest.png actualizado"
            ),
            time.monotonic() - started,
        )
