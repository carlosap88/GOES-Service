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

from .processor import compose_truecolor, read_projection, remap_band


def _channel_from_name(path: Path) -> int | None:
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
    """Obtiene el dominio geográfico solicitado desde Google Sheets."""
    value = config.get("_domain", config.get("domain"))
    if value is None:
        raise ValueError("TrueColor requiere un dominio operacional.")

    if isinstance(value, Mapping):
        west = value.get("left", value.get("west"))
        south = value.get("bottom", value.get("south"))
        east = value.get("right", value.get("east"))
        north = value.get("top", value.get("north"))
        values = [west, south, east, north]
        if any(item is None for item in values):
            raise ValueError("El dominio debe contener left, bottom, right y top.")
        value = values

    if not isinstance(value, (list, tuple)) or len(value) != 4:
        raise ValueError(
            "El dominio TrueColor debe tener el formato [oeste, sur, este, norte]."
        )

    domain = [float(item) for item in value]
    west, south, east, north = domain
    if not -180.0 <= west <= 180.0:
        raise ValueError("left/west debe estar entre -180 y 180.")
    if not -180.0 <= east <= 180.0:
        raise ValueError("right/east debe estar entre -180 y 180.")
    if not -90.0 <= south <= 90.0:
        raise ValueError("bottom/south debe estar entre -90 y 90.")
    if not -90.0 <= north <= 90.0:
        raise ValueError("top/north debe estar entre -90 y 90.")
    if west >= east:
        raise ValueError("left/west debe ser menor que right/east.")
    if south >= north:
        raise ValueError("bottom/south debe ser menor que top/north.")
    return domain


def _atomic_save(path: Path, image: Image.Image) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".part")
    try:
        image.save(temporary, format="PNG", optimize=True, dpi=(300, 300))
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


class TrueColorProduct(BaseProduct):
    """Producto TrueColor ABI basado en C01, C02 y C03."""

    name = "truecolor"
    product_id = "GOES_TRUECOLOR"
    title = "RGB TRUE COLOR"
    required_channels = (1, 2, 3)
    reference_channel = 2
    nodata_color = (0, 0, 0)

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
        result_name = str(config.get("_product_name", self.name)).strip()
        files = _files_by_channel(scan)
        missing = [channel for channel in self.required_channels if channel not in files]
        if missing:
            available = ", ".join(f"C{channel:02d}" for channel in sorted(files)) or "ninguno"
            raise MissingProductInputError(
                f"{self.title} requiere las bandas {self.required_channels}; "
                f"faltan: {', '.join(f'C{channel:02d}' for channel in missing)}. "
                f"Canales disponibles: {available}."
            )

        product_id = _safe_component(
            config.get("product_id") or config.get("_product_id") or self.product_id,
            self.product_id,
        )
        domain_id = _domain_id(config)
        reference_file = files[self.reference_channel]
        source_id = _source_id(config, scan, reference_file)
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
                f"dry-run: {self.title} no generado",
                time.monotonic() - started,
            )

        observation_time = scan.observed_at
        if observation_time is None:
            raise ValueError(f"El escaneo {scan.scan_id} no tiene observed_at.")

        domain = _domain(config)
        resolution = float(config.get("resolution", 2.0))
        if resolution <= 0:
            raise ValueError("resolution debe ser mayor que cero.")

        projection = read_projection(reference_file)
        rgb = self._compose(files, domain, resolution, observation_time, projection, config)
        data = np.asarray(rgb, dtype=np.float32)
        if data.ndim != 3 or data.shape[2] != 3:
            raise ValueError(f"{self.title} produjo una matriz inválida: {data.shape}")
        valid = np.isfinite(data).all(axis=-1)
        if not valid.any():
            raise ValueError(f"{self.title}: no hay píxeles observados válidos en el dominio.")
        pixels = np.rint(np.clip(np.where(valid[..., None], data, 0.0), 0.0, 1.0) * 255.0).astype(np.uint8)
        pixels[~valid] = self.nodata_color
        image = Image.fromarray(pixels, mode="RGB")
        image = apply_boundaries(image, domain, self.project_root, config)
        image = add_product_header(image, scan, self.title, source_id)
        image = self._decorate(image, config)

        _atomic_save(output, image)
        if write_latest:
            update_latest_image(output, latest)

        return ProductResult(
            result_name,
            scan.scan_id,
            RunStatus.SUCCEEDED,
            outputs,
            (
                f"{self.title} generado en {domain_id}/{source_id}/{product_id}; "
                f"{output.name} generado"
            ),
            time.monotonic() - started,
        )

    def _decorate(self, image, config):
        return image

    def _compose(self, files, domain, resolution, observation_time, projection, config):
        return compose_truecolor(
            ch01=remap_band(files[1], domain, resolution, projection),
            ch02=remap_band(files[2], domain, resolution, projection),
            ch03=remap_band(files[3], domain, resolution, projection),
            domain=domain,
            observation_time=observation_time,
            projection=projection,
            config=config,
        )
