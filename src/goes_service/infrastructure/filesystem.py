from __future__ import annotations

import logging
from datetime import datetime, timezone
from pathlib import Path
import re
from typing import Iterable

from goes_service.domain.models import Scan
from goes_service.download.auxiliary import INDEPENDENT_LEVEL2, FED_STREAM, LWP_STREAM, LWP_INPUTS, level2_identity
from goes_service.download.cira import discover_cira
from goes_service.download.utils import belongs_to_satellite, extract_scan_id, scan_id_to_datetime

log = logging.getLogger(__name__)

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

    def discover(self, *, channels: tuple[int, ...] | None = None) -> list[Scan]:
        required = self.required_channels if channels is None else channels
        if not self.ready_dir.exists():
            return []

        scans: list[Scan] = []
        files_by_satellite = {}

        for marker in sorted(
            p for p in self.ready_dir.glob(self.ready_glob)
            if p.is_file()
        ):
            match = _MARKER_RE.match(marker.name)
            try:
                marker_data = _parse_marker(marker)
            except (OSError, UnicodeError):
                log.warning("Marcador READY ilegible: %s", marker, exc_info=True)
                continue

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

            if not re.fullmatch(r"G\d{2}", satellite) or not re.fullmatch(r"\d{14}", scan_id):
                log.warning("Marcador READY sin identificación ABI válida: %s", marker)
                continue
            if satellite not in files_by_satellite:
                files_by_satellite[satellite] = self._index_files(satellite)
            files_by_channel = files_by_satellite[satellite].get(scan_id, {})

            missing = [
                channel
                for channel in required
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
            if observed_at is None:
                observed_at = scan_id_to_datetime(scan_id)
            elif observed_at.tzinfo is None:
                observed_at = observed_at.replace(tzinfo=timezone.utc)

            ordered_files = [
                files_by_channel[c]
                for c in required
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
                            for c in required
                            if c in files_by_channel
                        ],
                        "missing_channels": missing,
                        "product": self.input_product,
                    },
                )
            )

        return scans

    def discover_level2(self, products: tuple[str, ...]) -> list[Scan]:
        """Descubre un flujo Level 2 atómico sin depender de marcadores ni archivos L1b."""
        if not set(products).issubset(INDEPENDENT_LEVEL2.values()):
            raise ValueError("Flujo Level 2 sin descubrimiento implementado")
        return [scan for product in products for scan in (
            self._discover_lwp() if product == LWP_STREAM else self._discover_level2_stream(product)
        )]

    def _discover_lwp(self):
        # Exact co-observation (including end time) only; no pairing by nearest hour.
        indexes = [
            {(scan.observed_at, scan.metadata["ended_at"]): scan
             for scan in self._discover_level2_stream(product)}
            for product in LWP_INPUTS
        ]
        keys = set(indexes[0]).intersection(*(set(index) for index in indexes[1:]))
        result = []
        for key in sorted(keys):
            cod, cps, phase = (index[key] for index in indexes)
            scan_id = cod.metadata["native_scan_id"]
            result.append(Scan(
                scan_id=f"G19_LWP_{scan_id}", path=cod.path, satellite="G19",
                product=LWP_STREAM, observed_at=cod.observed_at,
                metadata={"native_scan_id": scan_id, "product": LWP_STREAM,
                          "ended_at": key[1], "files": [str(s.path) for s in (cod, cps, phase)]},
            ))
        return result

    def discover_cira(self, products):
        return discover_cira(self.input_dir, products)

    def _discover_level2_stream(self, product):
        root = self.input_dir.resolve() / "G19" / product
        if root.resolve() != root:
            return []
        candidates = {}
        for path in root.glob("*/*/*/*.nc"):
            identity = level2_identity(path.name, product)
            if not identity or path.is_symlink() or not path.resolve().is_relative_to(root):
                continue
            observed, ended, created = identity
            if product == FED_STREAM and ((ended - observed).total_seconds() != 60
                                          or observed.second or observed.microsecond):
                continue
            start = observed.strftime("%Y%j%H%M%S") + str(observed.microsecond // 100000)
            if path.parent.relative_to(root).as_posix() != observed.strftime("%Y/%j/%H"):
                continue
            try:
                if not path.is_file() or path.stat().st_size <= 0:
                    continue
            except OSError:
                continue
            # Reemisiones del mismo escaneo: conservar la de creación más reciente.
            previous = candidates.get(start)
            if previous is None or (created, path.name) > (previous[0], previous[1].name):
                candidates[start] = (created, path, observed, ended)
        return [
            Scan(
                scan_id=f"G19_{product.split('-')[-1]}_{start}", path=path, satellite="G19",
                product=product, observed_at=observed,
                metadata={"native_scan_id": start, "product": product,
                          "files": [str(path)], "ended_at": ended.isoformat()},
            )
            for start, (_, path, observed, ended) in sorted(candidates.items())
        ]

    def _index_files(self, satellite: str) -> dict[str, dict[int, Path]]:
        search_root = self.input_dir / satellite / self.input_product
        indexed: dict[str, dict[int, tuple[int, Path]]] = {}
        for path in search_root.glob(self.scan_glob):
            if ".part" in path.name or not belongs_to_satellite(path.name, satellite):
                continue
            scan_id = extract_scan_id(path.name)
            channel = _CHANNEL_RE.search(path.name)
            if scan_id is None or channel is None or not path.is_file():
                continue
            try:
                stat = path.stat()
            except OSError:
                continue
            if stat.st_size == 0:
                continue

            number = int(channel.group("channel"))
            candidates = indexed.setdefault(scan_id, {})
            entry = (stat.st_mtime_ns, path)
            if number not in candidates or entry > candidates[number]:
                candidates[number] = entry

        return {
            scan_id: {channel: entry[1] for channel, entry in channels.items()}
            for scan_id, channels in indexed.items()
        }


# Alias kept for imports from 2.0
FileScanDiscovery = ReadyScanDiscovery
