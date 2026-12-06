"""Compact Spanish interpretation keys adapted from CIRA/NOAA GOES ABI guides."""

from pathlib import Path

from matplotlib import get_data_path
from PIL import Image, ImageDraw, ImageFont


LEGENDS = {
    "airmass": (("#c75237", "Aire seco en altura"), ("#4478a8", "Aire frío"), ("#65a269", "Aire cálido")),
    "dust_eumetsat": (("#da66c5", "Polvo en suspensión"), ("#b5a0df", "Nube baja o polvo espeso"), ("#8dc3ea", "Desierto diurno")),
    "ash_eumetsat": (("#dc65a2", "Posible ceniza"), ("#5fbb62", "Posible SO₂")),
    "nighttime_microphysics": (("#70cfc7", "Niebla o nubes bajas"), ("#e74d43", "Nubes altas gruesas")),
    "day_cloud_phase_distinction": (("#98cfe8", "Nubes bajas de agua"), ("#58be63", "Nubes en glaciación"), ("#e6e13c", "Hielo alto y grueso")),
    "day_cloud_type_rgb": (("#7384d1", "Nubes de agua"), ("#e7a040", "Hielo o cirros altos")),
    "day_land_cloud": (("#b1dcee", "Hielo o nieve"), ("#e9e9eb", "Nubes de agua"), ("#689853", "Vegetación")),
    "day_land_cloud_fire": (("#f44f37", "Posibles focos calientes"), ("#5a9f54", "Vegetación"), ("#bedcea", "Nubes o nieve")),
    "day_snow_fog": (("#e17145", "Nieve"), ("#e8d849", "Niebla o nubes de agua"), ("#dd9bc5", "Cirros")),
    "blowing_snow_rgb": (("#ed9975", "Nieve levantada"), ("#882d32", "Nieve sobre el suelo"), ("#769fce", "Nubes")),
    "fire_temperature_cira": (("#e64633", "Foco con señal menor"), ("#f6dd54", "Foco con señal mayor"), ("#ffffff", "Señal térmica intensa")),
    "volcanic_emissions_so2_rgb": (("#bae198", "Posible SO₂ bajo o nube baja"),),
    "severe_storms_rgb": (("#f5ed48", "Posible ascenso intenso"), ("#dd693c", "Convección madura")),
    "day_cloud_convection": (("#e3ce56", "Nubes bajas de agua"), ("#e3e3e7", "Nubes altas"), ("#213857", "Agua o vegetación densa")),
    "overshooting_tops_rgb": (("#e3a1bd", "Nubes altas de hielo"), ("#f5efea", "Nubes muy altas y gruesas")),
}


def add_rgb_legend(image: Image.Image, product: str) -> Image.Image:
    rows = LEGENDS[product]
    # Fit small domains without covering more than half their width or height.
    if min(image.size) < 80:
        return image
    margin = max(4, round(min(image.size) * 0.012))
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
        return image

    panel = Image.new("RGBA", (width, height))
    draw = ImageDraw.Draw(panel)
    draw.rounded_rectangle((0, 0, width - 1, height - 1), radius=padding,
                           fill=(12, 16, 22, 230), outline=(205, 213, 224, 215))
    for index, (color, label) in enumerate(rows):
        y = padding + index * line_height
        draw.rectangle((padding, y + 1, padding + size - 1, y + size),
                       fill=color, outline="#cbd4df")
        draw.text((2 * padding + size, y), label, font=font, anchor="lt", fill="white")

    result = image.convert("RGBA")
    result.alpha_composite(panel, (result.width - width - margin, result.height - height - margin))
    return result.convert("RGB")
