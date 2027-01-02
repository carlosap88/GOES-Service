from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .models import Satellite


DEFAULT_SATELLITES: tuple[Satellite, ...] = (
    Satellite(name="GOES-19", code="G19", bucket="noaa-goes19"),
    Satellite(name="GOES-16", code="G16", bucket="noaa-goes16"),
    Satellite(name="GOES-18", code="G18", bucket="noaa-goes18"),
)


@dataclass(frozen=True, slots=True)
class DownloadConfig:
    product: str
    channels: tuple[int, ...]
    satellites: tuple[Satellite, ...]
    storage_dir: Path
    input_dir: Path
    log_dir: Path
    state_dir: Path
    ready_dir: Path
    lock_file: Path
    hours_back: int = 3
    max_scans_per_run: int = 18
    require_complete_scan: bool = True
    future_tolerance_minutes: int = 5
    connect_timeout: int = 20
    read_timeout: int = 180
    max_retries: int = 5
    netcdf_retention_scans: int = 8
    netcdf_retention_enabled: bool = True
    netcdf_max_age_hours: int | None = None
    metadata_only: bool = False
    glm_gridding_script: Path | None = None

    @property
    def max_age_minutes(self) -> int:
        if self.netcdf_retention_enabled and self.netcdf_max_age_hours is not None:
            return min(self.hours_back, self.netcdf_max_age_hours) * 60
        return self.hours_back * 60

    def validate(self) -> None:
        if not self.product.strip():
            raise ValueError("product no puede estar vacío")
        if not self.channels and not self.metadata_only:
            raise ValueError("channels no puede estar vacío")
        if len(set(self.channels)) != len(self.channels):
            raise ValueError("channels contiene valores duplicados")
        invalid = [c for c in self.channels if c not in range(1, 17)]
        if invalid:
            raise ValueError(f"Canales ABI inválidos: {invalid}")
        if self.hours_back < 1:
            raise ValueError("hours_back debe ser >= 1")
        if self.max_scans_per_run < 1:
            raise ValueError("max_scans_per_run debe ser >= 1")
        if self.netcdf_retention_scans < 1:
            raise ValueError("netcdf_retention_scans debe ser >= 1")
        if self.netcdf_max_age_hours is not None and (
            type(self.netcdf_max_age_hours) is not int or self.netcdf_max_age_hours < 1
        ):
            raise ValueError("retention.netcdf_max_age_hours debe ser un entero positivo.")
        if not self.satellites:
            raise ValueError("Debe configurarse al menos un satélite")

    def ensure_directories(self) -> None:
        self.input_dir.mkdir(parents=True, exist_ok=True)
        self.log_dir.mkdir(parents=True, exist_ok=True)
        self.ready_dir.mkdir(parents=True, exist_ok=True)
        self.lock_file.parent.mkdir(parents=True, exist_ok=True)


def default_download_config(storage_dir: Path | str = "/data") -> DownloadConfig:
    storage = Path(storage_dir)
    state_dir = storage / "State" / "GOES"
    return DownloadConfig(
        product="ABI-L1b-RadF",
        channels=tuple(range(1, 17)),
        satellites=DEFAULT_SATELLITES,
        storage_dir=storage,
        input_dir=storage / "Input" / "GOES",
        log_dir=storage / "Logs",
        state_dir=state_dir,
        ready_dir=state_dir / "ready",
        lock_file=storage / "goes_downloader.lock",
    )
