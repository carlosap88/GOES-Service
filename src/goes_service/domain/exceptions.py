from __future__ import annotations


class GOESServiceError(Exception):
    """Excepción base para errores controlados del dominio GOES Service."""


class RecoverableProductError(GOESServiceError):
    """Condición operacional que afecta un producto, pero no al servicio."""


class MissingProductInputError(RecoverableProductError):
    """El escaneo no contiene una entrada requerida por el producto.

    Esta condición se considera recuperable y terminal para la combinación
    escaneo-producto: se registra como ``skipped`` y el motor continúa con las
    demás solicitudes sin incrementar los intentos fallidos del escaneo.
    """
