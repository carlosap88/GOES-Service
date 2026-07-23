from __future__ import annotations

from pathlib import Path
from typing import Callable

from .manifest import ManifestProduct


class ProductRegistry:
    """Registro de productos nativos.

    Los procesadores TrueColor y Bands se importan de forma diferida para que
    comandos como doctor, config y manifest no requieran dependencias
    científicas opcionales durante el arranque.
    """

    def __init__(self, project_root: Path, output_root: Path):
        self.project_root = project_root
        self.output_root = output_root

        self.factories: dict[str, Callable[[], object]] = {
            "manifest": lambda: ManifestProduct(output_root),
            "truecolor": self._build_truecolor,
            "bands": self._build_bands,
        }

    def _build_truecolor(self):
        from .truecolor.product import TrueColorProduct

        return TrueColorProduct(
            project_root=self.project_root,
            output_root=self.output_root,
        )

    def _build_bands(self):
        from .bands.product import BandsProduct

        return BandsProduct(
            project_root=self.project_root,
            output_root=self.output_root,
        )

    def create(self, name: str):
        try:
            factory = self.factories[name]
        except KeyError as exc:
            available = ", ".join(self.names())
            raise KeyError(
                f"Plugin desconocido: {name!r}. Disponibles: {available}"
            ) from exc

        return factory()

    def names(self) -> list[str]:
        return sorted(self.factories)
