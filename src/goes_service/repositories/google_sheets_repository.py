#!/usr/bin/env python3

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
    labels_column: str = "ARCHIVO_ETIQUETAS"
    labels_directory: Path = Path("utils/labels")
    labels_folder_id: str | None = None

    def __post_init__(self) -> None:
        if not self.spreadsheet_id.strip():
            raise ValueError("spreadsheet_id no puede estar vacío")
        if self.requests_sheet != "PRODUCTOS_CONFIGURADOS":
            raise ValueError(
                "La fuente de solicitudes debe ser PRODUCTOS_CONFIGURADOS."
            )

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
        self.configuration_valid = False
        self._invalid_configuration = False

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
        self.configuration_valid = False
        self._invalid_configuration = False
        requests = self.get_requests()
        domains = self._read_records(self._config.domains_sheet)
        products = self._read_records(self._config.products_sheet)

        domains_by_id = {
            self._text(row.get("DOMINIO_ID")): row
            for row in domains
            if self._text(row.get("DOMINIO_ID"))
        }

        domain_names: dict[str, int] = {}
        for row in domains_by_id.values():
            name = self._text(row.get("NOMBRE")).upper()
            domain_names[name] = domain_names.get(name, 0) + 1

        domain_keys = {key.upper() for key in domains_by_id}

        products_by_id = {
            self._text(row.get("PRODUCTO_ID")): row
            for row in products
            if self._text(row.get("PRODUCTO_ID"))
        }

        structural_errors = (
            len(domains_by_id) != len(domains)
            or len(products_by_id) != len(products)
            or not domains_by_id
            or not products_by_id
            or any(
                "ACTIVO" not in row and "ESTADO" not in row
                for row in products
            )
        )
        self.configuration_valid = not structural_errors
        if structural_errors:
            self._invalid_configuration = True

        active_requests: list[dict[str, Any]] = []

        for request in requests:
            if not self._as_bool(request.get("ESTADO")):
                continue

            request_source = self._text(request.get("FUENTE")).upper()
            if request_source and request_source != "GOES":
                continue

            domain_id = self._text(request.get("DOMINIO_ID"))
            product_id = self._text(request.get("PRODUCTO_ID"))
            product = products_by_id.get(product_id)

            effective_source = request_source or self._text(
                product.get("FUENTE") if product is not None else ""
            ).upper()
            if not effective_source:
                self._invalid_configuration = True
                log.warning(
                    "Solicitud activa %r sin FUENTE ni producto clasificable.",
                    self._text(request.get("CONFIGURACION_ID")),
                )
                continue
            if effective_source != "GOES":
                continue

            domain = domains_by_id.get(domain_id)
            if domain is None and domain_id:
                matches = [
                    row
                    for row in domains_by_id.values()
                    if self._text(row.get("NOMBRE")).casefold()
                    == domain_id.casefold()
                ]
                if len(matches) == 1:
                    domain = matches[0]

            if domain is None or product is None:
                self._invalid_configuration = True
                log.warning(
                    "Configuración GOES omitida: dominio %r o producto %r "
                    "sin referencia válida.",
                    domain_id,
                    product_id,
                )
                continue

            if not self._as_bool(domain.get("ESTADO")):
                self._invalid_configuration = True
                log.warning(
                    "La solicitud GOES referencia el dominio inactivo %r.",
                    domain_id,
                )
                continue

            if not self._as_bool(product.get("ACTIVO", product.get("ESTADO"))):
                self._invalid_configuration = True
                log.warning(
                    "La solicitud GOES referencia el producto inactivo %r.",
                    product_id,
                )
                continue

            name = self._text(domain.get("NOMBRE")).upper()
            if (
                re.fullmatch(r"[A-Z][A-Z0-9_-]*", name)
                and domain_names[name] == 1
                and (
                    name not in domain_keys
                    or name == self._text(domain.get("DOMINIO_ID")).upper()
                )
            ):
                domain = dict(domain, DOMINIO_ID=name)

            normalized_id = self._text(
                request.get("DETALLE_ID")
                or request.get("CONFIGURACION_ID")
                or request.get("SOLICITUD_ID")
            )
            try:
                normalized = self._build_request(
                    request=request, domain=domain, product=product,
                    labels_column=self._config.labels_column,
                )
            except GoogleSheetsRepositoryError as exc:
                self._invalid_configuration = True
                log.warning(
                    "Solicitud %s, producto %s y dominio %s omitidos: %s",
                    normalized_id,
                    product_id,
                    domain_id,
                    exc,
                )
                continue
            active_requests.append(normalized)

        # Fail closed: an active request with an unresolved domain/product or
        # invalid parameters invalidates the whole operational snapshot. The
        # orchestrator checks configuration_valid before any NOAA operation.
        self.configuration_valid = not self._invalid_configuration
        self.snapshot_valid = self.configuration_valid
        return active_requests

    def get_domains(self) -> list[dict[str, Any]]:
        """Devuelve los dominios registrados."""

        return self._read_records(self._config.domains_sheet)

    def get_products(self) -> list[dict[str, Any]]:
        """Devuelve el catálogo de productos."""

        return self._read_records(self._config.products_sheet)

    def get_requests(self) -> list[dict[str, Any]]:
        """Lee las solicitudes exclusivamente desde PRODUCTOS_CONFIGURADOS."""

        return self._read_records(self._config.requests_sheet)

    def _read_records(self, worksheet_name: str) -> list[dict[str, Any]]:
        """Lee una hoja y devuelve sus filas como diccionarios."""

        spreadsheet = self._get_spreadsheet()

        try:
            worksheet = spreadsheet.worksheet(worksheet_name)
            rows = worksheet.get_all_records()
            required = {
                self._config.requests_sheet: {
                    "DOMINIO_ID", "PRODUCTO_ID", "FUENTE", "ESTADO",
                    "PRIORIDAD", "CICLO", "DIAS", "HORA_INI", "INTERVALO",
                },
                self._config.domains_sheet: {"DOMINIO_ID", "NOMBRE", "ESTADO"},
                self._config.products_sheet: {"PRODUCTO_ID"},
            }.get(worksheet_name, set())
            if required:
                headers = set(rows[0]) if rows else set(worksheet.row_values(1))
                missing = sorted(required - headers)
                if missing:
                    raise GoogleSheetsRepositoryError(
                        f"La hoja {worksheet_name!r} existe, pero faltan columnas requeridas: "
                        + ", ".join(missing)
                    )
            return rows

        except gspread.WorksheetNotFound as exc:
            try:
                available = sorted(item.title for item in spreadsheet.worksheets())
            except Exception:
                available = []
            suffix = (
                " Pestañas disponibles: " + ", ".join(available)
                if available else " No se pudieron enumerar las pestañas disponibles."
            )
            raise GoogleSheetsRepositoryError(
                f"No existe la hoja {worksheet_name!r}.{suffix}"
            ) from exc

        except GoogleSheetsRepositoryError:
            raise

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
        labels_column: str = "ARCHIVO_ETIQUETAS",
    ) -> dict[str, Any]:
        """Construye una configuración normalizada para el pipeline."""

        animation = cls._text(request.get("GENERAR_ANIMACION"))
        raw_count = cls._text(request.get("CANTIDAD_IMAGENES"))
        frame_count = (
            int(raw_count)
            if raw_count.isascii() and raw_count.isdecimal() and len(raw_count) <= 2
            else 10
        )
        if not 1 <= frame_count <= 60:
            frame_count = 10

        return {
            "animation_frames": frame_count if not animation or cls._as_bool(animation) else 0,
            "request_id": cls._text(
                request.get("DETALLE_ID")
                or request.get("CONFIGURACION_ID")
                or request.get("SOLICITUD_ID")
            ),
            "status": cls._text(request.get("ESTADO")).upper(),
            "priority": cls._text(request.get("PRIORIDAD")).upper(),
            "user": cls._text(request.get("USUARIO")),
            "requested_at": (
                cls._text(request.get("FECHA_CONFIGURACION"))
                or cls._text(request.get("FECHA_SOLICITUD"))
            ),
            "observations": cls._text(request.get("OBSERVACIONES")),
            "labels_attachment": (
                cls._text(request.get(labels_column))
                or cls._text(request.get("ARCHIVO_ETIQUETAS"))
                or cls._text(request.get("ARCHIVO_PUNTOS"))
            ),

            "source": (
                cls._text(request.get("FUENTE"))
                or cls._text(product.get("FUENTE"))
            ).upper(),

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
                "days": cls._text(request.get("DIAS")),
                "hour_start": cls._optional_int(
                    request.get("HORA_INI", request.get("FH_INICIO"))
                ),
                "hour_end": cls._optional_int(
                    request.get("HORA_FIN", request.get("FH_FIN"))
                ),
                "interval": cls._optional_int(
                    request.get("INTERVALO")
                ),
            },
        }

    @classmethod
    def _build_domain(cls, row: dict[str, Any]) -> dict[str, Any]:
        projection = cls._text(row.get("PROYECCION"))
        domain: dict[str, Any] = {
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
