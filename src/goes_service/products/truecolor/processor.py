from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Mapping

import numpy as np
from netCDF4 import Dataset
from pyorbital import astronomy
from pyorbital.astronomy import get_alt_az
from pyorbital.orbital import get_observer_look
from pyspectral.rayleigh import Rayleigh
from scipy.ndimage import gaussian_filter


@dataclass(frozen=True)
class AbiProjection:
    satellite: str
    longitude: float
    semi_major_axis: float
    semi_minor_axis: float
    perspective_height: float
    x1: float
    y1: float
    x2: float
    y2: float


def read_projection(path: Path) -> AbiProjection:
    with Dataset(path) as dataset:
        projection = dataset.variables["goes_imager_projection"]
        height = float(projection.perspective_point_height)
        return AbiProjection(
            satellite=str(getattr(dataset, "platform_ID", "GOES-19")),
            longitude=float(projection.longitude_of_projection_origin),
            semi_major_axis=float(projection.semi_major_axis),
            semi_minor_axis=float(projection.semi_minor_axis),
            perspective_height=height,
            x1=float(dataset.variables["x_image_bounds"][0] * height),
            x2=float(dataset.variables["x_image_bounds"][1] * height),
            y1=float(dataset.variables["y_image_bounds"][1] * height),
            y2=float(dataset.variables["y_image_bounds"][0] * height),
        )


def remap_band(path: Path, domain: list[float], resolution: float, projection: AbiProjection) -> np.ndarray:
    try:
        from remap import remap
    except ImportError as exc:
        raise RuntimeError(
            "No se encontró el módulo operacional 'remap'. Ejecute scripts/import_legacy_assets.sh "
            "o añada el módulo al entorno de GOES Service."
        ) from exc

    grid = remap(
        str(path),
        "CMI",
        domain,
        resolution,
        projection.perspective_height,
        projection.semi_major_axis,
        projection.semi_minor_axis,
        projection.longitude,
        projection.x1,
        projection.y1,
        projection.x2,
        projection.y2,
    )
    return np.asarray(grid.ReadAsArray(), dtype=np.float32)


def compose_truecolor(
    ch01: np.ndarray,
    ch02: np.ndarray,
    ch03: np.ndarray,
    domain: list[float],
    observation_time: datetime,
    projection: AbiProjection,
    config: Mapping[str, Any],
) -> np.ndarray:
    lat = np.linspace(domain[3], domain[1], ch01.shape[0])
    lon = np.linspace(domain[0], domain[2], ch01.shape[1])
    lons, lats = np.meshgrid(lon, lat)
    utc_time = observation_time.replace(tzinfo=None)

    sun_zenith = astronomy.sun_zenith_angle(utc_time, lons, lats)
    minimum_cosine = float(config.get("minimum_solar_cosine", 0.10))
    cosine = np.clip(np.cos(np.deg2rad(sun_zenith)), minimum_cosine, 1.0)

    blue = np.clip(ch01 / cosine, 0.0, 1.0)
    red = np.clip(ch02 / cosine, 0.0, 1.0)
    veggie = np.clip(ch03 / cosine, 0.0, 1.0)

    if bool(config.get("rayleigh_correction", True)):
        goes_number = projection.satellite.replace("GOES-", "").replace("G", "")
        _, sun_azimuth = get_alt_az(utc_time, lons, lats)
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
        azimuth_difference = np.minimum(azimuth_difference, 360.0 - azimuth_difference)
        satellite_zenith = 90.0 - satellite_elevation
        corrector = Rayleigh(
            f"GOES-{goes_number}",
            "abi",
            atmosphere="us-standard",
            aerosol_type="rayleigh_only",
        )
        red_reference = red * 100.0
        blue -= corrector.get_reflectance(
            sun_zenith, satellite_zenith, azimuth_difference, "C01", redband=red_reference
        ) / 100.0
        red -= corrector.get_reflectance(
            sun_zenith, satellite_zenith, azimuth_difference, "C02", redband=red_reference
        ) / 100.0
        blue = np.clip(blue, 0.0, 1.0)
        red = np.clip(red, 0.0, 1.0)

    green = np.clip(((blue + red) / 2.0) * 0.93 + veggie * 0.07, 0.0, 1.0)
    gamma = float(config.get("gamma", 2.0))
    contrast = float(config.get("contrast", 1.03))
    ocean_blue = float(config.get("ocean_blue", 1.06))
    ocean_green = float(config.get("ocean_green", 1.01))

    red = np.power(red, 1.0 / gamma)
    green = np.power(green, 1.0 / gamma)
    blue = np.power(blue, 1.0 / gamma)

    red = np.clip((red - 0.5) * contrast + 0.5, 0.0, 1.0)
    green = np.clip((green - 0.5) * contrast + 0.5, 0.0, 1.0) * ocean_green
    blue = np.clip((blue - 0.5) * contrast + 0.5, 0.0, 1.0) * ocean_blue

    rgb = np.clip(np.dstack((red, green, blue)), 0.0, 1.0)
    sharpen_sigma = float(config.get("sharpen_sigma", 0.8))
    sharpen_amount = float(config.get("sharpen_amount", 0.08))
    if sharpen_amount > 0:
        blur = gaussian_filter(rgb, sigma=sharpen_sigma)
        rgb = np.clip(rgb + (rgb - blur) * sharpen_amount, 0.0, 1.0)
    return rgb
