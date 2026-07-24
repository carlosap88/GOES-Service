#!/usr/bin/env python3
# -*- coding: utf-8 -*-

from pathlib import Path

import numpy as np
from netCDF4 import Dataset

from goes_service.products.truecolor.processor import remap_band


ROOT = (
    Path.home()
    / "GOES_Test_Data"
    / "Input"
    / "GOES"
    / "G19"
    / "ABI-L1b-RadF"
)

# Ajusta estos valores si tu producto TrueColor usa otro dominio.
DOMAIN = [-85.0, -21.0, -65.0, 1.0]
RESOLUTION = 1.0


def latest_file(band: str) -> Path:
    files = sorted((ROOT / band).glob("*.nc"))

    if not files:
        raise FileNotFoundError(
            f"No se encontraron archivos para {band}"
        )

    return files[-1]



def read_metadata(file_path: Path) -> dict[str, float]:
    with Dataset(file_path, "r") as ds:
        projection = ds.variables["goes_imager_projection"]

        h = float(
            projection.perspective_point_height
        )

        x = np.asarray(
            ds.variables["x"][:],
            dtype=np.float64,
        )

        y = np.asarray(
            ds.variables["y"][:],
            dtype=np.float64,
        )

        return {
            "h": h,
            "a": float(
                projection.semi_major_axis
            ),
            "b": float(
                projection.semi_minor_axis
            ),
            "longitude": float(
                projection.longitude_of_projection_origin
            ),

            # ABI almacena x/y como ángulos en radianes.
            # El remap heredado espera coordenadas proyectadas.
            "x1": float(x[0] * h),
            "y1": float(y[0] * h),
            "x2": float(x[-1] * h),
            "y2": float(y[-1] * h),
        }


def print_stats(
    name: str,
    data: np.ndarray,
) -> None:
    finite = data[np.isfinite(data)]

    if finite.size == 0:
        print(f"{name}: no contiene valores válidos")
        return

    unique_values = np.unique(finite)

    print(
        f"{name}: "
        f"shape={data.shape}, "
        f"min={finite.min():.6f}, "
        f"max={finite.max():.6f}, "
        f"mean={finite.mean():.6f}, "
        f"unique={unique_values.size}"
    )


def main() -> None:
    files = {
        "C01": latest_file("B01"),
        "C02": latest_file("B02"),
        "C03": latest_file("B03"),
    }

    metadata = read_metadata(files["C01"])


    print("\nMetadatos de navegación:")
    for key, value in metadata.items():
        print(f"  {key}: {value}")

        
    for channel, file_path in files.items():
        print(f"\nProcesando {channel}")
        print(f"Archivo: {file_path.name}")

        data = remap_band(
            file_path=file_path,
            domain=DOMAIN,
            resolution=RESOLUTION,
            metadata=metadata,
        )

        print_stats(channel, data)


if __name__ == "__main__":
    main()
