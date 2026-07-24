from __future__ import annotations

import numpy as np

from goes_service.products.simple_water_vapor.product import (
    compose_simple_water_vapor,
)


def test_compose_simple_water_vapor_shape_and_range() -> None:
    shape = (4, 6)
    band13 = np.full(shape, 253.15, dtype=np.float32)
    band08 = np.full(shape, 233.15, dtype=np.float32)
    band10 = np.full(shape, 253.15, dtype=np.float32)

    rgb = compose_simple_water_vapor(band13, band08, band10)

    assert rgb.shape == (4, 6, 3)
    assert rgb.dtype == np.float32
    assert np.all(rgb >= 0.0)
    assert np.all(rgb <= 1.0)


def test_compose_simple_water_vapor_inverts_each_component() -> None:
    band13_cold = np.array([[202.29]], dtype=np.float32)  # -70.86 °C
    band13_warm = np.array([[278.96]], dtype=np.float32)  # 5.81 °C
    band08 = np.array([[229.15]], dtype=np.float32)
    band10 = np.array([[253.15]], dtype=np.float32)

    cold = compose_simple_water_vapor(band13_cold, band08, band10)
    warm = compose_simple_water_vapor(band13_warm, band08, band10)

    assert cold[0, 0, 0] > warm[0, 0, 0]


def test_compose_simple_water_vapor_masks_invalid_pixels() -> None:
    valid = np.full((2, 2), 250.0, dtype=np.float32)
    invalid = valid.copy()
    invalid[0, 1] = np.nan

    rgb = compose_simple_water_vapor(valid, invalid, valid)

    assert np.array_equal(rgb[0, 1], np.zeros(3, dtype=np.float32))
