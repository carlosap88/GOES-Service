"""Plot native NOAA DMW C14 observations as wind barbs, not a gridded forecast."""
from pathlib import Path
import numpy as np
from netCDF4 import Dataset
from PIL import Image
from matplotlib.figure import Figure
from matplotlib.backends.backend_agg import FigureCanvasAgg

from goes_service.core.atomic import update_latest_image
from goes_service.core.image_names import archived_filename
from goes_service.domain.models import ProductResult, RunStatus
from goes_service.domain.exceptions import RecoverableProductError
from goes_service.download.auxiliary import DMW_STREAM, level2_identity
from goes_service.products.common.boundaries import apply_boundaries
from goes_service.products.common.header import add_product_header
from goes_service.products.common.output_paths import latest_filename, product_directory
from goes_service.products.multispectral_rgb_composites.legends import add_rgb_legend
from goes_service.products.truecolor.product import _atomic_save, _domain, _domain_id
from .derived import platform_g19, good_quality_zero, _float

# NOAA STAR pressure grouping, expressed as pressure (not geometric heights).
LAYER_COLORS = ("#f34e57", "#38dff8", "#ffe357")


def wind_components(speed_ms, direction):
    """Meteorological direction FROM; convert m/s to knots."""
    knots = np.asarray(speed_ms) / 0.5144444444444445
    angle = np.deg2rad(direction)
    return -knots * np.sin(angle), -knots * np.cos(angle)


def read_dmw(path, domain):
    if not level2_identity(Path(path).name, DMW_STREAM):
        raise ValueError("DMW: se requiere archivo NOAA Full Disk C14")
    with Dataset(path) as ds:
        platform_g19(ds, path, DMW_STREAM)
        names = (
            "lat" if "lat" in ds.variables else "latitude",
            "lon" if "lon" in ds.variables else "longitude",
            "wind_speed", "wind_direction", "pressure",
        )
        if any(name not in ds.variables for name in (*names, "DQF")):
            raise ValueError("DMW: faltan geolocalización, viento, presión o DQF")
        vars = [ds.variables[name] for name in names]
        quality = ds.variables["DQF"]
        if (vars[0].ndim != 1 or any(v.shape != vars[0].shape for v in (*vars, quality))
                or not good_quality_zero(quality)):
            raise ValueError("DMW: estructura de vectores o DQF no verificada")
        unit_sets = (
            {"degrees_north", "degree_north", "degrees", "degree", "degrees_n"},
            {"degrees_east", "degree_east", "degrees", "degree", "degrees_e"},
            {"m s-1", "m/s", "m s^-1", "meters per second", "m s**-1"},
            {"degree", "degrees", "deg"},
            {"hpa", "hectopascals", "hectopascal", "mb", "mbar", "pa"},
        )
        units = [str(getattr(v, "units", "")).strip().lower() for v in vars]
        if any(unit not in allowed for unit, allowed in zip(units, unit_sets, strict=True)):
            raise ValueError(f"DMW: unidades inesperadas {units}")
        lat, lon, speed, direction, pressure = map(_float, vars)
        if units[-1] == "pa":
            pressure /= 100
        dqf = _float(quality)
    west, south, east, north = domain
    good = ((dqf == 0) & np.isfinite(lat) & np.isfinite(lon)
            & (lat >= south) & (lat <= north) & (lon >= west) & (lon <= east)
            & np.isfinite(speed) & (speed >= 0) & (speed <= 150)
            & np.isfinite(direction) & (direction >= 0) & (direction <= 360)
            & np.isfinite(pressure) & (pressure >= 50) & (pressure <= 1100))
    return tuple(v[good] for v in (lon, lat, speed, direction, pressure))


def declutter(lon, lat, domain, width, height, spacing=27):
    """Deterministic one observed vector per display cell, no averaging or interpolation."""
    west, south, east, north = domain
    col = np.floor((lon - west) / (east - west) * (width - 1) / spacing).astype(int)
    row = np.floor((north - lat) / (north - south) * (height - 1) / spacing).astype(int)
    _, first = np.unique(np.stack((row, col), axis=1), axis=0, return_index=True)
    return np.sort(first)


