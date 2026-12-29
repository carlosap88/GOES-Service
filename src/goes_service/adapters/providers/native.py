from __future__ import annotations

import logging
from dataclasses import replace
from datetime import datetime, timezone

from goes_service.core.errors import LockError
from goes_service.core.locking import ProcessLock
from goes_service.download import Downloader
from goes_service.download.auxiliary import clean_level2, sync_level2
from goes_service.download.config import DownloadConfig
from goes_service.download.retention import NetcdfRetentionCleaner

log = logging.getLogger(__name__)


class NativeDownloadProvider:
    """Adaptador de descarga NOAA integrado al proceso principal."""

    def __init__(
        self,
        config: DownloadConfig,
        *,
        logger: logging.Logger | None = None,
        level2_enabled: bool = False,
    ) -> None:
        self.config = config
        self.logger = logger or log
        self.level2_enabled = level2_enabled

    def fetch(
        self, *, dry_run: bool = False, at: datetime | None = None, latest_only: bool = False,
        channels: tuple[int, ...] | None = None,
    ) -> int:
        if dry_run:
            self.logger.info("Dry-run: descarga NOAA omitida.")
            return 0

        download_config = self.config if channels is None else replace(
            self.config, channels=channels, metadata_only=not channels,
        )
        if latest_only:
            download_config = replace(download_config, max_scans_per_run=1)
        self.logger.info(
            "Iniciando descarga NOAA nativa: producto=%s, canales=%s",
            self.config.product,
            list(download_config.channels),
        )

        downloader = Downloader(
            config=download_config,
            logger=self.logger,
        )
        exit_code = downloader.run() if at is None else downloader.run(at=at)

        if self.level2_enabled and at is None and exit_code not in {75, 130}:
            try:
                # La sincronización Level 2 comparte el mismo bloqueo que ABI.
                with ProcessLock(self.config.lock_file, timeout=0):
                    level2_code = sync_level2(
                        downloader.s3,
                        self.config,
                        datetime.now(timezone.utc),
                        self.logger,
                    )
            except LockError:
                self.logger.warning(
                    "Adquisición Level 2 omitida: otro proceso mantiene el bloqueo NOAA."
                )
                exit_code = 75
            else:
                exit_code = exit_code or level2_code

        if at is not None:
            self.logger.info("Retención NetCDF omitida durante la consulta histórica.")
        elif exit_code == 75:
            self.logger.warning("Retención NetCDF omitida: otro proceso mantiene el bloqueo NOAA.")
        elif exit_code == 130:
            self.logger.info("Retención NetCDF omitida tras una interrupción del usuario.")
        else:
            self.clean_netcdf()

        if exit_code:
            self.logger.warning(
                "La descarga NOAA terminó con código %d.",
                exit_code,
            )
        else:
            self.logger.info("Descarga NOAA finalizada correctamente.")

        return exit_code

    def clean_netcdf(self) -> None:
        if not self.config.netcdf_retention_enabled:
            self.logger.info("Retención NetCDF desactivada para este almacenamiento.")
            return

        try:
            # Comparte el bloqueo del descargador para no eliminar un archivo
            # mientras una ejecución NOAA independiente todavía lo escribe.
            with ProcessLock(self.config.lock_file, timeout=0):
                deleted_files, cleaned_scans = NetcdfRetentionCleaner(
                    self.config,
                    self.logger,
                ).clean()
                deleted_files += clean_level2(
                    self.config,
                    datetime.now(timezone.utc),
                    self.logger,
                )
        except LockError:
            self.logger.warning(
                "Retención NetCDF omitida: otro proceso mantiene el bloqueo NOAA."
            )
            return

        self.logger.info(
            "Retención NetCDF finalizada: límite=%s, escaneos limpiados=%d, "
            "archivos eliminados=%d.",
            (
                f"{self.config.netcdf_max_age_hours} h"
                if self.config.netcdf_max_age_hours is not None
                else f"{self.config.netcdf_retention_scans} escaneos"
            ),
            cleaned_scans,
            deleted_files,
        )
