from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Mapping

from PIL import Image

LOGGER = logging.getLogger(__name__)


def _as_bool(value: Any, default: bool = True) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() not in {"0", "false", "no", "off", "none"}


def _resolve_asset_path(
    project_root: Path,
    value: Any,
    default_relative_path: str,
) -> Path:
    path = Path(str(value or default_relative_path)).expanduser()
    return path if path.is_absolute() else Path(project_root) / path


def apply_image_overlay(
    image: Image.Image,
    project_root: Path,
    config: Mapping[str, Any] | None,
    *,
    default_path: str,
) -> Image.Image:
    """Superpone un PNG configurable conservando su relación de aspecto.

    La anchura se expresa como fracción de la imagen base. Por defecto se usa
    15 % y se limita a un rango operativo seguro para evitar overlays ilegibles
    o excesivamente grandes.
    """
    settings = dict(config or {})
    if not _as_bool(settings.get("enabled", True)):
        return image

    overlay_path = _resolve_asset_path(
        Path(project_root),
        settings.get("image", settings.get("path")),
        default_path,
    )
    if not overlay_path.is_file():
        LOGGER.warning("No se encontró la imagen de interpretación: %s", overlay_path)
        return image

    width_fraction = float(settings.get("width_fraction", settings.get("width_percent", 15.0)))
    if width_fraction > 1.0:
        width_fraction /= 100.0
    width_fraction = min(max(width_fraction, 0.05), 0.40)

    padding_fraction = float(settings.get("padding_fraction", 0.012))
    padding = max(4, int(round(min(image.size) * padding_fraction)))

    base = image.convert("RGBA")
    with Image.open(overlay_path) as source:
        overlay = source.convert("RGBA")
        target_width = max(1, int(round(base.width * width_fraction)))
        scale = target_width / float(overlay.width)
        target_height = max(1, int(round(overlay.height * scale)))
        overlay = overlay.resize((target_width, target_height), Image.Resampling.LANCZOS)

    max_height = max(1, base.height - 2 * padding)
    if overlay.height > max_height:
        scale = max_height / float(overlay.height)
        overlay = overlay.resize(
            (max(1, int(round(overlay.width * scale))), max_height),
            Image.Resampling.LANCZOS,
        )

    position = str(settings.get("position", "top_right")).strip().lower()
    coordinates = {
        "top_right": (base.width - overlay.width - padding, padding),
        "top_left": (padding, padding),
        "bottom_right": (
            base.width - overlay.width - padding,
            base.height - overlay.height - padding,
        ),
        "bottom_left": (padding, base.height - overlay.height - padding),
    }
    x, y = coordinates.get(position, coordinates["top_right"])

    opacity = float(settings.get("opacity", 1.0))
    opacity = min(max(opacity, 0.0), 1.0)
    if opacity < 1.0:
        alpha = overlay.getchannel("A").point(lambda value: int(round(value * opacity)))
        overlay.putalpha(alpha)

    base.alpha_composite(overlay, dest=(x, y))
    return base.convert("RGB")
