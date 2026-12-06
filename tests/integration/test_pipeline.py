from goes_service.application.container import build_container
from goes_service.application.orchestrator import Orchestrator
from tests.conftest import create_scan


def test_native_manifest_pipeline(settings):
    create_scan(settings)
    container = build_container(settings)
    scans, results = Orchestrator(container).run(skip_download=True)
    assert len(scans) == 1
    assert len(results) == 1
    assert results[0].status.value == "succeeded"
    assert results[0].outputs[0].exists()
    assert container.scans.counts()["done"] == 1


def test_at_selects_a_local_scan_and_limits_the_active_domain(settings, monkeypatch):
    from datetime import timedelta

    from goes_service.cli import parser

    create_scan(settings)
    container = build_container(settings)
    monkeypatch.setattr(container.processing_service.request_service, "get_active_requests", lambda: [
        {"product": {"id": "GOES_MANIFEST"}, "domain": {"id": domain}}
        for domain in ("TEST_DOMAIN", "OTHER")
    ])
    existing = container.discovery_service.execute(persist=False)
    assert len(existing) == 1
    at = existing[0].observed_at
    selection = parser().parse_args([
        "run", "--at", at.isoformat(), "--domain", "TEST_DOMAIN", "--skip-download",
    ])
    runner = Orchestrator(container)
    scans, results = runner.run(skip_download=True, at=selection.at, domain=selection.domain)
    assert [scan.scan_id for scan in scans] == [existing[0].scan_id]
    assert len(results) == 1 and results[0].status.value == "succeeded"
    assert results[0].product == "goes_manifest@test_domain"
    output = results[0].outputs[0]
    assert runner.run(skip_download=True, at=at, domain="TEST_DOMAIN")[1] == []
    output.unlink()
    _, regenerated = runner.run(skip_download=True, at=at, domain="TEST_DOMAIN")
    assert len(regenerated) == 1 and output.is_file()
    assert runner.run(skip_download=True, at=at + timedelta(hours=2)) == ([], [])


def test_requests_order_media_and_empty_as_normal():
    from types import SimpleNamespace
    from goes_service.services import RequestService

    priorities = [("01", "BAJA"), ("02", "MEDIA"), ("03", "ALTA"),
                  ("04", None), ("05", "URGENTE"), ("06", "NORMAL")]
    repository = SimpleNamespace(get_active_requests=lambda: [
        {"request_id": ident, "priority": priority, "source": "GOES"}
        for ident, priority in priorities
    ])
    ordered = RequestService(repository).get_active_requests()
    assert [(row["request_id"], row["priority"]) for row in ordered] == [
        ("05", "URGENTE"), ("03", "ALTA"), ("02", "NORMAL"),
        ("04", "NORMAL"), ("06", "NORMAL"), ("01", "BAJA"),
    ]


def test_geocolor_cira_uses_the_scan_timestamp_and_keeps_an_archive(tmp_path, monkeypatch):
    from datetime import datetime, timezone
    from pathlib import Path

    import numpy as np
    from PIL import Image

    from goes_service.domain.models import Scan
    from goes_service.products import geocolor_cira
    from goes_service.products.registry import ProductRegistry

    urls = []

    def tile(url):
        urls.append(url)
        return np.full((678, 678, 3), (30, 80, 120), dtype=np.uint8)

    monkeypatch.setattr(geocolor_cira, "_tile", tile)
    scan = Scan("20263391800215", Path("unused.nc"), satellite="G19",
                observed_at=datetime(2026, 12, 5, 18, 0, 21, 500000, tzinfo=timezone.utc))
    plugin = ProductRegistry(tmp_path, tmp_path).create("geocolor_cira")
    result = plugin.process(scan, {
        "_domain": {"id": "LIMA", "left": -77.2, "bottom": -12.25,
                    "right": -76.8, "top": -11.8, "projection": "EPSG:4326"},
        "_output_layout": "dirma", "_write_latest": False,
        "show_boundaries": False, "resolution": 1.5,
    })
    assert result.status.value == "succeeded" and len(result.outputs) == 1
    assert urls and all("/20261205180021/04/" in url for url in urls)
    assert result.outputs[0].parent == tmp_path / "G19" / "Lima" / "GeoColor_CIRA"
    with Image.open(result.outputs[0]) as image:
        assert image.getpixel((image.width // 2, image.height - 1)) == (30, 80, 120)


def test_geocolor_retries_timeout_while_reading_tile(monkeypatch):
    from io import BytesIO
    from unittest.mock import Mock

    from PIL import Image

    from goes_service.products import geocolor_cira

    data = BytesIO()
    Image.new("RGB", (678, 678), (30, 80, 120)).save(data, format="PNG")
    first = Mock()
    first.__enter__ = Mock(return_value=first)
    first.__exit__ = Mock(return_value=False)
    first.read.side_effect = TimeoutError("read deadline")
    open_url = Mock(side_effect=[first, BytesIO(data.getvalue())])
    monkeypatch.setattr(geocolor_cira, "urlopen", open_url)
    image = geocolor_cira._tile("https://slider.cira.colostate.edu/test-timeout.png")
    assert tuple(image[0, 0]) == (30, 80, 120)
    assert [call.kwargs["timeout"] for call in open_url.call_args_list] == [12, 20]


def test_dirma_night_composite_separates_cold_clouds_and_low_clouds():
    import numpy as np

    from goes_service.products.rgb_day_night import RgbDayNightProduct, _night_rgb

    b13 = np.array([[280, 280, 200, 280]], dtype=np.float32)
    b07 = np.array([[276, 276, 195, np.nan]], dtype=np.float32)
    land = np.array([[False, True, True, True]])
    lights = np.full((1, 4, 3), 0.1, dtype=np.float32)
    rgb = _night_rgb(b07, b13, np.zeros_like(b13), land, lights)
    np.testing.assert_allclose(rgb[0, 0], [0.55, 0.75, 0.98])
    assert rgb[0, 1, 2] < rgb[0, 0, 2]
    np.testing.assert_allclose(rgb[0, 2], 1.0)
    np.testing.assert_allclose(rgb[0, 3], lights[0, 3])
    assert RgbDayNightProduct.required_channels == (1, 2, 3, 7, 13)
