from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Mapping, Sequence

import matplotlib
import yaml

matplotlib.use("Agg")

import cartopy.crs as ccrs
import matplotlib.pyplot as plt
import numpy as np
from cartopy.io.shapereader import Reader
from matplotlib.lines import Line2D
from PIL import Image

LOGGER = logging.getLogger(__name__)

_LEVELS = ("coastline", "country", "state", "province", "district")
_LEVEL_ALIASES = {
    "coastline": ("coastline", "coastlines", "continental", "costa", "costas"),
    "country": ("country", "countries", "pais", "paises", "national"),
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
    "coastline": {"edgecolor": "white", "linewidth": 1.1, "linestyle": "solid"},
    "country": {"edgecolor": "white", "linewidth": 0.9, "linestyle": "solid"},
    "state": {"edgecolor": "white", "linewidth": 0.65, "linestyle": "solid"},
    "province": {"edgecolor": "white", "linewidth": 0.4, "linestyle": "solid"},
    "district": {"edgecolor": "white", "linewidth": 0.25, "linestyle": "dotted"},
}

_DEFAULT_LABELS = {
    "coastline": "Línea de costa",
    "country": "Límite nacional",
    "state": "Límite departamental",
    "province": "Límite provincial",
    "district": "Límite distrital",
}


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
            if key in {"styles", "paths", "labels"} and isinstance(value, Mapping):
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
        "continental": ("coastline",),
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
        return "country", "state", "province"
    return "state", "province", "district"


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
    result["facecolor"] = "none"
    return result


def _legend_label(level: str, boundaries: Mapping[str, Any]) -> str:
    labels = boundaries.get("labels", {})
    if isinstance(labels, Mapping) and labels.get(level):
        return str(labels[level])
    return _DEFAULT_LABELS[level]


def _legend_handle(level: str, style: Mapping[str, Any], label: str) -> Line2D:
    return Line2D(
        [0],
        [0],
        color=style.get("edgecolor", "white"),
        linewidth=float(style.get("linewidth", 1.0)),
        linestyle=style.get("linestyle", "solid"),
        label=label,
    )


def apply_boundaries(
    image: Image.Image,
    domain: Sequence[float],
    project_root: Path,
    config: Mapping[str, Any],
) -> Image.Image:
    """Superpone límites administrativos locales sobre una imagen remapeada."""
    project_root = Path(project_root)
    boundaries = _boundary_config(project_root, config)
    enabled = boundaries.get("enabled", config.get("show_boundaries", True))
    if not _as_bool(enabled):
        return image

    configured_level = boundaries.get("level", config.get("boundary_level", "automatic"))
    levels = select_boundary_levels(domain, str(configured_level))
    if not levels:
        return image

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

    loaded = 0
    legend_handles: list[Line2D] = []
    try:
        for zorder, level in enumerate(levels, start=10):
            paths = _discover_paths(level, project_root, boundaries, config)
            if not paths:
                LOGGER.warning("No se encontraron shapefiles para boundary level=%s", level)
                continue

            style = _style(level, boundaries, config)
            level_loaded = False
            for path in paths:
                try:
                    geometries = list(Reader(str(path)).geometries())
                    if not geometries:
                        continue
                    axis.add_geometries(
                        geometries,
                        crs=ccrs.PlateCarree(),
                        zorder=zorder,
                        **style,
                    )
                    loaded += 1
                    level_loaded = True
                except Exception as exc:
                    LOGGER.warning("No se pudo cargar %s: %s", path, exc)

            if level_loaded:
                legend_handles.append(
                    _legend_handle(level, style, _legend_label(level, boundaries))
                )

        if loaded == 0:
            return image

        show_legend = boundaries.get("show_legend", config.get("boundary_legend", True))
        if legend_handles and _as_bool(show_legend):
            legend = axis.legend(
                handles=legend_handles,
                loc="lower center",
                bbox_to_anchor=(0.5, 0.012),
                ncol=min(len(legend_handles), 3),
                frameon=True,
                fancybox=True,
                framealpha=0.72,
                facecolor="black",
                edgecolor="white",
                fontsize=max(7.0, min(11.0, width / 140.0)),
                handlelength=2.6,
                columnspacing=1.2,
                borderpad=0.45,
                labelspacing=0.35,
            )
            for text in legend.get_texts():
                text.set_color("white")

        figure.canvas.draw()
        rendered = np.asarray(figure.canvas.buffer_rgba(), dtype=np.uint8)
        return Image.fromarray(rendered[:, :, :3], mode="RGB")
    finally:
        plt.close(figure)
