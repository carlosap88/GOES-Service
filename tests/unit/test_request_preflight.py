from types import SimpleNamespace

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
