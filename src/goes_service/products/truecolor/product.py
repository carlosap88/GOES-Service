from __future__ import annotations

import re
import shutil
import textwrap
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Mapping

import numpy as np
from matplotlib import get_data_path
from PIL import Image, ImageDraw, ImageFont

from goes_service.domain.exceptions import MissingProductInputError
from goes_service.domain.models import ProductResult, RunStatus, Scan
from goes_service.products.base import BaseProduct
from goes_service.products.common.boundaries import apply_boundaries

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


def _timestamp(scan: Scan) -> str:
    if scan.observed_at is not None:
        return scan.observed_at.strftime("%Y%m%dT%H%M%SZ")
    return _safe_component(scan.scan_id, "SCAN")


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


def _add_header(
    image: Image.Image, satellite: str, source_id: str, observed_at: datetime
) -> Image.Image:
    platform = re.fullmatch(r"(?:GOES[-_ ]?|G)(\d{2})", satellite.strip(), re.I)
    if platform is None:
        platform = re.fullmatch(r"GOES[-_]?(\d{2})", source_id, re.I)
    label = f"GOES-{platform[1]}" if platform else source_id
    utc = observed_at.replace(tzinfo=observed_at.tzinfo or timezone.utc).astimezone(timezone.utc)
    lima = utc.astimezone(timezone(timedelta(hours=-5)))
    title = f"{label} ABI RGB TRUE COLOR {utc:%Y-%m-%d %H:%M} UTC (Local LIM {lima:%H:%M}) | DIRMA - FAP"

    font_path = Path(get_data_path()) / "fonts" / "ttf" / "DejaVuSansMono.ttf"
    font = ImageFont.truetype(str(font_path), size=max(12, round(image.width * 0.021)))
    padding = max(3, round(font.size * 0.45))
    available_width = max(1, image.width - 2 * padding)
    if font.getlength(title) > available_width and font.size > 12:
        size = max(12, int(font.size * available_width / font.getlength(title)))
        font = ImageFont.truetype(str(font_path), size=size)
    columns = max(1, int((image.width - 2 * padding) / font.getlength("M")))
    lines = textwrap.fill(title, width=columns)
    draw = ImageDraw.Draw(image)
    _, top, _, bottom = draw.multiline_textbbox((0, 0), lines, font=font)
    header_height = bottom - top + 2 * padding
    result = Image.new("RGB", (image.width, image.height + header_height), "black")
    result.paste(image, (0, header_height))
    ImageDraw.Draw(result).multiline_text((padding, padding - top), lines, font=font, fill="white")
    return result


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
        result_name = str(config.get("_product_name", self.name)).strip()
        files = _files_by_channel(scan)
        missing = [channel for channel in (1, 2, 3) if channel not in files]
        if missing:
            available = ", ".join(f"C{channel:02d}" for channel in sorted(files)) or "ninguno"
            raise MissingProductInputError(
                "TrueColor requiere C01, C02 y C03; "
                f"faltan: {', '.join(f'C{channel:02d}' for channel in missing)}. "
                f"Canales disponibles: {available}."
            )

        product_id = _safe_component(
            config.get("product_id") or config.get("_product_id") or "GOES_TRUECOLOR",
            "GOES_TRUECOLOR",
        )
        domain_id = _domain_id(config)
        source_id = _source_id(config, scan, files[2])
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
                "dry-run: TrueColor no generado",
                time.monotonic() - started,
            )

        observation_time = scan.observed_at
        if observation_time is None:
            raise ValueError(f"El escaneo {scan.scan_id} no tiene observed_at.")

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
        data = np.asarray(rgb, dtype=np.float32)
        if data.ndim != 3 or data.shape[2] != 3:
            raise ValueError(f"TrueColor produjo una matriz inválida: {data.shape}")
        data = np.nan_to_num(data, nan=0.0, posinf=1.0, neginf=0.0)
        pixels = np.rint(np.clip(data, 0.0, 1.0) * 255.0).astype(np.uint8)
        image = Image.fromarray(pixels, mode="RGB")
        image = apply_boundaries(image, domain, self.project_root, config)
        image = _add_header(image, scan.satellite, source_id, observation_time)

        _atomic_save(output, image)
        _atomic_copy(output, latest)

        return ProductResult(
            result_name,
            scan.scan_id,
            RunStatus.SUCCEEDED,
            outputs,
            (
                f"TrueColor generado en {domain_id}/{source_id}/{product_id}; "
                "latest.png actualizado"
            ),
            time.monotonic() - started,
        )
