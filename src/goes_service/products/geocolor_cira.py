"""Official CIRA SLIDER GeoColor imagery on the GOES-19 fixed grid."""

import logging
from datetime import timezone
from functools import lru_cache
from io import BytesIO
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import urlopen

import cartopy.crs as ccrs
import numpy as np
from PIL import Image

from goes_service.core.atomic import update_latest_image
from goes_service.core.image_names import archived_filename
from goes_service.domain.models import ProductResult, RunStatus

from .common.boundaries import apply_boundaries
from .common.remap import geographic_pixel_centers
from .common.header import add_product_header
from .common.labels import apply_native_labels
from .common.output_paths import latest_filename, product_directory
from .common.remap import AbiProjection

log = logging.getLogger(__name__)

# Navigation published by SLIDER for GOES-19 Full Disk.
_TILE = 678
_HEIGHT = 35786023.0
_OFFSET = 0.15186500549316406
_STEP_500M = 1.4e-5
_BASE = "https://slider.cira.colostate.edu/data/imagery"
_GLOBE = ccrs.Globe(semimajor_axis=6378137.0, semiminor_axis=6356752.31414)
_PROJECTION = ccrs.Geostationary(-75.0, _HEIGHT, globe=_GLOBE, sweep_axis="x")
_GEOGRAPHIC = ccrs.PlateCarree()


@lru_cache(maxsize=32)
def _tile(url: str) -> np.ndarray:
    for attempt, timeout in enumerate((12, 20, 30), start=1):
        try:
            with urlopen(url, timeout=timeout) as response:
                data = response.read(4 * 1024 * 1024 + 1)
            break
        except (TimeoutError, ConnectionError, URLError) as exc:
            if isinstance(exc, HTTPError) and exc.code not in {408, 429, 500, 502, 503, 504}:
                raise
            if attempt == 3:
                raise OSError(f"No se pudo descargar la tesela CIRA después de 3 intentos: {url}") from exc
            log.warning("Reintentando tesela CIRA (%d/3): %s | %s", attempt + 1, url, exc)
    if len(data) > 4 * 1024 * 1024:
        raise OSError("La tesela CIRA excede el tamaño esperado.")
    with Image.open(BytesIO(data)) as image:
        if image.size != (_TILE, _TILE):
            raise OSError(f"CIRA devolvió una tesela CIRA de tamaño inesperado: {image.size}.")
        return np.asarray(image.convert("RGB"))


