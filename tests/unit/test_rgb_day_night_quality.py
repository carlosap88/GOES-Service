from datetime import datetime, timezone
from pathlib import Path

import numpy as np
from netCDF4 import Dataset

from goes_service.domain.models import Scan
from goes_service.products.common.remap import AbiProjection
from goes_service.products.rgb_day_night import (
    RgbDayNightProduct,
    _blend_observed,
    _day_weight,
    _night_rgb,
)
from goes_service.products.truecolor import processor


def test_weight_continuous_at_terminator():
    angles = np.array([0, 60, 80, 82, 84, 86, 88, 90, 110])
    weights = _day_weight(np.cos(np.deg2rad(angles)))
    assert weights[2] == 1
    assert weights[6] == 0
    assert np.all(np.diff(weights) <= 0)
    assert np.all((weights[3:6] > 0) & (weights[3:6] < 1))


def test_blending_never_darkens_one_valid_layer_or_invents_missing_data():
    day = np.full((1, 5, 3), 0.8, dtype=np.float32)
    night = np.full((1, 5, 3), 0.2, dtype=np.float32)
    day[0, [0, 2, 4]] = np.nan
    night[0, [1, 2, 4]] = np.nan
    thermal = np.array([[270, 270, 230, 270, np.nan]], dtype=np.float32)
    result = _blend_observed(day, night, np.full((1, 5), 0.5), thermal)
    np.testing.assert_allclose(result[0, 0], 0.2)
    np.testing.assert_allclose(result[0, 1], 0.8)
    np.testing.assert_allclose(result[0, 2], result[0, 2, 0])
    assert result[0, 2, 0] > 0.7
    np.testing.assert_allclose(result[0, 3], 0.5)
    assert np.isnan(result[0, 4]).all()


def test_night_background_and_fog_do_not_mask_invalid_thermal_data():
    b13 = np.array([[300, 280, 200, np.nan, 300]], dtype=np.float32)
    b07 = np.array([[np.nan, 276, 195, 250, 300]], dtype=np.float32)
    land = np.array([[True, False, True, True, True]])
    lights = np.zeros((1, 5, 3), dtype=np.float32)
    lights[0, 4] = [0.9, 0.6, 0.15]
    rgb = _night_rgb(b07, b13, np.zeros_like(b13), land, lights)
    np.testing.assert_allclose(rgb[0, 0], [0.06, 0.03, 0.13])
    np.testing.assert_allclose(rgb[0, 1], [0.55, 0.75, 0.98])
    np.testing.assert_allclose(rgb[0, 2], 1.0)
    assert np.isnan(rgb[0, 3]).all()
    np.testing.assert_allclose(rgb[0, 4], lights[0, 4])
    twilight = _night_rgb(b07, b13, np.zeros_like(b13), land, lights, fog_weight=0)
    assert twilight[0, 1, 2] < 0.1


def test_rayleigh_geometry_uses_kilometers_and_reduces_high_cloud_correction(monkeypatch):
    monkeypatch.setattr(processor.astronomy, "sun_zenith_angle",
                        lambda _t, lon, _lat: np.zeros_like(lon))
    monkeypatch.setattr(processor, "get_alt_az", lambda _t, lon, lat: (lat * 0, lon * 0))
    seen = []

    def satellite_look(_lon, _lat, altitude, _t, lons, lats, _observer_alt):
        seen.append(altitude)
        return np.zeros_like(lons), np.full_like(lats, 45.0)

    class Rayleigh:
        def __init__(self, platform, *_args, **_kw):
            assert platform == "GOES-19"

        def get_reflectance(self, sun, *_args, **_kw):
            return np.full(sun.shape, 40, dtype=np.float32)

    monkeypatch.setattr(processor, "get_observer_look", satellite_look)
    monkeypatch.setattr(processor, "Rayleigh", Rayleigh)
    nav = AbiProjection("GOES19", -75, 6378137, 6356752.3, 35786023, -1, 1, 1, -1)
    band = np.full((1, 2), 0.4, dtype=np.float32)
    rgb = processor.compose_truecolor(
        band, band, band, [-76, -1, -74, 1], datetime.now(timezone.utc), nav,
        {"sharpen_amount": 0}, brightness_temperature=np.array([[230, 285]]), geocolor=True,
    )
    assert seen == [35786.023]
    assert rgb[0, 0, 0] > rgb[0, 1, 0]
    assert rgb[0, 0, 0] > 0.5
    np.testing.assert_allclose(processor._thermal_rayleigh_factor(
        np.array([233.0, 258.0, 283.0, np.nan])), [0.30, 0.65, 1.0, 1.0])


