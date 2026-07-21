from __future__ import annotations
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from pathlib import Path
from typing import Any

class ScanStatus(StrEnum):
    DISCOVERED="discovered"; READY="ready"; PROCESSING="processing"; DONE="done"; ERROR="error"

class RunStatus(StrEnum):
    PENDING="pending"; RUNNING="running"; SUCCEEDED="succeeded"; FAILED="failed"; SKIPPED="skipped"

@dataclass(frozen=True)
class Scan:
    scan_id: str
    path: Path
    satellite: str = "unknown"
    product: str = "ABI-L2"
    observed_at: datetime | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

@dataclass(frozen=True)
class ProductResult:
    product: str
    scan_id: str
    status: RunStatus
    outputs: tuple[Path, ...] = ()
    message: str = ""
    duration_seconds: float = 0.0
