"""Compact Spanish interpretation keys adapted from CIRA/NOAA GOES ABI guides."""

from pathlib import Path

from matplotlib import get_data_path
from PIL import Image, ImageDraw, ImageFont


_ASSET_DIR = Path(__file__).with_name("legend_assets")
_TOPS_LEGEND = (("#e3a1bd", "Nubes altas de hielo"), ("#f5efea", "Nubes muy altas y gruesas"))


def add_rgb_legend(image: Image.Image, product: str) -> Image.Image:
    # Fit small domains without covering more than half their width or height.
    if min(image.size) < 80:
        return image
    margin = max(4, round(min(image.size) * 0.012))
    asset_path = _ASSET_DIR / f"{product}.webp"
    if product != "overshooting_tops_rgb":
        with Image.open(asset_path) as source:
            scale = min(image.width * 0.25 / source.width, image.height * 0.46 / source.height)
            panel = source.convert("RGBA").resize(
                (max(1, round(source.width * scale)), max(1, round(source.height * scale))),
                Image.Resampling.LANCZOS,
            )
    else:
        panel = _build_tops_legend(image)
        if panel is None:
            return image

    result = image.convert("RGBA")
    result.alpha_composite(panel, (result.width - panel.width - margin,
                                   result.height - panel.height - margin))
    return result.convert("RGB")


def _build_tops_legend(image: Image.Image) -> Image.Image | None:
    rows = _TOPS_LEGEND
    font_path = Path(get_data_path()) / "fonts" / "ttf" / "DejaVuSans.ttf"
    for size in range(min(36, max(12, round(image.width * 0.016))), 7, -1):
        font = ImageFont.truetype(str(font_path), size=size)
        padding = max(4, size // 2)
        line_height = round(size * 1.4)
        width = round(max(font.getlength(label) for _, label in rows)) + size + 3 * padding
        height = len(rows) * line_height + 2 * padding
        if width <= image.width // 2 and height <= image.height // 2:
            break
    else:
        return None

    panel = Image.new("RGBA", (width, height))
    draw = ImageDraw.Draw(panel)
    draw.rounded_rectangle((0, 0, width - 1, height - 1), radius=padding,
                           fill="#202124", outline=(205, 213, 224, 215))
    for index, (color, label) in enumerate(rows):
        y = padding + index * line_height
        draw.rectangle((padding, y + 1, padding + size - 1, y + size),
                       fill=color, outline="#cbd4df")
        draw.text((2 * padding + size, y), label, font=font, anchor="lt", fill="white")

    return panel
