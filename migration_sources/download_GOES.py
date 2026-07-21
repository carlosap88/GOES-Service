#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
Descargador operacional incremental de imágenes ABI GOES en formato NetCDF.

Prioridad de satélites:
    1. GOES-19
    2. GOES-16
    3. GOES-18

Características:
- Consulta datos públicos NOAA Open Data en AWS S3.
- Busca todos los escaneos completos dentro del periodo recuperable.
- Descarga únicamente archivos nuevos o incompletos.
- Verifica que todos los canales pertenezcan al mismo escaneo.
- Usa archivos temporales ".part" y reemplazo atómico.
- Valida el tamaño final de cada archivo.
- Crea un marcador ".ready" por cada escaneo completo.
- Evita ejecuciones simultáneas mediante archivo de bloqueo con PID.
- Detecta y elimina bloqueos huérfanos.
- Recupera escaneos pendientes sin limitarse únicamente al más reciente.
"""

from __future__ import annotations

import logging
import os
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import boto3
from botocore import UNSIGNED
from botocore.config import Config


# =============================================================================
# CONFIGURACIÓN
# =============================================================================

PRODUCT = "ABI-L2-CMIPF"

SATELLITES: tuple[dict[str, str], ...] = (
    {"name": "GOES-19", "code": "G19", "bucket": "noaa-goes19"},
    {"name": "GOES-16", "code": "G16", "bucket": "noaa-goes16"},
    {"name": "GOES-18", "code": "G18", "bucket": "noaa-goes18"},
)

CHANNELS: tuple[int, ...] = (1, 2, 3, 4, 5, 6, 7, 9, 13, 15)

HOURS_BACK = 3
MAX_AGE_MINUTES = HOURS_BACK * 60
MAX_SCANS_PER_RUN = HOURS_BACK * 6
REQUIRE_COMPLETE_SCAN = True

CONNECT_TIMEOUT = 20
READ_TIMEOUT = 180
MAX_RETRIES = 5


# =============================================================================
# RUTAS
# =============================================================================

STORAGE = Path("/data")
INPUT_DIR = STORAGE / "Input" / "GOES"
LOG_DIR = STORAGE / "Logs"
STATE_DIR = STORAGE / "State" / "GOES"
READY_DIR = STATE_DIR / "ready"
LOCK_FILE = STORAGE / "goes_downloader.lock"

LOG_DIR.mkdir(parents=True, exist_ok=True)
READY_DIR.mkdir(parents=True, exist_ok=True)


# =============================================================================
# LOGGING
# =============================================================================

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler(LOG_DIR / "goes_downloader.log", encoding="utf-8"),
    ],
)

logger = logging.getLogger("goes_downloader")


# =============================================================================
# EXPRESIONES REGULARES
# =============================================================================

SCAN_START_PATTERN = re.compile(r"_s(?P<scan_start>\d{14})")
CHANNEL_PATTERN = re.compile(r"-M\dC(?P<channel>\d{2})_G\d{2}_")


# =============================================================================
# BLOQUEO DE EJECUCIÓN
# =============================================================================

def process_is_running(pid: int) -> bool:
    """Comprueba si un PID continúa activo."""

    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def acquire_lock() -> int | None:
    """Obtiene un bloqueo exclusivo y elimina bloqueos huérfanos."""

    if LOCK_FILE.exists():
        try:
            stored_pid = int(LOCK_FILE.read_text(encoding="utf-8").strip())
        except (OSError, ValueError):
            stored_pid = None

        if stored_pid is not None and process_is_running(stored_pid):
            logger.warning(
                "Ya existe una ejecución activa con PID %d. Se cancela esta ejecución.",
                stored_pid,
            )
            return None

        logger.warning("Se encontró un bloqueo huérfano: %s", LOCK_FILE)
        LOCK_FILE.unlink(missing_ok=True)

    try:
        file_descriptor = os.open(
            LOCK_FILE,
            os.O_CREAT | os.O_EXCL | os.O_WRONLY,
        )
        os.write(file_descriptor, str(os.getpid()).encode("utf-8"))
        logger.info("Bloqueo adquirido con PID %d.", os.getpid())
        return file_descriptor
    except FileExistsError:
        logger.warning("Otra ejecución adquirió el bloqueo simultáneamente.")
        return None


def release_lock(file_descriptor: int | None) -> None:
    """Libera el archivo de bloqueo."""

    if file_descriptor is None:
        return

    try:
        os.close(file_descriptor)
    finally:
        LOCK_FILE.unlink(missing_ok=True)


# =============================================================================
# CLIENTE AWS
# =============================================================================

def create_s3_client():
    """Crea un cliente público S3 sin credenciales."""

    return boto3.client(
        "s3",
        config=Config(
            signature_version=UNSIGNED,
            connect_timeout=CONNECT_TIMEOUT,
            read_timeout=READ_TIMEOUT,
            retries={"max_attempts": MAX_RETRIES, "mode": "standard"},
        ),
    )


# =============================================================================
# UTILIDADES TEMPORALES
# =============================================================================

def extract_scan_id(s3_key: str) -> str | None:
    """Extrae el identificador temporal NOAA desde una clave S3."""

    match = SCAN_START_PATTERN.search(Path(s3_key).name)
    return match.group("scan_start") if match else None


def scan_id_to_datetime(scan_id: str) -> datetime | None:
    """Convierte un identificador NOAA AAAAJJJHHMMSSd a datetime UTC."""

    try:
        base_datetime = datetime.strptime(
            scan_id[:13],
            "%Y%j%H%M%S",
        ).replace(tzinfo=timezone.utc)
        tenth_second = int(scan_id[13])
        return base_datetime.replace(microsecond=tenth_second * 100_000)
    except (ValueError, IndexError):
        return None


def calculate_age_minutes(scan_datetime: datetime, reference_time: datetime) -> float:
    """Calcula la antigüedad del escaneo en minutos."""

    return (reference_time - scan_datetime).total_seconds() / 60.0


# =============================================================================
# CANALES
# =============================================================================

def extract_channel(s3_key: str) -> int | None:
    """Extrae el número de canal del nombre del archivo."""

    match = CHANNEL_PATTERN.search(Path(s3_key).name)
    return int(match.group("channel")) if match else None


def belongs_to_satellite(s3_key: str, satellite_code: str) -> bool:
    """Comprueba que el archivo pertenezca al satélite solicitado."""

    return f"_{satellite_code}_" in Path(s3_key).name


# =============================================================================
# CONSULTA NOAA S3
# =============================================================================

def build_prefix(date_time: datetime) -> str:
    """Construye PRODUCTO/AÑO/DÍA-JULIANO/HORA/."""

    return f"{PRODUCT}/{date_time:%Y}/{date_time:%j}/{date_time:%H}/"


def list_nc_files(s3_client, bucket: str, prefix: str) -> list[dict[str, Any]]:
    """Lista todos los NetCDF disponibles en un prefijo NOAA."""

    files: list[dict[str, Any]] = []
    paginator = s3_client.get_paginator("list_objects_v2")

    for page in paginator.paginate(Bucket=bucket, Prefix=prefix):
        for item in page.get("Contents", []):
            key = item.get("Key", "")
            if key.lower().endswith(".nc"):
                files.append(item)

    return files


def get_satellite_files(
    s3_client,
    satellite: dict[str, str],
    reference_time: datetime,
) -> list[dict[str, Any]]:
    """Consulta una sola vez cada hora comprendida en HOURS_BACK."""

    files: list[dict[str, Any]] = []
    consulted_prefixes: set[str] = set()

    for hours_ago in range(HOURS_BACK):
        prefix = build_prefix(reference_time - timedelta(hours=hours_ago))

        if prefix in consulted_prefixes:
            continue

        consulted_prefixes.add(prefix)
        logger.info(
            "Consultando %s: s3://%s/%s",
            satellite["name"],
            satellite["bucket"],
            prefix,
        )

        try:
            files.extend(
                list_nc_files(
                    s3_client=s3_client,
                    bucket=satellite["bucket"],
                    prefix=prefix,
                )
            )
        except Exception as error:
            logger.warning(
                "No se pudo consultar %s en %s: %s",
                satellite["name"],
                prefix,
                error,
            )

    return files


# =============================================================================
# AGRUPACIÓN Y VALIDACIÓN DE ESCANEOS
# =============================================================================

def group_files_by_scan(
    files: list[dict[str, Any]],
    satellite: dict[str, str],
) -> dict[str, dict[int, dict[str, Any]]]:
    """Agrupa los archivos por scan_id y canal."""

    scans: dict[str, dict[int, dict[str, Any]]] = {}
    requested_channels = set(CHANNELS)

    for item in files:
        s3_key = item.get("Key", "")

        if not belongs_to_satellite(s3_key, satellite["code"]):
            continue

        channel = extract_channel(s3_key)
        scan_id = extract_scan_id(s3_key)

        if channel is None or scan_id is None or channel not in requested_channels:
            continue

        scan_files = scans.setdefault(scan_id, {})
        previous_item = scan_files.get(channel)

        if previous_item is None:
            scan_files[channel] = item
            continue

        previous_modified = previous_item.get("LastModified")
        current_modified = item.get("LastModified")

        if previous_modified is None or (
            current_modified is not None and current_modified > previous_modified
        ):
            scan_files[channel] = item

    return scans


def find_valid_scans(
    scans: dict[str, dict[int, dict[str, Any]]],
    reference_time: datetime,
) -> list[tuple[str, datetime, dict[int, dict[str, Any]]]]:
    """Retorna todos los escaneos completos dentro del periodo recuperable."""

    required_channels = set(CHANNELS)
    valid_scans: list[tuple[str, datetime, dict[int, dict[str, Any]]]] = []

    for scan_id, scan_files in scans.items():
        scan_datetime = scan_id_to_datetime(scan_id)

        if scan_datetime is None:
            continue

        if REQUIRE_COMPLETE_SCAN and not required_channels.issubset(scan_files):
            continue

        age_minutes = calculate_age_minutes(scan_datetime, reference_time)

        if age_minutes < -5 or age_minutes > MAX_AGE_MINUTES:
            continue

        valid_scans.append((scan_id, scan_datetime, scan_files))

    valid_scans.sort(key=lambda item: item[1])
    return valid_scans[-MAX_SCANS_PER_RUN:]


def select_available_satellite(
    s3_client,
    reference_time: datetime,
) -> tuple[
    dict[str, str] | None,
    list[tuple[str, datetime, dict[int, dict[str, Any]]]],
]:
    """Selecciona el primer satélite prioritario con escaneos completos."""

    for satellite in SATELLITES:
        logger.info("=" * 75)
        logger.info("Evaluando disponibilidad de %s", satellite["name"])

        files = get_satellite_files(s3_client, satellite, reference_time)

        if not files:
            logger.warning("%s no tiene archivos disponibles.", satellite["name"])
            continue

        scans = group_files_by_scan(files, satellite)
        valid_scans = find_valid_scans(scans, reference_time)

        if not valid_scans:
            logger.warning(
                "%s no tiene escaneos completos en los últimos %d minutos.",
                satellite["name"],
                MAX_AGE_MINUTES,
            )
            continue

        logger.info(
            "%s | Escaneos completos encontrados: %d",
            satellite["name"],
            len(valid_scans),
        )
        return satellite, valid_scans

    return None, []


# =============================================================================
# VALIDACIÓN LOCAL Y ESTADOS READY
# =============================================================================

def get_output_path(
    satellite: dict[str, str],
    channel: int,
    s3_key: str,
) -> Path:
    """Construye la ruta local del archivo NetCDF."""

    return (
        INPUT_DIR
        / satellite["code"]
        / PRODUCT
        / f"B{channel:02d}"
        / Path(s3_key).name
    )


def file_is_complete(output_path: Path, expected_size: int) -> bool:
    """Comprueba existencia y tamaño esperado."""

    return output_path.is_file() and output_path.stat().st_size == expected_size


def scan_is_complete_locally(
    satellite: dict[str, str],
    scan_files: dict[int, dict[str, Any]],
) -> bool:
    """Comprueba que todos los canales estén completos localmente."""

    for channel in CHANNELS:
        item = scan_files.get(channel)

        if item is None:
            return False

        output_path = get_output_path(
            satellite=satellite,
            channel=channel,
            s3_key=item["Key"],
        )

        if not file_is_complete(output_path, int(item["Size"])):
            return False

    return True


def get_ready_path(satellite: dict[str, str], scan_id: str) -> Path:
    """Construye la ruta del marcador READY."""

    return READY_DIR / f"{satellite['code']}_{scan_id}.ready"


def mark_scan_ready(
    satellite: dict[str, str],
    scan_id: str,
    scan_datetime: datetime,
) -> Path:
    """Crea atómicamente el marcador READY del escaneo."""

    ready_path = get_ready_path(satellite, scan_id)
    temporary_path = ready_path.with_suffix(".ready.tmp")

    temporary_path.write_text(
        (
            f"satellite={satellite['code']}\n"
            f"scan_id={scan_id}\n"
            f"scan_utc={scan_datetime.isoformat()}\n"
            f"ready_utc={datetime.now(timezone.utc).isoformat()}\n"
        ),
        encoding="utf-8",
    )

    temporary_path.replace(ready_path)
    logger.info("%s | Escaneo READY: %s", satellite["code"], ready_path)
    return ready_path


# =============================================================================
# DESCARGA
# =============================================================================

def download_if_new(
    s3_client,
    satellite: dict[str, str],
    channel: int,
    item: dict[str, Any],
) -> str:
    """Descarga un archivo nuevo o reemplaza uno incompleto."""

    output_path = get_output_path(
        satellite=satellite,
        channel=channel,
        s3_key=item["Key"],
    )
    expected_size = int(item["Size"])
    output_path.parent.mkdir(parents=True, exist_ok=True)

    if file_is_complete(output_path, expected_size):
        logger.info(
            "%s C%02d ya descargado: %s",
            satellite["code"],
            channel,
            output_path.name,
        )
        return "existing"

    if output_path.exists():
        logger.warning(
            "%s C%02d incompleto; será reemplazado: %s",
            satellite["code"],
            channel,
            output_path.name,
        )

    temporary_path = output_path.with_suffix(output_path.suffix + ".part")
    temporary_path.unlink(missing_ok=True)

    logger.info(
        "%s C%02d descargando: %s",
        satellite["code"],
        channel,
        output_path.name,
    )

    try:
        s3_client.download_file(
            Bucket=satellite["bucket"],
            Key=item["Key"],
            Filename=str(temporary_path),
        )

        downloaded_size = temporary_path.stat().st_size

        if downloaded_size != expected_size:
            raise IOError(
                f"Tamaño incorrecto para {output_path.name}: "
                f"esperado={expected_size}, descargado={downloaded_size}"
            )

        temporary_path.replace(output_path)
    except Exception:
        temporary_path.unlink(missing_ok=True)
        raise

    logger.info(
        "%s C%02d descarga completada: %s",
        satellite["code"],
        channel,
        output_path,
    )
    return "downloaded"


def download_complete_scan(
    s3_client,
    satellite: dict[str, str],
    scan_id: str,
    scan_datetime: datetime,
    scan_files: dict[int, dict[str, Any]],
) -> tuple[int, int, list[int]]:
    """Descarga y valida todos los canales de un escaneo."""

    downloaded = 0
    existing = 0
    failed: list[int] = []

    logger.info("-" * 75)
    logger.info(
        "%s | Escaneo %s UTC | ID: %s",
        satellite["code"],
        scan_datetime.strftime("%Y-%m-%d %H:%M:%S"),
        scan_id,
    )

    for channel in CHANNELS:
        item = scan_files.get(channel)

        if item is None:
            logger.warning(
                "%s | Scan %s | C%02d ausente.",
                satellite["code"],
                scan_id,
                channel,
            )
            failed.append(channel)
            continue

        try:
            status = download_if_new(
                s3_client=s3_client,
                satellite=satellite,
                channel=channel,
                item=item,
            )
            downloaded += status == "downloaded"
            existing += status == "existing"
        except Exception:
            logger.exception(
                "%s | Scan %s | Error descargando C%02d.",
                satellite["code"],
                scan_id,
                channel,
            )
            failed.append(channel)

    if failed:
        logger.error(
            "%s | Scan %s incompleto. Canales fallidos: %s",
            satellite["code"],
            scan_id,
            failed,
        )
        return downloaded, existing, failed

    if not scan_is_complete_locally(satellite, scan_files):
        logger.error(
            "%s | Scan %s no superó la validación local.",
            satellite["code"],
            scan_id,
        )
        return downloaded, existing, list(CHANNELS)

    mark_scan_ready(satellite, scan_id, scan_datetime)
    logger.info("%s | Scan %s completamente disponible.", satellite["code"], scan_id)
    return downloaded, existing, []


# =============================================================================
# MAIN
# =============================================================================

def main() -> int:
    """Consulta NOAA y descarga todos los escaneos completos pendientes."""

    lock_descriptor = acquire_lock()

    if lock_descriptor is None:
        return 0

    try:
        reference_time = datetime.now(timezone.utc)
        s3_client = create_s3_client()

        logger.info("=" * 75)
        logger.info("Inicio UTC: %s", reference_time.strftime("%Y-%m-%d %H:%M:%S"))
        logger.info("Producto: %s", PRODUCT)
        logger.info("Canales solicitados: %s", list(CHANNELS))
        logger.info("Periodo recuperable: %d minutos", MAX_AGE_MINUTES)

        satellite, valid_scans = select_available_satellite(
            s3_client=s3_client,
            reference_time=reference_time,
        )

        if satellite is None or not valid_scans:
            logger.error(
                "No existen escaneos completos recientes de "
                "GOES-19, GOES-16 ni GOES-18."
            )
            return 1

        total_downloaded = 0
        total_existing = 0
        successful_scans = 0
        already_ready_scans = 0
        failed_scans: list[str] = []

        for scan_id, scan_datetime, scan_files in valid_scans:
            ready_path = get_ready_path(satellite, scan_id)

            if ready_path.exists():
                logger.info(
                    "%s | Scan %s ya está marcado como READY.",
                    satellite["code"],
                    scan_id,
                )
                already_ready_scans += 1
                continue

            downloaded, existing, failed_channels = download_complete_scan(
                s3_client=s3_client,
                satellite=satellite,
                scan_id=scan_id,
                scan_datetime=scan_datetime,
                scan_files=scan_files,
            )

            total_downloaded += downloaded
            total_existing += existing

            if failed_channels:
                failed_scans.append(scan_id)
            else:
                successful_scans += 1

        logger.info("=" * 75)
        logger.info("Satélite utilizado: %s", satellite["name"])
        logger.info("Escaneos encontrados: %d", len(valid_scans))
        logger.info("Escaneos completados: %d", successful_scans)
        logger.info("Escaneos ya READY: %d", already_ready_scans)
        logger.info("Escaneos fallidos: %s", failed_scans or "ninguno")
        logger.info("Archivos nuevos descargados: %d", total_downloaded)
        logger.info("Archivos que ya existían: %d", total_existing)
        logger.info("=" * 75)

        return 1 if failed_scans else 0

    except KeyboardInterrupt:
        logger.warning("Ejecución interrumpida por el usuario.")
        return 130
    except Exception:
        logger.exception("Error general durante la ejecución.")
        return 1
    finally:
        release_lock(lock_descriptor)


if __name__ == "__main__":
    raise SystemExit(main())
