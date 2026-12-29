from __future__ import annotations

from typing import Any

from ..errors import ConfigurationError
from .settings import Settings


def _require_non_empty_string(
    config: dict[str, Any],
    key: str,
) -> None:
    """Valida que una clave del proveedor sea una cadena no vacía."""

    value = config.get(key)

    if not isinstance(value, str) or not value.strip():
        raise ConfigurationError(
            f"provider.{key} debe ser una cadena válida"
        )


def _validate_channels(value: Any) -> None:
    """Valida la lista de canales ABI."""

    if not isinstance(value, list) or not value:
        raise ConfigurationError(
            "provider.required_channels debe ser una lista no vacía"
        )

    try:
        channels = [int(channel) for channel in value]
    except (TypeError, ValueError) as exc:
        raise ConfigurationError(
            "provider.required_channels solo debe contener enteros"
        ) from exc

    if any(channel < 1 or channel > 16 for channel in channels):
        raise ConfigurationError(
            "provider.required_channels debe contener canales "
            "entre 1 y 16"
        )


def _validate_satellites(value: Any) -> None:
    """Valida la configuración de satélites del proveedor."""

    if not isinstance(value, list) or not value:
        raise ConfigurationError(
            "provider.satellites debe ser una lista no vacía"
        )

    for satellite in value:
        if isinstance(satellite, str):
            if not satellite.strip():
                raise ConfigurationError(
                    "provider.satellites contiene un valor vacío"
                )

            continue

        if not isinstance(satellite, dict):
            raise ConfigurationError(
                "Cada satélite debe ser una cadena o un mapa YAML"
            )

        name = satellite.get("name") or satellite.get("satellite")
        bucket = satellite.get("bucket")

        if not isinstance(name, str) or not name.strip():
            raise ConfigurationError(
                "Cada satélite debe definir name o satellite"
            )

        if bucket is not None and (
            not isinstance(bucket, str)
            or not bucket.strip()
        ):
            raise ConfigurationError(
                "El bucket del satélite debe ser una cadena válida"
            )


def _validate_domains(settings: Settings) -> None:
    """Valida que existan dominios operativos utilizables."""

    domains = settings.domains

    if not domains:
        raise ConfigurationError(
            "Debe existir al menos un dominio configurado"
        )

    enabled_domains = settings.enabled_domains

    if not enabled_domains:
        raise ConfigurationError(
            "Debe existir al menos un dominio habilitado"
        )

    for domain in enabled_domains:
        if not domain.products:
            raise ConfigurationError(
                f"El dominio habilitado {domain.name!r} "
                "debe definir productos"
            )

        if not domain.enabled_products:
            raise ConfigurationError(
                f"El dominio habilitado {domain.name!r} "
                "debe tener al menos un producto habilitado"
            )


def _validate_provider(settings: Settings) -> None:
    """Valida la configuración del proveedor de datos."""

    provider = settings.section("provider")

    provider_type = str(
        provider.get("type", "noop")
    ).strip().lower()

    allowed_provider_types = {
        "noop",
        "native_noaa",
    }

    if provider_type not in allowed_provider_types:
        allowed = ", ".join(sorted(allowed_provider_types))

        raise ConfigurationError(
            f"provider.type inválido: {provider_type!r}. "
            f"Valores permitidos: {allowed}"
        )

    channels = provider.get(
        "channels",
        provider.get(
            "required_channels",
            [1, 2, 3],
        ),
    )

    _validate_channels(channels)

    if provider_type != "native_noaa":
        return

    _require_non_empty_string(provider, "product")
    _validate_satellites(provider.get("satellites"))

    numeric_keys = (
        "timeout_seconds",
        "connect_timeout",
        "read_timeout",
        "retries",
        "max_retries",
        "hours_back",
        "max_age_minutes",
        "max_scans_per_run",
        "future_tolerance_minutes",
    )

    for numeric_key in numeric_keys:
        value = provider.get(numeric_key)

        if value is None:
            continue

        try:
            if int(value) < 0:
                raise ValueError
        except (TypeError, ValueError) as exc:
            raise ConfigurationError(
                f"provider.{numeric_key} debe ser "
                "un entero no negativo"
            ) from exc


def _validate_retention(settings: Settings) -> None:
    """Valida los interruptores y periodos de retención."""

    retention = settings.section("retention")
    for key in ("enabled", "netcdf_enabled"):
        value = retention.get(key)
        if value is not None and not isinstance(value, bool):
            raise ConfigurationError(f"retention.{key} debe ser true o false")

    positive_integer_keys = (
        "output_hours",
        "netcdf_max_age_hours",
        "netcdf_scans",
        "temp_hours",
        "logs_days",
    )
    for key in positive_integer_keys:
        value = retention.get(key)
        if value is not None and (type(value) is not int or value < 1):
            raise ConfigurationError(f"retention.{key} debe ser un entero positivo")



def _validate_publishers(settings: Settings) -> None:
    """Valida las opciones de publicación externa antes de iniciar el ciclo."""
    publishers = settings.section("publishers")
    dropbox = publishers.get("dropbox", {})
    if not isinstance(dropbox, dict):
        raise ConfigurationError("publishers.dropbox debe ser un mapa YAML")

    for key in ("enabled", "prune_inactive", "webp_lossless"):
        value = dropbox.get(key)
        if value is not None and not isinstance(value, bool):
            raise ConfigurationError(f"publishers.dropbox.{key} debe ser true o false")

    image_format = dropbox.get("image_format", "png")
    if not isinstance(image_format, str) or image_format.strip().lower() not in {"png", "webp"}:
        raise ConfigurationError("publishers.dropbox.image_format debe ser png o webp")

    quality = dropbox.get("webp_quality", 85)
    if type(quality) is not int or not 1 <= quality <= 100:
        raise ConfigurationError(
            "publishers.dropbox.webp_quality debe ser un entero entre 1 y 100"
        )

def validate_settings(settings: Settings) -> None:
    """Valida la configuración completa del servicio."""

    required_sections = (
        "service",
        "paths",
        "provider",
        "workflow",
        "products",
        "domain_sources",
    )

    for section in required_sections:
        settings.section(section)

    required_paths = (
        "input",
        "ready",
        "output",
        "cache",
        "temp",
        "state",
        "logs",
        "assets",
    )

    for path_name in required_paths:
        settings.path(path_name)

    _validate_provider(settings)
    _validate_retention(settings)
    _validate_publishers(settings)
    _validate_domains(settings)