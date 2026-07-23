from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from types import MappingProxyType
from typing import Any, Mapping


@dataclass(frozen=True, slots=True)
class Scan:
    """
    Representa una pasada o escena satelital disponible para procesamiento.

    Un Scan identifica una escena mediante:

    - satélite;
    - producto de origen;
    - fecha y hora;
    - canales disponibles;
    - archivos locales asociados;
    - metadatos adicionales.

    La clase es inmutable para evitar modificaciones accidentales durante
    la ejecución del pipeline.
    """

    satellite: str
    product: str
    scan_time: datetime

    channels: tuple[int, ...] = ()
    files: Mapping[int, Path] = field(default_factory=dict)
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        satellite = self._normalize_required_string(
            self.satellite,
            field_name="satellite",
        )

        product = self._normalize_required_string(
            self.product,
            field_name="product",
        )

        scan_time = self._normalize_scan_time(self.scan_time)
        channels = self._normalize_channels(self.channels)
        files = self._normalize_files(self.files)
        metadata = self._normalize_metadata(self.metadata)

        file_channels = set(files)
        declared_channels = set(channels)

        if file_channels and not file_channels.issubset(declared_channels):
            missing = sorted(file_channels - declared_channels)

            raise ValueError(
                "Los archivos contienen canales no declarados en "
                f"channels: {missing}"
            )

        object.__setattr__(self, "satellite", satellite)
        object.__setattr__(self, "product", product)
        object.__setattr__(self, "scan_time", scan_time)
        object.__setattr__(self, "channels", channels)
        object.__setattr__(
            self,
            "files",
            MappingProxyType(files),
        )
        object.__setattr__(
            self,
            "metadata",
            MappingProxyType(metadata),
        )

    @staticmethod
    def _normalize_required_string(
        value: str,
        *,
        field_name: str,
    ) -> str:
        if not isinstance(value, str) or not value.strip():
            raise ValueError(
                f"{field_name} debe ser una cadena no vacía"
            )

        return value.strip()

    @staticmethod
    def _normalize_scan_time(value: datetime) -> datetime:
        if not isinstance(value, datetime):
            raise TypeError(
                "scan_time debe ser una instancia de datetime"
            )

        if value.tzinfo is None:
            raise ValueError(
                "scan_time debe incluir zona horaria"
            )

        return value.astimezone(timezone.utc)

    @staticmethod
    def _normalize_channels(
        value: tuple[int, ...],
    ) -> tuple[int, ...]:
        if value is None:
            return ()

        try:
            channels = tuple(
                sorted(
                    {
                        int(channel)
                        for channel in value
                    }
                )
            )
        except (TypeError, ValueError) as exc:
            raise ValueError(
                "channels solo debe contener números enteros"
            ) from exc

        invalid_channels = [
            channel
            for channel in channels
            if channel < 1 or channel > 16
        ]

        if invalid_channels:
            raise ValueError(
                "Los canales ABI deben estar entre 1 y 16: "
                f"{invalid_channels}"
            )

        return channels

    @staticmethod
    def _normalize_files(
        value: Mapping[int, Path],
    ) -> dict[int, Path]:
        if value is None:
            return {}

        if not isinstance(value, Mapping):
            raise TypeError(
                "files debe ser un mapa canal -> ruta"
            )

        normalized: dict[int, Path] = {}

        for raw_channel, raw_path in value.items():
            try:
                channel = int(raw_channel)
            except (TypeError, ValueError) as exc:
                raise ValueError(
                    f"Canal de archivo inválido: {raw_channel!r}"
                ) from exc

            if channel < 1 or channel > 16:
                raise ValueError(
                    f"Canal de archivo fuera de rango: {channel}"
                )

            path = Path(raw_path).expanduser()

            normalized[channel] = path

        return normalized

    @staticmethod
    def _normalize_metadata(
        value: Mapping[str, Any],
    ) -> dict[str, Any]:
        if value is None:
            return {}

        if not isinstance(value, Mapping):
            raise TypeError(
                "metadata debe ser un mapa"
            )

        normalized: dict[str, Any] = {}

        for raw_key, item in value.items():
            if not isinstance(raw_key, str) or not raw_key.strip():
                raise ValueError(
                    "Las claves de metadata deben ser cadenas no vacías"
                )

            normalized[raw_key.strip()] = item

        return normalized

    @property
    def id(self) -> str:
        """
        Identificador determinístico de la escena.

        Ejemplo:

        GOES-19_ABI-L1b-RadF_20260723T153000Z
        """

        timestamp = self.scan_time.strftime("%Y%m%dT%H%M%SZ")

        return (
            f"{self.satellite}_"
            f"{self.product}_"
            f"{timestamp}"
        )

    @property
    def available_channels(self) -> tuple[int, ...]:
        """Canales que ya tienen un archivo local asociado."""

        return tuple(sorted(self.files))

    @property
    def missing_channels(self) -> tuple[int, ...]:
        """Canales declarados que todavía no tienen archivo local."""

        available = set(self.files)

        return tuple(
            channel
            for channel in self.channels
            if channel not in available
        )

    @property
    def is_complete(self) -> bool:
        """Indica si todos los canales declarados tienen archivo."""

        return not self.missing_channels

    def has_channel(self, channel: int) -> bool:
        """Indica si el canal pertenece a la escena."""

        try:
            normalized = int(channel)
        except (TypeError, ValueError):
            return False

        return normalized in self.channels

    def file_for_channel(self, channel: int) -> Path:
        """
        Devuelve el archivo local correspondiente a un canal.

        Raises:
            KeyError: si el canal todavía no tiene archivo asociado.
        """

        normalized = int(channel)

        try:
            return self.files[normalized]
        except KeyError as exc:
            raise KeyError(
                f"El scan {self.id!r} no contiene archivo "
                f"para el canal {normalized}"
            ) from exc

    def with_files(
        self,
        files: Mapping[int, Path],
    ) -> Scan:
        """
        Devuelve una nueva instancia incorporando archivos locales.

        La instancia original no se modifica.
        """

        merged_files = dict(self.files)
        merged_files.update(files)

        merged_channels = tuple(
            sorted(
                set(self.channels)
                | {
                    int(channel)
                    for channel in files
                }
            )
        )

        return Scan(
            satellite=self.satellite,
            product=self.product,
            scan_time=self.scan_time,
            channels=merged_channels,
            files=merged_files,
            metadata=self.metadata,
        )

    def with_metadata(
        self,
        **metadata: Any,
    ) -> Scan:
        """
        Devuelve una nueva instancia agregando o reemplazando metadatos.
        """

        merged_metadata = dict(self.metadata)
        merged_metadata.update(metadata)

        return Scan(
            satellite=self.satellite,
            product=self.product,
            scan_time=self.scan_time,
            channels=self.channels,
            files=self.files,
            metadata=merged_metadata,
        )
