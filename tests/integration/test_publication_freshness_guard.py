from datetime import timedelta
from unittest.mock import Mock

import pytest
from PIL import Image

from goes_service.application.container import build_container
from goes_service.core.time import utcnow
from goes_service.domain.models import ProductResult, RunStatus, Scan


@pytest.mark.parametrize("flat", [True, False])
def test_old_success_is_never_restored_or_republished(settings, monkeypatch, tmp_path, flat):
    settings.raw["publishers"] = {
        "filesystem": {
            "enabled": True, "flat_latest": flat,
            "destination": str(tmp_path / "published"),
        }
    }
    container = build_container(settings)
    service = container.processing_service
    service.products["truecolor"] = {"enabled": True}
    monkeypatch.setattr(container.request_service, "get_active_requests", lambda: [
        {"product": {"id": "GOES_TRUECOLOR"}, "domain": {"id": "PERU"},
         "request_id": "PERU"},
    ])
    media = Mock()
    service.media_factory = lambda: media
    observation = utcnow() - timedelta(hours=46)
    archive = settings.path("output") / "PERU" / "GOES19" / "GOES_TRUECOLOR" / (
        f"G19_TRUECOLOR_{observation:%Y%m%dT%H%MZ}.png"
    )
    archive.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (8, 8), "red").save(archive)
    alias = archive.with_name("G19_TRUECOLOR_latest.png")
    Image.new("RGB", (8, 8), "red").save(alias)
    container.scans.upsert(Scan("old", archive, observed_at=observation))
    container.runs.save(ProductResult(
        "goes_truecolor@peru", "old", RunStatus.SUCCEEDED, (archive, alias)
    ))
    # Guardar además una copia antigua en el espejo simula la recuperación real.
    service.publisher.publish((archive, alias))
    monkeypatch.setattr(service.publisher, "publish", Mock(wraps=service.publisher.publish))
    assert service.restore_publication() == (0, 0)
    assert service.execute(available_scan_ids=[]) == []
    assert service.publish_current_media()["series"] == 0
    service.publisher.publish.assert_not_called()
    media.publish.assert_not_called()
    media.publish_flat.assert_not_called()
    media.reconcile.assert_not_called()
    assert archive.is_file()


def test_stale_scan_is_archived_but_never_published(settings, monkeypatch, tmp_path):
    settings.raw["publishers"] = {
        "filesystem": {"enabled": True, "destination": str(tmp_path / "published")}
    }
    container = build_container(settings)
    service = container.processing_service
    service.products["truecolor"] = {"enabled": True}
    monkeypatch.setattr(container.request_service, "get_active_requests", lambda: [
        {"product": {"id": "GOES_TRUECOLOR"}, "domain": {"id": "PERU"},
         "request_id": "PERU"},
    ])
    scan = Scan("old", tmp_path, observed_at=utcnow() - timedelta(hours=3))
    container.scans.upsert(scan)
    archive = settings.path("output") / "PERU" / "GOES19" / "GOES_TRUECOLOR" / (
        f"G19_TRUECOLOR_{scan.observed_at:%Y%m%dT%H%MZ}.png"
    )

    def render(scan, config, **kwargs):
        assert not config["_write_latest"]
        archive.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (8, 8), "blue").save(archive)
        return ProductResult(config["_product_name"], scan.scan_id, RunStatus.SUCCEEDED, (archive,))

    monkeypatch.setattr(service.registry, "create", lambda name: Mock(process=render))
    monkeypatch.setattr(service.publisher, "publish", Mock())
    media = Mock()
    service.media_factory = lambda: media
    result, = service.execute(available_scan_ids=[scan.scan_id])
    assert result.status == RunStatus.SUCCEEDED and archive.is_file()
    service.publisher.publish.assert_not_called()
    media.publish.assert_not_called()
    media.publish_flat.assert_not_called()


def test_freshness_uses_observation_not_file_modification_time(settings, monkeypatch):
    service = build_container(settings).processing_service
    now = utcnow()
    monkeypatch.setattr("goes_service.application.services.utcnow", lambda: now)
    assert service._is_fresh_observation(now - timedelta(minutes=25))
    assert not service._is_fresh_observation(now - timedelta(minutes=25, seconds=1))
    assert not service._is_fresh_observation(now + timedelta(minutes=1))
    assert not service._is_fresh_observation(None)
    assert not service._is_fresh_observation("invalid")
