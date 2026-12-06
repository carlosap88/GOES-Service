"""DIRMA day/night composite from ABI radiances and a static VIIRS background."""

from datetime import timezone
from functools import lru_cache
from pathlib import Path
from shutil import copyfileobj
from urllib.request import urlopen

import numpy as np
from cartopy.io import shapereader
from PIL import Image
from pyorbital import astronomy
from shapely import contains_xy, prepare, union_all

from .common.remap import read_projection, remap_brightness_temperature
from .truecolor.product import TrueColorProduct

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
    # Retain visible color closer to sunset and blend smoothly into the IR composite.
    transition = np.clip((cosine - 0.04) / 0.24, 0.0, 1.0)
    return transition * transition * (3.0 - 2.0 * transition)


def _enhance_day_rgb(rgb: np.ndarray) -> np.ndarray:
    # Lift midtones without moving black and white, then boost chroma around luminance.
    rgb = np.clip(rgb, 0.0, 1.0)
    rgb += 0.28 * rgb * (1.0 - rgb)
    coefficients = np.array((0.2126, 0.7152, 0.0722), dtype=rgb.dtype)
    luminance = (rgb @ coefficients)[..., None]
    return np.clip(luminance + 1.25 * (rgb - luminance), 0.0, 1.0)


def _night_rgb(b07, b13, latitude, land, lights):
    # GeoColor V2.0: temperature-dependent high clouds and separate land/water fog scaling.
    high_min = 200.0 + np.clip((np.abs(latitude) - 30) / 30, 0, 1) * 20.0
    high = np.clip((280 - b13) / (280 - high_min), 0, 1)[..., None]
    difference = np.where((b13 < 230) | ~np.isfinite(b07), 0.0, b13 - b07)
    low_min = np.where(land, 1.0, 0.0)
    low_max = np.where(land, 4.5, 4.0)
    low = np.clip((difference - low_min) / (low_max - low_min), 0, 1)[..., None]
    light_blue = np.array((0.55, 0.75, 0.98), dtype=np.float32)
    return high + (1 - high) * (low * light_blue + (1 - low) * lights)


class RgbDayNightProduct(TrueColorProduct):
    name = "rgb_day_night"
    product_id = "GOES_RGB_DIA_NOCHE_DIRMA"
    title = "RGB DIA/NOCHE | VIIRS NASA"
    required_channels = (1, 2, 3, 7, 13)

    def _compose(self, files, domain, resolution, observation_time, projection, config):
        b13 = remap_brightness_temperature(files[13], domain, resolution, read_projection(files[13]))
        west, south, east, north = domain
        lon, lat = np.meshgrid(np.linspace(west, east, b13.shape[1]), np.linspace(north, south, b13.shape[0]))
        instant = observation_time.astimezone(timezone.utc).replace(tzinfo=None)
        cosine = np.cos(np.deg2rad(astronomy.sun_zenith_angle(instant, lon, lat)))
        day_weight = _day_weight(cosine)[..., None]
        if np.all(day_weight == 1):
            day = super()._compose(files, domain, resolution, instant, projection, config)
            return _enhance_day_rgb(day)

        b07 = remap_brightness_temperature(files[7], domain, resolution, read_projection(files[7]))
        land = contains_xy(_land_geometry(), lon, lat)
        path = Path(config.get("black_marble_path", "data/cache/BlackMarble_2016_3km_geo.tif"))
        if not path.is_absolute():
            path = self.project_root / path
        lights = _background(path, domain, b13.shape)
        night = _night_rgb(b07, b13, lat, land, lights)
        if np.all(day_weight == 0):
            return night
        day = super()._compose(files, domain, resolution, instant, projection, config)
        return day_weight * np.nan_to_num(_enhance_day_rgb(day)) + (1 - day_weight) * np.nan_to_num(night)
