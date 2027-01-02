from datetime import datetime, timedelta, timezone
from io import BytesIO
from pathlib import PurePosixPath
from unittest.mock import Mock, patch

import numpy as np
import pytest
from netCDF4 import Dataset
from PIL import Image

from goes_service.adapters.providers.native import NativeDownloadProvider
from goes_service.adapters.publishers.dropbox import DropboxPublisher
from goes_service.application.container import build_container
from goes_service.application.orchestrator import Orchestrator
from goes_service.domain.models import RunStatus
from goes_service.download.auxiliary import CLOUD_PHASE_STREAM, sync_level2
from goes_service.download.config import default_download_config
from goes_service.infrastructure.filesystem import ReadyScanDiscovery
from goes_service.products.level2_products.cloud_top_phase import CloudTopPhaseProduct, colorize_phase, read_cloud_phase
from tests.conftest import create_scan


PHASE = np.array([[0, 1, 2, 3, 4, 5, 6, 255],
                  [0, 1, 2, 3, 4, 5, 5, 5],
                  [0, 1, 2, 3, 4, 5, 5, 4]], dtype=np.uint8)
DQF = np.array([[0, 0, 0, 0, 0, 0, 0, 0],
                [0, 1, 2, 4, 8, 16, 32, 255],
                [0, 0, 0, 0, 0, 63, 64, 32]], dtype=np.uint8)
COLORS = [(0, 0, 0), (0, 255, 255), (0, 255, 0), (0, 128, 0),
          (255, 0, 0), (255, 255, 255), (255, 0, 255)]


def stamp(dt):
    return dt.strftime("%Y%j%H%M%S") + "0"


def actp_path(root, dt, *, creation_delay=10):
    return root / "G19" / CLOUD_PHASE_STREAM / dt.strftime("%Y/%j/%H") / (
        f"OR_ABI-L2-ACTPF-M6_G19_s{stamp(dt)}"
        f"_e{stamp(dt + timedelta(minutes=9))}"
        f"_c{stamp(dt + timedelta(minutes=creation_delay))}.nc"
    )


def make_actp(path, *, phase=PHASE, dqf=DQF, meanings=None, quality=True):
    path.parent.mkdir(parents=True, exist_ok=True)
    with Dataset(path, "w") as ds:
        ds.platform_ID = "G19"
        height, width = phase.shape
        ds.createDimension("y", height)
        ds.createDimension("x", width)
        ds.createVariable("y", "f8", ("y",))[:] = np.linspace(0.001, -0.001, height)
        ds.createVariable("x", "f8", ("x",))[:] = np.linspace(-0.003, 0.003, width)
        nav = ds.createVariable("goes_imager_projection", "i4")
        nav.perspective_point_height = 35786023.0
        nav.longitude_of_projection_origin = -75.0
        nav.semi_major_axis = 6378137.0
        nav.semi_minor_axis = 6356752.31414
        nav.sweep_angle_axis = "x"
        variable = ds.createVariable("Phase", "u1", ("y", "x"), fill_value=255)
        variable.flag_values = np.arange(6, dtype=np.uint8)
        variable.flag_meanings = meanings or (
            "clear_sky liquid_water super_cooled_liquid_water mixed_phase ice unknown"
        )
        variable[:] = phase
        if quality:
            ds.createVariable("DQF", "u1", ("y", "x"), fill_value=255)[:] = dqf
    return path


def test_phase_official_classes_no_data_and_quality_bits(tmp_path):
    source = make_actp(tmp_path / "phase.nc")
    data = read_cloud_phase(source, None, None)
    expected = np.array([[0, 1, 2, 3, 4, 5, np.nan, np.nan],
                         [0, np.nan, np.nan, np.nan, np.nan, 5, 5, np.nan],
                         [0, 1, 2, 3, 4, 5, np.nan, np.nan]])
    np.testing.assert_equal(data, expected)
    output = colorize_phase(data)
    assert [tuple(pixel) for pixel in np.asarray(output)[0]] == COLORS[:6] + [COLORS[6]] * 2


@pytest.mark.parametrize("kwargs", [{"quality": False}, {"meanings": "invalid phase values"}])
def test_invalid_actp_metadata_is_rejected(tmp_path, kwargs):
    source = make_actp(tmp_path / "bad.nc", **kwargs)
    with pytest.raises(ValueError, match="ACTP"):
        read_cloud_phase(source, None, None)


