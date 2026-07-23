#!/usr/bin/env python3
# -*- coding: utf-8 -*-

from dataclasses import replace
from pathlib import Path

from goes_service.download import Downloader, default_download_config


def main() -> int:
    storage = Path.home() / "GOES_Test_Data"

    config = default_download_config(storage)

    # Prueba controlada:
    # solo canal 13, un escaneo y dos horas de búsqueda.
    config = replace(
        config,
        channels=tuple(range(1,17)),
        hours_back=2,
        max_scans_per_run=1,
        require_complete_scan=True,
    )

    print(f"Producto: {config.product}")
    print(f"Canales: {config.channels}")
    print(f"Almacenamiento: {config.storage_dir}")

    return Downloader(config).run()


if __name__ == "__main__":
    raise SystemExit(main())
