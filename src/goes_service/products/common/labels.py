from __future__ import annotations

from configparser import ConfigParser
from dataclasses import dataclass
from math import ceil, cos, isfinite, pi, sin
from pathlib import Path
from typing import Callable, Sequence

import cartopy.crs as ccrs
from matplotlib import get_data_path
from matplotlib.colors import to_rgba
from PIL import Image, ImageDraw, ImageFont

from .remap import AbiProjection


@dataclass(frozen=True)
class Label:
    text: str
    lon: float
    lat: float
    offset_x: float
    offset_y: float
    font_size: float
    text_color: tuple[int, int, int, int]
    marker: str
    marker_color: tuple[int, int, int, int]
    marker_size: float


def _color(value: str) -> tuple[int, int, int, int]:
    """Convierte cualquier color válido de Matplotlib a RGBA de Pillow."""
    red, green, blue, alpha = to_rgba(value)
    return (
        round(red * 255),
        round(green * 255),
        round(blue * 255),
        round(alpha * 255),
    )


_SUPPORTED_MARKERS = {"o", ".", "s", "^", "v", "+", "x", "D", "*", "P", "X"}


def read_labels(path: Path) -> list[Label]:
    """Lee puntos y estilos desde un INI, manteniendo compatibilidad con INI antiguos."""
    data = ConfigParser(interpolation=None)
    with path.open(encoding="utf-8-sig") as handle:
        data.read_file(handle)

    result: list[Label] = []
    for section in data.sections():
        row = data[section]
        try:
            lon_value = row.getfloat("lon")
            lat_value = row.getfloat("lat")
            if lon_value is None or lat_value is None:
                raise ValueError("lon y lat son obligatorios")
            lon = float(lon_value)
            lat = float(lat_value)
            text = row.get("label", "").strip()
            offset_x = row.getfloat("x_offset", fallback=0.05)
            offset_y = row.getfloat("y_offset", fallback=0.05)
            size = row.getfloat("size", fallback=10)
            marker_size = row.getfloat("marker_size", fallback=3)
            marker = row.get("marker_type", "o").strip()

            if not (-180 <= lon <= 180 and -90 <= lat <= 90):
                raise ValueError("lon o lat fuera de rango")
            if not text or len(text) > 100:
                raise ValueError("label debe tener entre 1 y 100 caracteres")
            if not all(isfinite(value) for value in (offset_x, offset_y, size, marker_size)):
                raise ValueError("desplazamientos y tamaños deben ser finitos")
            if not (0 < size <= 72 and 0 < marker_size <= 72):
                raise ValueError("size y marker_size deben estar entre 0 y 72")
            if marker not in _SUPPORTED_MARKERS:
                raise ValueError(
                    f"marker_type no soportado: {marker!r}. "
                    f"Valores admitidos: {', '.join(sorted(_SUPPORTED_MARKERS))}"
                )

            # color controla el texto; marker_color controla exclusivamente el símbolo.
            text_color = _color(row.get("color", "gold"))
            marker_color = _color(row.get("marker_color", "red"))
            result.append(Label(
                text=text,
                lon=lon,
                lat=lat,
                offset_x=offset_x,
                offset_y=offset_y,
                font_size=size,
                text_color=text_color,
                marker=marker,
                marker_color=marker_color,
                marker_size=marker_size,
            ))
        except (TypeError, ValueError) as exc:
            raise ValueError(f"{path.name} [{section}]: {exc}") from exc

    if not result or len(result) > 500:
        raise ValueError("El INI debe contener de 1 a 500 puntos.")
    return result


