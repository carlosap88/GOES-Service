"""Download independent NOAA Level 2 streams alongside ABI radiances."""

from __future__ import annotations

import logging
from datetime import datetime, timedelta
from pathlib import Path, PurePosixPath
from tempfile import NamedTemporaryFile

from .aws import NoaaS3Client
from .config import DownloadConfig
from .models import Satellite
from .utils import belongs_to_satellite, extract_scan_id, scan_id_to_datetime

CLOUD_PHASE_STREAM = "ABI-L2-ACTPF"
SCALAR_LEVEL2_STREAMS = {"cloud_top_height": "ABI-L2-ACHAF", "tpw": "ABI-L2-TPWF"}
INDEPENDENT_LEVEL2 = {"cloud_top_phase": CLOUD_PHASE_STREAM, **SCALAR_LEVEL2_STREAMS}

LEVEL2_PRODUCTS = (
    "GLM-L2-LCFA",
    "ABI-L2-RRQPEF",
    "ABI-L2-DMWF",
    "ABI-L2-DMWVF",
    "ABI-L2-ACMF",
    "ABI-L2-ACHAF",
    "ABI-L2-ACHTF",
    "ABI-L2-CTPF",
    CLOUD_PHASE_STREAM,
    "ABI-L2-CODF",
    "ABI-L2-CPSF",
    "ABI-L2-SSTF",
    "ABI-L2-TPWF",
)


def _observed_at(name: str) -> datetime | None:
    scan_id = extract_scan_id(name)
    return scan_id_to_datetime(scan_id) if scan_id else None


def _download(
    s3: NoaaS3Client, satellite: Satellite, key: str, size: int, target: Path,
) -> bool:
    if target.is_file() and target.stat().st_size == size:
        return False
    target.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=target.parent, suffix=".part", delete=False) as stream:
        temporary = Path(stream.name)
    try:
        s3.download_file(satellite.bucket, key, str(temporary))
        if temporary.stat().st_size != size:
            raise OSError(f"Tamaño NetCDF incorrecto: {key}")
        temporary.replace(target)
    finally:
        temporary.unlink(missing_ok=True)
    return True


def _sync_stream(
    s3: NoaaS3Client, satellite: Satellite, product: str, root: Path,
    start: datetime, end: datetime, logger: logging.Logger,
) -> bool:
    hour = start.replace(minute=0, second=0, microsecond=0)
    candidates: dict[str, tuple[str, int]] = {}
    failed = False
    while hour <= end:
        prefix = f"{product}/{hour:%Y/%j/%H}/"
        hour += timedelta(hours=1)
        try:
            objects = s3.list_nc_files(satellite.bucket, prefix)
        except Exception:
            logger.exception("No se pudo consultar s3://%s/%s", satellite.bucket, prefix)
            failed = True
            continue
        for item in objects:
            key, size = item["Key"], item["Size"]
            name = PurePosixPath(key).name
            observed = _observed_at(name)
            if (not key.startswith(prefix) or key != prefix + name or size <= 0
                    or observed is None or not start <= observed <= end
                    or not belongs_to_satellite(name, satellite.code)):
                continue
            observation = name.partition("_c")[0]
            candidate = (key, size)
            if observation not in candidates or candidate > candidates[observation]:
                candidates[observation] = candidate

    downloaded = 0
    for key, size in sorted(candidates.values()):
        try:
            target = root.joinpath(*PurePosixPath(key).parts[1:])
            downloaded += _download(s3, satellite, key, size, target)
        except Exception:
            logger.exception("No se pudo descargar s3://%s/%s", satellite.bucket, key)
            failed = True
    logger.log(
        logging.INFO if candidates else logging.WARNING,
        "NOAA L2 | %s | %s | disponibles=%d | nuevos=%d",
        satellite.code, product, len(candidates), downloaded,
    )
    return bool(candidates) and not failed


def sync_level2(
    s3: NoaaS3Client, config: DownloadConfig, reference: datetime,
    logger: logging.Logger, *, historical: bool = False,
    products: tuple[str, ...] = LEVEL2_PRODUCTS,
) -> int:
    """Fill each stream's rolling window without emitting ABI READY markers."""
    if not set(products).issubset(LEVEL2_PRODUCTS):
        raise ValueError("Flujo NOAA Level 2 no soportado")
    start = reference - (timedelta(minutes=10) if historical else timedelta(hours=2))
    end = reference + timedelta(minutes=10) if historical else reference
    failed = False
    for satellite in config.satellites:
        if satellite.code != "G19":
            continue
        for product in products:
            root = config.input_dir.resolve() / satellite.code / product
            if root.resolve() != root:
                logger.error("Ruta de adquisición NOAA L2 no válida: %s", root)
                failed = True
                continue
            if not _sync_stream(s3, satellite, product, root, start, end, logger):
                failed = True
    return int(failed)


def clean_level2(config: DownloadConfig, reference: datetime, logger: logging.Logger) -> int:
    """Expire managed Level 2 inputs even when background acquisition is disabled."""
    if not config.netcdf_retention_enabled:
        return 0
    cutoff = reference - timedelta(hours=min(config.netcdf_max_age_hours or 24, 24))
    base = config.input_dir.resolve() / "G19"
    deleted = 0
    for product in LEVEL2_PRODUCTS:
        root = base / product
        if root.resolve() != root:
            continue
        for path in root.glob("*/*/*/*.nc"):
            observed = _observed_at(path.name)
            if (observed is None or observed >= cutoff or path.is_symlink()
                    or not path.resolve().is_relative_to(root)
                    or not belongs_to_satellite(path.name, "G19")
                    or not path.name.startswith(f"OR_{product}")):
                continue
            try:
                path.unlink(missing_ok=True)
                deleted += 1
            except OSError:
                logger.exception("No se pudo limpiar %s", path)
    return deleted
