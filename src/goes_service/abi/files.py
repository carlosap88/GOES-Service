from __future__ import annotations

import re
from pathlib import Path
from typing import Iterable

_CHANNEL_RE = re.compile(r"C(?P<channel>\d{2})")


def extract_channel(path: str | Path) -> int | None:
    """
    Extrae el número de canal ABI desde el nombre de un archivo.

    Ejemplos:
        OR_ABI-L1b-RadF-M6C13_G19.nc -> 13
        G19_C02_20262022130203.nc    -> 2
    """
    file_path = Path(path)
    match = _CHANNEL_RE.search(file_path.name)

    if match is None:
        return None

    channel = int(match.group("channel"))

    if not 1 <= channel <= 16:
        return None

    return channel


def collect_channel_files(
    paths: Iterable[str | Path],
) -> dict[int, Path]:
    """
    Organiza archivos ABI por número de canal.

    Si hay archivos repetidos para un mismo canal, conserva el último
    encontrado.
    """
    channels: dict[int, Path] = {}

    for value in paths:
        path = Path(value)
        channel = extract_channel(path)

        if channel is not None:
            channels[channel] = path

    return channels


def find_missing_channels(
    channel_files: dict[int, Path],
    required_channels: Iterable[int],
) -> list[int]:
    """
    Devuelve los canales requeridos que no están disponibles.
    """
    return sorted(
        channel
        for channel in required_channels
        if channel not in channel_files
    )


def channel_code(channel: int | str) -> str:
    """
    Convierte un canal ABI al formato C01-C16.

    Acepta:
        13
        "13"
        "C13"
    """

    if isinstance(channel, str):
        channel = channel.upper().replace("C", "")
        channel = int(channel)

    if not 1 <= channel <= 16:
        raise ValueError(
            f"Canal ABI inválido: {channel}. Debe estar entre 1 y 16."
        )

    return f"C{channel:02d}"


def has_required_channels(
    channel_files: dict[int, Path],
    required_channels: Iterable[int],
) -> bool:
    """
    Indica si todos los canales requeridos están disponibles.
    """

    return not find_missing_channels(
        channel_files,
        required_channels,
    )
