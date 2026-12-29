from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import Any

from .aws import NoaaS3Client
from .config import DownloadConfig
from .models import DownloadScan, Satellite
from .utils import belongs_to_satellite, calculate_age_minutes, extract_channel, extract_scan_id, scan_id_to_datetime


class ScanFinder:
    def __init__(self, config: DownloadConfig, s3: NoaaS3Client, logger: logging.Logger) -> None:
        self.config = config
        self.s3 = s3
        self.logger = logger

    def group_files_by_scan(self, files: list[dict[str, Any]], satellite: Satellite) -> dict[str, dict[int, dict[str, Any]]]:
        scans: dict[str, dict[int, dict[str, Any]]] = {}
        requested = set(self.config.channels)
        for item in files:
            key = item.get("Key", "")
            if not belongs_to_satellite(key, satellite.code):
                continue
            channel = extract_channel(key)
            scan_id = extract_scan_id(key)
            if channel is None or scan_id is None:
                continue
            if self.config.metadata_only:
                scans.setdefault(scan_id, {})
                continue
            if channel not in requested:
                continue
            scan_files = scans.setdefault(scan_id, {})
            previous = scan_files.get(channel)
            if previous is None or item.get("LastModified") is not None and (
                previous.get("LastModified") is None or item["LastModified"] > previous["LastModified"]
            ):
                scan_files[channel] = item
        return scans

    def find_valid_scans(self, scans: dict[str, dict[int, dict[str, Any]]], satellite: Satellite, reference_time: datetime) -> list[DownloadScan]:
        required = set(self.config.channels)
        valid: list[DownloadScan] = []
        for scan_id, scan_files in scans.items():
            scan_datetime = scan_id_to_datetime(scan_id)
            if scan_datetime is None:
                continue
            if self.config.require_complete_scan and not required.issubset(scan_files):
                continue
            age = calculate_age_minutes(scan_datetime, reference_time)
            if age < -self.config.future_tolerance_minutes or age > self.config.max_age_minutes:
                continue
            valid.append(DownloadScan(satellite, scan_id, scan_datetime, scan_files))
        valid.sort(key=lambda scan: scan.scan_datetime)
        return valid[-self.config.max_scans_per_run:]

    def select_available_satellite(self, reference_time: datetime, *, historical: bool = False) -> tuple[Satellite | None, list[DownloadScan]]:
        for satellite in self.config.satellites:
            self.logger.info("=" * 75)
            self.logger.info("Evaluando disponibilidad de %s", satellite.name)
            if historical:
                margin = timedelta(minutes=10)
                hours = {
                    t.replace(minute=0, second=0, microsecond=0)
                    for t in (reference_time - margin, reference_time, reference_time + margin)
                }
                files = [
                    item for hour in sorted(hours)
                    for item in self.s3.list_nc_files(satellite.bucket, self.s3.build_prefix(hour))
                ]
                required = set(self.config.channels)
                candidates = []
                for scan_id, channels in self.group_files_by_scan(files, satellite).items():
                    instant = scan_id_to_datetime(scan_id)
                    if instant is not None and abs(instant - reference_time) <= margin and required.issubset(channels):
                        candidates.append(DownloadScan(satellite, scan_id, instant, channels))
                if candidates:
                    closest = min(candidates, key=lambda scan: (abs(scan.scan_datetime - reference_time), scan.scan_datetime))
                    return satellite, [closest]
                continue
            files = self.s3.get_satellite_files(satellite, reference_time)
            if not files:
                continue
            scans = self.find_valid_scans(self.group_files_by_scan(files, satellite), satellite, reference_time)
            if scans:
                self.logger.info("%s | Escaneos completos encontrados: %d", satellite.name, len(scans))
                return satellite, scans
        return None, []
