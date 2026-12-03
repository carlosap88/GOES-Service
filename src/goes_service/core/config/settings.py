from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
from typing import Any

from ..domain import DomainConfig
from ..errors import ConfigurationError


@dataclass(frozen=True)
class Settings:
    """Configuración principal de GOES Service."""

    raw: dict[str, Any]
    source: Path

    def section(self, name: str) -> dict[str, Any]:
        """Obtiene una sección de configuración como mapa."""

        value = self.raw.get(name, {})

        if not isinstance(value, dict):
            raise ConfigurationError(
                f"La sección {name!r} debe ser un mapa YAML"
            )

        return value

    @property
    def project_root(self) -> Path:
        value = self.section("service").get("project_root")
        if not value:
            return self.source.parent.parent
        path = Path(os.path.expandvars(str(value))).expanduser()
        return (self.source.parent / path).resolve()

    def resolve_path(self, value: str | Path) -> Path:
        """Resuelve una ruta respecto a la raíz del proyecto."""

        expanded = Path(
            os.path.expandvars(str(value))
        ).expanduser()

        if expanded.is_absolute():
            return expanded.resolve()

        project_root = self.project_root
        return (project_root / expanded).resolve()

    def path(self, name: str) -> Path:
        """Obtiene y resuelve una ruta de la sección paths."""

        value = self.section("paths").get(name)

        if not value:
            raise ConfigurationError(f"Falta paths.{name}")

        return self.resolve_path(value)

    @property
    def database(self) -> Path:
        """Ruta del archivo de base de datos."""

        value = self.section("service").get(
            "database",
            "./runtime/goes-service.sqlite3",
        )

        return self.resolve_path(value)

    @property
    def domain_directory(self) -> Path:
        """Directorio que contiene las configuraciones de dominios."""

        sources = self.section("domain_sources")
        value = sources.get("directory", "./domains")

        path = Path(
            os.path.expandvars(str(value))
        ).expanduser()

        if path.is_absolute():
            return path.resolve()

        # Se interpreta respecto al directorio de settings.yaml.
        return (self.source.parent / path).resolve()

    @property
    def domain_pattern(self) -> str:
        """Patrón utilizado para descubrir archivos de dominio."""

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
        """Carga todos los dominios configurados."""

        # Importación local para evitar dependencia circular:
        # loader -> Settings -> loader.
        from .loader import load_domains

        return load_domains(
            directory=self.domain_directory,
            pattern=self.domain_pattern,
            global_products=self.section("products"),
        )

    @property
    def enabled_domains(self) -> tuple[DomainConfig, ...]:
        """Devuelve solamente los dominios habilitados."""

        return tuple(
            domain
            for domain in self.domains.values()
            if domain.enabled
        )

    def domain(self, name: str) -> DomainConfig:
        """Obtiene un dominio por nombre."""

        try:
            return self.domains[name]
        except KeyError as exc:
            raise ConfigurationError(
                f"No existe el dominio configurado {name!r}"
            ) from exc