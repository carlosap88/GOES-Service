from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

from goes_service.download.utils import extract_scan_id


IMAGE_EXTENSIONS = frozenset({
    ".png", ".webp", ".jpg", ".jpeg", ".tif", ".tiff", ".gif"
})


def _has_done_marker(state_root: Path, scan_id: str | None) -> bool:
    if not scan_id:
        return False
    done_dir = state_root / "DONE"
    return (
        (done_dir / f"{scan_id}.state").is_file()
        or any(done_dir.glob(f"*_{scan_id}.state"))
    )


def remove_older_than(
    root: Path,
    age: timedelta,
    *,
    dry_run: bool = False,
    now: datetime | None = None,
) -> list[Path]:
    """Elimina archivos de un directorio cuya fecha de modificación supera age."""
    reference = now or datetime.now(timezone.utc)
    cutoff = reference.timestamp() - age.total_seconds()
    removed: list[Path] = []

    if not root.exists():
        return removed

    for path in root.rglob("*"):
        if not path.is_file():
            continue
        try:
            if path.stat().st_mtime >= cutoff:
                continue
            removed.append(path)
            if not dry_run:
                path.unlink(missing_ok=True)
        except OSError:
            continue

    return removed


def cleanup_goes_storage(
    input_root: Path,
    output_root: Path,
    state_root: Path,
    *,
    output_hours: int = 12,
    dry_run: bool = False,
    now: datetime | None = None,
) -> dict[str, list[Path]]:
    """Retiene imágenes recientes y elimina NetCDF de escaneos ya procesados.

    Las imágenes del árbol output se conservan por su mtime durante output_hours.
    Los NetCDF y sus sidecars .nc.aux.xml se eliminan de todas las bandas cuando
    el escaneo tiene marcador DONE. Los escaneos READY/PROCESSING/ERROR o sin
    marcador DONE se preservan para no interrumpir descargas ni reprocesos.
    """
    if output_hours < 1:
        raise ValueError("output_hours debe ser >= 1")

    reference = now or datetime.now(timezone.utc)
    cutoff = reference.timestamp() - timedelta(hours=output_hours).total_seconds()

    removed_images: list[Path] = []
    removed_netcdf: list[Path] = []
    removed_aux: list[Path] = []

    if output_root.exists():
        for path in output_root.rglob("*"):
            if not path.is_file() or path.suffix.lower() not in IMAGE_EXTENSIONS:
                continue
            try:
                if path.stat().st_mtime >= cutoff:
                    continue
                removed_images.append(path)
                if not dry_run:
                    path.unlink(missing_ok=True)
            except OSError:
                continue

    if input_root.exists():
        netcdf_files = sorted(input_root.rglob("*.nc"))
        for netcdf in netcdf_files:
            scan_id = extract_scan_id(netcdf.name)
            if not _has_done_marker(state_root, scan_id):
                continue

            sidecar = Path(f"{netcdf}.aux.xml")
            try:
                if sidecar.is_file():
                    removed_aux.append(sidecar)
                    if not dry_run:
                        sidecar.unlink(missing_ok=True)
                removed_netcdf.append(netcdf)
                if not dry_run:
                    netcdf.unlink(missing_ok=True)
            except OSError:
                # Se continúa con los demás canales aunque un archivo esté ocupado.
                continue

        # Limpia sidecars huérfanos que ya no tienen su .nc, si el escaneo terminó.
        for sidecar in input_root.rglob("*.nc.aux.xml"):
            if sidecar in removed_aux:
                continue
            scan_id = extract_scan_id(sidecar.name)
            if not _has_done_marker(state_root, scan_id):
                continue
            try:
                removed_aux.append(sidecar)
                if not dry_run:
                    sidecar.unlink(missing_ok=True)
            except OSError:
                continue

    if not dry_run:
        for root in (input_root, output_root):
            if not root.exists():
                continue
            directories = sorted(
                (path for path in root.rglob("*") if path.is_dir()),
                key=lambda path: len(path.parts),
                reverse=True,
            )
            for directory in directories:
                try:
                    directory.rmdir()
                except OSError:
                    pass

    return {
        "images": removed_images,
        "netcdf": removed_netcdf,
        "aux": removed_aux,
    }
