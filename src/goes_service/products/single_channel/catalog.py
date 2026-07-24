from __future__ import annotations

from dataclasses import dataclass
from typing import Final


@dataclass(frozen=True, slots=True)
class ChannelDefinition:
    """Configuración operacional de un producto ABI de canal único."""

    product_id: str
    channel: int
    variant: str = "standard"
    output_subdir: str = "single_channel"

    def __post_init__(self) -> None:
        if not 1 <= self.channel <= 16:
            raise ValueError(
                f"Canal ABI inválido para {self.product_id}: {self.channel}"
            )


CHANNEL_PRODUCTS: Final[dict[str, ChannelDefinition]] = {
    **{
        f"GOES_CH{channel:02d}": ChannelDefinition(
            product_id=f"GOES_CH{channel:02d}",
            channel=channel,
        )
        for channel in range(1, 17)
    },
    "GOES_CH09_ALT": ChannelDefinition(
        product_id="GOES_CH09_ALT",
        channel=9,
        variant="alternative",
    ),
}


def get_channel_definition(product_id: str) -> ChannelDefinition:
    """Devuelve la definición del producto externo solicitado."""

    normalized = str(product_id).strip().upper()

    try:
        return CHANNEL_PRODUCTS[normalized]
    except KeyError as exc:
        supported = ", ".join(sorted(CHANNEL_PRODUCTS))
        raise KeyError(
            f"Producto de canal no soportado: {product_id!r}. "
            f"Productos disponibles: {supported}"
        ) from exc


def is_single_channel_product(product_id: str) -> bool:
    """Indica si el identificador pertenece a un canal ABI individual."""

    return str(product_id).strip().upper() in CHANNEL_PRODUCTS
