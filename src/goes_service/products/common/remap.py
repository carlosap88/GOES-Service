from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np
from netCDF4 import Dataset
from pyproj import CRS, Transformer


@dataclass(frozen=True)
class AbiProjection:
    """Metadatos de navegación de la cuadrícula fija ABI (bordes en metros)."""

    satellite: str
    longitude: float
    semi_major_axis: float
    semi_minor_axis: float
    perspective_height: float
    x1: float
    y1: float
    x2: float
    y2: float
    sweep: str = "x"


def _axis(dataset: Dataset, name: str, height: float) -> tuple[np.ndarray, float]:
    axis = np.ma.asarray(dataset.variables[name][:], dtype=np.float64).filled(np.nan)
    if axis.ndim != 1 or axis.size < 2 or not np.isfinite(axis).all():
        raise ValueError(f"Coordenada ABI {name} inválida")
    axis *= height
    step = float((axis[-1] - axis[0]) / (axis.size - 1))
    if step == 0 or not np.allclose(np.diff(axis), step, rtol=0.01, atol=1e-5):
        raise ValueError(f"La coordenada ABI {name} no es una grilla regular")
    return axis, step


def _navigation(dataset: Dataset):
    variable = dataset.variables["goes_imager_projection"]
    height = float(variable.perspective_point_height)
    longitude = float(variable.longitude_of_projection_origin)
    major = float(variable.semi_major_axis)
    minor = float(variable.semi_minor_axis)
    sweep = str(getattr(variable, "sweep_angle_axis", "x"))
    if (
        not np.isfinite([height, longitude, major, minor]).all()
        or height <= 0
        or major < minor
        or minor <= 0
        or not -180 <= longitude <= 180
        or sweep not in {"x", "y"}
    ):
        raise ValueError("Metadatos de navegación ABI inválidos")
    x, dx = _axis(dataset, "x", height)
    y, dy = _axis(dataset, "y", height)
    x_edges = (x[0] - dx / 2, x[-1] + dx / 2)
    y_edges = (y[0] - dy / 2, y[-1] + dy / 2)
    projection = AbiProjection(
        str(getattr(dataset, "platform_ID", "GOES")),
        longitude,
        major,
        minor,
        height,
        float(min(x_edges)),
        float(max(y_edges)),
        float(max(x_edges)),
        float(min(y_edges)),
        sweep,
    )
    return projection, x, y, dx, dy


def read_projection(path: Path) -> AbiProjection:
    """Lee la navegación y los bordes reales de los píxeles del NetCDF ABI."""
    with Dataset(Path(path), mode="r") as dataset:
        projection, *_ = _navigation(dataset)
        return projection


def _transformer(projection: AbiProjection) -> Transformer:
    crs = CRS.from_proj4(
        f"+proj=geos +lon_0={projection.longitude} +h={projection.perspective_height} "
        f"+a={projection.semi_major_axis} +b={projection.semi_minor_axis} "
        f"+sweep={projection.sweep} +units=m"
    )
    return Transformer.from_crs("EPSG:4326", crs, always_xy=True)


def _read_scalar(dataset: Dataset, variable_name: str, file_path: Path) -> float:
    if variable_name not in dataset.variables:
        raise ValueError(f"El archivo no contiene {variable_name}: {file_path}")
    data = np.ma.asarray(dataset.variables[variable_name][:], dtype=np.float64)
    if data.size != 1 or np.ma.getmaskarray(data).any():
        raise ValueError(f"{variable_name} inválido en: {file_path}")
    value = float(data.filled(np.nan).item())
    if not np.isfinite(value):
        raise ValueError(f"{variable_name} inválido ({value}) en: {file_path}")
    return value


# ABI DCOMP COD/CPS: paired CF bit masks, observed in GOES-19 operational
# files. Day = bit 0 clear, not night = bit 1 set, all degradation bits clear.
_DCOMP_MASKS = np.repeat(2 ** np.arange(10), 2)
_DCOMP_VALUES = np.column_stack((np.zeros(10, dtype=int), 2 ** np.arange(10))).ravel()
_DCOMP_MEANINGS = (
    "day_algorithm_pixel_qf not_day_algorithm_pixel_qf "
    "night_algorithm_pixel_qf not_night_algorithm_pixel_qf "
    "good_quality_qf degraded_quality_qf "
    "not_degraded_quality_due_to_not_snow_or_sea_ice_qf degraded_quality_due_to_snow_or_sea_ice_qf "
    "not_degraded_quality_due_to_not_twilight_qf degraded_quality_due_to_twilight_qf "
    "not_degraded_quality_due_to_convergence_qf degraded_quality_due_to_nonconvergence_qf "
    "not_degraded_quality_due_to_not_glint_qf degraded_quality_due_to_glint_qf "
    "not_degraded_quality_due_to_cloud_phase_water_qf degraded_quality_due_to_cloud_phase_ice_qf "
    "not_degraded_quality_due_to_not_thick_cloud_qf degraded_quality_due_to_thick_cloud_qf "
    "not_degraded_quality_due_to_not_thin_cloud_qf degraded_quality_due_to_thin_cloud_qf"
).split()


