from __future__ import annotations

import time
from pathlib import Path
from typing import Any, Mapping

import numpy as np
from netCDF4 import Dataset
from PIL import Image, ImageOps

from goes_service.domain.models import ProductResult, RunStatus, Scan
from goes_service.products.base import BaseProduct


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
    """Indexa los archivos del escaneo por número de canal."""

    files: dict[int, Path] = {}

    for value in scan.metadata.get("files", []):
        path = Path(value)
        channel = _channel_from_name(path)

        if channel is not None:
            files[channel] = path

    return files


def _read_array(path: Path) -> np.ndarray:
    """Lee CMI o Rad desde un archivo NetCDF ABI."""

    if not path.is_file():
        raise FileNotFoundError(path)

    with Dataset(path, mode="r") as dataset:
        if "CMI" in dataset.variables:
            data = dataset.variables["CMI"][:]
        elif "Rad" in dataset.variables:
            data = dataset.variables["Rad"][:]
        else:
            raise ValueError(
                f"{path.name} no contiene las variables CMI ni Rad."
            )

        if np.ma.isMaskedArray(data):
            data = data.filled(np.nan)

        array = np.asarray(data, dtype=np.float32)

    array[~np.isfinite(array)] = np.nan
    return array


def _normalize(
    array: np.ndarray,
    percentile_low: float,
    percentile_high: float,
) -> np.ndarray:
    """Normaliza el arreglo al intervalo de imagen de 8 bits."""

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
    scaled = np.nan_to_num(
        scaled,
        nan=0.0,
        posinf=1.0,
        neginf=0.0,
    )

    return np.rint(
        np.clip(scaled, 0.0, 1.0) * 255.0
    ).astype(np.uint8)


def _save_gray(
    path: Path,
    array: np.ndarray,
    config: Mapping[str, Any],
) -> None:
    """Guarda el canal como PNG en escala de grises."""

    percentile_low = float(config.get("percentile_low", 1.0))
    percentile_high = float(config.get("percentile_high", 99.0))

    if not 0 <= percentile_low < percentile_high <= 100:
        raise ValueError(
            "percentile_low y percentile_high deben cumplir "
            "0 <= low < high <= 100."
        )

    pixels = _normalize(
        array,
        percentile_low,
        percentile_high,
    )
    image = Image.fromarray(pixels, mode="L")

    variant = str(config.get("variant", "standard")).strip().lower()
    if variant == "alternative":
        image = ImageOps.invert(image)
    elif variant != "standard":
        raise ValueError(
            f"Variante de canal no soportada: {variant!r}."
        )

    path.parent.mkdir(parents=True, exist_ok=True)

    temporary = path.with_suffix(path.suffix + ".part")
    image.save(temporary, format="PNG", optimize=True)
    temporary.replace(path)


class SingleChannelProduct(BaseProduct):
    """Genera un único quicklook PNG para un canal ABI solicitado."""

    name = "single_channel"

    def __init__(
        self,
        project_root: Path,
        output_root: Path,
    ) -> None:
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
        result_name = str(
            config.get("_product_name", self.name)
        ).strip()
        
        try:
            channel = int(config["channel"])
        except KeyError as exc:
            raise ValueError(
                "SingleChannelProduct requiere config['channel']."
            ) from exc
        except (TypeError, ValueError) as exc:
            raise ValueError(
                f"Canal ABI inválido: {config.get('channel')!r}."
            ) from exc

        if not 1 <= channel <= 16:
            raise ValueError(
                f"El canal ABI debe estar entre 1 y 16: {channel}."
            )

        files = _files_by_channel(scan)

        if channel not in files:
            available = ", ".join(
                f"C{value:02d}" for value in sorted(files)
            ) or "ninguno"

            raise ValueError(
                f"El escaneo {scan.scan_id} no contiene C{channel:02d}. "
                f"Canales disponibles: {available}."
            )

        product_id = str(
            config.get("product_id")
            or config.get("_product_id")
            or f"GOES_CH{channel:02d}"
        ).strip().upper()

        output_subdir = str(
            config.get("output_subdir", "single_channel")
        ).strip()

        base = (
            self.output_root
            / output_subdir
            / product_id.lower()
            / scan.scan_id
        )
        output = base / f"{scan.scan_id}_C{channel:02d}.png"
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

        array = _read_array(files[channel])
        _save_gray(output, array, config)

        return ProductResult(
            result_name,
            scan.scan_id,
            RunStatus.SUCCEEDED,
            outputs,
            f"{product_id}: C{channel:02d} generado",
            time.monotonic() - started,
        )
