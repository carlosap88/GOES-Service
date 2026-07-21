#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""GOES ABI TRUE COLOR RGB — NOAA/CIRA STYLE.

Procesa escaneos publicados por ``download_GOES.py`` mediante marcadores
READY. Cada ejecución reclama atómicamente el escaneo pendiente más antiguo,
genera las regiones configuradas y registra su estado por producto.

Flujo:
    ready -> processing -> done
                         -> error

El marcador READY es global y no se elimina, de modo que otros productos
(Bandas, Hotspot, etc.) pueden procesar el mismo escaneo independientemente.
"""

from __future__ import annotations

import os
import time as timer
import warnings
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import matplotlib as mpl

mpl.use("Agg")

import cartopy.crs as ccrs
import cartopy.io.shapereader as shpreader
import matplotlib.pyplot as plt
import numpy as np

from matplotlib.patches import Rectangle
from netCDF4 import Dataset
from pyorbital import astronomy
from pyorbital.astronomy import get_alt_az
from pyorbital.orbital import get_observer_look
from pyspectral.rayleigh import Rayleigh
from scipy.ndimage import gaussian_filter

from remap import remap
from workflow import WorkflowError, claim_next_scan, mark_done, mark_error

import configparser
import matplotlib.patheffects as PathEffects
import xml.etree.ElementTree as ET

warnings.filterwarnings("ignore")


# =============================================================================
# CONFIGURACIÓN GENERAL
# =============================================================================

ABI_PRODUCT = "ABI-L2-CMIPF"
PRODUCT_NAME = "Truecolor"

STORAGE = Path("/data")

MAIN_DIR = Path(
    "/home/ws-modelamiento/Produccion/Process_GOES"
)

INPUT_BASE_DIR = (
    STORAGE
    / "Input"
    / "GOES"
)

OUTPUT_BASE_DIR = (
    STORAGE
    / "Output"
    / "GOES"
)

DROPBOX_BASE_DIR = (
    Path("/home/ws-modelamiento/Dropbox")
    / "Dirma_Products"
    / "GOES"
)

STATE_BASE_DIR = STORAGE / "State" / "GOES"
WORKFLOW_PRODUCT = "truecolor_peru"

# Procesa el escaneo pendiente más antiguo para que la imagen ``latest``
# avance siempre en orden cronológico y nunca retroceda a una imagen vieja.
PROCESS_OLDEST_FIRST = True

# ``None`` permite terminar una cola atrasada. El descargador ya limita el
# periodo recuperable y publica únicamente escaneos completos.
WORKFLOW_MAX_AGE_MINUTES: float | None = None

# Un reclamo abandonado se libera automáticamente luego de este tiempo.
STALE_PROCESSING_MINUTES = 180

GENERATE_GIF = True


# =============================================================================
# BANDAS REQUERIDAS
# =============================================================================

REQUIRED_BANDS: tuple[int, ...] = (1, 2, 3)


# =============================================================================
# REGIONES
# =============================================================================
#
# domain:
#     [longitud_oeste, latitud_sur, longitud_este, latitud_norte]
#
# resolution:
#     resolución del remapeo utilizada por remap().
#
# Puedes agregar todas las regiones necesarias siguiendo la misma estructura.
# =============================================================================
REGIONS: dict[str, dict[str, Any]] = {
    "Peru": {
        "domain": [-86.0, -20.0, -62.0, 2.0],
        "resolution": 0.5,
        "labels_file": (
            MAIN_DIR
            / "Utils"
            / "Labels"
        ),
        "enabled": True,
    },

    "VRAEM": {
        "domain": [-78.0, -14.5, -71.0, -10.0],
        "resolution": 0.15,
        "labels_file": (
            MAIN_DIR
            / "Utils"
            / "Labels"
            / "vraem.ini"
        ),
        "enabled": True,
    },

    "Lima": {
        "domain": [-79.7, -15.0, -74.7, -9.7],
        "resolution": 0.10,
        "labels_file": (
            MAIN_DIR
            / "Utils"
            / "Labels"
            / "lima.ini"
        ),
        "enabled": True,
    },

    "Costa Norte": {
        "domain": [-82.7, -8.7, -77.0, -3.1],
        "resolution": 0.5,
        "labels_file": (
            MAIN_DIR
            / "Utils"
            / "Labels"
            / "region_4.ini"
        ),
        "enabled": True,
    },

    "Lima metropolitana": {
        "domain": [-77.20, -12.55, -76.70, -11.95],
        "resolution": 0.05,
        "labels_file": (
            MAIN_DIR
            / "Utils"
            / "Labels"
            / "lima_metropolitana.ini"
        ),
        "import_kml": (
            MAIN_DIR
            / "Utils"
            / "KML"
            / "puntos.kml"
        ),
        "enabled": True,
    },
}

    # Ejemplo de otra región:
    #
    # "Lima": {
    #     "domain": [-78.5, -14.0, -75.0, -10.0],
    #     "resolution": 0.25,
    #     "enabled": True,
    # },



# =============================================================================
# SHAPEFILES Y LOGOS
# =============================================================================

PERU_SHAPEFILE = (
    MAIN_DIR
    / "Shapefile"
    / "Peru"
    / "Departamentos"
    / "Limite_Departamental"
    / "DEPARTAMENTOS.shp"
)

SOUTH_AMERICA_SHAPEFILE = (
    MAIN_DIR
    / "Shapefile"
    / "Sudamerica"
    / "sudamerica.shp"
)

LOGO_COMOP = (
    MAIN_DIR
    / "Logo"
    / "logo_COMOP.png"
)

LOGO_DIRMA = (
    MAIN_DIR
    / "Logo"
    / "logo_1.png"
)


# =============================================================================
# METADATOS DEL ARCHIVO
# =============================================================================

def get_satellite_metadata(
    dataset: Dataset,
) -> dict[str, Any]:
    """Extrae parámetros de proyección y resolución."""

    projection = dataset.variables[
        "goes_imager_projection"
    ]

    satellite = getattr(
        dataset,
        "platform_ID",
    )

    longitude = (
        projection.longitude_of_projection_origin
    )

    semi_major_axis = (
        projection.semi_major_axis
    )

    semi_minor_axis = (
        projection.semi_minor_axis
    )

    perspective_height = (
        projection.perspective_point_height
    )

    x1 = (
        dataset.variables["x_image_bounds"][0]
        * perspective_height
    )

    x2 = (
        dataset.variables["x_image_bounds"][1]
        * perspective_height
    )

    y1 = (
        dataset.variables["y_image_bounds"][1]
        * perspective_height
    )

    y2 = (
        dataset.variables["y_image_bounds"][0]
        * perspective_height
    )

    spatial_resolution = getattr(
        dataset,
        "spatial_resolution",
        "1 km",
    )

    try:
        band_resolution_km = float(
            spatial_resolution.split("km")[0].strip()
        )
    except (ValueError, AttributeError):
        band_resolution_km = 1.0

    return {
        "satellite": satellite,
        "longitude": longitude,
        "a": semi_major_axis,
        "b": semi_minor_axis,
        "h": perspective_height,
        "x1": x1,
        "x2": x2,
        "y1": y1,
        "y2": y2,
        "band_resolution_km": band_resolution_km,
    }


def get_dataset_datetime(
    dataset: Dataset,
) -> datetime:
    """Obtiene la fecha UTC del archivo NetCDF."""

    add_seconds = int(
        dataset.variables["time_bounds"][0]
    )

    return (
        datetime(
            2000,
            1,
            1,
            12,
            tzinfo=timezone.utc,
        )
        + timedelta(seconds=add_seconds)
    )


# =============================================================================
# REMAPEO
# =============================================================================

def remap_band(
    file_path: Path,
    domain: list[float],
    resolution: float,
    metadata: dict[str, Any],
) -> np.ndarray:
    """Remapea una banda ABI al dominio solicitado."""

    grid = remap(
        str(file_path),
        "CMI",
        domain,
        resolution,
        metadata["h"],
        metadata["a"],
        metadata["b"],
        metadata["longitude"],
        metadata["x1"],
        metadata["y1"],
        metadata["x2"],
        metadata["y2"],
    )

    return grid.ReadAsArray()


# =============================================================================
# TRUE COLOR
# =============================================================================

def generate_truecolor_rgb(
    path_ch01: Path,
    path_ch02: Path,
    path_ch03: Path,
    domain: list[float],
    resolution: float,
    metadata: dict[str, Any],
    observation_time: datetime,
    goes_number: str,
) -> tuple[np.ndarray, np.ndarray]:
    """
    Remapea las bandas y genera el RGB True Color NOAA/CIRA.
    """

    print("🌎 Remapeando C01...")
    data_ch01 = remap_band(
        file_path=path_ch01,
        domain=domain,
        resolution=resolution,
        metadata=metadata,
    )

    print("🌎 Remapeando C02...")
    data_ch02 = remap_band(
        file_path=path_ch02,
        domain=domain,
        resolution=resolution,
        metadata=metadata,
    )

    print("🌎 Remapeando C03...")
    data_ch03 = remap_band(
        file_path=path_ch03,
        domain=domain,
        resolution=resolution,
        metadata=metadata,
    )

    # -------------------------------------------------------------------------
    # COORDENADAS
    # -------------------------------------------------------------------------

    lat = np.linspace(
        domain[3],
        domain[1],
        data_ch01.shape[0],
    )

    lon = np.linspace(
        domain[0],
        domain[2],
        data_ch01.shape[1],
    )

    lons, lats = np.meshgrid(
        lon,
        lat,
    )

    # -------------------------------------------------------------------------
    # CORRECCIÓN SOLAR
    # -------------------------------------------------------------------------

    print("☀️ Aplicando corrección solar...")

    utc_time = observation_time.replace(
        tzinfo=None
    )

    sun_zenith = astronomy.sun_zenith_angle(
        utc_time,
        lons,
        lats,
    )

    cosz = np.cos(
        np.deg2rad(sun_zenith)
    )

    # Evita divisiones excesivas cerca del terminador.
    cosz = np.clip(
        cosz,
        0.10,
        1.0,
    )

    data_ch01 = data_ch01 / cosz
    data_ch02 = data_ch02 / cosz
    data_ch03 = data_ch03 / cosz

    data_ch01 = np.clip(
        data_ch01,
        0,
        1,
    )

    data_ch02 = np.clip(
        data_ch02,
        0,
        1,
    )

    data_ch03 = np.clip(
        data_ch03,
        0,
        1,
    )

    # -------------------------------------------------------------------------
    # CORRECCIÓN RAYLEIGH
    # -------------------------------------------------------------------------

    print(
        f"🌫️ Aplicando Rayleigh para GOES-{goes_number}..."
    )

    _, sun_azimuth = get_alt_az(
        utc_time,
        lons,
        lats,
    )

    sun_azimuth = np.rad2deg(
        sun_azimuth
    )

    satellite_azimuth, satellite_elevation = (
        get_observer_look(
            metadata["longitude"],
            0.0,
            metadata["h"],
            utc_time,
            lons,
            lats,
            0,
        )
    )

    satellite_zenith = (
        90 - satellite_elevation
    )

    corrector = Rayleigh(
        f"GOES-{goes_number}",
        "abi",
        atmosphere="us-standard",
        aerosol_type="rayleigh_only",
    )

    satellite_azimuth = (
        satellite_azimuth % 360.0
    )

    sun_azimuth = (
        sun_azimuth % 360.0
    )

    azimuth_difference = np.abs(
        sun_azimuth - satellite_azimuth
    )

    azimuth_difference = np.minimum(
        azimuth_difference,
        360.0 - azimuth_difference,
    )

    red_reference = (
        data_ch02 * 100.0
    )

    rayleigh_c01 = corrector.get_reflectance(
        sun_zenith,
        satellite_zenith,
        azimuth_difference,
        "C01",
        redband=red_reference,
    )

    rayleigh_c02 = corrector.get_reflectance(
        sun_zenith,
        satellite_zenith,
        azimuth_difference,
        "C02",
        redband=red_reference,
    )

    data_ch01 = (
        data_ch01
        - rayleigh_c01 / 100.0
    )

    data_ch02 = (
        data_ch02
        - rayleigh_c02 / 100.0
    )

    data_ch01 = np.clip(
        data_ch01,
        0,
        1,
    )

    data_ch02 = np.clip(
        data_ch02,
        0,
        1,
    )

    data_ch03 = np.clip(
        data_ch03,
        0,
        1,
    )

    # -------------------------------------------------------------------------
    # RGB TRUE COLOR
    # -------------------------------------------------------------------------

    print("🎨 Generando RGB True Color...")

    red = data_ch02

    green = (
        (
            data_ch01
            + data_ch02
        )
        / 2.0
        * 0.93
        + 0.07
        * data_ch03
    )

    blue = data_ch01

    red = np.clip(
        red,
        0,
        1,
    )

    green = np.clip(
        green,
        0,
        1,
    )

    blue = np.clip(
        blue,
        0,
        1,
    )

    # -------------------------------------------------------------------------
    # GAMMA
    # -------------------------------------------------------------------------

    gamma = 2.0

    red = np.power(
        red,
        1.0 / gamma,
    )

    green = np.power(
        green,
        1.0 / gamma,
    )

    blue = np.power(
        blue,
        1.0 / gamma,
    )

    # -------------------------------------------------------------------------
    # CONTRASTE SUAVE
    # -------------------------------------------------------------------------

    contrast = 1.03

    red = np.clip(
        (red - 0.5) * contrast + 0.5,
        0,
        1,
    )

    green = np.clip(
        (green - 0.5) * contrast + 0.5,
        0,
        1,
    )

    blue = np.clip(
        (blue - 0.5) * contrast + 0.5,
        0,
        1,
    )

    # -------------------------------------------------------------------------
    # REALCE OCEÁNICO
    # -------------------------------------------------------------------------

    blue *= 1.06
    green *= 1.01

    rgb = np.dstack(
        [
            red,
            green,
            blue,
        ]
    )

    # -------------------------------------------------------------------------
    # ENFOQUE
    # -------------------------------------------------------------------------

    blur = gaussian_filter(
        rgb,
        sigma=0.8,
    )

    rgb = (
        rgb
        + (rgb - blur) * 0.08
    )

    rgb = np.clip(
        rgb,
        0,
        1,
    )

    return rgb, data_ch01


# =============================================================================
# CARGA DE SHAPEFILES
# =============================================================================

def load_geometries(
    shapefile_path: Path,
) -> list[Any]:
    """Carga un shapefile cuando existe."""

    if not shapefile_path.exists():
        print(
            f"⚠️ Shapefile no encontrado: "
            f"{shapefile_path}"
        )
        return []

    return list(
        shpreader.Reader(
            str(shapefile_path)
        ).geometries()
    )

def load_map_labels(
    labels_file: Path | None,
) -> list[dict[str, Any]]:
    """
    Carga puntos y etiquetas desde un archivo INI.
    """

    if labels_file is None:
        return []

    labels_file = Path(labels_file)

    if not labels_file.exists():
        print(
            f"⚠️ Archivo de etiquetas no encontrado: "
            f"{labels_file}"
        )
        return []

    conf = configparser.ConfigParser(
        interpolation=None
    )

    conf.read(
        labels_file,
        encoding="utf-8",
    )

    points: list[dict[str, Any]] = []

    for section in conf.sections():
        values = conf[section]

        try:
            point = {
                "label": values.get(
                    "label",
                    section,
                ),
                "lon": values.getfloat("lon"),
                "lat": values.getfloat("lat"),
                "x_offset": values.getfloat(
                    "x_offset",
                    fallback=0.0,
                ),
                "y_offset": values.getfloat(
                    "y_offset",
                    fallback=0.0,
                ),
                "size": values.getint(
                    "size",
                    fallback=8,
                ),
                "color": values.get(
                    "color",
                    "white",
                ),
                "marker_type": values.get(
                    "marker_type",
                    "o",
                ),
                "marker_color": values.get(
                    "marker_color",
                    "red",
                ),
                "marker_size": values.getfloat(
                    "marker_size",
                    fallback=5.0,
                ),
            }

        except (ValueError, configparser.Error) as error:
            print(
                f"⚠️ Error en la sección "
                f"[{section}]: {error}"
            )
            continue

        points.append(point)

    print(
        f"📍 {len(points)} puntos cargados "
        f"desde {labels_file.name}"
    )

    return points


def draw_map_labels(
    ax,
    points: list[dict[str, Any]],
    domain: list[float],
) -> None:
    """
    Dibuja únicamente los puntos ubicados dentro del dominio del mapa.
    """

    min_lon, min_lat, max_lon, max_lat = domain

    for point in points:
        lon = point["lon"]
        lat = point["lat"]

        # Omitir puntos fuera del dominio
        if not (
            min_lon <= lon <= max_lon
            and min_lat <= lat <= max_lat
        ):
            continue

        ax.plot(
            lon,
            lat,
            marker=point["marker_type"],
            linestyle="None",
            color=point["marker_color"],
            markersize=point["marker_size"],
            markeredgewidth=1.0,
            markeredgecolor="black",
            transform=ccrs.PlateCarree(),
            clip_on=True,
            zorder=10,
        )

        text_lon = lon + point["x_offset"]
        text_lat = lat + point["y_offset"]

        # Evitar que la etiqueta salga fuera del mapa
        if not (
            min_lon <= text_lon <= max_lon
            and min_lat <= text_lat <= max_lat
        ):
            text_lon = lon
            text_lat = lat

        text = ax.text(
            text_lon,
            text_lat,
            point["label"],
            fontsize=point["size"],
            fontweight="bold",
            color=point["color"],
            transform=ccrs.PlateCarree(),
            clip_on=True,
            zorder=11,
        )

        text.set_path_effects(
            [
                PathEffects.withStroke(
                    linewidth=2,
                    foreground="black",
                )
            ]
        )

from PIL import Image


def create_light_gif(
    image_directory: Path,
    output_file: Path,
    max_images: int = 10,
    max_width: int = 900,
    duration_ms: int = 500,
    colors: int = 128,
) -> Path | None:
    """
    Crea un GIF liviano con las últimas imágenes JPG disponibles.

    Parámetros
    ----------
    image_directory:
        Carpeta donde se encuentran las imágenes históricas.

    output_file:
        Ruta final del archivo GIF.

    max_images:
        Cantidad máxima de imágenes utilizadas.

    max_width:
        Ancho máximo de cada cuadro.

    duration_ms:
        Duración de cada cuadro en milisegundos.

    colors:
        Cantidad de colores del GIF. Menos colores reduce el peso.
    """

    image_files = sorted(
        image_directory.glob("*.jpg"),
        key=lambda path: path.stat().st_mtime,
        reverse=True,
    )

    # Evitar incluir imágenes llamadas latest.
    image_files = [
        path
        for path in image_files
        if "_latest" not in path.stem
    ]

    # Seleccionar las últimas imágenes y ordenarlas cronológicamente.
    image_files = list(
        reversed(
            image_files[:max_images]
        )
    )

    if len(image_files) < 2:
        print(
            "⚠️ No existen suficientes imágenes "
            "para generar la animación."
        )
        return None

    frames: list[Image.Image] = []

    try:
        for image_path in image_files:
            with Image.open(image_path) as source:
                frame = source.convert("RGB")

                width, height = frame.size

                if width > max_width:
                    scale = max_width / width

                    new_size = (
                        max_width,
                        max(
                            1,
                            int(height * scale),
                        ),
                    )

                    frame = frame.resize(
                        new_size,
                        Image.Resampling.LANCZOS,
                    )

                # Reducir la paleta para comprimir el GIF.
                frame = frame.quantize(
                    colors=colors,
                    method=Image.Quantize.MEDIANCUT,
                    dither=Image.Dither.FLOYDSTEINBERG,
                )

                frames.append(
                    frame.copy()
                )

        output_file.parent.mkdir(
            parents=True,
            exist_ok=True,
        )

        frames[0].save(
            output_file,
            save_all=True,
            append_images=frames[1:],
            duration=duration_ms,
            loop=0,
            optimize=True,
            disposal=2,
        )

    finally:
        for frame in frames:
            frame.close()

    size_mb = (
        output_file.stat().st_size
        / 1024
        / 1024
    )

    print(
        f"🎞️ Animación generada: {output_file}"
    )

    print(
        f"📦 Tamaño: {size_mb:.2f} MB"
    )

    return output_file


def load_kml_arrows(
    kml_file: Path | None,
) -> list[dict[str, Any]]:
    """
    Lee elementos LineString de un archivo KML.

    Cada LineString se convierte en una flecha:
        primer punto -> último punto
    """

    if not kml_file:
        return []

    kml_file = Path(kml_file)

    if not kml_file.exists():
        print(
            f"⚠️ Archivo KML no encontrado: {kml_file}"
        )
        return []

    try:
        tree = ET.parse(kml_file)
        root = tree.getroot()

    except ET.ParseError as error:
        print(
            f"⚠️ KML inválido {kml_file.name}: {error}"
        )
        return []

    namespace = {
        "kml": "http://www.opengis.net/kml/2.2"
    }

    arrows: list[dict[str, Any]] = []

    placemarks = root.findall(
        ".//kml:Placemark",
        namespace,
    )

    for placemark in placemarks:
        name_element = placemark.find(
            "kml:name",
            namespace,
        )

        name = (
            name_element.text.strip()
            if name_element is not None
            and name_element.text
            else ""
        )

        line_strings = placemark.findall(
            ".//kml:LineString",
            namespace,
        )

        for line_string in line_strings:
            coordinates_element = line_string.find(
                "kml:coordinates",
                namespace,
            )

            if (
                coordinates_element is None
                or not coordinates_element.text
            ):
                continue

            coordinates: list[
                tuple[float, float]
            ] = []

            for coordinate in (
                coordinates_element.text
                .strip()
                .split()
            ):
                parts = coordinate.split(",")

                if len(parts) < 2:
                    continue

                try:
                    lon = float(parts[0])
                    lat = float(parts[1])

                except ValueError:
                    continue

                coordinates.append(
                    (lon, lat)
                )

            if len(coordinates) < 2:
                continue

            arrows.append(
                {
                    "name": name,
                    "coordinates": coordinates,
                }
            )

    print(
        f"➡️ {len(arrows)} flechas cargadas "
        f"desde {kml_file.name}"
    )

    return arrows

def draw_kml_arrows(
    ax,
    arrows: list[dict[str, Any]],
    domain: list[float],
    color: str = "cyan",
    linewidth: float = 2.0,
    mutation_scale: float = 18.0,
) -> None:
    """
    Dibuja una flecha por cada segmento consecutivo del LineString KML.
    """

    min_lon, min_lat, max_lon, max_lat = domain

    for arrow in arrows:
        coordinates = arrow["coordinates"]

        # Recorre pares consecutivos:
        # punto 1 -> punto 2
        # punto 2 -> punto 3
        # etc.
        for start, end in zip(
            coordinates[:-1],
            coordinates[1:],
        ):
            start_lon, start_lat = start
            end_lon, end_lat = end

            start_inside = (
                min_lon <= start_lon <= max_lon
                and min_lat <= start_lat <= max_lat
            )

            end_inside = (
                min_lon <= end_lon <= max_lon
                and min_lat <= end_lat <= max_lat
            )

            # Omitir segmentos completamente fuera del dominio.
            if not start_inside and not end_inside:
                continue

            ax.annotate(
                "",
                xy=(end_lon, end_lat),
                xytext=(start_lon, start_lat),
                xycoords=ccrs.PlateCarree()._as_mpl_transform(ax),
                textcoords=ccrs.PlateCarree()._as_mpl_transform(ax),
                arrowprops={
                    "arrowstyle": "-|>",
                    "color": color,
                    "linewidth": linewidth,
                    "mutation_scale": mutation_scale,
                    "shrinkA": 0,
                    "shrinkB": 0,
                },
                annotation_clip=True,
                zorder=9,
            )


def save_figure_atomic(
    fig: plt.Figure,
    destination: Path,
    *,
    dpi: int,
    quality: int = 92,
) -> Path:
    """Guarda una imagen sin exponer archivos incompletos a otros procesos."""

    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_name(
        f".{destination.stem}.{os.getpid()}.tmp{destination.suffix}"
    )

    try:
        fig.savefig(
            temporary,
            dpi=dpi,
            format=destination.suffix.lstrip("."),
            bbox_inches="tight",
            pad_inches=0,
            pil_kwargs={"quality": quality},
        )
        os.replace(temporary, destination)
    finally:
        temporary.unlink(missing_ok=True)

    return destination


# =============================================================================
# PLOTEO
# =============================================================================

def plot_region(
    rgb: np.ndarray,
    reference_data: np.ndarray,
    region_name: str,
    domain: list[float],
    satellite_name: str,
    satellite_code: str,
    goes_number: str,
    observation_time: datetime,
    peru_geometries: list[Any],
    south_america_geometries: list[Any],
    map_points: list[dict[str, Any]],
    map_arrows: list[dict[str, Any]],
) -> Path:
    """Genera y guarda la imagen correspondiente a una región."""

    date_file = observation_time.strftime(
        "%Y%m%d%H%M"
    )

    date_utc = observation_time.strftime(
        "%Y-%m-%d %H:%M UTC"
    )

    local_time = (
        observation_time
        - timedelta(hours=5)
    )

    date_local = local_time.strftime(
        "Local LIM %H:%M"
    )

    plot_config = {
        "dpi": 150,
        "states_color": "gold",
        "states_width": (
            reference_data.shape[0]
            * 0.0002
        ),
        "countries_color": "white",
        "countries_width": (
            reference_data.shape[0]
            * 0.0002
        ),
        "grid_color": "white",
        "grid_width": (
            reference_data.shape[0]
            * 0.0005
        ),
        "grid_interval": 5.0,
        "fontname": "DejaVu Sans Mono",
        "title_size": max(
            8,
            int(
                reference_data.shape[1]
                * 0.009
            ),
        ),
    }

    mpl.rcParams[
        "font.family"
    ] = plot_config["fontname"]

    fig = plt.figure(
        figsize=(
            reference_data.shape[1]
            / float(plot_config["dpi"]),
            reference_data.shape[0]
            / float(plot_config["dpi"]),
        ),
        dpi=plot_config["dpi"],
    )

    projection = ccrs.PlateCarree()

    ax = plt.axes(
        [0, 0, 1, 1],
        projection=projection,
    )

    ax.set_extent(
        [
            domain[0],
            domain[2],
            domain[1],
            domain[3],
        ],
        crs=projection,
    )

    image_extent = [
        domain[0],
        domain[2],
        domain[1],
        domain[3],
    ]

    ax.imshow(
        rgb,
        origin="upper",
        extent=image_extent,
        transform=projection,
        zorder=1,
    )

    # -------------------------------------------------------------------------
    # SHAPEFILES
    # -------------------------------------------------------------------------

    if south_america_geometries:
        ax.add_geometries(
            south_america_geometries,
            projection,
            edgecolor=plot_config[
                "countries_color"
            ],
            facecolor="none",
            linewidth=plot_config[
                "countries_width"
            ],
            zorder=2,
        )

    if peru_geometries:
        ax.add_geometries(
            peru_geometries,
            projection,
            edgecolor=plot_config[
                "states_color"
            ],
            facecolor="none",
            linewidth=plot_config[
                "states_width"
            ],
            zorder=3,
        )
    # -------------------------------------------------------------------------
    # FLECHAS KML
    # -------------------------------------------------------------------------

    draw_kml_arrows(
        ax=ax,
        arrows=map_arrows,
        domain=domain,
        color="cyan",
        linewidth=2.0,
        mutation_scale=18.0,
    )
    # -------------------------------------------------------------------------
    # GRILLA
    # -------------------------------------------------------------------------

    ax.gridlines(
        color=plot_config["grid_color"],
        alpha=0.25,
        linestyle="--",
        linewidth=plot_config["grid_width"],
        xlocs=np.arange(
            -180,
            181,
            plot_config["grid_interval"],
        ),
        ylocs=np.arange(
            -90,
            91,
            plot_config["grid_interval"],
        ),
        draw_labels=False,
        zorder=4,
    )
    # -------------------------------------------------------------------------
    # PUNTOS Y ETIQUETAS
    # -------------------------------------------------------------------------

    draw_map_labels(
        ax=ax,
        points=map_points,
        domain=domain,
    )

    # -------------------------------------------------------------------------
    # BARRA SUPERIOR
    # -------------------------------------------------------------------------

    bar_height = (
        domain[3] - domain[1]
    ) * 0.055

    top_bar = Rectangle(
        (
            domain[0],
            domain[3] - bar_height,
        ),
        domain[2] - domain[0],
        bar_height,
        facecolor="black",
        edgecolor="none",
        alpha=1.0,
        transform=projection,
        zorder=10,
    )

    ax.add_patch(
        top_bar
    )

    title = (
        f"{satellite_name} ABI RGB TRUE COLOR "
        f"{date_utc} ({date_local}) | DIRMA - FAP"
    )

    ax.text(
        0.5,
        0.992,
        title,
        transform=ax.transAxes,
        ha="center",
        va="top",
        color="white",
        fontsize=plot_config[
            "title_size"
        ],
        zorder=11,
    )

    # -------------------------------------------------------------------------
    # LOGOS
    # -------------------------------------------------------------------------

    if LOGO_COMOP.exists():
        logo_comop = plt.imread(
            str(LOGO_COMOP)
        )

        logo_axis_1 = fig.add_axes(
            [
                0.02,
                0.02,
                0.07,
                0.07,
            ],
            anchor="SW",
            zorder=12,
        )

        logo_axis_1.imshow(
            logo_comop
        )

        logo_axis_1.axis(
            "off"
        )

    if LOGO_DIRMA.exists():
        logo_dirma = plt.imread(
            str(LOGO_DIRMA)
        )

        logo_axis_2 = fig.add_axes(
            [
                0.10,
                0.02,
                0.07,
                0.07,
            ],
            anchor="SW",
            zorder=12,
        )

        logo_axis_2.imshow(
            logo_dirma
        )

        logo_axis_2.axis(
            "off"
        )

    # -------------------------------------------------------------------------
    # RUTAS DE SALIDA
    # -------------------------------------------------------------------------

    output_dir = (
        OUTPUT_BASE_DIR
        / satellite_code
        / region_name
        / PRODUCT_NAME
    )

    dropbox_dir = (
        DROPBOX_BASE_DIR
        / satellite_code
        / region_name
    )

    output_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    dropbox_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    file_name = (
        f"{satellite_code}_"
        f"{PRODUCT_NAME}_"
        f"{region_name}_"
        f"{date_file}.jpg"
    )

    latest_name = (
        f"{satellite_code}_"
        f"{PRODUCT_NAME}_"
        f"{region_name}_latest.jpg"
    )

    output_file = (
        output_dir
        / file_name
    )

    latest_file = (
        dropbox_dir
        / latest_name
    )

    print(
        f"💾 Exportando: {output_file}"
    )

    try:
        save_figure_atomic(
            fig,
            output_file,
            dpi=plot_config["dpi"],
            quality=92,
        )
        save_figure_atomic(
            fig,
            latest_file,
            dpi=plot_config["dpi"],
            quality=92,
        )
    finally:
        plt.close(fig)

    animation_file = (
        dropbox_dir
        / (
            f"{satellite_code}_"
            f"{PRODUCT_NAME}_"
            f"{region_name}_latest.gif"
        )
    )

    if GENERATE_GIF:
        create_light_gif(
            image_directory=output_dir,
            output_file=animation_file,
            max_images=10,
            max_width=900,
            duration_ms=500,
            colors=128,
        )
    return output_file


# =============================================================================
# PROCESAMIENTO DE UNA REGIÓN
# =============================================================================

def process_region(
    region_name: str,
    region_config: dict[str, Any],
    path_ch01: Path,
    path_ch02: Path,
    path_ch03: Path,
    metadata: dict[str, Any],
    observation_time: datetime,
    satellite_config: dict[str, str],
    peru_geometries: list[Any],
    south_america_geometries: list[Any],
) -> Path:
    """Procesa una región completa."""

    domain = region_config[
        "domain"
    ]

    resolution = float(
        region_config["resolution"]
    )

    labels_file = region_config.get(
        "labels_file"
    )

    map_points = load_map_labels(
        labels_file=labels_file,
    )

    import_kml = region_config.get(
        "import_kml"
    )

    map_arrows = load_kml_arrows(
        kml_file=import_kml,
    )

    print("\n" + "=" * 75)
    print(
        f"🌎 Procesando región: {region_name}"
    )
    print(
        f"🛰️ Satélite: {satellite_config['name']}"
    )
    print(
        f"📐 Dominio: {domain}"
    )
    print(
        f"🔍 Resolución: {resolution}"
    )
    print("=" * 75)

    rgb, reference_data = generate_truecolor_rgb(
        path_ch01=path_ch01,
        path_ch02=path_ch02,
        path_ch03=path_ch03,
        domain=domain,
        resolution=resolution,
        metadata=metadata,
        observation_time=observation_time,
        goes_number=satellite_config[
            "number"
        ],
    )

    return plot_region(
        rgb=rgb,
        reference_data=reference_data,
        region_name=region_name,
        domain=domain,
        satellite_name=satellite_config[
            "name"
        ],
        satellite_code=satellite_config[
            "code"
        ],
        goes_number=satellite_config[
            "number"
        ],
        observation_time=observation_time,
        peru_geometries=peru_geometries,
        south_america_geometries=(
            south_america_geometries
        ),
        map_points=map_points,
        map_arrows=map_arrows,
    )


# =============================================================================
# MAIN
# =============================================================================

def main() -> int:
    """Reclama un escaneo READY y procesa todas las regiones habilitadas."""

    print("\n🛰️ ===============================================")
    print("🛰️ GOES ABI TRUE COLOR RGB NOAA")
    print("🛰️ Flujo transaccional READY → DONE / ERROR")
    print("🛰️ ===============================================")

    start_time = timer.time()

    try:
        task = claim_next_scan(
            product=WORKFLOW_PRODUCT,
            required_bands=REQUIRED_BANDS,
            input_base_dir=INPUT_BASE_DIR,
            state_base_dir=STATE_BASE_DIR,
            abi_product=ABI_PRODUCT,
            oldest_first=PROCESS_OLDEST_FIRST,
            max_age_minutes=WORKFLOW_MAX_AGE_MINUTES,
            stale_after_minutes=STALE_PROCESSING_MINUTES,
        )
    except WorkflowError as error:
        print(f"\n❌ Error de workflow: {error}")
        return 1

    if task is None:
        print("\n✅ No existen escaneos READY pendientes para True Color.")
        return 0

    satellite_config = task.satellite
    scan_id = task.scan_id
    scan_datetime = task.scan_datetime
    path_ch01 = task.band_files[1]
    path_ch02 = task.band_files[2]
    path_ch03 = task.band_files[3]

    print(f"\n🔒 Escaneo reclamado: {task.processing_file}")
    print(f"🛰️ Satélite: {satellite_config['name']}")
    print(f"🕒 Scan NOAA: {scan_datetime:%Y-%m-%d %H:%M:%S.%f} UTC")
    print("\n📡 Bandas seleccionadas:")
    print(f"   • C01 → {path_ch01.name}")
    print(f"   • C02 → {path_ch02.name}")
    print(f"   • C03 → {path_ch03.name}")
    print(f"   • Scan → {scan_id}")

    datasets: list[Dataset] = []
    generated_files: list[Path] = []
    failed_regions: list[str] = []

    try:
        file_ch01 = Dataset(str(path_ch01))
        datasets.append(file_ch01)
        datasets.append(Dataset(str(path_ch02)))
        datasets.append(Dataset(str(path_ch03)))

        metadata = get_satellite_metadata(file_ch01)
        observation_time = get_dataset_datetime(file_ch01)

        # Verificación adicional: la fecha interna no debe alejarse del scan NOAA.
        difference_seconds = abs(
            (observation_time - scan_datetime).total_seconds()
        )
        if difference_seconds > 120:
            raise RuntimeError(
                "La fecha interna del NetCDF no coincide con el marcador READY: "
                f"diferencia={difference_seconds:.1f} s"
            )

        print(f"\n🛰️ Plataforma NetCDF: {metadata['satellite']}")
        print(f"🕒 Fecha UTC interna: {observation_time:%Y-%m-%d %H:%M:%S}")

        print("\n🗺️ Cargando shapefiles...")
        peru_geometries = load_geometries(PERU_SHAPEFILE)
        south_america_geometries = load_geometries(SOUTH_AMERICA_SHAPEFILE)

        for region_name, region_config in REGIONS.items():
            if not region_config.get("enabled", True):
                print(f"\n⏭️ Región desactivada: {region_name}")
                continue

            try:
                output_file = process_region(
                    region_name=region_name,
                    region_config=region_config,
                    path_ch01=path_ch01,
                    path_ch02=path_ch02,
                    path_ch03=path_ch03,
                    metadata=metadata,
                    observation_time=observation_time,
                    satellite_config=satellite_config,
                    peru_geometries=peru_geometries,
                    south_america_geometries=south_america_geometries,
                )
                generated_files.append(output_file)
            except Exception as error:
                failed_regions.append(region_name)
                print(f"\n❌ Error procesando {region_name}: {error}")

        if failed_regions:
            raise RuntimeError(
                "Fallaron las regiones: " + ", ".join(failed_regions)
            )

        done_file = mark_done(
            task,
            generated_files=generated_files,
            details={
                "regions_processed": len(generated_files),
                "regions_failed": failed_regions,
                "elapsed_seconds": round(timer.time() - start_time, 2),
            },
        )

    except KeyboardInterrupt as error:
        error_file = mark_error(
            task,
            error,
            details={
                "generated_files_before_interrupt": [
                    str(path) for path in generated_files
                ]
            },
        )
        print("\n⚠️ Procesamiento interrumpido por el usuario.")
        print(f"🧾 Marcador ERROR: {error_file}")
        return 130

    except Exception as error:
        error_file = mark_error(
            task,
            error,
            details={
                "failed_regions": failed_regions,
                "generated_files": [str(path) for path in generated_files],
            },
        )
        print(f"\n❌ Error general: {error}")
        print(f"🧾 Marcador ERROR: {error_file}")
        return 1

    finally:
        for dataset in datasets:
            try:
                dataset.close()
            except Exception:
                pass

    elapsed = round(timer.time() - start_time, 2)

    print("\n" + "=" * 75)
    print("✅ PROCESAMIENTO COMPLETADO")
    print(f"🛰️ Satélite : {satellite_config['name']}")
    print(f"🕒 Escaneo  : {scan_datetime:%Y-%m-%d %H:%M:%S} UTC")
    print(f"🌎 Regiones : {len(generated_files)} procesadas")
    print("❌ Fallidas : ninguna")
    print(f"⚡ Tiempo   : {elapsed} segundos")
    print(f"🧾 DONE     : {done_file}")

    if generated_files:
        print("\n💾 Archivos generados:")
        for generated_file in generated_files:
            print(f"   • {generated_file}")

    print("=" * 75)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
