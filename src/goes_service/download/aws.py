from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import Any, Callable

import boto3
from botocore import UNSIGNED
from botocore.config import Config

from .config import DownloadConfig
from .models import Satellite


class NoaaS3Client:
    def __init__(self, config: DownloadConfig, logger: logging.Logger) -> None:
        self.config = config
        self.logger = logger
        self.client = boto3.client(
            "s3",
            config=Config(
                signature_version=UNSIGNED,
                connect_timeout=config.connect_timeout,
                read_timeout=config.read_timeout,
                retries={"max_attempts": config.max_retries, "mode": "standard"},
            ),
        )

    def build_prefix(self, date_time: datetime) -> str:
        return f"{self.config.product}/{date_time:%Y}/{date_time:%j}/{date_time:%H}/"

    def list_nc_files(self, bucket: str, prefix: str) -> list[dict[str, Any]]:
        files: list[dict[str, Any]] = []
        paginator = self.client.get_paginator("list_objects_v2")
        for page in paginator.paginate(Bucket=bucket, Prefix=prefix):
            for item in page.get("Contents", []):
                if item.get("Key", "").lower().endswith(".nc"):
                    files.append(dict(item))
        return files

    def get_satellite_files(self, satellite: Satellite, reference_time: datetime) -> list[dict[str, Any]]:
        files: list[dict[str, Any]] = []
        for hours_ago in range(self.config.hours_back + 1):
            prefix = self.build_prefix(reference_time - timedelta(hours=hours_ago))
            self.logger.info("Consultando %s: s3://%s/%s", satellite.name, satellite.bucket, prefix)
            try:
                files.extend(self.list_nc_files(satellite.bucket, prefix))
            except Exception as error:
                self.logger.warning("No se pudo consultar %s en %s: %s", satellite.name, prefix, error)
        return files

    def download_file(
        self,
        bucket: str,
        key: str,
        filename: str,
        callback: Callable[[int], None] | None = None,
    ) -> None:
        """Descarga un objeto S3 y reporta los bytes transferidos opcionalmente."""

        self.client.download_file(
            Bucket=bucket,
            Key=key,
            Filename=filename,
            Callback=callback,
        )
