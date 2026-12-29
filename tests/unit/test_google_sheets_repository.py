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
            raise AssertionError("Hoja inesperada: " + name)
        return [{"DOMINIO_ID": "PERU", "PRODUCTO_ID": "GOES_TRUECOLOR", "ESTADO": "TRUE"}]
    monkeypatch.setattr(repository, "_read_records", read_records)
    rows = repository.get_requests()
    assert calls == ["PRODUCTOS_CONFIGURADOS"]
    assert rows[0]["PRODUCTO_ID"] == "GOES_TRUECOLOR"


def test_missing_productos_configurados_does_not_fallback_to_legacy_tab():
    repository = _repository()
    with pytest.raises(GoogleSheetsRepositoryError, match="PRODUCTOS_CONFIGURADOS"):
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
    with pytest.raises(GoogleSheetsRepositoryError, match="faltan columnas requeridas"):
        repository._read_records("PRODUCTOS_CONFIGURADOS")


def test_current_appsheet_attachment_column_is_the_default():
    request = GoogleSheetsRepository._build_request(
        request={"CONFIGURACION_ID": "CFG-001", "HORA_INI": "06", "ARCHIVO_ETIQUETAS": "uploads/estaciones.ini"},
        domain={"DOMINIO_ID": "PERU", "TOP": -0.5, "BOTTOM": -19.5, "LEFT": -82.0, "RIGHT": -68.0},
        product={"PRODUCTO_ID": "GOES_TRUECOLOR", "FUENTE": "GOES"},
    )
    assert request["labels_attachment"] == "uploads/estaciones.ini"
    assert request["forecast"]["hour_start"] == 6
