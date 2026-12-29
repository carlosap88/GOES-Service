from __future__ import annotations

import logging
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .config import DownloadConfig
from .utils import belongs_to_satellite, extract_scan_id, scan_id_to_datetime


class NetcdfRetentionCleaner:
    """Retiene NetCDF recientes y elimina archivos de escaneos con estado DONE."""

    def __init__(self, config: DownloadConfig, logger: logging.Logger) -> None:
        self.config = config
        self.logger = logger

    def plan(self, *, now: datetime | None = None) -> dict[str, list[Path]]:
        """Devuelve el plan de borrado sin modificar archivos."""
        plan: dict[str, list[Path]] = {"netcdf": [], "aux": []}
        if not self.config.netcdf_retention_enabled:
            return plan

        age = self.config.netcdf_max_age_hours
        cutoff = (
            None
            if age is None
            else (now or datetime.now(timezone.utc)) - timedelta(hours=min(age, 24))
        )
        base = self.config.input_dir.resolve()

        for satellite in self.config.satellites:
            root = base / satellite.code / self.config.product
            if (
                not root.is_relative_to(base)
                or root == base
                or root.resolve() != root
                or not root.is_dir()
                or root.is_symlink()
            ):
                continue

            grouped = self._group_netcdf_by_scan(root, satellite.code)
            ordered_scan_ids = sorted(grouped, reverse=True)
            protected = set(ordered_scan_ids[: self.config.netcdf_retention_scans])

            def eligible(
                scan_id: str,
                *,
                satellite_code: str = satellite.code,
                protected_scan_ids: set[str] = protected,
            ) -> bool:
                if not self._is_processed(satellite_code, scan_id):
                    return False
                if cutoff is None:
                    return scan_id not in protected_scan_ids
                observed = scan_id_to_datetime(scan_id)
                return observed is not None and observed < cutoff

            eligible_ids = {
                scan_id for scan_id in ordered_scan_ids if eligible(scan_id)
            }

            for scan_id in sorted(eligible_ids):
                for netcdf in grouped[scan_id]:
                    plan["netcdf"].append(netcdf)
                    sidecar = Path(f"{netcdf}.aux.xml")
                    if sidecar.is_file() and not sidecar.is_symlink():
                        plan["aux"].append(sidecar)

            # Sidecars huérfanos: solo se eliminan si el escaneo terminó (DONE)
            # y cumple el mismo criterio de antigüedad/retención.
            for sidecar in root.rglob("*.nc.aux.xml"):
                if sidecar.is_symlink() or not sidecar.is_file():
                    continue
                if not sidecar.resolve().is_relative_to(root):
                    continue
                netcdf = Path(str(sidecar)[:-len(".aux.xml")])
                if netcdf.exists():
                    continue
                orphan_scan_id = extract_scan_id(sidecar.name)
                if orphan_scan_id is None or not eligible(orphan_scan_id):
                    continue
                plan["aux"].append(sidecar)

        for category in plan:
            plan[category] = sorted(set(plan[category]))
        return plan

    def clean(
        self,
        *,
        now: datetime | None = None,
        dry_run: bool = False,
    ) -> tuple[int, int]:
        if not self.config.netcdf_retention_enabled:
            return 0, 0

        plan = self.plan(now=now)
        if dry_run:
            deleted = len(plan["netcdf"]) + len(plan["aux"])
            scan_ids = {
                scan_id
                for path in (*plan["netcdf"], *plan["aux"])
                if (scan_id := extract_scan_id(path.name)) is not None
            }
            return deleted, len(scan_ids)

        deleted_files = 0
        cleaned_scan_ids: set[str] = set()
        paired_aux = {Path(f"{path}.aux.xml") for path in plan["netcdf"]}

        for netcdf in plan["netcdf"]:
            sidecar = Path(f"{netcdf}.aux.xml")
            scan_id = extract_scan_id(netcdf.name)
            try:
                if sidecar in plan["aux"] and sidecar.is_file():
                    sidecar.unlink()
                    deleted_files += 1
                    if scan_id:
                        cleaned_scan_ids.add(scan_id)
                if netcdf.is_file():
                    netcdf.unlink()
                    deleted_files += 1
                    if scan_id:
                        cleaned_scan_ids.add(scan_id)
            except OSError:
                self.logger.exception(
                    "No se pudo eliminar el NetCDF/auxiliar retenido: %s", netcdf
                )
                # Si el sidecar está ocupado, no se fuerza el borrado del NetCDF.
                continue

        for sidecar in plan["aux"]:
            if sidecar in paired_aux or not sidecar.exists():
                continue
            try:
                sidecar.unlink()
                deleted_files += 1
                scan_id = extract_scan_id(sidecar.name)
                if scan_id:
                    cleaned_scan_ids.add(scan_id)
            except OSError:
                self.logger.exception(
                    "No se pudo eliminar el sidecar huérfano: %s", sidecar
                )

        if deleted_files:
            base = self.config.input_dir.resolve()
            for satellite in self.config.satellites:
                root = base / satellite.code / self.config.product
                if root.is_dir() and root.resolve() == root:
                    self._remove_empty_directories(root)

        for scan_id in sorted(cleaned_scan_ids):
            self.logger.info("Retención NetCDF | scan=%s | limpieza completada", scan_id)

        return deleted_files, len(cleaned_scan_ids)

    def _group_netcdf_by_scan(
        self,
        root: Path,
        satellite: str,
    ) -> dict[str, list[Path]]:
        grouped: dict[str, list[Path]] = defaultdict(list)
        for path in root.rglob("*.nc"):
            if path.is_symlink() or not path.is_file():
                continue
            if not path.resolve().is_relative_to(root):
                continue
            scan_id = extract_scan_id(path.name)
            if (
                scan_id is not None
                and belongs_to_satellite(path.name, satellite)
                and path.name.startswith(f"OR_{self.config.product}-")
            ):
                grouped[scan_id].append(path)
        return dict(grouped)

    def _is_processed(self, satellite: str, scan_id: str) -> bool:
        done = self.config.state_dir / "DONE"
        return (
            (done / f"{satellite}_{scan_id}.state").is_file()
            or (done / f"{scan_id}.state").is_file()
        )

    def _remove_empty_directories(self, root: Path) -> None:
        directories = sorted(
            (
                path for path in root.rglob("*")
                if path.is_dir() and not path.is_symlink()
            ),
            key=lambda path: len(path.parts),
            reverse=True,
        )
        for directory in directories:
            try:
                directory.rmdir()
            except OSError:
                pass
