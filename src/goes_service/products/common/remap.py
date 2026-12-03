from __future__ import annotations

import io
import logging
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from netCDF4 import Dataset

LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True)
class AbiProjection:
    """Metadatos de navegación de la cuadrícula fija ABI."""

    satellite: str
    longitude: float
    semi_major_axis: float
    semi_minor_axis: float
    perspective_height: float
    x1: float
    y1: float
    x2: float
    y2: float


def read_projection(path: Path) -> AbiProjection:
    """Lee los parámetros de proyección desde un NetCDF ABI."""
    file_path = Path(path)
    if not file_path.is_file():
        raise FileNotFoundError(f"No existe el archivo ABI: {file_path}")

    with Dataset(file_path, mode="r") as dataset:
        projection = dataset.variables["goes_imager_projection"]
        height = float(projection.perspective_point_height)
        if "x_image_bounds" in dataset.variables and "y_image_bounds" in dataset.variables:
            x_bounds = np.asarray(dataset.variables["x_image_bounds"][:], dtype=np.float64)
            y_bounds = np.asarray(dataset.variables["y_image_bounds"][:], dtype=np.float64)
            x1 = float(x_bounds[0] * height)
            x2 = float(x_bounds[1] * height)
            y1 = float(y_bounds[1] * height)
            y2 = float(y_bounds[0] * height)
        else:
            x = np.asarray(dataset.variables["x"][:], dtype=np.float64)
            y = np.asarray(dataset.variables["y"][:], dtype=np.float64)
            x1 = float(x[0] * height)
            x2 = float(x[-1] * height)
            y1 = float(y[0] * height)
            y2 = float(y[-1] * height)

        return AbiProjection(
            satellite=str(getattr(dataset, "platform_ID", "GOES")),
            longitude=float(projection.longitude_of_projection_origin),
            semi_major_axis=float(projection.semi_major_axis),
            semi_minor_axis=float(projection.semi_minor_axis),
            perspective_height=height,
            x1=x1,
            y1=y1,
            x2=x2,
            y2=y2,
        )


def _load_legacy_remap():
    import sys

    legacy_dir = Path(__file__).resolve().parents[4] / "assets" / "legacy"
    if not legacy_dir.is_dir():
        raise RuntimeError(f"No existe el directorio de módulos heredados: {legacy_dir}")
    legacy_path = str(legacy_dir)
    if legacy_path not in sys.path:
        sys.path.insert(0, legacy_path)
    try:
        from remap import remap
    except ModuleNotFoundError as exc:
        raise RuntimeError(f"No se pudo importar 'remap.py' desde {legacy_dir}") from exc
    return remap


def _read_scalar(dataset: Dataset, variable_name: str, file_path: Path) -> float:
    if variable_name not in dataset.variables:
        raise ValueError(f"El archivo no contiene {variable_name}: {file_path}")
    value = float(np.asarray(dataset.variables[variable_name][:], dtype=np.float64).squeeze())
    if not np.isfinite(value):
        raise ValueError(f"{variable_name} inválido ({value}) en: {file_path}")
    return value


def remap_variable(file_path: Path, variable_name: str, domain: list[float] | None, resolution: float | None, projection: AbiProjection | None) -> np.ndarray:
    """Lee la grilla nativa si no hay dominio o remapea al dominio geográfico."""
    path = Path(file_path)
    if not path.is_file():
        raise FileNotFoundError(f"No existe el archivo ABI: {path}")
    with Dataset(path, mode="r") as dataset:
        if variable_name not in dataset.variables:
            raise ValueError(f"El archivo no contiene {variable_name!r}: {path}")
        if domain is None:
            native = np.ma.asarray(dataset.variables[variable_name][:], dtype=np.float32)
            return native.filled(np.nan)
    if projection is None or resolution is None:
        raise ValueError("La reproyección requiere resolución y parámetros de navegación ABI.")

    remap = _load_legacy_remap()
    buffer = io.StringIO()
    with redirect_stdout(buffer), redirect_stderr(buffer):
        grid = remap(
            str(path), variable_name, domain, resolution,
            projection.perspective_height, projection.semi_major_axis,
            projection.semi_minor_axis, projection.longitude,
            projection.x1, projection.y1, projection.x2, projection.y2,
        )
    debug_output = buffer.getvalue().strip()
    if debug_output:
        LOGGER.debug("Salida del remapeador para %s:\n%s", path.name, debug_output)

    data = np.asarray(grid.ReadAsArray(), dtype=np.float32)
    data[np.isclose(data, -1.0, atol=1e-6)] = np.nan
    data[~np.isfinite(data)] = np.nan
    return data


