from goes_service.application.container import build_container
from goes_service.application.orchestrator import Orchestrator
from tests.conftest import create_scan


def test_native_manifest_pipeline(settings):
    create_scan(settings)
    container = build_container(settings)
    scans, results = Orchestrator(container).run(skip_download=True)
    assert len(scans) == 1
    assert len(results) == 1
    assert results[0].status.value == "succeeded"
    assert results[0].outputs[0].exists()
    assert container.scans.counts()["done"] == 1
