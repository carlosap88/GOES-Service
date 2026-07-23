from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Mapping

import numpy as np
from netCDF4 import Dataset
from pyorbital import astronomy
from pyorbital.astronomy import get_alt_az
from pyorbital.orbital import get_observer_look
from pyspectral.rayleigh import Rayleigh
from scipy.ndimage import gaussian_filter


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
    """Lee los parámetros de proyección desde un archivo ABI NetCDF."""

    if not path.is_file():
        raise FileNotFoundError(f"No existe el archivo ABI: {path}")

    with Dataset(path, mode="r") as dataset:
        projection = dataset.variables["goes_imager_projection"]
        height = float(projection.perspective_point_height)

        if (
            "x_image_bounds" in dataset.variables
            and "y_image_bounds" in dataset.variables
        ):
            x_bounds = np.asarray(
                dataset.variables["x_image_bounds"][:],
                dtype=np.float64,
            )
            y_bounds = np.asarray(
                dataset.variables["y_image_bounds"][:],
                dtype=np.float64,
            )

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
            satellite=str(getattr(dataset, "platform_ID", "GOES-19")),
            longitude=float(
                projection.longitude_of_projection_origin
            ),
            semi_major_axis=float(projection.semi_major_axis),
            semi_minor_axis=float(projection.semi_minor_axis),
            perspective_height=height,
            x1=x1,
            y1=y1,
            x2=x2,
            y2=y2,
        )


def _load_legacy_remap():
    """Carga el remapeador heredado ubicado en assets/legacy/remap.py."""

    import sys

    legacy_dir = (
        Path(__file__).resolve().parents[4]
        / "assets"
        / "legacy"
    )

    if not legacy_dir.is_dir():
        raise RuntimeError(
            f"No existe el directorio de módulos heredados: {legacy_dir}"
        )

    legacy_path = str(legacy_dir)

    if legacy_path not in sys.path:
        sys.path.insert(0, legacy_path)

    try:
        from remap import remap
    except ModuleNotFoundError as exc:
        raise RuntimeError(
            f"No se pudo importar 'remap.py' desde {legacy_dir}"
        ) from exc

    return remap


def _read_scalar(
    dataset: Dataset,
    variable_name: str,
    file_path: Path,
) -> float:
    """Lee y valida una variable escalar de un NetCDF ABI."""

    if variable_name not in dataset.variables:
        raise ValueError(
            f"El archivo no contiene {variable_name}: {file_path}"
        )

    value = float(
        np.asarray(
            dataset.variables[variable_name][:],
            dtype=np.float64,
        ).squeeze()
    )

    if not np.isfinite(value):
        raise ValueError(
            f"{variable_name} inválido ({value}) en: {file_path}"
        )

    return value


def remap_variable(
    file_path: Path,
    variable_name: str,
    domain: list[float],
    resolution: float,
    projection: AbiProjection,
) -> np.ndarray:
    """
    Remapea cualquier variable raster ABI sin calibrarla.

    Esta función contiene únicamente la parte geométrica del proceso.
    No interpreta Rad, CMI, reflectancia ni temperatura de brillo.
    """

    if not file_path.is_file():
        raise FileNotFoundError(
            f"No existe el archivo ABI: {file_path}"
        )

    with Dataset(file_path, mode="r") as dataset:
        if variable_name not in dataset.variables:
            raise ValueError(
                f"El archivo no contiene la variable "
                f"{variable_name!r}: {file_path}"
            )

    remap = _load_legacy_remap()

    grid = remap(
        str(file_path),
        variable_name,
        domain,
        resolution,
        projection.perspective_height,
        projection.semi_major_axis,
        projection.semi_minor_axis,
        projection.longitude,
        projection.x1,
        projection.y1,
        projection.x2,
        projection.y2,
    )

    data = np.asarray(
        grid.ReadAsArray(),
        dtype=np.float32,
    )

    # El remapeador heredado utiliza -1 como valor NoData.
    nodata_mask = np.isclose(data, -1.0, atol=1e-6)

    data[nodata_mask] = np.nan
    data[~np.isfinite(data)] = np.nan

    return data


