from __future__ import annotations

import logging
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .config import DownloadConfig
from .utils import belongs_to_satellite, extract_scan_id, scan_id_to_datetime


class NetcdfRetentionCleaner:
    """Limpia el NetCDF gestionado, por antigüedad o por número de escaneos."""

    def __init__(self, config: DownloadConfig, logger: logging.Logger) -> None:
        self.config = config
        self.logger = logger

    def clean(self, *, now: datetime | None = None) -> tuple[int, int]:
        if not self.config.netcdf_retention_enabled:
            return 0, 0

        age = self.config.netcdf_max_age_hours
        cutoff = None if age is None else (now or datetime.now(timezone.utc)) - timedelta(hours=age)
        deleted_files = cleaned_scans = 0
        base = self.config.input_dir.resolve()
        for satellite in self.config.satellites:
            root = base / satellite.code / self.config.product
            if not root.is_relative_to(base) or root == base or root.resolve() != root or not root.is_dir():
                continue
            deleted, cleaned = self._clean_product(root, satellite.code, cutoff)
            deleted_files += deleted
            cleaned_scans += cleaned
        return deleted_files, cleaned_scans

    def _clean_product(
        self, root: Path, satellite: str, cutoff: datetime | None,
    ) -> tuple[int, int]:
        grouped = self._group_netcdf_by_scan(root, satellite)
        ordered_scan_ids = sorted(grouped, reverse=True)
        protected = set(ordered_scan_ids[:self.config.netcdf_retention_scans])
        deleted_files = 0
        cleaned_scans = 0

        for scan_id in ordered_scan_ids:
            if cutoff is None:
                eligible = scan_id not in protected and self._is_processed(satellite, scan_id)
            else:
                observed = scan_id_to_datetime(scan_id)
                eligible = (
                    observed is not None and observed < cutoff
                    and self._has_ready_marker(satellite, scan_id)
                )
            if not eligible:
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

        if deleted_files:
            self._remove_empty_directories(root)
        return deleted_files, cleaned_scans

    def _group_netcdf_by_scan(self, root: Path, satellite: str) -> dict[str, list[Path]]:
        grouped: dict[str, list[Path]] = defaultdict(list)
        for path in root.rglob("*.nc"):
            if path.is_symlink() or not path.resolve().is_relative_to(root):
                continue
            scan_id = extract_scan_id(path.name)
            if (
                scan_id is not None and belongs_to_satellite(path.name, satellite)
                and path.name.startswith(f"OR_{self.config.product}-")
            ):
                grouped[scan_id].append(path)
        return dict(grouped)

    def _has_ready_marker(self, satellite: str, scan_id: str) -> bool:
        path = self.config.ready_dir / f"{satellite}_{scan_id}.ready"
        try:
            fields = dict(
                line.split("=", 1) for line in path.read_text(encoding="utf-8").splitlines()
                if "=" in line
            )
        except (OSError, UnicodeError):
            return False
        return (
            fields.get("satellite") == satellite and fields.get("scan_id") == scan_id
            and fields.get("product") == self.config.product
        )

    def _is_processed(self, satellite: str, scan_id: str) -> bool:
        done = self.config.state_dir / "DONE"
        return (done / f"{satellite}_{scan_id}.state").is_file() or (done / f"{scan_id}.state").is_file()

    def _remove_empty_directories(self, root: Path) -> None:
        directories = sorted(
            (path for path in root.rglob("*") if path.is_dir() and not path.is_symlink()),
            key=lambda path: len(path.parts),
            reverse=True,
        )
        for directory in directories:
            try:
                directory.rmdir()
            except OSError:
                pass
