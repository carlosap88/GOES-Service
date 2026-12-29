from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Mapping, Sequence, cast

import matplotlib
import yaml

matplotlib.use("Agg")

import cartopy.crs as ccrs
import cartopy.feature as cfeature
from cartopy.mpl.geoaxes import GeoAxes
import matplotlib.pyplot as plt
from matplotlib.backends.backend_agg import FigureCanvasAgg
import numpy as np
from cartopy.io.shapereader import Reader
from matplotlib.cm import ScalarMappable
from matplotlib.colors import Colormap, FuncNorm, LinearSegmentedColormap, ListedColormap, Normalize
from PIL import Image

from .branding import LogoBox
from .ir_palette import (
    CIRA_ABI_PALETTES, IR_REFERENCE_CPT,
)
from .labels import apply_geographic_labels

LOGGER = logging.getLogger(__name__)

_LEVELS = ("coastline", "country", "state", "province", "district")
_LOCAL_LEVELS = ("province", "district")
_RENDER_DPI = 128
_REFERENCE_MAP_PIXELS = 1000
_LEVEL_ALIASES = {
    "province": ("province", "provinces", "admin_2", "admin2", "provincia", "provincias"),
    "district": ("district", "districts", "admin_3", "admin3", "distrito", "distritos"),
}
_DEFAULT_STYLES: dict[str, dict[str, Any]] = {
    "coastline": {"edgecolor": "white", "linewidth": 1.6, "linestyle": "solid"},
    "country": {"edgecolor": "white", "linewidth": 1.5, "linestyle": "solid"},
    "state": {"edgecolor": "gold", "linewidth": 1.1, "linestyle": "solid"},
    "province": {"edgecolor": "white", "linewidth": 0.75, "linestyle": "solid"},
    "district": {"edgecolor": "white", "linewidth": 0.45, "linestyle": "dotted"},
}
_LAYER_ZORDER = {
    "district": 20,
    "province": 30,
    "coastline": 40,
    "country": 50,
    "state": 60,
}
_SUPPORTED_SCALES = {"10m", "50m", "110m"}

_BAND09_ALT_CPT = Path("assets/colortables/BAND09_ALT.cpt")
_BAND09_ALT_IDS = frozenset({"GOES_CH09_ALT", "GOES_BAND09_ALT"})
_BAND09_ALT_TICKS_K = (330, 320, 310, 300, 290, 280, 270, 260, 250, 240, 235, 230, 210, 190, 170)


def _as_bool(value: Any, default: bool = True) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() not in {"0", "false", "no", "off", "none"}


def _yaml_config(project_root: Path) -> Mapping[str, Any]:
    path = project_root / "config" / "boundaries.yaml"
    if not path.is_file():
        return {}
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except Exception as exc:
        LOGGER.warning("No se pudo leer %s: %s", path, exc)
        return {}
    if not isinstance(data, Mapping):
        LOGGER.warning("%s debe contener un objeto YAML", path)
        return {}
    value = data.get("boundaries", data)
    return value if isinstance(value, Mapping) else {}


def _boundary_config(project_root: Path, config: Mapping[str, Any]) -> dict[str, Any]:
    result = dict(_yaml_config(project_root))
    inline = config.get("boundaries")
    if isinstance(inline, Mapping):
        for key, value in inline.items():
            if key in {"styles", "paths", "natural_earth"} and isinstance(value, Mapping):
                merged = dict(result.get(key, {}))
                merged.update(value)
                result[key] = merged
            else:
                result[key] = value
    return result


def select_boundary_levels(
    domain: Sequence[float],
    configured_level: str = "state",
) -> tuple[str, ...]:
    """Selecciona la jerarquía solicitada de límites geográficos."""
    level = str(configured_level or "state").strip().lower()
    hierarchy = {
        "none": (),
        "continental": ("coastline", "country", "state"),
        "coastline": ("coastline",),
        "country": ("coastline", "country"),
        "state": ("coastline", "country", "state"),
        "department": ("coastline", "country", "state"),
        "departamento": ("coastline", "country", "state"),
        "province": ("coastline", "country", "state", "province"),
        "provincia": ("coastline", "country", "state", "province"),
        "district": _LEVELS,
        "distrito": _LEVELS,
        "automatic": ("coastline", "country", "state"),
        "auto": ("coastline", "country", "state"),
    }
    if level not in hierarchy:
        raise ValueError(f"boundary_level no soportado: {configured_level!r}")
    return hierarchy[level]


