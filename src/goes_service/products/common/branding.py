from __future__ import annotations

from functools import lru_cache
from importlib.resources import files
from math import sqrt

from PIL import Image

LogoBox = tuple[int, int, int, int]


@lru_cache(maxsize=1)
def _logo() -> Image.Image:
    asset = files(__package__).joinpath("logo_DIRMA.webp")
    with asset.open("rb") as handle, Image.open(handle) as source:
        logo = source.convert("RGBA")
    box = logo.getchannel("A").getbbox()
    if box is None:
        raise ValueError("El logo DIRMA está vacío.")
    return logo.crop(box)


def logo_box(image: Image.Image, map_height: int) -> LogoBox:
    """Fit a logo rectangle of 2% of the final PNG in the lower-left map corner."""
    width, height = image.size
    logo = _logo()
    margin = min(round(min(width, map_height) * 0.012), (min(width, map_height) - 1) // 2)
    scale = min(
        sqrt((0.02 * width * height) / (logo.width * logo.height)),
        (width - 2 * margin) / logo.width,
        (map_height - 2 * margin) / logo.height,
    )
    target_width = max(1, round(logo.width * scale))
    target_height = max(1, round(logo.height * scale))
    lift = min(max(1, round(min(width, map_height) * 0.005)), max(0, map_height - margin - target_height))
    bottom = height - margin - lift
    return margin, bottom - target_height, margin + target_width, bottom


def paste_logo(image: Image.Image, box: LogoBox) -> None:
    left, top, right, bottom = box
    resized = _logo().resize((right - left, bottom - top), Image.Resampling.LANCZOS)
    image.paste(resized, (left, top), resized.getchannel("A"))