def detect_reflectance_source(
    file_path: Path,
) -> tuple[str, float]:
    """
    Detecta la fuente de reflectancia disponible.

    Returns:
        ("CMI", 1.0):
            ABI-L2-CMIPF. CMI ya representa reflectancia.

        ("Rad", kappa0):
            ABI-L1b-RadF. La reflectancia se calcula como
            Rad × kappa0.
    """

    if not file_path.is_file():
        raise FileNotFoundError(
            f"No existe el archivo ABI: {file_path}"
        )

    with Dataset(file_path, mode="r") as dataset:
        variables = dataset.variables

        if "CMI" in variables:
            return "CMI", 1.0

        if "Rad" not in variables:
            raise ValueError(
                f"El archivo no contiene CMI ni Rad: {file_path}"
            )

        kappa0 = _read_scalar(
            dataset,
            "kappa0",
            file_path,
        )

        if kappa0 <= 0:
            raise ValueError(
                f"kappa0 inválido ({kappa0}) en: {file_path}"
            )

        return "Rad", kappa0


def remap_reflectance(
    file_path: Path,
    domain: list[float],
    resolution: float,
    projection: AbiProjection,
) -> np.ndarray:
    """
    Remapea y calibra una banda solar ABI como reflectancia.

    Compatible con:
        - ABI-L2-CMIPF mediante CMI.
        - ABI-L1b-RadF mediante Rad × kappa0.
    """

    variable_name, scale_factor = detect_reflectance_source(
        file_path
    )

    data = remap_variable(
        file_path=file_path,
        variable_name=variable_name,
        domain=domain,
        resolution=resolution,
        projection=projection,
    )

    if variable_name == "Rad":
        data = data * np.float32(scale_factor)

    data[~np.isfinite(data)] = np.nan
    return data.astype(np.float32, copy=False)


def _read_planck_coefficients(
    file_path: Path,
) -> tuple[float, float, float, float]:
    """Lee los coeficientes Planck de una banda térmica ABI-L1b."""

    with Dataset(file_path, mode="r") as dataset:
        fk1 = _read_scalar(dataset, "planck_fk1", file_path)
        fk2 = _read_scalar(dataset, "planck_fk2", file_path)
        bc1 = _read_scalar(dataset, "planck_bc1", file_path)
        bc2 = _read_scalar(dataset, "planck_bc2", file_path)

    if fk1 <= 0 or fk2 <= 0 or bc2 == 0:
        raise ValueError(
            "Coeficientes Planck inválidos en "
            f"{file_path}: fk1={fk1}, fk2={fk2}, "
            f"bc1={bc1}, bc2={bc2}"
        )

    return fk1, fk2, bc1, bc2


def radiance_to_brightness_temperature(
    radiance: np.ndarray,
    *,
    fk1: float,
    fk2: float,
    bc1: float,
    bc2: float,
) -> np.ndarray:
    """
    Convierte radiancia ABI en temperatura de brillo Kelvin.

    Fórmula oficial aplicada a los coeficientes almacenados
    dentro del archivo ABI-L1b.
    """

    rad = np.asarray(radiance, dtype=np.float32)

    valid = np.isfinite(rad) & (rad > 0)
    temperature = np.full(
        rad.shape,
        np.nan,
        dtype=np.float32,
    )

    with np.errstate(
        divide="ignore",
        invalid="ignore",
        over="ignore",
    ):
        temperature[valid] = (
            (
                fk2
                / np.log((fk1 / rad[valid]) + 1.0)
            )
            - bc1
        ) / bc2

    temperature[~np.isfinite(temperature)] = np.nan
    return temperature


def remap_brightness_temperature(
    file_path: Path,
    domain: list[float],
    resolution: float,
    projection: AbiProjection,
) -> np.ndarray:
    """
    Remapea una banda térmica ABI y devuelve temperatura de brillo Kelvin.

    Compatible con:
        - ABI-L2-CMIPF: CMI ya contiene temperatura de brillo.
        - ABI-L1b-RadF: Rad se convierte mediante los coeficientes Planck.
    """

    if not file_path.is_file():
        raise FileNotFoundError(
            f"No existe el archivo ABI: {file_path}"
        )

    with Dataset(file_path, mode="r") as dataset:
        variables = dataset.variables

        if "CMI" in variables:
            variable_name = "CMI"
            coefficients = None
        elif "Rad" in variables:
            variable_name = "Rad"
            coefficients = _read_planck_coefficients(file_path)
        else:
            raise ValueError(
                f"El archivo no contiene CMI ni Rad: {file_path}"
            )

    data = remap_variable(
        file_path=file_path,
        variable_name=variable_name,
        domain=domain,
        resolution=resolution,
        projection=projection,
    )

    if variable_name == "CMI":
        return data.astype(np.float32, copy=False)

    assert coefficients is not None
    fk1, fk2, bc1, bc2 = coefficients

    return radiance_to_brightness_temperature(
        data,
        fk1=fk1,
        fk2=fk2,
        bc1=bc1,
        bc2=bc2,
    )


