from goes_service.application.container import build_container
from goes_service.application.orchestrator import Orchestrator
from tests.conftest import create_scan


def test_dry_run_does_not_mutate_database(settings):
    create_scan(settings)
    container = build_container(settings)
    scans, results = Orchestrator(container).run(dry_run=True, skip_download=True)
    assert len(scans) == 1
    assert len(results) == 1
    assert container.scans.counts() == {}
    assert not list(settings.path("output").glob("**/*.json"))
