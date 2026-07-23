from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
from typing import Any

import yaml

from .errors import ConfigurationError


@dataclass(frozen=True)
class Settings:
    raw: dict[str, Any]
    source: Path

    def section(self, name: str) -> dict[str, Any]:
        value = self.raw.get(name, {})
        if not isinstance(value, dict):
            raise ConfigurationError(
                f"La sección {name!r} debe ser un mapa YAML"
            )
        return value

    def path(self, name: str) -> Path:
        value = self.section("paths").get(name)
        if not value:
            raise ConfigurationError(f"Falta paths.{name}")

        path = Path(os.path.expandvars(str(value))).expanduser()
        if path.is_absolute():
            return path

        return (self.source.parent.parent / path).resolve()

    @property
    def database(self) -> Path:
        value = self.section("service").get(
            "database",
            "./runtime/goes-service.sqlite3",
        )
        path = Path(os.path.expandvars(str(value))).expanduser()

        if path.is_absolute():
            return path

        return (self.source.parent.parent / path).resolve()


def load_settings(path: str | Path) -> Settings:
    source = Path(path).expanduser().resolve()

    if not source.exists():
        raise ConfigurationError(
            f"No existe el archivo de configuración: {source}"
        )

    data = yaml.safe_load(source.read_text(encoding="utf-8")) or {}

    if not isinstance(data, dict):
        raise ConfigurationError("La raíz del YAML debe ser un mapa")

    settings = Settings(raw=data, source=source)
    validate_settings(settings)
    return settings


def _require_non_empty_string(config: dict[str, Any], key: str) -> None:
    value = config.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ConfigurationError(f"provider.{key} debe ser una cadena válida")


def _validate_channels(value: Any) -> None:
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
            "provider.required_channels debe contener canales entre 1 y 16"
        )


def _validate_satellites(value: Any) -> None:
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
            not isinstance(bucket, str) or not bucket.strip()
        ):
            raise ConfigurationError(
                "El bucket del satélite debe ser una cadena válida"
            )


def validate_settings(settings: Settings) -> None:
    for section in (
        "service",
        "paths",
        "provider",
        "workflow",
        "products",
    ):
        settings.section(section)

    for path_name in (
        "input",
        "ready",
        "output",
        "cache",
        "temp",
        "state",
        "logs",
        "assets",
    ):
        settings.path(path_name)

    provider = settings.section("provider")
    provider_type = str(provider.get("type", "noop")).strip().lower()

    allowed_provider_types = {"noop", "native_noaa"}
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
            [1, 2, 3, 4, 5, 6, 7, 9, 13, 15],
        ),
    )
    _validate_channels(channels)

    if provider_type == "native_noaa":
        _require_non_empty_string(provider, "product")
        _validate_satellites(provider.get("satellites"))

        for numeric_key in (
            "timeout_seconds",
            "connect_timeout",
            "read_timeout",
            "retries",
            "max_retries",
            "hours_back",
            "max_scans_per_run",
            "future_tolerance_minutes",
        ):
            value = provider.get(numeric_key)
            if value is None:
                continue
            try:
                if int(value) < 0:
                    raise ValueError
            except (TypeError, ValueError) as exc:
                raise ConfigurationError(
                    f"provider.{numeric_key} debe ser un entero no negativo"
                ) from exc
