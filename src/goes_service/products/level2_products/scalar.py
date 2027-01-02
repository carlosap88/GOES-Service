"""NOAA native cloud top geopotential height and total precipitable water."""

from collections.abc import Mapping
from pathlib import Path

import numpy as np
from matplotlib import colormaps, get_data_path
from netCDF4 import Dataset
from PIL import Image, ImageDraw, ImageFont

from goes_service.core.atomic import update_latest_image
from goes_service.core.image_names import archived_filename
from goes_service.domain.models import ProductResult, RunStatus
from goes_service.domain.exceptions import RecoverableProductError
from goes_service.download.auxiliary import SCALAR_LEVEL2_STREAMS
from goes_service.products.common.boundaries import apply_boundaries
from goes_service.products.common.header import add_product_header
from goes_service.products.common.labels import apply_native_labels
from goes_service.products.common.output_paths import latest_filename, product_directory
from goes_service.products.common.remap import read_projection, remap_variable, scalar_quality_name
from goes_service.products.truecolor.product import _atomic_save, _domain, _domain_id
from .derived import read_fls, read_fed, read_lwp

# Display ranges are DIRMA choices, not NOAA product thresholds.
CONFIG = {
    "cloud_top_height": (
        "HT",
        "m",
        "ALTURA GEOPOTENCIAL TOPE NUBOSO | NOAA ACHA",
        "turbo",
        1 / 0.3048,
        "ft",
        60000,
    ),
    "tpw": ("TPW", "mm", "AGUA PRECIPITABLE TOTAL | NOAA TPW", "viridis", 1, "mm", 100),
    "fog_low_stratus": ("IFR_Fog_Prob", "%", "NIEBLA Y ESTRATOS BAJOS | PROB. IFR NOAA",
                       "viridis", 1, "%", 100),
    "glm_fed": ("flash_extent_density", "count", "DENSIDAD DE EXTENSION DE DESTELLOS | FED 1 MIN CSPP",
                "inferno", 1, "destellos/pixel/min", 64),
    "cloud_lwp": ("LWP", "g/m2", "AGUA LIQUIDA DE NUBE | LWP EST. DIRMA (DIURNO)",
                  "turbo", 1, "g/m²", 1000),
}
NODATA = (60, 60, 60)
HEIGHT_LEVELS = np.array([*range(10, 411, 10), *range(430, 591, 20), 600])
HEIGHT_COLORS = np.vstack([colormaps[c](np.linspace(0.2, 0.9, n), bytes=True)[:, :3]
                           for c, n in (("Greens", 10), ("Oranges", 15), ("Blues", 26))])


def height_colors(feet):
    indices = np.clip(np.searchsorted(HEIGHT_LEVELS * 100, feet, side="left"), 0, len(HEIGHT_LEVELS)-1)
    return HEIGHT_COLORS[indices]



def read_scalar(source, name, domain, resolution):
    if name == "fog_low_stratus":
        return read_fls(source, domain, resolution)
    if name == "glm_fed":
        return read_fed(source, domain, resolution)
    variable, unit, *_ = CONFIG[name]
    with Dataset(source, "r") as dataset:
        quality_name = scalar_quality_name(dataset, variable)
        if variable not in dataset.variables or quality_name not in dataset.variables:
            raise ValueError(f"{name}: faltan {variable} o {quality_name}")
        data = dataset.variables[variable]
        if data.dimensions != ("y", "x"):
            raise ValueError(f"{name}: grilla ABI y/x inesperada")
        if str(getattr(data, "units", "")).strip() != unit:
            raise ValueError(f"{name}: unidades inesperadas {getattr(data, 'units', None)!r}")
        if str(getattr(dataset, "platform_ID", "")).upper() not in {"G19", "GOES-19", "GOES19"}:
            raise ValueError(f"{name}: plataforma incorrecta o ausente")
        quality = dataset.variables[quality_name]
        if quality.dimensions != data.dimensions or quality.shape != data.shape:
            raise ValueError(f"{name}: DQF incompatible")
        # Reject an unfamiliar schema rather than assuming zero has the same meaning.
        flags = np.atleast_1d(getattr(quality, "flag_values", []))
        meanings = str(getattr(quality, "flag_meanings", "")).split()
        if len(flags) != len(meanings) or not any(
            value == 0 and "good" in label and "not_good" not in label
            for value, label in zip(flags, meanings, strict=True)
        ):
            raise ValueError(f"{name}: DQF sin categoria de buena calidad verificada")
    data = remap_variable(source, variable, domain, resolution, None)
    data[data < 0] = np.nan
    if name == "cloud_top_height":
        data[data > 20000] = np.nan
    return data


def colorize_scalar(data, name):
    _, _, _, cmap, factor, _, maximum = CONFIG[name]
    valid = np.isfinite(data)
    array = colormaps[cmap](np.clip(np.where(valid, data * factor / maximum, 0), 0, 1), bytes=True)[
        ..., :3
    ]
    if name == "cloud_top_height":
        array = height_colors(np.where(valid, data * factor, 0))
    array[~valid] = NODATA
    return Image.fromarray(array)