def dcomp_day_good_code(quality):
    """Reject unrecognized bit layouts rather than silently reinterpreting DQF."""
    if (not np.array_equal(getattr(quality, "flag_masks", []), _DCOMP_MASKS)
            or not np.array_equal(getattr(quality, "flag_values", []), _DCOMP_VALUES)
            or str(getattr(quality, "flag_meanings", "")).split() != _DCOMP_MEANINGS):
        raise ValueError("DCOMP: esquema de bits DQF no reconocido")
    return 2


def scalar_quality_name(dataset, name):
    """TPW operational files use DQF_Overall; legacy enumerated DQF is supported."""
    return "DQF_Overall" if name == "TPW" and "DQF_Overall" in dataset.variables else "DQF"


def _read_data(dataset: Dataset, name: str, key):
    """NetCDF4 decodifica scale_factor/add_offset y máscaras exactamente una vez."""
    data = np.ma.asarray(dataset.variables[name][key], dtype=np.float32).filled(np.nan)
    data[~np.isfinite(data)] = np.nan
    if name == "IFR_Fog_Prob" and "granule_level_quality_flag" in dataset.variables:
        quality = dataset.variables["granule_level_quality_flag"]
        if quality.size == 1:
            flags = np.ma.asarray(quality[:])
        elif quality.shape == dataset.variables[name].shape:
            flags = np.ma.asarray(quality[key])
        else:
            raise ValueError("FLS: dimensiones de bandera de degradación no reconocidas")
        data = np.where(np.ma.getmaskarray(flags) | (flags.data != 0), np.nan, data)
    if name == "Phase":
        # ACTP: DQF es un campo de bits (PUG Vol. 5, tabla 5.3.6.1-2).
        # Las clases físicas requieren todos los bits en cero; 5 únicamente
        # expresa una recuperación indeterminada, nunca una fase física.
        if "DQF" not in dataset.variables:
            raise ValueError("ACTP sin variable DQF")
        quality = dataset.variables["DQF"]
        if quality.shape != dataset.variables[name].shape or quality.dimensions != dataset.variables[name].dimensions:
            raise ValueError("DQF no coincide con la dimensión de Phase")
        flags = np.ma.asarray(quality[key])
        invalid = np.ma.getmaskarray(flags) | ~np.isin(data, np.arange(6))
        invalid |= (flags.data != 0) & (data != 5)
        # DQF fuera de sus seis bits definidos no es interpretable.
        invalid |= ~np.isin(flags.data, np.arange(64))
        data[invalid] = np.nan
    # ABI radiance/CMI, ACHA and TPW use enumerated overall quality.
    # DCOMP COD/CPS instead require the verified daylight bit combination.
    qname = scalar_quality_name(dataset, name)
    if name in {"HT", "TPW", "COD", "CPS"} and qname not in dataset.variables:
        raise ValueError(f"{name} sin {qname} de calidad global")
    if name in {"Rad", "CMI", "HT", "TPW", "COD", "CPS"} and qname in dataset.variables:
        quality = dataset.variables[qname]
        if quality.shape != dataset.variables[name].shape or quality.dimensions != dataset.variables[name].dimensions:
            raise ValueError(f"{qname} no coincide con la dimensión de la variable ABI")
        good = dcomp_day_good_code(quality) if name in {"COD", "CPS"} else 0
        flags = np.ma.asarray(quality[key])
        data[np.ma.getmaskarray(flags) | (flags.data != good)] = np.nan
        if name == "TPW" and "DQF_Retrieval" in dataset.variables:
            retrieval = dataset.variables["DQF_Retrieval"]
            values = np.atleast_1d(getattr(retrieval, "flag_values", []))
            meanings = str(getattr(retrieval, "flag_meanings", "")).split()
            if (retrieval.shape != quality.shape or retrieval.dimensions != quality.dimensions
                    or len(values) != len(meanings)
                    or not any(value == 0 and label == "good_retrieval_qf"
                               for value, label in zip(values, meanings, strict=True))):
                raise ValueError("TPW: DQF_Retrieval incompatible")
            flags = np.ma.asarray(retrieval[key])
            data[np.ma.getmaskarray(flags) | (flags.data != 0)] = np.nan
    return data


def geographic_pixel_centers(
    domain: list[float], shape: tuple[int, int],
) -> tuple[np.ndarray, np.ndarray]:
    """Centros de píxel EPSG:4326, coherentes con remap_variable."""
    height, width = shape
    west, south, east, north = domain
    lon = west + (np.arange(width, dtype=np.float64) + 0.5) * (east - west) / width
    lat = north - (np.arange(height, dtype=np.float64) + 0.5) * (north - south) / height
    return lon, lat


