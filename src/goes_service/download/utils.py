from __future__ import annotations

import re
from datetime import datetime, timezone
from pathlib import Path

SCAN_START_PATTERN = re.compile(r"_s(?P<scan_start>\d{14})")
CHANNEL_PATTERN = re.compile(r"-M\dC(?P<channel>\d{2})_G\d{2}_")


def extract_scan_id(s3_key: str) -> str | None:
    match = SCAN_START_PATTERN.search(Path(s3_key).name)
    return match.group("scan_start") if match else None


def scan_id_to_datetime(scan_id: str) -> datetime | None:
    try:
        base = datetime.strptime(scan_id[:13], "%Y%j%H%M%S").replace(tzinfo=timezone.utc)
        return base.replace(microsecond=int(scan_id[13]) * 100_000)
    except (ValueError, IndexError):
        return None


def calculate_age_minutes(scan_datetime: datetime, reference_time: datetime) -> float:
    return (reference_time - scan_datetime).total_seconds() / 60.0


def extract_channel(s3_key: str) -> int | None:
    match = CHANNEL_PATTERN.search(Path(s3_key).name)
    return int(match.group("channel")) if match else None


def belongs_to_satellite(s3_key: str, satellite_code: str) -> bool:
    return f"_{satellite_code}_" in Path(s3_key).name
