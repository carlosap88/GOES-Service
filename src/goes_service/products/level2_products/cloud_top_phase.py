"""Cloud Top Phase NOAA ABI-L2-ACTPF: categorical rendering, not an RGB retrieval."""

from __future__ import annotations

import logging
import time
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import numpy as np
from netCDF4 import Dataset
from PIL import Image, ImageColor

from goes_service.core.atomic import update_latest_image
from goes_service.core.image_names import archived_filename
from goes_service.domain.models import ProductResult, RunStatus, Scan
from goes_service.download.auxiliary import CLOUD_PHASE_STREAM
from goes_service.products.base import BaseProduct
from goes_service.products.common.boundaries import apply_boundaries
from goes_service.products.common.header import add_product_header
from goes_service.products.common.labels import apply_native_labels
from goes_service.products.common.output_paths import latest_filename, product_directory
from goes_service.products.common.remap import read_projection, remap_variable
from goes_service.products.multispectral_rgb_composites.legends import LEGENDS, add_rgb_legend
from goes_service.products.truecolor.product import _atomic_save, _domain, _domain_id, _safe_component

log = logging.getLogger(__name__)

# PUG Vol. 5 v3.0, tabla 5.3.6.1-1. La correspondencia se verifica contra
# los atributos del archivo; no se deduce a partir de colores, temperatura o RGB.
_MEANINGS = ("clear_sky", "liquid_water", "super_cooled_liquid_water", "mixed_phase", "ice", "unknown")
_PALETTE = np.array([ImageColor.getrgb(color) for color, _ in LEGENDS["cloud_top_phase"]], dtype=np.uint8)


def read_cloud_phase(source: Path, domain, resolution) -> np.ndarray:
    with Dataset(source, mode="r") as dataset:
        if "Phase" not in dataset.variables or "DQF" not in dataset.variables:
            raise ValueError("ACTP requiere las variables Phase y DQF")
        variable = dataset.variables["Phase"]
        flags = np.asarray(getattr(variable, "flag_values", []))
        meanings = str(getattr(variable, "flag_meanings", "")).lower().split()
        meanings = ["super_cooled_liquid_water" if value == "supercooled_liquid_water" else value
                    for value in meanings]
        if flags.shape != (6,) or not np.array_equal(flags, np.arange(6)) or tuple(meanings) != _MEANINGS:
            raise ValueError("ACTP: categorías Phase no corresponden al PUG NOAA")
        if variable.dimensions != ("y", "x"):
            raise ValueError("ACTP: Phase no corresponde a los ejes ABI y/x")
        platform = str(getattr(dataset, "platform_ID", "")).upper()
        if platform and platform not in {"G19", "GOES-19", "GOES19"}:
            raise ValueError(f"ACTP: plataforma inesperada {platform!r}")
    # El remapeador conserva máscaras y utiliza vecino más próximo.
    return remap_variable(source, "Phase", domain, resolution, None)


def colorize_phase(data: np.ndarray) -> Image.Image:
    if data.ndim != 2:
        raise ValueError("ACTP: matriz de fase no bidimensional")
    indices = np.full(data.shape, 6, dtype=np.uint8)
    valid = np.isin(data, np.arange(6))
    indices[valid] = data[valid].astype(np.uint8)
    return Image.fromarray(_PALETTE[indices], mode="RGB")


class CloudTopPhaseProduct(BaseProduct):
    name = "cloud_top_phase"
    product_id = "GOES_CLOUD_TOP_PHASE"
    required_channels: tuple[int, ...] = ()

    def __init__(self, project_root: Path, output_root: Path):
        self.project_root = project_root
        self.output_root = output_root

    def process(
        self, scan: Scan, config: Mapping[str, Any], *, dry_run: bool = False,
    ) -> ProductResult:
        started = time.monotonic()
        if scan.product != CLOUD_PHASE_STREAM or scan.satellite != "G19":
            raise ValueError("Cloud Top Phase requiere un escaneo ABI-L2-ACTPF de GOES-19")
        files = scan.metadata.get("files", [])
        if len(files) != 1 or scan.observed_at is None:
            raise ValueError("ACTP requiere un NetCDF y su hora de observación")
        source = Path(files[0])
        domain_id = _domain_id(config)
        result_name = str(config.get("_product_name", self.name))
        product_id = _safe_component(config.get("product_id") or self.product_id, self.product_id)
        layer = config.get("_label_layer")
        output_id = f"{product_id}__{layer}" if layer else product_id
        output_dir = product_directory(
            self.output_root, domain_id, scan.satellite, output_id,
            str(config.get("_output_layout", "standard")),
        )
        output = output_dir / archived_filename(scan.satellite, output_id, scan.observed_at, scan.scan_id)
        latest = output_dir / latest_filename(scan.satellite, output_id)
        write_latest = config.get("_write_latest", True)
        outputs = (output, latest) if write_latest else (output,)
        if dry_run:
            return ProductResult(result_name, scan.scan_id, RunStatus.SKIPPED, outputs, "dry-run ACTP")

        domain_config = config.get("_domain", config.get("domain"))
        native = isinstance(domain_config, Mapping) and str(domain_config.get("projection", "")).upper() == "ABI"
        domain = None if native else _domain(config)
        resolution = None if native else float(config.get("resolution", 2.0))
        data = read_cloud_phase(source, domain, resolution)
        valid_count = int(np.count_nonzero(np.isin(data, np.arange(5))))
        unknown_count = int(np.count_nonzero(data == 5))
        missing_count = data.size - valid_count - unknown_count
        log.info("ACTP %s | dominio=%s | válidos=%d | indeterminados=%d | sin datos/DQF=%d",
                 scan.observed_at.isoformat(), domain_id, valid_count, unknown_count, missing_count)
        if not valid_count:
            raise ValueError("ACTP: dominio sin clasificaciones válidas; no se publica una imagen vacía")

        image = colorize_phase(data)
        # Mantener leyenda legible en dominios pequeños, sin interpolar clases.
        if image.width < 640 and image.height * 640 <= 4096 * image.width:
            image = image.resize((640, max(1, round(image.height * 640 / image.width))), Image.Resampling.NEAREST)
        if domain is not None:
            image = apply_boundaries(image, domain, self.project_root, config, include_colorbar=False)
        elif config.get("_labels_file"):
            image = apply_native_labels(image, read_projection(source), Path(config["_labels_file"]))
        image = add_product_header(image, scan, "FASE DEL TOPE NUBOSO | ACTP L2 NOAA", scan.satellite)
        image = add_rgb_legend(image, self.name)
        _atomic_save(output, image)
        if write_latest:
            update_latest_image(output, latest)
        return ProductResult(
            result_name, scan.scan_id, RunStatus.SUCCEEDED, outputs,
            f"ACTP NOAA generado | válidos={valid_count} | indeterminados={unknown_count} | S/D={missing_count}",
            time.monotonic() - started,
        )