def remap_band(
    file_path: Path,
    domain: list[float],
    resolution: float,
    projection: AbiProjection,
) -> np.ndarray:
    """
    Alias retrocompatible para bandas reflectivas.

    TrueColor puede continuar usando remap_band() sin cambios.
    Los canales térmicos deben usar remap_brightness_temperature().
    """

    return remap_reflectance(
        file_path=file_path,
        domain=domain,
        resolution=resolution,
        projection=projection,
    )


def compose_truecolor(
    ch01: np.ndarray,
    ch02: np.ndarray,
    ch03: np.ndarray,
    domain: list[float],
    observation_time: datetime,
    projection: AbiProjection,
    config: Mapping[str, Any],
) -> np.ndarray:
    """Compone una imagen TrueColor a partir de C01, C02 y C03."""

    lat = np.linspace(domain[3], domain[1], ch01.shape[0])
    lon = np.linspace(domain[0], domain[2], ch01.shape[1])
    lons, lats = np.meshgrid(lon, lat)

    utc_time = observation_time.replace(tzinfo=None)

    sun_zenith = astronomy.sun_zenith_angle(
        utc_time,
        lons,
        lats,
    )

    minimum_cosine = float(
        config.get("minimum_solar_cosine", 0.10)
    )
    cosine = np.clip(
        np.cos(np.deg2rad(sun_zenith)),
        minimum_cosine,
        1.0,
    )

    blue = np.clip(ch01 / cosine, 0.0, 1.0)
    red = np.clip(ch02 / cosine, 0.0, 1.0)
    veggie = np.clip(ch03 / cosine, 0.0, 1.0)

    if bool(config.get("rayleigh_correction", True)):
        goes_number = (
            projection.satellite
            .replace("GOES-", "")
            .replace("G", "")
        )

        _, sun_azimuth = get_alt_az(
            utc_time,
            lons,
            lats,
        )

        satellite_azimuth, satellite_elevation = (
            get_observer_look(
                projection.longitude,
                0.0,
                projection.perspective_height,
                utc_time,
                lons,
                lats,
                0,
            )
        )

        sun_azimuth = np.rad2deg(sun_azimuth) % 360.0
        satellite_azimuth = satellite_azimuth % 360.0

        azimuth_difference = np.abs(
            sun_azimuth - satellite_azimuth
        )
        azimuth_difference = np.minimum(
            azimuth_difference,
            360.0 - azimuth_difference,
        )

        satellite_zenith = 90.0 - satellite_elevation

        corrector = Rayleigh(
            f"GOES-{goes_number}",
            "abi",
            atmosphere="us-standard",
            aerosol_type="rayleigh_only",
        )

        red_reference = red * 100.0

        blue -= (
            corrector.get_reflectance(
                sun_zenith,
                satellite_zenith,
                azimuth_difference,
                "C01",
                redband=red_reference,
            )
            / 100.0
        )

        red -= (
            corrector.get_reflectance(
                sun_zenith,
                satellite_zenith,
                azimuth_difference,
                "C02",
                redband=red_reference,
            )
            / 100.0
        )

        blue = np.clip(blue, 0.0, 1.0)
        red = np.clip(red, 0.0, 1.0)

    green = np.clip(
        ((blue + red) / 2.0) * 0.93 + veggie * 0.07,
        0.0,
        1.0,
    )

    gamma = float(config.get("gamma", 2.0))
    contrast = float(config.get("contrast", 1.03))
    ocean_blue = float(config.get("ocean_blue", 1.06))
    ocean_green = float(config.get("ocean_green", 1.01))

    red = np.power(red, 1.0 / gamma)
    green = np.power(green, 1.0 / gamma)
    blue = np.power(blue, 1.0 / gamma)

    red = np.clip(
        (red - 0.5) * contrast + 0.5,
        0.0,
        1.0,
    )
    green = (
        np.clip(
            (green - 0.5) * contrast + 0.5,
            0.0,
            1.0,
        )
        * ocean_green
    )
    blue = (
        np.clip(
            (blue - 0.5) * contrast + 0.5,
            0.0,
            1.0,
        )
        * ocean_blue
    )

    rgb = np.clip(
        np.dstack((red, green, blue)),
        0.0,
        1.0,
    )

    sharpen_sigma = float(
        config.get("sharpen_sigma", 0.8)
    )
    sharpen_amount = float(
        config.get("sharpen_amount", 0.08)
    )

    if sharpen_amount > 0:
        blur = gaussian_filter(
            rgb,
            sigma=sharpen_sigma,
        )
        rgb = np.clip(
            rgb + (rgb - blur) * sharpen_amount,
            0.0,
            1.0,
        )

    return rgb
