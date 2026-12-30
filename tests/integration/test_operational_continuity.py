from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from PIL import Image

from goes_service.adapters.publishers.filesystem import FilesystemPublisher
from goes_service.application.container import build_container
from goes_service.application.orchestrator import Orchestrator
from goes_service.core.atomic import update_latest_image
from goes_service.core.time import utcnow
from goes_service.domain.models import ProductResult, RunStatus, Scan, ScanStatus
from goes_service.monitoring.freshness import image_freshness
from tests.conftest import create_scan


def make_image(folder: Path, stamp: str, color: str):
    folder.mkdir(parents=True, exist_ok=True)
    archive = folder / f"GOES19_GOES_TRUECOLOR_{stamp}.png"
    Image.new("RGB", (16, 16), color).save(archive)
    alias = archive.with_name("latest.png")
    update_latest_image(archive, alias)
    return archive, alias


def test_restarts_interrupted_scan_and_leaves_terminal_products_alone(settings):
    marker = create_scan(settings)
    container = build_container(settings)
    (scan,) = container.discovery_service.execute()
    container.scans.set_status(scan.scan_id, ScanStatus.PROCESSING)
    container.processing_service.markers.set(scan.scan_id, "PROCESSING")

    runner = Orchestrator(container)
    _, runs = runner.run(skip_download=True)
    assert [run.status for run in runs] == [RunStatus.SUCCEEDED]
    done = settings.path("state") / "DONE" / marker.with_suffix(".state").name
    assert done.exists()
    assert runner.run(skip_download=True)[1] == []
    assert done.exists()


def test_attempt_limit_is_per_product_and_only_available_scans_are_selected(settings):
    create_scan(settings)
    container = build_container(settings)
    (scan,) = container.discovery_service.execute()
    container.runs.save(ProductResult("completed", scan.scan_id, RunStatus.SUCCEEDED))
    container.runs.save(ProductResult("skipped", scan.scan_id, RunStatus.SKIPPED))
    for _ in range(3):
        container.runs.save(ProductResult("failed", scan.scan_id, RunStatus.FAILED))

    for product in ("completed", "skipped", "failed"):
        assert not container.runs.is_pending(scan.scan_id, product, 3)
    assert container.scans.pending_for_products(
        ["pending", "failed"], max_attempts=3, available_scan_ids=[]
    ) == []
    assert container.scans.pending_for_products(
        ["failed"], max_attempts=3, available_scan_ids=[scan.scan_id]
    ) == []
    assert [r["scan_id"] for r in container.scans.pending_for_products(
        ["pending", "failed"], max_attempts=3, available_scan_ids=[scan.scan_id]
    )] == [scan.scan_id]


def test_publishing_backfill_never_replaces_latest_with_older_image(settings, tmp_path):
    source = tmp_path / "output"
    publisher = FilesystemPublisher(tmp_path / "published", source)
    peru = source / "PERU" / "GOES19" / "GOES_TRUECOLOR"
    lima = source / "LIMA" / "GOES19" / "GOES_TRUECOLOR"
    recent, peru_latest = make_image(peru, "20261203T220000Z", "blue")
    older, _ = make_image(peru, "20261203T213000Z", "red")
    regional, lima_latest = make_image(lima, "20261203T220000Z", "green")
    for files in [(recent, peru_latest), (older, peru_latest), (regional, lima_latest)]:
        publisher.publish(files)

    assert peru_latest.read_bytes() == recent.read_bytes()
    assert publisher.destination_for(peru_latest).read_bytes() == recent.read_bytes()
    assert publisher.destination_for(lima_latest).read_bytes() == regional.read_bytes()

    container = build_container(settings)
    age = utcnow() - timedelta(minutes=45)
    container.scans.upsert(Scan("test", recent, observed_at=age))
    container.runs.save(ProductResult("truecolor@peru", "test", RunStatus.SUCCEEDED, (recent, peru_latest)))
    row = image_freshness(["truecolor@peru"], container.runs, publisher, 25)["products"][0]
    assert row["state"] == "stale"
    publisher.destination_for(peru_latest).unlink()
    row = image_freshness(["truecolor@peru"], container.runs, publisher, 60)["products"][0]
    assert row["state"] == "unpublished"