def _sample_tiles(base: str, level: int, x: np.ndarray, y: np.ndarray) -> Image.Image:
    grid_size = _TILE * (2 ** level)
    valid = np.isfinite(x) & (x >= 0) & (x < grid_size) & np.isfinite(y) & (y >= 0) & (y < grid_size)
    result = np.zeros((*x.shape, 3), dtype=np.uint8)
    if not np.any(valid):
        raise ValueError("El dominio está fuera de la zona visible de GOES-19.")
    indices = np.flatnonzero(valid)
    col, row = x[valid].astype(int), y[valid].astype(int)
    tile_ids = (row // _TILE) * (2 ** level) + col // _TILE
    order = np.argsort(tile_ids, kind="stable")
    ordered_ids = tile_ids[order]
    cuts = np.flatnonzero(np.diff(ordered_ids)) + 1
    pixels = result.reshape(-1, 3)
    for group in np.split(order, cuts):
        tile_row, tile_col = divmod(int(tile_ids[group[0]]), 2 ** level)
        url = f"{base}/{level:02d}/{tile_row:03d}_{tile_col:03d}.png"
        pixels[indices[group]] = _tile(url)[row[group] % _TILE, col[group] % _TILE]
    return Image.fromarray(result)


class GeoColorCiraProduct:
    name = "geocolor_cira"

    def __init__(self, project_root: Path, output_root: Path, definition=None) -> None:
        self.project_root = project_root
        self.output_root = output_root
        self.definition = definition
        self.required_channels = ()
        if definition is not None:
            self.name = definition.product_id.removeprefix("GOES_").lower()

    def process(self, scan, config, *, dry_run=False):
        observation = scan.observed_at
        if observation is None or scan.satellite.upper() not in {"G19", "GOES19", "GOES-19"}:
            raise ValueError("GeoColor CIRA requiere una observación identificada de GOES-19.")
        utc = observation.astimezone(timezone.utc)
        definition = self.definition
        if definition is not None and scan.product != definition.stream:
            raise ValueError("Observacion CIRA no corresponde al producto solicitado")
        domain = config["_domain"]
        layer = config.get("_label_layer")
        product_id = definition.output_id if definition else "GOES_GEOCOLOR_CIRA"
        product = f"{product_id}__{layer}" if layer else product_id
        directory = product_directory(
            self.output_root, str(domain["id"]).upper(), "G19", product,
            str(config.get("_output_layout", "standard")),
        )
        output = directory / archived_filename("G19", product, utc, scan.scan_id)
        latest = directory / latest_filename("G19", product)
        write_latest = config.get("_write_latest", True)
        outputs = (output, latest) if write_latest else (output,)
        run_name = config.get("_product_name", self.name)
        if dry_run:
            return ProductResult(run_name, scan.scan_id, RunStatus.SKIPPED, outputs, "dry-run: CIRA SLIDER")

        slug = definition.slug if definition else "geocolor"
        base = f"{_BASE}/{utc:%Y/%m/%d}/goes-19---full_disk/{slug}/{utc:%Y%m%d%H%M%S}"
        def sample(level, x, y):
            # Other SLIDER products may have fewer zoom levels than GeoColor.
            while True:
                try:
                    return _sample_tiles(base, level, x, y)
                except HTTPError as exc:
                    if definition is None or exc.code != 404 or level == 0:
                        raise
                    level -= 1
                    x, y = x / 2, y / 2
        if str(domain.get("projection", "")).upper() == "ABI":
            level = 2
            size = _TILE * 2 ** level
            x, y = np.meshgrid(np.arange(size), np.arange(size))
            image = sample(level, x, y)
            if config.get("_labels_file"):
                extent = _HEIGHT * _OFFSET
                nav = AbiProjection("G19", -75.0, 6378137.0, 6356752.31414, _HEIGHT,
                                    -extent, -extent, extent, extent)
                image = apply_native_labels(image, nav, Path(config["_labels_file"]))
        else:
            extent = [float(domain[key]) for key in ("left", "bottom", "right", "top")]
            west, south, east, north = extent
            resolution = float(config.get("resolution", 2.0))
            if not np.isfinite(resolution) or resolution <= 0 or not (-180 <= west < east <= 180 and -90 <= south < north <= 90):
                raise ValueError("Dominio o resolucion CIRA invalidos")
            resolution = max(1.0, resolution)
            width = max(2, min(3000, round((east - west) * 111.32 / resolution)))
            height = max(2, min(3000, round((north - south) * 111.32 / resolution)))
            level = 4 if resolution < 2 else 3 if resolution < 4 else 2
            step = _STEP_500M * 2 ** (5 - level)
            if definition is not None:
                longitude, latitude = geographic_pixel_centers(extent, (height, width))
                lon, lat = np.meshgrid(longitude, latitude)
            else:
                lon, lat = np.meshgrid(np.linspace(west, east, width), np.linspace(north, south, height))
            mapped = _PROJECTION.transform_points(_GEOGRAPHIC, lon, lat)
            x = (mapped[..., 0] / _HEIGHT + _OFFSET) / step
            y = (_OFFSET - mapped[..., 1] / _HEIGHT) / step
            image = sample(level, x, y)
            image = apply_boundaries(image, extent, self.project_root, config, include_colorbar=False)

        title = f"{definition.title} (CIRA/NOAA)" if definition else "GEOCOLOR (CIRA/NOAA)"
        image = add_product_header(image, scan, title.upper(), "G19")
        output.parent.mkdir(parents=True, exist_ok=True)
        temporary = output.with_suffix(".png.part")
        try:
            image.save(temporary, format="PNG", optimize=True, dpi=(300, 300))
            temporary.replace(output)
        finally:
            temporary.unlink(missing_ok=True)
        if write_latest:
            update_latest_image(output, latest)
        return ProductResult(run_name, scan.scan_id, RunStatus.SUCCEEDED, outputs, f"{title}: imagen fuente SLIDER")
