"""DIRMA day/night composite from ABI radiances and a static VIIRS background."""

from datetime import timezone
import logging
from functools import lru_cache
from pathlib import Path
from shutil import copyfileobj
from urllib.request import urlopen

import numpy as np
from cartopy.io import shapereader
from PIL import Image
from pyorbital import astronomy
from shapely import contains_xy, prepare, union_all

from .common.remap import (
    geographic_pixel_centers,
    read_projection,
    remap_brightness_temperature,
    remap_reflectance,
)
from .truecolor.processor import compose_truecolor
from .truecolor.product import TrueColorProduct

log = logging.getLogger(__name__)

_BLACK_MARBLE = (
    "https://assets.science.nasa.gov/content/dam/science/esd/eo/images/imagerecords/"
    "144000/144898/BlackMarble_2016_3km_geo.tif"
)


@lru_cache(maxsize=1)
def _land_geometry():
    path = shapereader.natural_earth(resolution="50m", category="physical", name="land")
    land = union_all(list(shapereader.Reader(path).geometries()))
    prepare(land)
    return land


def _background(path: Path, domain: list[float], shape: tuple[int, int]) -> np.ndarray:
    """Read a regional crop from NASA's global EPSG:4326 Black Marble GeoTIFF."""
    if not path.is_file():
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(".tif.part")
        try:
            with urlopen(_BLACK_MARBLE, timeout=45) as response, temporary.open("wb") as output:
                copyfileobj(response, output)
            with Image.open(temporary) as image:
                if image.size != (13500, 6750):
                    raise ValueError("Dimensiones inesperadas del GeoTIFF Black Marble de NASA.")
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)
    with Image.open(path) as image:
        if image.size != (13500, 6750):
            raise ValueError("El fondo debe ser el GeoTIFF global Black Marble 2016 de 3 km.")
        west, south, east, north = domain
        left, right = ((longitude + 180) / 360 * image.width for longitude in (west, east))
        top, bottom = ((90 - latitude) / 180 * image.height for latitude in (north, south))
        cropped = image.transform(
            (shape[1], shape[0]), Image.Transform.EXTENT, (left, top, right, bottom),
            Image.Resampling.BILINEAR,
        )
        return np.asarray(cropped.convert("RGB"), dtype=np.float32) / 255.0


def _day_weight(cosine: np.ndarray) -> np.ndarray:
    """Transición DIRMA de 80 a 88 grados SZA, ponderada por coseno solar."""
    start, end = np.cos(np.deg2rad([88.0, 80.0]))
    transition = np.clip((cosine - start) / (end - start), 0.0, 1.0)
    return (transition * transition * (3.0 - 2.0 * transition)).astype(np.float32)


def _night_surface(land: np.ndarray, lights: np.ndarray) -> np.ndarray:
    # Fondo estático, no representa luces observadas en el escaneo ABI.
    # No colorear datos meteorológicos inexistentes: este fondo solo se ve
    # cuando la capa de nubes C13 es válida.
    terrain = np.where(
        land[..., None], np.array((0.06, 0.03, 0.13), dtype=np.float32),
        np.array((0.015, 0.02, 0.035), dtype=np.float32),
    )
    lights = np.clip(np.where(np.isfinite(lights), lights, 0.0), 0, 1)
    fraction = np.clip(lights.max(axis=-1, keepdims=True) / 0.08, 0, 1)
    return terrain * (1.0 - fraction) + lights * fraction


def _night_rgb(b07, b13, latitude, land, lights, *, fog_weight=1.0):
    # Miller et al. (2020), ec. 9 y 12. C13 define la cobertura térmica;
    # C07 no válido desactiva solo el realce de nubes bajas.
    high_min = 200.0 + np.clip((np.abs(latitude) - 30) / 30, 0, 1) * 20.0
    high = np.clip((280 - b13) / (280 - high_min), 0, 1)[..., None]
    difference = np.where(
        (b13 < 230) | ~np.isfinite(b07) | ~np.isfinite(b13), 0.0, b13 - b07,
    )
    low_min = np.where(land, 1.0, 0.0)
    low_max = np.where(land, 4.5, 4.0)
    low = np.clip((difference - low_min) / (low_max - low_min), 0, 1)
    low = (low * np.clip(fog_weight, 0.0, 1.0))[..., None]
    light_blue = np.array((0.55, 0.75, 0.98), dtype=np.float32)
    surface = _night_surface(land, lights)
    rgb = high + (1 - high) * (low * light_blue + (1 - low) * surface)
    rgb[~np.isfinite(b13)] = np.nan
    return rgb.astype(np.float32, copy=False)


def _ir_gray(temperature: np.ndarray) -> np.ndarray:
    """Respaldo térmico monocanal (variación observada, no color inventado)."""
    intensity = 0.12 + 0.88 * np.clip((320.0 - temperature) / 120.0, 0.0, 1.0)
    return np.repeat(intensity[..., None], 3, axis=-1).astype(np.float32)


