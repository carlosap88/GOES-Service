from __future__ import annotations

from dataclasses import dataclass

from goes_service.adapters.providers.noop import NoopProvider
from goes_service.application.download_factory import build_native_download_provider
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


def _build_provider(settings: Settings, provider_config: dict):
    provider_type = str(provider_config.get("type", "noop")).strip().lower()

    if provider_type == "noop":
        return NoopProvider()

    if provider_type == "native_noaa":
        return build_native_download_provider(settings)

    raise ValueError(
        f"Proveedor desconocido: {provider_type!r}. "
        "Valores permitidos: 'noop' y 'native_noaa'."
    )


def build_container(settings: Settings) -> Container:
    project_root = settings.source.parent.parent

    for name in (
        "input",
        "ready",
        "output",
        "cache",
        "temp",
        "state",
        "logs",
        "assets",
    ):
        settings.path(name).mkdir(parents=True, exist_ok=True)

    db = Database(settings.database)
    db.initialize()

    scans = ScanRepository(db)
    runs = RunRepository(db)

    provider_config = settings.section("provider")
    provider = _build_provider(settings, provider_config)

    input_product = str(
        provider_config.get(
            "input_product",
            provider_config.get("product", "ABI-L1b-RadF"),
        )
    )

    discovery = ReadyScanDiscovery(
        ready_dir=settings.path("ready"),
        input_dir=settings.path("input"),
        ready_glob=str(provider_config.get("ready_glob", "*.ready")),
        scan_glob=str(provider_config.get("scan_glob", "**/*.nc")),
        required_channels=provider_config.get(
            "required_channels",
            [1, 2, 3, 4, 5, 6, 7, 9, 13, 15],
        ),
        strict_complete=bool(provider_config.get("strict_complete", True)),
        input_product=input_product,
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
        settings=settings,
        db=db,
        scans=scans,
        runs=runs,
        discovery_service=DiscoveryService(discovery, scans, markers),
        processing_service=processing,
        provider=provider,
    )
