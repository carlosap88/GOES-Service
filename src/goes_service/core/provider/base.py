from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Iterable
from datetime import datetime
from pathlib import Path

from ..scan import Scan


class Provider(ABC):
    """
    Contrato base para proveedores de datos satelitales.

    Un proveedor tiene dos responsabilidades principales:

    1. Descubrir escenas disponibles en una fuente remota.
    2. Descargar los archivos requeridos para una escena.

    El proveedor no procesa imágenes ni publica resultados.
    """

    @property
    @abstractmethod
    def name(self) -> str:
        """Nombre único del proveedor."""

    @abstractmethod
    def discover(
        self,
        *,
        start_time: datetime,
        end_time: datetime,
        channels: Iterable[int],
    ) -> tuple[Scan, ...]:
        """
        Descubre escenas disponibles dentro de un intervalo temporal.

        Args:
            start_time:
                Inicio del intervalo de búsqueda.

            end_time:
                Fin del intervalo de búsqueda.

            channels:
                Canales requeridos para cada escena.

        Returns:
            Escenas disponibles ordenadas cronológicamente.
        """

    @abstractmethod
    def download(
        self,
        scan: Scan,
        *,
        destination: Path,
    ) -> Scan:
        """
        Descarga los archivos correspondientes a una escena.

        La instancia devuelta debe contener sus archivos locales
        en ``Scan.files``.

        Args:
            scan:
                Escena previamente descubierta.

            destination:
                Directorio donde se almacenarán los archivos.

        Returns:
            Una nueva instancia de ``Scan`` con los archivos descargados.
        """

    def validate(self) -> None:
        """
        Valida que el proveedor esté listo para operar.

        Los proveedores pueden sobrescribir este método para comprobar
        credenciales, endpoints, buckets u otras dependencias.
        """

    def close(self) -> None:
        """
        Libera recursos utilizados por el proveedor.

        Los proveedores que mantengan sesiones, clientes HTTP o conexiones
        pueden sobrescribir este método.
        """

    def __enter__(self) -> Provider:
        self.validate()
        return self

    def __exit__(
        self,
        exc_type: object,
        exc_value: object,
        traceback: object,
    ) -> None:
        self.close()