def _blend_observed(day, night, weight, thermal, *, secondary=None):
    """Mezcla solo capas válidas; no transforma NoData a reflectancia cero."""
    output = np.full((*thermal.shape, 3), np.nan, dtype=np.float32)
    if day is not None:
        day_valid = (weight > 0) & np.isfinite(day).all(axis=-1)
        output[day_valid] = day[day_valid]
    else:
        day_valid = np.zeros(thermal.shape, dtype=bool)
    if night is not None:
        night_valid = (weight < 1) & np.isfinite(night).all(axis=-1)
        only_night = night_valid & ~day_valid
        output[only_night] = night[only_night]
        both = night_valid & day_valid
        w = weight[both, None]
        output[both] = w * day[both] + (1 - w) * night[both] if day is not None else night[both]
    missing = ~np.isfinite(output).all(axis=-1)
    rescue = missing & np.isfinite(thermal)
    output[rescue] = _ir_gray(thermal[rescue])
    if secondary is not None:
        rescue = ~np.isfinite(output).all(axis=-1) & np.isfinite(secondary)
        output[rescue] = _ir_gray(secondary[rescue])
    return output


class RgbDayNightProduct(TrueColorProduct):
    name = "rgb_day_night"
    product_id = "GOES_RGB_DIA_NOCHE_DIRMA"
    title = "RGB DIA/NOCHE DIRMA | MAGENTA S/D"
    required_channels = (1, 2, 3, 7, 13)
    nodata_color = (160, 0, 160)

    def _compose(self, files, domain, resolution, observation_time, projection, config):
        b13 = remap_brightness_temperature(files[13], domain, resolution, read_projection(files[13]))
        lons, lats = np.meshgrid(*geographic_pixel_centers(domain, b13.shape))
        instant = observation_time.replace(tzinfo=observation_time.tzinfo or timezone.utc)
        instant = instant.astimezone(timezone.utc).replace(tzinfo=None)
        sza = astronomy.sun_zenith_angle(instant, lons, lats)
        weight = _day_weight(np.cos(np.deg2rad(sza)))
        day = night = secondary = visible = None
        if np.any(weight > 0):
            visible = tuple(remap_reflectance(files[c], domain, resolution, projection) for c in (1, 2, 3))
            day = compose_truecolor(
                *visible,
                domain, instant, projection, config,
                brightness_temperature=b13, geocolor=True,
            )
        if np.any(weight < 1):
            b07 = remap_brightness_temperature(files[7], domain, resolution, read_projection(files[7]))
            try:
                land = contains_xy(_land_geometry(), lons, lats)
            except (OSError, ValueError):
                log.warning("Máscara tierra/mar no disponible; usando umbral terrestre conservador.", exc_info=True)
                land = np.ones(b13.shape, dtype=bool)
            path = Path(config.get("black_marble_path", "data/cache/BlackMarble_2016_3km_geo.tif"))
            if not path.is_absolute():
                path = self.project_root / path
            try:
                lights = _background(path, domain, b13.shape)
            except (OSError, ValueError, Image.DecompressionBombError):
                log.warning("Black Marble no disponible; se conservan las capas ABI sin luces.", exc_info=True)
                lights = np.zeros((*b13.shape, 3), dtype=np.float32)
            # C07 también recibe radiación solar; reducir el realce de niebla
            # cerca del terminador y activarlo plenamente en oscuridad.
            fog_weight = np.clip((sza - 90.0) / 4.0, 0.0, 1.0)
            night = _night_rgb(b07, b13, lats, land, lights, fog_weight=fog_weight)
            secondary = np.where(sza >= 94.0, b07, np.nan)
        result = _blend_observed(day, night, weight, b13, secondary=secondary)
        # Si también falta el respaldo IR pero hay reflectancia medida, C02 o C01
        # permiten mostrar una imagen monocanal; nunca simular valores RGB.
        if visible is not None:
            for band in (visible[1], visible[0]):
                rescue = (weight > 0) & ~np.isfinite(result).all(axis=-1) & np.isfinite(band)
                cosine = np.clip(np.cos(np.deg2rad(sza[rescue])), 0.10, 1.0)
                gray = 0.025 + 0.975 * np.sqrt(np.clip(band[rescue] / cosine, 0, 1))
                result[rescue] = gray[:, None]
        # Los NaN sin respaldo se conservarán y se renderizarán como S/D en magenta.
        total = weight.size
        missing = int(np.count_nonzero(~np.isfinite(result).all(axis=-1)))
        day_missing = 0 if day is None else int(np.count_nonzero(
            (weight > 0) & ~np.isfinite(day).all(axis=-1)
        ))
        log.info(
            "RGB DIA/NOCHE DIRMA | VIS inválidos=%d | sin datos=%d/%d | SZA 80–88",
            day_missing, missing, total,
        )
        return result
