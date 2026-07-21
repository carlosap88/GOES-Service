class GoesServiceError(Exception):
    """Base exception."""

class ConfigurationError(GoesServiceError):
    pass

class LockError(GoesServiceError):
    pass

class ProductError(GoesServiceError):
    pass

class ProviderError(GoesServiceError):
    pass
