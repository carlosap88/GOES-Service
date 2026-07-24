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
    config: Mapping[str, Any] | None = None,
    *,
    default_path: str | None = None,
    position: str | None = None,
    margin: int | None = None,
    scale: float | None = None,
) -> Image.Image:
    """Superpone un PNG configurable conservando su relación de aspecto.

    La API principal recibe ``project_root``, ``config`` y ``default_path``. Los
    argumentos ``position``, ``margin`` y ``scale`` se mantienen por
    compatibilidad con productos anteriores que pasaban directamente la ruta de
    la imagen como segundo argumento.
    """
    legacy_path: Path | None = None
    if config is None and default_path is None:
        candidate = Path(project_root)
        if candidate.suffix:
            legacy_path = candidate
            project_root = candidate.parent
            default_path = candidate.name

    settings = dict(config or {})
    if position is not None:
        settings["position"] = str(position).replace("-", "_")
    if margin is not None:
        settings["padding_pixels"] = int(margin)
    if scale is not None:
        settings["scale"] = float(scale)

    if not _as_bool(settings.get("enabled", True)):
        return image

    fallback_path = default_path or ""
    overlay_path = legacy_path or _resolve_asset_path(
        Path(project_root),
        settings.get("image", settings.get("path")),
        fallback_path,
    )
    if not overlay_path.is_file():
        LOGGER.warning("No se encontró la imagen de interpretación: %s", overlay_path)
        return image

    width_fraction = float(settings.get("width_fraction", settings.get("width_percent", 15.0)))
    if width_fraction > 1.0:
        width_fraction /= 100.0
    width_fraction = min(max(width_fraction, 0.05), 0.40)

    padding_pixels = settings.get("padding_pixels")
    if padding_pixels is None:
        padding_fraction = float(settings.get("padding_fraction", 0.012))
        padding = max(4, int(round(min(image.size) * padding_fraction)))
    else:
        padding = max(0, int(padding_pixels))

    base = image.convert("RGBA")
    with Image.open(overlay_path) as source:
        overlay = source.convert("RGBA")
        target_width = max(1, int(round(base.width * width_fraction)))
        resize_scale = target_width / float(overlay.width)
        target_height = max(1, int(round(overlay.height * resize_scale)))
        overlay = overlay.resize((target_width, target_height), Image.Resampling.LANCZOS)

    legacy_scale = float(settings.get("scale", 1.0))
    if legacy_scale > 0 and legacy_scale != 1.0:
        overlay = overlay.resize(
            (
                max(1, int(round(overlay.width * legacy_scale))),
                max(1, int(round(overlay.height * legacy_scale))),
            ),
            Image.Resampling.LANCZOS,
        )

    max_height = max(1, base.height - 2 * padding)
    if overlay.height > max_height:
        resize_scale = max_height / float(overlay.height)
        overlay = overlay.resize(
            (max(1, int(round(overlay.width * resize_scale))), max_height),
            Image.Resampling.LANCZOS,
        )

    overlay_position = str(settings.get("position", "top_right")).strip().lower().replace("-", "_")
    coordinates = {
        "top_right": (base.width - overlay.width - padding, padding),
        "top_left": (padding, padding),
        "bottom_right": (
            base.width - overlay.width - padding,
            base.height - overlay.height - padding,
        ),
        "bottom_left": (padding, base.height - overlay.height - padding),
    }
    x, y = coordinates.get(overlay_position, coordinates["top_right"])

    opacity = float(settings.get("opacity", 1.0))
    opacity = min(max(opacity, 0.0), 1.0)
    if opacity < 1.0:
        alpha = overlay.getchannel("A").point(lambda value: int(round(value * opacity)))
        overlay.putalpha(alpha)

    base.alpha_composite(overlay, dest=(x, y))
    return base.convert("RGB")
