from __future__ import annotations

from dataclasses import dataclass
from importlib import import_module
from importlib.util import find_spec
from shutil import which
import sqlite3
import sys

from goes_service.core.config import Settings
from goes_service.products.common.output_paths import latest_images_by_series


@dataclass(frozen=True)
class Check:
    name: str
    ok: bool
    detail: str


def _check_paths(settings: Settings) -> list[Check]:
    checks: list[Check] = []

    for name in (
        "input",
        "ready",
        "output",
        "cache",
        "temp",
        "state",
        "logs",
        "assets",
    ):
        path = settings.path(name)

        try:
            path.mkdir(parents=True, exist_ok=True)
            checks.append(
                Check(
                    name=f"path:{name}",
                    ok=path.exists() and path.is_dir(),
                    detail=str(path),
                )
            )
        except OSError as exc:
            checks.append(
                Check(
                    name=f"path:{name}",
                    ok=False,
                    detail=str(exc),
                )
            )

    return checks


def _check_database(settings: Settings) -> Check:
    try:
        settings.database.parent.mkdir(parents=True, exist_ok=True)

        with sqlite3.connect(settings.database) as connection:
            connection.execute("SELECT 1")

        return Check("sqlite", True, str(settings.database))
    except Exception as exc:
        return Check("sqlite", False, str(exc))


def _check_provider(settings: Settings) -> list[Check]:
    provider = settings.section("provider")
    provider_type = str(provider.get("type", "noop")).strip().lower()

    checks = [
        Check(
            name="provider:type",
            ok=provider_type in {"noop", "native_noaa"},
            detail=provider_type,
        )
    ]

    if provider_type != "native_noaa":
        return checks

    product = str(provider.get("product", "")).strip()
    satellites = provider.get("satellites", [])
    channels = provider.get("channels", provider.get("required_channels", []))

    checks.extend(
        [
            Check("provider:product", bool(product), product or "no definido"),
            Check(
                "provider:satellites",
                isinstance(satellites, list) and bool(satellites),
                repr(satellites),
            ),
            Check(
                "provider:channels",
                isinstance(channels, list) and bool(channels),
                repr(channels),
            ),
        ]
    )

    input_product = str(provider.get("input_product", product)).strip()
    checks.append(Check("provider:discovery-product", bool(product) and product == input_product,
                        f"NOAA: {product} | descubrimiento: {input_product}"))
    if provider.get("strict_complete", True):
        required = provider.get("required_channels", channels)
        try:
            missing = sorted(set(map(int, required)) - set(map(int, channels)))
        except (TypeError, ValueError):
            checks.append(Check("provider:discovery-channels", False, "Lista de canales inválida"))
        else:
            detail = f"Canales requeridos que NOAA no descargará: {missing}" if missing else "Canales compatibles"
            checks.append(Check("provider:discovery-channels", not missing, detail))

    try:
        import boto3  # noqa: F401
    except ImportError:
        checks.append(
            Check(
                "dependency:boto3",
                False,
                "boto3 no está instalado",
            )
        )
    else:
        checks.append(Check("dependency:boto3", True, "disponible"))

    return checks


def _check_processing(settings: Settings) -> list[Check]:
    sheets = settings.section("google_sheets")
    if not sheets.get("enabled"):
        return [Check("google_sheets", True, "desactivado; solicitudes locales de manifiesto")]

    checks = [
        Check("google_sheets:spreadsheet_id", bool(str(sheets.get("spreadsheet_id") or "").strip()), "ID de hoja"),
    ]
    value = sheets.get("credentials_file")
    credentials = settings.resolve_path(value) if value else None
    checks.append(Check(
        "google_sheets:credentials",
        bool(credentials and credentials.is_file()),
        str(credentials) if credentials else "ruta de credenciales pendiente",
    ))

    if credentials and credentials.is_file() and str(sheets.get("spreadsheet_id") or "").strip():
        try:
            from goes_service.application.container import _build_request_service

            request_service = _build_request_service(settings)
            active_requests = request_service.get_active_requests()
            valid = request_service.configuration_valid
            checks.append(Check(
                "google_sheets:preflight",
                valid,
                f"{len(active_requests)} solicitud(es) GOES activa(s)" if valid
                else "Configuración inválida; revise hojas, encabezados y referencias en el registro",
            ))
        except Exception as exc:
            checks.append(Check("google_sheets:preflight", False, str(exc)))
    else:
        checks.append(Check(
            "google_sheets:preflight", False,
            "No se pudo validar: revise spreadsheet_id y archivo de credenciales",
        ))

    products = settings.section("products")
    science = {"truecolor", "single_channel", "bands", "band09_alt", "simple_water_vapor"}
    if any(products.get(name, {}).get("enabled") for name in science):
        for module in ("numpy", "scipy", "matplotlib", "PIL", "netCDF4", "cartopy", "pyorbital", "pyspectral"):
            try:
                import_module(module)
            except (ImportError, OSError) as exc:
                checks.append(Check(f"dependency:{module}", False, str(exc)))
            else:
                checks.append(Check(f"dependency:{module}", True, "disponible"))
    return checks


def _check_dropbox(settings: Settings) -> list[Check]:
    publishers = settings.section("publishers")
    dropbox = publishers.get("dropbox", {})
    enabled = dropbox.get("enabled") is True
    checks = [Check(
        "dropbox:mode", True,
        "publicación integrada activa" if enabled else "desactivada en este YAML",
    )]
    if not enabled:
        return checks

    local = publishers.get("filesystem", {})
    mirror = settings.resolve_path(local.get("destination", "./data/published"))
    credentials = settings.resolve_path(
        dropbox.get("credentials_file", "secrets/dropbox.credentials.json")
    )
    ffmpeg = str(settings.section("animation").get("ffmpeg", "ffmpeg"))
    image_count = (
        sum(path.is_file() for path in mirror.glob("*_latest.png"))
        if local.get("flat_latest", True) is True else len(latest_images_by_series(mirror))
    )
    checks.extend([
        Check("dropbox:local", local.get("enabled") is True, f"{mirror} · {image_count} PNG vigentes"),
        Check("dropbox:credentials", credentials.is_file(), str(credentials)),
        Check("dropbox:sdk", find_spec("dropbox") is not None, "extra .[dropbox]"),
        Check("dropbox:ffmpeg", which(ffmpeg) is not None, ffmpeg),
    ])
    return checks


def run_doctor(settings: Settings) -> list[Check]:
    checks = _check_paths(settings)

    checks.append(
        Check(
            name="python",
            ok=True,
            detail=sys.executable,
        )
    )

    checks.append(_check_database(settings))
    checks.extend(_check_provider(settings))
    checks.extend(_check_processing(settings))
    checks.extend(_check_dropbox(settings))

    return checks
