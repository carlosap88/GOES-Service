from unittest.mock import Mock

import gspread
import pytest

from goes_service.repositories.google_sheets_repository import (
    GoogleSheetsConfig,
    GoogleSheetsRepository,
    GoogleSheetsRepositoryError,
)


def repository(tmp_path, tables, name="PRODUCTOS_CONFIGURADOS"):
    credentials = tmp_path / "credentials.json"
    credentials.touch()
    repo = GoogleSheetsRepository(GoogleSheetsConfig("test", credentials, requests_sheet=name))
    spreadsheet = Mock()

    def worksheet(title):
        if title not in tables:
            raise gspread.WorksheetNotFound(title)
        sheet = Mock()
        rows, headers = tables[title]
        sheet.get_all_records.return_value = rows
        sheet.row_values.return_value = headers
        return sheet

    spreadsheet.worksheet.side_effect = worksheet
    repo._spreadsheet = spreadsheet
    return repo


@pytest.mark.parametrize(
    "name, fallback",
    [
        ("PRODUCTOS_CONFIGURADOS", "SOLICITUDES"),
        ("SOLICITUDES", "PRODUCTOS_CONFIGURADOS"),
    ],
)
def test_fallback_validates_status_and_fails_closed(tmp_path, name, fallback):
    repo = repository(
        tmp_path, {fallback: ([{"DOMINIO_ID": "PERU", "PRODUCTO_ID": "GOES_CH13"}], [])}, name
    )
    with pytest.raises(GoogleSheetsRepositoryError):
        repo.get_active_requests()
    assert repo.snapshot_valid is False


def test_valid_fallback_and_malformed_status_block_pruning(tmp_path):
    requests = [
        {"SOLICITUD_ID": "S1", "DOMINIO_ID": "PERU", "PRODUCTO_ID": "GOES_CH13", "ESTADO": True}
    ]
    tables = {
        "SOLICITUDES": (requests, list(requests[0])),
        "DOMINIOS": (
            [{"DOMINIO_ID": "PERU", "NOMBRE": "PERU", "ESTADO": True, "PROYECCION": "ABI"}],
            [],
        ),
        "CATALOGO_PRODUCTOS": (
            [{"PRODUCTO_ID": "GOES_CH13", "FUENTE": "GOES", "ACTIVO": True}],
            [],
        ),
    }
    repo = repository(tmp_path, tables)
    assert len(repo.get_active_requests()) == 1
    assert repo.snapshot_valid is True
    requests.append(dict(requests[0], SOLICITUD_ID="S2", ESTADO=""))
    assert len(repo.get_active_requests()) == 1
    assert repo.snapshot_valid is False
    requests.clear()
    assert repo.get_active_requests() == []
    assert repo.snapshot_valid is False


def test_parent_without_product_or_detail_blocks_pruning(tmp_path):
    tables = {
        "PRODUCTOS_CONFIGURADOS": (
            [
                {"CONFIGURACION_ID": "C1", "DOMINIO_ID": "PERU", "ESTADO": True},
            ],
            [],
        ),
        "DETALLE_PRODUCTOS": ([], ["DETALLE_ID", "CONFIGURACION_ID", "PRODUCTO_ID", "ESTADO"]),
        "DOMINIOS": (
            [{"DOMINIO_ID": "PERU", "NOMBRE": "PERU", "ESTADO": True, "PROYECCION": "ABI"}],
            [],
        ),
        "CATALOGO_PRODUCTOS": (
            [{"PRODUCTO_ID": "GOES_CH13", "FUENTE": "GOES", "ACTIVO": True}],
            [],
        ),
    }
    repo = repository(tmp_path, tables)
    assert repo.get_active_requests() == []
    assert repo.snapshot_valid is False
