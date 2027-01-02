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


def test_valid_snapshot_and_malformed_status_block_pruning(tmp_path):
    requests = [
        {"SOLICITUD_ID": "S1", "DOMINIO_ID": "PERU", "PRODUCTO_ID": "GOES_CH13", "ESTADO": True}
    ]
    tables = {
        "PRODUCTOS_CONFIGURADOS": (requests, list(requests[0])),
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
    assert repo.snapshot_valid is True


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



def test_empty_rows_are_ignored_but_false_and_zero_are_not(tmp_path, caplog):
    requests = [
        {"CONFIGURACION_ID": "S1", "DOMINIO_ID": "PERU",
         "PRODUCTO_ID": "GOES_CH13", "ESTADO": True},
        {"CONFIGURACION_ID": "S2", "DOMINIO_ID": "PERU",
         "PRODUCTO_ID": "GOES_CH08", "ESTADO": False},
    ]
    blank_request = dict.fromkeys(requests[0], " ")
    domains = [{"DOMINIO_ID": "PERU", "NOMBRE": "PERU",
                "ESTADO": True, "PROYECCION": "ABI"}]
    products = [
        {"PRODUCTO_ID": "GOES_CH13", "FUENTE": "GOES", "ACTIVO": True},
        {"PRODUCTO_ID": "GOES_CH08", "FUENTE": "GOES", "ACTIVO": True},
    ]
    tables = {
        "PRODUCTOS_CONFIGURADOS": (
            [blank_request, *requests, dict.fromkeys(requests[0], None)],
            list(requests[0]),
        ),
        "DOMINIOS": ([*domains, dict.fromkeys(domains[0], "")], list(domains[0])),
        "CATALOGO_PRODUCTOS": (
            [*products, dict.fromkeys(products[0], "")], list(products[0]),
        ),
        "DETALLE_PRODUCTOS": (
            [{"DETALLE_ID": "", "CONFIGURACION_ID": "", "PRODUCTO_ID": "", "ESTADO": ""}],
            ["DETALLE_ID", "CONFIGURACION_ID", "PRODUCTO_ID", "ESTADO"],
        ),
    }
    repo = repository(tmp_path, tables)
    assert [row["request_id"] for row in repo.get_active_requests()] == ["S1"]
    assert repo.snapshot_valid is True
    assert "ESTADO/ACTIVO sin valor reconocido" not in caplog.text
    # Una fila con datos (aunque sean falsos o ceros) no es una fila vacía.
    tables["PRODUCTOS_CONFIGURADOS"][0].append(dict(blank_request, ESTADO=0))
    assert len(repo.get_active_requests()) == 1
    assert repo.snapshot_valid is False


@pytest.mark.parametrize("state", [False, "FALSE", 0])
def test_all_inactive_requests_form_valid_empty_snapshot(tmp_path, state):
    requests = [{"CONFIGURACION_ID": "S1", "DOMINIO_ID": "PERU",
                 "PRODUCTO_ID": "GOES_CH13", "ESTADO": state}]
    tables = {
        "PRODUCTOS_CONFIGURADOS": (requests, list(requests[0])),
        "DOMINIOS": (
            [{"DOMINIO_ID": "PERU", "NOMBRE": "PERU", "ESTADO": True, "PROYECCION": "ABI"}], [],
        ),
        "CATALOGO_PRODUCTOS": (
            [{"PRODUCTO_ID": "GOES_CH13", "FUENTE": "GOES", "ACTIVO": True}], [],
        ),
    }
    repo = repository(tmp_path, tables)
    assert repo.get_active_requests() == []
    assert repo.snapshot_valid is True


def test_empty_sheet_without_request_identifier_is_invalid(tmp_path):
    repo = repository(tmp_path, {
        "PRODUCTOS_CONFIGURADOS": ([], ["DOMINIO_ID", "PRODUCTO_ID", "ESTADO"]),
    })
    with pytest.raises(GoogleSheetsRepositoryError):
        repo.get_active_requests()
    assert repo.snapshot_valid is False


@pytest.mark.parametrize("disabled", ["domain", "product"])
def test_inactive_domain_or_catalog_product_with_active_request(tmp_path, disabled):
    requests = [{"CONFIGURACION_ID": "R", "DOMINIO_ID": "PERU",
                 "PRODUCTO_ID": "GOES_CH13", "ESTADO": True}]
    domains = [{"DOMINIO_ID": "PERU", "NOMBRE": "PERU", "ESTADO": disabled != "domain",
                "PROYECCION": "ABI"}]
    products = [{"PRODUCTO_ID": "GOES_CH13", "FUENTE": "GOES", "ACTIVO": disabled != "product"}]
    repo = repository(tmp_path, {
        "PRODUCTOS_CONFIGURADOS": (requests, list(requests[0])),
        "DOMINIOS": (domains, list(domains[0])),
        "CATALOGO_PRODUCTOS": (products, list(products[0])),
    })
    assert repo.get_active_requests() == []
    assert repo.snapshot_valid is True

def test_fallback_can_process_but_cannot_authorize_remote_cleanup(tmp_path):
    requests = [{"SOLICITUD_ID": "R", "DOMINIO_ID": "PERU",
                 "PRODUCTO_ID": "GOES_CH13", "ESTADO": True}]
    tables = {
        "SOLICITUDES": (requests, list(requests[0])),
        "DOMINIOS": (
            [{"DOMINIO_ID": "PERU", "NOMBRE": "PERU", "ESTADO": True, "PROYECCION": "ABI"}], [],
        ),
        "CATALOGO_PRODUCTOS": (
            [{"PRODUCTO_ID": "GOES_CH13", "FUENTE": "GOES", "ACTIVO": True}], [],
        ),
    }
    repo = repository(tmp_path, tables)
    assert len(repo.get_active_requests()) == 1
    assert repo.snapshot_valid is False
    requests.clear()
    assert repo.get_active_requests() == []
    assert repo.snapshot_valid is False


def test_invalid_inventory_identifies_exact_physical_rows_and_rejects_ambiguous_domain(tmp_path, caplog):
    request = {"CONFIGURACION_ID": "R", "DOMINIO_ID": "D1",
               "PRODUCTO_ID": "GOES_CH13", "ESTADO": True}
    domain = {"DOMINIO_ID": "D1", "NOMBRE": "PERU", "ESTADO": True,
              "PROYECCION": "ABI"}
    product = {"PRODUCTO_ID": "GOES_CH13", "FUENTE": "", "ACTIVO": True}
    repo = repository(tmp_path, {
        "PRODUCTOS_CONFIGURADOS": ([request], list(request)),
        "DOMINIOS": ([domain, dict.fromkeys(domain, ""), dict(domain)], list(domain)),
        "CATALOGO_PRODUCTOS": ([product], list(product)),
    })
    assert repo.get_active_requests() == []
    assert repo.snapshot_valid is False
    assert "DOMINIOS, fila 4: DOMINIO_ID 'D1' duplicado" in caplog.text
    assert "CATALOGO_PRODUCTOS, fila 2: FUENTE vacía" in caplog.text
    assert "PRODUCTOS_CONFIGURADOS, fila 2: configuración omitida" in caplog.text
