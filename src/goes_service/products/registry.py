from __future__ import annotations

from pathlib import Path
from typing import Callable

from .manifest import ManifestProduct
from .cira_catalog import CIRA_PRODUCTS
from goes_service.download.auxiliary import SCALAR_LEVEL2_STREAMS
from .multispectral_rgb_composites.catalog import RGB_RECIPES


class ProductRegistry:
    """Registro de productos nativos del servicio GOES.

    Los productos científicos se importan de forma diferida para evitar que
    comandos como doctor, config y manifest requieran cargar dependencias
    científicas opcionales durante el arranque.
    """

    def __init__(
        self,
        project_root: Path,
        output_root: Path,
    ) -> None:
        self.project_root = Path(project_root)
        self.output_root = Path(output_root)

        self.factories: dict[str, Callable[[], object]] = {
            "manifest": lambda: ManifestProduct(self.output_root, self.project_root),
            "truecolor": self._build_truecolor,
            "geocolor_cira": self._build_geocolor_cira,
            "rgb_day_night": self._build_rgb_day_night,
            "cloud_top_phase": self._build_cloud_top_phase,
            "dmw": self._build_dmw,
            "single_channel": self._build_single_channel,
            "simple_water_vapor": self._build_simple_water_vapor,
            "band09_alt": self._build_band09_alt,
            "bands": self._build_bands,
            **{name: self._cira_factory(name) for name in CIRA_PRODUCTS},
            **{name: self._scalar_factory(name) for name in SCALAR_LEVEL2_STREAMS},
            **{name: self._rgb_factory(name) for name in RGB_RECIPES},
        }

    def _cira_factory(self, name):
        def build():
            from .geocolor_cira import GeoColorCiraProduct
            return GeoColorCiraProduct(self.project_root, self.output_root, CIRA_PRODUCTS[name])
        return build

    def _scalar_factory(self, name):
        def build():
            from .level2_products.scalar import ScalarLevel2Product
            return ScalarLevel2Product(self.project_root, self.output_root, name)
        return build

    def _rgb_factory(self, name):
        def build():
            from .multispectral_rgb_composites.product import CatalogRgbProduct

            return CatalogRgbProduct(self.project_root, self.output_root, name)

        return build

    def _build_dmw(self):
        from .level2_products.dmw import DmwProduct
        return DmwProduct(self.project_root, self.output_root)

    def _build_cloud_top_phase(self):
        from .level2_products.cloud_top_phase import CloudTopPhaseProduct

        return CloudTopPhaseProduct(self.project_root, self.output_root)

    def _build_rgb_day_night(self):
        from .rgb_day_night import RgbDayNightProduct

        return RgbDayNightProduct(self.project_root, self.output_root)

    def _build_geocolor_cira(self):
        from .geocolor_cira import GeoColorCiraProduct

        return GeoColorCiraProduct(self.project_root, self.output_root)

    def _build_truecolor(self):
        from .multispectral_imagery.truecolor import TrueColorProduct

        return TrueColorProduct(
            project_root=self.project_root,
            output_root=self.output_root,
        )

    def _build_single_channel(self):
        from .abi_bands import SingleChannelProduct

        return SingleChannelProduct(
            project_root=self.project_root,
            output_root=self.output_root,
        )

    def _build_simple_water_vapor(self):
        from .multispectral_rgb_composites.simple_water_vapor import (
            SimpleWaterVaporProduct,
        )

        return SimpleWaterVaporProduct(
            project_root=self.project_root,
            output_root=self.output_root,
        )

    def _build_band09_alt(self):
        from .abi_bands import Band09AltProduct

        return Band09AltProduct(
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
        normalized = str(name).strip().lower()

        try:
            factory = self.factories[normalized]
        except KeyError as exc:
            available = ", ".join(self.names())
            raise KeyError(
                f"Plugin desconocido: {name!r}. "
                f"Disponibles: {available}"
            ) from exc

        return factory()

    def names(self) -> list[str]:
        return sorted(self.factories)
