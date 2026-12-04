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
from goes_service.products.common.boundaries import apply_boundaries, apply_raster_colorbar
from goes_service.products.common.header import add_product_header
from goes_service.products.common.labels import apply_native_labels
from goes_service.products.common.remap import (
    read_projection,
    remap_brightness_temperature,
    remap_reflectance,
)

from .enhancements import enhance_reflective_cpt, enhance_single_channel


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


def _atomic_save(path: Path, image: Image.Image) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".part")
    image.save(temporary, format="PNG", optimize=True)
    temporary.replace(path)


def _reflective_image(
    reflectance: np.ndarray,
    channel: int,
    config: Mapping[str, Any],
) -> Image.Image:
    """Realza ABI C01-C06 con Square Root Visible Enhancement.cpt."""
    settings = dict(config)
    settings.setdefault("channel", channel)
    rgb = enhance_reflective_cpt(reflectance, settings)
    pixels = np.rint(np.clip(rgb, 0.0, 1.0) * 255.0).astype(np.uint8)
    return Image.fromarray(pixels, mode="RGB")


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
                f"dry-run: C{channel:02d} no generado",
                time.monotonic() - started,
            )

        domain_config = config.get("_domain", config.get("domain"))
        native = (
            isinstance(domain_config, Mapping)
            and str(domain_config.get("projection", "")).strip().upper() == "ABI"
        )
        domain = None if native else _domain(config)
        resolution = None if native else _resolution(config)
        projection = None if native else read_projection(source)

        if channel <= 6:
            data = remap_reflectance(source, domain, resolution, projection)
            image = _reflective_image(data, channel, config)
            physical_quantity = "reflectancia realzada con Square Root Visible"
        else:
            data = remap_brightness_temperature(source, domain, resolution, projection)
            image = _thermal_image(data, channel, config)
            physical_quantity = "temperatura de brillo"

        if domain is not None:
            image = apply_boundaries(image, domain, self.project_root, config, include_colorbar=False)
        elif config.get("_labels_file"):
            image = apply_native_labels(image, read_projection(source), Path(config["_labels_file"]))
        title = f"BANDA C{channel:02d}"
        if str(config.get("variant", "")).strip().lower() == "alternative":
            title += " ALT"
        image = add_product_header(
            image, scan, title, source_id,
            footer=(
                lambda frame, box: apply_raster_colorbar(frame, self.project_root, config, logo_box=box)
            ) if domain is not None else None,
        )
        _atomic_save(output, image)
        if write_latest:
            update_latest_image(output, latest)

        return ProductResult(
            result_name,
            scan.scan_id,
            RunStatus.SUCCEEDED,
            outputs,
            (
                f"{product_id}: C{channel:02d} generado con {physical_quantity} "
                f"en {domain_id}/{source_id}/{product_id}"
            ),
            time.monotonic() - started,
        )