def test_geographical_remap_never_interpolates_classes(tmp_path):
    source = make_actp(tmp_path / "phase.nc")
    data = read_cloud_phase(source, [-75.8, -0.25, -74.2, 0.25], 10)
    assert data.size > PHASE.size
    observed = set(data[np.isfinite(data)].tolist())
    assert observed <= set(range(6))
    assert len(observed) >= 3
    assert np.isnan(data).any()


def test_discovery_is_independent_validates_paths_and_deduplicates(tmp_path):
    dt = datetime(2027, 1, 2, 14, 30, tzinfo=timezone.utc)
    old = make_actp(actp_path(tmp_path, dt))
    new = make_actp(actp_path(tmp_path, dt, creation_delay=11))
    empty = actp_path(tmp_path, dt + timedelta(minutes=10))
    empty.touch()
    (old.parent / old.name.replace("_G19_", "_G18_")).write_bytes(b"bad")
    (old.parent / (old.name + ".part")).write_bytes(b"incomplete")
    wrong_hour = old.parent.parent / "15"
    wrong_hour.mkdir()
    (wrong_hour / old.name).write_bytes(b"bad")
    discover = ReadyScanDiscovery(tmp_path / "ready", tmp_path)
    assert discover.discover() == []
    scans = discover.discover_level2((CLOUD_PHASE_STREAM,))
    assert len(scans) == 1
    assert scans[0].scan_id == f"G19_ACTPF_{stamp(dt)}"
    assert scans[0].product == CLOUD_PHASE_STREAM
    assert scans[0].observed_at == dt
    assert scans[0].metadata["files"] == [str(new)]


def test_native_render_and_rejection_of_unknown_only(tmp_path):
    dt = datetime(2027, 1, 2, 14, 30, tzinfo=timezone.utc)
    path = make_actp(actp_path(tmp_path / "input", dt))
    scan = ReadyScanDiscovery(tmp_path / "ready", tmp_path / "input").discover_level2((CLOUD_PHASE_STREAM,))[0]
    product = CloudTopPhaseProduct(tmp_path, tmp_path / "output")
    config = {"domain": {"id": "FULLDISK", "projection": "ABI"}, "_output_layout": "dirma"}
    dry = product.process(scan, config, dry_run=True)
    assert dry.status == RunStatus.SKIPPED
    assert not any(p.exists() for p in dry.outputs)
    result = product.process(scan, config)
    assert result.status == RunStatus.SUCCEEDED
    assert result.outputs[0].relative_to(tmp_path / "output").parts[:3] == ("G19", "FullDisk", "Cloud_Top_Phase")
    with Image.open(result.outputs[0]) as image:
        assert set(COLORS) <= set(map(tuple, np.asarray(image.convert("RGB")).reshape(-1, 3)))
    assert result.outputs[0].read_bytes() == result.outputs[1].read_bytes()
    previous = result.outputs[1].read_bytes()
    make_actp(path, phase=np.full_like(PHASE, 5), dqf=np.zeros_like(DQF))
    with pytest.raises(ValueError, match="sin clasificaciones válidas"):
        product.process(scan, config)
    assert result.outputs[0].read_bytes() == result.outputs[1].read_bytes() == previous


def phase_request():
    return {"request_id": "ACTP", "source": "GOES", "priority": "NORMAL",
            "product": {"id": "GOES_CLOUD_TOP_PHASE"}, "animation_frames": 0,
            "domain": {"id": "PERU", "projection": "EPSG:4326",
                       "left": -75.8, "bottom": -0.25, "right": -74.2, "top": 0.25,
                       "resolution": 10}}


def test_actp_only_runs_and_publishes_without_abi_or_manual_yaml(settings, monkeypatch):
    settings.raw["service"]["output_layout"] = "dirma"
    settings.raw["publishers"] = {"filesystem": {"enabled": True, "destination": "./published", "flat_latest": True}}
    c = build_container(settings)
    # The product is built in, even in existing settings.site.yaml.
    assert "cloud_top_phase" not in settings.section("products")
    c.processing_service.products["cloud_top_phase"]["show_boundaries"] = False
    monkeypatch.setattr(c.request_service, "get_active_requests", lambda: [phase_request()])
    dt = datetime.now(timezone.utc).replace(second=0, microsecond=0) - timedelta(minutes=2)
    make_actp(actp_path(settings.path("input"), dt))
    dry_scans, dry = Orchestrator(c).run(skip_download=True, dry_run=True)
    assert len(dry_scans) == len(dry) == 1
    assert dry[0].status == RunStatus.SKIPPED
    assert not list(settings.path("output").rglob("*.png"))
    scans, results = Orchestrator(c).run(skip_download=True)
    assert len(scans) == len(results) == 1
    assert scans[0].product == CLOUD_PHASE_STREAM
    assert results[0].status == RunStatus.SUCCEEDED
    assert (settings.project_root / "published/G19_CLOUD_TOP_PHASE_PERU_latest.png").is_file()
    assert Orchestrator(c).run(skip_download=True)[1] == []


