from __future__ import annotations

import logging
import sys
from datetime import datetime, timezone
from typing import Any

from .aws import NoaaS3Client
from .config import DownloadConfig, default_download_config
from .lock import ProcessLock
from .scanner import ScanFinder
from .storage import DownloadStorage


def build_logger(config: DownloadConfig) -> logging.Logger:
    """Construye el logger utilizado por el módulo de descarga."""

    logger = logging.getLogger("goes_service.download")
    logger.setLevel(logging.INFO)
    logger.propagate = False

    if logger.handlers:
        return logger

    formatter = logging.Formatter(
        "%(asctime)s | %(levelname)s | %(message)s",
        "%Y-%m-%d %H:%M:%S",
    )

    stream_handler = logging.StreamHandler(sys.stdout)
    stream_handler.setFormatter(formatter)

    file_handler = logging.FileHandler(
        config.log_dir / "goes_downloader.log",
        encoding="utf-8",
    )
    file_handler.setFormatter(formatter)

    logger.addHandler(stream_handler)
    logger.addHandler(file_handler)

    return logger


class Downloader:
    """Orquesta el descubrimiento y la descarga de escaneos NOAA."""

    def __init__(
        self,
        config: DownloadConfig | None = None,
        logger: logging.Logger | None = None,
    ) -> None:
        self.config = config or default_download_config()

        self.config.validate()
        self.config.ensure_directories()

        self.logger = logger or build_logger(self.config)

        self.lock = ProcessLock(
            self.config.lock_file,
            self.logger,
        )

        self.s3 = NoaaS3Client(
            self.config,
            self.logger,
        )

        self.scan_finder = ScanFinder(
            self.config,
            self.s3,
            self.logger,
        )

        self.storage = DownloadStorage(
            self.config,
            self.s3,
            self.logger,
        )

    def run(self, *, at: datetime | None = None) -> int:
        """
        Ejecuta el proceso completo de descarga.

        Returns:
            0 cuando la ejecución termina correctamente.
            1 cuando no hay escaneos o alguna descarga falla.
            130 cuando la ejecución es interrumpida por el usuario.
        """

        if not self.lock.acquire():
            return 0

        try:
            return self._run_locked(at)

        except KeyboardInterrupt:
            return 130

        except Exception:
            self.logger.exception(
                "Error general durante la ejecución."
            )
            return 1

        finally:
            self.lock.release()

    def _run_locked(self, at: datetime | None = None) -> int:
        """
        Ejecuta el flujo principal mientras el bloqueo está adquirido.

        Este método separa la lógica operativa del manejo del bloqueo
        y del control general de excepciones.
        """

        reference_time = at if at is not None else datetime.now(timezone.utc)

        self._log_start()

        satellite, scans = (
            self._discover_scans(reference_time) if at is None
            else self.scan_finder.select_available_satellite(reference_time, historical=True)
        )

        if satellite is None or not scans:
            self.logger.error(
                "No existen escaneos completos recientes."
            )
            return 1

        self.logger.info(
            "NOAA | última observación completa=%s",
            max(scan.scan_datetime for scan in scans).isoformat(),
        )

        (
            total_downloaded,
            total_existing,
            completed,
            already_ready,
            failed_scans,
        ) = self._download_scans(scans)

        self._log_summary(
            satellite=satellite,
            scans=scans,
            total_downloaded=total_downloaded,
            total_existing=total_existing,
            completed=completed,
            already_ready=already_ready,
            failed_scans=failed_scans,
        )

        return 1 if failed_scans else 0

    def _log_start(self) -> None:
        """Registra la configuración principal de la descarga."""

        self.logger.info(
            "Producto: %s",
            self.config.product,
        )

        self.logger.info(
            "Canales: %s",
            list(self.config.channels),
        )

    def _discover_scans(
        self,
        reference_time: datetime,
    ) -> tuple[Any, list[Any]]:
        """Selecciona el satélite y los escaneos disponibles."""

        satellite, scans = (
            self.scan_finder.select_available_satellite(
                reference_time
            )
        )

        return satellite, scans

    def _download_scans(
        self,
        scans: list[Any],
    ) -> tuple[int, int, int, int, list[str]]:
        """
        Descarga los escaneos que todavía no poseen marcador READY.

        Returns:
            Una tupla con:

            - archivos nuevos;
            - archivos existentes;
            - escaneos completados;
            - escaneos previamente completados;
            - identificadores de escaneos fallidos.
        """

        total_downloaded = 0
        total_existing = 0
        completed = 0
        already_ready = 0
        failed_scans: list[str] = []

        for scan in scans:
            if self._is_scan_ready(scan):
                already_ready += 1
                continue

            downloaded, existing, failed = (
                self.storage.download_complete_scan(scan)
            )

            total_downloaded += downloaded
            total_existing += existing

            if failed:
                failed_scans.append(scan.scan_id)
            else:
                completed += 1

        return (
            total_downloaded,
            total_existing,
            completed,
            already_ready,
            failed_scans,
        )

    def _is_scan_ready(self, scan: Any) -> bool:
        """Indica si el escaneo ya posee un marcador READY."""

        ready_path = self.storage.get_ready_path(
            scan.satellite,
            scan.scan_id,
        )

        done_path = self.config.state_dir / "DONE" / f"{scan.satellite.code}_{scan.scan_id}.state"
        return ready_path.is_file() and (
            done_path.is_file() or self.storage.scan_is_complete_locally(scan)
        )

    def _log_summary(
        self,
        *,
        satellite: Any,
        scans: list[Any],
        total_downloaded: int,
        total_existing: int,
        completed: int,
        already_ready: int,
        failed_scans: list[str],
    ) -> None:
        """Registra el resumen final de la ejecución."""

        self.logger.info(
            "Satélite utilizado: %s",
            satellite.name,
        )

        self.logger.info(
            "Escaneos encontrados: %d",
            len(scans),
        )

        self.logger.info(
            "Escaneos completados: %d",
            completed,
        )

        self.logger.info(
            "Escaneos ya READY: %d",
            already_ready,
        )

        self.logger.info(
            "Escaneos fallidos: %s",
            failed_scans or "ninguno",
        )

        self.logger.info(
            "Archivos nuevos: %d",
            total_downloaded,
        )

        self.logger.info(
            "Archivos existentes: %d",
            total_existing,
        )


def main() -> int:
    """Punto de entrada del descargador NOAA."""

    return Downloader().run()


if __name__ == "__main__":
    raise SystemExit(main())