def render_dmw(vectors, domain, resolution):
    west, south, east, north = domain
    if not (-180 <= west < east <= 180 and -90 <= south < north <= 90
            and np.isfinite(resolution) and resolution > 0):
        raise ValueError("DMW: dominio o resolución no válidos")
    width = min(2800, max(640, int((east-west)*111.32/resolution)))
    height = max(20, round(width * (north-south)/(east-west)))
    if height > 4096 or width * height > 10_000_000:
        raise ValueError("DMW: dominio de visualización demasiado grande")
    lon, lat, speed, direction, pressure = vectors
    chosen = declutter(lon, lat, domain, width, height)
    lon, lat, speed, direction, pressure = [v[chosen] for v in vectors]
    u, v = wind_components(speed, direction)
    fig = Figure(figsize=(width / 100, height / 100), dpi=100, facecolor="#142330")
    canvas = FigureCanvasAgg(fig)
    axes = fig.add_axes((0, 0, 1, 1), facecolor="#142330")
    axes.set_xlim(west, east)
    axes.set_ylim(south, north)
    axes.set_axis_off()
    # Matplotlib uses screen-space barb orientation; vector components are
    # eastward/northward on this north-up geographic map.
    for mask, color in zip((pressure <= 400, (pressure > 400) & (pressure <= 700), pressure > 700),
                           LAYER_COLORS, strict=True):
        if mask.any():
            axes.barbs(lon[mask], lat[mask], u[mask], v[mask], color=color,
                       length=5.3, linewidth=0.8, pivot="middle",
                       barb_increments={"half": 5, "full": 10, "flag": 50})
    canvas.draw()
    image = Image.fromarray(np.asarray(canvas.buffer_rgba()).copy()).convert("RGB")
    fig.clear()
    return image, len(chosen)


class DmwProduct:
    required_channels = ()

    def __init__(self, project_root, output_root):
        self.project_root, self.output_root = project_root, output_root

    def process(self, scan, config, *, dry_run=False):
        files = scan.metadata.get("files", [])
        if scan.product != DMW_STREAM or scan.satellite != "G19" or len(files) != 1 or not scan.observed_at:
            raise ValueError("DMW: escaneo NOAA de GOES-19 C14 requerido")
        product = "GOES_DMW"
        if config.get("_label_layer"):
            product += "__" + config["_label_layer"]
        directory = product_directory(self.output_root, _domain_id(config), scan.satellite,
                                      product, str(config.get("_output_layout", "standard")))
        output = directory / archived_filename(scan.satellite, product, scan.observed_at, scan.scan_id)
        latest = directory / latest_filename(scan.satellite, product)
        write_latest = config.get("_write_latest", True)
        outputs = (output, latest) if write_latest else (output,)
        name = config.get("_product_name", "dmw")
        if dry_run:
            return ProductResult(name, scan.scan_id, RunStatus.SKIPPED, outputs, "dry-run DMW")
        domain = _domain(config)
        vectors = read_dmw(Path(files[0]), domain)
        if not len(vectors[0]):
            raise RecoverableProductError("DMW: dominio sin vectores válidos; no se publica un mapa vacío")
        image, plotted = render_dmw(vectors, domain, float(config.get("resolution", 10)))
        image = apply_boundaries(image, domain, self.project_root, config, include_colorbar=False)
        image = add_product_header(image, scan, "VIENTOS DERIVADOS | DMW C14 NOAA (kt)", scan.satellite)
        image = add_rgb_legend(image, "dmw")
        _atomic_save(output, image)
        if write_latest:
            update_latest_image(output, latest)
        return ProductResult(name, scan.scan_id, RunStatus.SUCCEEDED, outputs,
                             f"DMW C14 | vectores validos={len(vectors[0])} | dibujados={plotted}")