def _abi_band(path: Path, channel: int, mask: np.ndarray):
    with Dataset(path, "w") as ds:
        ds.platform_ID = "G19"
        for name in ("x", "y"):
            ds.createDimension(name, 3)
            axis = ds.createVariable(name, "f8", (name,))
            axis[:] = [-0.001, 0.0, 0.001] if name == "x" else [0.001, 0.0, -0.001]
        nav = ds.createVariable("goes_imager_projection", "i4")
        nav.perspective_point_height = 35786023.0
        nav.longitude_of_projection_origin = -75.0
        nav.semi_major_axis = 6378137.0
        nav.semi_minor_axis = 6356752.31414
        nav.sweep_angle_axis = "x"
        rad = ds.createVariable("Rad", "f4", ("y", "x"), fill_value=-999)
        flags = ds.createVariable("DQF", "i1", ("y", "x"))
        flags[:] = mask.astype(np.int8)
        rad[:] = 0.35 if channel < 7 else 100 / np.expm1(300 / 235)
        for key, value in {"kappa0": 1, "planck_fk1": 100, "planck_fk2": 300,
                           "planck_bc1": 0, "planck_bc2": 1}.items():
            ds.createVariable(key, "f8").assignValue(value)


def test_real_netcdf_render_uses_ir_for_visible_holes_and_magenta_for_no_observation(
    tmp_path, monkeypatch,
):
    from PIL import Image
    from goes_service.products.truecolor import product

    files = {}
    for channel in (1, 2, 3, 7, 13):
        path = tmp_path / f"OR_ABI-L1b-RadF-M6C{channel:02d}_G19_test.nc"
        mask = np.zeros((3, 3), dtype=bool)
        if channel in (1, 2, 3):
            mask[0, 1] = True
            mask[1, 1] = True
        if channel in (7, 13):
            mask[1, 1] = True
        _abi_band(path, channel, mask)
        files[channel] = path

    # Real NetCDF remap, calibration and image conversion; only decoration is omitted.
    monkeypatch.setattr(product, "apply_boundaries", lambda image, *_a, **_kw: image)
    monkeypatch.setattr(product, "add_product_header", lambda image, *_a, **_kw: image)
    instance = RgbDayNightProduct(tmp_path, tmp_path / "output")
    scan = Scan("synthetic", tmp_path, "G19", "ABI-L1b-RadF",
                datetime(2026, 12, 30, 17, tzinfo=timezone.utc),
                {"files": [str(path) for path in files.values()]})
    config = {"domain": {"id": "TEST", "left": -75.45, "right": -74.55,
                         "bottom": -0.45, "top": 0.45}, "resolution": 33,
              "rayleigh_correction": False, "sharpen_amount": 0}
    result = instance.process(scan, config)
    with Image.open(result.outputs[0]) as image:
        rgb = np.asarray(image)
    assert rgb.shape == (3, 3, 3)
    assert np.all(rgb[0, 1] == rgb[0, 1, 0]) and rgb[0, 1, 0] > 100
    np.testing.assert_array_equal(rgb[1, 1], [160, 0, 160])
    assert not np.any(np.all(rgb == 0, axis=-1))
    assert np.all(rgb[0, 0] > 0)


def test_spatial_sharpen_does_not_mix_uniform_color_channels():
    nav = AbiProjection("G19", -75, 6378137, 6356752.3, 35786023, -1, 1, 1, -1)
    # Mock time-independent solar geometry to isolate the spatial filter.
    from unittest.mock import patch
    with patch.object(processor.astronomy, "sun_zenith_angle", return_value=np.zeros((5, 5))):
        args = (np.full((5, 5), 0.12), np.full((5, 5), 0.4), np.full((5, 5), 0.7),
                [-76, -1, -74, 1], datetime.now(timezone.utc), nav)
        base = processor.compose_truecolor(*args, {"rayleigh_correction": False, "sharpen_amount": 0})
        sharpen = processor.compose_truecolor(*args, {"rayleigh_correction": False, "sharpen_amount": 0.8})
    np.testing.assert_allclose(base, sharpen, atol=1e-6)
