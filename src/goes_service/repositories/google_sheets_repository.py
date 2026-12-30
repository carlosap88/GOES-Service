#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
Repositorio de configuración basado en Google Sheets.

Lee dominios, productos y solicitudes administradas desde AppSheet.
"""

from __future__ import annotations

import logging
import math
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import gspread
from google.oauth2.service_account import Credentials

from .drive_labels import DriveLabels


log = logging.getLogger(__name__)

SCOPES = (
    "https://www.googleapis.com/auth/spreadsheets.readonly",
    "https://www.googleapis.com/auth/drive.readonly",
)


class GoogleSheetsRepositoryError(RuntimeError):
    """Error general del repositorio de Google Sheets."""


@dataclass(frozen=True, slots=True)
class GoogleSheetsConfig:
    """Configuración de acceso a Google Sheets."""

    spreadsheet_id: str
    credentials_file: Path

    requests_sheet: str = "PRODUCTOS_CONFIGURADOS"
    domains_sheet: str = "DOMINIOS"
    products_sheet: str = "CATALOGO_PRODUCTOS"
    labels_column: str = "ARCHIVO_PUNTOS"
    labels_directory: Path = Path("utils/labels")
    labels_folder_id: str | None = None

    def __post_init__(self) -> None:
        if not self.spreadsheet_id.strip():
            raise ValueError("spreadsheet_id no puede estar vacío")

        credentials = Path(self.credentials_file).expanduser().resolve()

        if not credentials.is_file():
            raise FileNotFoundError(
                f"No existe el archivo de credenciales: {credentials}"
            )

        object.__setattr__(self, "credentials_file", credentials)


class GoogleSheetsRepository:
    """Consulta la configuración operativa almacenada en Google Sheets."""

    def __init__(self, config: GoogleSheetsConfig) -> None:
        self._config = config
        self._spreadsheet: gspread.Spreadsheet | None = None
        self._drive_labels: DriveLabels | None = None
        self.snapshot_valid = False
        self._invalid_configuration = False
        self._row_locations: dict[int, str] = {}

    def _location(self, row: dict[str, Any], sheet: str) -> str:
        return self._row_locations.get(id(row), sheet)

    def _invalid(self, message: str, *args: Any) -> None:
        self._invalid_configuration = True
        log.warning("Inventario Sheets | " + message, *args)

    def _index_rows(
        self, rows: list[dict[str, Any]], sheet: str, key: str,
    ) -> dict[str, dict[str, Any]]:
        indexed: dict[str, dict[str, Any]] = {}
        seen: dict[str, str] = {}
        for row in rows:
            identifier = self._text(row.get(key))
            location = self._location(row, sheet)
            if not identifier:
                self._invalid("%s: %s vacío.", location, key)
                continue
            if identifier in seen:
                self._invalid("%s: %s %r duplicado (primero: %s).",
                              location, key, identifier, seen[identifier])
                # No elegir silenciosamente entre dos dominios/productos ambiguos.
                indexed.pop(identifier, None)
                continue
            seen[identifier] = location
            indexed[identifier] = row
        return indexed

    def connect(self) -> None:
        """Establece la conexión con Google Sheets."""

        try:
            credentials = Credentials.from_service_account_file(
                str(self._config.credentials_file),
                scopes=SCOPES,
            )

            client = gspread.authorize(credentials)

            self._spreadsheet = client.open_by_key(
                self._config.spreadsheet_id
            )
            self._drive_labels = DriveLabels(
                client.http_client.session, self._config.spreadsheet_id,
                self._config.labels_directory, self._config.labels_folder_id,
            )

        except Exception as exc:
            raise GoogleSheetsRepositoryError(
                "No se pudo conectar con Google Sheets"
            ) from exc

    def resolve_labels(self, reference: str) -> Path:
        if self._drive_labels is None:
            self.connect()
        assert self._drive_labels is not None
        return self._drive_labels.download(reference)

    def get_active_requests(self) -> list[dict[str, Any]]:
        """
        Devuelve las solicitudes activas enriquecidas con dominio y producto.

        Returns
        -------
        list[dict[str, Any]]
            Lista de configuraciones operativas listas para el pipeline.
        """

        self.snapshot_valid = False
        self._invalid_configuration = False
        self._row_locations.clear()
        requests = self._configured_products()
        domains = self._read_records(self._config.domains_sheet)
        products = self._read_records(self._config.products_sheet)

        domains_by_id = self._index_rows(domains, self._config.domains_sheet, "DOMINIO_ID")

        domain_names: dict[str, int] = {}
        for row in domains_by_id.values():
            name = self._text(row.get("NOMBRE")).upper()
            domain_names[name] = domain_names.get(name, 0) + 1

        raw_domain_ids = {self._text(row.get("DOMINIO_ID")) for row in domains}
        domain_keys = {key.upper() for key in raw_domain_ids}

        products_by_id = self._index_rows(products, self._config.products_sheet, "PRODUCTO_ID")

        if not domains_by_id or not products_by_id:
            self._invalid("DOMINIOS o CATALOGO_PRODUCTOS sin identificadores válidos.")

        for row in domains:
            self._validate_status(row.get("ESTADO"), self._location(row, self._config.domains_sheet))
        for row in products:
            location = self._location(row, self._config.products_sheet)
            self._validate_status(row.get("ACTIVO", row.get("ESTADO")), location)
            if not self._text(row.get("FUENTE")):
                self._invalid("%s: FUENTE vacía para PRODUCTO_ID %r.",
                              location, self._text(row.get("PRODUCTO_ID")))

        active_requests: list[dict[str, Any]] = []
        seen_requests: dict[str, str] = {}

        for request in requests:
            # _configured_products ya validó los estados de configuraciones y detalles.
            request_id = self._text(request.get("DETALLE_ID") or request.get("CONFIGURACION_ID") or request.get("SOLICITUD_ID"))
            location = self._location(request, self._config.requests_sheet)
            if not request_id:
                self._invalid("%s: identificador de solicitud vacío.", location)
            elif request_id in seen_requests:
                self._invalid("%s: solicitud %r duplicada (primera: %s).",
                              location, request_id, seen_requests[request_id])
            else:
                seen_requests[request_id] = location
            if not self._as_bool(request.get("ESTADO")):
                continue

            domain_id = self._text(request.get("DOMINIO_ID"))
            product_id = self._text(request.get("PRODUCTO_ID"))

            domain = domains_by_id.get(domain_id)
            if domain is None and domain_id and domain_id not in raw_domain_ids:
                matches = [
                    row for row in domains_by_id.values()
                    if self._text(row.get("NOMBRE")).casefold() == domain_id.casefold()
                ]
                if len(matches) == 1:
                    domain = matches[0]
            product = products_by_id.get(product_id)

            if domain is None or product is None:
                self._invalid("%s: configuración omitida; dominio %r o producto %r sin referencia válida.",
                              location, domain_id, product_id)
                continue

            if not self._as_bool(domain.get("ESTADO")):
                continue

            if not self._as_bool(product.get("ACTIVO", product.get("ESTADO"))):
                continue

            name = self._text(domain.get("NOMBRE")).upper()
            if (
                re.fullmatch(r"[A-Z][A-Z0-9_-]*", name)
                and domain_names[name] == 1
                and (name not in domain_keys or name == self._text(domain.get("DOMINIO_ID")).upper())
            ):
                domain = dict(domain, DOMINIO_ID=name)

            normalized_id = self._text(request.get("DETALLE_ID") or request.get("CONFIGURACION_ID") or request.get("SOLICITUD_ID"))
            try:
                normalized = self._build_request(
                    request=request, domain=domain, product=product,
                    labels_column=self._config.labels_column,
                )
            except GoogleSheetsRepositoryError as exc:
                self._invalid(
                    "%s: solicitud %s, producto %s y dominio %s omitidos: %s",
                    location, normalized_id,
                    product_id,
                    domain_id,
                    exc,
                )
                continue
            active_requests.append(normalized)

        # Un inventario leído y validado puede contener cero productos activos.
        # No equivale a una lectura incompleta: permite retirar el último producto.
        self.snapshot_valid = not self._invalid_configuration
        if not self.snapshot_valid:
            log.warning("Snapshot de Google Sheets incompleto o inválido; limpieza remota bloqueada.")
        else:
            log.info("Snapshot de Google Sheets válido: %d solicitudes activas.", len(active_requests))
        return active_requests

    def _configured_products(self) -> list[dict[str, Any]]:
        configurations = self.get_requests()
        parent_ids: dict[str, str] = {}
        for row in configurations:
            location = self._location(row, self._config.requests_sheet)
            self._validate_status(row.get("ESTADO"), location)
            row_id = self._text(row.get("CONFIGURACION_ID") or row.get("SOLICITUD_ID"))
            if not row_id:
                self._invalid("%s: CONFIGURACION_ID/SOLICITUD_ID vacío.", location)
            elif row_id in parent_ids:
                self._invalid("%s: configuración %r duplicada (primera: %s).",
                              location, row_id, parent_ids[row_id])
            else:
                parent_ids[row_id] = location
        try:
            details = self._read_records("DETALLE_PRODUCTOS")
        except GoogleSheetsRepositoryError as exc:
            if not isinstance(exc.__cause__, gspread.WorksheetNotFound):
                raise
            return configurations

        parents = self._index_rows(
            [row for row in configurations if self._text(row.get("CONFIGURACION_ID"))],
            self._config.requests_sheet, "CONFIGURACION_ID",
        )
        with_details = set()
        products = []
        detail_ids: set[str] = set()
        for detail in details:
            location = self._location(detail, "DETALLE_PRODUCTOS")
            self._validate_status(detail.get("ESTADO"), location)
            detail_id = self._text(detail.get("DETALLE_ID"))
            parent_id = self._text(detail.get("CONFIGURACION_ID"))
            parent = parents.get(parent_id)
            if not detail_id or detail_id in detail_ids or parent is None:
                self._invalid("%s: detalle %r omitido; ID o configuración %r inválidos.",
                              location, detail_id, parent_id)
                continue
            detail_ids.add(detail_id)
            with_details.add(parent_id)
            if not self._text(detail.get("PRODUCTO_ID")):
                self._invalid("%s: PRODUCTO_ID vacío.", location)
            if not self._as_bool(parent.get("ESTADO")):
                continue
            merged = dict(
                detail, DOMINIO_ID=parent.get("DOMINIO_ID"),
                FECHA_CONFIGURACION=parent.get("FECHA_CONFIGURACION"),
            )
            self._row_locations[id(merged)] = location
            products.append(merged)

        for row in configurations:
            if (self._as_bool(row.get("ESTADO"))
                    and self._text(row.get("CONFIGURACION_ID")) not in with_details
                    and not self._text(row.get("PRODUCTO_ID"))):
                self._invalid("%s: configuración activa sin producto ni detalle válido.",
                              self._location(row, self._config.requests_sheet))
        products.extend(
            row for row in configurations
            if self._text(row.get("CONFIGURACION_ID")) not in with_details
            and self._text(row.get("PRODUCTO_ID"))
        )
        return products

    def get_domains(self) -> list[dict[str, Any]]:
        """Devuelve los dominios registrados."""

        return self._read_records(self._config.domains_sheet)

    def get_products(self) -> list[dict[str, Any]]:
        """Devuelve el catálogo de productos."""

        return self._read_records(self._config.products_sheet)

    def get_requests(self) -> list[dict[str, Any]]:
        """Devuelve todas las solicitudes."""

        name = self._config.requests_sheet
        alternatives = {
            "SOLICITUDES": "PRODUCTOS_CONFIGURADOS",
            "PRODUCTOS_CONFIGURADOS": "SOLICITUDES",
        }
        try:
            return self._read_records(name)
        except GoogleSheetsRepositoryError as exc:
            if name not in alternatives or not isinstance(exc.__cause__, gspread.WorksheetNotFound):
                raise
            # La hoja alternativa permite continuidad de procesamiento, pero
            # no demuestra qué productos siguen en la hoja operativa configurada.
            self._invalid_configuration = True
            log.warning(
                "Hoja %s ausente; consultando %s sin autorizar limpieza remota.",
                name, alternatives[name],
            )
            return self._read_records(alternatives[name])

    def _read_records(self, worksheet_name: str) -> list[dict[str, Any]]:
        """Lee una hoja y devuelve sus filas como diccionarios."""

        spreadsheet = self._get_spreadsheet()

        try:
            worksheet = spreadsheet.worksheet(worksheet_name)
            rows = worksheet.get_all_records()
            required = {
                self._config.requests_sheet: {"DOMINIO_ID", "ESTADO"},
                "PRODUCTOS_CONFIGURADOS": {"DOMINIO_ID", "ESTADO"},
                "SOLICITUDES": {"DOMINIO_ID", "PRODUCTO_ID", "ESTADO"},
                self._config.domains_sheet: {"DOMINIO_ID", "NOMBRE", "ESTADO"},
                self._config.products_sheet: {"PRODUCTO_ID", "FUENTE"},
                "DETALLE_PRODUCTOS": {"DETALLE_ID", "CONFIGURACION_ID", "PRODUCTO_ID", "ESTADO"},
            }.get(worksheet_name, set())
            if required:
                headers = set(rows[0]) if rows else set(worksheet.row_values(1))
                missing = required - headers
                if missing:
                    raise ValueError(f"Columnas ausentes en {worksheet_name!r}: {sorted(missing)}")
                if worksheet_name == self._config.products_sheet and not (
                    {"ACTIVO", "ESTADO"} & headers
                ):
                    raise ValueError(f"Falta ACTIVO o ESTADO en {worksheet_name!r}")
                request_sheets = {
                    self._config.requests_sheet, "PRODUCTOS_CONFIGURADOS", "SOLICITUDES",
                }
                if worksheet_name in request_sheets and not (
                    {"CONFIGURACION_ID", "SOLICITUD_ID"} & headers
                ):
                    raise ValueError(f"Falta identificador de configuración en {worksheet_name!r}")
            # gspread incluye filas intermedias vacías. Validar primero la cabecera
            # y omitir solo filas sin ningún dato (FALSE y 0 son datos reales).
            populated = []
            for number, row in enumerate(rows, start=2):
                if any(self._text(value) for value in row.values()):
                    self._row_locations[id(row)] = f"{worksheet_name}, fila {number}"
                    populated.append(row)
            if len(populated) != len(rows):
                log.info("%s: %d filas vacías omitidas.", worksheet_name, len(rows) - len(populated))
            return populated

        except gspread.WorksheetNotFound as exc:
            raise GoogleSheetsRepositoryError(
                f"No existe la hoja {worksheet_name!r}"
            ) from exc

        except Exception as exc:
            raise GoogleSheetsRepositoryError(
                f"No se pudo leer la hoja {worksheet_name!r}"
            ) from exc

    def _get_spreadsheet(self) -> gspread.Spreadsheet:
        """Obtiene la conexión, conectándose automáticamente si es necesario."""

        if self._spreadsheet is None:
            self.connect()

        if self._spreadsheet is None:
            raise GoogleSheetsRepositoryError(
                "La conexión con Google Sheets no está disponible"
            )

        return self._spreadsheet

    @classmethod
    def _build_request(
        cls,
        *,
        request: dict[str, Any],
        domain: dict[str, Any],
        product: dict[str, Any],
        labels_column: str = "ARCHIVO_PUNTOS",
    ) -> dict[str, Any]:
        """Construye una configuración normalizada para el pipeline."""

        animation = cls._text(request.get("GENERAR_ANIMACION"))
        raw_count = cls._text(request.get("CANTIDAD_IMAGENES"))
        frame_count = int(raw_count) if raw_count.isascii() and raw_count.isdecimal() and len(raw_count) <= 2 else 10
        if not 1 <= frame_count <= 60:
            frame_count = 10

        return {
            "animation_frames": frame_count if not animation or cls._as_bool(animation) else 0,
            "request_id": cls._text(request.get("DETALLE_ID") or request.get("CONFIGURACION_ID") or request.get("SOLICITUD_ID")),
            "status": cls._text(request.get("ESTADO")).upper(),
            "priority": cls._text(request.get("PRIORIDAD")).upper(),
            "user": cls._text(request.get("USUARIO")),
            "requested_at": cls._text(request.get("FECHA_CONFIGURACION")) or cls._text(request.get("FECHA_SOLICITUD")),
            "observations": cls._text(request.get("OBSERVACIONES")),
            "labels_attachment": (
                cls._text(request.get(labels_column))
                or cls._text(request.get("ARCHIVO_ETIQUETAS"))
                or cls._text(request.get("ARCHIVO_PUNTOS"))
            ),

            "source": cls._text(product.get("FUENTE")).upper(),

            "domain": cls._build_domain(domain),

            "product": {
                "id": cls._text(product.get("PRODUCTO_ID")),
                "category": cls._text(product.get("CATEGORIA")).upper(),
                "subproduct": cls._text(product.get("SUBPRODUCTO")),
                "level": cls._text(product.get("NIVEL")),
                "description": cls._text(product.get("DESCRIPCION")),
            },

            "forecast": {
                "cycle": cls._text(request.get("CICLO")),
                "hour_start": cls._optional_int(
                    request.get("FH_INICIO")
                ),
                "hour_end": cls._optional_int(
                    request.get("FH_FIN")
                ),
                "interval": cls._optional_int(
                    request.get("INTERVALO")
                ),
            },
        }

    @classmethod
    def _build_domain(cls, row: dict[str, Any]) -> dict[str, Any]:
        projection = cls._text(row.get("PROYECCION"))
        domain = {
            "id": cls._text(row.get("DOMINIO_ID")),
            "name": cls._text(row.get("NOMBRE")),
            "projection": projection,
        }
        if projection.upper() == "ABI":
            return dict(domain, top=None, left=None, right=None, bottom=None, resolution=None)

        for field in ("TOP", "LEFT", "RIGHT", "BOTTOM"):
            try:
                value = cls._as_float(row.get(field))
            except GoogleSheetsRepositoryError as exc:
                raise GoogleSheetsRepositoryError(f"{field}: {exc}") from exc
            domain[field.lower()] = value
        if not -90 <= domain["bottom"] < domain["top"] <= 90:
            raise GoogleSheetsRepositoryError("Los límites BOTTOM y TOP son inválidos.")
        if not -180 <= domain["left"] < domain["right"] <= 180:
            raise GoogleSheetsRepositoryError("Los límites LEFT y RIGHT son inválidos.")

        # Use the angular extent of the geographic grid to bound its longest axis.
        span_degrees = max(domain["top"] - domain["bottom"], domain["right"] - domain["left"])
        km_per_degree = 111.32
        target_pixels = 3000
        step_km = 0.125
        resolution = math.ceil(span_degrees * km_per_degree / (target_pixels * step_km)) * step_km
        return dict(domain, resolution=resolution)

    @staticmethod
    def _text(value: Any) -> str:
        if value is None:
            return ""

        return str(value).strip()

    @classmethod
    def _as_bool(cls, value: Any) -> bool:
        return cls._text(value).upper() in {
            "TRUE",
            "YES",
            "SI",
            "SÍ",
            "1",
            "ACTIVO",
        }

    def _validate_status(self, value: Any, location: str = "Sheets") -> None:
        if not self._as_bool(value) and self._text(value).upper() not in {
            "FALSE", "NO", "0", "INACTIVO", "DESACTIVADO",
        }:
            self._invalid("%s: ESTADO/ACTIVO sin valor reconocido: %r; limpieza remota bloqueada.",
                          location, value)

    @classmethod
    def _as_float(cls, value: Any) -> float:
        text = cls._text(value)

        if not text:
            raise GoogleSheetsRepositoryError(
                "Se esperaba un valor decimal obligatorio"
            )

        try:
            return float(text.replace(",", "."))
        except ValueError as exc:
            raise GoogleSheetsRepositoryError(
                f"Valor decimal inválido: {value!r}"
            ) from exc

    @classmethod
    def _optional_int(cls, value: Any) -> int | None:
        text = cls._text(value)

        if not text:
            return None

        try:
            return int(float(text))
        except ValueError as exc:
            raise GoogleSheetsRepositoryError(
                f"Valor entero inválido: {value!r}"
            ) from exc
