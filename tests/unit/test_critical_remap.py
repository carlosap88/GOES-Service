from datetime import UTC
from pathlib import Path

import numpy as np
import pytest
from netCDF4 import Dataset

from goes_service.products.common.remap import (
    read_projection,
    remap_brightness_temperature,
    remap_reflectance,
    remap_variable,
)


def abi_file(path: Path, *, reverse_y=False):
    """NetCDF ABI sintético, con datos reales empaquetados y banderas DQF."""
    with Dataset(path, "w") as ds:
        ds.platform_ID = "G19"
        for name in ("x", "y"):
            ds.createDimension(name, 3)
            axis = ds.createVariable(name, "f8", (name,))
            axis[:] = [-0.001, 0, 0.001] if name == "x" or reverse_y else [0.001, 0, -0.001]
        navigation = ds.createVariable("goes_imager_projection", "i4")
        navigation.perspective_point_height = 35786023.0
        navigation.longitude_of_projection_origin = -75.0
        navigation.semi_major_axis = 6378137.0
        navigation.semi_minor_axis = 6356752.31414
        navigation.sweep_angle_axis = "x"
        rad = ds.createVariable("Rad", "i2", ("y", "x"), fill_value=-1)
        rad.scale_factor = 0.5
        rad.add_offset = 1.0
        rad.set_auto_maskandscale(False)
        data = np.array([[2, 4, 6], [8, 10, -1], [12, -4, 16]], dtype=np.int16)
        rad[:] = data[::-1] if reverse_y else data
        flags = ds.createVariable("DQF", "i1", ("y", "x"), fill_value=-1)
        quality = np.array([[0, 1, 0], [0, 0, 0], [0, 0, 0]], dtype=np.int8)
        flags[:] = quality[::-1] if reverse_y else quality
        for name, value in {
            "kappa0": 0.1,
            "planck_fk1": 100.0,
            "planck_fk2": 300.0,
            "planck_bc1": 0.0,
            "planck_bc2": 1.0,
        }.items():
            ds.createVariable(name, "f8").assignValue(value)
    return path


@pytest.mark.parametrize("reverse_y", [False, True])
def test_abi_nearest_neighbor_scale_mask_and_navigation(tmp_path, reverse_y):
    source = abi_file(tmp_path / "abi.nc", reverse_y=reverse_y)
    projection = read_projection(source)
    assert projection.x1 == pytest.approx(-35786023 * 0.0015)
    domain = [-75.45, -0.45, -74.55, 0.45]
    data = remap_variable(source, "Rad", domain, 33.0, projection)
    expected = [[2, np.nan, 4], [5, 6, np.nan], [7, -1, 9]]
    np.testing.assert_allclose(data, expected, equal_nan=True)
    native = remap_variable(source, "Rad", None, None, None)
    np.testing.assert_allclose(native, expected[::-1] if reverse_y else expected, equal_nan=True)
    np.testing.assert_allclose(
        remap_reflectance(source, domain, 33.0, projection),
        np.asarray(expected) * 0.1,
        equal_nan=True,
    )
    temp = remap_brightness_temperature(source, domain, 33.0, projection)
    assert temp[1, 1] == pytest.approx(300 / np.log1p(100 / 6))
    assert np.isnan(temp[1, 2]) and np.isnan(temp[2, 1])


def test_off_disk_never_becomes_a_valid_pixel(tmp_path):
    path = abi_file(tmp_path / "abi.nc")
    data = remap_variable(path, "Rad", [100, -1, 102, 1], 30.0, read_projection(path))
    assert np.isnan(data).all()


def test_truecolor_preserves_nodata_without_spreading(tmp_path):
    from datetime import datetime

    from goes_service.products.truecolor.processor import compose_truecolor

    path = abi_file(tmp_path / "abi.nc")
    data = np.full((7, 7), 0.2, dtype=np.float32)
    data[3, 3] = np.nan
    rgb = compose_truecolor(
        data,
        data,
        data,
        [-76, -1, -74, 1],
        datetime(2026, 1, 1, 17, tzinfo=UTC),
        read_projection(path),
        {"rayleigh_correction": False, "sharpen_amount": 0.08},
    )
    assert np.isnan(rgb[3, 3]).all()
    assert np.isfinite(rgb[np.isfinite(data)]).all()
