from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from goes_service.core.scan import Scan


def test_scan_normalizes_values() -> None:
    scan = Scan(
        satellite="  GOES-19  ",
        product="  ABI-L1b-RadF  ",
        scan_time=datetime(
            2026,
            7,
            23,
            15,
            30,
            tzinfo=timezone.utc,
        ),
        channels=(3, 1, 2, 2),
        files={
            1: Path("/tmp/C01.nc"),
            2: Path("/tmp/C02.nc"),
        },
        metadata={
            " source ": "NOAA",
        },
    )

    assert scan.satellite == "GOES-19"
    assert scan.product == "ABI-L1b-RadF"
    assert scan.channels == (1, 2, 3)
    assert scan.available_channels == (1, 2)
    assert scan.missing_channels == (3,)
    assert scan.metadata["source"] == "NOAA"
    assert not scan.is_complete


def test_scan_converts_time_to_utc() -> None:
    local_timezone = timezone(
        timedelta(hours=-5)
    )

    scan = Scan(
        satellite="GOES-19",
        product="ABI-L1b-RadF",
        scan_time=datetime(
            2026,
            7,
            23,
            10,
            30,
            tzinfo=local_timezone,
        ),
    )

    assert scan.scan_time == datetime(
        2026,
        7,
        23,
        15,
        30,
        tzinfo=timezone.utc,
    )


def test_scan_builds_deterministic_id() -> None:
    scan = Scan(
        satellite="GOES-19",
        product="ABI-L1b-RadF",
        scan_time=datetime(
            2026,
            7,
            23,
            15,
            30,
            tzinfo=timezone.utc,
        ),
    )

    assert (
        scan.id
        == "GOES-19_ABI-L1b-RadF_20260723T153000Z"
    )


def test_scan_detects_complete_channels() -> None:
    scan = Scan(
        satellite="GOES-19",
        product="ABI-L1b-RadF",
        scan_time=datetime.now(timezone.utc),
        channels=(1, 2, 3),
        files={
            1: Path("/tmp/C01.nc"),
            2: Path("/tmp/C02.nc"),
            3: Path("/tmp/C03.nc"),
        },
    )

    assert scan.is_complete
    assert scan.missing_channels == ()


def test_scan_rejects_naive_datetime() -> None:
    with pytest.raises(
        ValueError,
        match="zona horaria",
    ):
        Scan(
            satellite="GOES-19",
            product="ABI-L1b-RadF",
            scan_time=datetime(2026, 7, 23, 15, 30),
        )


def test_scan_rejects_invalid_channel() -> None:
    with pytest.raises(
        ValueError,
        match="entre 1 y 16",
    ):
        Scan(
            satellite="GOES-19",
            product="ABI-L1b-RadF",
            scan_time=datetime.now(timezone.utc),
            channels=(1, 17),
        )


def test_scan_rejects_file_for_undeclared_channel() -> None:
    with pytest.raises(
        ValueError,
        match="canales no declarados",
    ):
        Scan(
            satellite="GOES-19",
            product="ABI-L1b-RadF",
            scan_time=datetime.now(timezone.utc),
            channels=(1, 2),
            files={
                3: Path("/tmp/C03.nc"),
            },
        )


def test_scan_with_files_returns_new_instance() -> None:
    original = Scan(
        satellite="GOES-19",
        product="ABI-L1b-RadF",
        scan_time=datetime.now(timezone.utc),
        channels=(1, 2, 3),
    )

    updated = original.with_files(
        {
            1: Path("/tmp/C01.nc"),
            2: Path("/tmp/C02.nc"),
        }
    )

    assert original.files == {}
    assert updated.available_channels == (1, 2)
    assert updated.missing_channels == (3,)


def test_scan_with_metadata_returns_new_instance() -> None:
    original = Scan(
        satellite="GOES-19",
        product="ABI-L1b-RadF",
        scan_time=datetime.now(timezone.utc),
    )

    updated = original.with_metadata(
        bucket="noaa-goes19",
        source="NOAA",
    )

    assert original.metadata == {}
    assert updated.metadata["bucket"] == "noaa-goes19"
    assert updated.metadata["source"] == "NOAA"


def test_scan_file_for_channel() -> None:
    expected = Path("/tmp/C01.nc")

    scan = Scan(
        satellite="GOES-19",
        product="ABI-L1b-RadF",
        scan_time=datetime.now(timezone.utc),
        channels=(1,),
        files={
            1: expected,
        },
    )

    assert scan.has_channel(1)
    assert scan.file_for_channel(1) == expected


def test_scan_file_for_missing_channel_raises_error() -> None:
    scan = Scan(
        satellite="GOES-19",
        product="ABI-L1b-RadF",
        scan_time=datetime.now(timezone.utc),
        channels=(1,),
    )

    with pytest.raises(
        KeyError,
        match="no contiene archivo",
    ):
        scan.file_for_channel(1)
