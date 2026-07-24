from __future__ import annotations

import logging
from collections import defaultdict
from pathlib import Path

from .config import DownloadConfig
from .utils import extract_scan_id


class NetcdfRetentionCleaner:
    """Conserva los NetCDF de los últimos N escaneos procesados.

    Los PNG no se tocan. Un escaneo antiguo solo es elegible para limpieza
    cuando existe su marcador ``DONE`` creado por el procesador. De esta forma,
    un fallo de procesamiento nunca provoca la pérdida prematura de los .nc.
    """

    def __init__(self, config: DownloadConfig, logger: logging.Logger) -> None:
        self.config = config
        self.logger = logger

    def clean(self) -> tuple[int, int]:
        grouped = self._group_netcdf_by_scan()
        if len(grouped) <= self.config.netcdf_retention_scans:
            return 0, 0

        ordered_scan_ids = sorted(grouped, reverse=True)
        protected = set(ordered_scan_ids[: self.config.netcdf_retention_scans])
        deleted_files = 0
        cleaned_scans = 0

        for scan_id in ordered_scan_ids:
            if scan_id in protected or not self._is_processed(scan_id):
                continue

            scan_deleted = 0
            for path in grouped[scan_id]:
                try:
                    path.unlink(missing_ok=True)
                    scan_deleted += 1
                except OSError:
                    self.logger.exception(
                        "No se pudo eliminar NetCDF retenido: %s", path
                    )

            if scan_deleted:
                deleted_files += scan_deleted
                cleaned_scans += 1
                self.logger.info(
                    "Retención NetCDF | scan=%s | archivos eliminados=%d",
                    scan_id,
                    scan_deleted,
                )

        self._remove_empty_directories()
        return deleted_files, cleaned_scans

    def _group_netcdf_by_scan(self) -> dict[str, list[Path]]:
        grouped: dict[str, list[Path]] = defaultdict(list)
        if not self.config.input_dir.exists():
            return grouped

        for path in self.config.input_dir.rglob("*.nc"):
            scan_id = extract_scan_id(path.name)
            if scan_id is not None:
                grouped[scan_id].append(path)
        return dict(grouped)

    def _is_processed(self, scan_id: str) -> bool:
        return (self.config.state_dir / "DONE" / f"{scan_id}.state").is_file()

    def _remove_empty_directories(self) -> None:
        directories = sorted(
            (path for path in self.config.input_dir.rglob("*") if path.is_dir()),
            key=lambda path: len(path.parts),
            reverse=True,
        )
        for directory in directories:
            try:
                directory.rmdir()
            except OSError:
                pass
