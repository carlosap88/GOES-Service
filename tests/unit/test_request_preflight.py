from types import SimpleNamespace

import pytest

from goes_service.application.services import ProcessingService
from goes_service.services import RequestService


class SnapshotRepository:
    def __init__(self, valid):
        self.snapshot_valid = valid

    def get_active_requests(self):
        return []


def test_request_service_reports_valid_snapshot():
    service = RequestService(SnapshotRepository(True))
    service.get_active_requests()
    assert service.configuration_valid is True


def test_request_service_reports_invalid_snapshot():
    service = RequestService(SnapshotRepository(False))
    service.get_active_requests()
    assert service.configuration_valid is False


def test_processing_preflight_rejects_invalid_snapshot_before_execution():
    processing = object.__new__(ProcessingService)
    processing.request_service = RequestService(SnapshotRepository(False))

    with pytest.raises(ValueError, match="no superó la validación"):
        processing._executions()
