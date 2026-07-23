from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Any

from .errors import ConfigurationError


@dataclass(frozen=True)
class Extent:
    """Límites geográficos de un dominio."""

    west: float
    south: float
    east: float
    north: float

    def __post_init__(self) -> None:
        values = {
            "west": self.west,
            "south": self.south,
            "east": self.east,
            "north": self.north,
        }

        for name, value in values.items():
            if not math.isfinite(value):
                raise ConfigurationError(
                    f"domains.*.extent.{name} debe ser un número finito"
                )

        if not -180.0 <= self.west <= 180.0:
            raise ConfigurationError(
                "domains.*.extent.west debe estar entre -180 y 180"
            )

        if not -180.0 <= self.east <= 180.0:
            raise ConfigurationError(
                "domains.*.extent.east debe estar entre -180 y 180"
            )

        if not -90.0 <= self.south <= 90.0:
            raise ConfigurationError(
                "domains.*.extent.south debe estar entre -90 y 90"
            )

        if not -90.0 <= self.north <= 90.0:
            raise ConfigurationError(
                "domains.*.extent.north debe estar entre -90 y 90"
            )

        if self.west >= self.east:
            raise ConfigurationError(
                "domains.*.extent.west debe ser menor que east"
            )

        if self.south >= self.north:
            raise ConfigurationError(
                "domains.*.extent.south debe ser menor que north"
            )

    @classmethod
    def from_dict(cls, value: Any, *, domain_name: str) -> "Extent":
        if not isinstance(value, dict):
            raise ConfigurationError(
                f"domains.{domain_name}.extent debe ser un mapa YAML"
            )

        required = ("west", "south", "east", "north")
        missing = [key for key in required if key not in value]

        if missing:
            keys = ", ".join(missing)
            raise ConfigurationError(
                f"Faltan límites en domains.{domain_name}.extent: {keys}"
            )

        try:
            return cls(
                west=float(value["west"]),
                south=float(value["south"]),
                east=float(value["east"]),
                north=float(value["north"]),
            )
        except (TypeError, ValueError) as exc:
            raise ConfigurationError(
                f"Los límites de domains.{domain_name}.extent "
                "deben ser numéricos"
            ) from exc

    def as_tuple(self) -> tuple[float, float, float, float]:
        """Retorna el orden habitual para mapas: west, east, south, north."""

        return self.west, self.east, self.south, self.north