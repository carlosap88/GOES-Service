from __future__ import annotations

import logging
from pathlib import Path

from goes_service.download.config import DownloadConfig
from goes_service.download.models import Satellite
from goes_service.download.retention import NetcdfRetentionCleaner


def _config(tmp_path: Path, keep: int = 2) -> DownloadConfig:
    state_dir = tmp_path / "state"
    return DownloadConfig(
        product="ABI-L1b-RadF",
        channels=(1,),
        satellites=(Satellite("GOES-19", "G19", "noaa-goes19"),),
        storage_dir=tmp_path,
        input_dir=tmp_path / "input",
        log_dir=tmp_path / "logs",
        state_dir=state_dir,
        ready_dir=state_dir / "ready",
        lock_file=state_dir / "download.lock",
        netcdf_retention_scans=keep,
    )


def _netcdf(config: DownloadConfig, scan_id: str) -> Path:
    path = (
        config.input_dir
        / "G19"
        / config.product
        / "B01"
        / f"OR_ABI-L1b-RadF-M6C01_G19_s{scan_id}_e.nc"
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"netcdf")
    return path


def _done(config: DownloadConfig, scan_id: str) -> None:
    marker = config.state_dir / "DONE" / f"{scan_id}.state"
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text("ok", encoding="utf-8")


def test_keeps_latest_scans_and_deletes_processed_older_scans(tmp_path):
    config = _config(tmp_path, keep=2)
    oldest = "20262000000000"
    middle = "20262000010000"
    newest = "20262000020000"

    oldest_path = _netcdf(config, oldest)
    middle_path = _netcdf(config, middle)
    newest_path = _netcdf(config, newest)
    for scan_id in (oldest, middle, newest):
        _done(config, scan_id)

    deleted_files, cleaned_scans = NetcdfRetentionCleaner(
        config,
        logging.getLogger("test"),
    ).clean()

    assert (deleted_files, cleaned_scans) == (1, 1)
    assert not oldest_path.exists()
    assert middle_path.exists()
    assert newest_path.exists()


def test_does_not_delete_unprocessed_scan(tmp_path):
    config = _config(tmp_path, keep=1)
    pending = "20262000000000"
    newest = "20262000010000"

    pending_path = _netcdf(config, pending)
    newest_path = _netcdf(config, newest)
    _done(config, newest)

    deleted_files, cleaned_scans = NetcdfRetentionCleaner(
        config,
        logging.getLogger("test"),
    ).clean()

    assert (deleted_files, cleaned_scans) == (0, 0)
    assert pending_path.exists()
    assert newest_path.exists()
