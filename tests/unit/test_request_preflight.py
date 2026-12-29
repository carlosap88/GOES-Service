import pytest

from goes_service.application.services import ProcessingService
from goes_service.services import RequestService


class SnapshotRepository:
    def __init__(self, valid):
        self.snapshot_valid = valid

    def get_active_requests(self):
        return []


class UnavailableRepository:
    def get_active_requests(self):
        raise RuntimeError("No se pudo conectar con Google Sheets")


class ConfigurationRepository:
    def __init__(self, *, snapshot_valid, configuration_valid):
        self.snapshot_valid = snapshot_valid
        self.configuration_valid = configuration_valid

    def get_active_requests(self):
        return []


def test_configuration_validity_is_independent_from_snapshot_integrity():
    service = RequestService(
        ConfigurationRepository(snapshot_valid=False, configuration_valid=True)
    )
    service.get_active_requests()

    assert service.configuration_valid is True
    assert service.snapshot_valid_for_cleanup is False


def test_invalid_configuration_blocks_even_when_snapshot_is_valid():
    service = RequestService(
        ConfigurationRepository(snapshot_valid=True, configuration_valid=False)
    )
    service.get_active_requests()

    assert service.configuration_valid is False
    assert service.snapshot_valid_for_cleanup is True


def test_request_service_reports_valid_snapshot():
    service = RequestService(SnapshotRepository(True))
    service.get_active_requests()
    assert service.configuration_valid is True


def test_request_service_reports_invalid_snapshot():
    service = RequestService(SnapshotRepository(False))
    service.get_active_requests()
    assert service.configuration_valid is False


def test_request_service_wraps_connection_errors():
    service = RequestService(UnavailableRepository())
    with pytest.raises(ValueError, match="Prevalidación de Google Sheets fallida"):
        service.get_active_requests()


def test_processing_preflight_rejects_invalid_snapshot_before_execution():
    processing = object.__new__(ProcessingService)
    processing.request_service = RequestService(SnapshotRepository(False))

    with pytest.raises(ValueError, match="no superó la validación"):
        processing._executions()
