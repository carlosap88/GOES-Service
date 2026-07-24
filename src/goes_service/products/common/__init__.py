"""Componentes científicos compartidos entre productos GOES."""

from .remap import (
    AbiProjection,
    read_projection,
    remap_band,
    remap_brightness_temperature,
    remap_reflectance,
    remap_variable,
)

__all__ = [
    "AbiProjection",
    "read_projection",
    "remap_band",
    "remap_brightness_temperature",
    "remap_reflectance",
    "remap_variable",
]
