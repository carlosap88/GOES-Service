"""Interpretation keys for GOES ABI RGB imagery, adapted from CIRA/NOAA guides."""

from pathlib import Path

from matplotlib import get_data_path
from PIL import Image, ImageDraw, ImageFont


LEGENDS = {
    "dmw": (("#f34e57", "Alto: ≤400 hPa"), ("#38dff8", "Medio: >400–700 hPa"),
            ("#ffe357", "Bajo: >700 hPa"), ("#142330", "Sin vector válido / no muestreado")),
    "cloud_top_phase": (
        ("#000000", "Cielo despejado"), ("#00ffff", "Agua líquida cálida"),
        ("#00ff00", "Agua superenfriada"), ("#008000", "Fase mixta"),
        ("#ff0000", "Hielo"), ("#ffffff", "Fase indeterminada"),
        ("#ff00ff", "Sin datos / DQF"),
    ),
    "airmass": (
        ("#a52815", "Chorro / VP / aire seco en altura"), ("#252071", "Masa de aire frío"),
        ("#4c762e", "Masa de aire cálido"), ("#706938", "Aire cálido menos húmedo"),
        ("#ffffff", "Nubes altas y espesas"), ("#ad7555", "Nubes medias"),
        ("#354d2b", "Nubes bajas"), ("#750e81", "Efectos en el limbo"),
    ),
    "dust_eumetsat": (
        ("#dc61cb", "Nubes de polvo"), ("#906bef", "Nubes bajas cálidas o polvo espeso"),
        ("#a67b28", "Nubes medias espesas"), ("#39641d", "Nubes medias delgadas"),
        ("#971b19", "Nubes frías espesas"), ("#160c2c", "Nubes altas de hielo delgadas"),
        ("#1711b8", "Nubes muy delgadas sobre suelo cálido"), ("#bad9f9", "Desierto diurno"),
    ),
    "ash_eumetsat": (
        ("#f12b39", "Ceniza pura"), ("#37ee98", "Dióxido de azufre (SO₂)"),
        ("#e8d979", "Ceniza mezclada con SO₂"), ("#92ad8d", "Nubes bajas de agua espesas"),
        ("#a3a758", "Nubes medias espesas"), ("#276b58", "Nubes medias delgadas"),
        ("#9c7a19", "Nubes altas de hielo espesas"), ("#0a1738", "Nubes altas delgadas"),
    ),
    "nighttime_microphysics": (
        ("#71a8bf", "Niebla"), ("#70ded6", "Nubes muy bajas cálidas"),
        ("#7bda86", "Nubes bajas frías"), ("#99b15a", "Nubes medias de agua"),
        ("#a28a4b", "Nubes medias espesas de agua o hielo"), ("#241977", "Nubes altas de hielo delgadas"),
        ("#7b1989", "Nubes altas de hielo muy delgadas"), ("#8f2114", "Nubes altas espesas"),
        ("#0b172a", "Nubes altas delgadas"), ("#ec5732", "Nubes altas muy frías y espesas"),
    ),
    "day_cloud_phase_distinction": (
        ("#8bb9db", "Nubes bajas de agua"), ("#529422", "Nubes en glaciación"),
        ("#2c6623", "Nieve"), ("#e1b50b", "Nubes altas de hielo espesas"),
        ("#a65386", "Nubes medias de agua delgadas"), ("#e04a20", "Nubes altas de hielo delgadas"),
        ("#336ba4", "Superficie terrestre"), ("#080b0a", "Agua"),
    ),
    "day_cloud_type_rgb": (
        ("#df8038", "Cirros delgados realzados"), ("#13b5de", "Nubes bajas o cielo despejado"),
        ("#04ac63", "Nieve con cielo despejado"),
    ),
    "day_land_cloud": (
        ("#87684d", "Suelo desnudo o vegetación inactiva"), ("#3d5829", "Vegetación"),
        ("#101b2b", "Agua o áreas inundadas"), ("#95958a", "Nubes bajas de agua"),
        ("#2de0e2", "Nubes altas de hielo"), ("#369d9d", "Nieve"), ("#6a9d9e", "Nubes medias de fase mixta"),
    ),
    "day_land_cloud_fire": (
        ("#686746", "Suelo desnudo o vegetación inactiva"), ("#3c592b", "Vegetación"),
        ("#121d2b", "Agua o áreas inundadas"), ("#79a6a7", "Nubes bajas o medias"),
        ("#3ce5eb", "Nubes altas de hielo espesas"), ("#308e99", "Nieve"),
        ("#2b695f", "Humo"), ("#dc2928", "Foco caliente o incendio"),
    ),
    "day_snow_fog": (
        ("#cd7fac", "Nubes de hielo o cirros"), ("#e2cc83", "Nubes de agua o niebla"),
        ("#11142b", "Océano"), ("#6f9063", "Vegetación"), ("#b74d35", "Nieve"),
    ),
    "blowing_snow_rgb": (
        ("#ed9975", "Nieve levantada por el viento"), ("#a64448", "Nieve sobre el suelo"),
        ("#51c36b", "Suelo desnudo"), ("#a7eef4", "Nubes de agua líquida o superenfriada"),
        ("#a589ed", "Nubes de hielo espesas"), ("#a0807e", "Nubes de hielo delgadas sobre nieve"),
        ("#0a0d12", "Agua"),
    ),
    "fire_temperature_cira": (
        ("#ec332c", "Incendio cálido"), ("#f48432", "Incendio muy cálido"),
        ("#f8df66", "Incendio caliente"), ("#fffbea", "Incendio muy caliente"),
        ("#801a3a", "Cicatriz de quema"), ("#b64c9c", "Tierra con cielo despejado"),
        ("#101521", "Agua, nieve o noche despejada"), ("#146984", "Nubes de agua"),
        ("#147f77", "Nubes de hielo"),
    ),
    "volcanic_emissions_so2_rgb": (
        ("#ed861c", "SO₂ alto en entorno frío"), ("#efedaa", "SO₂ alto en entorno cálido"),
        ("#53e4b1", "SO₂ en niveles bajos"), ("#43956b", "Nubes medias o altas"),
        ("#a77525", "Nubes convectivas"), ("#153957", "Nubes altas delgadas"),
        ("#2b93ad", "Océano o superficie terrestre"),
    ),
    "severe_storms_rgb": (
        ("#f5ef33", "Convección fuerte"), ("#ef8a2f", "Convección moderada"),
        ("#cf422a", "Convección débil"), ("#a1cacc", "Nubes bajas o medias de agua"),
        ("#a7d986", "Nubes medias espesas"), ("#bf426a", "Cirros finos con hielo grande"),
        ("#a63caa", "Cirros finos con hielo pequeño"), ("#b73824", "Nubes altas espesas"),
    ),
    "day_cloud_convection": (
        ("#dedc55", "Nubes bajas o medias de agua"), ("#b7b55e", "Nieve"),
        ("#777936", "Tierra con poca vegetación"), ("#ddddf1", "Nubes altas"),
        ("#8b8abb", "Cirros delgados"), ("#202b43", "Agua, inundaciones o bosques"),
    ),
    "overshooting_tops_rgb": (
        ("#de86a8", "Nubes altas de hielo"), ("#fff9ff", "Nubes muy altas y gruesas de hielo"),
        ("#bd2635/#ca8767", "Nubes medias"), ("#521f20", "Aire cálido menos húmedo"),
        ("#000444/#011100", "Aire cálido más húmedo"),
        ("#81012c", "Chorro / VP / deformación / aire seco en altura"),
    ),
}


