from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import pytest

from goes_service.domain.models import RunStatus, Scan
from goes_service.products.truecolor.plugin import TrueColorProduct


def make_scan(tmp_path: Path, channels=(1, 2, 3)) -> Scan:
    files = []
    for channel in channels:
        path = tmp_path / f"OR_ABI-L2-CMIPF-M6C{channel:02d}_G19_s20262022100203.nc"
        files.append(str(path))
    return Scan(
        scan_id="G19_20262022100203",
        path=tmp_path / "G19_20262022100203.ready",
        satellite="G19",
        observed_at=datetime(2026, 7, 21, 21, 0, tzinfo=timezone.utc),
        metadata={"files": files, "channels": list(channels)},
    )


def test_channel_files_are_resolved_from_scan_metadata(tmp_path: Path):
    channels = TrueColorProduct._channel_files(make_scan(tmp_path))
    assert sorted(channels) == [1, 2, 3]
    assert channels[2].name.endswith("C02_G19_s20262022100203.nc")


def test_dry_run_returns_expected_output_without_science_dependencies(tmp_path: Path):
    product = TrueColorProduct(tmp_path / "output")
    result = product.process(
        make_scan(tmp_path),
        {
            "output_subdir": "truecolor",
            "regions_config": {
                "peru": {
                    "domain": [-86.0, -20.0, -62.0, 2.0],
                    "resolution": 0.5,
                    "enabled": True,
                }
            },
        },
        dry_run=True,
    )
    assert result.status == RunStatus.SUCCEEDED
    assert result.outputs == (
        tmp_path / "output" / "truecolor" / "G19_20262022100203_peru.png",
    )
    assert not result.outputs[0].exists()


def test_missing_required_channel_fails_fast(tmp_path: Path):
    product = TrueColorProduct(tmp_path / "output")
    with pytest.raises(ValueError, match="faltan"):
        product.process(make_scan(tmp_path, channels=(1, 2)), {}, dry_run=True)
