from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime, timezone
import re
from typing import Any

import numpy as np
from pyorbital import astronomy
from pyorbital.astronomy import get_alt_az
from pyorbital.orbital import get_observer_look
from pyspectral.rayleigh import Rayleigh
from scipy.ndimage import gaussian_filter

from goes_service.products.common.remap import AbiProjection as AbiProjection
from goes_service.products.common.remap import geographic_pixel_centers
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


def _thermal_rayleigh_factor(temperature: np.ndarray) -> np.ndarray:
    """Fracción de dispersión restante según Miller et al. (2020), sección 5a."""
    temperature = np.asarray(temperature, dtype=np.float32)
    factor = 1.0 - 0.70 * np.clip((283.0 - temperature) / 50.0, 0.0, 1.0)
    return np.where(np.isfinite(temperature), factor, 1.0)


def _log_display(reflectance: np.ndarray) -> np.ndarray:
    """Escala visual logarítmica SHAC aproximada: 0.025–1.20."""
    low, high = np.log10(0.025), np.log10(1.20)
    scaled = (np.log10(np.clip(reflectance, 0.025, 1.20)) - low) / (high - low)
    # Pequeño nivel de negro visual DIRMA; no altera la máscara de calidad.
    return 0.025 + 0.975 * np.clip(scaled, 0.0, 1.0)


def _rayleigh(
    blue, red, sun_zenith, lons, lats, utc_time, projection,
    brightness_temperature,
):
    match = re.fullmatch(r"(?:GOES[-_ ]?|G)(\d{2})", projection.satellite.strip(), re.I)
    if not match:
        raise ValueError(f"Plataforma ABI no reconocida para Rayleigh: {projection.satellite!r}")
    _, sun_azimuth = get_alt_az(utc_time, lons, lats)
    # pyorbital usa altitudes en km; los metadatos ABI están en metros.
    satellite_azimuth, satellite_elevation = get_observer_look(
        projection.longitude, 0.0, projection.perspective_height / 1000.0,
        utc_time, lons, lats, 0.0,
    )
    sat_zenith = 90.0 - satellite_elevation
    azimuth_difference = np.abs(np.rad2deg(sun_azimuth) % 360.0 - satellite_azimuth % 360.0)
    azimuth_difference = np.minimum(azimuth_difference, 360.0 - azimuth_difference)
    valid = (
        np.isfinite(blue) & np.isfinite(red)
        & np.isfinite(sun_zenith) & np.isfinite(sat_zenith)
        & np.isfinite(azimuth_difference) & (sun_zenith < 90) & (sat_zenith < 90)
    )
    if not valid.any():
        return blue, red
    corrector = Rayleigh(
        f"GOES-{match[1]}", "abi", atmosphere="us-standard", aerosol_type="rayleigh_only",
    )
    red_reference = np.clip(red[valid] * 100.0, 0.0, 100.0).astype(np.float32)
    factor = np.ones_like(red_reference)
    if brightness_temperature is not None:
        thermal = np.asarray(brightness_temperature, dtype=np.float32)[valid]
        factor = _thermal_rayleigh_factor(thermal)
        # Con BT válida se emplea la reducción física de Miller, sin aplicar
        # además la relajación empírica por reflectancia roja de Pyspectral.
        red_reference = np.where(np.isfinite(thermal), 0.0, red_reference)
    for data, channel in ((blue, "C01"), (red, "C02")):
        correction = corrector.get_reflectance(
            sun_zenith[valid].astype(np.float32), sat_zenith[valid].astype(np.float32),
            azimuth_difference[valid].astype(np.float32), channel, redband=red_reference,
        ) / 100.0
        # Si el LUT no puede evaluar un píxel, no destruir su reflectancia medida.
        correction = np.where(np.isfinite(correction), correction, 0.0)
        data[valid] = np.maximum(data[valid] - factor * correction, 0.0)
    return blue, red


