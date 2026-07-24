from __future__ import annotations

from datetime import datetime
from pathlib import Path
import re
from typing import Iterable

from goes_service.domain.models import Scan

_MARKER_RE = re.compile(r"^(?P<satellite>G\d{2})_(?P<scan_id>\d{14})\.ready$")
_CHANNEL_RE = re.compile(r"C(?P<channel>\d{2})")


def _parse_marker(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        key, separator, value = line.partition("=")
        if separator:
            values[key.strip()] = value.strip()
    return values


class ReadyScanDiscovery:
    """Descubre escaneos completos a partir de marcadores ``*.ready``."""

    def __init__(
        self,
        ready_dir: Path,
        input_dir: Path,
        ready_glob: str = "*.ready",
        scan_glob: str = "**/*.nc",
        required_channels: Iterable[int] = (1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16),
        strict_complete: bool = True,
        input_product: str = "ABI-L1b-RadF",
    ) -> None:
        self.ready_dir = ready_dir
        self.input_dir = input_dir
        self.ready_glob = ready_glob
        self.scan_glob = scan_glob
        self.required_channels = tuple(
            sorted(set(int(c) for c in required_channels))
        )
        self.strict_complete = strict_complete
        self.input_product = input_product

    def discover(self) -> list[Scan]:
        if not self.ready_dir.exists():
            return []

        scans: list[Scan] = []

        for marker in sorted(
            p for p in self.ready_dir.glob(self.ready_glob)
            if p.is_file()
        ):
            match = _MARKER_RE.match(marker.name)
            marker_data = _parse_marker(marker)

            # ---------------------------------------------------------
            # Filtrar por producto (ABI-L1b-RadF, ABI-L2-CMIPF, etc.)
            # ---------------------------------------------------------
            marker_product = marker_data.get("product")
            if marker_product and marker_product != self.input_product:
                continue

            satellite = (
                marker_data.get("satellite")
                or (match.group("satellite") if match else "unknown")
            )

            scan_id = (
                marker_data.get("scan_id")
                or (match.group("scan_id") if match else "")
            )

            if not scan_id:
                continue

            files_by_channel = self._find_files(satellite, scan_id)

            missing = [
                channel
                for channel in self.required_channels
                if channel not in files_by_channel
            ]

            if missing and self.strict_complete:
                continue

            observed_at = None
            if marker_data.get("scan_utc"):
                try:
                    observed_at = datetime.fromisoformat(
                        marker_data["scan_utc"]
                    )
                except ValueError:
                    observed_at = None

            ordered_files = [
                files_by_channel[c]
                for c in self.required_channels
                if c in files_by_channel
            ]

            scans.append(
                Scan(
                    scan_id=f"{satellite}_{scan_id}",
                    path=marker,
                    satellite=satellite,
                    observed_at=observed_at,
                    metadata={
                        "native_scan_id": scan_id,
                        "ready_marker": str(marker),
                        "files": [str(p) for p in ordered_files],
                        "channels": [
                            c
                            for c in self.required_channels
                            if c in files_by_channel
                        ],
                        "missing_channels": missing,
                        "product": self.input_product,
                    },
                )
            )

        return scans

    def _find_files(self, satellite: str, scan_id: str) -> dict[int, Path]:
        files: dict[int, Path] = {}

        search_root = (
            self.input_dir
            / satellite
            / self.input_product
        )

        if not search_root.exists():
            return files

        for path in search_root.glob(self.scan_glob):

            if not path.is_file():
                continue

            if ".part" in path.name:
                continue

            if satellite not in path.name:
                continue

            if scan_id not in path.name:
                continue

            match = _CHANNEL_RE.search(path.name)
            if not match:
                continue

            channel = int(match.group("channel"))

            current = files.get(channel)

            if (
                current is None
                or path.stat().st_mtime_ns > current.stat().st_mtime_ns
            ):
                files[channel] = path

        return files


# Alias kept for imports from 2.0
FileScanDiscovery = ReadyScanDiscovery