def add_rgb_legend(image: Image.Image, product: str) -> Image.Image:
    if image.width < 80:
        return image

    width = image.width
    entries = LEGENDS[product]
    columns = (len(entries) + 1) // 2
    nominal_size = max(8, min(48, round(width * 0.012)))
    padding = min(max(4, round(nominal_size * 0.75)), max(2, width // (8 * columns)))
    cell_width = (width - padding) // columns
    size = min(nominal_size, max(7, cell_width // 3))
    font_path = Path(get_data_path()) / "fonts" / "ttf" / "DejaVuSans.ttf"
    font = ImageFont.truetype(str(font_path), size=size)
    swatch = min(round(size * 1.8), max(4, cell_width // 4))
    gap = max(2, size // 2)
    line_height = round(size * 1.3)
    text_width = cell_width - swatch - gap - padding
    row_count = (len(entries) + columns - 1) // columns
    result = Image.new("RGB", (width, image.height + 2 * padding + row_count * line_height), "black")
    result.paste(image, (0, 0))
    draw = ImageDraw.Draw(result)
    for index, (color, label) in enumerate(entries):
        row, column = divmod(index, columns)
        x = padding + column * cell_width
        y = image.height + padding + row * line_height
        colors = color.split("/")
        for segment, shade in enumerate(colors):
            left = x + segment * swatch // len(colors)
            right = x + (segment + 1) * swatch // len(colors) - 1
            draw.rectangle((left, y + 1, right, y + max(4, round(size * 0.7))),
                           fill=shade, outline="#6b6b6b")
        _draw_label(result, draw, (x + swatch + gap, y), label, font, text_width)
    return result


def _draw_label(image, draw, position, label, font, width):
    left, _, right, bottom = font.getbbox(label, anchor="lt")
    if right <= width:
        draw.text(position, label, fill="white", font=font, anchor="lt")
        return

    # Preserve a single baseline and the full label in narrow columns.
    mask = Image.new("L", (right - min(0, left), bottom), 0)
    ImageDraw.Draw(mask).text((-min(0, left), 0), label, fill=255, font=font, anchor="lt")
    mask = mask.resize((width, mask.height), Image.Resampling.LANCZOS)
    x, y = position
    image.paste("white", (x, y, x + width, y + mask.height), mask)