def test_failed_publication_preserves_previous_version(tmp_path, monkeypatch):
    source = tmp_path / "output"
    publisher = FilesystemPublisher(tmp_path / "published", source)
    first, latest = make_image(source, "20261203T220000Z", "blue")
    publisher.publish((first, latest))
    second, _ = make_image(source, "20261203T221000Z", "red")

    def fail(*args):
        raise OSError("Publicación interrumpida")

    monkeypatch.setattr("goes_service.adapters.publishers.filesystem.shutil.copy2", fail)
    with pytest.raises(OSError):
        publisher.publish((second, latest))
    assert publisher.destination_for(latest).read_bytes() == first.read_bytes()
    assert not publisher.destination_for(second).exists()


def test_cycle_retries_only_unpublished_product(settings, monkeypatch):
    # El fixture contiene una observación histórica fija; simular su ciclo operativo.
    monkeypatch.setattr(
        "goes_service.application.services.utcnow",
        lambda: datetime(2026, 7, 21, 21, 15, tzinfo=timezone.utc),
    )
    settings.raw["publishers"] = {"filesystem": {"enabled": True, "flat_latest": False, "destination": str(settings.path("output") / "public")}}
    create_scan(settings)
    container = build_container(settings)
    processing = container.processing_service
    processing.products["truecolor"] = {"enabled": True}
    requests = [
        {"request_id": domain, "product": {"id": "GOES_TRUECOLOR"}, "domain": {"id": domain}}
        for domain in ("LIMA", "PERU")
    ]
    monkeypatch.setattr(container.request_service, "get_active_requests", lambda: requests)
    rendered = []

    class Product:
        def process(self, scan, config, **kwargs):
            domain = config["domain"]["id"]
            rendered.append(domain)
            paths = make_image(settings.path("output") / domain, "20261203T220000Z", "blue")
            return ProductResult(config["_product_name"], scan.scan_id, RunStatus.SUCCEEDED, paths)

    monkeypatch.setattr(processing.registry, "create", lambda name: Product())
    real_publish = processing.publisher.publish

    def fail_once(paths):
        if paths[0].parent.name == "PERU" and rendered.count("PERU") == 1:
            raise OSError("destino temporalmente inoperativo")
        return real_publish(paths)

    monkeypatch.setattr(processing.publisher, "publish", fail_once)
    runner = Orchestrator(container)
    assert [r.status for r in runner.run(skip_download=True)[1]] == [RunStatus.SUCCEEDED, RunStatus.FAILED]
    assert [r.status for r in runner.run(skip_download=True)[1]] == [RunStatus.SUCCEEDED]
    assert rendered == ["LIMA", "PERU", "PERU"]
    assert runner.run(skip_download=True)[1] == []


def test_upgrades_an_existing_database_without_losing_completed_runs(tmp_path):
    from goes_service.infrastructure.database import Database, SCHEMA
    from goes_service.infrastructure.repositories import RunRepository

    database = Database(tmp_path / "legacy.sqlite3")
    with database.connect() as connection:
        connection.executescript(SCHEMA.replace(
            "outputs_json TEXT,\n    attempts INTEGER NOT NULL DEFAULT 0,",
            "outputs_json TEXT,",
        ))
        connection.execute(
            "INSERT INTO product_runs (scan_id, product, status) VALUES (?, ?, ?)",
            ("previous", "product", "succeeded"),
        )
    database.initialize()
    database.initialize()
    runs = RunRepository(database)
    assert runs.has_succeeded("previous", "product")
    assert not runs.is_pending("previous", "product", 3)


def test_cycle_restores_previous_publication_without_regenerating(settings, tmp_path, monkeypatch):
    target = tmp_path / "published"
    settings.raw["publishers"] = {"filesystem": {"enabled": True, "flat_latest": False, "destination": str(target)}}
    container = build_container(settings)
    processing = container.processing_service
    processing.products["truecolor"] = {"enabled": True}
    monkeypatch.setattr(container.request_service, "get_active_requests", lambda: [{
        "request_id": "PERU", "product": {"id": "GOES_TRUECOLOR"}, "domain": {"id": "PERU"},
    }])

    observed_at = utcnow() - timedelta(minutes=5)
    outputs = make_image(
        settings.path("output") / "PERU" / "GOES19" / "GOES_TRUECOLOR",
        observed_at.strftime("%Y%m%dT%H%M%SZ"), "blue",
    )
    container.scans.upsert(Scan("previous", outputs[0], observed_at=observed_at))
    container.runs.save(ProductResult("goes_truecolor@peru", "previous", RunStatus.SUCCEEDED, outputs))
    assert processing.freshness()["products"][0]["state"] == "unpublished"
    assert Orchestrator(container).run(skip_download=True)[1] == []
    assert processing.freshness()["products"][0]["state"] == "ok"
    assert all(processing.publisher.destination_for(path).is_file() for path in outputs)
    assert processing.restore_publication() == (0, 0)