def remap_variable(
    file_path: Path,
    variable_name: str,
    domain: list[float] | None,
    resolution: float | None,
    projection: AbiProjection | None,
) -> np.ndarray:
    """Remapea por vecino más cercano; conserva NoData y la navegación de cada banda."""
    path = Path(file_path)
    with Dataset(path, mode="r") as dataset:
        if variable_name not in dataset.variables:
            raise ValueError(f"El archivo no contiene {variable_name!r}: {path}")
        if domain is None:
            return _read_data(dataset, variable_name, np.s_[:])
        if resolution is None or not np.isfinite(resolution) or resolution <= 0:
            raise ValueError("La reproyección requiere resolución positiva en km")
        west, south, east, north = domain
        if not (-180 <= west < east <= 180 and -90 <= south < north <= 90):
            raise ValueError("Dominio geográfico ABI inválido")
        width = max(1, int((east - west) * 111.32 / resolution))
        height = max(1, int((north - south) * 111.32 / resolution))
        if width * height > 25_000_000:
            raise ValueError("Dominio remapeado excede el límite de 25 millones de píxeles")

        # La proyección recibida puede corresponder a otra banda de distinta resolución.
        # La navegación autoritativa es siempre la del archivo que contiene la variable.
        navigation, x, y, dx, dy = _navigation(dataset)
        if dataset.variables[variable_name].shape != (y.size, x.size):
            raise ValueError("La variable ABI no corresponde a los ejes x/y")
        transformer = _transformer(navigation)
        output = np.full((height, width), np.nan, dtype=np.float32)
        lon, latitude = geographic_pixel_centers(domain, output.shape)
        # Bloques de filas y ventanas de lectura: evita cargar cada disco completo.
        for start in range(0, height, 128):
            stop = min(start + 128, height)
            lat = latitude[start:stop]
            lons, lats = np.meshgrid(lon, lat)
            sx, sy = transformer.transform(lons, lats)
            ix, iy = (sx - x[0]) / dx, (sy - y[0]) / dy
            valid = (
                np.isfinite(ix)
                & np.isfinite(iy)
                & (ix >= -0.5)
                & (ix < x.size - 0.5)
                & (iy >= -0.5)
                & (iy < y.size - 0.5)
            )
            if not valid.any():
                continue
            target_indices = np.flatnonzero(valid)
            cols = np.floor(ix[valid] + 0.5).astype(np.intp)
            rows = np.floor(iy[valid] + 0.5).astype(np.intp)
            # Limita también la ventana fuente para dominios muy anchos/full disk.
            for row_start in range(int(rows.min()), int(rows.max()) + 1, 256):
                selected = (rows >= row_start) & (rows < row_start + 256)
                if not selected.any():
                    continue
                y0, y1 = int(rows[selected].min()), int(rows[selected].max()) + 1
                x0, x1 = int(cols[selected].min()), int(cols[selected].max()) + 1
                source = _read_data(dataset, variable_name, np.s_[y0:y1, x0:x1])
                target = output[start:stop].reshape(-1)
                target[target_indices[selected]] = source[
                    rows[selected] - y0, cols[selected] - x0
                ]
        return output


def detect_reflectance_source(file_path: Path) -> tuple[str, float]:
    with Dataset(file_path, mode="r") as dataset:
        if "CMI" in dataset.variables:
            return "CMI", 1.0
        if "Rad" in dataset.variables:
            factor = _read_scalar(dataset, "kappa0", file_path)
            if factor > 0:
                return "Rad", factor
            raise ValueError(f"kappa0 inválido en: {file_path}")
        raise ValueError(f"El archivo no contiene CMI ni Rad: {file_path}")


def remap_reflectance(
    file_path: Path,
    domain: list[float] | None,
    resolution: float | None,
    projection: AbiProjection | None,
) -> np.ndarray:
    path = Path(file_path)
    variable_name, scale_factor = detect_reflectance_source(path)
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
        raise ValueError(
            f"Coeficientes Planck inválidos en {file_path}: "
            f"fk1={fk1}, fk2={fk2}, bc1={bc1}, bc2={bc2}"
        )
    return fk1, fk2, bc1, bc2


def radiance_to_brightness_temperature(
    radiance: np.ndarray, *, fk1: float, fk2: float, bc1: float, bc2: float
) -> np.ndarray:
    rad = np.asarray(radiance, dtype=np.float32)
    valid = np.isfinite(rad) & (rad > 0)
    temperature = np.full(rad.shape, np.nan, dtype=np.float32)
    with np.errstate(divide="ignore", invalid="ignore", over="ignore"):
        temperature[valid] = (fk2 / np.log1p(fk1 / rad[valid]) - bc1) / bc2
    temperature[~np.isfinite(temperature)] = np.nan
    return temperature


def remap_brightness_temperature(
    file_path: Path,
    domain: list[float] | None,
    resolution: float | None,
    projection: AbiProjection | None,
) -> np.ndarray:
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


def remap_band(
    file_path: Path, domain: list[float], resolution: float, projection: AbiProjection
) -> np.ndarray:
    return remap_reflectance(file_path, domain, resolution, projection)
