from __future__ import annotations

import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from rich.progress import (
    BarColumn,
    DownloadColumn,
    Progress,
    SpinnerColumn,
    TextColumn,
    TimeRemainingColumn,
    TransferSpeedColumn,
)

from .aws import NoaaS3Client
from .config import DownloadConfig
from .models import DownloadScan, Satellite


class DownloadStorage:
    def __init__(
        self,
        config: DownloadConfig,
        s3: NoaaS3Client,
        logger: logging.Logger,
    ) -> None:
        self.config = config
        self.s3 = s3
        self.logger = logger

    def get_output_path(
        self,
        satellite: Satellite,
        channel: int,
        s3_key: str,
    ) -> Path:
        return (
            self.config.input_dir
            / satellite.code
            / self.config.product
            / f"B{channel:02d}"
            / Path(s3_key).name
        )

    @staticmethod
    def file_is_complete(path: Path, expected_size: int) -> bool:
        return path.is_file() and path.stat().st_size == expected_size

    def scan_is_complete_locally(self, scan: DownloadScan) -> bool:
        for channel in self.config.channels:
            item = scan.files.get(channel)
            if item is None:
                return False
            path = self.get_output_path(
                scan.satellite,
                channel,
                item["Key"],
            )
            if not self.file_is_complete(path, int(item["Size"])):
                return False
        return True

    def get_ready_path(self, satellite: Satellite, scan_id: str) -> Path:
        return self.config.ready_dir / f"{satellite.code}_{scan_id}.ready"

    def mark_scan_ready(self, scan: DownloadScan) -> Path:
        ready = self.get_ready_path(scan.satellite, scan.scan_id)
        temporary = ready.with_suffix(".ready.tmp")
        temporary.write_text(
            f"satellite={scan.satellite.code}\n"
            f"product={self.config.product}\n"
            f"scan_id={scan.scan_id}\n"
            f"scan_utc={scan.scan_datetime.isoformat()}\n"
            f"ready_utc={datetime.now(timezone.utc).isoformat()}\n"
            f"channels={','.join(map(str, self.config.channels))}\n",
            encoding="utf-8",
        )
        temporary.replace(ready)
        self.logger.info(
            "%s | Escaneo READY: %s",
            scan.satellite.code,
            ready,
        )
        return ready

    @staticmethod
    def _download_progress() -> Progress:
        """Construye la barra Rich usada para una transferencia S3."""

        return Progress(
            SpinnerColumn(),
            TextColumn("[bold cyan]{task.description}"),
            BarColumn(),
            DownloadColumn(),
            TransferSpeedColumn(),
            TimeRemainingColumn(),
            transient=True,
            refresh_per_second=10,
        )

    def download_if_new(
        self,
        satellite: Satellite,
        channel: int,
        item: dict[str, Any],
    ) -> str:
        output = self.get_output_path(satellite, channel, item["Key"])
        expected_size = int(item["Size"])
        output.parent.mkdir(parents=True, exist_ok=True)

        if self.file_is_complete(output, expected_size):
            self.logger.info(
                "%s C%02d ya descargado: %s",
                satellite.code,
                channel,
                output.name,
            )
            return "existing"

        temporary = output.with_suffix(output.suffix + ".part")
        temporary.unlink(missing_ok=True)

        description = f"{satellite.code} C{channel:02d}"
        self.logger.info(
            "%s C%02d descargando: %s",
            satellite.code,
            channel,
            output.name,
        )

        try:
            with self._download_progress() as progress:
                task_id = progress.add_task(
                    description,
                    total=expected_size,
                )

                self.s3.download_file(
                    satellite.bucket,
                    item["Key"],
                    str(temporary),
                    callback=lambda transferred: progress.update(
                        task_id,
                        advance=transferred,
                    ),
                )

            if temporary.stat().st_size != expected_size:
                raise IOError(f"Tamaño incorrecto para {output.name}")

            temporary.replace(output)
        except Exception:
            temporary.unlink(missing_ok=True)
            raise

        return "downloaded"

    def download_complete_scan(
        self,
        scan: DownloadScan,
    ) -> tuple[int, int, list[int]]:
        downloaded = existing = 0
        failed: list[int] = []

        for channel in self.config.channels:
            item = scan.files.get(channel)
            if item is None:
                failed.append(channel)
                continue

            try:
                status = self.download_if_new(
                    scan.satellite,
                    channel,
                    item,
                )
                downloaded += int(status == "downloaded")
                existing += int(status == "existing")
            except Exception:
                self.logger.exception(
                    "%s | Scan %s | Error C%02d",
                    scan.satellite.code,
                    scan.scan_id,
                    channel,
                )
                failed.append(channel)

        if failed or not self.scan_is_complete_locally(scan):
            return downloaded, existing, failed or list(self.config.channels)

        self.mark_scan_ready(scan)
        return downloaded, existing, []
