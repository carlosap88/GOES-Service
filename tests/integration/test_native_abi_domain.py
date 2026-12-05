from datetime import datetime, timezone

import numpy as np
from netCDF4 import Dataset
from PIL import Image

from goes_service.application.container import build_container
from goes_service.domain.models import RunStatus, Scan
from goes_service.products.abi_bands import SingleChannelProduct
from goes_service.repositories.google_sheets_repository import (
    GoogleSheetsConfig,
    GoogleSheetsRepository,
)
from goes_service.services import RequestService


def test_native_domain_and_invalid_domain_do_not_block_geographic_request(
    settings, tmp_path, monkeypatch, caplog
):
    credentials = tmp_path / "credentials.json"
    credentials.touch()
    repository = GoogleSheetsRepository(GoogleSheetsConfig("test", credentials))
    geographic = {
        "PROYECCION": "EPSG:4326", "TOP": 5, "LEFT": -90,
        "RIGHT": -60, "BOTTOM": -20, "RESOLUCION": 1, "ESTADO": True,
    }
    rows = {
        "DOMINIOS": [
            {"DOMINIO_ID": "FULLDISK", "PROYECCION": "ABI", "RESOLUCION": "NATIVA",
             "ESTADO": "ACTIVO"},
            dict(geographic, DOMINIO_ID="INVALIDO", TOP=""),
            dict(geographic, DOMINIO_ID="PERU"),
        ],
        "PRODUCTOS_CONFIGURADOS": [
            {"CONFIGURACION_ID": ident, "DOMINIO_ID": domain, "PRODUCTO_ID": product,
             "ESTADO": "ACTIVO"}
            for ident, domain, product in [
                ("NATIVA", "FULLDISK", "GOES_CH10"),
                ("RGB-NATIVO", "FULLDISK", "GOES_TRUECOLOR"),
                ("INVALIDA", "INVALIDO", "GOES_CH10"),
                ("NACIONAL", "PERU", "GOES_TRUECOLOR"),
            ]
        ],
        "CATALOGO_PRODUCTOS": [
            {"PRODUCTO_ID": product, "FUENTE": "GOES", "ESTADO": True}
            for product in ("GOES_CH10", "GOES_TRUECOLOR")
        ],
    }
    monkeypatch.setattr(repository, "_read_records", rows.__getitem__)
    container = build_container(settings)
    processing = container.processing_service
    processing.request_service = RequestService(repository)
    processing.products.update({"single_channel": {"enabled": True}, "truecolor": {"enabled": True}})

    assert processing.enabled_products() == ["goes_truecolor@peru", "goes_ch10@fulldisk"]
    assert "INVALIDA" in caplog.text and "TOP" in caplog.text
    assert "RGB-NATIVO" in caplog.text and "grilla nativa ABI" in caplog.text


def test_channel_10_processes_native_grid_without_reprojection(tmp_path):
    source = tmp_path / "OR_ABI-L1b-RadF-M6C10_G19_s20263372245000.nc"
    with Dataset(source, "w") as dataset:
        dataset.createDimension("y", 40)
        dataset.createDimension("x", 64)
        radiance = dataset.createVariable("Rad", "i2", ("y", "x"), fill_value=-999)
        data = np.full((40, 64), 50, dtype=np.int16)
        data[0, 0] = -999
        radiance[:] = data
        for name, value in {
            "planck_fk1": 100.0, "planck_fk2": 300.0, "planck_bc1": 0.0, "planck_bc2": 1.0,
        }.items():
            dataset.createVariable(name, "f4").assignValue(value)

    scan = Scan(
        scan_id="native", path=source, satellite="G19",
        observed_at=datetime(2026, 12, 3, 22, 45, tzinfo=timezone.utc),
        metadata={"files": [str(source)]},
    )
    result = SingleChannelProduct(tmp_path, tmp_path / "output").process(
        scan, {"channel": 10, "domain": {"id": "FULLDISK", "projection": "ABI"},
               "show_boundaries": True},
    )
    assert result.status == RunStatus.SUCCEEDED
    assert result.outputs[0].read_bytes() == result.outputs[1].read_bytes()
    with Image.open(result.outputs[0]) as image:
        assert image.width == 64 and image.height > 40
        assert image.getpixel((0, image.height - 40)) == (0, 0, 0)
        assert image.getpixel((1, image.height - 40)) != (0, 0, 0)
