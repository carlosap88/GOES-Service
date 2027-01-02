"""Download independent NOAA Level 2 streams alongside ABI radiances."""

from __future__ import annotations

import logging
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path, PurePosixPath
from tempfile import NamedTemporaryFile

from .aws import NoaaS3Client
from .config import DownloadConfig
from .models import Satellite
from .utils import belongs_to_satellite, extract_scan_id, scan_id_to_datetime

CLOUD_PHASE_STREAM = "ABI-L2-ACTPF"
FLS_STREAM = "ABI-L2-GFLSF"
DMW_STREAM = "ABI-L2-DMWF"
FED_STREAM = "GLM-L2-GLMF"  # CSPP Geo local grid, not a NOAA S3 prefix.
LWP_STREAM = "DIRMA-L2-LWP"  # logical stream, never downloaded as a file.
LWP_INPUTS = ("ABI-L2-CODF", "ABI-L2-CPSF", CLOUD_PHASE_STREAM)
SCALAR_LEVEL2_STREAMS = {
    "cloud_top_height": "ABI-L2-ACHAF", "tpw": "ABI-L2-TPWF",
    "fog_low_stratus": FLS_STREAM, "glm_fed": FED_STREAM, "cloud_lwp": LWP_STREAM,
}
INDEPENDENT_LEVEL2 = {"cloud_top_phase": CLOUD_PHASE_STREAM, "dmw": DMW_STREAM, **SCALAR_LEVEL2_STREAMS}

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
    FLS_STREAM,
)


def level2_identity(name: str, product: str, satellite: str = "G19"):
    """Return confirmed start, end, creation. FLS uses calendar dates; ABI/GLM use DOY."""
    if product == FLS_STREAM:
        pattern = rf"(?:OR[_-])?{product}-M\d_v\d+r\d+_{satellite}_s(\d{{15}})_e(\d{{15}})_c(\d{{15}})\.nc"
        match = re.fullmatch(pattern, name, re.IGNORECASE)
        if match is None:
            return None
        def parse(value):
            return datetime.strptime(value[:14], "%Y%m%d%H%M%S").replace(
                tzinfo=timezone.utc, microsecond=int(value[14]) * 100000)
    else:
        prefix = "CG_" if product == FED_STREAM else "OR[_-]"
        suffix = "" if product == "GLM-L2-LCFA" else r"-M\d"
        if product == DMW_STREAM:
            suffix += "C14"  # homogeneous IR window wind vectors; no mixing channels.
        pattern = rf"{prefix}{re.escape(product)}{suffix}(?:_v\d+r\d+)?_{satellite}_s(\d{{14}})_e(\d{{14}})_c(\d{{14,15}})\.nc"
        match = re.fullmatch(pattern, name)
        if match is None:
            return None
        parse = scan_id_to_datetime
    try:
        observed, ended, created = (parse(value) for value in match.groups())
    except (ValueError, IndexError):
        return None
    if None in (observed, ended, created) or not observed <= ended <= created:
        return None
    return observed, ended, created


def _observed_at(name: str) -> datetime | None:
    if FLS_STREAM in name:
        identity = level2_identity(name, FLS_STREAM)
        return identity[0] if identity else None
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
            special = product in {FLS_STREAM, DMW_STREAM, "GLM-L2-LCFA"}
            if special and level2_identity(name, product, satellite.code) is None:
                continue
            if (not key.startswith(prefix) or key != prefix + name or size <= 0
                    or observed is None or not start <= observed <= end
                    or not belongs_to_satellite(name.upper(), satellite.code)):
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
    if not set(products).issubset((*LEVEL2_PRODUCTS, LWP_STREAM, FED_STREAM)):
        raise ValueError("Flujo NOAA Level 2 no soportado")
    wants_fed = FED_STREAM in products
    requested = set(products)
    if LWP_STREAM in requested:
        requested.remove(LWP_STREAM)
        requested.update(LWP_INPUTS)
    requested.discard(FED_STREAM)
    if wants_fed and config.glm_gridding_script:
        requested.add("GLM-L2-LCFA")
    start = reference - (timedelta(minutes=10) if historical else timedelta(hours=2))
    end = reference + timedelta(minutes=10) if historical else reference
    failed = False
    for satellite in config.satellites:
        if satellite.code != "G19":
            continue
        for product in sorted(requested):
            root = config.input_dir.resolve() / satellite.code / product
            if root.resolve() != root:
                logger.error("Ruta de adquisición NOAA L2 no válida: %s", root)
                failed = True
                continue
            stream_start = max(start, reference - timedelta(minutes=15)) if product == "GLM-L2-LCFA" and wants_fed else start
            if not _sync_stream(s3, satellite, product, root, stream_start, end, logger):
                failed = True
        if wants_fed:
            from .glm import grid_latest_minute
            if not grid_latest_minute(config, satellite, start, end, logger):
                failed = True
    return int(failed)


def clean_level2(config: DownloadConfig, reference: datetime, logger: logging.Logger) -> int:
    """Expire managed Level 2 inputs even when background acquisition is disabled."""
    if not config.netcdf_retention_enabled:
        return 0
    cutoff = reference - timedelta(hours=min(config.netcdf_max_age_hours or 24, 24))
    base = config.input_dir.resolve() / "G19"
    deleted = 0
    for product in (*LEVEL2_PRODUCTS, FED_STREAM):
        root = base / product
        if root.resolve() != root:
            continue
        for path in root.glob("*/*/*/*.nc"):
            observed = _observed_at(path.name)
            if (observed is None or observed >= cutoff or path.is_symlink()
                    or not path.resolve().is_relative_to(root)
                    or not belongs_to_satellite(path.name.upper(), "G19")
                    or not (
                        level2_identity(path.name, product) is not None
                        if product in {FLS_STREAM, FED_STREAM} else path.name.startswith(f"OR_{product}")
                    )):
                continue
            try:
                path.unlink(missing_ok=True)
                deleted += 1
            except OSError:
                logger.exception("No se pudo limpiar %s", path)
    return deleted