def _style(
    level: str,
    boundaries: Mapping[str, Any],
    config: Mapping[str, Any],
    image_size: tuple[int, int],
) -> dict[str, Any]:
    result = dict(_DEFAULT_STYLES[level])
    styles = boundaries.get("styles", config.get("boundary_styles", {}))
    if isinstance(styles, Mapping) and isinstance(styles.get(level), Mapping):
        result.update(styles[level])
    # Configured widths are pixels for a map with a 1000-pixel short side.
    scale = min(3.0, max(0.55, (min(image_size) / _REFERENCE_MAP_PIXELS) ** 0.7))
    result["linewidth"] = float(result["linewidth"]) * scale * 72 / _RENDER_DPI
    result["facecolor"] = "none"
    return result


def _natural_earth_scale(boundaries: Mapping[str, Any]) -> str:
    natural_earth = boundaries.get("natural_earth", {})
    configured = natural_earth.get("scale", "10m") if isinstance(natural_earth, Mapping) else "10m"
    scale = str(configured or "10m").strip()
    if scale not in _SUPPORTED_SCALES:
        raise ValueError(f"Escala Natural Earth no soportada: {scale!r}")
    return scale


def _add_natural_earth_layers(
    axis,
    levels: Sequence[str],
    boundaries: Mapping[str, Any],
    config: Mapping[str, Any],
    image_size: tuple[int, int],
) -> int:
    """Dibuja costa, países y estados/provincias desde Cartopy Natural Earth."""
    natural_earth = boundaries.get("natural_earth", {})
    if isinstance(natural_earth, Mapping) and not _as_bool(natural_earth.get("enabled", True)):
        return 0

    scale = _natural_earth_scale(boundaries)
    loaded = 0
    features = {
        "coastline": cfeature.COASTLINE.with_scale(scale),
        "country": cfeature.BORDERS.with_scale(scale),
        "state": cfeature.NaturalEarthFeature(
            category="cultural",
            name="admin_1_states_provinces_lines",
            scale=scale,
            facecolor="none",
        ),
    }

    for level in ("coastline", "country", "state"):
        if level not in levels:
            continue
        style = _style(level, boundaries, config, image_size)
        try:
            axis.add_feature(
                features[level],
                edgecolor=style["edgecolor"],
                linewidth=style["linewidth"],
                linestyle=style["linestyle"],
                facecolor="none",
                zorder=_LAYER_ZORDER[level],
            )
            loaded += 1
        except Exception as exc:
            LOGGER.warning(
                "No se pudo cargar la capa Natural Earth %s (%s): %s. "
                "Precargue la caché de Cartopy para ejecución sin internet.",
                level,
                scale,
                exc,
            )
    return loaded


def _expand_path(value: Any, project_root: Path) -> list[Path]:
    values = value if isinstance(value, (list, tuple)) else [value]
    paths: list[Path] = []
    for item in values:
        path = Path(str(item)).expanduser()
        path = path if path.is_absolute() else project_root / path
        if path.is_dir():
            paths.extend(sorted(path.rglob("*.shp")))
        elif path.suffix.lower() == ".shp" and path.exists():
            paths.append(path)
    return paths


def _discover_paths(
    level: str,
    project_root: Path,
    boundaries: Mapping[str, Any],
    config: Mapping[str, Any],
) -> list[Path]:
    configured = boundaries.get("paths", config.get("boundary_paths", {}))
    if not isinstance(configured, Mapping):
        return []
    for alias in _LEVEL_ALIASES.get(level, ()):
        if alias in configured:
            return _expand_path(configured[alias], project_root)
    return []


def _cpt_colormap(path: Path) -> LinearSegmentedColormap:
    samples: dict[float, tuple[float, float, float]] = {}
    for raw_line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split()
        if parts[0] in {"B", "F", "N"} or len(parts) < 8:
            continue
        try:
            first_color: tuple[float, float, float] = (
                float(parts[1]), float(parts[2]), float(parts[3])
            )
            second_color: tuple[float, float, float] = (
                float(parts[5]), float(parts[6]), float(parts[7])
            )
            samples[float(parts[0])] = first_color
            samples[float(parts[4])] = second_color
        except ValueError:
            continue
    if len(samples) < 2:
        raise ValueError(f"El CPT no contiene una paleta RGB válida: {path}")

    ordered = sorted(samples.items(), key=lambda item: item[0])
    positions = np.asarray([position for position, _ in ordered], dtype=np.float64)
    colors = np.asarray([color for _, color in ordered], dtype=np.float64)
    if np.nanmax(colors) > 1.0:
        colors /= 255.0
    normalized = (positions - positions[0]) / (positions[-1] - positions[0])
    return LinearSegmentedColormap.from_list(
        path.stem,
        list(zip(normalized.tolist(), np.clip(colors, 0.0, 1.0).tolist(), strict=True)),
        N=2048 if path.name.startswith("CIRA_") or path.name == IR_REFERENCE_CPT.name else 256,
    )


