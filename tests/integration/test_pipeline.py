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


def test_at_selects_a_local_scan_and_limits_the_active_domain(settings, monkeypatch):
    from datetime import timedelta

    from goes_service.cli import parser

    create_scan(settings)
    container = build_container(settings)
    monkeypatch.setattr(container.processing_service.request_service, "get_active_requests", lambda: [
        {"product": {"id": "GOES_MANIFEST"}, "domain": {"id": domain}}
        for domain in ("TEST_DOMAIN", "OTHER")
    ])
    existing = container.discovery_service.execute(persist=False)
    assert len(existing) == 1
    at = existing[0].observed_at
    selection = parser().parse_args([
        "run", "--at", at.isoformat(), "--domain", "TEST_DOMAIN", "--skip-download",
    ])
    runner = Orchestrator(container)
    scans, results = runner.run(skip_download=True, at=selection.at, domain=selection.domain)
    assert [scan.scan_id for scan in scans] == [existing[0].scan_id]
    assert len(results) == 1 and results[0].status.value == "succeeded"
    assert results[0].product == "goes_manifest@test_domain"
    output = results[0].outputs[0]
    assert runner.run(skip_download=True, at=at, domain="TEST_DOMAIN")[1] == []
    output.unlink()
    _, regenerated = runner.run(skip_download=True, at=at, domain="TEST_DOMAIN")
    assert len(regenerated) == 1 and output.is_file()
    assert runner.run(skip_download=True, at=at + timedelta(hours=2)) == ([], [])


def test_requests_order_media_and_empty_as_normal():
    from types import SimpleNamespace
    from goes_service.services import RequestService

    priorities = [("01", "BAJA"), ("02", "MEDIA"), ("03", "ALTA"),
                  ("04", None), ("05", "URGENTE"), ("06", "NORMAL")]
    repository = SimpleNamespace(get_active_requests=lambda: [
        {"request_id": ident, "priority": priority, "source": "GOES"}
        for ident, priority in priorities
    ])
    ordered = RequestService(repository).get_active_requests()
    assert [(row["request_id"], row["priority"]) for row in ordered] == [
        ("05", "URGENTE"), ("03", "ALTA"), ("02", "NORMAL"),
        ("04", "NORMAL"), ("06", "NORMAL"), ("01", "BAJA"),
    ]