def test_mixed_products_are_queued_per_stream_and_limit(settings, monkeypatch):
    settings.raw["service"]["output_layout"] = "dirma"
    c = build_container(settings)
    c.processing_service.products["cloud_top_phase"]["show_boundaries"] = False
    requests = [phase_request(), {"request_id": "M", "source": "GOES", "product": {"id": "GOES_MANIFEST"},
                                  "domain": {"id": "local"}, "priority": "NORMAL"}]
    monkeypatch.setattr(c.request_service, "get_active_requests", lambda: requests)
    create_scan(settings)
    create_scan(settings, scan_id="20262022120203")
    dt = datetime.now(timezone.utc).replace(second=0, microsecond=0) - timedelta(minutes=2)
    make_actp(actp_path(settings.path("input"), dt))
    make_actp(actp_path(settings.path("input"), dt - timedelta(minutes=10)))
    scans = c.discovery_service.execute(level2_products=(CLOUD_PHASE_STREAM,))
    assert len(scans) == 4
    results = c.processing_service.execute(limit=1, available_scan_ids=[scan.scan_id for scan in scans])
    assert len(results) == 2
    assert all(result.status == RunStatus.SUCCEEDED for result in results)
    assert sum("ACTPF" in result.scan_id for result in results) == 1
    assert sum("ACTPF" not in result.scan_id for result in results) == 1


@pytest.mark.parametrize("only,channels", [(True, ()), (False, (13,))])
def test_requested_actp_downloads_even_if_background_is_disabled(tmp_path, only, channels):
    provider = NativeDownloadProvider(default_download_config(tmp_path), level2_enabled=False)
    with patch("goes_service.adapters.providers.native.Downloader") as downloader, \
         patch("goes_service.adapters.providers.native.sync_level2", return_value=0) as sync:
        downloader.return_value.run.return_value = 0
        assert provider.fetch(channels=channels, level2_only=only, level2_products=(CLOUD_PHASE_STREAM,)) == 0
        assert downloader.return_value.run.call_count == (0 if only else 1)
        assert sync.call_args.kwargs["products"] == (CLOUD_PHASE_STREAM,)


def test_historical_level2_queries_both_sides_of_requested_time(tmp_path):
    reference = datetime(2027, 1, 2, 14, 59, tzinfo=timezone.utc)
    with patch("goes_service.download.auxiliary._sync_stream", return_value=True) as sync:
        assert sync_level2(Mock(), default_download_config(tmp_path), reference, Mock(),
                           historical=True, products=(CLOUD_PHASE_STREAM,)) == 0
        assert sync.call_args.args[2] == CLOUD_PHASE_STREAM
        assert sync.call_args.args[4:6] == (reference - timedelta(minutes=10), reference + timedelta(minutes=10))


def test_actp_webp_keeps_palette_even_with_lossy_global_configuration(tmp_path):
    data = np.tile(np.array([0, 1, 2, 3, 4, 5, np.nan]), (16, 1))
    image = colorize_phase(data)
    source = tmp_path / "G19_CLOUD_TOP_PHASE_latest.png"
    image.save(source)
    publisher = DropboxPublisher(Mock(), image_format="webp", webp_lossless=False)
    publisher._metadata = Mock(return_value=None)
    def upload(stream, key):
        assert key.endswith("/PERU/G19_CLOUD_TOP_PHASE_latest.webp")
        assert Image.open(BytesIO(stream.read())).convert("RGB").tobytes() == image.tobytes()
        return True
    publisher._publish_stream = Mock(side_effect=upload)
    assert publisher.publish(source, PurePosixPath("PERU/G19/GOES_CLOUD_TOP_PHASE"))
