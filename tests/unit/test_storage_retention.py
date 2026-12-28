from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

from goes_service.monitoring.retention import cleanup_goes_storage


def _touch(path: Path, *, modified_at: datetime) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"test")
    timestamp = modified_at.timestamp()
    os.utime(path, (timestamp, timestamp))
    return path


def _done(state: Path, scan_id: str) -> None:
    marker = state / "DONE" / f"G19_{scan_id}.state"
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text("done", encoding="utf-8")


def test_keeps_images_newer_than_12_hours_and_removes_older_images(tmp_path):
    now = datetime(2026, 12, 28, 12, tzinfo=timezone.utc)
    output = tmp_path / "output"
    recent = _touch(output / "G19" / "Peru" / "B01" / "recent.png",
                    modified_at=now - timedelta(hours=11, minutes=59))
    old = _touch(output / "G19" / "Peru" / "B01" / "old.webp",
                 modified_at=now - timedelta(hours=12, minutes=1))

    result = cleanup_goes_storage(
        tmp_path / "input", output, tmp_path / "state", now=now
    )

    assert recent.exists()
    assert not old.exists()
    assert result["images"] == [old]


def test_removes_done_netcdf_and_aux_for_all_bands_but_preserves_pending(tmp_path):
    now = datetime(2026, 12, 28, 12, tzinfo=timezone.utc)
    input_root = tmp_path / "input"
    state = tmp_path / "state"
    scan_id = "20263621200000"
    pending_id = "20263621210000"
    done_nc = []
    done_aux = []

    for channel in (1, 2, 16):
        path = input_root / "G19" / "ABI-L1b-RadF" / f"B{channel:02d}" / (
            f"OR_ABI-L1b-RadF-M6C{channel:02d}_G19_s{scan_id}_e.nc"
        )
        done_nc.append(_touch(path, modified_at=now - timedelta(minutes=5)))
        done_aux.append(_touch(Path(f"{path}.aux.xml"),
                               modified_at=now - timedelta(minutes=5)))

    pending = _touch(
        input_root / "G19" / "ABI-L1b-RadF" / "B01"
        / f"OR_ABI-L1b-RadF-M6C01_G19_s{pending_id}_e.nc",
        modified_at=now - timedelta(days=2),
    )
    _done(state, scan_id)

    result = cleanup_goes_storage(
        input_root, tmp_path / "output", state, now=now
    )

    assert all(not path.exists() for path in done_nc + done_aux)
    assert pending.exists()
    assert len(result["netcdf"]) == 3
    assert len(result["aux"]) == 3


def test_dry_run_reports_files_without_deleting(tmp_path):
    now = datetime(2026, 12, 28, 12, tzinfo=timezone.utc)
    output = tmp_path / "output"
    old = _touch(output / "old.png", modified_at=now - timedelta(days=1))

    result = cleanup_goes_storage(
        tmp_path / "input",
        output,
        tmp_path / "state",
        dry_run=True,
        now=now,
    )

    assert old.exists()
    assert result["images"] == [old]
