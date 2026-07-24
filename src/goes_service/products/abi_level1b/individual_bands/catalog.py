"""Compatibilidad del catálogo ABI bajo la nueva taxonomía."""

from goes_service.products.single_channel.catalog import (
    CHANNEL_PRODUCTS,
    ChannelDefinition,
    get_channel_definition,
    is_single_channel_product,
)

__all__ = [
    "CHANNEL_PRODUCTS",
    "ChannelDefinition",
    "get_channel_definition",
    "is_single_channel_product",
]
