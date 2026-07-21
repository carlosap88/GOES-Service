from __future__ import annotations
from dataclasses import dataclass
from pathlib import Path
from typing import Any
import os
import yaml
from .errors import ConfigurationError

@dataclass(frozen=True)
class Settings:
    raw: dict[str, Any]
    source: Path

    def section(self, name: str) -> dict[str, Any]:
        value = self.raw.get(name, {})
        if not isinstance(value, dict):
            raise ConfigurationError(f"La sección {name!r} debe ser un mapa YAML")
        return value

    def path(self, name: str) -> Path:
        value = self.section("paths").get(name)
        if not value:
            raise ConfigurationError(f"Falta paths.{name}")
        p = Path(os.path.expandvars(str(value))).expanduser()
        return p if p.is_absolute() else (self.source.parent.parent / p).resolve()

    @property
    def database(self) -> Path:
        value = self.section("service").get("database", "./runtime/goes-service.sqlite3")
        p = Path(os.path.expandvars(str(value))).expanduser()
        return p if p.is_absolute() else (self.source.parent.parent / p).resolve()


def load_settings(path: str | Path) -> Settings:
    source = Path(path).expanduser().resolve()
    if not source.exists():
        raise ConfigurationError(f"No existe el archivo de configuración: {source}")
    data = yaml.safe_load(source.read_text(encoding="utf-8")) or {}
    if not isinstance(data, dict):
        raise ConfigurationError("La raíz del YAML debe ser un mapa")
    settings = Settings(raw=data, source=source)
    validate_settings(settings)
    return settings


def validate_settings(settings: Settings) -> None:
    for section in ("service", "paths", "provider", "workflow", "products"):
        settings.section(section)
    for path_name in ("input", "output", "cache", "temp", "state", "logs", "assets"):
        settings.path(path_name)
