from __future__ import annotations

import logging
import sys
from datetime import datetime, timezone

from .aws import NoaaS3Client
from .config import DownloadConfig, default_download_config
from .lock import ProcessLock
from .scanner import ScanFinder
from .storage import DownloadStorage


def build_logger(config: DownloadConfig) -> logging.Logger:
    logger = logging.getLogger("goes_service.download")
    logger.setLevel(logging.INFO)
    logger.propagate = False
    if logger.handlers:
        return logger
    formatter = logging.Formatter("%(asctime)s | %(levelname)s | %(message)s", "%Y-%m-%d %H:%M:%S")
    stream = logging.StreamHandler(sys.stdout)
    stream.setFormatter(formatter)
    file_handler = logging.FileHandler(config.log_dir / "goes_downloader.log", encoding="utf-8")
    file_handler.setFormatter(formatter)
    logger.addHandler(stream)
    logger.addHandler(file_handler)
    return logger


class Downloader:
    def __init__(self, config: DownloadConfig | None = None, logger: logging.Logger | None = None) -> None:
        self.config = config or default_download_config()
        self.config.validate()
        self.config.ensure_directories()
        self.logger = logger or build_logger(self.config)
        self.lock = ProcessLock(self.config.lock_file, self.logger)
        self.s3 = NoaaS3Client(self.config, self.logger)
        self.scan_finder = ScanFinder(self.config, self.s3, self.logger)
        self.storage = DownloadStorage(self.config, self.s3, self.logger)

    def run(self) -> int:
        if not self.lock.acquire():
            return 0
        try:
            reference_time = datetime.now(timezone.utc)
            self.logger.info("Producto: %s", self.config.product)
            self.logger.info("Canales: %s", list(self.config.channels))
            satellite, scans = self.scan_finder.select_available_satellite(reference_time)
            if satellite is None or not scans:
                self.logger.error("No existen escaneos completos recientes.")
                return 1
            total_downloaded = total_existing = completed = already_ready = 0
            failed_scans: list[str] = []
            for scan in scans:
                if self.storage.get_ready_path(scan.satellite, scan.scan_id).exists():
                    already_ready += 1
                    continue
                downloaded, existing, failed = self.storage.download_complete_scan(scan)
                total_downloaded += downloaded
                total_existing += existing
                if failed:
                    failed_scans.append(scan.scan_id)
                else:
                    completed += 1
            self.logger.info("Satélite utilizado: %s", satellite.name)
            self.logger.info("Escaneos encontrados: %d", len(scans))
            self.logger.info("Escaneos completados: %d", completed)
            self.logger.info("Escaneos ya READY: %d", already_ready)
            self.logger.info("Escaneos fallidos: %s", failed_scans or "ninguno")
            self.logger.info("Archivos nuevos: %d", total_downloaded)
            self.logger.info("Archivos existentes: %d", total_existing)
            return 1 if failed_scans else 0
        except KeyboardInterrupt:
            return 130
        except Exception:
            self.logger.exception("Error general durante la ejecución.")
            return 1
        finally:
            self.lock.release()


def main() -> int:
    return Downloader().run()


if __name__ == "__main__":
    raise SystemExit(main())
