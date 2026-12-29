from __future__ import annotations

from types import SimpleNamespace

import gspread
import pytest

from goes_service.repositories.google_sheets_repository import (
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
        return [_Worksheet("PRODUCTOS_CONFIGURADOS"), _Worksheet("DOMINIOS")]


def _repository() -> GoogleSheetsRepository:
    repository = GoogleSheetsRepository.__new__(GoogleSheetsRepository)
    repository._config = SimpleNamespace(
        requests_sheet="SOLICITUDES",
        domains_sheet="DOMINIOS",
        products_sheet="CATALOGO_PRODUCTOS",
    )
    repository._spreadsheet = _Spreadsheet()
    repository._drive_labels = None
    return repository


def test_missing_worksheet_error_lists_available_tabs():
    repository = _repository()

    with pytest.raises(GoogleSheetsRepositoryError) as error:
        repository._read_records("SOLICITUDES")

    message = str(error.value)
    assert "SOLICITUDES" in message
    assert "PRODUCTOS_CONFIGURADOS" in message
    assert "DOMINIOS" in message


def test_requests_sheet_alias_falls_back_to_configured_products(monkeypatch):
    repository = _repository()
    calls = []

    def read_records(name: str):
        calls.append(name)
        if name == "SOLICITUDES":
            raise GoogleSheetsRepositoryError("missing") from gspread.WorksheetNotFound(name)
        return [{"DOMINIO_ID": "PERU", "ESTADO": "TRUE"}]

    monkeypatch.setattr(repository, "_read_records", read_records)

    rows = repository.get_requests()

    assert calls == ["SOLICITUDES", "PRODUCTOS_CONFIGURADOS"]
    assert rows == [{"DOMINIO_ID": "PERU", "ESTADO": "TRUE"}]


class _BadHeadersWorksheet:
    def get_all_records(self):
        return [{"WRONG": "value"}]

    def row_values(self, index: int):
        return ["WRONG"]


class _BadHeadersSpreadsheet:
    def worksheet(self, name: str):
        return _BadHeadersWorksheet()


def test_existing_worksheet_with_missing_headers_reports_column_names():
    repository = _repository()
    repository._spreadsheet = _BadHeadersSpreadsheet()

    with pytest.raises(GoogleSheetsRepositoryError, match="faltan columnas requeridas"):
        repository._read_records("SOLICITUDES")


def test_current_appsheet_attachment_column_is_the_default():
    request = GoogleSheetsRepository._build_request(
        request={
            "CONFIGURACION_ID": "CFG-001",
            "ARCHIVO_ETIQUETAS": "uploads/estaciones.ini",
        },
        domain={
            "DOMINIO_ID": "PERU",
            "TOP": -0.5,
            "BOTTOM": -19.5,
            "LEFT": -82.0,
            "RIGHT": -68.0,
        },
        product={"PRODUCTO_ID": "GOES_TRUECOLOR", "FUENTE": "GOES"},
    )

    assert request["labels_attachment"] == "uploads/estaciones.ini"
