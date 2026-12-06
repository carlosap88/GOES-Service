from __future__ import annotations

import time
from pathlib import Path
from typing import Any, Mapping

import numpy as np
from netCDF4 import Dataset
from PIL import Image

from goes_service.core.atomic import update_latest_image
from goes_service.core.image_names import archived_filename
from goes_service.domain.models import ProductResult, RunStatus, Scan
from goes_service.products.base import BaseProduct
from goes_service.products.common.header import add_product_header
from goes_service.products.common.labels import apply_native_labels
from goes_service.products.common.remap import read_projection
from goes_service.products.common.output_paths import latest_filename, product_directory


def _channel_from_name(path: Path) -> int | None:
    name = path.name
    for token in name.split("_"):
        if token.startswith("M") and "C" in token:
            try:
                return int(token.rsplit("C", 1)[1][:2])
            except (ValueError, IndexError):
                pass
    for i in range(len(name) - 2):
        if name[i] == "C" and name[i + 1:i + 3].isdigit():
            return int(name[i + 1:i + 3])
    return None


def _files_by_channel(scan: Scan) -> dict[int, Path]:
    result: dict[int, Path] = {}
    for value in scan.metadata.get("files", []):
        path = Path(value)
        channel = _channel_from_name(path)
        if channel is not None:
            result[channel] = path
    return result


def _read_array(path: Path) -> np.ndarray:
    if not path.is_file():
        raise FileNotFoundError(path)

    with Dataset(path, mode="r") as dataset:
        if "CMI" in dataset.variables:
            data = dataset.variables["CMI"][:]
        elif "Rad" in dataset.variables:
            data = dataset.variables["Rad"][:]
        else:
            raise ValueError(f"{path.name} no contiene CMI ni Rad.")

        if np.ma.isMaskedArray(data):
            data = data.filled(np.nan)

        array = np.asarray(data, dtype=np.float32)

    array[~np.isfinite(array)] = np.nan
    return array


def _normalize(array: np.ndarray, low: float, high: float) -> np.ndarray:
    valid = array[np.isfinite(array)]
    if valid.size == 0:
        raise ValueError("La banda no contiene valores válidos.")

    lower = float(np.nanpercentile(valid, low))
    upper = float(np.nanpercentile(valid, high))

    if not np.isfinite(lower) or not np.isfinite(upper) or upper <= lower:
        lower = float(np.nanmin(valid))
        upper = float(np.nanmax(valid))

    if upper <= lower:
        return np.zeros(array.shape, dtype=np.uint8)

    scaled = (array - lower) / (upper - lower)
    scaled = np.nan_to_num(scaled, nan=0.0, posinf=1.0, neginf=0.0)
    return np.rint(np.clip(scaled, 0.0, 1.0) * 255.0).astype(np.uint8)


def _save_gray(
    path: Path, array: np.ndarray, config: Mapping[str, Any], scan: Scan, channel: int,
    source: Path,
) -> None:
    low = float(config.get("percentile_low", 1.0))
    high = float(config.get("percentile_high", 99.0))

    if not 0 <= low < high <= 100:
        raise ValueError(
            "percentile_low y percentile_high deben cumplir "
            "0 <= low < high <= 100."
        )

    path.parent.mkdir(parents=True, exist_ok=True)
    image = Image.fromarray(_normalize(array, low, high), mode="L")
    if config.get("_labels_file"):
        image = apply_native_labels(image.convert("RGB"), read_projection(source), Path(config["_labels_file"]))
    image = add_product_header(image, scan, f"BANDA C{channel:02d} GRIS")
    temporary = path.with_suffix(path.suffix + ".part")
    image.save(temporary, format="PNG", optimize=True, dpi=(300, 300))
    temporary.replace(path)


class BandsProduct(BaseProduct):
    """Genera quicklooks PNG en escala de grises por canal ABI."""

    name = "bands"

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
        result_name = str(config.get("_product_name", self.name))
        files = _files_by_channel(scan)

        configured = config.get("channels")
        if configured is None:
            channels = sorted(files)
        else:
            channels = sorted({int(value) for value in configured})

        if not channels:
            raise ValueError(
                f"El escaneo {scan.scan_id} no contiene canales."
            )

        missing = [channel for channel in channels if channel not in files]
        if missing:
            raise ValueError(f"Faltan canales para Bands: {missing}")

        domain = config.get("_domain", config.get("domain", {}))
        domain_id = str(domain.get("id", "DOMAIN")).upper() if isinstance(domain, Mapping) else "DOMAIN"
        satellite = scan.satellite.upper()
        layout = str(config.get("_output_layout", "standard"))
        jobs = []
        for channel in channels:
            layer = config.get("_label_layer")
            product = f"GOES_BANDS_C{channel:02d}" + (f"__{layer}" if layer else "")
            directory = product_directory(self.output_root, domain_id, satellite, product, layout)
            archive = directory / archived_filename(satellite, product, scan.observed_at, scan.scan_id)
            latest = directory / latest_filename(satellite, product)
            jobs.append((channel, archive, latest))
        write_latest = config.get("_write_latest", True)
        outputs = tuple(
            path for _, archive, latest in jobs
            for path in ((archive, latest) if write_latest else (archive,))
        )

        if dry_run:
            return ProductResult(
                result_name,
                scan.scan_id,
                RunStatus.SKIPPED,
                outputs,
                "dry-run: bandas no generadas",
                time.monotonic() - started,
            )

        for channel, archive, latest in jobs:
            array = _read_array(files[channel])
            _save_gray(archive, array, config, scan, channel, files[channel])
            if write_latest:
                update_latest_image(archive, latest)

        return ProductResult(
            result_name,
            scan.scan_id,
            RunStatus.SUCCEEDED,
            outputs,
            f"{len(jobs)} bandas generadas",
            time.monotonic() - started,
        )