def test_cycle_publishes_each_png_immediately_and_retries_without_rendering(settings, monkeypatch):
    # El fixture contiene una observación histórica fija; simular su ciclo operativo.
    monkeypatch.setattr(
        "goes_service.application.services.utcnow",
        lambda: datetime(2026, 7, 21, 21, 15, tzinfo=timezone.utc),
    )
    settings.raw["publishers"] = {
        "filesystem": {"enabled": True, "flat_latest": False, "destination": str(settings.path("output") / "public")}
    }
    create_scan(settings)
    container = build_container(settings)
    service = container.processing_service
    service.products["truecolor"] = {"enabled": True}
    monkeypatch.setattr(container.request_service, "get_active_requests", lambda: [
        {"request_id": name, "product": {"id": "GOES_TRUECOLOR"}, "domain": {"id": name}}
        for name in ("LIMA", "PERU")
    ])
    events = []

    class Product:
        def process(self, scan, config, *, dry_run=False):
            domain = config["domain"]["id"]
            events.append(f"png:{domain}")
            paths = make_image(settings.path("output") / domain, "20261203T220000Z", "blue")
            return ProductResult(config["_product_name"], scan.scan_id, RunStatus.SUCCEEDED, paths)

    class Media:
        def publish(self, inputs):
            (image,) = inputs
            assert image.is_file() and image.name == "latest.png"
            events.append(f"dropbox:{image.parent.name}")
            failed = image.parent.name == "PERU" and events.count("dropbox:PERU") == 1
            return {"errors": int(failed)}

        def reconcile(self, active, attempted):
            assert active == {("LIMA", "GOES_TRUECOLOR"), ("PERU", "GOES_TRUECOLOR")}

    media = Media()
    service.media_factory = lambda: media
    monkeypatch.setattr(service.registry, "create", lambda name: Product())
    runner = Orchestrator(container)
    assert [r.status for r in runner.run(skip_download=True)[1]] == [RunStatus.SUCCEEDED] * 2
    assert events == ["png:LIMA", "dropbox:LIMA", "png:PERU", "dropbox:PERU", "dropbox:PERU"]
    assert runner.run(skip_download=True)[1] == []
    assert events[-2:] == ["dropbox:LIMA", "dropbox:PERU"]


def test_disappearing_netcdf_is_retried_without_consuming_product_attempts(settings, monkeypatch):
    create_scan(settings)
    container = build_container(settings)
    (scan,) = container.discovery_service.execute()
    path = Path(scan.metadata["files"][0])
    data = path.read_bytes()
    original = container.processing_service.registry.create
    calls = []

    class InterruptedProduct:
        def process(self, scan, config, *, dry_run=False):
            calls.append(scan.scan_id)
            path.unlink()
            raise FileNotFoundError(path)

    monkeypatch.setattr(container.processing_service.registry, "create", lambda name: InterruptedProduct())
    runner = Orchestrator(container)
    _, results = runner.run(skip_download=True)
    assert len(results) == 1 and results[0].status == RunStatus.SKIPPED
    assert container.scans.counts() == {"ready": 1}
    assert container.runs.is_pending(scan.scan_id, "goes_manifest@local", 1)
    assert runner.run(skip_download=True)[1] == []
    assert len(calls) == 1

    path.write_bytes(data)
    monkeypatch.setattr(container.processing_service.registry, "create", original)
    assert runner.run(skip_download=True)[1][0].status == RunStatus.SUCCEEDED
    assert container.scans.counts() == {"done": 1}