def compose_truecolor(
    ch01: np.ndarray,
    ch02: np.ndarray,
    ch03: np.ndarray,
    domain: list[float],
    observation_time: datetime,
    projection: AbiProjection,
    config: Mapping[str, Any],
    *,
    brightness_temperature: np.ndarray | None = None,
    geocolor: bool = False,
) -> np.ndarray:
    """TrueColor ABI; opcionalmente realce logarítmico y BT C13 para DIRMA."""
    ch01, ch02, ch03 = (np.asarray(ch, dtype=np.float32) for ch in (ch01, ch02, ch03))
    if ch01.ndim != 2 or not (ch01.shape == ch02.shape == ch03.shape):
        raise ValueError("Las tres bandas visibles requieren la misma grilla geográfica")
    if brightness_temperature is not None and brightness_temperature.shape != ch01.shape:
        raise ValueError("C13 y bandas visibles requieren la misma grilla")
    lon, lat = geographic_pixel_centers(domain, ch01.shape)
    lons, lats = np.meshgrid(lon, lat)
    utc_time = observation_time.replace(tzinfo=observation_time.tzinfo or timezone.utc)
    utc_time = utc_time.astimezone(timezone.utc).replace(tzinfo=None)
    sun_zenith = astronomy.sun_zenith_angle(utc_time, lons, lats)
    minimum_cosine = float(config.get("minimum_solar_cosine", 0.10))
    if not np.isfinite(minimum_cosine) or not 0 < minimum_cosine <= 1:
        raise ValueError("minimum_solar_cosine debe estar en (0, 1]")
    cosine = np.clip(np.cos(np.deg2rad(sun_zenith)), minimum_cosine, 1.0).astype(np.float32)
    limit = 1.20 if geocolor else 1.0
    blue = np.clip(ch01 / cosine, 0.0, limit)
    red = np.clip(ch02 / cosine, 0.0, limit)
    veggie = np.clip(ch03 / cosine, 0.0, limit)
    valid_input = np.isfinite(ch01) & np.isfinite(ch02) & np.isfinite(ch03)
    if geocolor:
        valid_input &= np.isfinite(sun_zenith) & (sun_zenith < 90.0)

    if bool(config.get("rayleigh_correction", True)):
        blue, red = _rayleigh(
            blue, red, sun_zenith, lons, lats, utc_time, projection, brightness_temperature,
        )
    # Aproximación híbrida (7% NIR); no equivale al LUT verde AHI de CIRA.
    green = np.clip((blue + red) * 0.465 + veggie * 0.07, 0.0, limit)
    rgb = np.stack((red, green, blue), axis=-1)
    if geocolor:
        rgb = _log_display(rgb)
    else:
        gamma = float(config.get("gamma", 2.0))
        contrast = float(config.get("contrast", 1.03))
        if not np.isfinite(gamma) or gamma <= 0 or not np.isfinite(contrast) or contrast < 0:
            raise ValueError("Gamma o contraste TrueColor inválidos")
        rgb = np.clip((np.power(rgb, 1.0 / gamma) - 0.5) * contrast + 0.5, 0.0, 1.0)
        rgb *= np.array((1.0, float(config.get("ocean_green", 1.01)),
                         float(config.get("ocean_blue", 1.06))), dtype=np.float32)
    rgb = np.clip(rgb, 0.0, 1.0)
    valid = valid_input & np.isfinite(rgb).all(axis=-1)
    sigma = float(config.get("sharpen_sigma", 0.8))
    amount = float(config.get("sharpen_amount", 0.08))
    if not np.isfinite(sigma) or sigma < 0 or not np.isfinite(amount) or amount < 0:
        raise ValueError("Parámetros de nitidez inválidos")
    if amount > 0 and sigma > 0:
        weights = gaussian_filter(valid.astype(np.float32), sigma=sigma)
        # Filtrar solo las dimensiones espaciales; nunca mezclar R, G y B.
        blur = gaussian_filter(np.where(valid[..., None], rgb, 0), sigma=(sigma, sigma, 0))
        blur = np.divide(
            blur, weights[..., None], out=np.zeros_like(blur), where=weights[..., None] > 0,
        )
        rgb = np.clip(rgb + (rgb - blur) * amount, 0.0, 1.0)
    rgb[~valid] = np.nan
    return rgb.astype(np.float32, copy=False)
