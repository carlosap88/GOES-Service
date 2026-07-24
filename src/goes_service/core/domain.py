from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .errors import ConfigurationError
from .extent import Extent
from .product import ProductConfig


@dataclass(frozen=True)
class DomainConfig:
    """Configuración de un dominio geográfico de procesamiento."""

    name: str
    label: str
    enabled: bool
    extent: Extent
    resolution_km: float
    products: dict[str, ProductConfig] = field(default_factory=dict)
    options: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(
        cls,
        name: str,
        value: Any,
        *,
        global_products: dict[str, Any] | None = None,
    ) -> "DomainConfig":
        if not isinstance(name, str) or not name.strip():
            raise ConfigurationError(
                "El nombre del dominio debe ser una cadena válida"
            )

        if not isinstance(value, dict):
            raise ConfigurationError(
                f"domains.{name} debe ser un mapa YAML"
            )

        enabled = value.get("enabled", True)

        if not isinstance(enabled, bool):
            raise ConfigurationError(
                f"domains.{name}.enabled debe ser true o false"
            )

        label = value.get("label", name.replace("_", " ").title())

        if not isinstance(label, str) or not label.strip():
            raise ConfigurationError(
                f"domains.{name}.label debe ser una cadena válida"
            )

        extent = Extent.from_dict(
            value.get("extent"),
            domain_name=name,
        )

        resolution_value = value.get(
            "resolution_km",
            value.get("resolution"),
        )

        if resolution_value is None:
            raise ConfigurationError(
                f"Falta domains.{name}.resolution_km"
            )

        try:
            resolution_km = float(resolution_value)
        except (TypeError, ValueError) as exc:
            raise ConfigurationError(
                f"domains.{name}.resolution_km debe ser numérico"
            ) from exc

        if resolution_km <= 0:
            raise ConfigurationError(
                f"domains.{name}.resolution_km debe ser mayor que cero"
            )

        products_value = value.get("products", {})

        if not isinstance(products_value, dict):
            raise ConfigurationError(
                f"domains.{name}.products debe ser un mapa YAML"
            )

        global_products = global_products or {}

        products = {
            product_name: ProductConfig.from_dict(
                product_name,
                product_value,
                domain_name=name,
                global_config=global_products.get(product_name, {}),
            )
            for product_name, product_value in products_value.items()
        }

        reserved_keys = {
            "enabled",
            "label",
            "extent",
            "resolution",
            "resolution_km",
            "products",
        }

        options = {
            key: item
            for key, item in value.items()
            if key not in reserved_keys
        }

        return cls(
            name=name.strip(),
            label=label.strip(),
            enabled=enabled,
            extent=extent,
            resolution_km=resolution_km,
            products=products,
            options=options,
        )

    @property
    def enabled_products(self) -> tuple[ProductConfig, ...]:
        return tuple(
            product
            for product in self.products.values()
            if product.enabled
        )

    def product(self, name: str) -> ProductConfig:
        try:
            return self.products[name]
        except KeyError as exc:
            raise ConfigurationError(
                f"El dominio {self.name!r} no define el producto {name!r}"
            ) from exc