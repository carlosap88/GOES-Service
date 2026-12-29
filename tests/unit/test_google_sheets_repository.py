from __future__ import annotations

from types import SimpleNamespace

import gspread
import pytest

from goes_service.repositories.google_sheets_repository import (
    GoogleSheetsConfig,
    GoogleSheetsRepository,
    GoogleSheetsRepositoryError,
)


class _Worksheet:
    def __init__(self, title: str) -> None:
        self.title = title


class _Spreadsheet:
    def worksheet(self, name: str):
        raise gspread.WorksheetNotFound(name)

    def worksheets(self):
        return [
            _Worksheet("PRODUCTOS_CONFIGURADOS"),
            _Worksheet("DOMINIOS"),
            _Worksheet("CATALOGO_PRODUCTOS"),
        ]


def _repository(requests_sheet: str = "PRODUCTOS_CONFIGURADOS") -> GoogleSheetsRepository:
    repository = GoogleSheetsRepository.__new__(GoogleSheetsRepository)
    repository._config = SimpleNamespace(
        requests_sheet=requests_sheet,
        domains_sheet="DOMINIOS",
        products_sheet="CATALOGO_PRODUCTOS",
        labels_column="ARCHIVO_ETIQUETAS",
    )
    repository._spreadsheet = _Spreadsheet()
    repository._drive_labels = None
    return repository


def test_missing_worksheet_error_lists_available_tabs():
    repository = _repository()

    with pytest.raises(GoogleSheetsRepositoryError) as error:
        repository._read_records("PRODUCTOS_CONFIGURADOS")

    message = str(error.value)
    assert "PRODUCTOS_CONFIGURADOS" in message
    assert "DOMINIOS" in message
    assert "CATALOGO_PRODUCTOS" in message


def test_requests_are_read_only_from_productos_configurados(monkeypatch):
    repository = _repository()
    calls = []

    def read_records(name: str):
        calls.append(name)
        if name != "PRODUCTOS_CONFIGURADOS":
            raise AssertionError(f"Unexpected request source: {name}")
        return [
            {
                "DOMINIO_ID": "PERU",
                "PRODUCTO_ID": "GOES_TRUECOLOR",
                "FUENTE": "GOES",
                "ESTADO": "TRUE",
            }
        ]

    monkeypatch.setattr(repository, "_read_records", read_records)

    rows = repository.get_requests()

    assert calls == ["PRODUCTOS_CONFIGURADOS"]
    assert rows[0]["PRODUCTO_ID"] == "GOES_TRUECOLOR"


def test_missing_productos_configurados_does_not_fallback_to_legacy_tab():
    repository = _repository()

    with pytest.raises(
        GoogleSheetsRepositoryError, match="PRODUCTOS_CONFIGURADOS"
    ):
        repository.get_requests()


class _BadHeadersWorksheet:
    def get_all_records(self):
        return [{"WRONG": "value"}]

    def row_values(self, index: int):
        return ["WRONG"]


class _BadHeadersSpreadsheet:
    def worksheet(self, name: str):
        return _BadHeadersWorksheet()


def test_existing_requests_sheet_with_missing_headers_reports_column_names():
    repository = _repository()
    repository._spreadsheet = _BadHeadersSpreadsheet()

    with pytest.raises(
        GoogleSheetsRepositoryError, match="faltan columnas requeridas"
    ):
        repository._read_records("PRODUCTOS_CONFIGURADOS")


def test_current_appsheet_attachment_and_hour_columns_are_normalized():
    request = GoogleSheetsRepository._build_request(
        request={
            "CONFIGURACION_ID": "CFG-001",
            "FUENTE": "GOES",
            "HORA_INI": "06",
            "HORA_FIN": "18",
            "ARCHIVO_ETIQUETAS": "uploads/estaciones.ini",
        },
        domain={
            "DOMINIO_ID": "PERU",
            "PROYECCION": "ABI",
        },
        product={"PRODUCTO_ID": "GOES_TRUECOLOR", "FUENTE": "OTHER"},
    )

    assert request["labels_attachment"] == "uploads/estaciones.ini"
    assert request["forecast"]["hour_start"] == 6
    assert request["forecast"]["hour_end"] == 18
    assert request["source"] == "GOES"


