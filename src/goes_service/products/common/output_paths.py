from __future__ import annotations

import re
from pathlib import Path

_DOMAINS = {
    "PERU": "Peru",
    "SUDAMERICA": "Sudamerica",
    "LIMA": "Lima",
    "FULLDISK": "FullDisk",
}
_PRODUCTS = {
    "GOES_TRUECOLOR": "TrueColor",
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
    channel = re.fullmatch(r"GOES_CH(\d{2}(_ALT)?)", product)
    folder = f"B{channel[1]}" if channel else _PRODUCTS.get(product, product)
    return root / satellite / _DOMAINS.get(domain, domain) / folder


def publication_relative_path(relative: Path) -> Path:
    """Translate a path from the DIRMA disk to the stable publication tree."""
    satellite, domain, product, *rest = relative.parts
    satellite = re.sub(r"^G(\d{2})$", r"GOES\1", satellite)
    channel = re.fullmatch(r"B(\d{2}(_ALT)?)", product)
    product_id = f"GOES_CH{channel[1]}" if channel else next(
        (key for key, folder in _PRODUCTS.items() if folder == product), product
    )
    return Path(domain.upper(), satellite, product_id, *rest)
