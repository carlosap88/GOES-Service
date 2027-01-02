from datetime import UTC, datetime, timedelta
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock, patch

import numpy as np
import pytest
from netCDF4 import Dataset

from goes_service.application.container import build_container
from goes_service.application.services import required_level2_products
from goes_service.domain.models import RunStatus
from goes_service.download.auxiliary import (
    DMW_STREAM, FED_STREAM, FLS_STREAM, LWP_STREAM, LWP_INPUTS,
    level2_identity, sync_level2, clean_level2,
)
from goes_service.download.config import default_download_config
from goes_service.download.glm import grid_latest_minute
from goes_service.infrastructure.filesystem import ReadyScanDiscovery
from goes_service.products.level2_products.derived import (
    liquid_water_path, read_lwp, read_fls, read_fed,
)
from goes_service.products.level2_products.dmw import read_dmw, wind_components, DmwProduct
from goes_service.products.level2_products.scalar import ScalarLevel2Product
from tests.unit.test_cloud_top_phase import make_actp, actp_path, stamp, phase_request

NOW = datetime(2027, 1, 2, 17, 0, tzinfo=UTC)


def path_for(root, stream, observed=NOW, *, duration=timedelta(minutes=9)):
    ended = observed + duration
    created = ended + timedelta(seconds=20)
    if stream == FLS_STREAM:
        prefix = "ABI-L2-GFLSF-M6_v3r2_g19"
        fmt = lambda dt: dt.strftime("%Y%m%d%H%M%S") + "0"
    else:
        prefix = {"ABI-L2-DMWF": "OR_ABI-L2-DMWF-M6C14_G19",
                  FED_STREAM: "CG_GLM-L2-GLMF-M3_G19",
                  "GLM-L2-LCFA": "OR_GLM-L2-LCFA_G19"}.get(stream, f"OR_{stream}-M6_G19")
        fmt = stamp
    path = root / "G19" / stream / observed.strftime("%Y/%j/%H") / (
        f"{prefix}_s{fmt(observed)}_e{fmt(ended)}_c{fmt(created)}.nc")
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


@pytest.mark.parametrize("plugin,stream", [
    ("fog_low_stratus", FLS_STREAM), ("dmw", DMW_STREAM), ("glm_fed", FED_STREAM),
    ("cloud_lwp", LWP_STREAM),
])
def test_catalog_routing(settings, monkeypatch, plugin, stream):
    container = build_container(settings)
    request = phase_request()
    request["product"]["id"] = "GOES_" + plugin.upper()
    monkeypatch.setattr(container.request_service, "get_active_requests", lambda: [request])
    service = container.processing_service
    executions = service._executions()
    assert len(executions) == 1
    assert executions[0]["plugin_name"] == plugin
    assert required_level2_products(executions) == (stream,)
    assert service.required_download_channels(executions, tuple(range(1, 17))) == ()
    assert service.registry.create(plugin).required_channels == ()


def test_fls_calendar_filename_discovery_quality_and_render(tmp_path, monkeypatch):
    root = tmp_path / "input"
    path = path_for(root, FLS_STREAM)
    with Dataset(path, "w") as ds:
        ds.createDimension("r", 3)
        ds.createDimension("c", 3)
        lat, lon = np.meshgrid([-0.1, 0.0, 0.1], [-75.1, -75.0, -74.9], indexing="ij")
        ds.createVariable("Latitude", "f4", ("r", "c"))[:] = lat
        ds.createVariable("Longitude", "f4", ("r", "c"))[:] = lon
        var = ds.createVariable("IFR_Fog_Prob", "f4", ("r", "c"), fill_value=-999)
        var.units = "Percent"
        var[:] = [[0, 25, 101], [10, -999, 100], [50, 75, 90]]
        quality = ds.createVariable("granule_level_quality_flag", "u8", ())
        quality.assignValue(0)
    assert level2_identity(path.name, FLS_STREAM)[0] == NOW
    discovery = ReadyScanDiscovery(tmp_path / "ready", root)
    scan, = discovery.discover_level2((FLS_STREAM,))
    data = read_fls(path, [-75.15, -.15, -74.85, .15], 10)
    assert np.nanmin(data) == 0
    assert np.nanmax(data) == 100
    assert np.isnan(data[1, 1])
    monkeypatch.setattr("goes_service.products.level2_products.scalar.apply_boundaries",
                        lambda image, *args, **kwargs: image)
    result = ScalarLevel2Product(tmp_path, tmp_path / "output", "fog_low_stratus").process(scan,
        {"domain": [-75.15, -.15, -74.85, .15], "resolution": 10})
    assert result.status == RunStatus.SUCCEEDED
    with Dataset(path, "a") as ds:
        ds["granule_level_quality_flag"].assignValue(1)
    assert np.isnan(read_fls(path, [-75.15, -.15, -74.85, .15], 10)).all()
    config = replace(default_download_config(tmp_path), input_dir=root)
    assert clean_level2(config, NOW + timedelta(days=2), Mock()) == 1


