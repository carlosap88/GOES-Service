from __future__ import annotations

from configparser import ConfigParser
from dataclasses import dataclass
from math import ceil, isfinite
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
    marker: str
    marker_color: tuple[int, ...]
    marker_size: float


def _color(value: str) -> tuple[int, ...]:
    return tuple(round(component * 255) for component in to_rgba(value))


def read_labels(path: Path) -> list[Label]:
    data = ConfigParser(interpolation=None)
    with path.open(encoding="utf-8-sig") as handle:
        data.read_file(handle)
    result = []
    for section in data.sections():
        row = data[section]
        try:
            lon, lat = row.getfloat("lon"), row.getfloat("lat")
            text = row.get("label", "").strip()
            offset_x = row.getfloat("x_offset", fallback=0.05)
            offset_y = row.getfloat("y_offset", fallback=0.05)
            size = row.getfloat("size", fallback=10)
            marker_size = row.getfloat("marker_size", fallback=3)
            marker = row.get("marker_type", "o")
            if not (-180 <= lon <= 180 and -90 <= lat <= 90):
                raise ValueError("lon o lat fuera de rango")
            if not text or len(text) > 100:
                raise ValueError("label debe tener entre 1 y 100 caracteres")
            if not all(isfinite(x) for x in (offset_x, offset_y, size, marker_size)):
                raise ValueError("desplazamientos y tamaños deben ser finitos")
            if not (0 < size <= 72 and 0 < marker_size <= 72):
                raise ValueError("tamaño de texto o marcador fuera de rango")
            if marker not in {"o", ".", "s", "^", "v", "+", "x", "D"}:
                raise ValueError("marker_type no soportado")
            result.append(Label(
                text, lon, lat, offset_x, offset_y, size,
                marker,
                _color(row.get("marker_color", "red")), marker_size,
            ))
        except (TypeError, ValueError) as exc:
            raise ValueError(f"{path.name} [{section}]: {exc}") from exc
    if not result or len(result) > 500:
        raise ValueError("El INI debe contener de 1 a 500 puntos.")
    return result


def _draw_points(
    image: Image.Image, path: Path, extent: Sequence[float],
    project: Callable[[float, float], tuple[float, float]],
) -> Image.Image:
    west, south, east, north = extent
    width, height = image.size
    scale = max(1.0, min(3.5, min(width, height) / 750))
    font_path = Path(get_data_path()) / "fonts" / "ttf" / "DejaVuSans.ttf"
    stroke_width = max(2, round(scale * 1.15))
    fonts = {}
    draw = ImageDraw.Draw(image, mode="RGBA")

    def pixels(lon: float, lat: float):
        x, y = project(lon, lat)
        return ((x - west) * (width - 1) / (east - west),
                (north - y) * (height - 1) / (north - south))

    for point in read_labels(path):
        x, y = pixels(point.lon, point.lat)
        if not (0 <= x < width and 0 <= y < height):
            continue
        r = max(2, ceil(point.marker_size * scale * 0.75))
        bounds = (x - r, y - r, x + r, y + r)
        if point.marker == "s":
            draw.rectangle(bounds, fill=point.marker_color, outline="black")
        elif point.marker == "D":
            draw.polygon([(x-r, y), (x, y-r), (x+r, y), (x, y+r)],
                         fill=point.marker_color, outline="black")
        elif point.marker in {"^", "v"}:
            d = r if point.marker == "^" else -r
            draw.polygon([(x-r, y+d), (x+r, y+d), (x, y-d)], fill=point.marker_color, outline="black")
        elif point.marker in {"+", "x"}:
            d = r if point.marker == "x" else 0
            draw.line([(x-r, y-d), (x+r, y+d)], fill=point.marker_color, width=max(3, round(3 * scale)))
            draw.line([(x+d, y-r), (x-d, y+r)], fill=point.marker_color, width=max(3, round(3 * scale)))
        else:
            draw.ellipse(bounds, fill=point.marker_color, outline="black")
        tx, ty = pixels(point.lon + point.offset_x, point.lat + point.offset_y)
        if not all(isfinite(v) for v in (tx, ty)):
            tx, ty = x, y
        size = max(11, round(point.font_size * scale * 1.4))
        if size not in fonts:
            fonts[size] = ImageFont.truetype(str(font_path), size=size)
        font = fonts[size]
        label_width = font.getlength(point.text)
        # Clamp the text to the map and separate it from its marker.
        label_x = min(max(1, tx + r + 2), max(1, width - label_width - stroke_width - 1))
        label_y = min(max(size + 1, ty - r), height - 1)
        draw.text((label_x, label_y), point.text, font=font, anchor="ls", fill="gold",
                  stroke_width=stroke_width, stroke_fill="black")
    return image


def apply_geographic_labels(image: Image.Image, extent: Sequence[float], path: Path) -> Image.Image:
    return _draw_points(image, path, extent, lambda lon, lat: (lon, lat))


def apply_native_labels(image: Image.Image, projection: AbiProjection, path: Path) -> Image.Image:
    globe = ccrs.Globe(semimajor_axis=projection.semi_major_axis, semiminor_axis=projection.semi_minor_axis)
    grid = ccrs.Geostationary(
        central_longitude=projection.longitude, satellite_height=projection.perspective_height,
        sweep_axis="x", globe=globe,
    )
    geographic = ccrs.PlateCarree()
    extent = (
        min(projection.x1, projection.x2), min(projection.y1, projection.y2),
        max(projection.x1, projection.x2), max(projection.y1, projection.y2),
    )
    return _draw_points(image, path, extent, lambda lon, lat: grid.transform_point(lon, lat, geographic))
