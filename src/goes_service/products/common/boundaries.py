from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Mapping, Sequence

import matplotlib
import yaml

matplotlib.use("Agg")

import cartopy.crs as ccrs
import cartopy.feature as cfeature
import matplotlib.pyplot as plt
import numpy as np
from cartopy.io.shapereader import Reader
from matplotlib.cm import ScalarMappable
from matplotlib.colors import LinearSegmentedColormap, Normalize
from PIL import Image

LOGGER = logging.getLogger(__name__)

_LEVELS = ("coastline", "country", "state", "province", "district")
_LOCAL_LEVELS = ("state", "province", "district")
_LEVEL_ALIASES = {
    "state": (
        "state", "states", "admin_1", "admin1", "department", "departments",
        "departamento", "departamentos",
    ),
    "province": (
        "province", "provinces", "admin_2", "admin2", "provincia", "provincias",
    ),
    "district": (
        "district", "districts", "admin_3", "admin3", "distrito", "distritos",
    ),
}

_DEFAULT_STYLES: dict[str, dict[str, Any]] = {
    "coastline": {"edgecolor": "white", "linewidth": 0.9, "linestyle": "solid"},
    "country": {"edgecolor": "white", "linewidth": 0.8, "linestyle": "solid"},
    "state": {"edgecolor": "gold", "linewidth": 1.0, "linestyle": "solid"},
    "province": {"edgecolor": "white", "linewidth": 0.30, "linestyle": "solid"},
    "district": {"edgecolor": "white", "linewidth": 0.15, "linestyle": "dotted"},
}

# El límite departamental siempre se dibuja por encima de las demás capas.
_LAYER_ZORDER = {
    "district": 20,
    "province": 30,
    "coastline": 40,
    "country": 50,
    "state": 100,
}

_NATURAL_EARTH_SCALE_BY_SPAN = (
    (8.0, "10m"),
    (30.0, "50m"),
    (float("inf"), "110m"),
)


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
    configured_level: str = "automatic",
) -> tuple[str, ...]:
    """Selecciona límites según la extensión máxima del dominio en grados."""
    west, south, east, north = (float(value) for value in domain)
    span = max(east - west, north - south)
    level = str(configured_level or "automatic").strip().lower()

    hierarchy = {
        "none": (),
        "continental": ("coastline", "country"),
        "coastline": ("coastline",),
        "country": ("coastline", "country"),
        "state": ("coastline", "country", "state"),
        "department": ("coastline", "country", "state"),
        "departamento": ("coastline", "country", "state"),
        "province": ("coastline", "country", "state", "province"),
        "provincia": ("coastline", "country", "state", "province"),
        "district": _LEVELS,
        "distrito": _LEVELS,
    }
    if level not in {"automatic", "auto"}:
        if level not in hierarchy:
            raise ValueError(f"boundary_level no soportado: {configured_level!r}")
        return hierarchy[level]

    if span > 40.0:
        return "coastline", "country"
    if span > 15.0:
        return "coastline", "country", "state"
    if span > 5.0:
        return "coastline", "country", "state", "province"
    return "coastline", "country", "state", "province", "district"


def _country_id(boundaries: Mapping[str, Any], config: Mapping[str, Any]) -> str:
    value = boundaries.get("country_id", config.get("boundary_country", "peru"))
    return str(value or "peru").strip().lower()


def _boundaries_root(
    project_root: Path,
    boundaries: Mapping[str, Any],
    config: Mapping[str, Any],
) -> Path:
    value = boundaries.get("root", config.get("boundaries_root", "assets/boundaries"))
    root = Path(str(value)).expanduser()
    return root if root.is_absolute() else project_root / root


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
    if level not in _LOCAL_LEVELS:
        return []

    configured = boundaries.get("paths", config.get("boundary_paths", {}))
    if isinstance(configured, Mapping):
        for alias in _LEVEL_ALIASES[level]:
            if alias in configured:
                return _expand_path(configured[alias], project_root)

    root = _boundaries_root(project_root, boundaries, config)
    country_root = root / _country_id(boundaries, config)
    search_roots = (country_root, root)
    paths: list[Path] = []

    for search_root in search_roots:
        for alias in _LEVEL_ALIASES[level]:
            candidate = search_root / alias
            if candidate.is_dir():
                paths.extend(sorted(candidate.rglob("*.shp")))
            candidate_file = search_root / f"{alias}.shp"
            if candidate_file.exists():
                paths.append(candidate_file)

    return list(dict.fromkeys(paths))


def _style(
    level: str,
    boundaries: Mapping[str, Any],
    config: Mapping[str, Any],
) -> dict[str, Any]:
    result = dict(_DEFAULT_STYLES[level])
    styles = boundaries.get("styles", config.get("boundary_styles", {}))
    if isinstance(styles, Mapping) and isinstance(styles.get(level), Mapping):
        result.update(styles[level])

    # Reglas operacionales obligatorias para asegurar legibilidad.
    if level == "state":
        result["edgecolor"] = "gold"
        result["linewidth"] = max(0.9, float(result.get("linewidth", 1.0)))
        result["linestyle"] = "solid"

    result["facecolor"] = "none"
    return result