def test_dmw_flag_units_barbs_and_discovery(tmp_path, monkeypatch):
    path = path_for(tmp_path, DMW_STREAM)
    with Dataset(path, "w") as ds:
        ds.platform_ID = "G19"
        ds.createDimension("n", 5)
        for name, units, data in (
            ("lat", "degrees_north", [-10, -12, -13, -15, -30]),
            ("lon", "degrees_east", [-75, -74, -73, -74, -75]),
            ("wind_speed", "m s-1", [10, 20, 30, 40, 50]),
            ("wind_direction", "degrees", [0, 90, 180, 270, 0]),
            ("pressure", "hPa", [300, 500, 800, 200, 900]),
        ):
            var = ds.createVariable(name, "f4", ("n",))
            var.units = units
            var[:] = data
        qf = ds.createVariable("DQF", "u1", ("n",))
        qf.flag_values = [0, 1]
        qf.flag_meanings = "good_quality bad_quality"
        qf[:] = [0, 0, 0, 1, 0]
    # C08 is not mixed with the C14 selection.
    path.with_name(path.name.replace("C14", "C08")).write_bytes(b"alternative channel")
    scan, = ReadyScanDiscovery(tmp_path / "ready", tmp_path).discover_level2((DMW_STREAM,))
    domain = [-82, -19, -68, 1]
    vectors = read_dmw(path, domain)
    assert len(vectors[0]) == 3
    u, v = wind_components(vectors[2], vectors[3])
    assert v[0] == pytest.approx(-10 / .51444444444)
    assert u[1] == pytest.approx(-20 / .51444444444)
    assert v[2] == pytest.approx(30 / .51444444444)
    monkeypatch.setattr("goes_service.products.level2_products.dmw.apply_boundaries",
                        lambda image, *args, **kwargs: image)
    result = DmwProduct(tmp_path, tmp_path / "output").process(scan, {"domain": domain})
    assert result.status == RunStatus.SUCCEEDED
    assert all(p.is_file() for p in result.outputs)


def test_lwp_temporal_matching_flags_and_equation(tmp_path, monkeypatch):
    paths = [make_actp(path_for(tmp_path, stream), phase=np.ones((3, 8), dtype=np.uint8),
                       dqf=np.zeros((3, 8), dtype=np.uint8)) for stream in LWP_INPUTS]
    for path, name, units, value in zip(paths, ["COD", "CPS"], ["1", "um"], [18, 20]):
        with Dataset(path, "a") as ds:
            var = ds.createVariable(name, "f4", ("y", "x"))
            var.units = units
            var[:] = value
            # Reproduce the operational GOES-19 COD/CPS bit-field, not enum DQF=0.
            from goes_service.products.common.remap import (
                _DCOMP_MASKS, _DCOMP_VALUES, _DCOMP_MEANINGS,
            )
            ds["DQF"].flag_values = _DCOMP_VALUES.astype(np.uint16)
            ds["DQF"].flag_masks = _DCOMP_MASKS.astype(np.uint16)
            ds["DQF"].flag_meanings = " ".join(_DCOMP_MEANINGS)
            ds["DQF"][:] = 2
            ds["DQF"][0, 0] = 6
            ds["DQF"][1, 1] = 1
            ds["DQF"][2, 1] = 0
    with Dataset(paths[2], "a") as ds:
        ds["Phase"][0, 1] = 4
    discover = ReadyScanDiscovery(tmp_path / "ready", tmp_path)
    scan, = discover.discover_level2((LWP_STREAM,))
    assert scan.metadata["files"] == list(map(str, paths))
    domain = [-75.8, -.25, -74.2, .25]
    data = read_lwp(paths, domain, 10, NOW)
    assert np.nanmax(data) == pytest.approx(200)
    assert np.isnan(data).any()
    result = liquid_water_path(np.array([18]*5), np.array([20]*5), np.array([1, 2, 3, 4, 1]),
                               np.array([20, 65, 20, 20, 66]))
    np.testing.assert_allclose(result[:2], [200, 200])
    assert np.isnan(result[2:]).all()
    monkeypatch.setattr("goes_service.products.level2_products.scalar.apply_boundaries",
                        lambda image, *args, **kwargs: image)
    result = ScalarLevel2Product(tmp_path, tmp_path / "output", "cloud_lwp").process(scan,
        {"domain": domain, "resolution": 10})
    assert result.status == RunStatus.SUCCEEDED
    different = path_for(tmp_path, LWP_INPUTS[1], duration=timedelta(minutes=8))
    paths[1].rename(different)
    assert discover.discover_level2((LWP_STREAM,)) == []
    with pytest.raises(ValueError, match="mismo escaneo"):
        read_lwp([paths[0], different, paths[2]], domain, 10, NOW)


