from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any, Mapping

import numpy as np


RGBArray = np.ndarray
_PROJECT_ROOT = Path(__file__).resolve().parents[4]
_DEFAULT_CPT = Path("assets/colortables/IR4AVHRR6.cpt")
_VISIBLE_CPT = Path("assets/legacy/Colortables/Square Root Visible Enhancement.cpt")
_VISIBLE_CHANNELS = frozenset({1, 2, 3, 4, 5, 6})
_BAND07_CPT = Path("assets/legacy/Colortables/SVGAIR2_TEMP.cpt")
_WATER_VAPOR_CPT = Path("assets/legacy/Colortables/WVCOLOR35.cpt")
_WATER_VAPOR_CHANNELS = frozenset({8, 9, 10})
_BAND09_ALT_PRODUCT_IDS = frozenset({"GOES_CH09_ALT", "GOES_BAND09_ALT"})
_BAND09_ALT_CPT = Path("assets/colortables/BAND09_ALT.cpt")
_BAND09_ALT_MIN_K = 170.0
_BAND09_ALT_MAX_K = 330.0


def _normalized_product_id(config: Mapping[str, Any]) -> str:
    """Devuelve el identificador operacional normalizado del producto."""
    return str(
        config.get("product_id")
        or config.get("_product_id")
        or ""
    ).strip().upper()


def _configured_channel(config: Mapping[str, Any]) -> int | None:
    """Obtiene el canal ABI configurado sin ocultar errores de configuración."""
    value = config.get("channel")
    if value is None:
        return None
    try:
        channel = int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Canal ABI inválido para seleccionar CPT: {value!r}.") from exc
    if not 1 <= channel <= 16:
        raise ValueError(f"El canal ABI debe estar entre 1 y 16: {channel}.")
    return channel


def _is_band09_alt(config: Mapping[str, Any]) -> bool:
    """Identifica de forma inequívoca el producto alternativo del canal 09."""
    return _normalized_product_id(config) in _BAND09_ALT_PRODUCT_IDS


def _default_cpt_for(config: Mapping[str, Any]) -> Path:
    """Selecciona la paleta científica predeterminada según el canal ABI."""
    channel = _configured_channel(config)
    if channel in _VISIBLE_CHANNELS:
        return _VISIBLE_CPT
    if channel == 7:
        return _BAND07_CPT
    if channel in _WATER_VAPOR_CHANNELS:
        return _WATER_VAPOR_CPT
    return _DEFAULT_CPT


def _resolve_cpt_path(config: Mapping[str, Any]) -> Path:
    """Resuelve el CPT efectivo sin depender del directorio de ejecución.

    Reglas de precedencia:

    1. ``GOES_CH09_ALT`` conserva siempre ``BAND09_ALT.cpt``.
    2. Una ruta ``cpt_path`` explícita se respeta para productos normales.
    3. ABI C01-C06 usan ``Square Root Visible Enhancement.cpt``.
    4. ABI C07 usa ``SVGAIR2_TEMP.cpt``.
    5. ABI C08, C09 y C10 usan ``WVCOLOR35.cpt``.
    6. Los demás canales térmicos usan ``IR4AVHRR6.cpt``.
    """
    if _is_band09_alt(config):
        configured: Any = _BAND09_ALT_CPT
    else:
        configured = config.get("cpt_path") or _default_cpt_for(config)

    path = Path(str(configured)).expanduser()
    if not path.is_absolute():
        path = _PROJECT_ROOT / path
    path = path.resolve()

    if not path.is_file():
        raise FileNotFoundError(f"No existe la tabla de colores CPT: {path}")
    return path


@lru_cache(maxsize=32)
def _load_cpt(path: str) -> tuple[np.ndarray, np.ndarray]:
    """Lee una tabla GMT CPT RGB y devuelve nodos y colores normalizados."""
    cpt_path = Path(path)
    samples: dict[float, tuple[float, float, float]] = {}

    for raw_line in cpt_path.read_text(
        encoding="utf-8",
        errors="replace",
    ).splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue

        parts = line.split()
        if parts[0] in {"B", "F", "N"} or len(parts) < 8:
            continue

        try:
            z1 = float(parts[0])
            rgb1 = (float(parts[1]), float(parts[2]), float(parts[3]))
            z2 = float(parts[4])
            rgb2 = (float(parts[5]), float(parts[6]), float(parts[7]))
        except ValueError:
            continue

        samples[z1] = rgb1
        samples[z2] = rgb2

    if len(samples) < 2:
        raise ValueError(
            f"El archivo CPT no contiene una paleta RGB válida: {cpt_path}"
        )

    ordered_samples = sorted(samples.items(), key=lambda item: item[0])
    positions = np.asarray(
        [position for position, _ in ordered_samples],
        dtype=np.float32,
    )
    colors = np.asarray(
        [color for _, color in ordered_samples],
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
    """Aplica una tabla CPT a valores físicos dentro del rango indicado."""
    if value_max <= value_min:
        raise ValueError("value_max debe ser mayor que value_min.")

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


def enhance_reflective_cpt(
    reflectance: np.ndarray,
    config: Mapping[str, Any] | None = None,
) -> RGBArray:
    """Aplica Square Root Visible Enhancement a ABI C01-C06."""
    settings = dict(config or {})
    cpt_path = _resolve_cpt_path(settings)
    data = np.asarray(reflectance, dtype=np.float32)
    valid = data[np.isfinite(data)]
    if valid.size == 0:
        raise ValueError("El canal visible no contiene reflectancias válidas.")

    low = float(settings.get("percentile_low", 1.0))
    high = float(settings.get("percentile_high", 99.0))
    if not 0 <= low < high <= 100:
        raise ValueError("percentile_low/high deben cumplir 0 <= low < high <= 100.")

    minimum = float(np.nanpercentile(valid, low))
    maximum = float(np.nanpercentile(valid, high))
    if not np.isfinite(minimum) or not np.isfinite(maximum) or maximum <= minimum:
        minimum = float(np.nanmin(valid))
        maximum = float(np.nanmax(valid))
    if maximum <= minimum:
        maximum = minimum + 1.0

    return apply_cpt(data, cpt_path, value_min=minimum, value_max=maximum)


def enhance_ir_cpt(
    brightness_temperature_k: np.ndarray,
    config: Mapping[str, Any] | None = None,
) -> RGBArray:
    """Realza temperatura de brillo infrarroja mediante el CPT configurado."""
    settings = dict(config or {})
    cpt_path = _resolve_cpt_path(settings)
    temperature_k = np.asarray(brightness_temperature_k, dtype=np.float32)

    if _is_band09_alt(settings):
        return apply_cpt(
            temperature_k,
            cpt_path,
            value_min=_BAND09_ALT_MIN_K,
            value_max=_BAND09_ALT_MAX_K,
        )

    temperature_c = temperature_k - np.float32(273.15)
    minimum_c = float(settings.get("temperature_min_c", -103.0))
    maximum_c = float(settings.get("temperature_max_c", 84.0))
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
    """Selecciona y aplica el realce configurado para un canal ABI."""
    settings = dict(config or {})
    settings.setdefault("channel", channel)
    enhancement = str(
        settings.get("enhancement", "automatic")
    ).strip().lower()

    if channel >= 7 and enhancement in {
        "automatic",
        "cpt",
        "ir4avhrr6",
        "mcidas_ir",
        "svgair2_temp",
        "wvcolor35",
        "water_vapor",
    }:
        return enhance_ir_cpt(array, settings)

    raise NotImplementedError(
        f"No existe enhancement para ABI C{channel:02d}, "
        f"variant={variant!r}, enhancement={enhancement!r}."
    )