def _natural_earth_scale(domain: Sequence[float], boundaries: Mapping[str, Any]) -> str:
    configured = boundaries.get("natural_earth", {})
    if isinstance(configured, Mapping) and configured.get("scale"):
        scale = str(configured["scale"]).strip()
        if scale in {"10m", "50m", "110m"}:
            return scale

    west, south, east, north = (float(value) for value in domain)
    span = max(east - west, north - south)
    for maximum_span, scale in _NATURAL_EARTH_SCALE_BY_SPAN:
        if span <= maximum_span:
            return scale
    return "110m"


def _add_natural_earth_layers(
    axis,
    levels: Sequence[str],
    domain: Sequence[float],
    boundaries: Mapping[str, Any],
    config: Mapping[str, Any],
) -> int:
    natural_earth = boundaries.get("natural_earth", {})
    if isinstance(natural_earth, Mapping) and not _as_bool(natural_earth.get("enabled", True)):
        return 0

    scale = _natural_earth_scale(domain, boundaries)
    loaded = 0

    try:
        if "coastline" in levels:
            style = _style("coastline", boundaries, config)
            axis.add_feature(
                cfeature.COASTLINE.with_scale(scale),
                edgecolor=style["edgecolor"],
                linewidth=style["linewidth"],
                linestyle=style["linestyle"],
                facecolor="none",
                zorder=_LAYER_ZORDER["coastline"],
            )
            loaded += 1

        if "country" in levels:
            style = _style("country", boundaries, config)
            axis.add_feature(
                cfeature.BORDERS.with_scale(scale),
                edgecolor=style["edgecolor"],
                linewidth=style["linewidth"],
                linestyle=style["linestyle"],
                facecolor="none",
                zorder=_LAYER_ZORDER["country"],
            )
            loaded += 1
    except Exception as exc:
        LOGGER.warning(
            "No se pudieron cargar límites Natural Earth de Cartopy (%s): %s. "
            "Precargue la caché de Cartopy para ejecución sin internet.",
            scale,
            exc,
        )

    return loaded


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
            z1 = float(parts[0])
            rgb1 = tuple(float(value) for value in parts[1:4])
            z2 = float(parts[4])
            rgb2 = tuple(float(value) for value in parts[5:8])
        except ValueError:
            continue
        samples[z1] = rgb1
        samples[z2] = rgb2

    if len(samples) < 2:
        raise ValueError(f"El CPT no contiene una paleta RGB válida: {path}")

    positions = np.asarray(sorted(samples), dtype=np.float64)
    colors = np.asarray([samples[value] for value in positions], dtype=np.float64)
    if np.nanmax(colors) > 1.0:
        colors /= 255.0
    normalized = (positions - positions[0]) / (positions[-1] - positions[0])
    stops = list(zip(normalized.tolist(), np.clip(colors, 0.0, 1.0).tolist()))
    return LinearSegmentedColormap.from_list(path.stem, stops, N=256)


def _nice_tick_interval(raw_interval: float) -> float:
    choices = np.asarray((2.0, 5.0, 10.0, 20.0, 25.0, 50.0), dtype=np.float64)
    return float(choices[np.argmin(np.abs(choices - raw_interval))])


def _colorbar_metrics(
    width: int,
    height: int,
    value_min: float,
    value_max: float,
    colorbar_config: Mapping[str, Any],
    config: Mapping[str, Any],
) -> tuple[float, int, float]:
    short_side = max(1, min(width, height))
    label_size = float(
        colorbar_config.get(
            "label_size",
            np.clip(short_side / 75.0, 9.0, 16.0),
        )
    )

    explicit_interval = colorbar_config.get(
        "tick_interval",
        config.get("colorbar_tick_interval"),
    )
    if explicit_interval is not None:
        interval = float(explicit_interval)
    else:
        target_ticks = int(np.clip(width / max(80.0, label_size * 7.0), 7, 19))
        raw_interval = (value_max - value_min) / max(target_ticks - 1, 1)
        interval = _nice_tick_interval(raw_interval)

    bar_height = int(
        max(
            48,
            round(label_size * float(colorbar_config.get("height_factor", 4.2))),
        )
    )
    return label_size, bar_height, interval


