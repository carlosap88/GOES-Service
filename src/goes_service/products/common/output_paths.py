from __future__ import annotations

import re
from pathlib import Path

from goes_service.core.image_names import image_prefix

_DOMAINS = {
    "PERU": "PERU",
    "SUDAMERICA": "Sudamerica",
    "LIMA": "Lima",
    "FULLDISK": "FullDisk",
}
_RGB_DAY_NIGHT = "GOES_RGB_DIA_NOCHE_DIRMA"

_PRODUCTS = {
    "GOES_TRUECOLOR": "TrueColor",
    "GOES_GEOCOLOR_CIRA": "GeoColor_CIRA",
    "GOES_CLOUD_TOP_PHASE": "Cloud_Top_Phase",
    _RGB_DAY_NIGHT: "RGB_Dia_Noche_DIRMA",
    "GOES_SIMPLE_WATER_VAPOR": "Simple_Water_Vapor",
    "GOES_BANDS": "Bands",
}


def product_directory(
    root: Path, domain: str, satellite: str, product: str, layout: str,
) -> Path:
    if layout != "dirma":
        return root / domain / satellite / product
    if any(not re.fullmatch(r"[A-Z0-9][A-Z0-9._-]*", part)
           for part in (domain, satellite, product)):
        raise ValueError("Identificador de dominio, satélite o producto inválido para la ruta DIRMA.")
    satellite = re.sub(r"^GOES[-_]?(\d{2})$", r"G\1", satellite)
    product, separator, layer = product.partition("__")
    channel = re.fullmatch(r"GOES_CH(\d{2}(_ALT)?)", product)
    folder = f"B{channel[1]}" if channel else _PRODUCTS.get(product, product)
    if product.startswith("GOES_BANDS_C"):
        folder = "Bands_" + product.rsplit("_", 1)[1]
    if not channel and product != _RGB_DAY_NIGHT:
        folder += f"{separator}{layer}"
    return root / satellite / _DOMAINS.get(domain, domain) / folder


def publication_relative_path(relative: Path) -> Path:
    """Translate a path from the DIRMA disk to the stable publication tree."""
    satellite, domain, product, *rest = relative.parts
    satellite = re.sub(r"^G(\d{2})$", r"GOES\1", satellite)
    product, separator, layer = product.partition("__")
    channel = re.fullmatch(r"B(\d{2}(_ALT)?)", product)
    product_id = f"GOES_CH{channel[1]}" if channel else next(
        (key for key, folder in _PRODUCTS.items() if folder == product), product
    )
    if re.fullmatch(r"Bands_C\d{2}", product):
        product_id = f"GOES_{product.upper()}"
    if (channel or product_id == _RGB_DAY_NIGHT) and not separator and rest:
        prefix = image_prefix(satellite, product_id)
        match = re.fullmatch(
            rf"{re.escape(prefix)}__(.+)_(?:latest|\d{{8}}T\d{{4,6}}Z)\.png",
            rest[-1],
        )
        if match:
            separator, layer = "__", match[1]
    return Path(domain.upper(), satellite, f"{product_id}{separator}{layer}", *rest)


def latest_filename(satellite: str, product: str) -> str:
    return f"{image_prefix(satellite, product)}_latest.png"


def legacy_latest_filenames(satellite: str, product: str) -> tuple[str, ...]:
    descriptive = re.sub(
        r"^G(\d{2})_", r"GOES\1_", latest_filename(satellite, product)
    )
    return ("latest.png", descriptive)


def is_latest_image(path: Path) -> bool:
    return path.name == "latest.png" or path.name.endswith("_latest.png")


def latest_images_by_series(root: Path) -> list[Path]:
    aliases = {}
    for path in sorted(root.glob("*/*/*/*latest.png")):
        if not path.is_file():
            continue
        satellite, product = path.parent.parent.name, path.parent.name
        series = path.parent
        if product == _PRODUCTS[_RGB_DAY_NIGHT] or re.fullmatch(r"B\d{2}(?:_ALT)?", product):
            _, satellite, product, _ = publication_relative_path(
                path.relative_to(root)
            ).parts
            series = path.parent / product
        names = (*legacy_latest_filenames(satellite, product), latest_filename(satellite, product))
        if path.name in names:
            priority = names.index(path.name)
            if series not in aliases or aliases[series][0] < priority:
                aliases[series] = (priority, path)
    return sorted(path for _, path in aliases.values())


def flat_latest_filename(domain: str, satellite: str, product: str) -> str:
    return f"{image_prefix(satellite, product)}_{domain.upper()}_latest.png"

