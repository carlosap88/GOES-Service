from __future__ import annotations

from pathlib import Path
from typing import Any, Mapping

from goes_service.domain.models import ProductResult, Scan
from goes_service.products.single_channel.product import SingleChannelProduct


class Band09AltProduct(SingleChannelProduct):
    """Genera ABI C09 con el realce alternativo gris-azul dedicado."""

    name = "band09_alt"

    _CPT_RELATIVE_PATH = Path("assets/colortables/BAND09_ALT.cpt")
    _TEMPERATURE_MIN_C = -103.15  # 170 K
    _TEMPERATURE_MAX_C = 56.85    # 330 K
    _COLORBAR_TICKS_K = (
        330,
        320,
        310,
        300,
        290,
        280,
        270,
        260,
        250,
        240,
        235,
        230,
        210,
        190,
        170,
    )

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

        El realce cubre 170-330 K, coincidiendo con la escala de referencia del
        producto Band 9: 6.9 µm (Alternate Color Table). El procesamiento sigue
        usando grados Celsius internamente, mientras la leyenda se expresa en K.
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
                "colorbar_unit": "K",
                "colorbar_ticks_k": list(self._COLORBAR_TICKS_K),
                "show_colorbar": {
                    "enabled": True,
                    "cpt_path": str(cpt_path),
                    "minimum_c": self._TEMPERATURE_MIN_C,
                    "maximum_c": self._TEMPERATURE_MAX_C,
                    "unit": "K",
                    "ticks_k": list(self._COLORBAR_TICKS_K),
                },
            }
        )

        return super().process(scan, settings, dry_run=dry_run)
