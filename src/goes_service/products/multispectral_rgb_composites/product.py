"""Render catalog RGB composites using calibrated ABI input."""

from datetime import timezone

import numpy as np
from pyorbital import astronomy

from goes_service.domain.exceptions import RecoverableProductError

from ..common.remap import read_projection, remap_brightness_temperature, remap_reflectance
from ..truecolor.product import TrueColorProduct
from .catalog import Recipe, RGB_RECIPES
from .legends import add_rgb_legend


def compose_rgb(bands: dict[int, np.ndarray], recipe: Recipe) -> np.ndarray:
    components = []
    for component in recipe.components:
        values = bands[component.band]
        if component.subtract is not None:
            values = values - bands[component.subtract]
        scaled = (values - component.low) / (component.high - component.low)
        normalized = np.clip(scaled, 0.0, 1.0) ** (1.0 / component.gamma)
        components.append(np.where(np.isfinite(values), normalized, np.nan))
    image = np.stack(components, axis=-1)
    image[~np.isfinite(image).all(axis=-1)] = 0.0
    return image


def _balance_overshooting_tops_colors(image: np.ndarray) -> None:
    """Recover shadow detail and soften blue in pink clouds for the DIRMA display."""
    red, green, blue = np.moveaxis(image, -1, 0)
    peak = image.max(axis=-1)
    shadow_weight = np.clip(1.0 - 2.0 * peak, 0.0, 1.0)
    pink_weight = np.maximum(red - green, 0.0)
    green += 0.48 * np.sqrt(green) * shadow_weight
    blue -= 0.35 * pink_weight * np.minimum(red, blue)


def _solar_zenith(domain, shape, observation_time):
    west, south, east, north = domain
    height, width = shape
    # Match the pixel centers of the geographic remap.
    longitude = west + (np.arange(width) + 0.5) * (east - west) / width
    latitude = north - (np.arange(height) + 0.5) * (north - south) / height
    instant = observation_time.astimezone(timezone.utc).replace(tzinfo=None)
    return astronomy.sun_zenith_angle(instant, longitude[None, :], latitude[:, None])


def _solar_path_factor(zenith: np.ndarray) -> np.ndarray:
    # Li and Shibata (2006), DOI 10.1175/JAS3682.1. Limit the gain near sunset.
    cosine = np.cos(np.deg2rad(np.minimum(zenith, 88.0)))
    gain = 24.35 / (2 * cosine + np.sqrt(498.5225 * cosine**2 + 1))
    twilight = np.clip((zenith - 88.0) / 7.0, 0.0, 1.0)
    return (gain * (1 - np.log2(1 + twilight))).astype(np.float32)


class CatalogRgbProduct(TrueColorProduct):
    """Use the existing geographic rendering and publication path."""

    def __init__(self, project_root, output_root, name):
        super().__init__(project_root, output_root)
        self.name = name
        self.recipe = RGB_RECIPES[name]
        self.title = self.recipe.title
        self.product_id = f"GOES_{name.upper()}"
        self.required_channels = self.recipe.channels
        self.reference_channel = self.required_channels[0]

    def _decorate(self, image, config):
        return add_rgb_legend(image, self.name)

    def _compose(self, files, domain, resolution, observation_time, projection, config):
        bands = {}
        for channel in self.required_channels:
            remap = remap_reflectance if channel <= 6 else remap_brightness_temperature
            navigation = projection if channel == self.reference_channel else read_projection(files[channel])
            bands[channel] = remap(files[channel], domain, resolution, navigation)

        if self.recipe.illumination == "any":
            image = compose_rgb(bands, self.recipe)
            if self.name == "overshooting_tops_rgb":
                # Apply the local display enhancement after the documented
                # composition. Raising the already enhanced green to 6.25
                # gives an effective exponent of 2.5 on its linear input.
                brightness = image.max(axis=-1, keepdims=True)
                image[..., 1] **= 6.25
                image *= brightness ** 0.45
                _balance_overshooting_tops_colors(image)
            return image

        zenith = _solar_zenith(domain, bands[self.reference_channel].shape, observation_time)
        day = zenith < 90.0
        visible = day if self.recipe.illumination == "day" else ~day
        if not np.any(visible):
            raise RecoverableProductError(f"{self.title}: iluminación incompatible en el dominio.")
        if self.recipe.correct_solar_path:
            correction = _solar_path_factor(zenith)
            for channel in self.required_channels:
                bands[channel] *= correction

        image = compose_rgb(bands, self.recipe)
        image[~visible] = 0.0
        return image