def remap_reflectance(file_path: Path, domain: list[float] | None, resolution: float | None, projection: AbiProjection | None) -> np.ndarray:
    path = Path(file_path)
    with Dataset(path, mode="r") as dataset:
        if "CMI" in dataset.variables:
            variable_name, scale_factor = "CMI", 1.0
        elif "Rad" in dataset.variables:
            variable_name = "Rad"
            scale_factor = _read_scalar(dataset, "kappa0", path)
            if scale_factor <= 0:
                raise ValueError(f"kappa0 inválido ({scale_factor}) en: {path}")
        else:
            raise ValueError(f"El archivo no contiene CMI ni Rad: {path}")
    data = remap_variable(path, variable_name, domain, resolution, projection)
    if variable_name == "Rad":
        data = data * np.float32(scale_factor)
    data[~np.isfinite(data)] = np.nan
    return data.astype(np.float32, copy=False)


def _read_planck_coefficients(file_path: Path) -> tuple[float, float, float, float]:
    with Dataset(file_path, mode="r") as dataset:
        fk1 = _read_scalar(dataset, "planck_fk1", file_path)
        fk2 = _read_scalar(dataset, "planck_fk2", file_path)
        bc1 = _read_scalar(dataset, "planck_bc1", file_path)
        bc2 = _read_scalar(dataset, "planck_bc2", file_path)
    if fk1 <= 0 or fk2 <= 0 or bc2 == 0:
        raise ValueError(f"Coeficientes Planck inválidos en {file_path}: fk1={fk1}, fk2={fk2}, bc1={bc1}, bc2={bc2}")
    return fk1, fk2, bc1, bc2


def radiance_to_brightness_temperature(radiance: np.ndarray, *, fk1: float, fk2: float, bc1: float, bc2: float) -> np.ndarray:
    rad = np.asarray(radiance, dtype=np.float32)
    valid = np.isfinite(rad) & (rad > 0)
    temperature = np.full(rad.shape, np.nan, dtype=np.float32)
    with np.errstate(divide="ignore", invalid="ignore", over="ignore"):
        temperature[valid] = (fk2 / np.log((fk1 / rad[valid]) + 1.0) - bc1) / bc2
    temperature[~np.isfinite(temperature)] = np.nan
    return temperature


def remap_brightness_temperature(file_path: Path, domain: list[float] | None, resolution: float | None, projection: AbiProjection | None) -> np.ndarray:
    path = Path(file_path)
    with Dataset(path, mode="r") as dataset:
        if "CMI" in dataset.variables:
            variable_name, coefficients = "CMI", None
        elif "Rad" in dataset.variables:
            variable_name, coefficients = "Rad", _read_planck_coefficients(path)
        else:
            raise ValueError(f"El archivo no contiene CMI ni Rad: {path}")
    data = remap_variable(path, variable_name, domain, resolution, projection)
    if variable_name == "CMI":
        return data.astype(np.float32, copy=False)
    assert coefficients is not None
    fk1, fk2, bc1, bc2 = coefficients
    return radiance_to_brightness_temperature(data, fk1=fk1, fk2=fk2, bc1=bc1, bc2=bc2)


def remap_band(file_path: Path, domain: list[float], resolution: float, projection: AbiProjection) -> np.ndarray:
    return remap_reflectance(file_path, domain, resolution, projection)