def test_active_request_snapshot_reads_requests_before_reference_tabs(monkeypatch):
    repository = _repository()
    calls = []
    request_rows = [
        {
            "CONFIGURACION_ID": "CFG-01",
            "DOMINIO_ID": "PERU",
            "PRODUCTO_ID": "GOES_TRUECOLOR",
            "FUENTE": "GOES",
            "ESTADO": "TRUE",
            "PRIORIDAD": "ALTA",
            "CICLO": "00Z",
            "DIAS": "TODOS",
            "HORA_INI": "06",
            "INTERVALO": "10",
        }
    ]
    domain_rows = [
        {
            "DOMINIO_ID": "PERU",
            "NOMBRE": "PERU",
            "ESTADO": "TRUE",
            "PROYECCION": "ABI",
        }
    ]
    product_rows = [
        {
            "PRODUCTO_ID": "GOES_TRUECOLOR",
            "FUENTE": "OTHER",
            "ACTIVO": "TRUE",
            "CATEGORIA": "IMAGEN",
        }
    ]

    def read_records(name: str):
        calls.append(name)
        return {
            "PRODUCTOS_CONFIGURADOS": request_rows,
            "DOMINIOS": domain_rows,
            "CATALOGO_PRODUCTOS": product_rows,
        }[name]

    monkeypatch.setattr(repository, "_read_records", read_records)

    result = repository.get_active_requests()

    assert calls == [
        "PRODUCTOS_CONFIGURADOS",
        "DOMINIOS",
        "CATALOGO_PRODUCTOS",
    ]
    assert len(result) == 1
    assert result[0]["product"]["id"] == "GOES_TRUECOLOR"
    assert result[0]["forecast"]["hour_start"] == 6
    assert result[0]["forecast"]["days"] == "TODOS"
    assert result[0]["source"] == "GOES"
    assert repository.configuration_valid is True
    assert repository.snapshot_valid is True


def test_google_sheets_config_rejects_legacy_request_tab():
    with pytest.raises(ValueError, match="PRODUCTOS_CONFIGURADOS"):
        GoogleSheetsConfig(
            spreadsheet_id="test-sheet",
            credentials_file="missing-service-account.json",
            requests_sheet="SOLICITUDES",
        )


def test_invalid_active_reference_invalidates_entire_operational_snapshot(
    monkeypatch,
):
    repository = _repository()
    request_rows = [
        {
            "CONFIGURACION_ID": "CFG-OK",
            "DOMINIO_ID": "PERU",
            "PRODUCTO_ID": "GOES_TRUECOLOR",
            "FUENTE": "GOES",
            "ESTADO": "TRUE",
            "PRIORIDAD": "ALTA",
            "CICLO": "00Z",
            "DIAS": "TODOS",
            "HORA_INI": "06",
            "INTERVALO": "10",
        },
        {
            "CONFIGURACION_ID": "CFG-BAD",
            "DOMINIO_ID": "DOMINIO_INEXISTENTE",
            "PRODUCTO_ID": "GOES_TRUECOLOR",
            "FUENTE": "GOES",
            "ESTADO": "TRUE",
            "PRIORIDAD": "NORMAL",
            "CICLO": "00Z",
            "DIAS": "TODOS",
            "HORA_INI": "06",
            "INTERVALO": "10",
        },
    ]
    domain_rows = [
        {
            "DOMINIO_ID": "PERU",
            "NOMBRE": "PERU",
            "ESTADO": "TRUE",
            "PROYECCION": "ABI",
        }
    ]
    product_rows = [
        {
            "PRODUCTO_ID": "GOES_TRUECOLOR",
            "FUENTE": "GOES",
            "ACTIVO": "TRUE",
            "CATEGORIA": "IMAGEN",
        }
    ]

    def read_records(name: str):
        return {
            "PRODUCTOS_CONFIGURADOS": request_rows,
            "DOMINIOS": domain_rows,
            "CATALOGO_PRODUCTOS": product_rows,
        }[name]

    monkeypatch.setattr(repository, "_read_records", read_records)

    result = repository.get_active_requests()

    assert len(result) == 1
    assert repository.configuration_valid is False
    assert repository.snapshot_valid is False


def test_non_goes_active_request_does_not_block_goes_snapshot(monkeypatch):
    repository = _repository()
    request_rows = [
        {
            "CONFIGURACION_ID": "CFG-GFS",
            "DOMINIO_ID": "DOMAIN_FOR_GFS",
            "PRODUCTO_ID": "GFS_PRODUCT",
            "FUENTE": "GFS",
            "ESTADO": "TRUE",
        },
        {
            "CONFIGURACION_ID": "CFG-GOES",
            "DOMINIO_ID": "PERU",
            "PRODUCTO_ID": "GOES_TRUECOLOR",
            "FUENTE": "GOES",
            "ESTADO": "TRUE",
        },
    ]
    domain_rows = [
        {
            "DOMINIO_ID": "PERU",
            "NOMBRE": "PERU",
            "ESTADO": "TRUE",
            "PROYECCION": "ABI",
        }
    ]
    product_rows = [
        {
            "PRODUCTO_ID": "GOES_TRUECOLOR",
            "FUENTE": "GOES",
            "ACTIVO": "TRUE",
            "CATEGORIA": "IMAGEN",
        }
    ]

    def read_records(name: str):
        return {
            "PRODUCTOS_CONFIGURADOS": request_rows,
            "DOMINIOS": domain_rows,
            "CATALOGO_PRODUCTOS": product_rows,
        }[name]

    monkeypatch.setattr(repository, "_read_records", read_records)

    result = repository.get_active_requests()

    assert len(result) == 1
    assert result[0]["request_id"] == "CFG-GOES"
    assert repository.configuration_valid is True
    assert repository.snapshot_valid is True
