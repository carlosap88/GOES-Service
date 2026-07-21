#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""Gestión transaccional de escaneos GOES para productos derivados.

El descargador publica marcadores globales en::

    /data/State/GOES/ready/G19_<scan_id>.ready

Cada producto mantiene su propio estado, evitando que True Color, bandas y
hotspot compitan por el mismo marcador::

    /data/State/GOES/products/<producto>/processing
    /data/State/GOES/products/<producto>/done
    /data/State/GOES/products/<producto>/error

El marcador global ``ready`` no se mueve ni se elimina desde este módulo.
"""

from __future__ import annotations

import json
import os
import re
import socket
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

READY_PATTERN = re.compile(
    r"^(?P<satellite>G(?:16|18|19))_(?P<scan_id>\d{14})\.ready$"
)

SATELLITES: dict[str, dict[str, str]] = {
    "G19": {"name": "GOES-19", "number": "19", "code": "G19"},
    "G16": {"name": "GOES-16", "number": "16", "code": "G16"},
    "G18": {"name": "GOES-18", "number": "18", "code": "G18"},
}


class WorkflowError(RuntimeError):
    """Error controlado del flujo de procesamiento GOES."""


@dataclass(frozen=True, slots=True)
class ScanTask:
    """Escaneo reclamado por un producto."""

    product: str
    satellite: dict[str, str]
    scan_id: str
    scan_datetime: datetime
    ready_file: Path
    processing_file: Path
    done_file: Path
    error_file: Path
    band_files: dict[int, Path]


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def scan_id_to_datetime(scan_id: str) -> datetime:
    """Convierte ``AAAAJJJHHMMSSd`` a un ``datetime`` UTC."""

    if not re.fullmatch(r"\d{14}", scan_id):
        raise WorkflowError(f"scan_id NOAA inválido: {scan_id!r}")

    try:
        base = datetime.strptime(scan_id[:13], "%Y%j%H%M%S").replace(
            tzinfo=timezone.utc
        )
        return base.replace(microsecond=int(scan_id[13]) * 100_000)
    except (ValueError, IndexError) as exc:
        raise WorkflowError(f"No se pudo interpretar scan_id={scan_id}") from exc


def _safe_product_name(product: str) -> str:
    normalized = re.sub(r"[^A-Za-z0-9_.-]+", "_", product.strip()).strip("._")
    if not normalized:
        raise WorkflowError("El nombre del producto está vacío o es inválido.")
    return normalized


def ensure_workflow_directories(
    state_base_dir: Path = Path("/data/State/GOES"),
    product: str = "default",
) -> dict[str, Path]:
    """Crea y devuelve las carpetas globales y específicas del producto."""

    product = _safe_product_name(product)
    directories = {
        "ready": state_base_dir / "ready",
        "product": state_base_dir / "products" / product,
        "processing": state_base_dir / "products" / product / "processing",
        "done": state_base_dir / "products" / product / "done",
        "error": state_base_dir / "products" / product / "error",
    }

    for directory in directories.values():
        directory.mkdir(parents=True, exist_ok=True)

    return directories


def parse_ready_file(ready_file: Path) -> tuple[dict[str, str], str, datetime]:
    match = READY_PATTERN.fullmatch(ready_file.name)
    if match is None:
        raise WorkflowError(f"Marcador READY inválido: {ready_file.name}")

    satellite_code = match.group("satellite")
    scan_id = match.group("scan_id")

    try:
        satellite = SATELLITES[satellite_code]
    except KeyError as exc:
        raise WorkflowError(f"Satélite no soportado: {satellite_code}") from exc

    return satellite.copy(), scan_id, scan_id_to_datetime(scan_id)


def find_band_file(
    *,
    input_base_dir: Path,
    abi_product: str,
    satellite_code: str,
    scan_id: str,
    band: int,
) -> Path:
    """Localiza exactamente una banda del escaneo solicitado."""

    band_code = f"{band:02d}"
    band_dir = input_base_dir / satellite_code / abi_product / f"B{band_code}"
    pattern = (
        f"OR_ABI-L2-{abi_product.split('ABI-L2-', 1)[-1]}-M*C{band_code}_"
        f"{satellite_code}_s{scan_id}_e*.nc"
    )

    candidates = sorted(band_dir.glob(pattern))

    # Compatibilidad con nombres construidos directamente desde ABI_PRODUCT.
    if not candidates:
        candidates = sorted(
            band_dir.glob(
                f"OR_{abi_product}-M*C{band_code}_{satellite_code}_"
                f"s{scan_id}_e*.nc"
            )
        )

    valid = [path for path in candidates if path.is_file() and path.stat().st_size > 0]

    if not valid:
        raise WorkflowError(
            f"No se encontró C{band_code} para {satellite_code} scan={scan_id} "
            f"en {band_dir}"
        )

    if len(valid) > 1:
        # NOAA puede publicar más de una versión. Se utiliza la más reciente.
        valid.sort(key=lambda path: (path.stat().st_mtime_ns, path.name), reverse=True)

    return valid[0]


def find_required_bands(
    *,
    input_base_dir: Path,
    abi_product: str,
    satellite_code: str,
    scan_id: str,
    required_bands: Iterable[int],
) -> dict[int, Path]:
    bands = tuple(dict.fromkeys(int(band) for band in required_bands))
    if not bands:
        raise WorkflowError("No se definieron bandas requeridas.")

    return {
        band: find_band_file(
            input_base_dir=input_base_dir,
            abi_product=abi_product,
            satellite_code=satellite_code,
            scan_id=scan_id,
            band=band,
        )
        for band in bands
    }


def _write_json_atomic(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    temp_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    os.replace(temp_path, path)


def _claim_marker(path: Path, payload: dict[str, Any]) -> bool:
    """Crea un marcador con O_EXCL; devuelve False si otro proceso ganó."""

    path.parent.mkdir(parents=True, exist_ok=True)
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL

    try:
        descriptor = os.open(path, flags, 0o664)
    except FileExistsError:
        return False

    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            json.dump(payload, stream, ensure_ascii=False, indent=2, sort_keys=True)
            stream.write("\n")
    except Exception:
        path.unlink(missing_ok=True)
        raise

    return True


def recover_stale_processing(
    *,
    state_base_dir: Path,
    product: str,
    stale_after_minutes: int = 120,
) -> int:
    """Libera reclamos abandonados tras una caída o corte del proceso."""

    directories = ensure_workflow_directories(state_base_dir, product)
    now_timestamp = utc_now().timestamp()
    recovered = 0

    for processing_file in directories["processing"].glob("*.processing"):
        age_minutes = (now_timestamp - processing_file.stat().st_mtime) / 60.0
        if age_minutes <= stale_after_minutes:
            continue

        stale_error = directories["error"] / processing_file.name.replace(
            ".processing", ".error"
        )
        _write_json_atomic(
            stale_error,
            {
                "status": "error",
                "reason": "processing_stale_recovered",
                "recovered_at": utc_now().isoformat(),
                "source_processing_file": str(processing_file),
            },
        )
        processing_file.unlink(missing_ok=True)
        recovered += 1

    return recovered


def claim_next_scan(
    *,
    product: str,
    required_bands: Iterable[int],
    input_base_dir: Path = Path("/data/Input/GOES"),
    state_base_dir: Path = Path("/data/State/GOES"),
    abi_product: str = "ABI-L2-CMIPF",
    oldest_first: bool = True,
    max_age_minutes: float | None = None,
    stale_after_minutes: int = 120,
) -> ScanTask | None:
    """Reclama atómicamente el siguiente READY pendiente para un producto.

    ``None`` significa que no existen escaneos pendientes utilizables.
    """

    product = _safe_product_name(product)
    directories = ensure_workflow_directories(state_base_dir, product)
    recover_stale_processing(
        state_base_dir=state_base_dir,
        product=product,
        stale_after_minutes=stale_after_minutes,
    )

    ready_files = [
        path
        for path in directories["ready"].glob("*.ready")
        if READY_PATTERN.fullmatch(path.name)
    ]
    ready_files.sort(key=lambda path: path.name, reverse=not oldest_first)

    now = utc_now()

    for ready_file in ready_files:
        satellite, scan_id, scan_datetime = parse_ready_file(ready_file)
        stem = f"{satellite['code']}_{scan_id}"
        processing_file = directories["processing"] / f"{stem}.processing"
        done_file = directories["done"] / f"{stem}.done"
        error_file = directories["error"] / f"{stem}.error"

        if done_file.exists() or processing_file.exists():
            continue

        if max_age_minutes is not None:
            age = (now - scan_datetime).total_seconds() / 60.0
            if age > max_age_minutes or age < -5:
                continue

        # Validar archivos antes de reclamar para no bloquear tareas incompletas.
        try:
            band_files = find_required_bands(
                input_base_dir=input_base_dir,
                abi_product=abi_product,
                satellite_code=satellite["code"],
                scan_id=scan_id,
                required_bands=required_bands,
            )
        except WorkflowError:
            continue

        payload = {
            "status": "processing",
            "product": product,
            "satellite": satellite,
            "scan_id": scan_id,
            "scan_datetime": scan_datetime.isoformat(),
            "claimed_at": utc_now().isoformat(),
            "pid": os.getpid(),
            "host": socket.gethostname(),
            "ready_file": str(ready_file),
            "bands": {f"C{band:02d}": str(path) for band, path in band_files.items()},
        }

        if not _claim_marker(processing_file, payload):
            continue

        error_file.unlink(missing_ok=True)

        return ScanTask(
            product=product,
            satellite=satellite,
            scan_id=scan_id,
            scan_datetime=scan_datetime,
            ready_file=ready_file,
            processing_file=processing_file,
            done_file=done_file,
            error_file=error_file,
            band_files=band_files,
        )

    return None


def mark_done(
    task: ScanTask,
    *,
    generated_files: Iterable[Path] = (),
    details: dict[str, Any] | None = None,
) -> Path:
    payload: dict[str, Any] = {
        "status": "done",
        "product": task.product,
        "satellite": task.satellite,
        "scan_id": task.scan_id,
        "scan_datetime": task.scan_datetime.isoformat(),
        "completed_at": utc_now().isoformat(),
        "generated_files": [str(path) for path in generated_files],
    }
    if details:
        payload["details"] = details

    _write_json_atomic(task.done_file, payload)
    task.processing_file.unlink(missing_ok=True)
    task.error_file.unlink(missing_ok=True)
    return task.done_file


def mark_error(
    task: ScanTask,
    error: BaseException | str,
    *,
    details: dict[str, Any] | None = None,
) -> Path:
    payload: dict[str, Any] = {
        "status": "error",
        "product": task.product,
        "satellite": task.satellite,
        "scan_id": task.scan_id,
        "scan_datetime": task.scan_datetime.isoformat(),
        "failed_at": utc_now().isoformat(),
        "error_type": type(error).__name__ if isinstance(error, BaseException) else "Error",
        "error": str(error),
    }
    if details:
        payload["details"] = details

    _write_json_atomic(task.error_file, payload)
    task.processing_file.unlink(missing_ok=True)
    return task.error_file


def release_task(task: ScanTask) -> None:
    """Libera un reclamo sin marcarlo como completado ni fallido."""

    task.processing_file.unlink(missing_ok=True)