def make_fed(path):
    make_actp(path)
    with Dataset(path, "a") as ds:
        var = ds.createVariable("flash_extent_density", "i2", ("y", "x"), fill_value=-999)
        var[:] = np.arange(24).reshape(3, 8)
        var[0, 1] = np.ma.masked
    return path


def test_fed_native_and_minute_completeness(tmp_path):
    config = default_download_config(tmp_path)
    path = make_fed(path_for(config.input_dir, FED_STREAM, duration=timedelta(minutes=1)))
    scan, = ReadyScanDiscovery(tmp_path / "ready", config.input_dir).discover_level2((FED_STREAM,))
    data = read_fed(path, None, None)
    assert data[0, 0] == 0 and np.isnan(data[0, 1])
    result = ScalarLevel2Product(tmp_path, tmp_path / "output", "glm_fed").process(scan,
        {"domain": {"id": "FULLDISK", "projection": "ABI"}})
    assert result.status == RunStatus.SUCCEEDED
    assert grid_latest_minute(config, config.satellites[0], NOW, NOW+timedelta(minutes=2), Mock())
    path.unlink()
    script = tmp_path / "cspp-geo-gglm.sh"
    script.touch()
    config = replace(config, glm_gridding_script=script)
    for i in range(2):
        path_for(config.input_dir, "GLM-L2-LCFA", NOW + timedelta(seconds=i*20),
                 duration=timedelta(seconds=20)).touch()
    with patch("goes_service.download.glm.subprocess.run") as run:
        assert not grid_latest_minute(config, config.satellites[0], NOW, NOW+timedelta(minutes=2), Mock())
        run.assert_not_called()
    for i in range(3):
        path_for(config.input_dir, "GLM-L2-LCFA", NOW + timedelta(seconds=i*20),
                 duration=timedelta(seconds=20)).write_bytes(b"LCFA")
    def fake_grid(args, cwd, **kwargs):
        assert len(args) == 4
        make_fed(Path(cwd) / path.name)
    with patch("goes_service.download.glm.subprocess.run", side_effect=fake_grid):
        assert grid_latest_minute(config, config.satellites[0], NOW, NOW+timedelta(minutes=2), Mock())
    assert path.is_file()


def test_lwp_download_expands_real_noaa_prefixes_and_fls_calendar(tmp_path):
    config = default_download_config(tmp_path)
    with patch("goes_service.download.auxiliary._sync_stream", return_value=True) as sync:
        assert sync_level2(Mock(), config, NOW, Mock(), products=(LWP_STREAM, FLS_STREAM)) == 0
        assert {call.args[2] for call in sync.call_args_list} == {*LWP_INPUTS, FLS_STREAM}


def test_dmw_hourly_freshness_does_not_relax_abi(settings):
    service = build_container(settings).processing_service
    now = datetime.now(UTC)
    assert service._is_fresh_observation(now - timedelta(minutes=50), "goes_dmw@peru")
    assert not service._is_fresh_observation(now - timedelta(minutes=50), "goes_ch13@peru")
    assert not service._is_fresh_observation(now - timedelta(minutes=91), "goes_dmw@peru")
    service.products["dmw"]["max_image_age_minutes"] = 45
    assert not service._is_fresh_observation(now - timedelta(minutes=50), "goes_dmw@peru")

@pytest.mark.parametrize("name", ["COD", "CPS"])
def test_dcomp_operational_day_bits_only(tmp_path, name):
    from goes_service.products.common.remap import (
        _DCOMP_MASKS, _DCOMP_VALUES, _DCOMP_MEANINGS, remap_variable,
    )
    path = make_actp(tmp_path / "dcomp.nc", quality=False)
    with Dataset(path, "a") as ds:
        ds.createVariable(name, "f4", ("y", "x"))[:] = 20
        dqf = ds.createVariable("DQF", "u2", ("y", "x"), fill_value=65535)
        dqf.flag_masks = _DCOMP_MASKS.astype(np.uint16)
        dqf.flag_values = _DCOMP_VALUES.astype(np.uint16)
        dqf.flag_meanings = " ".join(_DCOMP_MEANINGS)
        dqf[:] = 2
        dqf[0, :] = [2, 1, 0, 6, 130, 514, 1026, 65535]
    data = remap_variable(path, name, None, None, None)
    assert data[0, 0] == 20
    assert np.isnan(data[0, 1:]).all()
    with Dataset(path, "a") as ds:
        ds["DQF"].flag_meanings = "unrecognized"
    with pytest.raises(ValueError, match="esquema de bits"):
        remap_variable(path, name, None, None, None)
