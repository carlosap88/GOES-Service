from datetime import UTC, datetime, timedelta
from unittest.mock import Mock, patch
from urllib.error import HTTPError

import numpy as np
import pytest
from netCDF4 import Dataset
from PIL import Image

from goes_service.adapters.providers.native import NativeDownloadProvider
from goes_service.application.container import build_container
from goes_service.application.orchestrator import Orchestrator
from goes_service.application.services import required_cira_products, required_level2_products
from goes_service.domain.models import RunStatus
from goes_service.download.auxiliary import SCALAR_LEVEL2_STREAMS
from goes_service.download.cira import clean_cira, discover_cira, index_times, sync_cira
from goes_service.download.config import default_download_config
from goes_service.infrastructure.filesystem import ReadyScanDiscovery
from goes_service.products.cira_catalog import CIRA_PRODUCTS
from goes_service.products.level2_products.scalar import (
    NODATA,
    ScalarLevel2Product,
    colorize_scalar,
    read_scalar,
)
from tests.unit.test_cloud_top_phase import actp_path, make_actp, phase_request


@pytest.mark.parametrize("definition", CIRA_PRODUCTS.values(), ids=lambda d: d.slug)
def test_catalog_registered_and_no_bands_requested(settings, monkeypatch, definition):
    container = build_container(settings)
    request = phase_request()
    request["product"]["id"] = definition.product_id
    request["domain"]["projection"] = "ABI"
    monkeypatch.setattr(container.request_service, "get_active_requests", lambda: [request])
    processing = container.processing_service
    executions = processing._executions()
    assert len(executions) == 1
    assert required_cira_products(executions) == (definition.stream,)
    assert required_level2_products(executions) == ()
    assert processing.required_download_channels(executions, tuple(range(1, 17))) == ()
    assert processing.registry.create(executions[0]["plugin_name"]).definition == definition
    assert executions[0]["overrides"]["product_id"] == definition.output_id


def test_cira_index_window_and_retention(tmp_path):
    config = default_download_config(tmp_path)
    now = datetime(2027, 1, 2, 0, 15, tzinfo=UTC)
    stream = CIRA_PRODUCTS["acspo_sst"].stream
    payload = {
        "23": ["20270101233000", "20270101233000", "20270101200000"],
        "00": [20270102001000, 20270102005000, "20271301000000"],
    }
    assert len(index_times(payload)) == 4
    with patch("goes_service.download.cira._fetch_index", return_value=payload) as fetch:
        assert sync_cira(config, now, Mock(), products=(stream,)) == 0
        assert fetch.call_count == 2
    scans = discover_cira(config.input_dir, (stream,))
    assert [s.observed_at.strftime("%Y%m%d%H%M%S") for s in scans] == [
        "20270101233000",
        "20270102001000",
    ]
    assert all(s.product == stream for s in scans)
    with patch("goes_service.download.cira._fetch_index", side_effect=OSError("network")):
        assert sync_cira(config, now, Mock(), products=(stream,)) == 1
    assert discover_cira(config.input_dir, (stream,)) == scans
    assert clean_cira(config, now + timedelta(days=2)) == 2
    assert not discover_cira(config.input_dir, (stream,))


def test_cira_only_publish_and_zoom_fallback(settings, monkeypatch):
    now = datetime.now(UTC).replace(microsecond=0) - timedelta(minutes=2)
    request = phase_request()
    request["product"]["id"] = "GOES_DUST___DEBRA_CIRA"
    settings.raw["service"]["output_layout"] = "dirma"
    settings.raw["publishers"] = {
        "filesystem": {"enabled": True, "destination": "./published", "flat_latest": True}
    }
    container = build_container(settings)
    monkeypatch.setattr(container.request_service, "get_active_requests", lambda: [request])
    stream = CIRA_PRODUCTS["dust___debra_cira"].stream
    config = default_download_config(settings.project_root)
    # Use the actual configured input location.
    from dataclasses import replace

    config = replace(config, input_dir=settings.path("input"))
    with patch(
        "goes_service.download.cira._fetch_index",
        return_value={"hour": [now.strftime("%Y%m%d%H%M%S")]},
    ):
        assert sync_cira(config, now, Mock(), products=(stream,)) == 0
    scans, results = Orchestrator(container).run(skip_download=True, dry_run=True)
    assert len(scans) == len(results) == 1
    assert results[0].status == RunStatus.SKIPPED
    assert not list(settings.path("output").rglob("*.png"))

    def sample(base, level, x, y):
        assert "cira_debra_dust/" + now.strftime("%Y%m%d%H%M%S") in base
        if level == 2:
            raise HTTPError(base, 404, "missing zoom", {}, None)
        assert level == 1
        return Image.new("RGB", (x.shape[1], x.shape[0]), "blue")

    monkeypatch.setattr("goes_service.products.geocolor_cira._sample_tiles", sample)
    monkeypatch.setattr(
        "goes_service.products.geocolor_cira.apply_boundaries", lambda image, *args, **kwargs: image
    )
    result = Orchestrator(container).run(skip_download=True)[1][0]
    assert result.status == RunStatus.SUCCEEDED
    assert (settings.project_root / "published/G19_DUST_DEBRA_CIRA_PERU_latest.png").is_file()
    assert Orchestrator(container).run(skip_download=True)[1] == []


