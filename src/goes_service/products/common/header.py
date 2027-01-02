from __future__ import annotations

import re
import textwrap
from collections.abc import Callable
from datetime import timedelta, timezone
from pathlib import Path

from matplotlib import get_data_path
from PIL import Image, ImageDraw, ImageFont

from goes_service.domain.models import Scan

from .branding import LogoBox, logo_box, paste_logo


def add_product_header(
    image: Image.Image, scan: Scan, product: str, source_id: str = "GOES",
    *, sensor: str = "ABI", footer: Callable[[Image.Image, LogoBox], Image.Image] | None = None,
) -> Image.Image:
    platform = re.fullmatch(r"(?:GOES[-_ ]?|G)(\d{2})", scan.satellite.strip(), re.I)
    if platform is None:
        platform = re.fullmatch(r"GOES[-_]?(\d{2})", source_id, re.I)
    label = f"GOES-{platform[1]}" if platform else source_id
    observed_at = scan.observed_at
    timing = "HORA NO DISPONIBLE"
    if observed_at is not None:
        utc = observed_at.replace(tzinfo=observed_at.tzinfo or timezone.utc).astimezone(timezone.utc)
        lima = utc.astimezone(timezone(timedelta(hours=-5)))
        timing = f"{utc:%Y-%m-%d %H:%M} UTC (Local LIM {lima:%H:%M})"
    title = f"{label} {sensor} {product} {timing} | DIRMA - FAP"

    font_path = Path(get_data_path()) / "fonts" / "ttf" / "DejaVuSansMono.ttf"
    minimum_size = min(12, max(1, image.width // 4))
    font_size = max(minimum_size, round(image.width * 0.021))
    font = ImageFont.truetype(str(font_path), size=font_size)
    padding = min(max(1, round(font.size * 0.45)), image.width // 8)
    available_width = image.width - 2 * padding
    if font.getlength(title) > available_width and font.size > minimum_size:
        size = max(minimum_size, int(font.size * available_width / font.getlength(title)))
        font = ImageFont.truetype(str(font_path), size=size)
    columns = max(1, int(available_width / font.getlength("M")))
    lines = textwrap.fill(title, width=columns)
    draw = ImageDraw.Draw(image)
    _, top, _, bottom = draw.multiline_textbbox((0, 0), lines, font=font)
    header_height = bottom - top + 2 * padding
    result = Image.new("RGB", (image.width, image.height + header_height), "black")
    result.paste(image, (0, header_height))
    ImageDraw.Draw(result).multiline_text((padding, padding - top), lines, font=font, fill="white")
    box = logo_box(result, image.height)
    if footer is not None:
        result = footer(result, box)
    paste_logo(result, box)
    return result
