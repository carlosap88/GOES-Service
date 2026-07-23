from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any, Mapping

import numpy as np


RGBArray = np.ndarray


def _default_cpt_path() -> Path:
    """
    Ruta predeterminada del CPT dentro del proyecto.

    Estructura esperada:
        <project_root>/assets/colortables/IR4AVHRR6.cpt
    """

    return (
        Path(__file__).resolve().parents[4]
        / "assets"
        / "colortables"
        / "IR4AVHRR6.cpt"
    )


@lru_cache(maxsize=16)
def _load_cpt(path: str) -> tuple[np.ndarray, np.ndarray]:
    """
    Lee un archivo GMT/Generic Mapping Tools .cpt RGB.

    Devuelve:
        positions: valores numéricos del CPT.
        colors: colores RGB normalizados a [0, 1].
    """

    cpt_path = Path(path)

    if not cpt_path.is_file():
        raise FileNotFoundError(
            f"No existe la tabla de colores CPT: {cpt_path}"
        )

    samples: dict[float, tuple[float, float, float]] = {}

    for raw_line in cpt_path.read_text(
        encoding="utf-8",
        errors="replace",
    ).splitlines():
        line = raw_line.strip()

        if not line or line.startswith("#"):
            continue

        parts = line.split()

        if parts[0] in {"B", "F", "N"}:
            continue

        if len(parts) < 8:
            continue

        try:
            z1 = float(parts[0])
            rgb1 = tuple(float(value) for value in parts[1:4])
            z2 = float(parts[4])
            rgb2 = tuple(float(value) for value in parts[5:8])
        except ValueError:
            continue

        samples[z1] = rgb1
        samples[z2] = rgb2

    if len(samples) < 2:
        raise ValueError(
            f"El archivo CPT no contiene una paleta RGB válida: {cpt_path}"
        )

    positions = np.asarray(sorted(samples), dtype=np.float32)
    colors = np.asarray(
        [samples[value] for value in positions],
        dtype=np.float32,
    )

    if np.nanmax(colors) > 1.0:
        colors /= np.float32(255.0)

    return positions, np.clip(colors, 0.0, 1.0)


def apply_cpt(
    values: np.ndarray,
    cpt_path: Path,
    *,
    value_min: float,
    value_max: float,
) -> RGBArray:
    """
    Aplica un CPT indexado a valores físicos.

    Los valores físicos se escalan linealmente al dominio numérico
    definido dentro del archivo CPT.
    """

    if value_max <= value_min:
        raise ValueError(
            "value_max debe ser mayor que value_min."
        )

    data = np.asarray(values, dtype=np.float32)
    positions, colors = _load_cpt(str(cpt_path.resolve()))

    normalized = (
        data - np.float32(value_min)
    ) / np.float32(value_max - value_min)

    cpt_values = (
        positions[0]
        + np.clip(normalized, 0.0, 1.0)
        * (positions[-1] - positions[0])
    )

    rgb = np.empty(data.shape + (3,), dtype=np.float32)

    for component in range(3):
        rgb[..., component] = np.interp(
            cpt_values,
            positions,
            colors[:, component],
        )

    rgb[~np.isfinite(data)] = 0.0
    return np.clip(rgb, 0.0, 1.0)


def enhance_ir_cpt(
    brightness_temperature_k: np.ndarray,
    config: Mapping[str, Any] | None = None,
) -> RGBArray:
    """
    Realza temperatura de brillo infrarroja usando IR4AVHRR6.cpt.

    La entrada del procesador está en Kelvin, pero el producto se
    convierte y trabaja explícitamente en grados Celsius.
    """

    settings = dict(config or {})

    cpt_path = Path(
        settings.get("cpt_path")
        or _default_cpt_path()
    )

    # Conversión obligatoria para el producto final.
    temperature_c = (
        np.asarray(brightness_temperature_k, dtype=np.float32)
        - np.float32(273.15)
    )

    minimum_c = float(
        settings.get("temperature_min_c", -103.0)
    )
    maximum_c = float(
        settings.get("temperature_max_c", 84.0)
    )

    return apply_cpt(
        temperature_c,
        cpt_path,
        value_min=minimum_c,
        value_max=maximum_c,
    )


def enhance_single_channel(
    array: np.ndarray,
    channel: int,
    variant: str = "standard",
    config: Mapping[str, Any] | None = None,
) -> RGBArray:
    """Selecciona el realce correspondiente al canal ABI."""

    settings = dict(config or {})
    enhancement = str(
        settings.get("enhancement", "automatic")
    ).strip().lower()

    if channel >= 7 and enhancement in {
        "automatic",
        "cpt",
        "ir4avhrr6",
        "mcidas_ir",
    }:
        return enhance_ir_cpt(array, settings)

    raise NotImplementedError(
        f"No existe enhancement para ABI C{channel:02d}, "
        f"variant={variant!r}, enhancement={enhancement!r}."
    )
