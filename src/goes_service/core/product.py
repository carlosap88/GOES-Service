from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .errors import ConfigurationError


@dataclass(frozen=True)
class ProductConfig:
    """Configuración de un producto dentro de un dominio."""

    name: str
    enabled: bool = True
    plugin: str | None = None
    timeout_seconds: int | None = None
    output_subdir: str | None = None
    options: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(
        cls,
        name: str,
        value: Any,
        *,
        domain_name: str,
        global_config: dict[str, Any] | None = None,
    ) -> "ProductConfig":
        if not isinstance(name, str) or not name.strip():
            raise ConfigurationError(
                f"Producto inválido dentro de domains.{domain_name}.products"
            )

        if value is None:
            value = {}

        if isinstance(value, bool):
            value = {"enabled": value}

        if not isinstance(value, dict):
            raise ConfigurationError(
                f"domains.{domain_name}.products.{name} "
                "debe ser un mapa YAML o un booleano"
            )

        global_config = global_config or {}

        enabled = value.get(
            "enabled",
            global_config.get("enabled", True),
        )

        if not isinstance(enabled, bool):
            raise ConfigurationError(
                f"domains.{domain_name}.products.{name}.enabled "
                "debe ser true o false"
            )

        plugin = value.get(
            "plugin",
            global_config.get("plugin", name),
        )

        if not isinstance(plugin, str) or not plugin.strip():
            raise ConfigurationError(
                f"domains.{domain_name}.products.{name}.plugin "
                "debe ser una cadena válida"
            )

        timeout = value.get(
            "timeout_seconds",
            global_config.get("timeout_seconds"),
        )

        if timeout is not None:
            try:
                timeout = int(timeout)
            except (TypeError, ValueError) as exc:
                raise ConfigurationError(
                    f"domains.{domain_name}.products.{name}."
                    "timeout_seconds debe ser un entero"
                ) from exc

            if timeout <= 0:
                raise ConfigurationError(
                    f"domains.{domain_name}.products.{name}."
                    "timeout_seconds debe ser mayor que cero"
                )

        output_subdir = value.get(
            "output_subdir",
            global_config.get("output_subdir", name),
        )

        if not isinstance(output_subdir, str) or not output_subdir.strip():
            raise ConfigurationError(
                f"domains.{domain_name}.products.{name}.output_subdir "
                "debe ser una cadena válida"
            )

        reserved_keys = {
            "enabled",
            "plugin",
            "timeout_seconds",
            "output_subdir",
        }

        options = {
            key: item
            for key, item in value.items()
            if key not in reserved_keys
        }

        return cls(
            name=name.strip(),
            enabled=enabled,
            plugin=plugin.strip(),
            timeout_seconds=timeout,
            output_subdir=output_subdir.strip(),
            options=options,
        )