from __future__ import annotations

import logging

from goes_service.domain.models import ProductResult, RunStatus, Scan, ScanStatus
from goes_service.infrastructure.repositories import RunRepository, ScanRepository
from goes_service.products.registry import ProductRegistry
from goes_service.workflow.markers import MarkerStore

log = logging.getLogger(__name__)


class DiscoveryService:
    def __init__(self, discovery, repo: ScanRepository, markers: MarkerStore):
        self.discovery = discovery
        self.repo = repo
        self.markers = markers

    def execute(self, *, persist: bool = True) -> list[Scan]:
        scans = list(self.discovery.discover())
        if persist:
            for scan in scans:
                self.repo.upsert(scan)
                self.markers.set(scan.scan_id, "READY", str(scan.path))
        return scans


class ProcessingService:
    def __init__(
        self,
        scan_repo: ScanRepository,
        run_repo: RunRepository,
        registry: ProductRegistry,
        products: dict,
        markers: MarkerStore,
        continue_on_error: bool = True,
        max_attempts: int = 3,
    ):
        self.scan_repo = scan_repo
        self.run_repo = run_repo
        self.registry = registry
        self.products = products
        self.markers = markers
        self.continue_on_error = continue_on_error
        self.max_attempts = max_attempts

    def enabled_products(self) -> list[str]:
        return [
            name
            for name, config in self.products.items()
            if config.get("enabled", False)
        ]

    def preview(self, scans: list[Scan], limit: int = 100) -> list[ProductResult]:
        results: list[ProductResult] = []
        for scan in scans[:limit]:
            for product_name in self.enabled_products():
                if self.run_repo.has_succeeded(scan.scan_id, product_name):
                    continue
                results.append(
                    ProductResult(
                        product_name,
                        scan.scan_id,
                        RunStatus.SKIPPED,
                        (),
                        "dry-run: no se modificó SQLite, estados ni archivos",
                    )
                )
        return results

    def execute(self, *, dry_run: bool = False, limit: int = 100):
        if dry_run:
            return []

        results: list[ProductResult] = []
        enabled = self.enabled_products()

        rows = self.scan_repo.pending_for_products(
            enabled,
            max_attempts=self.max_attempts,
            limit=limit,
        )

        for row in rows:
            scan = self.scan_repo.scan_from_row(row)

            self.scan_repo.set_status(
                scan.scan_id,
                ScanStatus.PROCESSING,
            )

            self.markers.set(
                scan.scan_id,
                "PROCESSING",
            )

            failed = False

            for product_name in enabled:
                config = self.products[product_name]

                if self.run_repo.has_succeeded(scan.scan_id, product_name):
                    continue

                local = dict(config)
                local["_product_name"] = product_name

                try:
                    plugin = self.registry.create(
                        str(config.get("plugin", product_name))
                    )

                    result = plugin.process(
                        scan,
                        local,
                        dry_run=False,
                    )

                    self.run_repo.save(result)
                    results.append(result)

                except Exception as exc:
                    failed = True

                    result = ProductResult(
                        product_name,
                        scan.scan_id,
                        RunStatus.FAILED,
                        (),
                        str(exc),
                    )

                    self.run_repo.save(result)
                    results.append(result)

                    log.exception(
                        "Producto %s falló",
                        product_name,
                    )

                    if not self.continue_on_error:
                        break

            if failed:
                self.scan_repo.set_status(
                    scan.scan_id,
                    ScanStatus.ERROR,
                    "uno o más productos fallaron",
                    increment=True,
                )

                self.markers.set(
                    scan.scan_id,
                    "ERROR",
                )

            else:
                self.scan_repo.set_status(
                    scan.scan_id,
                    ScanStatus.DONE,
                )

                self.markers.set(
                    scan.scan_id,
                    "DONE",
                )

        return results
