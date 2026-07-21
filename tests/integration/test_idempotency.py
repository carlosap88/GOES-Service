from goes_service.application.container import build_container
from goes_service.application.orchestrator import Orchestrator
from tests.conftest import create_scan


def test_idempotency(settings):
    create_scan(settings)
    container = build_container(settings)
    orchestrator = Orchestrator(container)
    orchestrator.run(skip_download=True)
    _, results = orchestrator.run(skip_download=True)
    assert results == []