def _product_id(config: Mapping[str, Any]) -> str:
    return str(config.get("product_id") or config.get("_product_id") or "").strip().upper()


def _product_cpt_path(
    project_root: Path,
    config: Mapping[str, Any],
    colorbar_config: Mapping[str, Any],
    channel: int,
) -> Path:
    explicit = colorbar_config.get("cpt_path", config.get("cpt_path"))
    if explicit:
        path = Path(str(explicit)).expanduser()
    elif _product_id(config) in _BAND09_ALT_IDS:
        path = _BAND09_ALT_CPT
    else:
        path = CIRA_ABI_PALETTES[channel][0]

    if not path.is_absolute():
        path = project_root / path
    return path.resolve()


def _colorbar_spec(
    config: Mapping[str, Any],
    colorbar_config: Mapping[str, Any],
    channel: int,
) -> tuple[float, float, np.ndarray, str, bool]:
    """Devuelve rango, marcas, unidad y orientación física del producto."""
    product_id = _product_id(config)

    if product_id in _BAND09_ALT_IDS:
        value_min = float(colorbar_config.get("minimum", config.get("temperature_min_k", 170.0)))
        value_max = float(colorbar_config.get("maximum", config.get("temperature_max_k", 330.0)))
        configured_ticks = colorbar_config.get("ticks_k", config.get("colorbar_ticks_k"))
        ticks = np.asarray(configured_ticks or _BAND09_ALT_TICKS_K, dtype=np.float64)
        unit = str(colorbar_config.get("unit", config.get("colorbar_unit", "K"))).strip() or "K"
        return value_min, value_max, ticks, unit, True

    _, (value_min, value_max), unit, palette_ticks = CIRA_ABI_PALETTES[channel]
    if channel > 6:
        value_min = float(config.get("temperature_min_c", value_min))
        value_max = float(config.get("temperature_max_c", value_max))
    return value_min, value_max, np.asarray(palette_ticks), unit.strip(), channel > 6


def apply_raster_colorbar(
    image: Image.Image,
    project_root: Path,
    config: Mapping[str, Any],
    *,
    logo_box: LogoBox | None = None,
) -> Image.Image:
    enabled = config.get("show_colorbar", config.get("colorbar", True))
    colorbar_config: Mapping[str, Any] = enabled if isinstance(enabled, Mapping) else {}
    if isinstance(enabled, Mapping):
        enabled = enabled.get("enabled", True)
    if not _as_bool(enabled):
        return image

    try:
        channel_value = config.get("channel")
        if channel_value is None:
            return image
        channel = int(channel_value)
    except (TypeError, ValueError):
        return image
    if not 1 <= channel <= 16:
        return image

    cpt_path = _product_cpt_path(project_root, config, colorbar_config, channel)
    if not cpt_path.is_file():
        LOGGER.warning("No se pudo crear la escala: CPT inexistente %s", cpt_path)
        return image

    value_min, value_max, ticks, unit, reverse_axis = _colorbar_spec(
        config,
        colorbar_config,
        channel,
    )
    if value_max <= value_min:
        LOGGER.warning("Configuración inválida de colorbar: min=%s max=%s", value_min, value_max)
        return image

    ticks = ticks[np.isfinite(ticks)]
    ticks = ticks[(ticks >= value_min) & (ticks <= value_max)]

    width, height = image.size
    # Match the header's width-based scaling. Matplotlib uses points at 100 dpi.
    label_pixels = max(10.0, width * 0.014)
    label_size = label_pixels * 72 / 100
    bar_height = max(32, round(width * 0.038))
    left, right = 0.0, 1.0

    alt_legend = _product_id(config) in _BAND09_ALT_IDS
    norm = Normalize(vmin=value_min, vmax=value_max, clip=True)
    cmap: Colormap = _cpt_colormap(cpt_path)
    label_color = "white"
    if alt_legend:
        label_color = "black"
        nodes = np.unique(np.r_[value_min, ticks, value_max])
        positions = np.linspace(0.0, 1.0, len(nodes))
        norm = FuncNorm(
            (lambda values: np.interp(values, nodes, positions),
             lambda values: np.interp(values, positions, nodes)),
            vmin=value_min, vmax=value_max, clip=True,
        )
        # Preserve the physical CPT colors while placing the marks at equal visual intervals.
        physical_samples = norm.inverse(np.linspace(0.0, 1.0, 1024))
        cmap = ListedColormap(cmap((physical_samples - value_min) / (value_max - value_min)))
        label_size = min(label_size, max(4.0, (right - left) * width / (len(nodes) * 3.2)))

    figure = plt.figure(
        figsize=(width / 100.0, bar_height / 100.0),
        dpi=100.0,
        frameon=False,
        facecolor="black",
    )
    try:
        if alt_legend:
            figure.add_artist(plt.Rectangle(
                (0, 0.40), 1.0, 0.60,
                transform=figure.transFigure, color="white", linewidth=0, zorder=-1,
            ))
        cax = figure.add_axes((left, 0.0, right - left, 0.40))
        mappable = ScalarMappable(
            norm=norm,
            cmap=cmap,
        )
        mappable.set_array([])
        colorbar = figure.colorbar(mappable, cax=cax, orientation="horizontal", ticks=ticks)
        colorbar.outline.set_visible(False)
        colorbar.ax.xaxis.set_ticks_position("top")
        colorbar.ax.tick_params(
            axis="x",
            colors=label_color,
            width=0,
            length=0,
            pad=max(1.0, label_size * 0.08),
            labelsize=label_size,
        )
        colorbar.ax.set_facecolor("black")
        if reverse_axis:
            colorbar.ax.invert_xaxis()
        colorbar.ax.text(
            0.995,
            2.06,
            unit,
            transform=colorbar.ax.transAxes,
            ha="right",
            va="center",
            color=label_color,
            fontsize=label_size * 0.75,
        )
        for tick, label in zip(colorbar.get_ticks(), colorbar.ax.get_xticklabels(), strict=True):
            position = float(norm(tick))
            if reverse_axis:
                position = 1 - position
            if position < 0.018:
                label.set_horizontalalignment("left")
            elif position > 0.982:
                label.set_horizontalalignment("right")
        canvas = FigureCanvasAgg(figure)
        canvas.draw()
        bar = Image.fromarray(
            np.asarray(canvas.buffer_rgba(), dtype=np.uint8),
            mode="RGBA",
        )
    finally:
        plt.close(figure)

    result = Image.new("RGBA", (width, height + bar_height), "black")
    result.paste(image, (0, 0))
    result.alpha_composite(bar, dest=(0, height))
    return result.convert("RGB")


