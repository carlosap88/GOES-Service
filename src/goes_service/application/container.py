from __future__ import annotations

from dataclasses import dataclass

from goes_service.adapters.providers.legacy import LegacySubprocessProvider
from goes_service.adapters.providers.noop import NoopProvider
from goes_service.application.services import DiscoveryService, ProcessingService
from goes_service.core.config import Settings
from goes_service.infrastructure.database import Database
from goes_service.infrastructure.filesystem import ReadyScanDiscovery
from goes_service.infrastructure.repositories import RunRepository, ScanRepository
from goes_service.products.registry import ProductRegistry
from goes_service.workflow.markers import MarkerStore


@dataclass
class Container:
    settings: Settings
    db: Database
    scans: ScanRepository
    runs: RunRepository
    discovery_service: DiscoveryService
    processing_service: ProcessingService
    provider: object


def build_container(settings: Settings) -> Container:
    project_root = settings.source.parent.parent
    for name in ("input", "output", "cache", "temp", "state", "logs", "assets", "ready"):
        settings.path(name).mkdir(parents=True, exist_ok=True)

    db = Database(settings.database)
    db.initialize()
    scans = ScanRepository(db)
    runs = RunRepository(db)

    provider_config = settings.section("provider")
    provider_type = provider_config.get("type", "noop")
    if provider_type == "legacy_subprocess":
        provider = LegacySubprocessProvider(
            provider_config.get("command", []),
            int(provider_config.get("timeout_seconds", 1200)),
            project_root,
        )
    else:
        provider = NoopProvider()

    discovery = ReadyScanDiscovery(
        ready_dir=settings.path("ready"),
        input_dir=settings.path("input"),
        ready_glob=str(provider_config.get("ready_glob", "*.ready")),
        scan_glob=str(provider_config.get("scan_glob", "**/*.nc")),
        required_channels=provider_config.get("required_channels", [1, 2, 3, 4, 5, 6, 7, 9, 13, 15]),
        strict_complete=bool(provider_config.get("strict_complete", True)),
    )
    markers = MarkerStore(settings.path("state"))
    registry = ProductRegistry(project_root, settings.path("output"))
    workflow = settings.section("workflow")
    processing = ProcessingService(
        scans,
        runs,
        registry,
        settings.section("products"),
        markers,
        bool(workflow.get("continue_on_product_error", True)),
        int(workflow.get("max_attempts", 3)),
    )
    return Container(
        settings,
        db,
        scans,
        runs,
        DiscoveryService(discovery, scans, markers),
        processing,
        provider,
    )
