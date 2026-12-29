from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from goes_service.adapters.publishers.filesystem import FilesystemPublisher
from goes_service.adapters.providers.native import NativeDownloadProvider
from goes_service.adapters.providers.noop import NoopProvider
from goes_service.application.download_factory import build_native_download_provider
from goes_service.application.services import DiscoveryService, ProcessingService
from goes_service.core.config import Settings
from goes_service.infrastructure.database import Database
from goes_service.infrastructure.filesystem import ReadyScanDiscovery
from goes_service.infrastructure.repositories import RunRepository, ScanRepository
from goes_service.products.registry import ProductRegistry
from goes_service.repositories import (
    GoogleSheetsConfig,
    GoogleSheetsRepository,
)
from goes_service.services import RequestService
from goes_service.workflow.markers import MarkerStore


@dataclass
class Container:
    settings: Settings
    db: Database
    scans: ScanRepository
    runs: RunRepository
    discovery_service: DiscoveryService
    processing_service: ProcessingService
    request_service: RequestService
    provider: NativeDownloadProvider | NoopProvider


class _SettingsRequestRepository:
    """Fallback local para ejecución sin conexión a Google Sheets.

    Conserva los productos técnicos que no dependen de una solicitud
    operacional externa. Actualmente se utiliza para el manifiesto, lo que
    permite ejecutar doctor, dry-run, pruebas e inicialización sin credenciales.
    """

    def __init__(self, products: dict[str, Any]) -> None:
        self._products = products

    def get_active_requests(self) -> list[dict[str, Any]]:
        manifest = self._products.get("manifest", {})

        if not isinstance(manifest, dict) or not bool(
            manifest.get("enabled", False)
        ):
            return []

        return [
            {
                "request_id": "LOCAL_MANIFEST",
                "source": "GOES",
                "priority": "NORMAL",
                "product": {"id": "GOES_MANIFEST"},
                "domain": {"id": "local"},
            }
        ]


def _build_provider(
    settings: Settings, provider_config: dict[str, Any],
) -> NativeDownloadProvider | NoopProvider:
    provider_type = str(provider_config.get("type", "noop")).strip().lower()

    if provider_type == "noop":
        return NoopProvider()

    if provider_type == "native_noaa":
        return build_native_download_provider(settings)

    raise ValueError(
        f"Proveedor desconocido: {provider_type!r}. "
        "Valores permitidos: 'noop' y 'native_noaa'."
    )


def _build_request_service(
    settings: Settings,
) -> RequestService:
    sheets = settings.section("google_sheets")

    repository: Any
    if not bool(sheets.get("enabled", False)):
        repository = _SettingsRequestRepository(
            settings.section("products")
        )
        return RequestService(repository)

    credentials_value = str(sheets.get("credentials_file", "")).strip()
    if not credentials_value:
        raise ValueError(
            "google_sheets.credentials_file no puede estar vacío."
        )

    credentials_file = settings.resolve_path(credentials_value)

    config = GoogleSheetsConfig(
        spreadsheet_id=str(sheets.get("spreadsheet_id", "")).strip(),
        credentials_file=credentials_file,
        requests_sheet=str(
            sheets.get("configurations_sheet", sheets.get("requests_sheet", "PRODUCTOS_CONFIGURADOS"))
        ).strip(),
        domains_sheet=str(
            sheets.get("domains_sheet", "DOMINIOS")
        ).strip(),
        products_sheet=str(
            sheets.get("products_sheet", "CATALOGO_PRODUCTOS")
        ).strip(),
        labels_column=str(sheets.get("labels_column", "ARCHIVO_ETIQUETAS")).strip(),
        labels_directory=settings.resolve_path(sheets.get("labels_directory", "utils/labels")),
        labels_folder_id=str(sheets.get("labels_folder_id") or "").strip() or None,
    )

    repository = GoogleSheetsRepository(config)
    return RequestService(repository)



def _build_media_publisher(settings: Settings):
    from goes_service.publication.media import build_media_publisher

    return build_media_publisher(settings)

def build_container(settings: Settings) -> Container:
    project_root = settings.project_root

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
            provider_config.get("channels", [1, 2, 3, 4, 5, 6, 7, 9, 13, 15]),
        ),
        strict_complete=bool(provider_config.get("strict_complete", True)),
        input_product=input_product,
    )

    markers = MarkerStore(settings.path("state"))
    registry = ProductRegistry(project_root, settings.path("output"))
    request_service = _build_request_service(settings)

    workflow = settings.section("workflow")

    output_layout = settings.section("service").get("output_layout", "standard")
    if output_layout not in {"standard", "dirma"}:
        raise ValueError("service.output_layout debe ser standard o dirma.")
    filesystem = settings.section("publishers").get("filesystem", {})
    publisher = None
    if filesystem.get("enabled"):
        publisher = FilesystemPublisher(
            settings.resolve_path(filesystem.get("destination", "./data/published")),
            source_root=settings.path("output"),
            source_layout=output_layout,
            flat_latest=filesystem.get("flat_latest", True) is True,
            legacy_source_root=project_root / "data" / "output" if output_layout == "dirma" else None,
        )

    processing = ProcessingService(
        scan_repo=scans,
        run_repo=runs,
        registry=registry,
        products=settings.section("products"),
        markers=markers,
        request_service=request_service,
        continue_on_error=bool(
            workflow.get("continue_on_product_error", True)
        ),
        max_attempts=int(workflow.get("max_attempts", 3)),
        publisher=publisher,
        output_layout=output_layout,
        media_factory=(
            lambda: _build_media_publisher(settings)
        ) if publisher is not None else None,
        max_image_age_minutes=int(settings.section("monitoring").get("max_image_age_minutes", 25)),
    )

    discovery_service = DiscoveryService(
        discovery=discovery,
        repo=scans,
        markers=markers,
    )

    return Container(
        settings=settings,
        db=db,
        scans=scans,
        runs=runs,
        discovery_service=discovery_service,
        processing_service=processing,
        request_service=request_service,
        provider=provider,
    )