def _apply_raster_colorbar(
    image: Image.Image,
    project_root: Path,
    config: Mapping[str, Any],
) -> Image.Image:
    """Añade una escala física horizontal del raster de extremo a extremo."""
    enabled = config.get("show_colorbar", config.get("colorbar", True))
    if isinstance(enabled, Mapping):
        colorbar_config: Mapping[str, Any] = enabled
        enabled = colorbar_config.get("enabled", True)
    else:
        colorbar_config = {}
    if not _as_bool(enabled):
        return image

    try:
        channel = int(config.get("channel"))
    except (TypeError, ValueError):
        return image
    if channel < 7:
        return image

    configured_path = colorbar_config.get("cpt_path", config.get("cpt_path"))
    cpt_path = Path(str(configured_path)).expanduser() if configured_path else (
        project_root / "assets" / "colortables" / "IR4AVHRR6.cpt"
    )
    if not cpt_path.is_absolute():
        cpt_path = project_root / cpt_path
    if not cpt_path.is_file():
        LOGGER.warning("No se pudo crear la escala: CPT inexistente %s", cpt_path)
        return image

    value_min = float(colorbar_config.get("minimum", config.get("temperature_min_c", -103.0)))
    value_max = float(colorbar_config.get("maximum", config.get("temperature_max_c", 84.0)))
    if value_max <= value_min:
        LOGGER.warning("Configuración inválida de colorbar: min=%s max=%s", value_min, value_max)
        return image

    width, height = image.size
    label_size, bar_height, interval = _colorbar_metrics(
        width,
        height,
        value_min,
        value_max,
        colorbar_config,
        config,
    )
    if interval <= 0:
        LOGGER.warning("Intervalo inválido de colorbar: %s", interval)
        return image

    cmap = _cpt_colormap(cpt_path)
    norm = Normalize(vmin=value_min, vmax=value_max, clip=True)
    mappable = ScalarMappable(norm=norm, cmap=cmap)
    mappable.set_array([])

    first_tick = np.ceil(value_min / interval) * interval
    ticks = np.arange(first_tick, value_max + interval * 0.25, interval)
    ticks = ticks[ticks <= value_max + 1e-9]

    dpi = 100.0
    figure = plt.figure(
        figsize=(width / dpi, bar_height / dpi),
        dpi=dpi,
        frameon=False,
        facecolor="black",
    )
    try:
        # La barra ocupa todo el ancho disponible, dejando espacio vertical para etiquetas.
        cax = figure.add_axes((0.0, 0.05, 1.0, 0.44))
        colorbar = figure.colorbar(
            mappable,
            cax=cax,
            orientation="horizontal",
            ticks=ticks,
        )
        colorbar.outline.set_visible(False)
        colorbar.ax.xaxis.set_ticks_position("top")
        colorbar.ax.tick_params(
            axis="x",
            colors="white",
            width=0,
            length=0,
            pad=max(1.0, label_size * 0.08),
            labelsize=label_size,
        )
        colorbar.ax.set_facecolor("black")
        figure.canvas.draw()
        rendered = np.asarray(figure.canvas.buffer_rgba(), dtype=np.uint8)
        bar = Image.fromarray(rendered, mode="RGBA")
    finally:
        plt.close(figure)

    result = image.convert("RGBA")
    result.alpha_composite(bar, dest=(0, height - bar_height))
    return result.convert("RGB")


def apply_boundaries(
    image: Image.Image,
    domain: Sequence[float],
    project_root: Path,
    config: Mapping[str, Any],
) -> Image.Image:
    """Superpone límites geográficos y la escala física del raster."""
    project_root = Path(project_root)
    boundaries = _boundary_config(project_root, config)
    enabled = boundaries.get("enabled", config.get("show_boundaries", True))

    rendered_image = image
    if _as_bool(enabled):
        configured_level = boundaries.get("level", config.get("boundary_level", "automatic"))
        levels = select_boundary_levels(domain, str(configured_level))

        if levels:
            width, height = image.size
            dpi = 100.0
            west, south, east, north = (float(value) for value in domain)
            geo_extent = (west, east, south, north)

            figure = plt.figure(figsize=(width / dpi, height / dpi), dpi=dpi, frameon=False)
            axis = figure.add_axes((0.0, 0.0, 1.0, 1.0), projection=ccrs.PlateCarree())
            axis.set_extent(geo_extent, crs=ccrs.PlateCarree())
            axis.set_axis_off()
            axis.imshow(
                np.asarray(image.convert("RGB")),
                origin="upper",
                extent=geo_extent,
                transform=ccrs.PlateCarree(),
                interpolation="nearest",
                zorder=0,
            )

            loaded = _add_natural_earth_layers(axis, levels, domain, boundaries, config)
            try:
                # Se dibujan capas locales por prioridad explícita, no por orden accidental.
                local_levels = sorted(
                    (level for level in levels if level in _LOCAL_LEVELS),
                    key=lambda level: _LAYER_ZORDER[level],
                )
                for level in local_levels:
                    paths = _discover_paths(level, project_root, boundaries, config)
                    if not paths:
                        LOGGER.warning("No se encontraron shapefiles para boundary level=%s", level)
                        continue

                    style = _style(level, boundaries, config)
                    for path in paths:
                        try:
                            geometries = list(Reader(str(path)).geometries())
                            if not geometries:
                                continue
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
                    figure.canvas.draw()
                    rendered = np.asarray(figure.canvas.buffer_rgba(), dtype=np.uint8)
                    rendered_image = Image.fromarray(rendered[:, :, :3], mode="RGB")
            finally:
                plt.close(figure)

    return _apply_raster_colorbar(rendered_image, project_root, config)
