from __future__ import annotations

import logging

from goes_service.download import Downloader
from goes_service.download.config import DownloadConfig

log = logging.getLogger(__name__)


class NativeDownloadProvider:
    """Adaptador de descarga NOAA integrado al proceso principal."""

    def __init__(
        self,
        config: DownloadConfig,
        *,
        logger: logging.Logger | None = None,
    ) -> None:
        self.config = config
        self.logger = logger or log

    def fetch(self, *, dry_run: bool = False) -> int:
        if dry_run:
            self.logger.info("Dry-run: descarga NOAA omitida.")
            return 0

        self.logger.info(
            "Iniciando descarga NOAA nativa: producto=%s, canales=%s",
            self.config.product,
            list(self.config.channels),
        )

        exit_code = Downloader(
            config=self.config,
            logger=self.logger,
        ).run()

        if exit_code:
            self.logger.warning(
                "La descarga NOAA terminó con código %d.",
                exit_code,
            )
        else:
            self.logger.info("Descarga NOAA finalizada correctamente.")

        return exit_code
