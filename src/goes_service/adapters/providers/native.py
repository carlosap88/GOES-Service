from __future__ import annotations

import logging
from dataclasses import replace
from datetime import datetime, timezone

from goes_service.download import Downloader
from goes_service.download.auxiliary import LEVEL2_PRODUCTS, clean_level2, sync_level2
from goes_service.download.config import DownloadConfig
from goes_service.download.cira import sync_cira, clean_cira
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
        level2_products: tuple[str, ...] = (), level2_only: bool = False,
        cira_products: tuple[str, ...] = (),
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
        # Los productos Level 2 tienen su propio tiempo de observación y no
        # dependen de un marcador READY ni de canales ABI L1b completos.
        exit_code = 0 if level2_only else (
            downloader.run() if at is None else downloader.run(at=at)
        )

        if exit_code == 130:
            self.logger.warning("Descarga NOAA cancelada; se omiten Level 2 y la retención.")
            return 130

        if self.level2_enabled or level2_products:
            streams = tuple(dict.fromkeys((*LEVEL2_PRODUCTS, *level2_products))) if self.level2_enabled else level2_products
            # Una solicitud activa de L2 se adquiere aun con descarga de fondo desactivada.
            level2_code = sync_level2(
                downloader.s3, self.config, at or datetime.now(timezone.utc),
                self.logger, historical=at is not None, products=streams,
            )
            exit_code = exit_code or level2_code

        if cira_products:
            cira_code = sync_cira(self.config, at or datetime.now(timezone.utc), self.logger, historical=at is not None, products=cira_products)
            exit_code = exit_code or cira_code

        if at is not None:
            self.logger.info("Retención NetCDF omitida durante la consulta histórica.")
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
        if self.config.netcdf_retention_enabled:
            deleted_files, cleaned_scans = NetcdfRetentionCleaner(
                self.config,
                self.logger,
            ).clean()
            deleted_files += clean_level2(self.config, datetime.now(timezone.utc), self.logger)
            deleted_files += clean_cira(self.config, datetime.now(timezone.utc))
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
