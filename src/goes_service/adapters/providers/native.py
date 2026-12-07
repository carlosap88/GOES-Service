from __future__ import annotations

import logging
from dataclasses import replace
from datetime import datetime, timezone

from goes_service.download import Downloader
from goes_service.download.auxiliary import sync_level2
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
    ) -> int:
        if dry_run:
            self.logger.info("Dry-run: descarga NOAA omitida.")
            return 0

        self.logger.info(
            "Iniciando descarga NOAA nativa: producto=%s, canales=%s",
            self.config.product,
            list(self.config.channels),
        )

        download_config = replace(self.config, max_scans_per_run=1) if latest_only else self.config
        downloader = Downloader(
            config=download_config,
            logger=self.logger,
        )
        exit_code = downloader.run() if at is None else downloader.run(at=at)

        if self.level2_enabled and exit_code != 130:
            level2_code = sync_level2(
                downloader.s3, self.config, at or datetime.now(timezone.utc),
                self.logger, historical=at is not None,
            )
            exit_code = exit_code or level2_code

        if at is not None:
            self.logger.info("Retención NetCDF omitida durante la consulta histórica.")
        elif self.config.netcdf_retention_enabled:
            deleted_files, cleaned_scans = NetcdfRetentionCleaner(
                self.config,
                self.logger,
            ).clean()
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

        else:
            self.logger.info("Retención NetCDF desactivada para este almacenamiento.")

        if exit_code:
            self.logger.warning(
                "La descarga NOAA terminó con código %d.",
                exit_code,
            )
        else:
            self.logger.info("Descarga NOAA finalizada correctamente.")

        return exit_code