def test_cira_provider_without_abi(tmp_path):
    native = NativeDownloadProvider(default_download_config(tmp_path))
    stream = CIRA_PRODUCTS["gremlin"].stream
    with (
        patch("goes_service.adapters.providers.native.Downloader") as downloader,
        patch("goes_service.adapters.providers.native.sync_cira", return_value=0) as sync,
    ):
        assert native.fetch(level2_only=True, channels=(), cira_products=(stream,)) == 0
        assert not downloader.return_value.run.called
        assert sync.call_args.kwargs["products"] == (stream,)


@pytest.mark.parametrize(
    "name,variable,unit", [("cloud_top_height", "HT", "m"), ("tpw", "TPW", "mm")]
)
def test_scalar_actual_variables_quality_units_and_render(tmp_path, name, variable, unit):
    now = datetime.now(UTC).replace(microsecond=0)
    stream = SCALAR_LEVEL2_STREAMS[name]
    file = str(actp_path(tmp_path / "input", now)).replace("ABI-L2-ACTPF", stream)
    from pathlib import Path

    path = make_actp(Path(file))
    values = np.array(
        [[0, 12, 24, 36, 48, 60, 72, 84], [0, 1, 2, 3, 4, 5, 6, 7], [0, 1, 2, 3, 4, 5, 6, 7]],
        dtype=float,
    )
    with Dataset(path, "a") as ds:
        var = ds.createVariable(variable, "i2", ("y", "x"), fill_value=-32768)
        var.units = unit
        var.scale_factor = 0.1
        var[:] = values
        dqf = ds["DQF"]
        dqf.flag_values = np.arange(7, dtype=np.uint8)
        dqf.flag_meanings = "good_quality bad1 bad2 bad3 bad4 bad5 bad6"
        dqf[:] = np.zeros(values.shape, dtype=np.uint8)
        dqf[0, 1] = 1
        var[0, 2] = np.ma.masked
    data = read_scalar(path, name, None, None)
    assert np.isnan(data[0, 1:3]).all()
    assert data[0, 3] == pytest.approx(36)
    assert tuple(np.array(colorize_scalar(data, name))[0, 1]) == NODATA
    scans = ReadyScanDiscovery(tmp_path / "ready", tmp_path / "input").discover_level2((stream,))
    assert len(scans) == 1 and scans[0].product == stream
    result = ScalarLevel2Product(tmp_path, tmp_path / "output", name).process(
        scans[0], {"domain": {"id": "FULLDISK", "projection": "ABI"}}
    )
    assert result.status == RunStatus.SUCCEEDED
    assert all(p.is_file() for p in result.outputs)
    with Dataset(path, "a") as ds:
        ds[variable].units = "unknown"
    with pytest.raises(ValueError, match="unidades"):
        read_scalar(path, name, None, None)


def test_tpw_operational_overall_and_retrieval_quality(tmp_path):
    path = make_actp(tmp_path / "tpw.nc", quality=False)
    with Dataset(path, "a") as ds:
        var = ds.createVariable("TPW", "f4", ("y", "x"))
        var.units = "mm"
        var[:] = 40
        q = ds.createVariable("DQF_Overall", "u1", ("y", "x"), fill_value=255)
        q.flag_values = [0, 1, 2]
        q.flag_meanings = "good_quality_qf invalid_qf degraded_qf"
        q[:] = 0
        q[0, 1] = 1
        q[0, 2] = 255
        r = ds.createVariable("DQF_Retrieval", "u1", ("y", "x"), fill_value=255)
        r.flag_values = [0, 1]
        r.flag_meanings = "good_retrieval_qf nonconvergent_retrieval_qf"
        r[:] = 0
        r[0, 3] = 1
        # The operational overall flag must take precedence over a legacy DQF.
        ds.createVariable("DQF", "u1", ("y", "x"))[:] = 1
    data = read_scalar(path, "tpw", None, None)
    assert data[0, 0] == 40
    assert np.isnan(data[0, 1:4]).all()
    assert data[0, 4] == 40
    with Dataset(path, "a") as ds:
        ds["DQF_Retrieval"].flag_meanings = "bad_schema invalid"
    with pytest.raises(ValueError, match="DQF_Retrieval"):
        read_scalar(path, "tpw", None, None)
