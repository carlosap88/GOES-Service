from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from ..domain import DomainConfig
from ..errors import ConfigurationError
from .settings import Settings
from .validator import validate_settings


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
    """Carga dominios definidos como archivos YAML independientes."""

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
    """Carga y valida la configuración principal del servicio."""

    source = Path(path).expanduser().resolve()

    if not source.exists():
        raise ConfigurationError(
            f"No existe el archivo de configuración: {source}"
        )

    if not source.is_file():
        raise ConfigurationError(
            f"La ruta de configuración no es un archivo: {source}"
        )

    settings = Settings(
        raw=read_yaml_file(source),
        source=source,
    )

    validate_settings(settings)

    return settings