def add_height_legend(image):
    font_size = max(12, min(26, image.width // 65))
    font = ImageFont.truetype(str(Path(get_data_path()) / "fonts/ttf/DejaVuSans.ttf"), font_size)
    step = font_size + 5
    panel = font_size * 15
    height = max(image.height, step * 51 + 4 * step)
    result = Image.new("RGB", (image.width + panel, height), "black")
    result.paste(image, (0, 0))
    draw = ImageDraw.Draw(result)
    x = image.width + 10
    draw.text((x, 4), "FL equiv. (HT)", font=font, fill="white")
    for i, (level, color) in enumerate(zip(HEIGHT_LEVELS[::-1], HEIGHT_COLORS[::-1], strict=True)):
        y = (i + 1) * step
        draw.rectangle((x, y, x + 3 * font_size, y + step - 1), fill=tuple(map(int, color)))
        draw.text((x + 3 * font_size + 8, y), f"FL{level:03d}" + ("+" if level == 600 else ""), font=font, fill="white")
    y = 53 * step
    draw.rectangle((x, y, x + font_size, y + font_size), fill=NODATA)
    draw.text((x + font_size + 5, y), "Sin datos / DQF", font=font, fill="white")
    return result


def add_scalar_legend(image, name):
    if name == "cloud_top_height":
        return add_height_legend(image)
    _, _, _, cmap, _, unit, maximum = CONFIG[name]
    width = image.width
    pad = max(8, width // 30)
    font_size = max(11, min(32, width // 52))
    font = ImageFont.truetype(str(Path(get_data_path()) / "fonts/ttf/DejaVuSans.ttf"), font_size)
    bar_width = width - 2 * pad
    bar_height = max(12, font_size)
    result = Image.new("RGB", (width, image.height + bar_height + font_size * 3 + pad * 2), "black")
    result.paste(image, (0, 0))
    row = colormaps[cmap](np.linspace(0, 1, bar_width), bytes=True)[..., :3]
    result.paste(
        Image.fromarray(np.repeat(row[None], bar_height, axis=0)), (pad, image.height + pad)
    )
    draw = ImageDraw.Draw(result)
    for i in range(5):
        x = pad + round(i * (bar_width - 1) / 4)
        value = round(i * maximum / 4)
        label = f"{value:g}" + ((f" {unit}" if name == "fog_low_stratus" else f"+ {unit}") if i == 4 else "")
        draw.text(
            (x, image.height + pad + bar_height + 3),
            label,
            font=font,
            fill="white",
            anchor="lt" if i == 0 else "rt" if i == 4 else "mt",
        )
    y = image.height + pad + bar_height + font_size + 8
    draw.rectangle((pad, y, pad + font_size, y + font_size), fill=NODATA, outline="white")
    draw.text(
        (pad + font_size + 6, y),
        {"glm_fed": "Sin datos / cero enmascarado | escala DIRMA",
         "cloud_lwp": "Sin estimacion (fase, DQF o noche) | escala DIRMA",
         "fog_low_stratus": "Sin probabilidad valida | escala DIRMA"}.get(
             name, "Sin recuperacion valida (DQF) | escala DIRMA"),
        font=font,
        fill="white",
    )
    return result


class ScalarLevel2Product:
    required_channels = ()

    def __init__(self, project_root, output_root, name):
        self.project_root, self.output_root, self.name = project_root, output_root, name

    def process(self, scan, config, *, dry_run=False):
        name = self.name
        files = scan.metadata.get("files", [])
        if (
            scan.product != SCALAR_LEVEL2_STREAMS[name]
            or scan.satellite != "G19"
            or not scan.observed_at
            or len(files) != (3 if name == "cloud_lwp" else 1)
        ):
            raise ValueError(f"{name}: requiere su NetCDF NOAA GOES-19 y hora propia")
        source = Path(files[0])
        product = "GOES_" + name.upper()
        layer = config.get("_label_layer")
        if layer:
            product += "__" + layer
        directory = product_directory(
            self.output_root,
            _domain_id(config),
            scan.satellite,
            product,
            str(config.get("_output_layout", "standard")),
        )
        output = directory / archived_filename(
            scan.satellite, product, scan.observed_at, scan.scan_id
        )
        latest = directory / latest_filename(scan.satellite, product)
        write_latest = config.get("_write_latest", True)
        outputs = (output, latest) if write_latest else (output,)
        result_name = config.get("_product_name", name)
        if dry_run:
            return ProductResult(
                result_name, scan.scan_id, RunStatus.SKIPPED, outputs, "dry-run NOAA L2"
            )
        domain_config = config.get("_domain", config.get("domain"))
        native = (
            isinstance(domain_config, Mapping)
            and str(domain_config.get("projection", "")).upper() == "ABI"
        )
        extent = None if native else _domain(config)
        resolution = None if native else float(config.get("resolution", 10))
        if native and name in {"fog_low_stratus", "cloud_lwp"}:
            raise ValueError(f"{name}: use un dominio geográfico")
        if name == "cloud_lwp":
            data = read_lwp(tuple(Path(file) for file in files), extent, resolution, scan.observed_at)
        else:
            data = read_scalar(source, name, extent, resolution)
        valid = int(np.isfinite(data).sum())
        if not valid and name in {"fog_low_stratus", "cloud_lwp", "glm_fed"}:
            raise RecoverableProductError(f"{name}: sin recuperación válida en este dominio")
        if not valid:
            raise ValueError(f"{name}: sin recuperaciones de buena calidad")
        image = colorize_scalar(data, name)
        if image.width < 640 and image.height * 640 <= image.width * 4096:
            image = image.resize(
                (640, max(1, round(image.height * 640 / image.width))), Image.Resampling.NEAREST
            )
        if native and config.get("_labels_file"):
            image = apply_native_labels(
                image, read_projection(source), Path(config["_labels_file"])
            )
        elif not native:
            image = apply_boundaries(
                image, extent, self.project_root, config, include_colorbar=False
            )
        image = add_product_header(image, scan, CONFIG[name][2], scan.satellite,
                                   sensor="GLM" if name == "glm_fed" else "ABI")
        image = add_scalar_legend(image, name)
        _atomic_save(output, image)
        if write_latest:
            update_latest_image(output, latest)
        return ProductResult(
            result_name,
            scan.scan_id,
            RunStatus.SUCCEEDED,
            outputs,
            f"{name} | validos={valid}/{data.size}",
        )