def _draw_marker(
    draw: ImageDraw.ImageDraw,
    marker: str,
    x: float,
    y: float,
    radius: int,
    color: tuple[int, ...],
    scale: float,
) -> None:
    """Dibuja los marcadores en Pillow, sin depender de una fuente de símbolos."""
    bounds = (x - radius, y - radius, x + radius, y + radius)
    outline = "black"
    line_width = max(2, round(1.2 * scale))

    if marker == "s":
        draw.rectangle(bounds, fill=color, outline=outline, width=line_width)
    elif marker in {"D", "*"}:
        count = 4 if marker == "D" else 10
        points = []
        for index in range(count):
            angle = -pi / 2 + index * 2 * pi / count
            current_radius = radius if marker == "D" or index % 2 == 0 else radius * 0.42
            points.append((x + current_radius * cos(angle), y + current_radius * sin(angle)))
        draw.polygon(points, fill=color, outline=outline)
    elif marker in {"^", "v"}:
        direction = 1 if marker == "^" else -1
        draw.polygon(
            [(x - radius, y + direction * radius),
             (x + radius, y + direction * radius), (x, y - direction * radius)],
            fill=color, outline=outline,
        )
    elif marker in {"+", "x", "P", "X"}:
        width = max(2, round((2.2 if marker in {"P", "X"} else 1.4) * scale))
        if marker in {"+", "P"}:
            draw.line((x - radius, y, x + radius, y), fill=color, width=width)
            draw.line((x, y - radius, x, y + radius), fill=color, width=width)
        if marker in {"x", "X"}:
            draw.line((x - radius, y - radius, x + radius, y + radius), fill=color, width=width)
            draw.line((x - radius, y + radius, x + radius, y - radius), fill=color, width=width)
    elif marker == ".":
        dot_radius = max(1, round(radius * 0.35))
        draw.ellipse((x-dot_radius, y-dot_radius, x+dot_radius, y+dot_radius), fill=color)
    else:  # o
        draw.ellipse(bounds, fill=color, outline=outline, width=line_width)


def _draw_points(
    image: Image.Image, path: Path, extent: Sequence[float],
    project: Callable[[float, float], tuple[float, float]],
) -> Image.Image:
    west, south, east, north = extent
    width, height = image.size
    scale = max(1.0, min(3.5, min(width, height) / 750))
    font_path = Path(get_data_path()) / "fonts" / "ttf" / "DejaVuSans.ttf"
    stroke_width = max(2, round(scale * 1.15))
    fonts: dict[int, ImageFont.FreeTypeFont] = {}
    draw = ImageDraw.Draw(image, mode="RGBA")

    def pixels(lon: float, lat: float):
        projected_x, projected_y = project(lon, lat)
        return (
            (projected_x - west) * (width - 1) / (east - west),
            (north - projected_y) * (height - 1) / (north - south),
        )

    for point in read_labels(path):
        x, y = pixels(point.lon, point.lat)
        if not (0 <= x < width and 0 <= y < height):
            continue

        radius = max(2, ceil(point.marker_size * scale * 0.75))
        _draw_marker(draw, point.marker, x, y, radius, point.marker_color, scale)

        # Los offsets se expresan en grados geográficos y solo mueven el texto.
        tx, ty = pixels(point.lon + point.offset_x, point.lat + point.offset_y)
        if not all(isfinite(value) for value in (tx, ty)):
            tx, ty = x, y

        font_size = max(11, round(point.font_size * scale * 1.4))
        if font_size not in fonts:
            fonts[font_size] = ImageFont.truetype(str(font_path), size=font_size)
        font = fonts[font_size]
        label_width = font.getlength(point.text)

        # Mantiene la etiqueta dentro de la imagen y separada del marcador.
        label_x = min(
            max(1, tx + radius + 2),
            max(1, width - label_width - stroke_width - 1),
        )
        label_y = min(max(font_size + 1, ty - radius), height - 1)
        draw.text(
            (label_x, label_y), point.text, font=font, anchor="ls",
            fill=point.text_color, stroke_width=stroke_width, stroke_fill="black",
        )
    return image


def apply_geographic_labels(image: Image.Image, extent: Sequence[float], path: Path) -> Image.Image:
    return _draw_points(image, path, extent, lambda lon, lat: (lon, lat))


def apply_native_labels(image: Image.Image, projection: AbiProjection, path: Path) -> Image.Image:
    globe = ccrs.Globe(
        semimajor_axis=projection.semi_major_axis,
        semiminor_axis=projection.semi_minor_axis,
    )
    grid = ccrs.Geostationary(
        central_longitude=projection.longitude,
        satellite_height=projection.perspective_height,
        sweep_axis="x",
        globe=globe,
    )
    geographic = ccrs.PlateCarree()
    extent = (
        min(projection.x1, projection.x2), min(projection.y1, projection.y2),
        max(projection.x1, projection.x2), max(projection.y1, projection.y2),
    )
    return _draw_points(
        image, path, extent,
        lambda lon, lat: grid.transform_point(lon, lat, geographic),
    )
