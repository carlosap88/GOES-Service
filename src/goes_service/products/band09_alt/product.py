from __future__ import annotations

from pathlib import Path
from typing import Any, Mapping

from goes_service.domain.models import ProductResult, Scan
from goes_service.products.single_channel.product import SingleChannelProduct


class Band09AltProduct(SingleChannelProduct):
    """Genera ABI C09 con el realce alternativo gris-azul dedicado."""

    name = "band09_alt"

    _CPT_RELATIVE_PATH = Path("assets/colortables/BAND09_ALT.cpt")
    _TEMPERATURE_MIN_C = -90.0
    _TEMPERATURE_MAX_C = 0.0
    _TICK_INTERVAL_C = 10.0

    def __init__(self, project_root: Path, output_root: Path) -> None:
        super().__init__(project_root=project_root, output_root=output_root)

    def process(
        self,
        scan: Scan,
        config: Mapping[str, Any],
        *,
        dry_run: bool = False,
    ) -> ProductResult:
        """Fuerza la configuración científica propia de GOES_CH09_ALT.

        La imagen y su colorbar comparten explícitamente CPT, rango térmico y
        separación de marcas. Así, ninguna configuración heredada del canal 09
        estándar o del grupo de vapor de agua puede sustituir la escala.
        """
        cpt_path = (self.project_root / self._CPT_RELATIVE_PATH).resolve()
        if not cpt_path.is_file():
            raise FileNotFoundError(
                "No existe la tabla de colores requerida por GOES_CH09_ALT: "
                f"{cpt_path}"
            )

        settings = dict(config)
        settings.update(
            {
                "channel": 9,
                "variant": "alternative",
                "enhancement": "cpt",
                "product_id": "GOES_CH09_ALT",
                "cpt_path": str(cpt_path),
                "temperature_min_c": self._TEMPERATURE_MIN_C,
                "temperature_max_c": self._TEMPERATURE_MAX_C,
                "show_colorbar": {
                    "enabled": True,
                    "cpt_path": str(cpt_path),
                    "minimum": self._TEMPERATURE_MIN_C,
                    "maximum": self._TEMPERATURE_MAX_C,
                    "tick_interval": self._TICK_INTERVAL_C,
                },
            }
        )

        return super().process(scan, settings, dry_run=dry_run)