def apply_boundaries(
    image: Image.Image,
    domain: Sequence[float],
    project_root: Path,
    config: Mapping[str, Any],
    *,
    include_colorbar: bool = True,
) -> Image.Image:
    """Superpone límites Cartopy y la escala física propia de cada producto."""
    project_root = Path(project_root)
    boundaries = _boundary_config(project_root, config)
    enabled = boundaries.get("enabled", config.get("show_boundaries", True))
    rendered_image = image

    if _as_bool(enabled):
        configured_level = boundaries.get("level", config.get("boundary_level", "state"))
        levels = select_boundary_levels(domain, str(configured_level))
        if levels:
            width, height = image.size
            west, south, east, north = (float(value) for value in domain)
            geo_extent = (west, east, south, north)
            figure = plt.figure(
                figsize=(width / _RENDER_DPI, height / _RENDER_DPI),
                dpi=_RENDER_DPI,
                frameon=False,
            )
            try:
                axis = cast(
                    GeoAxes,
                    figure.add_axes((0.0, 0.0, 1.0, 1.0), projection=ccrs.PlateCarree()),
                )
                axis.set_extent(geo_extent, crs=ccrs.PlateCarree())
                axis.set_axis_off()
                axis.set_aspect("auto")
                image_size = image.size
                loaded = _add_natural_earth_layers(axis, levels, boundaries, config, image_size)

                for level in _LOCAL_LEVELS:
                    if level not in levels:
                        continue
                    style = _style(level, boundaries, config, image_size)
                    for path in _discover_paths(level, project_root, boundaries, config):
                        try:
                            geometries = list(Reader(str(path)).geometries())
                            if geometries:
                                axis.add_geometries(
                                    geometries,
                                    crs=ccrs.PlateCarree(),
                                    zorder=_LAYER_ZORDER[level],
                                    **style,
                                )
                                loaded += 1
                        except Exception as exc:
                            LOGGER.warning("No se pudo cargar %s: %s", path, exc)

                if loaded:
                    canvas = FigureCanvasAgg(figure)
                    canvas.draw()
                    overlay = Image.fromarray(np.asarray(canvas.buffer_rgba()))
                    rendered_image = Image.alpha_composite(image.convert("RGBA"), overlay).convert("RGB")
            finally:
                plt.close(figure)

    labels = config.get("_labels_file")
    if labels:
        rendered_image = apply_geographic_labels(rendered_image, domain, Path(labels))
    if include_colorbar:
        return apply_raster_colorbar(rendered_image, project_root, config)
    return rendered_image
