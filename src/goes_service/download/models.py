from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any


@dataclass(frozen=True, slots=True)
class Satellite:
    name: str
    code: str
    bucket: str


@dataclass(slots=True)
class DownloadScan:
    satellite: Satellite
    scan_id: str
    scan_datetime: datetime
    files: dict[int, dict[str, Any]]
