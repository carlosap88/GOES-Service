"""Errores específicos del sistema de proveedores."""


class ProviderError(RuntimeError):
    """Error general producido por un proveedor de datos."""


class ProviderConfigurationError(ProviderError):
    """La configuración del proveedor es inválida."""


class ProviderConnectionError(ProviderError):
    """No fue posible comunicarse con el origen remoto."""


class ScanDiscoveryError(ProviderError):
    """Falló el descubrimiento de escenas satelitales."""


class ScanDownloadError(ProviderError):
    """Falló la descarga de una escena o alguno de sus canales."""
