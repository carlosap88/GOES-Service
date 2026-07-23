from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
from typing import Any

import yaml

from .domain import DomainConfig
from .errors import ConfigurationError


@dataclass(frozen=True)
class Settings:
    """Configuración principal de GOES Service."""

    raw: dict[str, Any]
    source: Path

    def section(self, name: str) -> dict[str, Any]:
        value = self.raw.get(name, {})

        if not isinstance(value, dict):
            raise ConfigurationError(
                f"La sección {name!r} debe ser un mapa YAML"
            )

        return value

    def resolve_path(self, value: str | Path) -> Path:
        """Resuelve una ruta respecto a la raíz del proyecto."""

        expanded = Path(
            os.path.expandvars(str(value))
        ).expanduser()

        if expanded.is_absolute():
            return expanded.resolve()

        project_root = self.source.parent.parent
        return (project_root / expanded).resolve()

    def path(self, name: str) -> Path:
        value = self.section("paths").get(name)

        if not value:
            raise ConfigurationError(f"Falta paths.{name}")

        return self.resolve_path(value)

    @property
    def database(self) -> Path:
        value = self.section("service").get(
            "database",
            "./runtime/goes-service.sqlite3",
        )

        return self.resolve_path(value)

    @property
    def domain_directory(self) -> Path:
        sources = self.section("domain_sources")
        value = sources.get("directory", "./domains")

        path = Path(
            os.path.expandvars(str(value))
        ).expanduser()

        if path.is_absolute():
            return path.resolve()

        # domain_sources.directory se interpreta respecto a config/
        return (self.source.parent / path).resolve()

    @property
    def domain_pattern(self) -> str:
        value = self.section("domain_sources").get(
            "pattern",
            "*.yaml",
        )

        if not isinstance(value, str) or not value.strip():
            raise ConfigurationError(
                "domain_sources.pattern debe ser una cadena válida"
            )

        return value.strip()

    @property
    def domains(self) -> dict[str, DomainConfig]:
        return load_domains(
            directory=self.domain_directory,
            pattern=self.domain_pattern,
            global_products=self.section("products"),
        )

    @property
    def enabled_domains(self) -> tuple[DomainConfig, ...]:
        return tuple(
            domain
            for domain in self.domains.values()
            if domain.enabled
        )

    def domain(self, name: str) -> DomainConfig:
        try:
            return self.domains[name]
        except KeyError as exc:
            raise ConfigurationError(
                f"No existe el dominio configurado {name!r}"
            ) from exc


def read_yaml_file(path: Path) -> dict[str, Any]:
    """Lee un archivo YAML y garantiza una raíz tipo mapa."""

    try:
        data = yaml.safe_load(
            path.read_text(encoding="utf-8")
        ) or {}
    except OSError as exc:
        raise ConfigurationError(
            f"No se pudo leer el archivo YAML: {path}"
        ) from exc
    except yaml.YAMLError as exc:
        raise ConfigurationError(
            f"YAML inválido en {path}: {exc}"
        ) from exc

    if not isinstance(data, dict):
        raise ConfigurationError(
            f"La raíz de {path} debe ser un mapa YAML"
        )

    return data


def load_domains(
    *,
    directory: Path,
    pattern: str,
    global_products: dict[str, Any],
) -> dict[str, DomainConfig]:
    """Carga los dominios definidos como archivos YAML independientes."""

    if not directory.exists():
        raise ConfigurationError(
            f"No existe el directorio de dominios: {directory}"
        )

    if not directory.is_dir():
        raise ConfigurationError(
            f"La ruta de dominios no es un directorio: {directory}"
        )

    domain_files = sorted(
        path
        for path in directory.glob(pattern)
        if path.is_file()
    )

    if not domain_files:
        raise ConfigurationError(
            f"No se encontraron dominios con patrón "
            f"{pattern!r} en {directory}"
        )

    domains: dict[str, DomainConfig] = {}

    for domain_file in domain_files:
        data = read_yaml_file(domain_file)

        name = data.get("name", domain_file.stem)

        if not isinstance(name, str) or not name.strip():
            raise ConfigurationError(
                f"{domain_file}: name debe ser una cadena válida"
            )

        name = name.strip()

        if name in domains:
            raise ConfigurationError(
                f"Dominio duplicado {name!r}: {domain_file}"
            )

        domain_data = {
            key: value
            for key, value in data.items()
            if key != "name"
        }

        domains[name] = DomainConfig.from_dict(
            name,
            domain_data,
            global_products=global_products,
        )

    return domains


def load_settings(path: str | Path) -> Settings:
    source = Path(path).expanduser().resolve()

    if not source.exists():
        raise ConfigurationError(
            f"No existe el archivo de configuración: {source}"
        )

    settings = Settings(
        raw=read_yaml_file(source),
        source=source,
    )

    validate_settings(settings)
    return settings


def _require_non_empty_string(
    config: dict[str, Any],
    key: str,
) -> None:
    value = config.get(key)

    if not isinstance(value, str) or not value.strip():
        raise ConfigurationError(
            f"provider.{key} debe ser una cadena válida"
        )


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
            "provider.required_channels debe contener canales "
            "entre 1 y 16"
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
            not isinstance(bucket, str)
            or not bucket.strip()
        ):
            raise ConfigurationError(
                "El bucket del satélite debe ser una cadena válida"
            )


def _validate_domains(settings: Settings) -> None:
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


def validate_settings(settings: Settings) -> None:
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
            "max_age_minutes",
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
                    f"provider.{numeric_key} debe ser "
                    "un entero no negativo"
                ) from exc

    _validate_domains(settings)