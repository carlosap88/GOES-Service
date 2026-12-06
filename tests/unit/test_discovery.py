from goes_service.infrastructure.filesystem import ReadyScanDiscovery
from tests.conftest import create_scan


def test_ready_marker_becomes_one_scan(settings):
    marker = create_scan(settings)
    scans = ReadyScanDiscovery(
        settings.path("ready"),
        settings.path("input"),
        required_channels=[1, 2, 3],
    ).discover()
    assert len(scans) == 1
    assert scans[0].scan_id == "G19_20262022110203"
    assert scans[0].path == marker
    assert scans[0].metadata["channels"] == [1, 2, 3]
    assert len(scans[0].metadata["files"]) == 3


def test_incomplete_scan_is_ignored(settings):
    create_scan(settings)
    for path in settings.path("input").glob("**/*C03*.nc"):
        path.unlink()
    scans = ReadyScanDiscovery(
        settings.path("ready"),
        settings.path("input"),
        required_channels=[1, 2, 3],
    ).discover()
    assert scans == []


def test_discovery_recovers_date_from_scan_id_and_ignores_unreadable_markers(settings):
    from datetime import datetime, timezone

    marker = create_scan(settings, "20263401100210")
    marker.write_text("product=ABI-L1b-RadF\nscan_utc=invalid\n", encoding="utf-8")
    marker.with_name("G19_20263401110210.ready").write_bytes(b"\xff\xfe")
    discovery = ReadyScanDiscovery(
        settings.path("ready"), settings.path("input"), required_channels=[1, 2, 3],
    )
    scan, = discovery.discover()
    assert scan.observed_at == datetime(2026, 12, 6, 11, 0, 21, tzinfo=timezone.utc)
    channel_three = next(settings.path("input").glob("**/*C03*.nc"))
    channel_three.write_bytes(b"")
    assert discovery.discover() == []
