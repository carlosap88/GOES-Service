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


def test_shared_tree_keeps_other_satellites_and_products(tmp_path):
    config = _config(tmp_path, keep=1)
    oldest = "20262000000000"
    newest = "20262000020000"
    consumed = _netcdf(config, oldest)
    _netcdf(config, newest)
    other_satellite = config.input_dir / "G18" / config.product / consumed.name
    other_product = config.input_dir / "G19" / "ABI-L2-CMIPF" / consumed.name
    for path in (other_satellite, other_product):
        path.parent.mkdir(parents=True)
        path.write_bytes(b"shared")
    _done(config, oldest)
    assert NetcdfRetentionCleaner(config, logging.getLogger("test")).clean() == (1, 1)
    assert not consumed.exists()
    assert all(path.read_bytes() == b"shared" for path in (other_satellite, other_product))


def test_shared_input_can_disable_retention(tmp_path):
    from dataclasses import replace

    config = replace(_config(tmp_path, keep=1), netcdf_retention_enabled=False)
    oldest = "20262000000000"
    source = _netcdf(config, oldest)
    _netcdf(config, "20262000020000")
    _done(config, oldest)
    assert NetcdfRetentionCleaner(config, logging.getLogger("test")).clean() == (0, 0)
    assert source.exists()


def test_download_storage_appends_satellite_product_and_band(tmp_path):
    from goes_service.download.storage import DownloadStorage

    config = _config(tmp_path)
    satellite = config.satellites[0]
    service = DownloadStorage(config, None, logging.getLogger("test"))
    path = service.get_output_path(satellite, 1, "noaa/file.nc")
    assert path.relative_to(config.input_dir).as_posix() == "G19/ABI-L1b-RadF/B01/file.nc"


def test_keeps_only_last_24_hours_of_managed_downloads(tmp_path):
    from dataclasses import replace
    from datetime import datetime, timedelta, timezone

    config = replace(_config(tmp_path, keep=1), netcdf_max_age_hours=36)
    now = datetime(2026, 12, 4, 1, 0, tzinfo=timezone.utc)

    def create(hours_ago, managed):
        scan_id = (now - timedelta(hours=hours_ago)).strftime("%Y%j%H%M%S") + "0"
        path = _netcdf(config, scan_id)
        if managed:
            config.ready_dir.mkdir(parents=True, exist_ok=True)
            (config.ready_dir / f"G19_{scan_id}.ready").write_text(
                f"satellite=G19\nproduct={config.product}\nscan_id={scan_id}\n"
            )
        return path

    expired = create(25, True)
    without_ready = create(26, False)
    at_limit = create(24, True)
    recent = create(12, True)
    latest = create(1, True)
    assert NetcdfRetentionCleaner(config, logging.getLogger("test")).clean(now=now) == (2, 2)
    assert not expired.exists() and not without_ready.exists()
    assert all(path.exists() for path in (at_limit, recent, latest))


def test_retention_recognizes_satellite_prefixed_done_marker(tmp_path):
    config = _config(tmp_path, keep=1)
    older = _netcdf(config, "20262000000000")
    latest = _netcdf(config, "20262000010000")
    _done(config, "G19_20262000000000")
    assert NetcdfRetentionCleaner(config, logging.getLogger("test")).clean() == (1, 1)
    assert not older.exists()
    assert latest.is_file()
