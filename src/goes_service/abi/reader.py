from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator, Literal

import numpy as np
from netCDF4 import Dataset


@contextmanager
def open_dataset(
    path: str | Path,
    mode: Literal["r", "w", "a", "r+"] = "r",
) -> Iterator[Dataset]:
    """
    Abre un archivo NetCDF y garantiza su cierre.

    Parameters
    ----------
    path:
        Ruta del archivo NetCDF.
    mode:
        Modo de apertura. Por defecto, solo lectura.

    Yields
    ------
    netCDF4.Dataset
        Dataset abierto.
    """
    file_path = Path(path).expanduser().resolve()

    if not file_path.is_file():
        raise FileNotFoundError(
            f"No existe el archivo NetCDF: {file_path}"
        )

    dataset = Dataset(str(file_path), mode=mode)

    try:
        yield dataset
    finally:
        dataset.close()


def variable_exists(
    dataset: Dataset,
    variable_name: str,
) -> bool:
    """
    Indica si una variable existe en el dataset.
    """
    return variable_name in dataset.variables


def read_variable(
    dataset: Dataset,
    variable_name: str,
    *,
    fill_masked: bool = True,
    fill_value: float = np.nan,
    dtype: np.dtype[Any] | type | None = np.float32,
) -> np.ndarray:
    """
    Lee una variable NetCDF como arreglo NumPy.

    Parameters
    ----------
    dataset:
        Dataset NetCDF abierto.
    variable_name:
        Nombre de la variable.
    fill_masked:
        Convierte valores enmascarados a ``fill_value``.
    fill_value:
        Valor utilizado para rellenar datos enmascarados.
    dtype:
        Tipo NumPy de salida. Use ``None`` para conservar el tipo original.

    Returns
    -------
    numpy.ndarray
        Datos de la variable.
    """
    if not variable_exists(dataset, variable_name):
        available = ", ".join(sorted(dataset.variables))

        raise KeyError(
            f"La variable '{variable_name}' no existe. "
            f"Variables disponibles: {available}"
        )

    values = dataset.variables[variable_name][:]

    if np.ma.isMaskedArray(values):
        if fill_masked:
            values = values.filled(fill_value)
        else:
            values = np.asarray(values.data)

    array = np.asarray(values)

    if dtype is not None:
        array = array.astype(dtype, copy=False)

    return array


def read_scalar(
    dataset: Dataset,
    variable_name: str,
    *,
    default: Any | None = None,
) -> Any:
    """
    Lee una variable escalar.

    Devuelve ``default`` cuando la variable no existe.
    """
    if not variable_exists(dataset, variable_name):
        return default

    value = dataset.variables[variable_name][...]

    if np.ma.isMaskedArray(value):
        value = value.filled(np.nan)

    array = np.asarray(value)

    if array.size == 0:
        return default

    return array.reshape(-1)[0].item()


def read_attribute(
    source: Dataset | Any,
    attribute_name: str,
    *,
    default: Any | None = None,
) -> Any:
    """
    Lee un atributo global o de una variable NetCDF.
    """
    if attribute_name not in source.ncattrs():
        return default

    return source.getncattr(attribute_name)


def read_variable_attributes(
    dataset: Dataset,
    variable_name: str,
) -> dict[str, Any]:
    """
    Devuelve todos los atributos de una variable.
    """
    if not variable_exists(dataset, variable_name):
        raise KeyError(
            f"La variable '{variable_name}' no existe en el dataset."
        )

    variable = dataset.variables[variable_name]

    return {
        attribute: variable.getncattr(attribute)
        for attribute in variable.ncattrs()
    }


def read_global_attributes(
    dataset: Dataset,
) -> dict[str, Any]:
    """
    Devuelve todos los atributos globales del dataset.
    """
    return {
        attribute: dataset.getncattr(attribute)
        for attribute in dataset.ncattrs()
    }


def read_coordinates(
    dataset: Dataset,
    *,
    x_name: str = "x",
    y_name: str = "y",
) -> tuple[np.ndarray, np.ndarray]:
    """
    Lee las coordenadas de navegación x e y.
    """
    x = read_variable(
        dataset,
        x_name,
        dtype=np.float64,
    )
    y = read_variable(
        dataset,
        y_name,
        dtype=np.float64,
    )

    return x, y


def read_radiance(
    dataset: Dataset,
    *,
    variable_name: str = "Rad",
) -> np.ndarray:
    """
    Lee la variable de radiancia ABI.
    """
    radiance = read_variable(
        dataset,
        variable_name,
        dtype=np.float32,
    )

    radiance[~np.isfinite(radiance)] = np.nan

    return radiance


def dataset_summary(
    dataset: Dataset,
) -> dict[str, Any]:
    """
    Genera un resumen básico del archivo NetCDF.
    """
    return {
        "file_path": str(dataset.filepath()),
        "dimensions": {
            name: len(dimension)
            for name, dimension in dataset.dimensions.items()
        },
        "variables": sorted(dataset.variables.keys()),
        "global_attributes": read_global_attributes(dataset),
    }


def inspect_netcdf(
    path: str | Path,
) -> dict[str, Any]:
    """
    Abre un archivo NetCDF y devuelve un resumen general.
    """
    with open_dataset(path) as dataset:
        return dataset_summary(dataset)
