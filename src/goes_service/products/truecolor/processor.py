from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
from typing import Any

import numpy as np
from pyorbital import astronomy
from pyorbital.astronomy import get_alt_az
from pyorbital.orbital import get_observer_look
from pyspectral.rayleigh import Rayleigh
from scipy.ndimage import gaussian_filter

from goes_service.products.common.remap import AbiProjection as AbiProjection
from goes_service.products.common.remap import (
    detect_reflectance_source as detect_reflectance_source,
)
from goes_service.products.common.remap import (
    radiance_to_brightness_temperature as radiance_to_brightness_temperature,
)
from goes_service.products.common.remap import read_projection as read_projection
from goes_service.products.common.remap import remap_band as remap_band
from goes_service.products.common.remap import (
    remap_brightness_temperature as remap_brightness_temperature,
)
from goes_service.products.common.remap import remap_reflectance as remap_reflectance
from goes_service.products.common.remap import remap_variable as remap_variable


def compose_truecolor(
    ch01: np.ndarray,
    ch02: np.ndarray,
    ch03: np.ndarray,
    domain: list[float],
    observation_time: datetime,
    projection: AbiProjection,
    config: Mapping[str, Any],
) -> np.ndarray:
    """Compone una imagen TrueColor a partir de C01, C02 y C03."""

    height, width = ch01.shape
    lat = domain[3] - (np.arange(height) + 0.5) * (domain[3] - domain[1]) / height
    lon = domain[0] + (np.arange(width) + 0.5) * (domain[2] - domain[0]) / width
    lons, lats = np.meshgrid(lon, lat)

    utc_time = observation_time.replace(tzinfo=None)

    sun_zenith = astronomy.sun_zenith_angle(
        utc_time,
        lons,
        lats,
    )

    minimum_cosine = float(config.get("minimum_solar_cosine", 0.10))
    cosine = np.clip(
        np.cos(np.deg2rad(sun_zenith)),
        minimum_cosine,
        1.0,
    )

    blue = np.clip(ch01 / cosine, 0.0, 1.0)
    red = np.clip(ch02 / cosine, 0.0, 1.0)
    veggie = np.clip(ch03 / cosine, 0.0, 1.0)

    if bool(config.get("rayleigh_correction", True)):
        goes_number = projection.satellite.replace("GOES-", "").replace("G", "")

        _, sun_azimuth = get_alt_az(
            utc_time,
            lons,
            lats,
        )

        satellite_azimuth, satellite_elevation = get_observer_look(
            projection.longitude,
            0.0,
            projection.perspective_height,
            utc_time,
            lons,
            lats,
            0,
        )

        sun_azimuth = np.rad2deg(sun_azimuth) % 360.0
        satellite_azimuth = satellite_azimuth % 360.0

        azimuth_difference = np.abs(sun_azimuth - satellite_azimuth)
        azimuth_difference = np.minimum(
            azimuth_difference,
            360.0 - azimuth_difference,
        )

        satellite_zenith = 90.0 - satellite_elevation

        corrector = Rayleigh(
            f"GOES-{goes_number}",
            "abi",
            atmosphere="us-standard",
            aerosol_type="rayleigh_only",
        )

        red_reference = red * 100.0

        blue -= (
            corrector.get_reflectance(
                sun_zenith,
                satellite_zenith,
                azimuth_difference,
                "C01",
                redband=red_reference,
            )
            / 100.0
        )

        red -= (
            corrector.get_reflectance(
                sun_zenith,
                satellite_zenith,
                azimuth_difference,
                "C02",
                redband=red_reference,
            )
            / 100.0
        )

        blue = np.clip(blue, 0.0, 1.0)
        red = np.clip(red, 0.0, 1.0)

    green = np.clip(
        ((blue + red) / 2.0) * 0.93 + veggie * 0.07,
        0.0,
        1.0,
    )

    gamma = float(config.get("gamma", 2.0))
    contrast = float(config.get("contrast", 1.03))
    ocean_blue = float(config.get("ocean_blue", 1.06))
    ocean_green = float(config.get("ocean_green", 1.01))

    red = np.power(red, 1.0 / gamma)
    green = np.power(green, 1.0 / gamma)
    blue = np.power(blue, 1.0 / gamma)

    red = np.clip(
        (red - 0.5) * contrast + 0.5,
        0.0,
        1.0,
    )
    green = (
        np.clip(
            (green - 0.5) * contrast + 0.5,
            0.0,
            1.0,
        )
        * ocean_green
    )
    blue = (
        np.clip(
            (blue - 0.5) * contrast + 0.5,
            0.0,
            1.0,
        )
        * ocean_blue
    )

    rgb = np.clip(
        np.dstack((red, green, blue)),
        0.0,
        1.0,
    )

    sharpen_sigma = float(config.get("sharpen_sigma", 0.8))
    sharpen_amount = float(config.get("sharpen_amount", 0.08))

    valid = np.isfinite(rgb).all(axis=-1)
    if sharpen_amount > 0:
        # Normalizar el filtro para que NoData no contamine los píxeles vecinos.
        weights = gaussian_filter(valid.astype(np.float32), sigma=sharpen_sigma)
        blur = gaussian_filter(np.where(valid[..., None], rgb, 0), sigma=sharpen_sigma)
        blur = np.divide(
            blur, weights[..., None], out=np.zeros_like(blur), where=weights[..., None] > 0
        )
        rgb = np.clip(
            rgb + (rgb - blur) * sharpen_amount,
            0.0,
            1.0,
        )

    rgb[~valid] = np.nan
    return rgb
