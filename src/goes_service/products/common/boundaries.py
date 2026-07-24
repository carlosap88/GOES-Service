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
_LOCAL_LEVELS = ("province", "district")
_LEVEL_ALIASES = {
    "province": ("province", "provinces", "admin_2", "admin2", "provincia", "provincias"),
    "district": ("district", "districts", "admin_3", "admin3", "distrito", "distritos"),
}
_DEFAULT_STYLES: dict[str, dict[str, Any]] = {
    "coastline": {"edgecolor": "white", "linewidth": 0.9, "linestyle": "solid"},
    "country": {"edgecolor": "white", "linewidth": 0.8, "linestyle": "solid"},
    "state": {"edgecolor": "gold", "linewidth": 1.0, "linestyle": "solid"},
    "province": {"edgecolor": "white", "linewidth": 0.30, "linestyle": "solid"},
    "district": {"edgecolor": "white", "linewidth": 0.15, "linestyle": "dotted"},
}
_LAYER_ZORDER = {
    "district": 20,
    "province": 30,
    "coastline": 40,
    "country": 50,
    "state": 60,
}
_SUPPORTED_SCALES = {"10m", "50m", "110m"}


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
) -> dict[str, Any]:
    result = dict(_DEFAULT_STYLES[level])
    styles = boundaries.get("styles", config.get("boundary_styles", {}))
    if isinstance(styles, Mapping) and isinstance(styles.get(level), Mapping):
        result.update(styles[level])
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
        style = _style(level, boundaries, config)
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
            samples[float(parts[0])] = tuple(float(value) for value in parts[1:4])
            samples[float(parts[4])] = tuple(float(value) for value in parts[5:8])
        except ValueError:
            continue
    if len(samples) < 2:
        raise ValueError(f"El CPT no contiene una paleta RGB válida: {path}")
    positions = np.asarray(sorted(samples), dtype=np.float64)
    colors = np.asarray([samples[value] for value in positions], dtype=np.float64)
    if np.nanmax(colors) > 1.0:
        colors /= 255.0
    normalized = (positions - positions[0]) / (positions[-1] - positions[0])
    return LinearSegmentedColormap.from_list(
        path.stem,
        list(zip(normalized.tolist(), np.clip(colors, 0.0, 1.0).tolist())),
        N=256,
    )


def _apply_raster_colorbar(
    image: Image.Image,
    project_root: Path,
    config: Mapping[str, Any],
) -> Image.Image:
    enabled = config.get("show_colorbar", config.get("colorbar", True))
    colorbar_config: Mapping[str, Any] = enabled if isinstance(enabled, Mapping) else {}
    if isinstance(enabled, Mapping):
        enabled = enabled.get("enabled", True)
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
    cpt_path = cpt_path.resolve()
    if not cpt_path.is_file():
        LOGGER.warning("No se pudo crear la escala: CPT inexistente %s", cpt_path)
        return image

    value_min = float(colorbar_config.get("minimum", config.get("temperature_min_c", -103.0)))
    value_max = float(colorbar_config.get("maximum", config.get("temperature_max_c", 84.0)))
    if value_max <= value_min:
        LOGGER.warning("Configuración inválida de colorbar: min=%s max=%s", value_min, value_max)
        return image

    width, height = image.size
    label_size = float(np.clip(min(width, height) / 75.0, 9.0, 16.0))
    bar_height = max(48, round(label_size * 4.2))
    interval = float(colorbar_config.get("tick_interval", config.get("colorbar_tick_interval", 10.0)))
    ticks = np.arange(np.ceil(value_min / interval) * interval, value_max + interval * 0.25, interval)

    figure = plt.figure(
        figsize=(width / 100.0, bar_height / 100.0),
        dpi=100.0,
        frameon=False,
        facecolor="black",
    )
    try:
        cax = figure.add_axes((0.0, 0.05, 1.0, 0.44))
        mappable = ScalarMappable(
            norm=Normalize(vmin=value_min, vmax=value_max, clip=True),
            cmap=_cpt_colormap(cpt_path),
        )
        mappable.set_array([])
        colorbar = figure.colorbar(mappable, cax=cax, orientation="horizontal", ticks=ticks)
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
        bar = Image.fromarray(np.asarray(figure.canvas.buffer_rgba(), dtype=np.uint8), mode="RGBA")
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
    """Superpone límites Cartopy 10m y, opcionalmente, capas locales detalladas."""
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
            figure = plt.figure(figsize=(width / 100.0, height / 100.0), dpi=100.0, frameon=False)
            try:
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
                loaded = _add_natural_earth_layers(axis, levels, boundaries, config)

                for level in _LOCAL_LEVELS:
                    if level not in levels:
                        continue
                    style = _style(level, boundaries, config)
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
                    figure.canvas.draw()
                    rendered = np.asarray(figure.canvas.buffer_rgba(), dtype=np.uint8)
                    rendered_image = Image.fromarray(rendered[:, :, :3], mode="RGB")
            finally:
                plt.close(figure)

    return _apply_raster_colorbar(rendered_image, project_root, config)