def test_flat_publication_keeps_only_named_aliases_and_preserves_domain_histories(settings, monkeypatch):
    # El fixture contiene una observación histórica fija; simular su ciclo operativo.
    monkeypatch.setattr(
        "goes_service.application.services.utcnow",
        lambda: datetime(2026, 7, 21, 21, 15, tzinfo=timezone.utc),
    )
    settings.raw["publishers"] = {"filesystem": {"enabled": True, "destination": str(settings.path("output").parent / "published")}}
    create_scan(settings)
    container = build_container(settings)
    service = container.processing_service
    service.products["truecolor"] = {"enabled": True}
    monkeypatch.setattr(container.request_service, "get_active_requests", lambda: [
        {"request_id": domain, "product": {"id": "GOES_TRUECOLOR"}, "domain": {"id": domain}}
        for domain in ("PERU", "LIMA")
    ])
    seen = []

    class Product:
        def process(self, scan, config, *, dry_run=False):
            assert config["_write_latest"] is False
            domain = config["domain"]["id"]
            folder = settings.path("output") / domain / "GOES19" / "GOES_TRUECOLOR"
            folder.mkdir(parents=True, exist_ok=True)
            outputs = []
            for minute in ("0000", "0010"):
                archive = folder / f"G19_TRUECOLOR_20261204T{minute}Z.png"
                Image.new("RGB", (8, 8), "blue" if domain == "PERU" else "green").save(archive)
                outputs.append(archive)
            return ProductResult(config["_product_name"], scan.scan_id, RunStatus.SUCCEEDED, tuple(outputs))

    class Media:
        def publish_flat(self, items):
            for item in items:
                assert item.image.is_file()
                assert len(list(item.history[0].glob("*.png"))) == 2
                seen.append(str(item.series))
            return {"series": len(seen), "errors": 0}

    service.media_factory = Media
    monkeypatch.setattr(service.registry, "create", lambda name: Product())
    _, results = Orchestrator(container).run(skip_download=True)
    assert [r.status for r in results] == [RunStatus.SUCCEEDED] * 2
    assert sorted(seen) == ["LIMA/GOES19/GOES_TRUECOLOR", "PERU/GOES19/GOES_TRUECOLOR"]
    mirror = service.publisher.destination
    assert sorted(path.name for path in mirror.iterdir()) == [
        "G19_TRUECOLOR_LIMA_latest.png", "G19_TRUECOLOR_PERU_latest.png",
    ]
    assert not list(settings.path("output").rglob("*_latest.png"))
    assert len(list(settings.path("output").rglob("*.png"))) == 4


def test_cycle_prioritizes_recent_observations_over_pending_backfill(settings):
    from dataclasses import replace

    create_scan(settings)
    container = build_container(settings)
    (scan,) = container.discovery_service.execute()
    # The two ISO strings sort differently as text because of their time zones.
    from datetime import timezone
    recent = replace(scan, scan_id="recent", observed_at=scan.observed_at.astimezone(
        timezone(timedelta(hours=-5)),
    ))
    older = replace(scan, scan_id="older", observed_at=scan.observed_at - timedelta(minutes=10))
    container.scans.upsert(older)
    container.scans.upsert(recent)
    kwargs = {"max_attempts": 3, "available_scan_ids": ["older", "recent"]}
    assert [row["scan_id"] for row in container.scans.pending_for_products(
        ["rgb@peru"], **kwargs, newest_first=True,
    )] == ["recent", "older"]
    assert [row["scan_id"] for row in container.scans.pending_for_products(
        ["rgb@peru"], **kwargs,
    )] == ["older", "recent"]


def test_live_cycle_recovers_missing_output_and_ignores_unsupported_product(settings, monkeypatch):
    create_scan(settings)
    container = build_container(settings)
    original_requests = container.request_service.get_active_requests()
    unsupported = {
        "request_id": "unfinished", "product": {"id": "GOES_DAY_CLOUD_PHASE_MICROPHYSICS"},
        "domain": {"id": "PERU"},
    }
    monkeypatch.setattr(container.request_service, "get_active_requests",
                        lambda: [unsupported, *original_requests])
    runner = Orchestrator(container)
    first, = runner.run(skip_download=True)[1]
    assert first.status == RunStatus.SUCCEEDED
    archive, = first.outputs
    archive.unlink()
    repaired, = runner.run(skip_download=True)[1]
    assert repaired.status == RunStatus.SUCCEEDED
    assert archive.is_file()


def test_health_reports_invalid_external_inventory(settings, monkeypatch):
    container = build_container(settings)
    processing = container.processing_service
    monkeypatch.setattr(
        type(container.request_service), "inventory_snapshot_valid",
        property(lambda _self: False),
    )
    result = processing.freshness(executions=[])
    assert result["inventory_valid"] is False
    assert result["ok"] is False
