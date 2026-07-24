from __future__ import annotations

from pathlib import Path
from typing import Any, Mapping

from goes_service.domain.models import ProductResult, Scan
from goes_service.products.single_channel.product import SingleChannelProduct


class Band09AltProduct(SingleChannelProduct):
    """Genera la banda ABI 09 con la paleta alternativa gris-azul."""

    name = "band09_alt"

    def __init__(self, project_root: Path, output_root: Path) -> None:
        super().__init__(project_root=project_root, output_root=output_root)

    def process(
        self,
        scan: Scan,
        config: Mapping[str, Any],
        *,
        dry_run: bool = False,
    ) -> ProductResult:
        settings = dict(config)
        settings["channel"] = 9
        settings["variant"] = "alternative"
        settings.setdefault("product_id", "GOES_BAND09_ALT")
        settings.setdefault("cpt_path", "assets/colortables/BAND09_ALT.cpt")
        settings.setdefault("show_colorbar", True)
        return super().process(scan, settings, dry_run=dry_run)
