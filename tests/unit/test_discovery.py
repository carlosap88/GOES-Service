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
